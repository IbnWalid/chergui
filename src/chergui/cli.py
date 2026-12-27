"""Point d'entrée en ligne de commande de Chergui.

- ``chergui listen --source …`` : journal du trafic, une ligne JSON par message.
- ``chergui watch --source … --config flotte.yaml`` : règles de détection,
  une ligne JSON par alerte (stdout, et en option un fichier lu par Wazuh).
- ``chergui audit --source … --config flotte.yaml --duration 60`` : rapport de
  posture par liaison (signature, MAVLink 1/2, commandes non signées), JSON ou
  Markdown.
- ``chergui dashboard --source … --config flotte.yaml`` : tableau de bord web en
  lecture seule sur http://127.0.0.1:8765 (boucle locale uniquement).
- ``chergui forward --from alerts.json --to tcp:siem:514 --state état.json`` :
  relais des alertes vers le SIEM, avec renvoi après coupure (ADR-0012).
- ``chergui bench manifeste.yaml`` : évaluation sur des captures étiquetées (précision,
  rappel, faux positifs par heure, délai de détection), par règle (ADR-0015).
"""

import argparse
import contextlib
import json
import os
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from chergui import __version__
from chergui import bench as bench_module
from chergui.audit import Auditor, to_markdown
from chergui.config import ConfigError, load_config
from chergui.dashboard.server import DashboardServer, parse_listen
from chergui.dashboard.state import DashboardState
from chergui.engine import RuleEngine
from chergui.forward import DEFAULT_MAX_BACKLOG_BYTES, Forwarder, parse_target
from chergui.privileges import PrivilegeError, drop_privileges, parse_user
from chergui.rules import build_rules
from chergui.sensor import SensorStats, iter_messages, run, utc_now, watch
from chergui.sources import iter_chunks, parse_source

SOURCE_HELP = (
    "udp:HÔTE:PORT, tcp:HÔTE:PORT, file:CHEMIN ou capture:INTERFACE:PORTS "
    "(ex. udp:0.0.0.0:14560, capture:any:14551-14554)"
)
DEDUP_HELP = (
    "écarte les trames identiques vues il y a moins de N secondes "
    "(utile avec capture:, où un message diffusé est capturé une fois par copie)"
)
DROP_HELP = (
    "une fois la source ouverte, devenir UID:GID sans aucune capacité "
    "(ex. 1001:1001 ; utile avec capture:, qui exige CAP_NET_RAW à l'ouverture)"
)

Loop = Callable[[Iterator[bytes], SensorStats], SensorStats]


def build_parser() -> argparse.ArgumentParser:
    """Construit l'analyseur d'arguments de la commande ``chergui``."""
    parser = argparse.ArgumentParser(
        prog="chergui",
        description="Capteur passif de détection d'intrusions MAVLink.",
    )
    parser.add_argument("--version", action="version", version=f"chergui {__version__}")
    source = argparse.ArgumentParser(add_help=False)
    source.add_argument("--source", required=True, help=SOURCE_HELP)
    source.add_argument("--dedup-window", type=float, default=0.0, metavar="N", help=DEDUP_HELP)
    source.add_argument("--drop-privileges", metavar="UID:GID", help=DROP_HELP)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser(
        "listen",
        parents=[source],
        help="écoute passivement un flux MAVLink et écrit une ligne JSON par message",
    )
    watch_cmd = commands.add_parser(
        "watch",
        parents=[source],
        help="applique les règles de détection et écrit une ligne JSON par alerte",
    )
    watch_cmd.add_argument("--config", required=True, help="fichier YAML de la flotte")
    watch_cmd.add_argument(
        "--alerts-file", help="fichier où ajouter aussi les alertes (ex. lu par Wazuh)"
    )
    watch_cmd.add_argument(
        "--heartbeat",
        type=float,
        default=60.0,
        metavar="SECONDES",
        help="intervalle du signe de vie CHG-000 dans les sorties (défaut : 60 ; 0 = aucun)",
    )
    audit_cmd = commands.add_parser(
        "audit",
        parents=[source],
        help="observe le trafic pendant N secondes et produit un rapport de posture",
    )
    audit_cmd.add_argument("--config", required=True, help="fichier YAML de la flotte")
    audit_cmd.add_argument(
        "--duration",
        type=float,
        default=60.0,
        metavar="N",
        help="durée d'observation en secondes (0 : jusqu'à la fin de la source ou Ctrl+C)",
    )
    audit_cmd.add_argument("--format", choices=("markdown", "json"), default="markdown")
    audit_cmd.add_argument("--output", help="fichier du rapport (défaut : sortie standard)")
    audit_cmd.add_argument(
        "--max-key-age-days",
        type=int,
        default=90,
        metavar="J",
        help="âge au-delà duquel une clé de signature déclarée est jugée trop ancienne",
    )
    dashboard_cmd = commands.add_parser(
        "dashboard",
        parents=[source],
        help="tableau de bord web en lecture seule (127.0.0.1 uniquement)",
    )
    dashboard_cmd.add_argument("--config", required=True, help="fichier YAML de la flotte")
    dashboard_cmd.add_argument(
        "--listen",
        default="127.0.0.1:8765",
        metavar="HÔTE:PORT",
        help="adresse d'écoute, de boucle locale uniquement (défaut : 127.0.0.1:8765)",
    )
    forward_cmd = commands.add_parser(
        "forward", help="relais des alertes vers le SIEM (syslog TCP), avec renvoi après coupure"
    )
    forward_cmd.add_argument(
        "--from", dest="source", required=True, help="fichier d'alertes écrit par le capteur"
    )
    forward_cmd.add_argument("--to", required=True, metavar="tcp:HÔTE:PORT", help="SIEM (syslog)")
    forward_cmd.add_argument(
        "--state", required=True, help="fichier d'état : position de la dernière alerte confirmée"
    )
    forward_cmd.add_argument(
        "--max-backlog-bytes",
        type=int,
        default=DEFAULT_MAX_BACKLOG_BYTES,
        help="retard maximal gardé pour le renvoi ; au-delà, les plus anciennes sont "
        "abandonnées et signalées (défaut : 10 Mio)",
    )
    forward_cmd.add_argument(
        "--hostname", default="capteur", help="nom d'hôte de l'en-tête syslog (défaut : capteur)"
    )
    forward_cmd.add_argument(
        "--from-start",
        action="store_true",
        help="au premier démarrage, transmettre tout le fichier (sinon : seulement la suite)",
    )
    bench_cmd = commands.add_parser(
        "bench", help="évalue les règles sur des captures étiquetées (hors ligne)"
    )
    bench_cmd.add_argument("manifests", nargs="+", metavar="MANIFESTE", help="fichiers YAML")
    bench_cmd.add_argument("--format", choices=("markdown", "json"), default="markdown")
    bench_cmd.add_argument("--output", help="fichier du rapport (défaut : sortie standard)")
    return parser


def _execute(args: argparse.Namespace, loop: Loop, stats: SensorStats) -> int:
    """Ouvre la source, lance la boucle et traduit les erreurs en codes de sortie."""
    try:
        spec = parse_source(args.source)
        user = parse_user(args.drop_privileges) if args.drop_privileges else None
    except ValueError as error:
        print(f"chergui : {error}", file=sys.stderr)
        return 2

    if spec.scheme == "capture" and args.dedup_window <= 0:
        print(
            "chergui : attention, capture sans --dedup-window : chaque recopie du routeur "
            "sera vue comme une trame distincte (fausses alertes CHG-002 et CHG-006)",
            file=sys.stderr,
        )

    def on_open() -> None:
        if user is not None:
            drop_privileges(*user)

    try:
        loop(iter_chunks(spec, on_open), stats)
    except KeyboardInterrupt:
        pass
    except PrivilegeError as error:
        print(f"chergui : abandon des privilèges impossible ({error})", file=sys.stderr)
        return 1
    except BrokenPipeError:
        # Le lecteur en aval s'est arrêté (ex. « | head ») : fin normale, pas une
        # panne de la source. On redirige stdout pour éviter une 2e erreur à la sortie.
        try:
            stdout_fd = sys.stdout.fileno()
            os.dup2(os.open(os.devnull, os.O_WRONLY), stdout_fd)
        except OSError:
            pass  # stdout sans descripteur (remplacé par un objet Python) : rien à faire
        return 0
    except OSError as error:
        print(f"chergui : source inaccessible ({error})", file=sys.stderr)
        return 1
    return 0


def _listen(args: argparse.Namespace) -> int:
    """Commande ``listen`` : les messages vont sur stdout, le bilan sur stderr."""
    stats = SensorStats()
    code = _execute(
        args,
        lambda chunks, st: run(chunks, sys.stdout, stats=st, dedup_window_s=args.dedup_window),
        stats,
    )
    if code == 0:
        print(
            f"chergui : {stats.messages} messages, {stats.bad_frames} fragments invalides",
            file=sys.stderr,
        )
    return code


def _watch(args: argparse.Namespace) -> int:
    """Commande ``watch`` : les alertes vont sur stdout (et dans le fichier demandé)."""
    try:
        engine = _build_engine(args.config)
    except ConfigError as error:
        print(f"chergui : configuration invalide : {error}", file=sys.stderr)
        return 2
    if args.heartbeat < 0:
        print("chergui : --heartbeat doit être ≥ 0", file=sys.stderr)
        return 2
    stats = SensorStats()
    with contextlib.ExitStack() as stack:
        outputs = [sys.stdout]
        if args.alerts_file:
            # Ouvert AVANT l'abandon des privilèges : le descripteur reste utilisable après.
            try:
                outputs.append(stack.enter_context(open(args.alerts_file, "a", encoding="utf-8")))
            except OSError as error:
                print(f"chergui : fichier d'alertes inaccessible ({error})", file=sys.stderr)
                return 1
        code = _execute(
            args,
            lambda chunks, st: watch(
                chunks,
                engine,
                outputs,
                stats=st,
                dedup_window_s=args.dedup_window,
                # Analyse de fichier : pas de signe de vie (rien ne « vit » en continu).
                heartbeat_s=0 if args.source.startswith("file:") else args.heartbeat,
            ),
            stats,
        )
    if code == 0:
        print(
            f"chergui : {stats.messages} messages, {stats.alerts} alertes "
            f"({engine.stats.suppressed} répétitions tues), "
            f"{stats.bad_frames} fragments invalides, {stats.expected_copies} recopies "
            f"attendues écartées, {stats.abnormal_repeats} répétitions anormales, "
            f"{stats.lost_packets} paquets perdus",
            file=sys.stderr,
        )
    return code


def _audit(args: argparse.Namespace) -> int:
    """Commande ``audit`` : observe pendant ``--duration`` secondes puis écrit le rapport."""
    try:
        fleet = load_config(args.config)
    except ConfigError as error:
        print(f"chergui : configuration invalide : {error}", file=sys.stderr)
        return 2
    auditor = Auditor(fleet, args.max_key_age_days)
    deadline = time.monotonic() + args.duration if args.duration > 0 else None

    def loop(chunks, stats):
        for received in iter_messages(chunks, stats=stats, dedup_window_s=args.dedup_window):
            # Inactivité (message None) : rien à compter, mais l'échéance est vérifiée.
            if received.message is not None and received.repeat_of is None:
                auditor.observe(received.message, received.received_at)
            if deadline is not None and time.monotonic() >= deadline:
                break
        return stats

    code = _execute(args, loop, SensorStats())
    if code != 0:
        return code
    report = auditor.report()
    text = (
        json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        if args.format == "json"
        else to_markdown(report)
    )
    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as handle:
                handle.write(text)
        except OSError as error:
            print(f"chergui : rapport non écrit ({error})", file=sys.stderr)
            return 1
    else:
        print(text, end="")
    return 0


def _dashboard(args: argparse.Namespace) -> int:
    """Commande ``dashboard`` : capteur dans un fil d'exécution, serveur HTTP local."""
    try:
        listen = parse_listen(args.listen)
        fleet = load_config(args.config)
    except ConfigError as error:
        print(f"chergui : configuration invalide : {error}", file=sys.stderr)
        return 2
    except ValueError as error:
        print(f"chergui : {error}", file=sys.stderr)
        return 2
    state = DashboardState(fleet)
    engine = RuleEngine(build_rules(fleet), fleet.cooldown_s)

    def loop(chunks, stats):
        state.source_status = "en écoute"
        for received in iter_messages(chunks, stats=stats, dedup_window_s=args.dedup_window):
            alerts = []
            if received.message is not None:
                if received.repeat_of is None:
                    state.observe(received.message, received.received_at)
                alerts += engine.process(received.message, received.received_at, received.repeat_of)
            alerts += engine.tick(received.received_at)
            for alert in alerts:
                state.add_alert(alert)
        return stats

    def sensor() -> None:
        code = _execute(args, loop, SensorStats())
        state.source_status = "source terminée" if code == 0 else "source en erreur (voir stderr)"

    try:
        server = DashboardServer(listen, state, utc_now)
    except OSError as error:
        print(f"chergui : écoute impossible sur {args.listen} ({error})", file=sys.stderr)
        return 1
    threading.Thread(target=sensor, name="capteur", daemon=True).start()
    host, port = server.server_address[:2]
    shown = f"[{host}]" if ":" in host else host
    print(
        f"chergui : tableau de bord sur http://{shown}:{port}/ (Ctrl+C pour arrêter)",
        file=sys.stderr,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def _interrupt(_signum, _frame) -> None:
    """Traite SIGTERM comme Ctrl+C : arrêt propre (l'état est déjà enregistré)."""
    raise KeyboardInterrupt


def _forward(args: argparse.Namespace) -> int:
    """Commande ``forward`` : relais des alertes vers le SIEM, jusqu'à Ctrl+C ou SIGTERM."""
    try:
        forwarder = Forwarder(
            Path(args.source),
            parse_target(args.to),
            Path(args.state),
            hostname=args.hostname,
            max_backlog_bytes=args.max_backlog_bytes,
            from_start=args.from_start,
        )
    except (ValueError, OSError) as error:
        print(f"chergui forward : {error}", file=sys.stderr)
        return 2
    # PID 1 d'un conteneur : sans gestionnaire, SIGTERM (docker stop) serait ignoré.
    signal.signal(signal.SIGTERM, _interrupt)
    with contextlib.suppress(KeyboardInterrupt):
        forwarder.run()
    print(f"chergui forward : {forwarder.sent} alerte(s) transmise(s)", file=sys.stderr)
    return 0


def _bench(args: argparse.Namespace) -> int:
    """Commande ``bench`` : évalue chaque manifeste et écrit un rapport unique."""
    try:
        manifests = [bench_module.load_manifest(path) for path in args.manifests]
        reports = [bench_module.evaluate(manifest) for manifest in manifests]
        if args.format == "json":
            text = json.dumps(reports, ensure_ascii=False, indent=2) + "\n"
        else:
            text = "\n".join(bench_module.to_markdown(report) for report in reports)
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            print(text, end="")
    except bench_module.BenchError as error:
        print(f"chergui bench : {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"chergui bench : rapport non écrit ({error})", file=sys.stderr)
        return 1
    return 0


def _build_engine(config_path: str) -> RuleEngine:
    """Charge la configuration et prépare le moteur de règles."""
    fleet = load_config(config_path)
    return RuleEngine(build_rules(fleet), fleet.cooldown_s)


def main(argv: list[str] | None = None) -> int:
    """Lance la commande ``chergui`` et renvoie le code de sortie."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "listen":
        return _listen(args)
    if args.command == "watch":
        return _watch(args)
    if args.command == "audit":
        return _audit(args)
    if args.command == "dashboard":
        return _dashboard(args)
    if args.command == "forward":
        return _forward(args)
    if args.command == "bench":
        return _bench(args)
    parser.print_help()
    return 0

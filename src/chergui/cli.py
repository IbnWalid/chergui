"""Point d'entrée en ligne de commande de Chergui.

- ``chergui listen --source …`` : journal du trafic, une ligne JSON par message.
- ``chergui watch --source … --config flotte.yaml`` : règles de détection,
  une ligne JSON par alerte (stdout, et en option un fichier lu par Wazuh).
"""

import argparse
import contextlib
import os
import sys
from collections.abc import Callable

from chergui import __version__
from chergui.config import ConfigError, load_config
from chergui.engine import RuleEngine
from chergui.rules import build_rules
from chergui.sensor import SensorStats, run, watch
from chergui.sources import iter_chunks, parse_source

SOURCE_HELP = (
    "udp:HÔTE:PORT, tcp:HÔTE:PORT, file:CHEMIN ou capture:INTERFACE:PORTS "
    "(ex. udp:0.0.0.0:14560, capture:any:14551-14554)"
)
DEDUP_HELP = (
    "écarte les trames identiques vues il y a moins de N secondes "
    "(utile avec capture:, où un message diffusé est capturé une fois par copie)"
)


def build_parser() -> argparse.ArgumentParser:
    """Construit l'analyseur d'arguments de la commande ``chergui``."""
    parser = argparse.ArgumentParser(
        prog="chergui",
        description="Capteur passif de détection d'intrusions MAVLink.",
    )
    parser.add_argument("--version", action="version", version=f"chergui {__version__}")
    commands = parser.add_subparsers(dest="command")
    listen = commands.add_parser(
        "listen",
        help="écoute passivement un flux MAVLink et écrit une ligne JSON par message",
    )
    listen.add_argument("--source", required=True, help=SOURCE_HELP)
    listen.add_argument("--dedup-window", type=float, default=0.0, metavar="N", help=DEDUP_HELP)
    watch_cmd = commands.add_parser(
        "watch",
        help="applique les règles de détection et écrit une ligne JSON par alerte",
    )
    watch_cmd.add_argument("--source", required=True, help=SOURCE_HELP)
    watch_cmd.add_argument("--dedup-window", type=float, default=0.0, metavar="N", help=DEDUP_HELP)
    watch_cmd.add_argument("--config", required=True, help="fichier YAML de la flotte")
    watch_cmd.add_argument(
        "--alerts-file", help="fichier où ajouter aussi les alertes (ex. lu par Wazuh)"
    )
    return parser


def _execute(source: str, loop: Callable[..., SensorStats], stats: SensorStats) -> int:
    """Ouvre la source, lance la boucle et traduit les erreurs en codes de sortie."""
    try:
        spec = parse_source(source)
    except ValueError as error:
        print(f"chergui : {error}", file=sys.stderr)
        return 2
    try:
        loop(iter_chunks(spec), stats)
    except KeyboardInterrupt:
        pass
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


def _listen(source: str, dedup_window_s: float = 0.0) -> int:
    """Commande ``listen`` : les messages vont sur stdout, le bilan sur stderr."""
    stats = SensorStats()
    code = _execute(
        source,
        lambda chunks, st: run(chunks, sys.stdout, stats=st, dedup_window_s=dedup_window_s),
        stats,
    )
    if code == 0:
        print(
            f"chergui : {stats.messages} messages, {stats.bad_frames} fragments invalides",
            file=sys.stderr,
        )
    return code


def _watch(
    source: str, config_path: str, alerts_file: str | None, dedup_window_s: float = 0.0
) -> int:
    """Commande ``watch`` : les alertes vont sur stdout (et dans le fichier demandé)."""
    try:
        engine = _build_engine(config_path)
    except ConfigError as error:
        print(f"chergui : configuration invalide : {error}", file=sys.stderr)
        return 2
    stats = SensorStats()
    with contextlib.ExitStack() as stack:
        outputs = [sys.stdout]
        if alerts_file:
            try:
                outputs.append(stack.enter_context(open(alerts_file, "a", encoding="utf-8")))
            except OSError as error:
                print(f"chergui : fichier d'alertes inaccessible ({error})", file=sys.stderr)
                return 1
        code = _execute(
            source,
            lambda chunks, st: watch(
                chunks, engine, outputs, stats=st, dedup_window_s=dedup_window_s
            ),
            stats,
        )
    if code == 0:
        print(
            f"chergui : {stats.messages} messages, {stats.alerts} alertes "
            f"({engine.stats.suppressed} répétitions tues), "
            f"{stats.bad_frames} fragments invalides, {stats.duplicates} doublons écartés",
            file=sys.stderr,
        )
    return code


def _build_engine(config_path: str) -> RuleEngine:
    """Charge la configuration et prépare le moteur de règles."""
    fleet = load_config(config_path)
    return RuleEngine(build_rules(fleet), fleet.cooldown_s)


def main(argv: list[str] | None = None) -> int:
    """Lance la commande ``chergui`` et renvoie le code de sortie."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "listen":
        return _listen(args.source, args.dedup_window)
    if args.command == "watch":
        return _watch(args.source, args.config, args.alerts_file, args.dedup_window)
    parser.print_help()
    return 0

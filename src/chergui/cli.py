"""Point d'entrée en ligne de commande de Chergui."""

import argparse
import os
import sys

from chergui import __version__
from chergui.sensor import SensorStats, run
from chergui.sources import iter_chunks, parse_source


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
    listen.add_argument(
        "--source",
        required=True,
        help="udp:HÔTE:PORT, tcp:HÔTE:PORT ou file:CHEMIN (ex. udp:0.0.0.0:14560)",
    )
    return parser


def _listen(source: str) -> int:
    """Lance l'écoute ; les messages vont sur stdout, le bilan sur stderr."""
    try:
        spec = parse_source(source)
    except ValueError as error:
        print(f"chergui : {error}", file=sys.stderr)
        return 2
    stats = SensorStats()
    try:
        run(iter_chunks(spec), sys.stdout, stats=stats)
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
    print(
        f"chergui : {stats.messages} messages, {stats.bad_frames} fragments invalides",
        file=sys.stderr,
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    """Lance la commande ``chergui`` et renvoie le code de sortie."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "listen":
        return _listen(args.source)
    parser.print_help()
    return 0

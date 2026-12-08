"""Point d'entrée en ligne de commande de Chergui."""

import argparse

from chergui import __version__


def build_parser() -> argparse.ArgumentParser:
    """Construit l'analyseur d'arguments de la commande ``chergui``."""
    parser = argparse.ArgumentParser(
        prog="chergui",
        description="Capteur passif de détection d'intrusions MAVLink.",
    )
    parser.add_argument("--version", action="version", version=f"chergui {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Lance la commande ``chergui`` et renvoie le code de sortie."""
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0

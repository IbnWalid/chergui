"""Chergui : capteur passif de détection d'intrusions pour flottes de drones MAVLink.

Le capteur observe et alerte. Il n'émet jamais de message MAVLink.

La version n'est écrite qu'à un endroit, ``pyproject.toml`` ; elle est lue ici dans
les métadonnées du paquet installé (``uv sync`` installe le projet, l'image Docker
aussi).
"""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("chergui")
except PackageNotFoundError:  # code lancé sans installation (copie brute de src/)
    __version__ = "0+inconnue"

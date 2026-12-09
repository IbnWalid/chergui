"""Sources de trafic MAVLink en lecture seule : UDP, TCP ou fichier brut.

Chaque source produit des blocs d'octets bruts. Le capteur ouvre lui-même ses
sockets et n'y écrit jamais : il n'existe dans ce module aucun chemin
d'émission vers un drone.

Formats acceptés pour ``--source`` :

- ``udp:HÔTE:PORT``  écoute UDP (ex. ``udp:0.0.0.0:14560``, flux poussé par le routeur) ;
- ``tcp:HÔTE:PORT``  connexion TCP à un routeur, en lecture seule (ex. ``tcp:127.0.0.1:5760``) ;
- ``file:CHEMIN``    rejeu d'un enregistrement MAVLink brut (octets tels que reçus).
"""

import socket
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

CHUNK_SIZE = 65535
SCHEMES = ("udp", "tcp", "file")


@dataclass(frozen=True)
class SourceSpec:
    """Description d'une source analysée depuis la ligne de commande."""

    scheme: str
    target: str
    port: int | None = None


def parse_source(spec: str) -> SourceSpec:
    """Analyse une chaîne ``schéma:cible`` et renvoie un :class:`SourceSpec`.

    Lève ``ValueError`` avec un message clair si le format est invalide.
    """
    scheme, sep, rest = spec.partition(":")
    if not sep or scheme not in SCHEMES or not rest:
        raise ValueError(
            f"source invalide « {spec} » : attendu udp:HÔTE:PORT, tcp:HÔTE:PORT ou file:CHEMIN"
        )
    if scheme == "file":
        return SourceSpec(scheme, rest)
    host, sep, port_text = rest.rpartition(":")
    if not sep or not host or not port_text.isdigit() or not 0 < int(port_text) < 65536:
        raise ValueError(f"source invalide « {spec} » : hôte et port (1-65535) attendus")
    return SourceSpec(scheme, host, int(port_text))


def iter_chunks(spec: SourceSpec) -> Iterator[bytes]:
    """Produit les blocs d'octets reçus de la source, jusqu'à sa fin ou une interruption."""
    if spec.scheme == "file":
        yield from _iter_file(Path(spec.target))
    elif spec.scheme == "udp":
        yield from _iter_udp(spec.target, spec.port)
    else:
        yield from _iter_tcp(spec.target, spec.port)


def _iter_file(path: Path) -> Iterator[bytes]:
    """Lit un fichier d'octets MAVLink bruts par blocs."""
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_SIZE):
            yield chunk


def _iter_udp(host: str, port: int | None) -> Iterator[bytes]:
    """Écoute des datagrammes UDP ; la socket ne sert qu'à recevoir."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((host, port))
        while True:
            data, _sender = sock.recvfrom(CHUNK_SIZE)
            yield data


def _iter_tcp(host: str, port: int | None) -> Iterator[bytes]:
    """Lit un flux TCP ; le code ne fait que ``recv`` sur la socket.

    On ne ferme pas le sens d'écriture (``shutdown(SHUT_WR)``) : mavlink-router
    interprète ce FIN comme une déconnexion et coupe le flux (constaté dans le
    labo). Pour une écoute réellement unidirectionnelle, préférer la source UDP.
    """
    with socket.create_connection((host, port)) as sock:
        while data := sock.recv(CHUNK_SIZE):
            yield data

"""Sources de trafic MAVLink en lecture seule : UDP, TCP, capture réseau ou fichier.

Chaque source produit des blocs d'octets bruts. Le capteur ouvre lui-même ses
sockets et n'y écrit jamais : il n'existe dans ce module aucun chemin
d'émission vers un drone.

Formats acceptés pour ``--source`` :

- ``udp:HÔTE:PORT``  écoute UDP (ex. ``udp:0.0.0.0:14560``, flux poussé par le routeur) ;
- ``tcp:HÔTE:PORT``  connexion TCP à un routeur, en lecture seule (ex. ``tcp:127.0.0.1:5760``) ;
- ``file:CHEMIN``    rejeu d'un enregistrement MAVLink brut (octets tels que reçus) ;
- ``capture:INTERFACE:PORTS``  sonde réseau passive (port miroir / tap) : capture les
  datagrammes UDP IPv4 dont le port source OU destination est dans PORTS
  (ex. ``capture:any:14551-14554`` ou ``capture:eth0:14550,14555``). Socket
  ``AF_PACKET`` en réception seule ; exige la capacité ``CAP_NET_RAW``.

Pourquoi une capture : un routeur MAVLink ne transmet une commande adressée à un
drone qu'à ce drone. Un capteur branché comme un client du routeur ne voit donc
pas les commandes ; une sonde sur le segment réseau les voit (voir ADR-0005).
"""

import socket
import struct
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

CHUNK_SIZE = 65535
SCHEMES = ("udp", "tcp", "file", "capture")
ETH_P_ALL = 0x0003
ETH_P_IP = 0x0800
IPPROTO_UDP = 17
SOURCE_FORMATS = "udp:HÔTE:PORT, tcp:HÔTE:PORT, file:CHEMIN ou capture:INTERFACE:PORTS"


@dataclass(frozen=True)
class SourceSpec:
    """Description d'une source analysée depuis la ligne de commande."""

    scheme: str
    target: str
    port: int | None = None
    # Ports UDP retenus par une source « capture ».
    ports: frozenset[int] = frozenset()


def parse_source(spec: str) -> SourceSpec:
    """Analyse une chaîne ``schéma:cible`` et renvoie un :class:`SourceSpec`.

    Lève ``ValueError`` avec un message clair si le format est invalide.
    """
    scheme, sep, rest = spec.partition(":")
    if not sep or scheme not in SCHEMES or not rest:
        raise ValueError(f"source invalide « {spec} » : attendu {SOURCE_FORMATS}")
    if scheme == "file":
        return SourceSpec(scheme, rest)
    if scheme == "capture":
        interface, sep, ports_text = rest.partition(":")
        if not sep or not interface:
            raise ValueError(f"source invalide « {spec} » : capture:INTERFACE:PORTS attendu")
        return SourceSpec(scheme, interface, ports=parse_ports(ports_text, spec))
    host, sep, port_text = rest.rpartition(":")
    if not sep or not host or not port_text.isdigit() or not 0 < int(port_text) < 65536:
        raise ValueError(f"source invalide « {spec} » : hôte et port (1-65535) attendus")
    return SourceSpec(scheme, host, int(port_text))


Endpoint = tuple[str, int]
Flow = tuple[Endpoint, Endpoint]


class Datagram(bytes):
    """Charge utile UDP capturée, avec son chemin : ``flow = ((ip, port) source, destination)``.

    Sous-classe de ``bytes`` : le décodeur la traite comme n'importe quel bloc.
    Le chemin sert au dédoublonnage à distinguer la recopie normale d'un
    message par le routeur d'une répétition anormale (``sensor.Deduplicator``).
    """

    flow: Flow | None = None

    def __new__(cls, data: bytes, flow: Flow | None = None) -> "Datagram":
        """Crée le bloc et lui attache son chemin."""
        datagram = super().__new__(cls, data)
        datagram.flow = flow
        return datagram


def parse_ports(text: str, spec: str = "") -> frozenset[int]:
    """Analyse une liste de ports « 14550,14551-14554 » ; lève ValueError si invalide."""
    ports: set[int] = set()
    for part in text.split(","):
        low, _, high = part.partition("-")
        if not low.isdigit() or (high and not high.isdigit()):
            raise ValueError(f"source invalide « {spec} » : ports attendus (ex. 14550,14551-14554)")
        first, last = int(low), int(high or low)
        if not 0 < first <= last < 65536 or last - first > 1000:
            raise ValueError(f"source invalide « {spec} » : plage de ports 1-65535 (1000 au plus)")
        ports.update(range(first, last + 1))
    return frozenset(ports)


def udp_payload(packet: bytes, ports: frozenset[int]) -> Datagram | None:
    """Extrait la charge utile UDP d'un paquet IPv4 si l'un de ses ports est surveillé.

    Renvoie ``None`` pour tout autre paquet (non IPv4, non UDP, fragmenté,
    tronqué, ports non surveillés). Fonction pure : testable sans réseau.
    """
    if len(packet) < 20 or packet[0] >> 4 != 4:
        return None
    header_len = (packet[0] & 0x0F) * 4
    total_len = struct.unpack_from("!H", packet, 2)[0]
    flags_fragment = struct.unpack_from("!H", packet, 6)[0]
    if header_len < 20 or packet[9] != IPPROTO_UDP or flags_fragment & 0x3FFF:
        return None  # pas de l'UDP, ou fragment (MAVLink tient dans un datagramme)
    end = min(total_len, len(packet))
    if end < header_len + 8:
        return None
    src_port, dst_port, udp_len = struct.unpack_from("!HHH", packet, header_len)
    if src_port not in ports and dst_port not in ports:
        return None
    flow = (
        (socket.inet_ntoa(packet[12:16]), src_port),
        (socket.inet_ntoa(packet[16:20]), dst_port),
    )
    return Datagram(packet[header_len + 8 : min(header_len + udp_len, end)], flow)


OnOpen = Callable[[], None]


# Sans trafic pendant IDLE_S secondes, les sources réseau produisent un bloc VIDE :
# le capteur garde ainsi la main pour les règles qui agissent sur une absence
# (CHG-009, liaison perdue) et pour son propre signe de vie.
IDLE_S = 1.0


def _nothing() -> None:
    """Rappel par défaut : rien à faire une fois la source ouverte."""


def iter_chunks(spec: SourceSpec, on_open: OnOpen = _nothing) -> Iterator[bytes]:
    """Produit les blocs d'octets reçus de la source, jusqu'à sa fin ou une interruption.

    ``on_open`` est appelé une fois la source ouverte (socket créée et liée, ou
    fichier ouvert), **avant** le premier octet lu : c'est là que le capteur
    abandonne ses privilèges (``chergui.privileges``).
    """
    if spec.scheme == "file":
        yield from _iter_file(Path(spec.target), on_open)
    elif spec.scheme == "udp":
        yield from _iter_udp(spec.target, spec.port, on_open)
    elif spec.scheme == "capture":
        yield from _iter_capture(spec.target, spec.ports, on_open)
    else:
        yield from _iter_tcp(spec.target, spec.port, on_open)


def _iter_file(path: Path, on_open: OnOpen = _nothing) -> Iterator[bytes]:
    """Lit un fichier d'octets MAVLink bruts par blocs."""
    with path.open("rb") as handle:
        on_open()
        while chunk := handle.read(CHUNK_SIZE):
            yield chunk


def _iter_udp(host: str, port: int | None, on_open: OnOpen = _nothing) -> Iterator[bytes]:
    """Écoute des datagrammes UDP ; la socket ne sert qu'à recevoir."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((host, port))
        sock.settimeout(IDLE_S)
        on_open()
        while True:
            try:
                data, _sender = sock.recvfrom(CHUNK_SIZE)
            except TimeoutError:
                yield b""
                continue
            yield data


def _iter_tcp(host: str, port: int | None, on_open: OnOpen = _nothing) -> Iterator[bytes]:
    """Lit un flux TCP ; le code ne fait que ``recv`` sur la socket.

    On ne ferme pas le sens d'écriture (``shutdown(SHUT_WR)``) : mavlink-router
    interprète ce FIN comme une déconnexion et coupe le flux (constaté dans le
    labo). Pour une écoute réellement unidirectionnelle, préférer la source UDP.
    """
    with socket.create_connection((host, port)) as sock:
        sock.settimeout(IDLE_S)
        on_open()
        while True:
            try:
                data = sock.recv(CHUNK_SIZE)
            except TimeoutError:
                yield b""
                continue
            if not data:
                return
            yield data


def _iter_capture(
    interface: str, ports: frozenset[int], on_open: OnOpen = _nothing
) -> Iterator[bytes]:
    """Capture passive des datagrammes UDP (port miroir) ; la socket ne sert qu'à recevoir.

    ``SOCK_DGRAM`` : le noyau retire l'en-tête de liaison, on reçoit le paquet IP.
    ``ETH_P_ALL`` et non ``ETH_P_IP`` : Linux ne livre les paquets **sortants**
    qu'aux sockets ``ETH_P_ALL`` ; avec ``ETH_P_IP``, la sonde ne verrait que
    l'entrant (la télémétrie), pas les commandes que le routeur relaie vers les
    drones (constaté dans le labo). Le protocole est donc filtré ici.
    """
    with socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(ETH_P_ALL)) as sock:
        if interface != "any":
            sock.bind((interface, ETH_P_ALL))
        sock.settimeout(IDLE_S)
        on_open()  # CAP_NET_RAW n'est plus nécessaire à partir d'ici
        last_yield = time.monotonic()
        while True:
            try:
                packet, address = sock.recvfrom(CHUNK_SIZE)
            except TimeoutError:
                last_yield = time.monotonic()
                yield b""
                continue
            # Trafic non MAVLink seulement (ex. alertes vers le SIEM) : on rend
            # quand même la main régulièrement.
            if time.monotonic() - last_yield >= IDLE_S:
                last_yield = time.monotonic()
                yield b""
            if address[1] != ETH_P_IP:  # (interface, protocole, type de paquet, …)
                continue
            payload = udp_payload(packet, ports)
            if payload:
                last_yield = time.monotonic()
                yield payload

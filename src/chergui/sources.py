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
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

CHUNK_SIZE = 65535
# Tampon demandé au noyau pour la capture. Par défaut (208 Kio), une rafale pendant que
# le capteur calcule fait perdre des paquets : trous de séquence, fausses CHG-002 et
# CHG-006. Le noyau plafonne cette valeur (net.core.rmem_max), sans erreur.
CAPTURE_BUFFER = 4 << 20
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
    # Émetteur réseau du bloc, quand le chemin complet est inconnu (source « udp ») :
    # sépare les flux au décodage, sans rien changer au dédoublonnage.
    peer: Endpoint | None = None
    # Paquets que le noyau a jetés depuis le bloc précédent, faute de place (v0.7).
    lost: int = 0
    # Heure de capture lue dans un fichier ; None : l'heure est celle de la réception.
    captured_at: datetime | None = None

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


def udp_payload(packet: bytes, ports: frozenset[int] | None) -> Datagram | None:
    """Extrait la charge utile UDP d'un paquet IPv4 si l'un de ses ports est surveillé.

    Renvoie ``None`` pour tout autre paquet (non IPv4, non UDP, fragmenté,
    tronqué, ports non surveillés). ``ports`` à ``None`` : tous les ports, pour une capture
    déjà filtrée. Fonction pure : testable sans réseau.
    """
    if len(packet) < 20 or packet[0] >> 4 != 4:
        return None
    header_len = (packet[0] & 0x0F) * 4
    total_len = struct.unpack_from("!H", packet, 2)[0]
    flags_fragment = struct.unpack_from("!H", packet, 6)[0]
    if header_len < 20 or packet[9] != IPPROTO_UDP or flags_fragment & 0x3FFF:
        return None  # pas de l'UDP, ou fragment (recollé en amont par Reassembler)
    end = min(total_len, len(packet))
    if end < header_len + 8:
        return None
    src_port, dst_port, udp_len = struct.unpack_from("!HHH", packet, header_len)
    if ports is not None and src_port not in ports and dst_port not in ports:
        return None
    flow = (
        (socket.inet_ntoa(packet[12:16]), src_port),
        (socket.inet_ntoa(packet[16:20]), dst_port),
    )
    return Datagram(packet[header_len + 8 : min(header_len + udp_len, end)], flow)


class Reassembler:
    """Reconstitue les paquets IPv4 fragmentés, comme le fera le destinataire (v0.6.1).

    Un paquet découpé en fragments échappait au capteur alors que le drone, lui, le
    recevait entier. Mémoire bornée : ``MAX_PACKETS`` paquets en cours, ``MAX_BYTES``
    octets par paquet, ``TIMEOUT_S`` d'attente. Fragments qui se recouvrent : le
    premier reçu est gardé (les systèmes divergent sur ce point : angle mort documenté).
    """

    MAX_PACKETS = 64
    MAX_FRAGMENTS = 64
    MAX_BYTES = 4096  # une trame MAVLink fait 280 octets au plus
    TIMEOUT_S = 5.0

    def __init__(self) -> None:
        """Prépare une table vide."""
        self._partial: OrderedDict[bytes, dict] = OrderedDict()

    def add(self, packet: bytes, now: float) -> bytes | None:
        """Renvoie le paquet entier, ou ``None`` tant qu'il manque des fragments."""
        if len(packet) < 20 or packet[0] >> 4 != 4:
            return None
        flags_fragment = struct.unpack_from("!H", packet, 6)[0]
        if not flags_fragment & 0x3FFF:
            return packet
        header_len = (packet[0] & 0x0F) * 4
        end = min(struct.unpack_from("!H", packet, 2)[0], len(packet))
        offset = (flags_fragment & 0x1FFF) * 8
        data = packet[header_len:end]
        if packet[9] != IPPROTO_UDP or header_len < 20 or not data:
            return None
        if offset + len(data) > self.MAX_BYTES:
            return None
        key = packet[4:6] + packet[12:20]  # identification, source, destination
        entry = self._partial.get(key)
        if entry is None or now - entry["since"] > self.TIMEOUT_S:
            self._partial.pop(key, None)
            entry = self._partial[key] = {"since": now, "parts": {}, "header": None, "size": None}
            if len(self._partial) > self.MAX_PACKETS:
                self._partial.popitem(last=False)
        if len(entry["parts"]) < self.MAX_FRAGMENTS:
            entry["parts"].setdefault(offset, data)
        if offset == 0 and entry["header"] is None:
            entry["header"] = packet[:header_len]
        if not flags_fragment & 0x2000 and entry["size"] is None:  # dernier fragment
            entry["size"] = offset + len(data)
        return self._assemble(key, entry)

    def _assemble(self, key: bytes, entry: dict) -> bytes | None:
        """Recolle les fragments s'ils couvrent tout le paquet."""
        if entry["header"] is None or entry["size"] is None:
            return None
        body = b""
        for offset, data in sorted(entry["parts"].items()):
            if offset > len(body):
                return None  # trou
            body += data[len(body) - offset :]
        if len(body) < entry["size"]:
            return None
        del self._partial[key]
        body = body[: entry["size"]]
        header = bytearray(entry["header"])
        struct.pack_into("!H", header, 2, len(header) + len(body))
        struct.pack_into("!H", header, 6, 0)
        return bytes(header) + body


# Absents du module socket : niveau AF_PACKET et compteurs du noyau (linux/if_packet.h).
SOL_PACKET = 263
PACKET_STATISTICS = 6


def _idle_signal(sock: socket.socket) -> Datagram:
    """Bloc vide qui porte le nombre de paquets perdus depuis le signal précédent.

    Le noyau remet ses compteurs à zéro à chaque lecture. Sans cette mesure, un capteur
    débordé perd du trafic en silence et produit de fausses CHG-002 et CHG-006.
    """
    signal = Datagram(b"")
    _received, signal.lost = struct.unpack("II", sock.getsockopt(SOL_PACKET, PACKET_STATISTICS, 8))
    return signal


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
    """Lit une capture horodatée (.pcap, .tlog) ou un fichier d'octets MAVLink bruts.

    Octets bruts : aucune heure de capture. Tout le fichier porte celle de l'ouverture,
    pour que la durée de lecture ne passe jamais pour un silence du drone (v0.7).
    """
    from chergui import captures  # import tardif : captures dépend de ce module

    with path.open("rb") as handle:
        on_open()
        magic = handle.read(4)
        handle.seek(0) if handle.seekable() else None
        if magic in captures.PCAP_MAGICS or path.suffix == ".pcap":
            yield from captures.with_silences(captures.read_pcap(handle))
        elif path.suffix == ".tlog":
            yield from captures.with_silences(captures.read_tlog(handle))
        else:
            opened = datetime.now(UTC)
            pending = b"" if handle.seekable() else magic
            while data := pending or handle.read(CHUNK_SIZE):
                pending = b""
                chunk = Datagram(data)
                chunk.captured_at = opened
                yield chunk


def _iter_udp(host: str, port: int | None, on_open: OnOpen = _nothing) -> Iterator[bytes]:
    """Écoute des datagrammes UDP ; la socket ne sert qu'à recevoir."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((host, port))
        sock.settimeout(IDLE_S)
        on_open()
        while True:
            try:
                data, sender = sock.recvfrom(CHUNK_SIZE)
            except TimeoutError:
                yield b""
                continue
            datagram = Datagram(data)
            datagram.peer = sender
            yield datagram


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
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, CAPTURE_BUFFER)
        sock.settimeout(IDLE_S)
        on_open()  # CAP_NET_RAW n'est plus nécessaire à partir d'ici
        last_signal = time.monotonic()
        reassembler = Reassembler()
        while True:
            try:
                packet, address = sock.recvfrom(CHUNK_SIZE)
            except TimeoutError:
                last_signal = time.monotonic()
                yield _idle_signal(sock)
                continue
            # Une fois par seconde, même en plein trafic : relevé des pertes, et la main
            # est rendue s'il n'y a que du trafic non MAVLink (ex. alertes vers le SIEM).
            if time.monotonic() - last_signal >= IDLE_S:
                last_signal = time.monotonic()
                yield _idle_signal(sock)
            if address[1] != ETH_P_IP:  # (interface, protocole, type de paquet, …)
                continue
            whole = reassembler.add(packet, time.monotonic())
            payload = udp_payload(whole, ports) if whole else None
            if payload:
                yield payload

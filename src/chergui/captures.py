"""Lecture des captures horodatées, ``.pcap`` et ``.tlog`` (ADR-0014).

Un fichier d'octets bruts ne dit pas QUAND chaque trame est passée. Ces deux formats, si :

- ``.pcap`` (tcpdump, Wireshark) garde l'heure et le chemin de chaque datagramme UDP ;
- ``.tlog`` (MAVProxy, QGroundControl, Mission Planner) garde l'heure de chaque trame,
  sur 8 octets (µs depuis 1970, gros-boutiste), sans chemin.

Chaque bloc porte son heure de capture (``Datagram.captured_at``) : les règles mesurent
alors le temps du vol, pas celui de la lecture. Pendant un silence, des blocs vides sont
intercalés chaque seconde, comme le font les sources réseau, pour les règles qui
agissent sur une absence (CHG-009). Lecture seule, sans dépendance ajoutée.
"""

import struct
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import BinaryIO

from chergui.sources import ETH_P_IP, IDLE_S, Datagram, Reassembler, udp_payload

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MAX_IDLE_SIGNALS = 3600  # par silence : une heure absurde ne bloque pas la lecture
# Entiers magiques d'un .pcap, tels que lus octet par octet → (ordre des octets, unités/s).
PCAP_MAGICS = {
    b"\xd4\xc3\xb2\xa1": ("<", 1_000_000),
    b"\xa1\xb2\xc3\xd4": (">", 1_000_000),
    b"\x4d\x3c\xb2\xa1": ("<", 1_000_000_000),
    b"\xa1\xb2\x3c\x4d": (">", 1_000_000_000),
}
# Type de lien → (position du protocole, début du paquet IP). None : IP sans en-tête.
LINK_TYPES: dict[int, tuple[int | None, int]] = {
    1: (12, 14),  # Ethernet
    101: (None, 0),  # IP brut
    113: (14, 16),  # Linux « cooked » (tcpdump -i any)
    276: (0, 20),  # Linux « cooked » v2
}
MAX_PACKET = 1 << 18
TLOG_PEER = ("tlog", 0)  # chaque entrée est une trame entière : décodée comme un datagramme


def at(microseconds: int) -> datetime | None:
    """Convertit des µs depuis 1970 en date UTC ; ``None`` si la date est impossible."""
    try:
        return EPOCH + timedelta(microseconds=microseconds)
    except OverflowError:
        return None


def with_silences(blocks: Iterator[Datagram]) -> Iterator[Datagram]:
    """Intercale un bloc vide par seconde de silence ; le temps ne recule jamais."""
    previous: datetime | None = None
    step = timedelta(seconds=IDLE_S)
    for block in blocks:
        if previous is not None:
            block.captured_at = max(block.captured_at, previous)
            idle_at = previous + step
            for _ in range(MAX_IDLE_SIGNALS):
                if idle_at >= block.captured_at:
                    break
                signal = Datagram(b"")
                signal.captured_at = idle_at
                yield signal
                idle_at += step
        previous = block.captured_at
        yield block


def read_pcap(handle: BinaryIO) -> Iterator[Datagram]:
    """Produit les datagrammes UDP IPv4 d'un ``.pcap`` ; lève ``OSError`` s'il est illisible."""
    head = handle.read(24)
    if len(head) < 24 or head[:4] not in PCAP_MAGICS:
        raise OSError("en-tête .pcap absent ou incomplet")
    order, unit = PCAP_MAGICS[head[:4]]
    link = struct.unpack(order + "I", head[20:24])[0] & 0xFFFF
    if link not in LINK_TYPES:
        raise OSError(f".pcap : type de lien {link} non géré (gérés : {sorted(LINK_TYPES)})")
    protocol_at, ip_at = LINK_TYPES[link]
    reassembler = Reassembler()
    while len(record := handle.read(16)) == 16:
        seconds, fraction, size, _original = struct.unpack(order + "IIII", record)
        if size > MAX_PACKET:
            return  # longueur impossible : fichier corrompu, la suite n'est plus lisible
        packet = handle.read(size)
        if len(packet) < size:
            return
        if protocol_at is not None:
            if packet[protocol_at : protocol_at + 2] != struct.pack("!H", ETH_P_IP):
                continue
            packet = packet[ip_at:]
        whole = reassembler.add(packet, seconds + fraction / unit)
        payload = udp_payload(whole, None) if whole else None
        if payload:
            payload.captured_at = at(seconds * 1_000_000 + fraction * 1_000_000 // unit)
            yield payload


def read_tlog(handle: BinaryIO) -> Iterator[Datagram]:
    """Produit les trames d'un ``.tlog`` ; se recale octet par octet après une entrée abîmée."""
    position = 0
    while True:
        handle.seek(position)
        head = handle.read(8 + 3)
        if len(head) < 11:
            return
        magic, length, flags = head[8], head[9], head[10]
        if magic == 0xFE:
            size = 8 + length
        elif magic == 0xFD:
            size = 12 + length + (13 if flags & 1 else 0)
        else:
            position += 1
            continue
        handle.seek(position + 8)
        frame = handle.read(size)
        when = at(struct.unpack(">Q", head[:8])[0])
        if len(frame) < size or when is None:
            position += 1
            continue
        block = Datagram(frame)
        block.captured_at, block.peer = when, TLOG_PEER
        yield block
        position += 8 + size

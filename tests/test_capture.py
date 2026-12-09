"""Tests de la source « capture » (analyse des paquets, sans réseau) et du dédoublonnage."""

import struct
from datetime import timedelta

import pytest
from conftest import FIXED_TIME, make_heartbeat

from chergui.sensor import Deduplicator, SensorStats, iter_messages
from chergui.sources import SourceSpec, parse_ports, parse_source, udp_payload

PORTS = frozenset({14551, 14552})


def ipv4_udp(payload: bytes, src_port=14551, dst_port=40000, proto=17, flags_fragment=0) -> bytes:
    """Fabrique un paquet IPv4 + UDP minimal (sommes de contrôle non vérifiées par le capteur)."""
    udp = struct.pack("!HHHH", src_port, dst_port, 8 + len(payload), 0) + payload
    total = 20 + len(udp)
    header = struct.pack(
        "!BBHHHBBH4s4s",
        0x45,
        0,
        total,
        0,
        flags_fragment,
        64,
        proto,
        0,
        b"\xac\x1c\x00\x0a",
        b"\xac\x1c\x00\x15",
    )
    return header + udp


def test_parse_capture_source():
    assert parse_source("capture:any:14551-14553,14560") == SourceSpec(
        "capture", "any", ports=frozenset({14551, 14552, 14553, 14560})
    )
    assert parse_source("capture:eth0:5760").target == "eth0"


@pytest.mark.parametrize(
    "text",
    [
        "capture:",
        "capture:any",
        "capture::14550",
        "capture:any:",
        "capture:any:abc",
        "capture:any:9-1",
        "capture:any:1-5000",
    ],
)
def test_invalid_capture_sources(text):
    with pytest.raises(ValueError, match="source invalide"):
        parse_source(text)


def test_parse_ports():
    assert parse_ports("1,3-5") == {1, 3, 4, 5}


def test_udp_payload_on_watched_source_or_destination_port():
    frame = make_heartbeat()
    assert udp_payload(ipv4_udp(frame, src_port=14551), PORTS) == frame
    assert udp_payload(ipv4_udp(frame, src_port=50000, dst_port=14552), PORTS) == frame


@pytest.mark.parametrize(
    "packet",
    [
        ipv4_udp(b"x", src_port=1, dst_port=2),  # ports non surveillés
        ipv4_udp(b"x", proto=6),  # TCP
        ipv4_udp(b"x", flags_fragment=0x2000),  # fragment (MF)
        ipv4_udp(b"x", flags_fragment=0x0010),  # fragment (décalage)
        b"\x60" + bytes(60),  # IPv6
        b"\x45\x00",  # tronqué
        ipv4_udp(b"x")[:24],  # en-tête UDP incomplet
    ],
)
def test_udp_payload_ignores_other_packets(packet):
    assert udp_payload(packet, PORTS) is None


def test_udp_payload_never_reads_past_ip_total_length():
    packet = ipv4_udp(b"abc") + b"remplissage-ethernet"
    assert udp_payload(packet, PORTS) == b"abc"


def test_deduplicator_window():
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat()
    assert not dedup.is_duplicate(frame, FIXED_TIME)
    assert dedup.is_duplicate(frame, FIXED_TIME + timedelta(seconds=1))
    assert not dedup.is_duplicate(frame, FIXED_TIME + timedelta(seconds=3.5))


def test_deduplicator_is_bounded():
    dedup = Deduplicator(window_s=60, max_entries=10)
    for i in range(50):
        dedup.is_duplicate(bytes([i]), FIXED_TIME)
    assert len(dedup._seen) == 10


def test_iter_messages_drops_router_copies_but_keeps_distinct_frames(fixed_clock):
    """Un HEARTBEAT recopié vers 3 drones est capturé 3 fois : on n'en garde qu'un."""
    first, second = make_heartbeat(255), make_heartbeat(1)
    stats = SensorStats()
    chunks = [first, first, first, second, first]
    kept = list(iter_messages(chunks, fixed_clock, stats, dedup_window_s=2))
    assert [m.get_srcSystem() for m, _ in kept] == [255, 1]
    assert (stats.messages, stats.duplicates) == (2, 3)


def test_iter_messages_without_dedup_keeps_everything(fixed_clock):
    frame = make_heartbeat()
    assert len(list(iter_messages([frame, frame], fixed_clock))) == 2

"""Tests de la source « capture » (analyse des paquets, sans réseau) et du dédoublonnage."""

import struct
from datetime import timedelta

import pytest
from conftest import FIXED_TIME, make_heartbeat

from chergui.sensor import Deduplicator, SensorStats, iter_messages
from chergui.sources import Datagram, SourceSpec, parse_ports, parse_source, udp_payload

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


DRONE1 = ("172.28.0.21", 40001)
DRONE2 = ("172.28.0.22", 40002)
DRONE3 = ("172.28.0.23", 40003)
ROUTER1 = ("172.28.0.10", 14551)
ROUTER2 = ("172.28.0.10", 14552)
ROUTER3 = ("172.28.0.10", 14553)


def test_deduplicator_window():
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat()
    assert dedup.classify(frame, FIXED_TIME) is None
    assert dedup.classify(frame, FIXED_TIME + timedelta(seconds=1)) == "abnormal"
    assert dedup.classify(frame, FIXED_TIME + timedelta(seconds=3.5)) is None


def test_identical_frame_after_seq_wrap_is_a_new_emission():
    """Démo, scénario 4 : drone immobile, débit relevé par la station sol (≈ 150 trames/s).
    seq fait le tour en 1,7 s ; la trame SIMSTATE revient identique octet pour octet.
    Après 255 autres trames distinctes du même émetteur, ce n'est pas une répétition."""
    dedup = Deduplicator(window_s=2)
    simstate = make_heartbeat(seq=7)
    assert dedup.classify(simstate, FIXED_TIME, (DRONE1, ROUTER1)) is None
    for seq in range(8, 8 + 255):
        other = make_heartbeat(seq=seq % 256, custom_mode=1)
        dedup.classify(other, FIXED_TIME + timedelta(seconds=1), (DRONE1, ROUTER1))
    later = FIXED_TIME + timedelta(seconds=1.76)
    assert dedup.classify(simstate, later, (DRONE1, ROUTER1)) is None
    assert dedup.classify(simstate, later, (ROUTER2, DRONE2)) == "expected"


def test_identical_frame_before_seq_wrap_is_still_abnormal():
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat(seq=7)
    dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1))
    for seq in range(8, 8 + 200):  # 200 trames seulement : seq n'a pas fait le tour
        dedup.classify(make_heartbeat(seq=seq, custom_mode=1), FIXED_TIME, (DRONE1, ROUTER1))
    assert dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1)) == "abnormal"


def test_other_emitters_do_not_count_toward_the_seq_cycle():
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat(1, seq=7)
    dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1))
    for seq in range(300):
        dedup.classify(make_heartbeat(2, seq=seq % 256, custom_mode=seq // 256), FIXED_TIME)
    assert dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1)) == "abnormal"


def test_deduplicator_is_bounded():
    dedup = Deduplicator(window_s=60, max_entries=10)
    for i in range(50):
        dedup.classify(bytes([i]), FIXED_TIME)
    assert len(dedup._seen) == 10


def test_router_fan_out_is_expected():
    """drone1 → routeur, puis routeur → drone2 et drone3 : recopies normales."""
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat()
    assert dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1)) is None
    assert dedup.classify(frame, FIXED_TIME, (ROUTER2, DRONE2)) == "expected"
    assert dedup.classify(frame, FIXED_TIME, (ROUTER3, DRONE3)) == "expected"


def test_same_path_twice_is_abnormal():
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat()
    dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1))
    assert dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1)) == "abnormal"
    dedup.classify(frame, FIXED_TIME, (ROUTER2, DRONE2))
    assert dedup.classify(frame, FIXED_TIME, (ROUTER2, DRONE2)) == "abnormal"


def test_same_frame_from_a_third_party_is_abnormal():
    """drone3 renvoie au routeur une trame de drone1 : rejeu par un tiers."""
    dedup = Deduplicator(window_s=2)
    frame = make_heartbeat()
    dedup.classify(frame, FIXED_TIME, (DRONE1, ROUTER1))
    assert dedup.classify(frame, FIXED_TIME, (DRONE3, ROUTER3)) == "abnormal"


def test_iter_messages_counts_copies_and_yields_abnormal_repeats(fixed_clock):
    frame, other = make_heartbeat(1), make_heartbeat(2)
    chunks = [
        Datagram(frame, (DRONE1, ROUTER1)),
        Datagram(frame, (ROUTER2, DRONE2)),  # recopie attendue : écartée
        Datagram(other, (DRONE2, ROUTER2)),
        Datagram(frame, (DRONE1, ROUTER1)),  # même chemin : répétition anormale
    ]
    stats = SensorStats()
    items = list(iter_messages(chunks, fixed_clock, stats, dedup_window_s=2))
    assert [(i.message.get_srcSystem(), i.repeat_of is not None) for i in items] == [
        (1, False),
        (2, False),
        (1, True),
    ]
    assert (stats.messages, stats.expected_copies, stats.abnormal_repeats) == (2, 1, 1)
    assert stats.duplicates == 2


def test_iter_messages_without_flow_treats_repeats_as_abnormal(fixed_clock):
    frame = make_heartbeat()
    stats = SensorStats()
    items = list(iter_messages([frame, frame, frame], fixed_clock, stats, dedup_window_s=2))
    assert [i.repeat_of is not None for i in items] == [False, True, True]
    assert stats.abnormal_repeats == 2


def test_iter_messages_without_dedup_keeps_everything(fixed_clock):
    frame = make_heartbeat()
    assert len(list(iter_messages([frame, frame], fixed_clock))) == 2


def test_captured_payload_carries_its_flow():
    datagram = udp_payload(ipv4_udp(make_heartbeat(), src_port=14551, dst_port=40000), PORTS)
    assert datagram.flow == (("172.28.0.10", 14551), ("172.28.0.21", 40000))


def test_cli_warns_when_capture_runs_without_dedup(monkeypatch, capsys):
    from chergui.cli import main

    monkeypatch.setattr("chergui.cli.iter_chunks", lambda spec, on_open: iter(()))
    assert main(["listen", "--source", "capture:any:14550"]) == 0
    assert "sans --dedup-window" in capsys.readouterr().err


def test_capture_asks_for_a_large_kernel_buffer(monkeypatch):
    """Labo : 1,3 % de paquets perdus avec le tampon par défaut, d'où de fausses CHG-002/006."""
    from chergui import sources

    options = []

    class FakeSocket:
        """Socket de capture factice : note ses réglages, ne reçoit rien."""

        def __init__(self, *_args):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return None

        def bind(self, _address):
            pass

        def settimeout(self, _seconds):
            pass

        def setsockopt(self, *option):
            options.append(option)

        def getsockopt(self, level, option, _size):
            assert (level, option) == (sources.SOL_PACKET, sources.PACKET_STATISTICS)
            return struct.pack("II", 1000, 12)  # reçus, perdus depuis la dernière lecture

        def recvfrom(self, _size):
            raise TimeoutError

    monkeypatch.setattr(sources.socket, "socket", FakeSocket)
    signal = next(sources.iter_chunks(parse_source("capture:any:14551")))
    assert signal == b""
    assert signal.lost == 12  # pertes du noyau remontées au capteur (v0.7)
    wanted = (sources.socket.SOL_SOCKET, sources.socket.SO_RCVBUF, sources.CAPTURE_BUFFER)
    assert wanted in options
    assert sources.CAPTURE_BUFFER >= 1 << 20

"""Tests des sources : analyse de ``--source`` et lecture fichier / UDP."""

import io
import json
import os
import socket
import struct
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, make_heartbeat
from test_capture import ipv4_udp

from chergui.cli import main
from chergui.config import load_config
from chergui.engine import RuleEngine
from chergui.rules.link_lost import LinkLost
from chergui.sensor import watch
from chergui.sources import SourceSpec, iter_chunks, parse_source


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("udp:0.0.0.0:14560", SourceSpec("udp", "0.0.0.0", 14560)),  # noqa: S104 (simple chaîne analysée)
        ("tcp:127.0.0.1:5760", SourceSpec("tcp", "127.0.0.1", 5760)),
        ("tcp:routeur.lab:5760", SourceSpec("tcp", "routeur.lab", 5760)),
        ("file:captures/vol.bin", SourceSpec("file", "captures/vol.bin")),
        ("file:/data/a:b.bin", SourceSpec("file", "/data/a:b.bin")),
    ],
)
def test_parse_source_valid(text, expected):
    assert parse_source(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "udp",
        "udp:",
        "serial:/dev/ttyUSB0",
        "udp:14560",
        "tcp:hote:0",
        "tcp:hote:70000",
        "udp:hote:abc",
        "file:",
    ],
)
def test_parse_source_invalid(text):
    with pytest.raises(ValueError, match="source invalide"):
        parse_source(text)


def test_file_source_returns_all_bytes(tmp_path):
    data = make_heartbeat() * 5000  # plus grand qu'un bloc de lecture
    path = tmp_path / "capture.bin"
    path.write_bytes(data)
    assert b"".join(iter_chunks(parse_source(f"file:{path}"))) == data


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_udp_source_receives_datagrams():
    """Simule le routeur du labo : un datagramme local doit ressortir tel quel."""
    port = _free_udp_port()
    frame = make_heartbeat()
    received = []
    chunks = iter_chunks(parse_source(f"udp:127.0.0.1:{port}"))
    reader = threading.Thread(target=lambda: received.append(next(chunks)), daemon=True)
    reader.start()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as router:
        # On réémet tant que le capteur n'a pas encore ouvert sa socket.
        for _ in range(50):
            router.sendto(frame, ("127.0.0.1", port))
            reader.join(timeout=0.1)
            if received:
                break
    assert received == [frame]


# --- captures horodatées : heure de capture, pas de lecture (v0.7) ------------------

FLEET = load_config(Path(__file__).parent.parent / "lab" / "fleet.yaml")
T0 = FIXED_TIME.timestamp()


def beats(until: dict[int, range]):
    """(secondes, trame) : un HEARTBEAT par seconde et par drone, aux secondes données."""
    events = [
        (t, make_heartbeat(sysid, seq=t % 256)) for sysid, secs in until.items() for t in secs
    ]
    return sorted(events, key=lambda e: e[0])


def write_tlog(path, events):
    """Écrit un .tlog : heure en µs (8 octets, gros-boutiste) puis la trame."""
    path.write_bytes(b"".join(struct.pack(">Q", round((T0 + t) * 1e6)) + f for t, f in events))


def write_pcap(path, events, link=101, order="<", nano=False):
    """Écrit un .pcap de datagrammes UDP IPv4 (port source 14551)."""
    prefix = {101: b"", 1: bytes(12) + b"\x08\x00", 113: bytes(14) + b"\x08\x00"}
    prefix[276] = b"\x08\x00" + bytes(18)
    unit = 1_000_000_000 if nano else 1_000_000
    out = struct.pack(
        order + "IHHiIII", 0xA1B23C4D if nano else 0xA1B2C3D4, 2, 4, 0, 0, 65535, link
    )
    for t, frame in events:
        packet = prefix[link] + ipv4_udp(frame, src_port=14551)
        seconds, micros = divmod(round((T0 + t) * 1e6), 1_000_000)
        fraction = micros * unit // 1_000_000
        out += struct.pack(order + "IIII", seconds, fraction, len(packet), len(packet)) + packet
    path.write_bytes(out)


def offline(path):
    """Alertes du capteur sur un fichier, avec une horloge de lecture volontairement absurde."""
    out = io.StringIO()
    engine = RuleEngine([LinkLost(FLEET)], cooldown_s=0)
    reading = iter(datetime(2099, 1, 1, tzinfo=UTC) + timedelta(days=d) for d in range(100_000))
    watch(iter_chunks(parse_source(f"file:{path}")), engine, [out], lambda: next(reading))
    return [json.loads(line) for line in out.getvalue().splitlines()]


ALWAYS = range(60)
SILENT = [*range(20), *range(45, 60)]  # 25 s de silence


@pytest.mark.parametrize("write, name", [(write_tlog, "vol.tlog"), (write_pcap, "vol.pcap")])
def test_link_lost_offline_uses_capture_time(tmp_path, write, name):
    path = tmp_path / name
    write(path, beats({1: ALWAYS, 2: SILENT, 3: ALWAYS}))
    lost, back = offline(path)
    assert (lost["evidence"]["state"], back["evidence"]["state"]) == ("lost", "restored")
    assert lost["sysid"] == back["sysid"] == 2
    seen = datetime.fromisoformat(lost["timestamp"])
    assert 10 <= (seen - FIXED_TIME).total_seconds() - 19 <= 11.1  # dernier HEARTBEAT à 19 s
    assert back["evidence"]["silence_s"] == 26


@pytest.mark.parametrize("write, name", [(write_tlog, "vol.tlog"), (write_pcap, "vol.pcap")])
def test_link_lost_offline_when_the_whole_capture_is_silent(tmp_path, write, name):
    """Plus aucun paquet pendant 25 s : l'horloge de la capture avance quand même."""
    path = tmp_path / name
    write(path, beats({1: SILENT, 2: SILENT, 3: SILENT}))
    assert sorted((a["sysid"], a["evidence"]["state"]) for a in offline(path)) == [
        (sysid, state) for sysid in (1, 2, 3) for state in ("lost", "restored")
    ]


def test_raw_file_has_no_clock(tmp_path):
    """Sans horodatage, aucune absence n'est mesurable : la durée de lecture ne compte pas."""
    path = tmp_path / "gros.bin"
    path.write_bytes(b"".join(f for _, f in beats({1: range(5000), 2: range(3), 3: range(3)})))
    assert path.stat().st_size > 65535  # lu en plusieurs blocs, « à des jours d'intervalle »
    assert offline(path) == []


@pytest.mark.parametrize("link", [101, 1, 113, 276])
@pytest.mark.parametrize("order", ["<", ">"])
@pytest.mark.parametrize("nano", [False, True])
def test_pcap_variants(tmp_path, link, order, nano):
    path = tmp_path / "x.pcap"
    write_pcap(path, beats({1: range(2)}), link, order, nano)
    chunks = [c for c in iter_chunks(parse_source(f"file:{path}")) if c]
    assert chunks == [make_heartbeat(1, seq=0), make_heartbeat(1, seq=1)]
    assert [c.captured_at for c in chunks] == [FIXED_TIME, FIXED_TIME + timedelta(seconds=1)]
    assert chunks[0].flow[0][1] == 14551


@pytest.mark.parametrize("write, name", [(write_tlog, "x.tlog"), (write_pcap, "x.pcap")])
def test_truncated_or_hostile_capture_does_not_crash(tmp_path, write, name):
    path = tmp_path / name
    write(path, beats({1: range(3)}))
    whole = path.read_bytes()
    for length in range(len(whole)):
        path.write_bytes(whole[:length])
        try:
            list(iter_chunks(parse_source(f"file:{path}")))
        except OSError as error:  # en-tête pcap absent ou incomplet : erreur explicite
            assert length < 24, error


def test_absurd_gap_does_not_loop_forever(tmp_path):
    """Deux trames à 60 ans d'écart : le nombre de signaux d'inactivité est borné."""
    path = tmp_path / "x.tlog"
    write_tlog(path, [(0, make_heartbeat(1)), (60 * 365 * 86400, make_heartbeat(1, seq=1))])
    assert len(list(iter_chunks(parse_source(f"file:{path}")))) < 5000


def test_time_going_backwards_is_held(tmp_path):
    path = tmp_path / "x.tlog"
    write_tlog(path, [(10, make_heartbeat(1)), (4, make_heartbeat(1, seq=1))])
    times = [c.captured_at for c in iter_chunks(parse_source(f"file:{path}")) if c]
    assert times == [FIXED_TIME + timedelta(seconds=10)] * 2


def test_unsupported_pcap_link_type_is_explained(tmp_path, capsys):
    path = tmp_path / "radio.pcap"
    path.write_bytes(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 127))
    assert main(["listen", "--source", f"file:{path}"]) == 1
    assert "127" in capsys.readouterr().err


def test_pcap_can_be_read_from_a_pipe(tmp_path):
    """Un tube ne se rembobine pas : l'en-tête lu pour reconnaître le format est conservé."""
    source, pipe = tmp_path / "x.pcap", tmp_path / "tube"
    write_pcap(source, beats({1: range(2)}))
    os.mkfifo(pipe)
    writer = threading.Thread(target=lambda: pipe.write_bytes(source.read_bytes()), daemon=True)
    writer.start()
    chunks = [bytes(c) for c in iter_chunks(parse_source(f"file:{pipe}")) if c]
    writer.join(5)
    assert chunks == [make_heartbeat(1, seq=0), make_heartbeat(1, seq=1)]

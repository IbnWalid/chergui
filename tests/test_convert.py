"""Tests des convertisseurs de jeux publics (fichiers fabriqués ici, aucun jeu versionné)."""

import struct
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mavlink

sys.path.insert(0, str(Path(__file__).parent.parent / "benchmark"))
import convert

from chergui.bench import evaluate, load_manifest
from chergui.decoder import FrameDecoder
from chergui.sources import iter_chunks, parse_source

HEADER = (
    "timestamp,ip,source_id,port,msg_id,msg_name,intent,payload_hex,session_id,"
    "honeypot_state,packet_rate\n"
)
ARM = struct.pack("<7fHBBB", 1, 0, 0, 0, 0, 0, 0, 400, 1, 1, 0).hex()
# Message « Location » : 45,5450519° N, 122,9722906° O, 6,5 m/s, cap 38 + 180 = 218°.
LOCATION = struct.pack(
    "<BBBBbiiHHHBBHBB", 0x10, 0x22, 38, 26, -2, 455450519, -1229722906,
    2100, 2200, 2060, 0x3A, 0x41, 6005, 2, 0,
)  # fmt: skip


def message(frame):
    (result,) = FrameDecoder().feed(bytes(frame))
    return result


def row(at, msg_id, name, intent, payload):
    return f"{at},x,x,14550,{msg_id},{name},{intent},{payload},s,s,1\n"


@pytest.fixture
def honey(tmp_path):
    path = tmp_path / "adaptive_data.csv"
    path.write_text(
        HEADER
        + row("2026-04-16T15:46:18.798959", 76, "COMMAND_LONG", "CONTROL", ARM)
        + row("2026-04-16T15:46:19.000001", "", "NON_MAVLINK_PROBE", "SCANNER", "")
        + row("2026-04-16T15:46:20.000000", 45, "MISSION_CLEAR_ALL", "RECON", "0101")
        + row("2026-04-16T15:46:21.000000", 149, "MALFORMED_149", "UNKNOWN", "00" * 168)
        + row("pas une date", 76, "COMMAND_LONG", "CONTROL", ARM)
        + row("2026-04-16T15:46:22.000000", 76, "COMMAND_LONG", "CONTROL", "zz")
    )
    return path


def test_mavhoney_rows_become_valid_frames(honey, tmp_path):
    """Trames relues par le capteur : type, champs et heure (à la µs) conservés."""
    out = tmp_path / "x.tlog"
    assert convert.main(["mavhoney", str(honey), str(out)]) == 0
    chunks = [c for c in iter_chunks(parse_source(f"file:{out}")) if c]
    messages = [message(c) for c in chunks]
    assert [m.get_type() for m in messages] == ["COMMAND_LONG", "MISSION_CLEAR_ALL"]
    assert (messages[0].command, messages[0].param1, messages[0].target_system) == (400, 1, 1)
    assert chunks[0].captured_at == datetime(2026, 4, 16, 15, 46, 18, 798959, tzinfo=UTC)
    assert {m.get_srcSystem() for m in messages} == {convert.ASSUMED_SYSID}


def test_mavhoney_labels_are_the_authors_not_ours(honey):
    """MISSION_CLEAR_ALL est étiqueté RECON par les auteurs : il n'est pas requalifié."""
    events = convert.mavhoney_events(convert.read_mavhoney(honey))
    assert [e["note"] for e in events] == ["COMMAND_LONG"]
    assert events[0]["start"] == "2026-04-16T15:46:18.798959+00:00"


BEACON = b"\x80\x00" + bytes(70) + b"\xdd\x50\xfa\x0b\xbc\x0d\x07"
NAN = bytes(30) + b"\x88\x69\x19\x9d\x92\x09\x01\x00\x10\x35\x07"
BLUETOOTH = bytes(20) + b"\x1e\x16\xfa\xff\x0d\x07"
NORDIC = bytes(8) + b"\x01" + BLUETOOTH  # en-tête du sniffer, CRC valide
GROUP = bytes([0xF0, 25, 3]) + bytes(25) + LOCATION + b"\x40" + bytes(24)


@pytest.mark.parametrize(
    "packet", [BEACON + GROUP, NAN + GROUP, BLUETOOTH + GROUP, BLUETOOTH + LOCATION]
)
def test_location_found_in_each_transport(packet):
    assert convert.odid_locations(packet) == [LOCATION]
    for length in range(len(packet)):  # paquet tronqué : jamais d'exception
        convert.odid_locations(packet[:length])


def test_location_fields_are_translated():
    m = convert.location_message(LOCATION)
    assert (m.latitude, m.longitude) == (455450519, -1229722906)
    assert (m.status, m.direction, m.speed_horizontal, m.speed_vertical) == (2, 21800, 650, -100)
    assert (m.altitude_barometric, m.altitude_geodetic, m.height) == (50, 100, 30)
    assert (m.horizontal_accuracy, m.vertical_accuracy) == (10, 3)
    assert (m.barometer_accuracy, m.speed_accuracy) == (4, 1)
    assert m.timestamp == pytest.approx(600.5)


def pcapng(packets):
    """Fichier pcapng minimal : section, interface (ns), paquets."""

    def block(kind, body):
        body += bytes(-len(body) % 4)
        size = struct.pack("<I", len(body) + 12)
        return struct.pack("<I", kind) + size + body + size

    out = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    out += block(1, struct.pack("<HHI", 272, 0, 0) + struct.pack("<HHB3x", 9, 1, 9) + bytes(4))
    for at_us, packet in packets:
        ticks = at_us * 1000
        head = struct.pack("<IIIII", 0, ticks >> 32, ticks & 0xFFFFFFFF, len(packet), len(packet))
        out += block(6, head + packet)
    return out


def pcap(packets):
    out = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 127)
    for at_us, packet in packets:
        out += struct.pack("<IIII", *divmod(at_us, 1_000_000), len(packet), len(packet)) + packet
    return out


@pytest.mark.parametrize("build", [pcap, pcapng])
def test_odid_capture_end_to_end(tmp_path, build):
    source, out = tmp_path / "radio", tmp_path / "x.tlog"
    at = 1_620_849_805_593_162
    good = (NORDIC if build is pcapng else BEACON) + GROUP
    source.write_bytes(build([(at, good), (at + 500_000, b"rien d'utile")]))
    assert convert.main(["odid", str(source), str(out)]) == 0
    (chunk,) = [c for c in iter_chunks(parse_source(f"file:{out}")) if c]
    located = message(chunk)
    assert isinstance(located, mavlink.MAVLink_open_drone_id_location_message)
    assert located.latitude == 455450519
    assert convert.to_us(chunk.captured_at) == at


def test_unreadable_sources_are_explained(tmp_path, capsys):
    bad = tmp_path / "bad"
    bad.write_bytes(b"n'importe quoi")
    assert convert.main(["odid", str(bad), str(tmp_path / "x")]) == 1
    assert "pcap" in capsys.readouterr().err
    assert convert.main(["mavhoney", str(bad), str(tmp_path / "x")]) == 1
    assert "aucun message" in capsys.readouterr().err
    whole = pcapng([(1, NORDIC + GROUP)])
    for length in range(12, len(whole)):
        list(convert.read_packets(whole[:length]))


def test_radio_frames_with_a_bad_crc_are_dropped():
    """En-tête Nordic (lien 272) : bit 0 de l'octet 8 = CRC valide. Sinon, octets corrompus."""
    good, bad = (bytes(8) + bytes([flag]) + BLUETOOTH + LOCATION for flag in (1, 0))
    assert [p for _, p in convert.read_packets(pcapng([(1, good), (2, bad)]))] == [good]


def test_mavhoney_manifest_is_ready_for_the_bench(honey, tmp_path):
    """L'ordre étiqueté est détecté ; MISSION_CLEAR_ALL, étiqueté RECON, compte comme fausse."""
    out = tmp_path / "x.tlog"
    convert.main(["mavhoney", str(honey), str(out)])
    result = evaluate(load_manifest(out.with_suffix(".yaml")))["rules"]["CHG-003"]
    assert (result["events"], result["detected"], result["false_alerts"]) == (1, 1, 1)

"""Tests du capteur sur des trames enregistrées dans le labo et sur des cas limites.

Ces tests n'ont besoin ni du labo ni du réseau : ils rejouent
``tests/data/sitl_3drones_10s.bin`` (voir tests/data/README.md).
"""

import importlib.util
import io
import json
import random
import time
from collections import Counter
from pathlib import Path

import pytest
from conftest import FIXED_TIME, make_heartbeat, make_heartbeat_v1
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.decoder import FrameDecoder, has_signature, to_record
from chergui.sensor import run

DATA = Path(__file__).parent / "data"
RECORDING = DATA / "sitl_3drones_10s.bin"
REPO = Path(__file__).parent.parent


@pytest.fixture(scope="module")
def recording() -> bytes:
    """Octets bruts de l'enregistrement du labo."""
    return RECORDING.read_bytes()


@pytest.fixture(scope="module")
def records(recording) -> list[dict]:
    """Enregistrements JSON produits par le capteur sur l'enregistrement complet."""
    out = io.StringIO()
    run([recording], out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def _decode(chunks, flush: bool = True) -> tuple[list[tuple], int]:
    """Décode des blocs ; renvoie (sysid, compid, type, signé) par message et les erreurs."""
    decoder = FrameDecoder()
    messages = [m for chunk in chunks for m in decoder.feed(chunk)]
    if flush:
        messages += decoder.flush()
    keys = [
        (m.get_srcSystem(), m.get_srcComponent(), m.get_type(), has_signature(m)) for m in messages
    ]
    return keys, decoder.bad_frames


# --- Propriétés de l'enregistrement du labo ---------------------------------


def test_recording_has_three_drones(records):
    assert {r["sysid"] for r in records} == {1, 2, 3}
    assert {r["compid"] for r in records} == {mavlink.MAV_COMP_ID_AUTOPILOT1}


def test_recording_heartbeat_rate_is_about_one_hertz(records):
    """ArduPilot émet un HEARTBEAT par seconde : ~10 par drone en 10 s."""
    per_drone = Counter(r["sysid"] for r in records if r["type"] == "HEARTBEAT")
    assert all(8 <= n <= 12 for n in per_drone.values()), per_drone


def test_recording_is_clean_and_unsigned(recording, records):
    _keys, bad = _decode([recording])
    assert bad == 0
    assert not any(
        r["signature_present"] for r in records
    )  # le labo n'active pas encore la signature


def test_recording_records_have_expected_schema(records):
    for record in records:
        assert set(record) == {"timestamp", "sysid", "compid", "type", "signature_present"}
        assert isinstance(record["sysid"], int) and 1 <= record["sysid"] <= 255
        assert record["timestamp"].endswith("+00:00")


@pytest.mark.parametrize("chunk_size", [1, 7, 64, 1500])
def test_decoding_does_not_depend_on_chunking(recording, chunk_size):
    """Le flux réseau arrive découpé n'importe où : le résultat doit être identique."""
    whole, _ = _decode([recording])
    chunks = [recording[i : i + chunk_size] for i in range(0, len(recording), chunk_size)]
    split, bad = _decode(chunks)
    assert split == whole
    assert bad == 0


def test_matches_independent_parser(recording):
    """Recoupement avec le décodeur maison de lab/check_heartbeats.py (sans pymavlink)."""
    spec = importlib.util.spec_from_file_location(
        "check_heartbeats", REPO / "lab" / "check_heartbeats.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    reference = module.extract_frames(bytearray(recording))

    decoder = FrameDecoder()
    ours = [(m.get_srcSystem(), m.get_msgId()) for m in decoder.feed(recording)]
    assert ours == reference


# --- Cas limites -------------------------------------------------------------


def test_signed_frame_is_flagged():
    (message,) = FrameDecoder().feed(make_heartbeat(4, signed=True))
    assert has_signature(message)


def test_mavlink1_frame_is_decoded_and_never_signed():
    frame = make_heartbeat_v1(9)
    assert frame[0] == mavlink.PROTOCOL_MARKER_V1
    (message,) = FrameDecoder().feed(frame)
    assert (message.get_srcSystem(), message.get_type(), has_signature(message)) == (
        9,
        "HEARTBEAT",
        False,
    )


def _unknown_frame(sysid: int, msgid: int = 60000) -> bytes:
    """Trame MAVLink2 d'identifiant hors dialecte, construite octet par octet (CRC quelconque)."""
    payload = b"\x01\x02"
    header = bytes([0xFD, len(payload), 0, 0, 0, sysid, 1]) + msgid.to_bytes(3, "little")
    return header + payload + b"\x00\x00"


def test_unknown_message_id_is_kept_when_followed_by_a_frame():
    """Un message hors dialecte doit apparaître (type UNKNOWN_<id>), pas disparaître."""
    messages = FrameDecoder().feed(_unknown_frame(5) + make_heartbeat(6))
    assert [m.get_type() for m in messages] == ["UNKNOWN_60000", "HEARTBEAT"]
    assert to_record(messages[0], FIXED_TIME)["sysid"] == 5


def test_unknown_message_waits_for_a_valid_next_frame():
    decoder = FrameDecoder()
    assert decoder.feed(_unknown_frame(5)) == []
    assert decoder.feed(make_heartbeat(6)[:4]) == []
    assert [m.get_srcSystem() for m in decoder.feed(make_heartbeat(6)[4:])] == [5, 6]


def test_chain_of_unknown_messages_is_kept():
    messages = FrameDecoder().feed(_unknown_frame(5) + _unknown_frame(7, 60001) + make_heartbeat(8))
    assert [(m.get_srcSystem(), m.get_type()) for m in messages] == [
        (5, "UNKNOWN_60000"),
        (7, "UNKNOWN_60001"),
        (8, "HEARTBEAT"),
    ]


def test_unknown_message_followed_by_garbage_is_rejected():
    keys, bad = _decode([_unknown_frame(5) + b"\xfd\x01\x00junk" + make_heartbeat(8)])
    assert [k[0] for k in keys] == [8]
    assert bad >= 1


def test_flush_recovers_frame_hidden_by_decoy_at_end_of_stream():
    """En fin de flux, une amorce annonçant 255 octets ne doit pas retenir la dernière trame."""
    decoder = FrameDecoder()
    assert decoder.feed(b"\xfd\xff\x00" + make_heartbeat(9)) == []
    assert [m.get_srcSystem() for m in decoder.flush()] == [9]


def test_truncated_frame_waits_for_the_rest():
    frame = make_heartbeat(2)
    decoder = FrameDecoder()
    assert decoder.feed(frame[:-3]) == []
    assert [m.get_srcSystem() for m in decoder.feed(frame[-3:])] == [2]


def test_garbage_between_frames_is_skipped_and_counted():
    keys, bad = _decode([b"\x00\x11garbage" + make_heartbeat(1) + b"\xff" + make_heartbeat(2)])
    assert [k[0] for k in keys] == [1, 2]
    assert bad == 0  # octets hors trame : ignorés, ce ne sont pas des fausses trames


def test_corrupted_crc_is_rejected():
    frame = bytearray(make_heartbeat(3))
    frame[-1] ^= 0xFF
    keys, bad = _decode([bytes(frame) + make_heartbeat(4)])
    assert [k[0] for k in keys] == [4]
    assert bad >= 1


# --- Résistance aux fausses amorces (défaut d'origine de pymavlink) -----------


@pytest.mark.parametrize(
    "decoy",
    [
        b"\xfe",  # marqueur MAVLink1 isolé : l'octet suivant (0xFD) serait lu comme longueur 253
        b"\xfd\xff\x00",  # amorce MAVLink2 annonçant 255 octets de charge utile
        b"\xfd\x05\x00\x00\x00\x09\x01\x60\xea\x00",  # amorce MAVLink2, identifiant inconnu
    ],
)
def test_decoy_magic_byte_does_not_hide_following_frames(decoy):
    """Un octet parasite ne doit pas aveugler le capteur sur les trames suivantes."""
    frames = b"".join(make_heartbeat(i) for i in range(1, 21))
    keys, _bad = _decode([decoy + frames])
    assert [k[0] for k in keys] == list(range(1, 21))


def test_random_byte_insertions_in_recording_lose_no_frame(recording):
    """Propriété : des octets parasites insérés ENTRE les trames n'en font perdre aucune."""
    rng = random.Random(1234)
    clean, _ = _decode([recording])
    # Positions des débuts de trame dans le flux propre
    boundaries, pos = [], 0
    for size in _frame_sizes(recording):
        boundaries.append(pos)
        pos += size
    noisy = bytearray()
    for i, start in enumerate(boundaries):
        end = boundaries[i + 1] if i + 1 < len(boundaries) else len(recording)
        if rng.random() < 0.2:
            noisy += bytes(
                rng.choice([0xFE, 0xFD, rng.randrange(256)]) for _ in range(rng.randint(1, 3))
            )
        noisy += recording[start:end]
    noisy_keys, _ = _decode([bytes(noisy)])
    assert noisy_keys == clean


def test_large_garbage_block_is_processed_in_linear_time():
    """64 Ko d'octets parasites ne doivent pas bloquer le capteur (pas de coût quadratique)."""
    garbage = bytes([0xFE, 0x00]) * 32768
    started = time.perf_counter()
    keys, _ = _decode([garbage + make_heartbeat(1)])
    assert time.perf_counter() - started < 2.0
    assert [k[0] for k in keys] == [1]


def _frame_sizes(data: bytes) -> list[int]:
    """Tailles des trames d'un flux propre (MAVLink2 non signé ou MAVLink1)."""
    sizes, pos = [], 0
    while pos < len(data):
        size = (12 + data[pos + 1]) if data[pos] == 0xFD else (8 + data[pos + 1])
        sizes.append(size)
        pos += size
    return sizes


# --- Régressions trouvées par hypothesis (tests/test_decoder_properties.py) ----


def test_signed_frame_missing_signature_does_not_swallow_next_frame():
    """Signature absente (13 octets hors CRC) : la trame suivante doit rester visible."""
    signed = make_heartbeat(1, signed=True)
    truncated = signed[: -mavlink.MAVLINK_SIGNATURE_BLOCK_LEN]
    keys, _ = _decode([truncated + make_heartbeat(2) + make_heartbeat(3)])
    assert [k[0] for k in keys] == [1, 2, 3]
    assert keys[0][3] is True  # le drapeau de signature reste visible : indice d'anomalie


def test_signature_containing_magic_byte_is_kept_at_end_of_stream():
    """Une vraie signature peut contenir 0xFD : ce n'est pas un début de trame."""
    frame = bytearray(make_heartbeat(5, signed=True))
    frame[-13 + 6] = 0xFD  # octet de signature (non couvert par le CRC) égal au marqueur
    frame[-13 + 7] = 0x0A
    keys, _ = _decode([bytes(frame)])
    assert [k[0] for k in keys] == [5]

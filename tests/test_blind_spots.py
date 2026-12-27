"""Angles morts corrigés en v0.6.1 : ce qu'un émetteur hostile ne doit pas pouvoir cacher.

Toutes les trames sont fabriquées en mémoire ; rien n'est émis.
"""

import io
import json
import struct
from datetime import timedelta

import pytest
from conftest import FIXED_TIME, heartbeat_message, pack
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import parse_config
from chergui.engine import RuleEngine
from chergui.rules import build_rules
from chergui.sensor import MAX_STREAMS, SensorStats, StreamDecoder, iter_messages, watch
from chergui.sources import Datagram, Reassembler, udp_payload

ROUTER = ("10.0.0.10", 14551)
DRONE = ("10.0.0.1", 14550)
STATION = ("10.0.0.50", 14555)
STRANGER = ("10.0.0.66", 14550)
# Début d'une trame MAVLink 2 annonçant 255 octets qui n'arriveront jamais.
TRUNCATED = bytes([0xFD, 255, 0, 0, 0, 1, 1, 0, 0, 0])


def fleet(signing: bool = False):
    """Deux drones et une station sol."""
    return parse_config(
        {
            "allowed_emitters": [
                {"name": "d1", "sysid": 1, "compids": [1], "signing_expected": signing},
                {"name": "d2", "sysid": 2, "compids": [1]},
                {"name": "sol", "sysid": 255, "compids": [190], "role": "ground_station"},
            ]
        }
    )


def alerts(chunks, config=None, step_s=0.05, dedup=2.0):
    """Passe des blocs dans le capteur complet et renvoie (alertes, bilan)."""
    config = config or fleet()
    now = [FIXED_TIME]

    def clock():
        now[0] += timedelta(seconds=step_s)
        return now[0]

    out, stats = io.StringIO(), SensorStats()
    watch(chunks, RuleEngine(build_rules(config), config.cooldown_s), [out], clock, stats, dedup)
    return [json.loads(line) for line in out.getvalue().splitlines()], stats


def rule_ids(found):
    """Identifiants de règles des alertes."""
    return [alert["rule"]["id"] for alert in found]


def arm(signed: bool = False, sysid: int = 255) -> bytes:
    """Commande d'armement vers le drone 1 ; signature remplacée par des zéros si ``signed``."""
    message = mavlink.MAVLink_command_long_message(1, 1, 400, 0, 1, 0, 0, 0, 0, 0, 0)
    frame = bytearray(pack(message, sysid, 190, signed=signed))
    if signed:
        frame[-6:] = bytes(6)
    return bytes(frame)


# --- un décodeur par liaison --------------------------------------------------------


def relayed_traffic(count: int):
    """Trafic normal : chaque trame du drone est recopiée par le routeur vers la station."""
    for i in range(count):
        frame = pack(heartbeat_message(), 1, 1, seq=i % 256)
        yield Datagram(frame, (DRONE, ROUTER))
        yield Datagram(frame, ((ROUTER[0], 14555), STATION))


def test_truncated_datagram_does_not_turn_copies_into_replays():
    """Des amorces tronquées d'un tiers ne perturbent ni les chemins ni le dédoublonnage."""

    def hostile():
        for index, datagram in enumerate(relayed_traffic(100)):
            if index % 10 == 0:
                yield Datagram(TRUNCATED, (STRANGER, ROUTER))
            yield datagram

    found, stats = alerts(hostile())
    assert "CHG-006" not in rule_ids(found)
    assert (stats.messages, stats.expected_copies, stats.abnormal_repeats) == (100, 100, 0)


@pytest.mark.parametrize("prefix_flow", [(STRANGER, ROUTER), (STATION, ROUTER)])
def test_command_after_truncated_datagram_is_seen_at_once(prefix_flow):
    """La commande sort aussitôt, même si l'amorce usurpe l'adresse de la même liaison."""
    decoder = StreamDecoder()
    list(decoder.feed(Datagram(TRUNCATED, prefix_flow), FIXED_TIME))
    out = [
        message.get_type()
        for messages, _ in decoder.feed(Datagram(arm(), (STATION, ROUTER)), FIXED_TIME)
        for message in messages
    ]
    assert out == ["COMMAND_LONG"]


def test_partial_frame_cannot_take_the_first_byte_of_the_next_datagram():
    """Trame à laquelle il manque un octet, égal au premier de la suivante : rien n'est perdu."""
    # STATUSTEXT signé, coupé avant le dernier octet de son CRC (0xFE, amorce MAVLink 1).
    partial = bytes.fromhex("fd020100cade5dfd00001bce82")
    heartbeat = bytes.fromhex("fe0900000000000000000000000000bbc8")
    flow = (DRONE, ROUTER)
    chunks = [Datagram(partial, flow), Datagram(heartbeat, flow)]
    types = [r.message.get_type() for r in iter_messages(chunks, lambda: FIXED_TIME)]
    assert types == ["HEARTBEAT"]


def test_frame_split_over_two_datagrams_is_still_rebuilt():
    """Une trame coupée entre deux datagrammes d'une liaison est reconstituée."""
    frame = arm()
    flow = (STATION, ROUTER)
    chunks = [
        Datagram(frame[:15], flow),
        Datagram(pack(heartbeat_message(), 2, 1), (("10.0.0.2", 14550), ROUTER)),
        Datagram(frame[15:], flow),
    ]
    types = [r.message.get_type() for r in iter_messages(chunks, lambda: FIXED_TIME)]
    assert sorted(types) == ["COMMAND_LONG", "HEARTBEAT"]


def test_stale_partial_frame_is_released_when_source_is_idle():
    """Une trame valide cachée derrière une amorce sort au plus tard après une seconde."""
    now = [FIXED_TIME]

    def clock():
        now[0] += timedelta(seconds=1.5)
        return now[0]

    chunks = [Datagram(TRUNCATED + arm(), (STATION, ROUTER)), b"", b""]
    received = iter_messages(chunks, clock)
    seen = [r.message.get_type() if r.message else None for r in (next(received), next(received))]
    assert "COMMAND_LONG" in seen


def test_number_of_streams_is_bounded():
    """Des milliers d'adresses sources ne font pas grossir la mémoire."""
    decoder = StreamDecoder()
    for port in range(1, 2000):
        list(decoder.feed(Datagram(TRUNCATED, (("10.0.0.66", port), ROUTER)), FIXED_TIME))
    assert len(decoder._streams) == MAX_STREAMS


# --- bloc de signature forgé --------------------------------------------------------


def test_forged_signature_does_not_silence_unsigned_command():
    """13 octets quelconques en fin de trame ne font pas taire CHG-003."""
    found, _ = alerts([arm(signed=True)])
    (alert,) = [a for a in found if a["rule"]["id"] == "CHG-003"]
    assert alert["rule"]["level"] == 8
    assert alert["evidence"]["signature"] == "unexpected"


def test_signed_command_is_accepted_where_signing_is_declared():
    """Sur une liaison déclarée signée, une commande signée est normale (limite documentée)."""
    found, _ = alerts([arm(signed=True)], fleet(signing=True))
    assert "CHG-003" not in rule_ids(found)


# --- inondation d'alertes -----------------------------------------------------------


def test_identifier_sweep_is_capped_and_summarised():
    """Un balayage de tous les identifiants produit un plafond et une seule synthèse."""
    frames = (pack(heartbeat_message(), s, c) for s in range(3, 60) for c in range(2, 40))
    found, _ = alerts(frames, step_s=0.001, dedup=0)
    unknown = [a for a in found if a["rule"]["id"] == "CHG-001"]
    assert len(unknown) == RuleEngine.MAX_ALERTS_PER_PERIOD + 1
    assert unknown[-1]["evidence"]["storm"] is True


def test_storm_of_strangers_does_not_hide_a_fleet_alert():
    """Pendant l'inondation, une commande émise sous un identifiant déclaré alerte toujours."""

    def frames():
        for sysid in range(3, 200):
            yield arm(sysid=sysid)
        yield arm(sysid=255)

    found, _ = alerts(frames(), step_s=0.001, dedup=0)
    assert any(a["rule"]["id"] == "CHG-003" and a["sysid"] == 255 for a in found)


def test_storm_count_is_reported_in_the_next_period():
    """La première alerte de la période suivante dit combien ont été tues."""
    config = fleet()
    engine = RuleEngine(build_rules(config), config.cooldown_s)
    (template,) = iter_messages([pack(heartbeat_message(), 77, 1)], lambda: FIXED_TIME)
    for compid in range(200):
        (item,) = iter_messages([pack(heartbeat_message(), 77, compid)], lambda: FIXED_TIME)
        engine.process(item.message, FIXED_TIME)
    later = engine.process(template.message, FIXED_TIME + timedelta(seconds=61))
    (alert,) = [a for a in later if a.rule_id == "CHG-001"]
    assert alert.evidence["storm_suppressed"] == 200 - RuleEngine.MAX_ALERTS_PER_PERIOD - 1


# --- horodatage de signature ---------------------------------------------------------


def test_one_forged_future_timestamp_does_not_poison_the_stream():
    """Une trame forgée datée du futur est signalée, puis le flux légitime reste silencieux."""
    base = int((FIXED_TIME.timestamp() - 1420070400) * 100_000)

    def signed(timestamp: int, seq: int) -> bytes:
        packer = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
        packer.seq = seq
        packer.signing.secret_key = bytes(32)  # clé factice
        packer.signing.sign_outgoing = True
        packer.signing.link_id = 0
        packer.signing.timestamp = timestamp
        return heartbeat_message().pack(packer)

    legit = [signed(base + i * 100_000, i % 256) for i in range(120)]
    found, _ = alerts([*legit[:5], signed(2**48 - 2, 99), *legit[5:]], step_s=1.0)
    replays = [a for a in found if a["rule"]["id"] == "CHG-006"]
    assert [a["evidence"]["indicator"] for a in replays] == ["future_signature_timestamp"]


# --- paquets IPv4 fragmentés ------------------------------------------------------------


def fragments(payload: bytes, size: int = 24, ident: int = 7) -> list[bytes]:
    """Découpe un datagramme UDP (port 14551) en fragments IPv4."""
    udp = struct.pack("!HHHH", 40000, 14551, 8 + len(payload), 0) + payload
    packets = []
    for start in range(0, len(udp), size):
        part = udp[start : start + size]
        more = 0x2000 if start + size < len(udp) else 0
        head = (0x45, 0, 20 + len(part), ident, more | start // 8, 64, 17, 0)
        packets.append(struct.pack("!BBHHHBBH", *head) + bytes([10, 0, 0, 66, 10, 0, 0, 1]) + part)
    return packets


@pytest.mark.parametrize("order", [1, -1])
def test_fragmented_command_is_rebuilt(order):
    """Une commande découpée en fragments, même reçus à l'envers, est vue par le capteur."""
    reassembler = Reassembler()
    results = [reassembler.add(p, 0.0) for p in fragments(arm())[::order]]
    assert results[:-1] == [None] * (len(results) - 1)
    assert udp_payload(results[-1], frozenset({14551})) == arm()


def test_incomplete_fragments_are_bounded_and_expire():
    """Des fragments sans suite n'épuisent pas la mémoire et ne polluent pas la suite."""
    reassembler = Reassembler()
    for ident in range(1000):
        assert reassembler.add(fragments(arm(), ident=ident)[0], 0.0) is None
    assert len(reassembler._partial) == Reassembler.MAX_PACKETS
    first, *rest = fragments(arm(), ident=2000)
    reassembler.add(first, 0.0)
    assert all(reassembler.add(p, 10.0) is None for p in rest)


def test_reassembler_survives_garbage():
    """Aucun paquet malformé ne lève d'exception."""
    reassembler = Reassembler()
    whole = fragments(arm())[0]
    for length in range(len(whole)):
        reassembler.add(whole[:length], 0.0)
        reassembler.add(b"\x40" + whole[1:length], 0.0)
        reassembler.add(b"\x4f" + whole[1:length], 0.0)


# --- défauts trouvés à la relecture du correctif -------------------------------------


def _with_signature_tail(frame: bytes, tail: bytes) -> bytes:
    """Remplace la fin du bloc de signature (invérifiable) par des octets choisis."""
    return frame[: -len(tail)] + tail


@pytest.mark.parametrize("marker", [0xFD, 0xFE])
def test_marker_in_signature_does_not_turn_copy_into_replay(marker):
    """Un 0xFD ou 0xFE dans une signature ne retarde pas la trame : pas de fausse CHG-006.

    Retenue sur le chemin drone → routeur, elle sortait après sa propre recopie.
    """
    original = pack(heartbeat_message(), 1, 1, seq=1, signed=True)
    signed = _with_signature_tail(original, bytes([marker, 1, 2]))
    to_station = ((ROUTER[0], 14555), STATION)
    chunks = [
        Datagram(signed, (DRONE, ROUTER)),
        Datagram(signed, to_station),
        Datagram(pack(heartbeat_message(), 2, 1, seq=1), to_station),  # le routeur parle plus
        Datagram(pack(heartbeat_message(), 1, 1, seq=2), (DRONE, ROUTER)),
    ]
    found, stats = alerts(chunks)
    assert "CHG-006" not in rule_ids(found)
    assert (stats.expected_copies, stats.abnormal_repeats) == (1, 0)


def _unknown_frame(sysid: int, seq: int = 0) -> bytes:
    """Trame MAVLink 2 au numéro de message hors dialecte (CRC invérifiable)."""
    return bytes([0xFD, 4, 0, 0, seq, sysid, 1, 0x40, 0xE2, 0x01, 1, 2, 3, 4, 0x11, 0x22])


def test_unknown_message_alone_in_its_datagram_is_kept():
    """Un émetteur inconnu qui n'envoie que des messages hors dialecte reste visible."""
    flow = (STRANGER, ROUTER)
    chunks = [
        Datagram(_unknown_frame(77), flow),
        Datagram(pack(heartbeat_message(), 1, 1), flow),
    ]
    seen = [r.message.get_srcSystem() for r in iter_messages(chunks, lambda: FIXED_TIME)]
    assert seen == [77, 1]


def test_forged_signature_on_broadcast_is_seen_if_one_vehicle_does_not_sign():
    """En diffusion, le drone qui n'attend pas la signature exécute la commande : alerte."""
    message = mavlink.MAVLink_command_long_message(0, 0, 400, 0, 1, 0, 0, 0, 0, 0, 0)
    frame = _with_signature_tail(pack(message, 255, 190, signed=True), bytes(6))
    found, _ = alerts([frame], fleet(signing=True))  # d1 signe, d2 non
    (alert,) = [a for a in found if a["rule"]["id"] == "CHG-003"]
    assert (alert["rule"]["level"], alert["evidence"]["signature"]) == (8, "unexpected")

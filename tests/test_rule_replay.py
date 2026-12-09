"""Tests de la règle CHG-006 « rejeu probable », sur des trames enregistrées.

Le rejeu n'est jamais testé par réémission sur le réseau du labo : on rejoue
des enregistrements (tests/data/) à travers le capteur, comme ``file:``.
"""

import io
import json
from datetime import timedelta
from pathlib import Path

from conftest import FIXED_TIME, decoded, heartbeat_message
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.cli import main
from chergui.config import load_config
from chergui.decoder import FrameDecoder, signature_info
from chergui.engine import RuleEngine
from chergui.rules.base import Observation
from chergui.rules.replay import Replay, signing_time
from chergui.sensor import watch

DATA = Path(__file__).parent / "data"
REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")


def signed(timestamp, link_id=0, sysid=1):
    packer = mavlink.MAVLink(None, srcSystem=sysid, srcComponent=1)
    packer.signing.secret_key = bytes(32)  # clé factice
    packer.signing.sign_outgoing = True
    packer.signing.link_id = link_id
    packer.signing.timestamp = timestamp
    (message,) = FrameDecoder().feed(heartbeat_message().pack(packer))
    return message


def observe(rule, message, at=0.0, repeat_of=None):
    when = FIXED_TIME + timedelta(seconds=at)
    return rule.check(Observation.from_message(message, when, repeat_of))


def test_signature_info_reads_link_id_and_timestamp():
    assert signature_info(signed(123456, link_id=7)) == (7, 123456)
    assert signature_info(decoded(heartbeat_message())) is None
    assert signing_time(0).year == 2015


def test_increasing_timestamps_are_silent():
    rule = Replay(FLEET)
    assert all(observe(rule, signed(t)) == [] for t in range(100, 110))


def test_repeated_or_backwards_timestamp_is_reported():
    rule = Replay(FLEET)
    observe(rule, signed(1000))
    (same,) = observe(rule, signed(1000))
    assert (same.rule_id, same.level) == ("CHG-006", 12)
    assert same.evidence["indicator"] == "signature_timestamp" and "se répète" in same.description
    (back,) = observe(rule, signed(900))
    assert back.evidence["backwards_s"] == 0.001  # 100 × 10 µs
    assert "recule" in back.description


def test_last_timestamp_is_never_lowered_by_a_replay():
    rule = Replay(FLEET)
    observe(rule, signed(1000))
    observe(rule, signed(10))  # rejeu : signalé, sans abaisser la référence
    assert len(observe(rule, signed(500))) == 1


def test_streams_are_independent_per_link_id_and_sysid():
    rule = Replay(FLEET)
    observe(rule, signed(1000, link_id=0))
    assert observe(rule, signed(10, link_id=1)) == []
    assert observe(rule, signed(10, sysid=2)) == []


def test_abnormal_repeat_from_dedup_is_reported():
    rule = Replay(FLEET)
    message = decoded(heartbeat_message(), 1, 1, seq=42)
    (alert,) = observe(rule, message, at=0.5, repeat_of=FIXED_TIME)
    assert (alert.level, alert.evidence["indicator"]) == (10, "identical_frame")
    assert alert.evidence["interval_s"] == 0.5 and alert.evidence["seq"] == 42


def test_recorded_signed_replay_end_to_end(tmp_path):
    """Enregistrement signé dont les trames 10 à 14 sont rejouées à la fin."""
    alerts_file = tmp_path / "alerts.json"
    code = main(
        [
            "watch",
            "--source",
            f"file:{DATA / 'signed_replay.bin'}",
            "--config",
            str(REPO / "lab" / "fleet.yaml"),
            "--alerts-file",
            str(alerts_file),
        ]
    )
    assert code == 0
    replays = [
        a
        for a in map(json.loads, alerts_file.read_text().splitlines())
        if a["rule"]["id"] == "CHG-006"
    ]
    # Anti-répétition du labo (15 s) : la 1re alerte du flux sort, les suivantes sont tues.
    assert len(replays) == 1
    assert replays[0]["evidence"]["indicator"] == "signature_timestamp"
    assert replays[0]["evidence"]["backwards_s"] == 29.0  # trame 10 rejouée après la 39


def _recorded_frames():
    return [
        m.get_msgbuf() for m in FrameDecoder().feed((DATA / "sitl_3drones_10s.bin").read_bytes())
    ]


def _clock(step_s=0.008):
    """Horloge qui avance de 8 ms par appel : rythme réel de l'enregistrement (≈ 125 trames/s)."""
    state = {"t": FIXED_TIME}

    def tick():
        state["t"] += timedelta(seconds=step_s)
        return state["t"]

    return tick


def _replay_alerts(frames):
    engine = RuleEngine([Replay(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch([bytes(f) for f in frames], engine, [out], clock=_clock(), dedup_window_s=2)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_clean_recording_produces_no_replay_alert():
    assert _replay_alerts(_recorded_frames()) == []


def test_spliced_recording_replay_is_detected():
    """Un segment enregistré réinséré 1 s plus tard : 20 trames identiques, 20 alertes."""
    frames = _recorded_frames()
    spliced = frames[:300] + frames[175:195] + frames[300:]
    alerts = _replay_alerts(spliced)
    assert len(alerts) == 20
    assert {a["evidence"]["indicator"] for a in alerts} == {"identical_frame"}

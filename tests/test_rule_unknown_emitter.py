"""Tests de la règle CHG-001 « émetteur inconnu »."""

import io
import json
from pathlib import Path

from conftest import FIXED_TIME, decoded, heartbeat_message

from chergui.config import load_config, parse_config
from chergui.engine import RuleEngine
from chergui.rules import build_rules
from chergui.rules.base import Observation
from chergui.rules.unknown_emitter import UnknownEmitter
from chergui.sensor import watch
from chergui.sources import iter_chunks, parse_source

REPO = Path(__file__).parent.parent
FLEET = parse_config(
    {
        "allowed_emitters": [
            {"name": "drone1", "sysid": 1, "compids": [1]},
            {"name": "station-sol", "sysid": 255, "compids": [190, 230]},
        ]
    }
)


def _check(sysid, compid):
    obs = Observation.from_message(decoded(heartbeat_message(), sysid, compid), FIXED_TIME)
    return UnknownEmitter(FLEET).check(obs)


def test_allowed_emitters_raise_nothing():
    assert _check(1, 1) == []
    assert _check(255, 190) == []
    assert _check(255, 230) == []


def test_unknown_sysid_raises_alert():
    (alert,) = _check(200, 230)
    assert (alert.rule_id, alert.level, alert.sysid, alert.compid) == ("CHG-001", 10, 200, 230)
    assert alert.evidence == {"message_type": "HEARTBEAT", "known_sysid": False}
    assert "sysid 200" in alert.description


def test_known_sysid_with_unexpected_compid_raises_alert():
    (alert,) = _check(1, 100)
    assert alert.evidence == {
        "message_type": "HEARTBEAT",
        "known_sysid": True,
        "emitter_name": "drone1",
        "allowed_compids": [1],
    }
    assert "drone1" in alert.description


def test_rule_is_registered_and_enabled_by_default():
    assert [r.id for r in build_rules(FLEET)].count("CHG-001") == 1


def test_no_false_positive_on_lab_recording():
    """Le trafic normal du labo (3 drones déclarés) ne doit déclencher aucune alerte."""
    fleet = load_config(REPO / "lab" / "fleet.yaml")
    engine = RuleEngine([UnknownEmitter(fleet)], cooldown_s=0)
    out = io.StringIO()
    chunks = iter_chunks(parse_source(f"file:{REPO / 'tests/data/sitl_3drones_10s.bin'}"))
    stats = watch(chunks, engine, [out])
    assert stats.messages > 1000
    assert out.getvalue() == ""


def test_intruder_in_lab_recording_is_reported_once_per_cooldown():
    """Un intrus mêlé au trafic réel : une alerte, les répétitions sont comptées."""
    fleet = load_config(REPO / "lab" / "fleet.yaml")
    from conftest import pack

    intruder = pack(heartbeat_message(), 200, 230)
    recording = (REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()
    chunks = [recording[:20000], intruder, recording[20000:], intruder, intruder]
    engine = RuleEngine([UnknownEmitter(fleet)], cooldown_s=60)
    out = io.StringIO()
    watch(chunks, engine, [out], clock=lambda: FIXED_TIME)
    alerts = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [(a["sysid"], a["compid"]) for a in alerts] == [(200, 230)]
    assert engine.stats.suppressed == 2

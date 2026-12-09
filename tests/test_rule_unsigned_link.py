"""Tests de la règle CHG-005 « liaison sans signature » (posture)."""

from datetime import timedelta

import pytest
from conftest import FIXED_TIME, decoded, heartbeat_message, make_heartbeat_v1

from chergui.config import ConfigError, parse_config
from chergui.decoder import FrameDecoder
from chergui.rules.base import Observation
from chergui.rules.unsigned_link import UnsignedLink

FLEET = parse_config(
    {
        "allowed_emitters": [
            {"name": "drone1", "sysid": 1, "compids": [1]},
            {"name": "drone2", "sysid": 2, "compids": [1], "signing_expected": True},
        ]
    }
)


def _feed(rule, sysid=1, count=1, start=0.0, step=1.0, signed=False):
    alerts = []
    for i in range(count):
        message = decoded(heartbeat_message(), sysid, 1, signed=signed)
        at = FIXED_TIME + timedelta(seconds=start + i * step)
        alerts += rule.check(Observation.from_message(message, at))
    return alerts


def test_one_posture_alert_per_link_after_min_messages():
    rule = UnsignedLink(FLEET)
    assert _feed(rule, count=9) == []
    (alert,) = _feed(rule, count=1, start=9)
    assert (alert.rule_id, alert.level, alert.category) == ("CHG-005", 4, "posture")
    assert alert.evidence["unsigned"] == 10 and alert.evidence["messages"] == 10
    assert alert.evidence["unsigned_types"] == {"HEARTBEAT": 10}
    assert "drone1" in alert.description


def test_repeated_at_most_once_per_period():
    rule = UnsignedLink(FLEET)
    assert len(_feed(rule, count=600, step=1)) == 1  # 10 minutes : une seule alerte
    (again,) = _feed(rule, count=20, start=3600, step=1)
    assert again.evidence["period_s"] >= 3600 - 10


def test_expected_signing_raises_level():
    (alert,) = _feed(UnsignedLink(FLEET), sysid=2, count=10)
    assert alert.level == 10
    assert alert.evidence["signing_expected"] is True
    assert "attendue" in alert.description


def test_signed_link_is_silent():
    assert _feed(UnsignedLink(FLEET), sysid=2, count=100, signed=True) == []


def test_unknown_emitters_are_left_to_chg001():
    assert _feed(UnsignedLink(FLEET), sysid=9, count=100) == []


def test_mavlink1_frames_are_counted():
    rule = UnsignedLink(FLEET, {"min_messages": 1})
    (message,) = FrameDecoder().feed(make_heartbeat_v1())
    (alert,) = rule.check(Observation.from_message(message, FIXED_TIME))
    assert alert.evidence["mavlink1"] == 1


@pytest.mark.parametrize("options", [{"repeat_s": 0}, {"min_messages": 0}])
def test_options_are_validated(options):
    with pytest.raises(ConfigError, match="unsigned_link"):
        UnsignedLink(FLEET, options)


def test_limit_holds_per_link_over_two_hours_interleaved():
    """Deux liaisons entrelacées, 2 h de trafic à 4 Hz : exactement une alerte par liaison
    et par heure (2 chacune), quel que soit l'entrelacement. Le compteur de la démo
    (« 58 depuis le démarrage ») venait du fichier d'alertes, conservé d'un redémarrage
    du capteur à l'autre ; la limite, elle, est en mémoire et tient pendant un même
    processus (journal du 2026-12-09)."""
    rule = UnsignedLink(FLEET)
    alerts = []
    for i in range(2 * 3600 * 8):  # 8 trames par seconde au total, 4 par liaison
        sysid = 1 + i % 2
        message = decoded(heartbeat_message(), sysid, 1)
        at = FIXED_TIME + timedelta(seconds=i / 8)
        alerts += rule.check(Observation.from_message(message, at))
    per_link = [a.sysid for a in alerts]
    assert sorted(per_link) == [1, 1, 2, 2]

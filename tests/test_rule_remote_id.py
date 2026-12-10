"""Tests de la règle CHG-011 « incohérence Remote ID ».

Trames OPEN_DRONE_ID_LOCATION fabriquées et décodées en mémoire : rien n'est émis
sur un réseau (charte : aucun outil d'usurpation de Remote ID).
"""

from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config
from chergui.rules.base import Observation
from chergui.rules.remote_id import RemoteIdMismatch

FLEET = load_config(Path(__file__).parent.parent / "lab" / "fleet.yaml")
LAT, LON = 33.5731, -7.5898
DEG_PER_M = 1 / 111_320  # ≈ degrés de latitude par mètre


def telemetry(lat=LAT, lon=LON, vx=0):
    return mavlink.MAVLink_global_position_int_message(
        0, int(lat * 1e7), int(lon * 1e7), 10_000, 10_000, vx, 0, 0, 0
    )


def remote_id(lat=LAT, lon=LON, accuracy=10):
    return mavlink.MAVLink_open_drone_id_location_message(
        0, 0, [0] * 20, 2, 0, 0, 0, int(lat * 1e7), int(lon * 1e7),
        10.0, 10.0, 0, 10.0, accuracy, 0, 0, 0, 0.0, 0,
    )  # fmt: skip


def feed(rule, seconds, make_remote_id, sysid=1, compid=1, vx=0, hz=2):
    """Télémétrie et Remote ID du même drone, ``hz`` fois par seconde."""
    alerts = []
    for i in range(int(seconds * hz)):
        at = FIXED_TIME + timedelta(seconds=i / hz)
        for message, cid in ((telemetry(vx=vx), 1), (make_remote_id(i / hz), compid)):
            alerts += rule.check(Observation.from_message(decoded(message, sysid, cid), at))
    return alerts


def test_consistent_remote_id_is_silent():
    assert feed(RemoteIdMismatch(FLEET), 30, lambda t: remote_id(lat=LAT + 5 * DEG_PER_M)) == []


def test_remote_id_announcing_the_drone_elsewhere_is_reported_once():
    """Le Remote ID annonce le drone 500 m plus au nord pendant 10 s."""

    def shifted_after_5_s(t):
        return remote_id(lat=LAT + 500 * DEG_PER_M) if t >= 5 else remote_id()

    alerts = feed(RemoteIdMismatch(FLEET), 20, shifted_after_5_s)
    (alert,) = alerts
    assert (alert.rule_id, alert.level, alert.sysid) == ("CHG-011", 10, 1)
    assert alert.evidence["distance_m"] == pytest.approx(500, abs=2)
    assert alert.evidence["tolerance_m"] == 30
    assert alert.timestamp == FIXED_TIME + timedelta(seconds=8)  # écart depuis 5 s, hold 3 s
    assert "drone1" in alert.description


def test_announced_accuracy_widens_the_tolerance():
    """Précision annoncée « < 30 m » : tolérance de 60 m, un écart de 50 m passe."""
    rule = RemoteIdMismatch(FLEET)
    assert feed(rule, 20, lambda t: remote_id(lat=LAT + 50 * DEG_PER_M, accuracy=9)) == []
    alerts = feed(RemoteIdMismatch(FLEET), 20,
                  lambda t: remote_id(lat=LAT + 50 * DEG_PER_M, accuracy=10))  # fmt: skip
    assert len(alerts) == 1


def test_speed_covers_the_reception_gap():
    """À 20 m/s, 0,5 s entre télémétrie et Remote ID peut faire 10 m de plus."""
    rule = RemoteIdMismatch(FLEET)
    alerts = []
    for i in range(40):
        at = FIXED_TIME + timedelta(seconds=i)
        alerts += rule.check(Observation.from_message(decoded(telemetry(vx=2000), 1, 1), at))
        later = at + timedelta(seconds=0.5)
        odid = remote_id(lat=LAT + 38 * DEG_PER_M)  # 38 m < 30 + 20 × 0,5
        alerts += rule.check(Observation.from_message(decoded(odid, 1, 236), later))
    assert alerts == []


def test_unknown_position_and_stale_telemetry_are_ignored():
    rule = RemoteIdMismatch(FLEET)
    assert feed(rule, 20, lambda t: remote_id(lat=0, lon=0)) == []
    rule.check(Observation.from_message(decoded(telemetry(), 2, 1), FIXED_TIME))
    far = remote_id(lat=LAT + 1000 * DEG_PER_M)
    for s in range(10, 20):  # télémétrie vieille de plus de 2 s
        at = FIXED_TIME + timedelta(seconds=s)
        assert rule.check(Observation.from_message(decoded(far, 2, 1), at)) == []


def test_remote_id_module_component_is_compared_to_the_same_drone():
    """Module Remote ID séparé (compid 236), même sysid que l'autopilote."""
    alerts = feed(RemoteIdMismatch(FLEET), 20, lambda t: remote_id(lat=LAT + 200 * DEG_PER_M),
                  compid=236)  # fmt: skip
    (alert,) = alerts
    assert alert.evidence["remote_id_compid"] == 236


def test_options_are_validated():
    with pytest.raises(ConfigError, match="remote_id"):
        RemoteIdMismatch(FLEET, {"hold_s": 0})

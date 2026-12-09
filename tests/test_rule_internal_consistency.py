"""Tests de la règle CHG-007 « cohérence interne » (GPS contre estimation, vitesse, baro)."""

import io
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config
from chergui.engine import RuleEngine
from chergui.geo import SEA_LEVEL_HPA
from chergui.rules.base import Observation
from chergui.rules.internal_consistency import InternalConsistency
from chergui.sensor import watch

REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")
LAT, LON = 33.5731, -7.5898
HZ = 4


def stream(seconds, gps_shift_m=0.0, gps_alt_offset=0.0, gps_speed=0.0, baro=True, fix=3):
    """Messages d'un drone immobile à 10 m, 4 fois par seconde ; écarts GPS injectables."""
    for i in range(int(seconds * HZ)):
        at = i / HZ
        shift = gps_shift_m(at) if callable(gps_shift_m) else gps_shift_m
        offset = gps_alt_offset(at) if callable(gps_alt_offset) else gps_alt_offset
        gps_lat = LAT + shift / 111_195
        yield (
            at,
            mavlink.MAVLink_gps_raw_int_message(
                0,
                fix,
                int(gps_lat * 1e7),
                int(LON * 1e7),
                int((10 + offset) * 1000),
                121,
                200,
                int(gps_speed * 100),
                0,
                10,
            ),
        )
        if baro:
            yield at, mavlink.MAVLink_scaled_pressure_message(0, SEA_LEVEL_HPA - 1.2, 0, 3150)
        yield at, mavlink.MAVLink_vfr_hud_message(0, 0, 0, 0, 10, 0)
        yield (
            at,
            mavlink.MAVLink_global_position_int_message(
                0, int(LAT * 1e7), int(LON * 1e7), 10_000, 0, 0, 0, 0, 0
            ),
        )


def run(messages, rule=None, start=0.0):
    rule = rule or InternalConsistency(FLEET)
    alerts = []
    for at, message in messages:
        obs = Observation.from_message(
            decoded(message, 1, 1), FIXED_TIME + timedelta(seconds=start + at)
        )
        alerts += rule.check(obs)
    return alerts


def test_consistent_drone_is_silent():
    assert run(stream(60)) == []


def test_short_divergence_is_ignored():
    """Moins de hold_s (5 s) : relève de CHG-004, pas de CHG-007."""
    assert run(stream(20, gps_shift_m=lambda t: 200 if 5 <= t < 8 else 0)) == []


def test_durable_position_divergence_is_reported_once():
    alerts = run(stream(30, gps_shift_m=lambda t: 200 if t >= 5 else 0))
    (alert,) = alerts
    assert (alert.rule_id, alert.level, alert.evidence["check"]) == ("CHG-007", 10, "position")
    assert alert.evidence["value"] == pytest.approx(200, abs=2)
    assert alert.evidence["held_s"] >= 5
    assert "position" in alert.description


def test_new_episode_after_return_to_normal():
    shift = lambda t: 200 if 5 <= t < 15 or t >= 25 else 0  # noqa: E731
    assert [a.evidence["check"] for a in run(stream(40, gps_shift_m=shift))] == [
        "position",
        "position",
    ]


def test_speed_divergence():
    (alert,) = run(stream(20, gps_speed=12))
    assert (alert.evidence["check"], alert.evidence["unit"]) == ("speed", "m/s")


def test_altitude_divergence_against_baro():
    """SIM_GPS1_ALT_OFS : le GPS monte de 60 m, le baromètre ne bouge pas."""
    (alert,) = run(stream(40, gps_alt_offset=lambda t: 60 if t >= 10 else 0))
    assert alert.evidence["check"] == "altitude"
    assert alert.evidence["altitude_source"] == "baro"
    assert alert.evidence["value"] == pytest.approx(60, abs=1)


def test_altitude_falls_back_to_estimate_without_baro():
    (alert,) = run(stream(40, gps_alt_offset=lambda t: 60 if t >= 10 else 0, baro=False))
    assert alert.evidence["altitude_source"] == "estimate"


def test_slow_drift_is_absorbed_by_the_reference():
    """Dérive lente (météo) : 15 m en une heure, sous le seuil à tout instant après adaptation."""
    assert run(stream(3600, gps_alt_offset=lambda t: 15 * t / 3600)) == []


def test_without_3d_fix_nothing_is_evaluated():
    assert run(stream(30, gps_shift_m=500, fix=2)) == []


def test_unknown_emitters_are_ignored():
    rule = InternalConsistency(FLEET)
    obs = Observation.from_message(decoded(next(stream(1))[1], 99, 1), FIXED_TIME)
    assert rule.check(obs) == []


def test_thresholds_are_validated():
    with pytest.raises(ConfigError, match="internal_consistency"):
        InternalConsistency(FLEET, {"hold_s": 0})


def test_no_false_positive_on_lab_recording():
    engine = RuleEngine([InternalConsistency(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch([(REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()], engine, [out])
    assert out.getvalue() == ""

"""Tests de la règle CHG-004 « saut GPS »."""

import io
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config
from chergui.engine import RuleEngine
from chergui.geo import haversine_m
from chergui.rules.base import Observation
from chergui.rules.gps_jump import GpsJump
from chergui.sensor import watch

REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")
CASA = (33.5731, -7.5898)
DEG_LAT_M = 111_195  # ~mètres par degré de latitude


def _position(lat, lon, time_boot_ms):
    return mavlink.MAVLink_global_position_int_message(
        time_boot_ms, round(lat * 1e7), round(lon * 1e7), 10000, 0, 0, 0, 0, 0
    )


def _run(points, rule=None, sysid=1):
    """points : (lat, lon, time_boot_ms, secondes de réception)."""
    rule = rule or GpsJump(FLEET)
    alerts = []
    for lat, lon, boot_ms, rx in points:
        message = decoded(_position(lat, lon, boot_ms), sysid, 1)
        alerts += rule.check(Observation.from_message(message, FIXED_TIME + timedelta(seconds=rx)))
    return alerts


def _north(metres):
    return CASA[0] + metres / DEG_LAT_M


def test_haversine_matches_known_distance():
    assert haversine_m(0, 0, 1, 0) == pytest.approx(DEG_LAT_M, rel=1e-3)
    assert haversine_m(*CASA, *CASA) == 0


def test_normal_flight_raises_nothing():
    """15 m/s vers le nord, une position toutes les 0,25 s."""
    points = [(_north(15 * 0.25 * i), CASA[1], 1000 + 250 * i, 0.25 * i) for i in range(40)]
    assert _run(points) == []


def test_jump_raises_alert_with_evidence():
    points = [(*CASA, 1000, 0), (_north(1000), CASA[1], 1250, 0.25)]
    (alert,) = _run(points)
    assert (alert.rule_id, alert.level, alert.sysid) == ("CHG-004", 10, 1)
    ev = alert.evidence
    assert ev["distance_m"] == pytest.approx(1000, abs=2)
    assert ev["interval_s"] == 0.25
    assert ev["time_source"] == "vehicle"
    assert ev["speed_mps"] == pytest.approx(4000, rel=0.01)
    assert ev["from"] == {"lat": pytest.approx(CASA[0]), "lon": pytest.approx(CASA[1])}


def test_small_noise_with_tiny_interval_is_not_a_jump():
    """5 m d'écart en 1 ms : bruit GPS, pas 5000 m/s."""
    points = [(*CASA, 1000, 0), (_north(5), CASA[1], 1001, 0.001)]
    assert _run(points) == []


def test_no_fix_positions_are_ignored():
    points = [(0, 0, 500, 0), (*CASA, 1000, 0.5), (0, 0, 1250, 0.75), (*CASA, 1500, 1.0)]
    assert _run(points) == []


def test_vehicle_clock_reset_falls_back_to_reception_time():
    """time_boot_ms qui recule (redémarrage, 2e source) : l'heure de réception prend le relais."""
    points = [(*CASA, 90000, 0), (_north(800), CASA[1], 2000, 0.25)]
    (alert,) = _run(points)
    assert alert.evidence["time_source"] == "reception"


def test_long_silence_resets_reference_without_alert():
    points = [(*CASA, 1000, 0), (_north(5000), CASA[1], 120000, 119)]
    assert _run(points) == []


def test_emitters_are_tracked_separately():
    rule = GpsJump(FLEET)
    assert _run([(*CASA, 1000, 0)], rule, sysid=1) == []
    assert _run([(_north(3000), CASA[1], 1250, 0.25)], rule, sysid=2) == []


@pytest.mark.parametrize(
    "options",
    [{"max_speed_mps": 0}, {"min_interval_s": 0}, {"min_interval_s": 40}, {"min_distance_m": -1}],
)
def test_invalid_options_are_rejected(options):
    with pytest.raises(ConfigError, match="gps_jump"):
        GpsJump(FLEET, options)


def test_threshold_is_configurable():
    points = [(*CASA, 1000, 0), (_north(30), CASA[1], 1250, 0.25)]  # 120 m/s
    assert _run(points)
    assert _run(points, GpsJump(FLEET, {"max_speed_mps": 200})) == []


def test_no_false_positive_on_lab_recording():
    engine = RuleEngine([GpsJump(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch([(REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()], engine, [out])
    assert out.getvalue() == ""

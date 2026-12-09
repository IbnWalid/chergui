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


BOOT_MS = 60_000  # le drone a démarré il y a une minute (time_boot_ms > 0)


def stream(
    seconds, gps_shift_m=0.0, gps_alt_offset=0.0, gps_speed=0.0, baro=True, fix=3, boot_ms=BOOT_MS
):
    """Messages d'un drone immobile à 10 m, 4 fois par seconde ; écarts GPS injectables.

    ``time_boot_ms`` (horloge du drone) avance avec le temps simulé, à partir de ``boot_ms``.
    """
    for i in range(int(seconds * HZ)):
        at = i / HZ
        boot = boot_ms + int(at * 1000) if boot_ms else 0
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
            yield at, mavlink.MAVLink_scaled_pressure_message(boot, SEA_LEVEL_HPA - 1.2, 0, 3150)
        yield at, mavlink.MAVLink_vfr_hud_message(0, 0, 0, 0, 10, 0)
        yield (
            at,
            mavlink.MAVLink_global_position_int_message(
                boot, int(LAT * 1e7), int(LON * 1e7), 10_000, 0, 0, 0, 0, 0
            ),
        )


def run(messages, rule=None, start=0.0, frozen=False):
    """Passe les messages à la règle ; ``frozen`` : même heure de réception pour tous
    (cas de l'analyse d'un fichier)."""
    rule = rule or InternalConsistency(FLEET)
    alerts = []
    for at, message in messages:
        received = FIXED_TIME + timedelta(seconds=0 if frozen else start + at)
        alerts += rule.check(Observation.from_message(decoded(message, 1, 1), received))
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


# --- Horloge du drone : analyse de fichier (v0.5.1) -----------------------------


def test_file_analysis_uses_vehicle_clock():
    """Fichier : tous les messages ont la même heure de réception. Les durées viennent
    de time_boot_ms : la divergence durable est vue, comme en direct."""
    (alert,) = run(stream(30, gps_shift_m=lambda t: 200 if t >= 5 else 0), frozen=True)
    assert alert.evidence["check"] == "position"
    assert alert.evidence["clock"] == "vehicle"
    assert alert.evidence["held_s"] == pytest.approx(5, abs=0.5)


def test_file_analysis_short_divergence_still_ignored():
    shift = lambda t: 200 if 5 <= t < 8 else 0  # noqa: E731
    assert run(stream(20, gps_shift_m=shift), frozen=True) == []


def test_file_analysis_stale_gps_is_not_compared():
    """Le GPS se tait après 2 s (horloge du drone) : plus de comparaison, donc pas d'alerte,
    même si l'heure de réception, elle, ne bouge pas."""
    messages = [
        (at, m) for at, m in stream(30, gps_shift_m=200) if m.get_type() != "GPS_RAW_INT" or at < 2
    ]
    assert run(messages, frozen=True) == []


def test_reception_jitter_does_not_matter_in_live_mode():
    """En direct, les messages arrivent par paquets (routeur) : seule l'horloge du drone compte."""
    messages = list(stream(30, gps_shift_m=lambda t: 200 if t >= 5 else 0))
    alerts = []
    rule = InternalConsistency(FLEET)
    for index, (_, message) in enumerate(messages):
        received = FIXED_TIME + timedelta(seconds=index // 40 * 10)  # rafale toutes les 10 s
        alerts += rule.check(Observation.from_message(decoded(message, 1, 1), received))
    (alert,) = alerts
    assert alert.evidence["held_s"] == pytest.approx(5, abs=0.5)


def test_reboot_resets_the_episode():
    """Le drone redémarre (time_boot_ms repart de 1 s) en pleine divergence : l'épisode
    recommence, sans durée négative ni alerte prématurée."""
    rule = InternalConsistency(FLEET)
    assert run(stream(4, gps_shift_m=200), rule=rule, frozen=True) == []
    assert run(stream(4, gps_shift_m=200, boot_ms=1000), rule=rule, frozen=True) == []
    (alert,) = run(stream(10, gps_shift_m=200, boot_ms=5000), rule=rule, frozen=True)
    assert alert.evidence["held_s"] == pytest.approx(5, abs=0.5)


def test_drone_without_boot_time_falls_back_to_reception_clock():
    (alert,) = run(stream(30, gps_shift_m=lambda t: 200 if t >= 5 else 0, boot_ms=0))
    assert alert.evidence["clock"] == "reception"


def test_recorded_frames_analysed_like_a_file():
    """Bout en bout : trames MAVLink 2 encodées puis lues par le capteur comme un fichier."""
    encoder = mavlink.MAVLink(None, srcSystem=1, srcComponent=1)
    data = b"".join(
        message.pack(encoder)
        for _, message in stream(30, gps_shift_m=lambda t: 200 if t >= 5 else 0)
    )
    engine = RuleEngine([InternalConsistency(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch([data], engine, [out])
    assert '"CHG-007"' in out.getvalue()

"""Tests de la règle CHG-008 « consensus de flotte GNSS »."""

from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config
from chergui.rules.base import Observation
from chergui.rules.fleet_gnss import FleetGnss

REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")
HOMES = {1: (33.5731, -7.5898), 2: (33.5741, -7.5898), 3: (33.5751, -7.5898)}
DEG_M = 111_195


def gps(lat, lon, satellites=10, hdop=1.21, fix=3):
    return mavlink.MAVLink_gps_raw_int_message(
        0, fix, int(lat * 1e7), int(lon * 1e7), 10_000, int(hdop * 100), 200, 0, 0, satellites
    )


def fly(seconds, effects=None, hz=4, rule=None):
    """Trois drones immobiles ; ``effects[sysid](t)`` → (nord m, est m, satellites, hdop)."""
    rule = rule or FleetGnss(FLEET)
    effects = effects or {}
    alerts = []
    for i in range(int(seconds * hz)):
        t = i / hz
        for sysid, (lat, lon) in HOMES.items():
            north, east, sats, hdop = effects.get(sysid, lambda t: (0, 0, 10, 1.21))(t)
            message = gps(lat + north / DEG_M, lon + east / DEG_M, sats, hdop)
            obs = Observation.from_message(
                decoded(message, sysid, 1), FIXED_TIME + timedelta(seconds=t)
            )
            alerts += rule.check(obs)
    return alerts


def shift(start, north=1112.0, east=0.0):
    return lambda t: (north, east, 10, 1.21) if t >= start else (0, 0, 10, 1.21)


def test_quiet_fleet_is_silent():
    assert fly(60) == []


def test_same_shift_on_all_drones_is_spoofing():
    (alert,) = fly(30, {1: shift(10), 2: shift(11.5), 3: shift(13)})
    assert (alert.rule_id, alert.level, alert.sysid, alert.compid) == ("CHG-008", 12, 0, 0)
    assert alert.evidence["kind"] == "spoofing"
    # Les 3 drones sont touchés à 1,5 s d'écart : l'alerte les cite TOUS (v0.5.1 ;
    # avant, elle partait dès 2 drones et le 3e, arrivé ensuite, était perdu).
    assert [d["sysid"] for d in alert.evidence["drones"]] == [1, 2, 3]
    assert alert.evidence["unaffected"] == []
    assert alert.evidence["drones"][0]["bearing_deg"] == 0
    assert alert.evidence["zone"]["radius_m"] == pytest.approx(111, abs=2)
    assert "leurrage" in alert.description and "drone1" in alert.description


def test_single_drone_shift_is_individual():
    """Un seul drone dévie, les autres restent cohérents : pas d'alerte de flotte."""
    assert fly(30, {2: shift(10)}) == []


def test_shifts_in_different_directions_are_not_a_consensus():
    assert fly(30, {1: shift(10, north=1112), 2: shift(11, north=0, east=-1112)}) == []


def test_shifts_of_different_magnitude_are_not_a_consensus():
    assert fly(30, {1: shift(10, north=1112), 2: shift(11, north=200)}) == []


def test_shifts_too_far_apart_in_time_are_not_a_consensus():
    assert fly(60, {1: shift(10), 2: shift(30)}) == []


def degrade(start, sats=4, hdop=1.21):
    return lambda t: (0, 0, sats, hdop) if t >= start else (0, 0, 10, 1.21)


def test_simultaneous_satellite_drop_is_jamming():
    (alert,) = fly(40, {1: degrade(20), 2: degrade(21), 3: degrade(22)})
    assert alert.evidence["kind"] == "jamming"
    assert [d["sysid"] for d in alert.evidence["drones"]] == [1, 2, 3]
    assert alert.evidence["drones"][0]["satellites"] == 4
    assert "brouillage" in alert.description


def test_simultaneous_hdop_rise_is_jamming():
    (alert,) = fly(40, {1: degrade(20, sats=10, hdop=4.0), 3: degrade(21, sats=10, hdop=5.0)})
    assert alert.evidence["kind"] == "jamming"
    assert alert.evidence["unaffected"] == [2]


def test_single_drone_degradation_is_individual():
    assert fly(40, {1: degrade(20)}) == []


def test_alert_is_not_repeated_within_repeat_s():
    effects = {1: shift(10), 2: shift(11)}
    rule = FleetGnss(FLEET)
    assert len(fly(30, effects, rule=rule)) == 1


def test_alert_waits_for_late_drones_then_names_them_all():
    """Scénario 7 du labo : drones 1 et 3 décalés ensemble, drone 2 trois secondes après.
    Une seule alerte, qui cite les trois, émise dès que toute la flotte est touchée."""
    alerts = fly(30, {1: shift(10), 3: shift(10.25), 2: shift(13.25)})
    (alert,) = alerts
    assert [d["sysid"] for d in alert.evidence["drones"]] == [1, 2, 3]
    assert alert.timestamp == FIXED_TIME + timedelta(seconds=13.25)


def test_jamming_late_drone_is_included():
    """Scénario 8 du labo : le drone 2 perd ses satellites après les deux autres."""
    (alert,) = fly(40, {2: degrade(23), 3: degrade(20), 1: degrade(20.5)})
    assert [d["sysid"] for d in alert.evidence["drones"]] == [1, 2, 3]


def test_partial_consensus_is_reported_after_gather_s():
    """Deux drones sur trois : l'alerte part après gather_s (5 s), avec ces deux-là."""
    (alert,) = fly(30, {1: shift(10), 3: shift(10.5)})
    assert [d["sysid"] for d in alert.evidence["drones"]] == [1, 3]
    assert alert.evidence["unaffected"] == [2]
    assert alert.timestamp == FIXED_TIME + timedelta(seconds=15.5)


def test_gather_delay_uses_vehicle_clock_in_file_analysis():
    """Fichier : même heure de réception pour tout ; time_usec fait avancer le délai."""
    rule = FleetGnss(FLEET)
    alerts = []
    for i in range(30 * 4):
        t = i / 4
        for sysid in (1, 3):
            lat, lon = HOMES[sysid]
            north = 1112 if t >= 10 else 0
            message = gps(lat + north / DEG_M, lon)
            message.time_usec = 5_000_000 + int(t * 1e6)
            alerts += rule.check(Observation.from_message(decoded(message, sysid, 1), FIXED_TIME))
    (alert,) = alerts
    assert [d["sysid"] for d in alert.evidence["drones"]] == [1, 3]


def test_options_are_validated():
    with pytest.raises(ConfigError, match="min_drones"):
        FleetGnss(FLEET, {"min_drones": 1})
    with pytest.raises(ConfigError):
        FleetGnss(FLEET, {"window_s": 0})
    with pytest.raises(ConfigError, match="gather_s"):
        FleetGnss(FLEET, {"gather_s": 10})


def test_formation_flight_replayed_from_a_file_is_not_spoofing():
    """Fichier : même heure de réception pour tout. Deux drones volent au nord à 25 m/s,
    GPS à 1 Hz : 25 m par mesure, même direction. L'horloge du drone (time_usec) dit
    1 s entre deux mesures : 25 m/s, vol normal, pas un saut."""
    rule = FleetGnss(FLEET)
    alerts = []
    for i in range(30):
        for sysid in (1, 2):
            lat, lon = HOMES[sysid]
            message = gps(lat + 25 * i / DEG_M, lon)
            message.time_usec = i * 1_000_000
            obs = Observation.from_message(decoded(message, sysid, 1), FIXED_TIME)
            alerts += rule.check(obs)
    assert alerts == []


def _numbers_in_object_arrays(value, path=""):
    """(chemin, valeur) de chaque nombre rangé dans un tableau d'objets."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _numbers_in_object_arrays(item, f"{path}.{key}")
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                for key, number in item.items():
                    if isinstance(number, int | float) and not isinstance(number, bool):
                        yield f"{path}[].{key}", number


@pytest.mark.parametrize(
    "effects",
    [
        {1: shift(10, north=1112), 2: shift(10.5, north=1112), 3: shift(11, north=1111.9)},
        {1: degrade(20, hdop=2.0), 2: degrade(20.5, hdop=1.5), 3: degrade(21, hdop=4.25)},
    ],
)
def test_object_arrays_hold_integers_only(effects):
    """Démo de la v0.5.1 : le leurrage du scénario 7 n'arrivait jamais dans Wazuh.
    Le décodeur JSON de Wazuh réécrit 1112.0 en 1112 ; dans un même tableau, shift_m
    entier pour un drone et décimal (1111.9) pour un autre fait rejeter le document
    entier par l'indexeur (« cannot be changed from type [float] to [long] »)."""
    (alert,) = fly(40, effects)
    numbers = list(_numbers_in_object_arrays(alert.evidence))
    assert numbers
    assert all(isinstance(n, int) for _, n in numbers), numbers

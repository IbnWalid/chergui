"""Tests de la règle CHG-010 « qualité de liaison dégradée » (RADIO_STATUS).

Trames fabriquées dans le test, décodées en mémoire : rien n'est émis sur un réseau.
"""

from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config
from chergui.rules.base import Observation
from chergui.rules.radio_link import RadioLink, _Radio

FLEET = load_config(Path(__file__).parent.parent / "lab" / "fleet.yaml")
RADIO = (51, 68)  # identité de radio arbitraire (non confirmée par une source)


def status(rssi=200, remrssi=200, noise=60, remnoise=60, rxerrors=0, fixed=0):
    return mavlink.MAVLink_radio_status_message(
        rssi, remrssi, 100, noise, remnoise, rxerrors, fixed
    )


def run(seconds, make, rule=None, hz=1):
    """``make(t)`` fabrique le RADIO_STATUS de l'instant t (secondes)."""
    rule = rule or RadioLink(FLEET)
    alerts = []
    for i in range(int(seconds * hz)):
        t = i / hz
        obs = Observation.from_message(decoded(make(t), *RADIO), FIXED_TIME + timedelta(seconds=t))
        alerts += rule.check(obs)
    return alerts


def test_good_link_is_silent():
    """Marge de (200 − 60) / 2 = 70 dB, aucune erreur."""
    assert run(120, lambda t: status()) == []


def test_durable_low_margin_is_reported_once():
    """Marge de (90 − 70) / 2 = 10 dB… puis (84 − 70) / 2 = 7 dB pendant plus de 10 s."""
    alerts = run(60, lambda t: status(rssi=84, noise=70) if t >= 20 else status())
    (alert,) = alerts
    assert (alert.rule_id, alert.level, alert.sysid) == ("CHG-010", 6, 51)
    assert (alert.evidence["check"], alert.evidence["value"]) == ("margin", 7)
    assert alert.timestamp == FIXED_TIME + timedelta(seconds=30)
    assert "marge de fondu de 7 dB" in alert.description


def test_weakest_end_decides():
    """Côté local excellent, côté distant faible : c'est la liaison qui compte."""
    (alert,) = run(40, lambda t: status(remrssi=80, remnoise=70))
    assert alert.evidence["value"] == 5


def test_short_fade_is_ignored():
    assert run(60, lambda t: status(rssi=80, noise=70) if 20 <= t < 25 else status()) == []


def test_error_burst_rate_is_reported():
    """2 erreurs par seconde (120/min) à partir de 30 s."""
    alerts = run(90, lambda t: status(rxerrors=int(max(0, t - 30) * 2)))
    (alert,) = alerts
    assert alert.evidence["check"] == "errors"
    # Alerte 10 s (hold_s) après le passage du seuil : la fenêtre de 30 s n'est
    # alors qu'à moitié remplie d'erreurs, d'où un taux mesuré entre 30 et 120.
    assert 30 < alert.evidence["value"] <= 120


def test_occasional_errors_are_tolerated():
    """Une erreur toutes les 5 s (12/min) : sous le seuil de 30/min."""
    assert run(120, lambda t: status(rxerrors=int(t // 5))) == []


def test_radio_reboot_does_not_count_as_errors():
    """Le compteur retombe de 5000 à 0 (radio redémarrée) : aucune erreur inventée."""
    assert run(120, lambda t: status(rxerrors=5000 if t < 60 else 0)) == []


def test_counter_wrap_is_counted_exactly():
    """65530 puis 4 : le compteur 16 bits a fait le tour, 10 erreurs (pas −65526)."""
    rule = RadioLink(FLEET)
    radio = _Radio()
    rule._error_rate(radio, 65530, FIXED_TIME)
    rule._error_rate(radio, 4, FIXED_TIME + timedelta(seconds=1))
    assert radio.total == 10


def test_unknown_values_are_not_evaluated():
    """255 = inconnu (UINT8_MAX) : pas de marge calculée avec une valeur absente."""
    assert run(60, lambda t: status(rssi=255, remrssi=255)) == []


def test_other_messages_are_ignored():
    rule = RadioLink(FLEET)
    hb = mavlink.MAVLink_heartbeat_message(2, 3, 0, 0, 3, 3)
    assert rule.check(Observation.from_message(decoded(hb, 1, 1), FIXED_TIME)) == []


def test_options_are_validated():
    with pytest.raises(ConfigError, match="radio_link"):
        RadioLink(FLEET, {"hold_s": 0})
    with pytest.raises(ConfigError, match="radio_link"):
        RadioLink(FLEET, {"min_margin_db": -1})

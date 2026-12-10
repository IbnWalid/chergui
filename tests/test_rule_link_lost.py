"""Tests de la règle CHG-009 « liaison perdue » et de l'horloge du moteur (tick)."""

import io
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded, heartbeat_message

from chergui.config import ConfigError, load_config
from chergui.engine import RuleEngine
from chergui.rules.base import Observation
from chergui.rules.link_lost import LinkLost
from chergui.sensor import watch

FLEET = load_config(Path(__file__).parent.parent / "lab" / "fleet.yaml")


def at(seconds: float):
    return FIXED_TIME + timedelta(seconds=seconds)


def heartbeat(rule, sysid, seconds, compid=1):
    obs = Observation.from_message(decoded(heartbeat_message(), sysid, compid), at(seconds))
    return rule.check(obs)


def live(rule, seconds, silent=(), until=None):
    """Les 3 drones émettent un HEARTBEAT par seconde, sauf ``silent`` à partir de ``until``."""
    alerts = []
    for t in range(seconds):
        for sysid in (1, 2, 3):
            if sysid in silent and (until is None or t >= until):
                continue
            alerts += heartbeat(rule, sysid, t)
        alerts += rule.tick(at(t + 0.5))
    return alerts


def test_healthy_fleet_is_silent():
    assert live(LinkLost(FLEET), 60) == []


def test_silent_drone_is_reported_once_after_timeout():
    alerts = live(LinkLost(FLEET), 60, silent={2}, until=20)
    (alert,) = alerts
    assert (alert.rule_id, alert.level, alert.sysid, alert.compid) == ("CHG-009", 8, 2, 1)
    assert alert.evidence["state"] == "lost"
    assert alert.evidence["silence_s"] >= 10
    assert alert.timestamp == at(29.5)  # dernier HEARTBEAT à 19 s, seuil 10 s
    assert "drone2" in alert.description


def test_return_is_reported_with_the_silence_duration():
    rule = LinkLost(FLEET)
    live(rule, 40, silent={3}, until=10)
    (back,) = heartbeat(rule, 3, 45)
    assert (back.level, back.evidence["state"]) == (3, "restored")
    assert back.evidence["silence_s"] == pytest.approx(36)
    assert "rétablie" in back.description
    assert heartbeat(rule, 3, 46) == []  # une seule alerte de retour


def test_new_episode_after_return():
    rule = LinkLost(FLEET)
    first = live(rule, 30, silent={1}, until=5)
    heartbeat(rule, 1, 30)
    second = [a for a in rule.tick(at(45)) if a.sysid == 1]
    assert len(first) == 1 and len(second) == 1


def test_declared_drone_never_heard_is_reported_after_startup_grace():
    """Au lancement du labo, un simulateur peut mettre 20 à 30 s à émettre : pas
    d'alerte avant startup_grace_s (60 s), puis une alerte « jamais entendu »."""
    (alert,) = live(LinkLost(FLEET), 70, silent={3})
    assert alert.timestamp == at(60.5)  # capteur démarré à 0,5 s, grâce de 60 s
    assert alert.sysid == 3 and alert.evidence["last_heartbeat"] is None
    assert "jamais entendu" in alert.description


def test_slow_starting_drone_is_not_reported():
    """Drone 2 : premier HEARTBEAT 25 s après le démarrage du capteur, dans le délai de grâce."""
    rule = LinkLost(FLEET)
    alerts = []
    for t in range(80):
        for sysid in (1, 2, 3):
            if sysid != 2 or t >= 25:
                alerts += heartbeat(rule, sysid, t)
        alerts += rule.tick(at(t + 0.5))
    assert alerts == []


def test_ground_station_and_unknown_emitters_are_not_tracked():
    rule = LinkLost(FLEET)
    heartbeat(rule, 255, 0, compid=230)
    heartbeat(rule, 99, 0)
    assert {a.sysid for a in live(rule, 30)} == set()


def test_timeout_is_configurable_and_validated():
    alerts = live(LinkLost(FLEET, {"timeout_s": 3}), 20, silent={2}, until=10)
    assert alerts[0].timestamp == at(12.5)  # dernier HEARTBEAT à 9 s, seuil 3 s
    with pytest.raises(ConfigError, match="timeout_s"):
        LinkLost(FLEET, {"timeout_s": 0})
    with pytest.raises(ConfigError, match="startup_grace_s"):
        LinkLost(FLEET, {"startup_grace_s": -1})


def test_idle_source_still_drives_the_clock():
    """Bout en bout : la source ne produit plus que des blocs vides (inactivité) ;
    le moteur reçoit quand même l'heure et CHG-009 signale les 3 drones."""
    from conftest import make_heartbeat

    times = iter(at(t) for t in range(1000))
    chunks = [make_heartbeat(s) for s in (1, 2, 3)] + [b""] * 15  # 1 s par bloc
    engine = RuleEngine([LinkLost(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch(chunks, engine, [out], clock=lambda: next(times))
    assert out.getvalue().count('"CHG-009"') == 3


def test_engine_tick_is_rate_limited():
    class Counting(LinkLost):
        calls = 0

        def tick(self, now):
            Counting.calls += 1
            return []

    engine = RuleEngine([Counting(FLEET)], cooldown_s=0)
    for i in range(10):
        engine.tick(at(i / 10))
    assert Counting.calls == 1

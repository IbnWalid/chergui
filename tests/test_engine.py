"""Tests du moteur de règles, du format d'alerte et de la commande ``chergui watch``."""

import io
import json
from datetime import timedelta

import pytest
from conftest import FIXED_TIME, decoded, heartbeat_message, make_heartbeat

from chergui import rules as rules_module
from chergui.cli import main
from chergui.config import ConfigError, parse_config
from chergui.engine import RuleEngine
from chergui.rules import Rule, build_rules
from chergui.sensor import watch

FLEET = parse_config({"allowed_emitters": [{"name": "drone1", "sysid": 1, "compids": [1]}]})


class EveryMessage(Rule):
    """Règle factice : une alerte par message, clé d'anti-répétition optionnelle."""

    id = "TEST-001"
    name = "every_message"
    level = 5
    OPTIONS = {"per_type": (bool, False)}

    def check(self, obs):
        key = obs.type if self.options["per_type"] else ""
        return [self.alert(obs, f"message {obs.type}", {"seq": obs.seq}, dedup_key=key)]


class Broken(Rule):
    """Règle factice qui plante toujours."""

    id = "TEST-002"
    name = "broken"
    level = 1

    def check(self, obs):
        raise RuntimeError("bogue")


def _at(seconds: float):
    return FIXED_TIME + timedelta(seconds=seconds)


def test_alert_json_format():
    engine = RuleEngine([EveryMessage(FLEET)], cooldown_s=60)
    (alert,) = engine.process(decoded(heartbeat_message(), 4, 190, seq=7), FIXED_TIME)
    assert alert.to_dict() == {
        "timestamp": "2026-01-02T03:04:05.678+00:00",
        "sensor": "chergui",
        "format_version": 1,
        "rule": {"id": "TEST-001", "name": "every_message", "level": 5, "category": "detection"},
        "description": "message HEARTBEAT",
        "sysid": 4,
        "compid": 190,
        "evidence": {"seq": 7},
    }


def test_cooldown_suppresses_repeats_and_counts_them():
    engine = RuleEngine([EveryMessage(FLEET)], cooldown_s=10)
    message = decoded(heartbeat_message())
    emitted = [engine.process(message, _at(t)) for t in (0, 1, 2, 9.9, 10, 11)]
    assert [len(a) for a in emitted] == [1, 0, 0, 0, 1, 0]
    assert "suppressed" not in emitted[0][0].evidence
    assert emitted[4][0].evidence["suppressed"] == 3
    assert (engine.stats.alerts, engine.stats.suppressed) == (2, 4)


def test_cooldown_is_per_emitter_and_per_dedup_key():
    engine = RuleEngine([EveryMessage(FLEET, {"per_type": True})], cooldown_s=60)
    first = engine.process(decoded(heartbeat_message(), 1), FIXED_TIME)
    other_emitter = engine.process(decoded(heartbeat_message(), 2), FIXED_TIME)
    from pymavlink.dialects.v20 import ardupilotmega as mavlink

    other_type = engine.process(decoded(mavlink.MAVLink_system_time_message(0, 0), 1), FIXED_TIME)
    assert len(first) == len(other_emitter) == len(other_type) == 1


def test_zero_cooldown_emits_everything():
    engine = RuleEngine([EveryMessage(FLEET)], cooldown_s=0)
    message = decoded(heartbeat_message())
    assert sum(len(engine.process(message, FIXED_TIME)) for _ in range(5)) == 5


def test_broken_rule_does_not_stop_other_rules():
    errors = io.StringIO()
    engine = RuleEngine([Broken(FLEET), EveryMessage(FLEET)], cooldown_s=0, errors=errors)
    assert len(engine.process(decoded(heartbeat_message()), FIXED_TIME)) == 1
    assert engine.stats.rule_errors == 1
    assert "TEST-002" in errors.getvalue()


def test_rule_options_are_validated():
    with pytest.raises(ConfigError, match="rules.every_message"):
        EveryMessage(FLEET, {"per_typ": True})
    assert not EveryMessage(FLEET, {"enabled": False}).enabled


def test_build_rules_rejects_unknown_section(monkeypatch):
    monkeypatch.setattr(rules_module, "RULES", {"every_message": EveryMessage})
    fleet = parse_config(
        {
            **{"allowed_emitters": [{"name": "d", "sysid": 1, "compids": [1]}]},
            "rules": {"every_mesage": {}},
        }
    )
    with pytest.raises(ConfigError, match="règle\\(s\\) inconnue\\(s\\)"):
        build_rules(fleet)


def test_build_rules_skips_disabled(monkeypatch):
    monkeypatch.setattr(rules_module, "RULES", {"every_message": EveryMessage})
    fleet = parse_config(
        {
            "allowed_emitters": [{"name": "d", "sysid": 1, "compids": [1]}],
            "rules": {"every_message": {"enabled": False}},
        }
    )
    assert build_rules(fleet) == []


def test_watch_writes_alerts_to_every_output():
    engine = RuleEngine([EveryMessage(FLEET)], cooldown_s=0)
    first, second = io.StringIO(), io.StringIO()
    stats = watch([make_heartbeat(1) * 2], engine, [first, second], clock=lambda: FIXED_TIME)
    assert stats.alerts == 2 and stats.messages == 2
    assert first.getvalue() == second.getvalue()
    assert [json.loads(line)["rule"]["id"] for line in first.getvalue().splitlines()] == [
        "TEST-001"
    ] * 2


def test_cli_watch_end_to_end(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rules_module, "RULES", {"every_message": EveryMessage})
    config = tmp_path / "flotte.yaml"
    config.write_text(
        "allowed_emitters:\n  - {name: d, sysid: 1, compids: [1]}\nalerts: {cooldown_s: 0}\n"
    )
    capture = tmp_path / "capture.bin"
    capture.write_bytes(make_heartbeat(1) * 3)
    alerts_file = tmp_path / "alerts.json"
    code = main(
        [
            "watch",
            "--source",
            f"file:{capture}",
            "--config",
            str(config),
            "--alerts-file",
            str(alerts_file),
        ]
    )
    assert code == 0
    out = capsys.readouterr()
    assert len(out.out.splitlines()) == 3
    assert alerts_file.read_text() == out.out
    assert "3 alertes" in out.err


def test_cli_watch_rejects_invalid_config(tmp_path, capsys):
    config = tmp_path / "flotte.yaml"
    config.write_text("allowed_emitters: []\n")
    assert main(["watch", "--source", "file:/dev/null", "--config", str(config)]) == 2
    assert "configuration invalide" in capsys.readouterr().err

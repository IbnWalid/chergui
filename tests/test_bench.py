"""Tests de ``chergui bench`` : les mesures sont vérifiées sur des cas comptés à la main."""

import hashlib
import json
from datetime import timedelta

import pytest
import yaml
from conftest import FIXED_TIME
from test_sources import beats, write_tlog

from chergui.bench import BenchError, Event, Recording, evaluate, load_manifest, score
from chergui.cli import main

FLEET = {
    "allowed_emitters": [{"name": f"d{i}", "sysid": i, "compids": [1]} for i in (1, 2)],
    "alerts": {"cooldown_s": 0},
}


def iso(seconds: float) -> str:
    return (FIXED_TIME + timedelta(seconds=seconds)).isoformat()


def alert(rule: str, seconds: float, sysid: int = 1, category: str = "detection") -> dict:
    rule_part = {"id": rule, "category": category}
    return {"timestamp": iso(seconds), "rule": rule_part, "sysid": sysid, "description": "x"}


def event(rule: str, start: float, end: float, sysid: int | None = None) -> Event:
    at = [FIXED_TIME + timedelta(seconds=s) for s in (start, end)]
    return Event(rule, *at, sysid)


def test_scores_counted_by_hand(tmp_path):
    """2 événements dont 1 détecté (2 alertes), 1 alerte hors événement, en 30 min."""
    recording = Recording(tmp_path, (event("CHG-004", 10, 20, 1), event("CHG-004", 100, 110, 1)))
    alerts = [alert("CHG-004", 13), alert("CHG-004", 34), alert("CHG-004", 60)]
    scores, false_alerts, missed = score(alerts, recording, hours=0.5, grace_s=15)
    result = scores["CHG-004"].to_dict()
    assert (result["events"], result["detected"], result["recall"]) == (2, 1, 0.5)
    assert (result["true_alerts"], result["false_alerts"]) == (2, 1)
    assert result["precision"] == pytest.approx(2 / 3)
    assert result["false_per_hour"] == 2
    assert result["delay_median_s"] == result["delay_max_s"] == 3
    assert [a["timestamp"] for a in false_alerts] == [iso(60)]
    assert [e.start for e in missed] == [FIXED_TIME + timedelta(seconds=100)]


@pytest.mark.parametrize(
    "wrong",
    [
        alert("CHG-004", 15, sysid=2),  # autre drone
        alert("CHG-007", 15),  # autre règle
        alert("CHG-004", 9.9),  # avant l'événement : une coïncidence n'est pas une détection
        alert("CHG-004", 35.1),  # après la tolérance
    ],
)
def test_near_misses_are_false_alerts(tmp_path, wrong):
    recording = Recording(tmp_path, (event("CHG-004", 10, 20, 1),))
    scores, false_alerts, missed = score([wrong], recording, 1, grace_s=15)
    assert scores["CHG-004"].detected == 0 and len(missed) == 1
    assert false_alerts == [wrong]


def test_posture_health_and_unevaluated_rules_are_left_out(tmp_path):
    recording = Recording(tmp_path, (), frozenset({"CHG-003"}))
    ignored = [alert("CHG-005", 1, category="posture"), alert("CHG-001", 1)]
    scores, false_alerts, _ = score(ignored, recording, 1, 15)
    assert list(scores) == ["CHG-003"] and false_alerts == []
    empty = scores["CHG-003"].to_dict()
    assert empty["recall"] is None and empty["precision"] is None
    assert empty["false_per_hour"] == 0


@pytest.fixture
def manifest(tmp_path):
    """Drone 2 muet de 20 s à 45 s ; une seconde capture, normale, de la même durée."""
    always = range(61)
    write_tlog(tmp_path / "perte.tlog", beats({1: always, 2: [*range(20), *range(45, 61)]}))
    write_tlog(tmp_path / "normal.tlog", beats({1: always, 2: always}))
    (tmp_path / "fleet.yaml").write_text(yaml.safe_dump(FLEET))
    digest = hashlib.sha256((tmp_path / "perte.tlog").read_bytes()).hexdigest()
    data = {
        "name": "essai",
        "fleet": "fleet.yaml",
        "recordings": [
            {
                "file": "perte.tlog",
                "sha256": digest,
                "events": [{"rule": "CHG-009", "sysid": 2, "start": iso(19), "end": iso(45)}],
            },
            {"file": "normal.tlog"},
        ],
    }
    path = tmp_path / "manifest.yaml"
    path.write_text(yaml.safe_dump(data))
    return path


def test_end_to_end_on_capture_time(manifest):
    report = evaluate(load_manifest(manifest))
    result = report["rules"]["CHG-009"]
    assert (result["events"], result["detected"], result["false_alerts"]) == (1, 1, 0)
    assert result["true_alerts"] == 2  # perte, puis retour
    assert 10 <= result["delay_median_s"] <= 11.1
    assert result["hours"] == pytest.approx(2 / 60, abs=1e-3)  # la capture normale compte aussi


def test_command_line(manifest, tmp_path, capsys):
    assert main(["bench", str(manifest)]) == 0
    assert "| CHG-009 | 1 | 1 | 1,00 | 2 | 0 | 1,00 | 0,00 |" in capsys.readouterr().out
    out = tmp_path / "r.json"
    assert main(["bench", str(manifest), "--format", "json", "--output", str(out)]) == 0
    assert json.loads(out.read_text())[0]["name"] == "essai"


def test_modified_capture_is_refused(manifest, capsys):
    with (manifest.parent / "perte.tlog").open("ab") as handle:
        handle.write(b"x")
    assert main(["bench", str(manifest)]) == 2
    assert "SHA-256" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"seuil": 3}, "inconnue"),
        ({"recordings": []}, "non vide"),
        ({"grace_s": -1}, "≥ 0"),
        (
            {"recordings": [{"file": "a.tlog", "events": [
                {"rule": "CHG-01", "start": iso(0), "end": iso(1)}]}]},
            "règle inconnue",
        ),
        (
            {"recordings": [{"file": "a.tlog", "events": [
                {"rule": "CHG-001", "sysid": "1", "start": iso(0), "end": iso(1)}]}]},
            "sysid",
        ),
        ({"recordings": [{"file": "a.tlog", "events": [{"rule": "CHG-001"}]}]}, "absente"),
        (
            {"recordings": [{"file": "a.tlog", "events": [
                {"rule": "CHG-001", "start": iso(5), "end": iso(1)}]}]},
            "précède",
        ),
        (
            {"recordings": [{"file": "a.tlog", "events": [
                {"rule": "CHG-001", "start": "2026-01-01T00:00:00", "end": iso(1)}]}]},
            "fuseau",
        ),
        (
            {"recordings": [{"file": "a.tlog", "rules": ["CHG-003"], "events": [
                {"rule": "CHG-001", "start": iso(0), "end": iso(1)}]}]},
            "non évaluées",
        ),
    ],
)  # fmt: skip
def test_invalid_manifest_is_explained(manifest, change, message):
    data = yaml.safe_load(manifest.read_text()) | change
    manifest.write_text(yaml.safe_dump(data))
    with pytest.raises(BenchError, match=message):
        load_manifest(manifest)


def test_raw_file_without_time_is_refused(manifest, capsys):
    data = yaml.safe_load(manifest.read_text())
    data["recordings"] = [{"file": "x.bin"}]
    manifest.write_text(yaml.safe_dump(data))
    assert main(["bench", str(manifest)]) == 2
    assert "horodatée" in capsys.readouterr().err


def test_one_alert_validates_a_single_event(tmp_path):
    """Événements rapprochés : l'alerte revient au dernier commencé, pas aux deux."""
    recording = Recording(tmp_path, (event("CHG-008", 10, 25), event("CHG-008", 35, 50)))
    scores, false_alerts, missed = score([alert("CHG-008", 36, sysid=0)], recording, 1, 15)
    result = scores["CHG-008"]
    assert (result.detected, result.true_alerts, false_alerts) == (1, 1, [])
    assert result.delays_s == [1] and missed == [recording.events[0]]

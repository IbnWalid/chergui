"""Tests du signe de vie du capteur (CHG-000, catégorie health)."""

import io
import json
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, make_heartbeat

from chergui.cli import main
from chergui.config import load_config
from chergui.engine import RuleEngine
from chergui.sensor import watch
from chergui.sources import Datagram

FLEET = load_config(Path(__file__).parent.parent / "lab" / "fleet.yaml")


def run(chunks, heartbeat_s):
    times = iter(FIXED_TIME + timedelta(seconds=t) for t in range(10_000))
    out = io.StringIO()
    stats = watch(
        chunks,
        RuleEngine([], cooldown_s=0),
        [out],
        clock=lambda: next(times),
        heartbeat_s=heartbeat_s,
    )
    return [json.loads(line) for line in out.getvalue().splitlines()], stats


def test_heartbeat_at_start_then_every_interval_even_without_traffic():
    """1 s par bloc, 95 blocs vides (source inactive), intervalle 30 s : 0, 30, 60, 90."""
    records, stats = run([b""] * 95, heartbeat_s=30)
    assert [r["evidence"]["uptime_s"] for r in records] == [0, 30, 60, 90]
    first = records[0]
    assert first["rule"] == {
        "id": "CHG-000",
        "name": "sensor_health",
        "level": 3,
        "category": "health",
    }
    assert (first["sysid"], first["compid"]) == (0, 0)
    assert stats.alerts == 0  # un signe de vie n'est pas une alerte du bilan


def test_heartbeat_carries_a_summary():
    records, _ = run([make_heartbeat(1)] * 3 + [b""] * 30, heartbeat_s=30)
    assert records[-1]["evidence"]["messages"] == 3


def test_heartbeat_disabled():
    records, _ = run([b""] * 100, heartbeat_s=0)
    assert records == []


def test_file_analysis_has_no_heartbeat(tmp_path, capsys):
    capture = tmp_path / "capture.bin"
    capture.write_bytes(make_heartbeat(1))
    code = main(
        [
            "watch",
            f"--source=file:{capture}",
            "--config",
            str(Path(__file__).parent.parent / "lab" / "fleet.yaml"),
        ]
    )
    assert code == 0
    assert "CHG-000" not in capsys.readouterr().out


# --- paquets perdus par le noyau (v0.7) -------------------------------------------


def lossy(lost: int) -> Datagram:
    """Signal d'inactivité qui porte un nombre de paquets perdus depuis le précédent."""
    signal = Datagram(b"")
    signal.lost = lost
    return signal


def losses(records):
    return [r for r in records if r["evidence"]["event"] == "packet_loss"]


def test_heartbeat_reports_the_total_of_lost_packets():
    """1 s par bloc : 5 paquets perdus puis 2, le signe de vie suivant annonce 7."""
    records, stats = run([b"", lossy(5), lossy(2)] + [b""] * 30, heartbeat_s=30)
    assert [r["evidence"]["lost_packets"] for r in records] == [0, 7]
    assert stats.lost_packets == 7


def test_short_loss_does_not_alert():
    """Une rafale isolée figure dans le signe de vie, sans alerte."""
    records, _ = run([lossy(500)] * 5 + [b""] * 60, heartbeat_s=30)
    assert losses(records) == []


def test_lasting_loss_alerts_once_per_episode():
    """Des pertes pendant 3 périodes de 10 s de suite : une alerte, même si elles continuent."""
    records, stats = run([lossy(3)] * 100, heartbeat_s=30)
    (alert,) = losses(records)
    assert alert["rule"]["id"] == "CHG-000" and alert["rule"]["level"] == 10
    assert alert["evidence"]["duration_s"] == 30
    assert alert["evidence"]["lost"] == pytest.approx(90, abs=3)
    assert stats.alerts == 0  # santé du capteur : hors du bilan des alertes


def test_new_loss_episode_alerts_again_but_not_too_often():
    """Deux épisodes à 1 min d'écart : une alerte ; un troisième 10 min plus tard : une autre."""
    episode, calm = [lossy(1)] * 40, [b""] * 20
    records, _ = run(episode + calm + episode + [b""] * 600 + episode, heartbeat_s=30)
    assert len(losses(records)) == 2


def test_loss_is_reported_without_heartbeat():
    records, _ = run([lossy(1)] * 40, heartbeat_s=0)
    assert len(losses(records)) == 1

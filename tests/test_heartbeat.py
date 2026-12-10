"""Tests du signe de vie du capteur (CHG-000, catégorie health)."""

import io
import json
from datetime import timedelta
from pathlib import Path

from conftest import FIXED_TIME, make_heartbeat

from chergui.cli import main
from chergui.config import load_config
from chergui.engine import RuleEngine
from chergui.sensor import watch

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

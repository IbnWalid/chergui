"""Tests du corpus Remote ID hors ligne : reproductible, bien étiqueté, géométrie juste."""

import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parent.parent / "benchmark"))
import remote_id

from chergui.bench import evaluate, load_manifest
from chergui.geo import haversine_m


def distances(name: str) -> dict[int, float]:
    """Écart (m) entre Remote ID et télémétrie la plus proche dans le temps, par seconde."""
    (case,) = [c for c in remote_id.cases() if c.name == name]
    flight = list(remote_id.fly(case, remote_id.seeded(case.name)))
    telemetry = [(t, m.lat, m.lon) for t, c, m in flight if c == remote_id.AUTOPILOT]
    out = {}
    for t, compid, m in flight:
        if compid == remote_id.MODULE:
            _, lat, lon = min(telemetry, key=lambda x: abs(x[0] - t))
            out[int(t)] = haversine_m(lat / 1e7, lon / 1e7, m.latitude / 1e7, m.longitude / 1e7)
    return out


def test_lie_has_the_announced_distance_and_window():
    gap = distances("decale-640m-0ms")
    assert all(d < 12 for s, d in gap.items() if not 20 <= s < 40)
    assert all(d == pytest.approx(640, abs=12) for s, d in gap.items() if 20 <= s < 40)


def test_delay_and_freeze_follow_the_speed():
    assert distances("retard-3s-20ms")[30] == pytest.approx(60, abs=12)
    assert distances("fige-16ms")[39] == pytest.approx(19 * 16, abs=20)


def test_corpus_is_reproducible_and_labelled(tmp_path):
    (first,), (second,) = (remote_id.generate(tmp_path / d, []) for d in "ab")
    assert first.read_bytes() == second.read_bytes()  # empreintes SHA-256 comprises
    recordings = yaml.safe_load(first.read_text())["recordings"]
    lying = [r["file"] for r in recordings if r["events"]]
    assert len(recordings) == len(remote_id.cases()) and 0 < len(lying) < len(recordings)
    assert not [f for f in lying if f.startswith(("fidele", "precision", "retard"))]


def test_bench_reads_the_corpus(tmp_path):
    """Le rapport existe et couvre chaque mensonge ; ses chiffres ne sont pas des attendus."""
    (manifest,) = remote_id.generate(tmp_path, [])
    result = evaluate(load_manifest(manifest))["rules"]["CHG-011"]
    assert result["events"] == sum(1 for c in remote_id.cases() if c.offset)

"""Tests de la règle CHG-002 « identifiant dupliqué » (incohérences de numéros de séquence)."""

import io
from datetime import timedelta
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded, heartbeat_message, pack

from chergui.config import ConfigError, load_config, parse_config
from chergui.engine import RuleEngine
from chergui.rules.base import Observation
from chergui.rules.duplicate_id import DuplicateId
from chergui.sensor import watch

REPO = Path(__file__).parent.parent
FLEET = parse_config({"allowed_emitters": [{"name": "drone2", "sysid": 2, "compids": [1]}]})


def _run(seqs, rule=None, interval_s=0.25, sysid=2):
    """Passe une suite de numéros de séquence à la règle ; renvoie les alertes."""
    rule = rule or DuplicateId(FLEET)
    alerts = []
    for i, seq in enumerate(seqs):
        message = decoded(heartbeat_message(), sysid, 1, seq=seq)
        obs = Observation.from_message(message, FIXED_TIME + timedelta(seconds=i * interval_s))
        alerts += rule.check(obs)
    return alerts


def test_contiguous_sequence_with_wraparound_is_normal():
    assert _run([(250 + i) % 256 for i in range(40)]) == []


def test_packet_losses_are_tolerated():
    seqs, seq = [], 0
    for i in range(60):
        seq = (seq + (1 if i % 5 else 4)) % 256  # une perte de 3 trames toutes les 5
        seqs.append(seq)
    assert _run(seqs) == []


def test_single_reboot_is_tolerated():
    assert _run(list(range(100, 140)) + list(range(0, 40))) == []


def test_interleaved_emitters_raise_alert():
    """Deux sources au même identifiant : leurs compteurs s'entremêlent."""
    a, b = list(range(10, 30)), list(range(200, 220))
    interleaved = [s for pair in zip(a, b, strict=True) for s in pair]
    alerts = _run(interleaved)
    assert alerts
    alert = alerts[0]
    assert (alert.rule_id, alert.level, alert.sysid, alert.compid) == ("CHG-002", 12, 2, 1)
    assert alert.evidence["anomalies"] == 5
    assert len(alert.evidence["recent_seq"]) <= 12


def test_sporadic_anomalies_outside_window_do_not_alert():
    """Des incohérences espacées de plus que la fenêtre ne s'additionnent pas."""
    seqs = []
    for burst in range(6):
        start = (burst * 97) % 256  # chaque bloc repart ~58 plus loin : 1 incohérence par bloc
        seqs += [(start + i) % 256 for i in range(40)]
    assert _run(seqs, interval_s=1.0) == []  # 1 incohérence toutes les 40 s
    # Contre-épreuve : la même suite resserrée (1 incohérence toutes les 2 s) déclenche.
    assert _run(seqs, interval_s=0.05)


def test_emitters_are_tracked_separately():
    rule = DuplicateId(FLEET)
    assert _run(list(range(0, 30)), rule, sysid=1) == []
    assert _run(list(range(100, 130)), rule, sysid=2) == []


@pytest.mark.parametrize(
    "options", [{"max_gap": 0}, {"max_gap": 200}, {"min_anomalies": 0}, {"window_s": 0}]
)
def test_invalid_options_are_rejected(options):
    with pytest.raises(ConfigError, match="duplicate_id"):
        DuplicateId(FLEET, options)


def test_no_false_positive_on_lab_recording():
    fleet = load_config(REPO / "lab" / "fleet.yaml")
    engine = RuleEngine([DuplicateId(fleet)], cooldown_s=0)
    out = io.StringIO()
    watch([(REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()], engine, [out])
    assert out.getvalue() == ""


def test_fourth_drone_with_duplicate_sysid_is_detected():
    """Un 4e émetteur reprend le sysid 2 du labo : ses trames s'intercalent dans le flux réel."""
    fleet = load_config(REPO / "lab" / "fleet.yaml")
    recording = (REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()
    clones = [pack(heartbeat_message(), 2, 1, seq=(77 + i) % 256) for i in range(20)]
    step = len(recording) // len(clones)
    chunks = []
    for i, clone in enumerate(clones):
        chunks += [recording[i * step : (i + 1) * step], clone]
    times = iter(FIXED_TIME + timedelta(seconds=0.25 * i) for i in range(len(chunks) + 1))
    engine = RuleEngine([DuplicateId(fleet)], cooldown_s=60)
    out = io.StringIO()
    watch(chunks, engine, [out], clock=lambda: next(times))
    assert '"CHG-002"' in out.getvalue() and '"sysid": 2' in out.getvalue()

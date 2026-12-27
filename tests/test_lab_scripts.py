"""Tests des délais maximum du banc de test (lab/scenarios/lib.sh, v0.5.2).

Sans le labo : les fonctions qui lisent le capteur sont remplacées par des
fonctions vides, et les « scénarios » sont de petits scripts temporaires.
"""

import shutil
import subprocess
import time
from pathlib import Path

import pytest

from chergui.config import load_config

LIB = Path(__file__).parent.parent / "lab" / "scenarios" / "lib.sh"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(
    BASH is None or shutil.which("timeout") is None, reason="bash ou timeout absent"
)


def bash(script: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Exécute un script bash qui charge lib.sh (aucun appel à Docker)."""
    full = f'source "{LIB}"\n{script}'
    # Script construit par le test, chemin fixe : rien de non fiable.
    return subprocess.run(  # noqa: S603
        [BASH, "-c", full],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
        env={"PATH": "/usr/bin:/bin", **(env or {})},
    )


def test_wait_for_rule_is_capped_by_max_wait():
    """Un délai demandé de 999 s est ramené à MAX_WAIT_S : l'attente finit, en échec."""
    started = time.monotonic()
    result = bash(
        'alerts_since() { :; }\nwait_for_rule CHG-004 0 999 && echo trouvé || echo "échec $?"',
        env={"MAX_WAIT_S": "2"},
    )
    assert result.stdout.strip() == "échec 1"
    assert time.monotonic() - started < 10


def test_conclude_names_the_scenario_on_failure():
    result = bash(
        "alerts_since() { :; }\nconclude CHG-004 0 999 || true",
        env={"MAX_WAIT_S": "1", "SCENARIO": "04-glitch-gps"},
    )
    assert "✘ Scénario 04-glitch-gps : CHG-004 non détectée en 1 s" in result.stderr


def test_hanging_scenario_is_stopped_and_named(tmp_path):
    """Démo bloquée au scénario 4 : l'arrêt est explicite, et le nettoyage (trap) a lieu."""
    marker = tmp_path / "nettoye"
    scenario = tmp_path / "04-glitch-gps.sh"
    scenario.write_text(
        f"#!/usr/bin/env bash\nsource \"{LIB}\"\ntrap 'touch {marker}' EXIT\nsleep 100 &\nwait\n"
    )
    scenario.chmod(0o755)
    started = time.monotonic()
    result = bash(f'run_scenario "{scenario}" 2 || echo "code $?"')
    assert time.monotonic() - started < 20
    assert result.stdout.strip() == "code 124"
    assert "✘ Scénario 04-glitch-gps : délai maximal dépassé (2 s), arrêté" in result.stderr
    assert marker.exists()


def test_failing_scenario_is_named(tmp_path):
    scenario = tmp_path / "02-station-sol-inconnue.sh"
    scenario.write_text("#!/usr/bin/env bash\nexit 3\n")
    scenario.chmod(0o755)
    result = bash(f'run_scenario "{scenario}" 5 || echo "code $?"')
    assert result.stdout.strip() == "code 3"
    assert "✘ Scénario 02-station-sol-inconnue : échec (code 3)" in result.stderr


def test_scenario_receives_its_name(tmp_path):
    scenario = tmp_path / "07-leurrage-flotte.sh"
    scenario.write_text(f'#!/usr/bin/env bash\nsource "{LIB}"\necho "$SCENARIO"\n')
    scenario.chmod(0o755)
    assert bash(f'run_scenario "{scenario}" 5').stdout.strip() == "07-leurrage-flotte"


def settings_at(tmp_path, gap: str, calls: int = 3) -> list[int]:
    """Heures (s) auxquelles le banc lance ``calls`` réglages d'affilée, MAVProxy factice."""
    script = "gcs() { date +%s; }\n" + "set_param 0 SIM_X 1\n" * calls
    env = {"SETTING_GAP_S": gap, "SETTING_STAMP": str(tmp_path / "heure")}
    return [int(line) for line in bash(script, env=env).stdout.split()]


def test_bench_settings_are_spaced(tmp_path):
    """Trois réglages demandés sans attendre sont espacés du délai voulu."""
    first, second, third = settings_at(tmp_path, "2")
    assert second - first >= 2 and third - second >= 2


def test_spacing_holds_across_scenarios(tmp_path):
    """Le dernier réglage d'un scénario compte pour le premier du suivant (autre processus)."""
    (last,) = settings_at(tmp_path, "2", calls=1)
    (following,) = settings_at(tmp_path, "2", calls=1)
    assert following - last >= 2


def test_unreadable_or_future_stamp_does_not_block(tmp_path):
    for content in ("abc", "99999999999", ""):
        (tmp_path / "heure").write_text(content)
        started = time.monotonic()
        settings_at(tmp_path, "5", calls=1)
        assert time.monotonic() - started < 4


def test_default_gap_exceeds_the_lab_cooldown():
    """L'écart par défaut dépasse l'anti-répétition du labo, avec une marge de 5 s au moins."""
    fleet = load_config(LIB.parent.parent / "fleet.yaml")
    gap = int(bash('echo "$SETTING_GAP_S"').stdout)
    assert gap >= fleet.cooldown_s + 5

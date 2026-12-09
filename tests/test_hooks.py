"""Tests du hook Claude Code « protect-files » (.claude/hooks/protect-files.sh).

Le hook refuse toute écriture de Claude Code dans un fichier sensible ; seule
exception : un modèle ``.env.example`` (noms de variables, aucune valeur).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).parent.parent / ".claude" / "hooks" / "protect-files.sh"

pytestmark = pytest.mark.skipif(
    shutil.which("jq") is None or shutil.which("bash") is None, reason="jq ou bash absent"
)


def hook_allows(path: str) -> bool:
    """Lance le hook comme Claude Code (JSON sur l'entrée standard) ; vrai si autorisé."""
    payload = json.dumps({"tool_input": {"file_path": path}})
    bash = shutil.which("bash")
    # Script du dépôt, chemin fixe, entrée JSON construite par le test : rien de non fiable.
    result = subprocess.run(  # noqa: S603
        [bash, str(HOOK)], input=payload, capture_output=True, text=True, check=False
    )
    assert result.returncode in (0, 2), result.stderr
    return result.returncode == 0


@pytest.mark.parametrize(
    "path",
    [
        "/home/a/projet/.env.example",
        "/home/a/projet/lab/wazuh/wazuh.env.example",
        "/home/a/projet/src/chergui/cli.py",
    ],
)
def test_allowed(path):
    assert hook_allows(path)


@pytest.mark.parametrize(
    "path",
    [
        "/home/a/projet/.env",
        "/home/a/projet/.env.local",
        "/home/a/projet/.env.example.local",
        "/home/a/projet/.env.examples",
        "/home/a/projet/lab/wazuh/secrets/wazuh.env",
        "/home/a/projet/lab/wazuh/secrets/wazuh.env.example",  # secrets/ reste protégé
        "/home/a/projet/.env.d/.env.example",  # dossier .env* : protégé
        "/home/a/.ssh/.env.example",
        "/home/a/projet/cle.key",
        "/home/a/projet/.git/config",
    ],
)
def test_blocked(path):
    assert not hook_allows(path)

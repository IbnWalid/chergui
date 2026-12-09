"""Test minimal : le paquet s'importe et la CLI répond."""

import tomllib
from pathlib import Path

import pytest

import chergui
from chergui.cli import main


def test_version_is_defined():
    assert chergui.__version__


def test_version_comes_from_pyproject_only():
    """Une seule source de vérité : pyproject.toml, lu via importlib.metadata."""
    pyproject = Path(__file__).parent.parent / "pyproject.toml"
    expected = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    assert chergui.__version__ == expected
    source = (Path(chergui.__file__)).read_text(encoding="utf-8")
    assert expected not in source


def test_cli_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert chergui.__version__ in capsys.readouterr().out

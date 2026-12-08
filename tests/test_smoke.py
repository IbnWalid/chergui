"""Test minimal : le paquet s'importe et la CLI répond."""

import pytest

import chergui
from chergui.cli import main


def test_version_is_defined():
    assert chergui.__version__


def test_cli_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert chergui.__version__ in capsys.readouterr().out

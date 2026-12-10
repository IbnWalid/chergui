"""Tests de lab/check_heartbeats.py (vérification de démarrage du labo, v0.5.2)."""

import argparse
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "lab" / "check_heartbeats.py"
spec = importlib.util.spec_from_file_location("check_heartbeats", SCRIPT)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def test_ground_station_does_not_stand_in_for_a_missing_drone():
    """Relevé réel : « sysid 1, 3, 255 » a été accepté comme « Labo OK » ; le drone 2 manque."""
    counts = {1: 2, 3: 2, 255: 5}
    assert check.missing_sysids(counts, [1, 2, 3]) == [2]


def test_single_heartbeat_is_not_enough():
    assert check.missing_sysids({1: 2, 2: 1, 3: 4}, [1, 2, 3]) == [2]


def test_all_expected_drones_present():
    assert check.missing_sysids({1: 2, 2: 3, 3: 2, 255: 1}, [1, 2, 3]) == []


@pytest.mark.parametrize(("text", "expected"), [("1,2,3", [1, 2, 3]), ("3, 1", [1, 3])])
def test_parse_sysids(text, expected):
    assert check.parse_sysids(text) == expected


@pytest.mark.parametrize("text", ["", "a,b", "0", "1,256"])
def test_parse_sysids_rejects_bad_lists(text):
    with pytest.raises(argparse.ArgumentTypeError):
        check.parse_sysids(text)


def test_extract_frames_reads_heartbeat_sysid():
    from conftest import make_heartbeat

    buffer = bytearray(make_heartbeat(2) + make_heartbeat(3)[:5])
    assert check.extract_frames(buffer) == [(2, 0)]
    assert len(buffer) == 5  # trame incomplète conservée

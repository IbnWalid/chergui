"""Tests de la règle CHG-003 « commande non signée »."""

import io
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config
from chergui.engine import RuleEngine
from chergui.rules.base import Observation
from chergui.rules.unsigned_command import UnsignedCommand
from chergui.sensor import watch

REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")
ARM = mavlink.MAV_CMD_COMPONENT_ARM_DISARM


def _arm(target=1):
    return mavlink.MAVLink_command_long_message(target, 1, ARM, 0, 1, 0, 0, 0, 0, 0, 0)


def _check(message, sysid=255, compid=190, signed=False, rule=None):
    obs = Observation.from_message(decoded(message, sysid, compid, signed=signed), FIXED_TIME)
    return (rule or UnsignedCommand(FLEET)).check(obs)


def test_unsigned_command_long_raises_alert():
    (alert,) = _check(_arm())
    assert (alert.rule_id, alert.level, alert.sysid, alert.compid) == ("CHG-003", 8, 255, 190)
    assert alert.evidence == {
        "message_type": "COMMAND_LONG",
        "target_system": 1,
        "target_component": 1,
        "target_name": "drone1",
        "command": ARM,
        "command_name": "MAV_CMD_COMPONENT_ARM_DISARM",
    }
    assert alert.dedup_key == f"COMMAND_LONG:{ARM}"
    assert "MAV_CMD_COMPONENT_ARM_DISARM" in alert.description


def test_signed_command_raises_nothing():
    assert _check(_arm(), signed=True) == []


def test_set_mode_and_command_int_are_commands():
    (set_mode,) = _check(mavlink.MAVLink_set_mode_message(2, 1, 4))
    assert set_mode.evidence["custom_mode"] == 4
    command_int = mavlink.MAVLink_command_int_message(1, 1, 0, 16, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    (alert,) = _check(command_int)
    assert alert.evidence["command_name"] == "MAV_CMD_NAV_WAYPOINT"


def test_mission_upload_is_a_command():
    item = mavlink.MAVLink_mission_item_int_message(1, 1, 3, 3, 16, 0, 1, 0, 0, 0, 0, 0, 0, 10)
    (alert,) = _check(item)
    assert alert.evidence["mission_seq"] == 3


def test_drone_reply_to_ground_station_is_ignored():
    """Téléchargement de mission : le drone renvoie MISSION_ITEM_INT à la station sol."""
    item = mavlink.MAVLink_mission_item_int_message(255, 190, 0, 3, 16, 0, 1, 0, 0, 0, 0, 0, 0, 10)
    assert _check(item, sysid=1, compid=1) == []


def test_telemetry_mission_messages_are_not_commands():
    assert _check(mavlink.MAVLink_mission_current_message(0), sysid=1, compid=1) == []


def test_broadcast_command_is_reported():
    (alert,) = _check(_arm(target=0))
    assert alert.evidence["target_name"] is None
    assert "diffusion" in alert.description


def test_unknown_command_number_is_named_generically():
    command = mavlink.MAVLink_command_long_message(1, 1, 64999, 0, 0, 0, 0, 0, 0, 0, 0)
    (alert,) = _check(command)
    assert alert.evidence["command_name"] == "MAV_CMD_64999"


def test_message_list_is_configurable_and_validated():
    rule = UnsignedCommand(FLEET, {"messages": ["SET_MODE"]})
    assert _check(_arm(), rule=rule) == []
    with pytest.raises(ConfigError, match="inconnus"):
        UnsignedCommand(FLEET, {"messages": ["COMMANDE_LONGUE"]})
    with pytest.raises(ConfigError):
        UnsignedCommand(FLEET, {"messages": []})


def test_no_false_positive_on_lab_telemetry():
    engine = RuleEngine([UnsignedCommand(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch([(REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()], engine, [out])
    assert out.getvalue() == ""

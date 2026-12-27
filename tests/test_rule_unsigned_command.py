"""Tests de la règle CHG-003 « commande non signée »."""

import io
from pathlib import Path

import pytest
from conftest import FIXED_TIME, decoded
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.config import ConfigError, load_config, parse_config
from chergui.engine import RuleEngine
from chergui.rules.base import Observation
from chergui.rules.unsigned_command import UnsignedCommand
from chergui.sensor import watch

REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")
ARM = mavlink.MAV_CMD_COMPONENT_ARM_DISARM
# Même flotte, mais drone1 doit signer.
SIGNED_FLEET = parse_config(
    {
        "allowed_emitters": [
            {"name": "drone1", "sysid": 1, "compids": [1], "signing_expected": True},
            {"name": "drone2", "sysid": 2, "compids": [1]},
            {"name": "gcs", "sysid": 255, "compids": [190], "role": "ground_station"},
        ]
    }
)


def _arm(target=1):
    return _command(ARM, target)


def _command(command, target=1):
    return mavlink.MAVLink_command_long_message(target, 1, command, 0, 1, 0, 0, 0, 0, 0, 0)


def _check(message, sysid=255, compid=190, signed=False, rule=None):
    obs = Observation.from_message(decoded(message, sysid, compid, signed=signed), FIXED_TIME)
    return (rule or UnsignedCommand(FLEET)).check(obs)


def test_unsigned_command_long_raises_alert():
    (alert,) = _check(_arm())
    assert (alert.rule_id, alert.level, alert.sysid, alert.compid) == ("CHG-003", 8, 255, 190)
    assert alert.evidence == {
        "message_type": "COMMAND_LONG",
        "criticality": "critical",
        "signing_expected": False,
        "signature": "absent",
        "target_system": 1,
        "target_component": 1,
        "target_name": "drone1",
        "command": ARM,
        "command_name": "MAV_CMD_COMPONENT_ARM_DISARM",
    }
    assert alert.dedup_key == f"COMMAND_LONG:{ARM}"
    assert "MAV_CMD_COMPONENT_ARM_DISARM" in alert.description
    assert "critique" in alert.description


def test_read_commands_raise_nothing():
    """Le bruit du labo : MAVProxy demande la position de départ à chaque connexion."""
    assert _check(_command(mavlink.MAV_CMD_GET_HOME_POSITION)) == []
    assert _check(_command(mavlink.MAV_CMD_REQUEST_MESSAGE)) == []
    assert _check(mavlink.MAVLink_param_request_list_message(1, 1)) == []
    assert _check(mavlink.MAVLink_mission_request_list_message(1, 1, 0)) == []


@pytest.mark.parametrize(
    ("message", "fleet", "level"),
    [
        (_command(mavlink.MAV_CMD_SET_MESSAGE_INTERVAL), FLEET, 6),  # contrôle
        (_command(mavlink.MAV_CMD_DO_SET_MODE), FLEET, 8),  # critique
        (_command(mavlink.MAV_CMD_SET_MESSAGE_INTERVAL), SIGNED_FLEET, 10),
        (_command(mavlink.MAV_CMD_DO_SET_MODE), SIGNED_FLEET, 12),
        (_command(mavlink.MAV_CMD_DO_SET_MODE, target=2), SIGNED_FLEET, 8),  # drone2 ne signe pas
    ],
)
def test_level_depends_on_criticality_and_expected_signing(message, fleet, level):
    (alert,) = _check(message, rule=UnsignedCommand(fleet))
    assert alert.level == level
    assert alert.evidence["signing_expected"] is (level >= 10)


def test_unknown_command_number_counts_as_control():
    """Prudence : une commande inconnue n'est jamais classée « lecture »."""
    (alert,) = _check(_command(64999))
    assert (alert.level, alert.evidence["criticality"]) == (6, "control")


def test_param_set_is_critical_and_names_the_parameter():
    message = mavlink.MAVLink_param_set_message(1, 1, b"SIM_GPS1_GLTCH_X", 0.01, 9)
    (alert,) = _check(message)
    assert (alert.level, alert.evidence["param_id"]) == (8, "SIM_GPS1_GLTCH_X")


def test_broadcast_is_expected_signed_if_a_vehicle_expects_it():
    (alert,) = _check(_arm(target=0), rule=UnsignedCommand(SIGNED_FLEET))
    assert alert.level == 12


def test_signed_command_raises_nothing_when_target_expects_signing():
    assert _check(_arm(), signed=True, rule=UnsignedCommand(SIGNED_FLEET)) == []


def test_unexpected_signature_is_as_suspect_as_none():
    (alert,) = _check(_arm(), signed=True)
    assert (alert.level, alert.evidence["signature"]) == (8, "unexpected")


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


def test_threshold_is_configurable_and_validated():
    rule = UnsignedCommand(FLEET, {"min_criticality": "critical"})
    assert _check(_command(mavlink.MAV_CMD_SET_MESSAGE_INTERVAL), rule=rule) == []
    assert len(_check(_arm(), rule=rule)) == 1
    for bad in ("read", "tout"):
        with pytest.raises(ConfigError, match="min_criticality"):
            UnsignedCommand(FLEET, {"min_criticality": bad})


def test_no_false_positive_on_lab_telemetry():
    engine = RuleEngine([UnsignedCommand(FLEET)], cooldown_s=0)
    out = io.StringIO()
    watch([(REPO / "tests/data/sitl_3drones_10s.bin").read_bytes()], engine, [out])
    assert out.getvalue() == ""


def test_manual_control_target_is_found():
    message = mavlink.MAVLink_manual_control_message(1, 0, 0, 500, 0, 0)
    (alert,) = _check(message)
    assert (alert.level, alert.evidence["target_system"]) == (6, 1)
    assert "vers sysid 1" in alert.description

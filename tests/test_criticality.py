"""Tests de la classification des commandes par criticité."""

import pytest
from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.criticality import (
    CONTROL,
    CRITICAL,
    CRITICAL_COMMANDS,
    MESSAGE_CRITICALITY,
    READ,
    READ_COMMANDS,
    at_least,
    command_criticality,
    criticality,
)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (mavlink.MAV_CMD_COMPONENT_ARM_DISARM, CRITICAL),
        (mavlink.MAV_CMD_DO_SET_MODE, CRITICAL),
        (mavlink.MAV_CMD_NAV_LAND, CRITICAL),
        (mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, CRITICAL),
        (mavlink.MAV_CMD_DO_FLIGHTTERMINATION, CRITICAL),
        (mavlink.MAV_CMD_GET_HOME_POSITION, READ),
        (mavlink.MAV_CMD_REQUEST_MESSAGE, READ),
        (mavlink.MAV_CMD_SET_MESSAGE_INTERVAL, CONTROL),
        (64999, CONTROL),  # inconnue : prudence
    ],
)
def test_command_criticality(command, expected):
    assert command_criticality(command) == expected


def test_tables_do_not_overlap():
    assert not READ_COMMANDS & CRITICAL_COMMANDS


def test_message_names_exist_in_dialect():
    known = {cls.msgname for cls in mavlink.mavlink_map.values()}
    assert set(MESSAGE_CRITICALITY) <= known


def test_criticality_of_messages():
    assert criticality(mavlink.MAVLink_heartbeat_message(2, 3, 0, 0, 4, 3)) is None
    assert criticality(mavlink.MAVLink_set_mode_message(1, 1, 4)) == CRITICAL
    long = mavlink.MAVLink_command_long_message(1, 1, 410, 0, 0, 0, 0, 0, 0, 0, 0)
    assert criticality(long) == READ


def test_at_least():
    assert at_least(CRITICAL, CONTROL) and at_least(CONTROL, CONTROL)
    assert not at_least(READ, CONTROL) and not at_least(None, READ)

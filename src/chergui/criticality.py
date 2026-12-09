"""Criticité des commandes MAVLink : lecture, contrôle ou critique (voir ADR-0007).

- **lecture** (``read``) : demande une information, ne change rien au véhicule
  (ex. ``MAV_CMD_GET_HOME_POSITION``, ``PARAM_REQUEST_LIST``) ;
- **contrôle** (``control``) : modifie le comportement courant sans toucher à la
  sûreté (ex. consigne de position, fréquence d'un flux de télémétrie) ;
- **critique** (``critical``) : armement, mode de vol, mission, paramètres,
  atterrissage ou retour forcé, redémarrage, terminaison de vol.

Principe de prudence : une commande ``MAV_CMD`` inconnue de cette table est
classée **contrôle**, jamais lecture. Un message qui n'est pas une commande
renvoie ``None``.
"""

from pymavlink.dialects.v20 import ardupilotmega as mavlink

READ = "read"
CONTROL = "control"
CRITICAL = "critical"
LEVELS = (READ, CONTROL, CRITICAL)  # ordre croissant
RANK = {name: rank for rank, name in enumerate(LEVELS)}

# Messages de commande (hors COMMAND_LONG / COMMAND_INT, classés par MAV_CMD).
MESSAGE_CRITICALITY = {
    # Lecture
    "PARAM_REQUEST_LIST": READ,
    "PARAM_REQUEST_READ": READ,
    "PARAM_EXT_REQUEST_LIST": READ,
    "PARAM_EXT_REQUEST_READ": READ,
    "MISSION_REQUEST_LIST": READ,
    "MISSION_REQUEST": READ,
    "MISSION_REQUEST_INT": READ,
    "REQUEST_DATA_STREAM": READ,
    "LOG_REQUEST_LIST": READ,
    "LOG_REQUEST_DATA": READ,
    # Contrôle
    "SET_POSITION_TARGET_LOCAL_NED": CONTROL,
    "SET_POSITION_TARGET_GLOBAL_INT": CONTROL,
    "SET_ATTITUDE_TARGET": CONTROL,
    "MANUAL_CONTROL": CONTROL,
    "RC_CHANNELS_OVERRIDE": CONTROL,
    "MISSION_SET_CURRENT": CONTROL,
    "GPS_INJECT_DATA": CONTROL,
    # Critique : mode, mission, paramètres, repères de sûreté, journaux
    "SET_MODE": CRITICAL,
    "MISSION_ITEM": CRITICAL,
    "MISSION_ITEM_INT": CRITICAL,
    "MISSION_COUNT": CRITICAL,
    "MISSION_CLEAR_ALL": CRITICAL,
    "MISSION_WRITE_PARTIAL_LIST": CRITICAL,
    "PARAM_SET": CRITICAL,
    "PARAM_EXT_SET": CRITICAL,
    "SET_HOME_POSITION": CRITICAL,
    "SET_GPS_GLOBAL_ORIGIN": CRITICAL,
    "FENCE_POINT": CRITICAL,
    "RALLY_POINT": CRITICAL,
    "LOG_ERASE": CRITICAL,
}


def _ids(*names: str) -> frozenset[int]:
    return frozenset(getattr(mavlink, name) for name in names)


READ_COMMANDS = _ids(
    "MAV_CMD_GET_HOME_POSITION",
    "MAV_CMD_GET_MESSAGE_INTERVAL",
    "MAV_CMD_REQUEST_MESSAGE",
    "MAV_CMD_REQUEST_AUTOPILOT_CAPABILITIES",
    "MAV_CMD_REQUEST_PROTOCOL_VERSION",
    "MAV_CMD_REQUEST_CAMERA_INFORMATION",
    "MAV_CMD_REQUEST_FLIGHT_INFORMATION",
)
CRITICAL_COMMANDS = _ids(
    "MAV_CMD_COMPONENT_ARM_DISARM",
    "MAV_CMD_DO_SET_MODE",
    "MAV_CMD_NAV_LAND",
    "MAV_CMD_NAV_LAND_LOCAL",
    "MAV_CMD_NAV_RETURN_TO_LAUNCH",
    "MAV_CMD_NAV_TAKEOFF",
    "MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN",
    "MAV_CMD_PREFLIGHT_STORAGE",
    "MAV_CMD_PREFLIGHT_CALIBRATION",
    "MAV_CMD_DO_FLIGHTTERMINATION",
    "MAV_CMD_DO_PARACHUTE",
    "MAV_CMD_DO_MOTOR_TEST",
    "MAV_CMD_DO_SET_HOME",
    "MAV_CMD_DO_SET_PARAMETER",
    "MAV_CMD_DO_SET_MISSION_CURRENT",
    "MAV_CMD_MISSION_START",
    "MAV_CMD_DO_FENCE_ENABLE",
)
COMMAND_MESSAGES = frozenset({"COMMAND_LONG", "COMMAND_INT"})


def command_criticality(command: int) -> str:
    """Renvoie la criticité d'un numéro ``MAV_CMD`` (inconnu : contrôle)."""
    if command in CRITICAL_COMMANDS:
        return CRITICAL
    if command in READ_COMMANDS:
        return READ
    return CONTROL


def criticality(message: mavlink.MAVLink_message) -> str | None:
    """Renvoie la criticité d'un message de commande, ou ``None`` si ce n'en est pas un."""
    msg_type = message.get_type()
    if msg_type in COMMAND_MESSAGES:
        return command_criticality(message.command)
    return MESSAGE_CRITICALITY.get(msg_type)


def at_least(value: str | None, threshold: str) -> bool:
    """Indique si la criticité ``value`` atteint ``threshold`` (``None`` : jamais)."""
    return value is not None and RANK[value] >= RANK[threshold]

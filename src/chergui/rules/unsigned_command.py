"""Règle CHG-003 « commande non signée » : message de commande sans bloc de signature.

Une commande (changement de mode, armement, mission…) qui n'est pas signée peut
avoir été forgée par n'importe quel émetteur présent sur le lien. Le capteur
l'**observe** et alerte ; il ne bloque rien (charte).

« Signée » signifie ici « porte un bloc de signature » : sans clé, le capteur ne
peut pas vérifier la signature (voir ADR-0003, TM-004). Une commande avec une
fausse signature n'est donc pas signalée par cette règle.

Sens du message : seules comptent les commandes destinées à un **véhicule**.
Quand une station sol télécharge une mission, le drone lui renvoie des
MISSION_ITEM_INT / MISSION_COUNT ; leur cible est une station sol déclarée
(``role: ground_station``), ils sont donc ignorés.
"""

from typing import Any

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.rules.base import Observation, Rule

# Messages qui font agir ou modifient un véhicule. Parmi les MISSION_*, on exclut
# les accusés (ACK), requêtes de lecture (REQUEST*) et la télémétrie (CURRENT,
# ITEM_REACHED), émis en fonctionnement normal.
DEFAULT_COMMANDS = [
    "COMMAND_LONG",
    "COMMAND_INT",
    "SET_MODE",
    "MISSION_ITEM",
    "MISSION_ITEM_INT",
    "MISSION_COUNT",
    "MISSION_CLEAR_ALL",
    "MISSION_SET_CURRENT",
    "MISSION_WRITE_PARTIAL_LIST",
]
KNOWN_MESSAGES = {msg_class.msgname for msg_class in mavlink.mavlink_map.values()}


class UnsignedCommand(Rule):
    """Alerte sur toute commande destinée à un véhicule sans bloc de signature."""

    id = "CHG-003"
    name = "unsigned_command"
    level = 8
    OPTIONS = {"messages": (list, DEFAULT_COMMANDS)}

    def __init__(self, *args, **kwargs) -> None:
        """Valide la liste des messages de commande surveillés."""
        super().__init__(*args, **kwargs)
        messages = self.options["messages"]
        unknown = sorted(m for m in messages if not isinstance(m, str) or m not in KNOWN_MESSAGES)
        if unknown or not messages:
            raise ConfigError(
                "rules.unsigned_command.messages : noms de messages MAVLink attendus, "
                f"inconnus : {unknown}"
            )
        self._commands = frozenset(messages)

    def check(self, obs: Observation) -> list[Alert]:
        """Renvoie une alerte si l'observation est une commande non signée vers un véhicule."""
        if obs.type not in self._commands or obs.signature_present:
            return []
        message = obs.message
        target = getattr(message, "target_system", None)
        if target in self.fleet.ground_station_sysids:
            return []  # réponse d'un drone à une station sol, pas une commande
        evidence: dict[str, Any] = {
            "message_type": obs.type,
            "target_system": target,
            "target_component": getattr(message, "target_component", None),
            "target_name": self.fleet.emitter_name(target) if target else None,
        }
        detail = obs.type
        dedup = obs.type
        if obs.type in ("COMMAND_LONG", "COMMAND_INT"):
            command_name = _command_name(message.command)
            evidence |= {"command": message.command, "command_name": command_name}
            detail = f"{obs.type} {command_name}"
            dedup = f"{obs.type}:{message.command}"
        elif obs.type == "SET_MODE":
            evidence |= {"base_mode": message.base_mode, "custom_mode": message.custom_mode}
        elif hasattr(message, "seq"):
            evidence["mission_seq"] = message.seq
        target_text = "diffusion (tous)" if target == 0 else f"sysid {target}"
        description = (
            f"Commande non signée : {detail} de sysid {obs.sysid}/compid {obs.compid} "
            f"vers {target_text}"
        )
        return [self.alert(obs, description, evidence, dedup_key=dedup)]


def _command_name(command: int) -> str:
    """Renvoie le nom MAV_CMD d'un numéro de commande, ou « MAV_CMD_<n> » s'il est inconnu."""
    entry = mavlink.enums["MAV_CMD"].get(command)
    return entry.name if entry is not None else f"MAV_CMD_{command}"

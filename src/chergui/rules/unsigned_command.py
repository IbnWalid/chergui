"""Règle CHG-003 « commande non signée » : commande de contrôle ou critique sans signature.

Une commande qui fait agir un véhicule (changement de mode, armement, mission,
paramètres…) et qui n'est pas signée peut avoir été forgée par n'importe quel
émetteur présent sur le lien. Le capteur l'**observe** et alerte ; il ne bloque
rien (charte).

Bruit réduit (ADR-0007) : les commandes de **lecture** (ex.
``MAV_CMD_GET_HOME_POSITION``) sont ignorées ; l'absence de signature d'une
liaison, en tant que telle, relève de CHG-005 (alerte de posture). Le niveau
dépend de la criticité de la commande et de ce qui était attendu pour la cible :

=============  =========================  =========================
criticité      signature non attendue     signature attendue
=============  =========================  =========================
contrôle       6                          10
critique       8                          12
=============  =========================  =========================

« Signée » signifie « porte un bloc de signature » : sans clé, le capteur ne
peut pas vérifier la signature (ADR-0003, TM-004). Un bloc de signature ne fait donc
taire la règle que si la cible déclare la signature attendue (``signing_expected``) :
elle seule la vérifie. Sinon il est lui-même suspect (v0.6.1). Limite : vers une cible
qui attend la signature, un faux bloc reste indiscernable (la cible le rejettera).

Sens du message : seules comptent les commandes destinées à un **véhicule**.
Les réponses d'un drone à une station sol déclarée (``role: ground_station``),
par exemple pendant un téléchargement de mission, sont ignorées.
"""

from typing import Any

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.criticality import CONTROL, CRITICAL, LEVELS, READ, at_least, criticality
from chergui.rules.base import Observation, Rule

LEVEL_BY_CONTEXT = {
    (CONTROL, False): 6,
    (CRITICAL, False): 8,
    (CONTROL, True): 10,
    (CRITICAL, True): 12,
}


class UnsignedCommand(Rule):
    """Alerte sur une commande de contrôle ou critique, sans signature, vers un véhicule."""

    id = "CHG-003"
    name = "unsigned_command"
    level = 8
    OPTIONS = {"min_criticality": (str, CONTROL)}

    def __init__(self, *args, **kwargs) -> None:
        """Valide le seuil de criticité surveillé."""
        super().__init__(*args, **kwargs)
        threshold = self.options["min_criticality"]
        if threshold not in (CONTROL, CRITICAL):
            raise ConfigError(
                "rules.unsigned_command.min_criticality : « control » ou « critical » attendu "
                f"(niveaux connus : {list(LEVELS)}, « {READ} » exclu), reçu {threshold!r}"
            )
        self._threshold = threshold

    def check(self, obs: Observation) -> list[Alert]:
        """Renvoie une alerte si l'observation est une commande non signée vers un véhicule."""
        level_name = criticality(obs.message)
        if not at_least(level_name, self._threshold):
            return []
        message = obs.message
        # MANUAL_CONTROL nomme sa cible « target » et non « target_system ».
        target = getattr(message, "target_system", getattr(message, "target", None))
        if target in self.fleet.ground_station_sysids:
            return []  # réponse d'un drone à une station sol, pas une commande
        expected = self._signing_expected(target, obs.signature_present)
        if obs.signature_present and expected:
            return []
        # Bloc de signature que rien n'annonce : 13 octets quelconques suffisent à le
        # fabriquer, et un drone sans clé accepte la trame. Il ne doit pas faire taire
        # la règle (TM-004) : même niveau qu'une commande non signée.
        unexpected = obs.signature_present
        evidence: dict[str, Any] = {
            "message_type": obs.type,
            "criticality": level_name,
            "signing_expected": expected,
            "signature": "unexpected" if unexpected else "absent",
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
        elif obs.type in ("PARAM_SET", "PARAM_EXT_SET"):
            evidence["param_id"] = _text(message.param_id)
        elif hasattr(message, "seq"):
            evidence["mission_seq"] = message.seq
        target_text = "diffusion (tous)" if target == 0 else f"sysid {target}"
        description = (
            f"Commande {'critique' if level_name == CRITICAL else 'de contrôle'} "
            f"{'à signature non attendue, invérifiable' if unexpected else 'non signée'} : "
            f"{detail} de sysid {obs.sysid}/compid {obs.compid} vers {target_text}"
            + (" (signature attendue)" if expected else "")
        )
        level = LEVEL_BY_CONTEXT[(level_name, expected)]
        return [self.alert(obs, description, evidence, dedup_key=dedup, level=level)]

    def _signing_expected(self, target: int | None, signed: bool) -> bool:
        """Signature attendue pour la cible.

        En diffusion : sans signature, il suffit qu'un véhicule l'attende (alerte plus
        grave) ; avec un bloc de signature, il faut que **tous** l'attendent, car un seul
        véhicule qui ne la vérifie pas exécuterait une commande forgée.
        """
        if target == 0:
            waiting = [e.signing_expected for e in self.fleet.emitters if e.role == "vehicle"]
            return bool(waiting) and (all(waiting) if signed else any(waiting))
        return self.fleet.signing_expected(target)


def _command_name(command: int) -> str:
    """Renvoie le nom MAV_CMD d'un numéro de commande, ou « MAV_CMD_<n> » s'il est inconnu."""
    entry = mavlink.enums["MAV_CMD"].get(command)
    return entry.name if entry is not None else f"MAV_CMD_{command}"


def _text(value: object) -> str:
    """Convertit un champ texte MAVLink (bytes ou str, complété par des zéros) en str."""
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return str(value).rstrip("\x00")

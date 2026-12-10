"""Règles de détection de Chergui et leur registre.

Chaque règle est déclarée dans ``RULES`` sous son nom de configuration
(section ``rules.<nom>`` du fichier YAML). Une section au nom inconnu est
refusée : une faute de frappe ne doit pas laisser une règle mal réglée.
"""

from chergui.config import ConfigError, FleetConfig
from chergui.rules.base import Observation, Rule
from chergui.rules.duplicate_id import DuplicateId
from chergui.rules.fleet_gnss import FleetGnss
from chergui.rules.gps_jump import GpsJump
from chergui.rules.internal_consistency import InternalConsistency
from chergui.rules.link_lost import LinkLost
from chergui.rules.radio_link import RadioLink
from chergui.rules.remote_id import RemoteIdMismatch
from chergui.rules.replay import Replay
from chergui.rules.unknown_emitter import UnknownEmitter
from chergui.rules.unsigned_command import UnsignedCommand
from chergui.rules.unsigned_link import UnsignedLink

RULES: dict[str, type[Rule]] = {
    UnknownEmitter.name: UnknownEmitter,
    DuplicateId.name: DuplicateId,
    UnsignedCommand.name: UnsignedCommand,
    GpsJump.name: GpsJump,
    UnsignedLink.name: UnsignedLink,
    Replay.name: Replay,
    InternalConsistency.name: InternalConsistency,
    FleetGnss.name: FleetGnss,
    LinkLost.name: LinkLost,
    RadioLink.name: RadioLink,
    RemoteIdMismatch.name: RemoteIdMismatch,
}


def build_rules(fleet: FleetConfig) -> list[Rule]:
    """Instancie les règles actives à partir de la configuration."""
    unknown = sorted(set(fleet.rules) - set(RULES))
    if unknown:
        raise ConfigError(f"rules : règle(s) inconnue(s) {unknown} ; connues : {sorted(RULES)}")
    rules = [cls(fleet, fleet.rules.get(name)) for name, cls in RULES.items()]
    return [rule for rule in rules if rule.enabled]


__all__ = ["RULES", "Observation", "Rule", "build_rules"]

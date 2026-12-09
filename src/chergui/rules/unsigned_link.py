"""Règle CHG-005 « liaison sans signature » : alerte de **posture**, pas de détection.

Une liaison (couple sysid/compid d'un émetteur déclaré) qui transmet des trames
sans signature MAVLink2 accepte, côté drone, des commandes de n'importe qui.
Ce n'est pas une attaque : c'est une faiblesse de configuration, présente même
en fonctionnement normal. D'où une catégorie à part (``posture``) et un rythme
lent : une alerte par liaison, répétée au plus toutes les ``repeat_s`` secondes
(une heure par défaut), avec le bilan de la période (ADR-0007).

Niveau : 4 si la signature n'est pas attendue (information de posture), 10 si
la flotte la déclare attendue (``signing_expected: true``) : la liaison devrait
être signée et ne l'est pas, par erreur de configuration ou parce qu'un tiers
émet sous son identité.

Les émetteurs inconnus sont laissés à CHG-001.
"""

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.decoder import mavlink_version
from chergui.rules.base import Observation, Rule

LEVEL_NOT_EXPECTED = 4
LEVEL_EXPECTED = 10


@dataclass
class _LinkStats:
    """Bilan d'une liaison depuis la dernière alerte."""

    since: datetime
    messages: int = 0
    unsigned: int = 0
    mavlink1: int = 0
    unsigned_types: Counter = field(default_factory=Counter)
    last_alert: datetime | None = None


class UnsignedLink(Rule):
    """Signale une fois par période chaque liaison déclarée qui émet sans signature."""

    id = "CHG-005"
    name = "unsigned_link"
    level = LEVEL_NOT_EXPECTED
    category = "posture"
    OPTIONS = {"repeat_s": (float, 3600.0), "min_messages": (int, 10)}

    def __init__(self, *args, **kwargs) -> None:
        """Valide la période de répétition et le nombre minimal de trames non signées."""
        super().__init__(*args, **kwargs)
        if self.options["repeat_s"] <= 0 or self.options["min_messages"] < 1:
            raise ConfigError("rules.unsigned_link : repeat_s > 0 et min_messages ≥ 1 attendus")
        self._links: dict[tuple[int, int], _LinkStats] = {}

    def check(self, obs: Observation) -> list[Alert]:
        """Compte les trames de la liaison ; alerte quand le bilan non signé est suffisant."""
        if not self.fleet.is_allowed(obs.sysid, obs.compid):
            return []
        key = (obs.sysid, obs.compid)
        stats = self._links.get(key)
        if stats is None:
            stats = self._links[key] = _LinkStats(since=obs.received_at)
        stats.messages += 1
        if mavlink_version(obs.message) == 1:
            stats.mavlink1 += 1
        if not obs.signature_present:
            stats.unsigned += 1
            stats.unsigned_types[obs.type] += 1
        if stats.unsigned < self.options["min_messages"]:
            return []
        if stats.last_alert is not None:
            if (obs.received_at - stats.last_alert).total_seconds() < self.options["repeat_s"]:
                return []
        return [self._report(obs, stats)]

    def _report(self, obs: Observation, stats: _LinkStats) -> Alert:
        expected = self.fleet.signing_expected(obs.sysid)
        name = self.fleet.emitter_name(obs.sysid)
        evidence = {
            "emitter_name": name,
            "signing_expected": expected,
            "period_s": round((obs.received_at - stats.since).total_seconds(), 1),
            "messages": stats.messages,
            "unsigned": stats.unsigned,
            "mavlink1": stats.mavlink1,
            "unsigned_types": dict(stats.unsigned_types.most_common(5)),
        }
        ratio = 100 * stats.unsigned / stats.messages
        description = (
            f"Liaison sans signature : {name} (sysid {obs.sysid}/compid {obs.compid}), "
            f"{ratio:.0f} % de trames non signées"
            + (" alors que la signature est attendue" if expected else "")
        )
        alert = self.alert(
            obs, description, evidence, level=LEVEL_EXPECTED if expected else LEVEL_NOT_EXPECTED
        )
        # Nouvelle période : le prochain bilan repart de zéro.
        self._links[(obs.sysid, obs.compid)] = _LinkStats(
            since=obs.received_at, last_alert=obs.received_at
        )
        return alert

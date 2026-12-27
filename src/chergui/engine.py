"""Moteur de règles : applique chaque règle à chaque message et limite les répétitions."""

import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TextIO

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.alerts import Alert
from chergui.rules.base import Observation, Rule


@dataclass
class EngineStats:
    """Compteurs du moteur, pour le bilan de fin d'exécution."""

    alerts: int = 0
    suppressed: int = 0
    rule_errors: int = 0
    storms: int = 0  # périodes où une règle a atteint son plafond d'alertes
    _last_emitted: dict[tuple, datetime] = field(default_factory=dict, repr=False)
    _pending: dict[tuple, int] = field(default_factory=dict, repr=False)


class RuleEngine:
    """Passe chaque message à toutes les règles et applique l'anti-répétition.

    Anti-répétition : une même alerte (règle, sysid, compid, clé complémentaire)
    n'est émise qu'une fois par période ``cooldown_s`` (temps de réception).
    L'alerte suivante indique dans ``evidence.suppressed`` combien ont été tues
    entre-temps : rien n'est perdu, le SIEM n'est simplement pas inondé.

    Plafond (v0.6.1) : l'anti-répétition ne protège pas d'un émetteur qui change
    d'identifiant à chaque trame (65 000 couples possibles, donc autant d'alertes).
    Chaque règle émet au plus ``MAX_ALERTS_PER_PERIOD`` alertes par période, puis une
    seule alerte de synthèse. Émetteurs déclarés et inconnus ont chacun leur quota :
    une inondation d'inconnus ne peut pas cacher une alerte sur un drone de la flotte.
    """

    MAX_ALERTS_PER_PERIOD = 50
    MAX_KEYS = 10_000  # mémoire de l'anti-répétition

    def __init__(
        self, rules: Sequence[Rule], cooldown_s: float, errors: TextIO = sys.stderr
    ) -> None:
        """Prépare le moteur avec ses règles, son délai de silence et sa sortie d'erreurs."""
        self.rules = list(rules)
        self.cooldown_s = cooldown_s
        self.stats = EngineStats()
        self._errors = errors
        # (règle, émetteur déclaré) → [début de la période, alertes émises, alertes tues]
        self._quotas: dict[tuple[str, bool], list] = {}
        fleets = [rule.fleet for rule in self.rules if getattr(rule, "fleet", None) is not None]
        self._fleet = fleets[0] if fleets else None

    def process(
        self,
        message: mavlink.MAVLink_message,
        received_at: datetime,
        repeat_of: datetime | None = None,
    ) -> list[Alert]:
        """Évalue un message et renvoie les alertes à émettre.

        ``repeat_of`` : le message répète à l'identique une trame vue à cette heure
        (dédoublonnage) ; seules les règles ``sees_repeats`` l'examinent.
        """
        obs = Observation.from_message(message, received_at, repeat_of)
        emitted = []
        for rule in self.rules:
            if repeat_of is not None and not rule.sees_repeats:
                continue
            try:
                alerts = rule.check(obs)
            except Exception as error:
                # Une règle boguée ne doit pas aveugler le capteur (trafic hostile en entrée).
                self.stats.rule_errors += 1
                print(f"chergui : erreur dans la règle {rule.id} : {error!r}", file=self._errors)
                continue
            emitted.extend(alert for alert in alerts if self._should_emit(alert))
        return emitted

    TICK_S = 1.0  # au plus un tick par seconde : les règles à horloge n'ont pas besoin de plus

    def tick(self, now: datetime) -> list[Alert]:
        """Donne l'heure aux règles qui agissent sur une **absence** (ex. CHG-009).

        Appelé à chaque message et quand la source est inactive ; limité à un appel
        utile par ``TICK_S``. Même anti-répétition que pour ``process``.
        """
        last = getattr(self, "_last_tick", None)
        if last is not None and (now - last).total_seconds() < self.TICK_S:
            return []
        self._last_tick = now
        emitted = []
        for rule in self.rules:
            try:
                alerts = rule.tick(now)
            except Exception as error:
                self.stats.rule_errors += 1
                print(f"chergui : erreur dans la règle {rule.id} : {error!r}", file=self._errors)
                continue
            emitted.extend(alert for alert in alerts if self._should_emit(alert))
        return emitted

    def _should_emit(self, alert: Alert) -> bool:
        key = (alert.rule_id, alert.sysid, alert.compid, alert.dedup_key)
        last = self.stats._last_emitted.get(key)
        if last is not None and (alert.timestamp - last).total_seconds() < self.cooldown_s:
            self.stats._pending[key] = self.stats._pending.get(key, 0) + 1
            self.stats.suppressed += 1
            return False
        if self._over_quota(alert):
            self.stats.suppressed += 1
            return False
        if len(self.stats._last_emitted) >= self.MAX_KEYS:
            self._forget_old_keys(alert.timestamp)
        suppressed = self.stats._pending.pop(key, 0)
        if suppressed:
            alert.evidence["suppressed"] = suppressed
        self.stats._last_emitted[key] = alert.timestamp
        self.stats.alerts += 1
        return True

    def _over_quota(self, alert: Alert) -> bool:
        """Applique le plafond de la règle ; la première alerte de trop devient la synthèse."""
        if self.cooldown_s <= 0:
            return False  # anti-répétition désactivée : tout est émis (tests, analyse fine)
        declared = (alert.sysid, alert.compid) == (0, 0) or (
            self._fleet is not None and self._fleet.is_allowed(alert.sysid, alert.compid)
        )
        quota = self._quotas.get((alert.rule_id, declared))
        if quota is None or (alert.timestamp - quota[0]).total_seconds() >= self.cooldown_s:
            previous = quota[2] if quota else 0
            self._quotas[(alert.rule_id, declared)] = [alert.timestamp, 1, 0]
            if previous:
                alert.evidence["storm_suppressed"] = previous
            return False
        quota[1] += 1
        if quota[1] <= self.MAX_ALERTS_PER_PERIOD:
            return False
        if quota[1] == self.MAX_ALERTS_PER_PERIOD + 1:
            self.stats.storms += 1
            alert.description = (
                f"Inondation d'alertes {alert.rule_id} : plus de {self.MAX_ALERTS_PER_PERIOD} "
                f"en {self.cooldown_s:g} s, les suivantes sont comptées et non émises "
                f"(dernière : {alert.description})"
            )
            alert.evidence["storm"] = True
            return False
        quota[2] += 1
        return True

    def _forget_old_keys(self, now: datetime) -> None:
        """Oublie les alertes sorties de la période de silence : mémoire bornée."""
        last = self.stats._last_emitted
        for key in [k for k, t in last.items() if (now - t).total_seconds() >= self.cooldown_s]:
            del last[key]
            self.stats._pending.pop(key, None)

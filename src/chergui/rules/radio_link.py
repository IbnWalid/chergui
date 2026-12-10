"""Règle CHG-010 « qualité de liaison dégradée » : ce que la radio dit d'elle-même.

Les radios de télémétrie (SiK et compatibles) insèrent dans le flux MAVLink un
message ``RADIO_STATUS`` : force du signal reçu (``rssi``, ``remrssi`` pour
l'autre extrémité), bruit de fond (``noise``, ``remnoise``) et compteurs
d'erreurs de réception (``rxerrors``, depuis le démarrage de la radio). Deux
contrôles, seuils justifiés dans l'ADR-0011 :

- ``margin`` : marge de fondu = (signal − bruit) / ``units_per_db``, en dB, de
  l'extrémité la plus faible (locale ou distante) ; sous ``min_margin_db`` ;
- ``errors`` : erreurs de réception par minute, mesurées sur ``window_s`` ;
  au-dessus de ``max_errors_per_min``.

« Durable » : la dégradation doit tenir ``hold_s`` secondes ; une alerte par
épisode et par contrôle. Une valeur 255 (``UINT8_MAX``) signifie « inconnue » et
n'est pas évaluée. Un compteur qui recule (radio redémarrée, ou passage de
65535 à 0) repart de zéro.

Le message vient de la **radio**, pas du drone : la liaison est identifiée par
le couple (sysid, compid) de l'émetteur du ``RADIO_STATUS``. Une dégradation
peut être naturelle (distance, obstacle, antenne) ou provoquée (brouillage) :
l'alerte décrit l'état de la liaison, pas sa cause.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.rules.base import Observation, Rule

UNKNOWN = 0xFF
COUNTER_MAX = 0xFFFF


@dataclass
class _Radio:
    """Historique récent d'une radio : erreurs cumulées et épisodes en cours."""

    errors: deque = field(default_factory=deque)  # (heure, total d'erreurs cumulées)
    total: int = 0  # erreurs cumulées depuis que le capteur l'observe
    last_counter: int | None = None
    degraded_since: dict[str, datetime] = field(default_factory=dict)
    reported: set[str] = field(default_factory=set)


class RadioLink(Rule):
    """Alerte quand une radio de télémétrie signale une liaison durablement dégradée."""

    id = "CHG-010"
    name = "radio_link"
    level = 6
    OPTIONS = {
        "min_margin_db": (float, 10.0),
        "max_errors_per_min": (float, 30.0),
        "window_s": (float, 30.0),
        "hold_s": (float, 10.0),
        "units_per_db": (float, 2.0),
    }

    def __init__(self, *args, **kwargs) -> None:
        """Valide les seuils (strictement positifs, sauf la marge qui peut être nulle)."""
        super().__init__(*args, **kwargs)
        bad = sorted(k for k in self.OPTIONS if k != "min_margin_db" and self.options[k] <= 0)
        if bad or self.options["min_margin_db"] < 0:
            raise ConfigError(f"rules.radio_link : valeurs positives attendues ({bad})")
        self._radios: dict[tuple[int, int], _Radio] = {}

    def check(self, obs: Observation) -> list[Alert]:
        """Évalue chaque RADIO_STATUS : marge de fondu et taux d'erreurs."""
        if obs.type != "RADIO_STATUS":
            return []
        m = obs.message
        radio = self._radios.setdefault((obs.sysid, obs.compid), _Radio())
        now = obs.received_at
        measures = {}
        margin = self._margin(m)
        if margin is not None:
            measures["margin"] = (margin, margin < self.options["min_margin_db"])
        rate = self._error_rate(radio, m.rxerrors, now)
        if rate is not None:
            measures["errors"] = (rate, rate > self.options["max_errors_per_min"])
        alerts = []
        for check, (value, bad) in measures.items():
            alert = self._track(obs, radio, check, value, bad, m)
            if alert is not None:
                alerts.append(alert)
        return alerts

    def _margin(self, m) -> float | None:
        """Marge de fondu (dB) de l'extrémité la plus faible ; None si rien n'est connu."""
        margins = [
            (signal - noise) / self.options["units_per_db"]
            for signal, noise in ((m.rssi, m.noise), (m.remrssi, m.remnoise))
            if UNKNOWN not in (signal, noise)
        ]
        return min(margins) if margins else None

    def _error_rate(self, radio: _Radio, counter: int, now: datetime) -> float | None:
        """Erreurs par minute sur ``window_s`` ; None tant que la fenêtre n'est pas remplie."""
        if radio.last_counter is not None:
            delta = counter - radio.last_counter
            if delta < 0:
                # Près du maximum : le compteur 16 bits a fait le tour (65535 → 0).
                # Sinon, la radio a redémarré : nouvelle référence, rien à compter.
                wrapped = radio.last_counter > COUNTER_MAX - 1000
                delta = counter + COUNTER_MAX + 1 - radio.last_counter if wrapped else 0
            radio.total += delta
        radio.last_counter = counter
        radio.errors.append((now, radio.total))
        while (now - radio.errors[0][0]).total_seconds() > self.options["window_s"]:
            radio.errors.popleft()
        first_at, first_total = radio.errors[0]
        span = (now - first_at).total_seconds()
        if span < self.options["window_s"] * 0.8:  # fenêtre trop courte : pas de taux fiable
            return None
        return (radio.total - first_total) / span * 60

    def _track(self, obs, radio, check, value, bad, m) -> Alert | None:
        """Ouvre ou ferme l'épisode ; alerte une fois quand il dure ``hold_s``."""
        if not bad:
            radio.degraded_since.pop(check, None)
            radio.reported.discard(check)
            return None
        since = radio.degraded_since.setdefault(check, obs.received_at)
        held = (obs.received_at - since).total_seconds()
        if held < self.options["hold_s"] or check in radio.reported:
            return None
        radio.reported.add(check)
        unit = "dB" if check == "margin" else "erreurs/min"
        threshold = (
            self.options["min_margin_db"]
            if check == "margin"
            else self.options["max_errors_per_min"]
        )
        evidence = {
            "check": check,
            "value": round(value),  # entier : voir docs/alert-format.md (types numériques)
            "threshold": threshold,
            "unit": unit,
            "held_s": round(held),
            "rssi": m.rssi,
            "remrssi": m.remrssi,
            "noise": m.noise,
            "remnoise": m.remnoise,
            "rxerrors": m.rxerrors,
            "fixed": m.fixed,
        }
        name = self.fleet.emitter_name(obs.sysid)
        who = f"{name} (sysid {obs.sysid})" if name else f"sysid {obs.sysid}/compid {obs.compid}"
        what = (
            f"marge de fondu de {value:.0f} dB (seuil {threshold:g} dB)"
            if check == "margin"
            else f"{value:.0f} erreurs de réception par minute (seuil {threshold:g})"
        )
        description = f"Liaison radio dégradée : {who}, {what} depuis {held:.0f} s"
        return self.alert(obs, description, evidence, dedup_key=check)

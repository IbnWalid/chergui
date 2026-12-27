"""Règle CHG-009 « liaison perdue » : un drone déclaré ne donne plus de nouvelles.

Chaque composant MAVLink publie un ``HEARTBEAT`` à intervalle régulier (1 Hz pour
ArduPilot et PX4 dans le labo). Un drone de la liste blanche (rôle ``vehicle``)
dont aucun ``HEARTBEAT`` n'a été reçu depuis ``timeout_s`` secondes a perdu sa
liaison avec le réseau observé : panne, sortie de portée… ou brouillage de la
liaison radio. Deux alertes par épisode :

- **perte** (niveau 8) au bout de ``timeout_s`` sans ``HEARTBEAT`` ;
- **retour** (niveau 3, information) au premier ``HEARTBEAT`` qui suit, avec la
  durée de l'interruption.

Un drone déclaré mais jamais entendu est signalé ``startup_grace_s`` secondes
après le démarrage du capteur (60 s par défaut) : au lancement du labo, le
capteur démarre souvent avant que les simulateurs n'émettent.
L'absence se mesure avec ``tick`` (le moteur donne l'heure même sans trafic),
sur l'horloge de **réception**. En analyse de fichier, c'est l'heure de **capture**
(``.pcap``, ``.tlog``, v0.7) ; un fichier d'octets bruts n'en a pas, tous ses messages
ont la même heure et la règle reste muette.
"""

from dataclasses import dataclass
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.rules.base import Observation, Rule

LEVEL_LOST = 8
LEVEL_RESTORED = 3


@dataclass
class _Link:
    """Dernier HEARTBEAT d'un drone et état de la liaison."""

    last_heartbeat: datetime | None
    lost_since: datetime | None = None

    def last_heartbeat_or(self, default: datetime | None) -> datetime | None:
        """Dernier HEARTBEAT, ou à défaut ``default`` (démarrage du capteur)."""
        return self.last_heartbeat if self.last_heartbeat is not None else default


class LinkLost(Rule):
    """Alerte quand un drone déclaré n'envoie plus de HEARTBEAT, puis à son retour."""

    id = "CHG-009"
    name = "link_lost"
    level = LEVEL_LOST
    OPTIONS = {"timeout_s": (float, 10.0), "startup_grace_s": (float, 60.0)}

    def __init__(self, *args, **kwargs) -> None:
        """Valide le délai ; prépare une liaison par drone déclaré."""
        super().__init__(*args, **kwargs)
        if self.options["timeout_s"] <= 0 or self.options["startup_grace_s"] < 0:
            raise ConfigError("rules.link_lost : timeout_s > 0 et startup_grace_s ≥ 0 attendus")
        self._links: dict[tuple[int, int], _Link] = {
            (e.sysid, compid): _Link(None)
            for e in self.fleet.emitters
            if e.role == "vehicle"
            for compid in e.compids
        }
        self._started: datetime | None = None

    def check(self, obs: Observation) -> list[Alert]:
        """Note chaque HEARTBEAT d'un drone déclaré ; alerte s'il revient après une perte."""
        link = self._links.get((obs.sysid, obs.compid))
        if obs.type != "HEARTBEAT" or link is None:
            return []
        alerts = []
        if link.lost_since is not None:
            since = link.last_heartbeat_or(self._started) or obs.received_at
            silence = (obs.received_at - since).total_seconds()
            alerts.append(
                self.alert(
                    obs,
                    f"Liaison rétablie : {self._name(obs.sysid)} (sysid {obs.sysid}) "
                    f"émet de nouveau après {silence:.0f} s de silence",
                    {"state": "restored", "silence_s": round(silence, 1)},
                    dedup_key="restored",
                    level=LEVEL_RESTORED,
                )
            )
            link.lost_since = None
        link.last_heartbeat = obs.received_at
        return alerts

    def tick(self, now: datetime) -> list[Alert]:
        """Signale chaque drone silencieux depuis plus de ``timeout_s`` (une fois par épisode)."""
        if self._started is None:
            self._started = now
        alerts = []
        for (sysid, compid), link in self._links.items():
            if link.lost_since is not None:
                continue
            since = link.last_heartbeat_or(self._started)
            silence = (now - since).total_seconds()
            limit = self.options["timeout_s"]
            if link.last_heartbeat is None:
                limit = max(limit, self.options["startup_grace_s"])
            if silence < limit:
                continue
            link.lost_since = now
            never = link.last_heartbeat is None
            evidence = {
                "state": "lost",
                "silence_s": round(silence, 1),
                "timeout_s": self.options["timeout_s"],
                "last_heartbeat": None if never else since.isoformat(timespec="milliseconds"),
            }
            what = "jamais entendu depuis le démarrage du capteur" if never else "plus de HEARTBEAT"
            description = (
                f"Liaison perdue : {self._name(sysid)} (sysid {sysid}), {what} "
                f"depuis {silence:.0f} s (seuil {self.options['timeout_s']:g} s)"
            )
            alerts.append(self.alert_at((sysid, compid), now, description, evidence, "lost"))
        return alerts

    def _name(self, sysid: int) -> str:
        return self.fleet.emitter_name(sysid) or "drone"

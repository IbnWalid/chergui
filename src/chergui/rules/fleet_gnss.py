"""Règle CHG-008 « consensus de flotte GNSS » : brouillage ou leurrage probable dans la zone.

Un drone isolé dont le GPS dévie peut avoir un récepteur défaillant ; plusieurs
drones proches qui dévient **au même moment, dans la même direction et de la
même ampleur** subissent un phénomène extérieur : leurrage GNSS (signaux
contrefaits qui déplacent toutes les positions calculées de la même façon). De
même, une chute **simultanée** du nombre de satellites ou de la précision
(HDOP) sur plusieurs drones signe un brouillage de la zone.

Événements suivis par drone (``GPS_RAW_INT``, émetteurs de rôle ``vehicle``) :

- **décalage** : saut entre deux mesures GPS successives à une vitesse implicite
  > ``jump_speed_mps`` et d'au moins ``min_jump_m`` ; mémorisé comme vecteur
  (nord, est) ;
- **dégradation** : satellites tombés d'au moins ``sat_drop`` sous la référence
  du drone, ou HDOP au-dessus de ``max_hdop`` et d'au moins le double de sa
  référence ; la référence (médiane des mesures calmes récentes) est propre à
  chaque drone.

Alerte de flotte (``sysid`` et ``compid`` à 0) quand, dans ``window_s``, au moins
``min_drones`` drones présentent un décalage de même direction (écart ≤
``max_angle_deg``) et de même ampleur (rapport ≤ ``max_magnitude_ratio``) :
« leurrage probable » ; ou une dégradation : « brouillage probable ». Si un seul
drone dévie pendant que les autres restent cohérents, c'est une anomalie
individuelle : CHG-008 se tait, CHG-004 et CHG-007 la signalent.

Regroupement (v0.5.1) : les drones d'une même zone ne sont pas touchés au même
dixième de seconde. Dès que ``min_drones`` drones concordent, un **épisode**
s'ouvre ; l'alerte part ``gather_s`` secondes plus tard, avec **tous** les drones
touchés entre-temps, ou aussitôt si toute la flotte déclarée est touchée. Le délai
se mesure sur l'horloge de chaque drone (``time_usec``), à défaut sur l'heure de
réception : il s'écoule donc aussi en analyse de fichier.
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from statistics import median

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.geo import angle_between_deg, bearing_deg, haversine_m, offset_ne
from chergui.rules.base import Observation, Rule

FIX_3D = 3
UNKNOWN = 0xFFFF
MAX_VEHICLE_INTERVAL_S = 10.0  # au-delà, l'horloge du drone n'est plus jugée fiable
FLEET_EMITTER = (0, 0)
SPOOFING = "spoofing"
JAMMING = "jamming"


@dataclass(frozen=True)
class _Event:
    """Anomalie GNSS d'un drone : décalage (vecteur) ou dégradation."""

    kind: str
    at: datetime
    lat: float  # position du drone juste avant l'événement
    lon: float
    north: float = 0.0
    east: float = 0.0
    satellites: int | None = None
    hdop: float | None = None

    @property
    def magnitude(self) -> float:
        """Ampleur du décalage, en mètres."""
        return (self.north**2 + self.east**2) ** 0.5


@dataclass
class _Episode:
    """Consensus en cours de regroupement : heure d'ouverture et horloge de chaque drone."""

    opened_at: datetime
    marks: dict[int, int]  # sysid → GPS_RAW_INT.time_usec à l'ouverture


@dataclass
class _Drone:
    """Dernière mesure GPS d'un drone, ses références et son dernier événement par type."""

    at: datetime | None = None
    time_usec: int = 0  # horloge du drone (GPS_RAW_INT.time_usec)
    lat: float = 0.0
    lon: float = 0.0
    satellites: deque = field(default_factory=lambda: deque(maxlen=120))
    hdops: deque = field(default_factory=lambda: deque(maxlen=120))
    degraded: bool = False
    events: dict[str, _Event] = field(default_factory=dict)


class FleetGnss(Rule):
    """Détecte un brouillage ou un leurrage GNSS qui touche plusieurs drones à la fois."""

    id = "CHG-008"
    name = "fleet_gnss"
    level = 12
    OPTIONS = {
        "min_drones": (int, 2),
        "window_s": (float, 10.0),
        "jump_speed_mps": (float, 50.0),
        "min_jump_m": (float, 20.0),
        "max_angle_deg": (float, 30.0),
        "max_magnitude_ratio": (float, 1.5),
        "sat_drop": (int, 4),
        "max_hdop": (float, 2.5),
        "repeat_s": (float, 60.0),
        "gather_s": (float, 5.0),
    }

    def __init__(self, *args, **kwargs) -> None:
        """Valide les options et prépare l'état de chaque drone."""
        super().__init__(*args, **kwargs)
        if self.options["min_drones"] < 2:
            raise ConfigError("rules.fleet_gnss.min_drones : 2 au moins (sinon, c'est CHG-007)")
        if any(self.options[k] <= 0 for k in self.OPTIONS if k != "min_drones"):
            raise ConfigError("rules.fleet_gnss : valeurs strictement positives attendues")
        if self.options["gather_s"] >= self.options["window_s"]:
            raise ConfigError("rules.fleet_gnss : gather_s doit rester inférieur à window_s")
        self._vehicles = {e.sysid for e in self.fleet.emitters if e.role == "vehicle"}
        self._drones: dict[int, _Drone] = {}
        self._last_alert: dict[str, datetime] = {}
        self._episodes: dict[str, _Episode] = {}

    def check(self, obs: Observation) -> list[Alert]:
        """Met à jour le drone ; si un nouvel événement apparaît, évalue la flotte."""
        if obs.type != "GPS_RAW_INT" or obs.sysid not in self._vehicles:
            return []
        m = obs.message
        if m.fix_type < FIX_3D or (m.lat == 0 and m.lon == 0):
            return []
        drone = self._drones.setdefault(obs.sysid, _Drone())
        lat, lon = m.lat / 1e7, m.lon / 1e7
        hdop = None if m.eph == UNKNOWN else m.eph / 100
        new_kinds = []
        if drone.at is not None and self._is_jump(drone, lat, lon, obs.received_at, m.time_usec):
            north, east = offset_ne(drone.lat, drone.lon, lat, lon)
            drone.events[SPOOFING] = _Event(
                SPOOFING, obs.received_at, drone.lat, drone.lon, north, east
            )
            new_kinds.append(SPOOFING)
        if self._update_degradation(drone, m.satellites_visible, hdop, lat, lon, obs.received_at):
            new_kinds.append(JAMMING)
        drone.at, drone.time_usec, drone.lat, drone.lon = obs.received_at, m.time_usec, lat, lon
        for kind in new_kinds:
            if kind not in self._episodes:
                self._open_episode(obs, kind)
        alerts = []
        for kind in list(self._episodes):
            alert = self._close_if_ready(obs, kind)
            if alert is not None:
                alerts.append(alert)
        return alerts

    def _is_jump(
        self, drone: _Drone, lat: float, lon: float, now: datetime, time_usec: int
    ) -> bool:
        """Saut si la vitesse implicite dépasse ``jump_speed_mps``.

        Temps écoulé : l'horloge du drone d'abord (juste aussi en lecture de fichier, où
        tous les messages ont la même heure de réception), l'heure de réception sinon.
        """
        vehicle = (time_usec - drone.time_usec) / 1e6
        elapsed = (
            vehicle if 0 < vehicle <= MAX_VEHICLE_INTERVAL_S else ((now - drone.at).total_seconds())
        )
        distance = haversine_m(drone.lat, drone.lon, lat, lon)
        if distance < self.options["min_jump_m"]:
            return False
        return elapsed <= 0 or distance / elapsed > self.options["jump_speed_mps"]

    def _update_degradation(self, drone, satellites, hdop, lat, lon, now) -> bool:
        """Met à jour l'état dégradé ; renvoie True à l'entrée dans une dégradation."""
        if len(drone.satellites) >= 10:
            base_sats = median(drone.satellites)
            base_hdop = median(drone.hdops) if drone.hdops else None
            low_sats = satellites <= base_sats - self.options["sat_drop"]
            bad_hdop = (
                hdop is not None
                and base_hdop is not None
                and hdop > self.options["max_hdop"]
                and hdop >= 2 * base_hdop
            )
            degraded = low_sats or bad_hdop
        else:
            degraded = False
        entering = degraded and not drone.degraded
        drone.degraded = degraded
        if degraded:
            if entering:
                drone.events[JAMMING] = _Event(
                    JAMMING, now, lat, lon, satellites=satellites, hdop=hdop
                )
        else:  # mesures calmes : elles alimentent la référence du drone
            drone.satellites.append(satellites)
            if hdop is not None:
                drone.hdops.append(hdop)
        return entering

    def _group(self, now: datetime, kind: str) -> dict[int, _Event]:
        """Événements récents (≤ ``window_s``) du plus grand groupe concordant."""
        recent = {
            sysid: drone.events[kind]
            for sysid, drone in self._drones.items()
            if kind in drone.events
            and (now - drone.events[kind].at).total_seconds() <= self.options["window_s"]
        }
        group = self._consistent_group(recent) if kind == SPOOFING else sorted(recent)
        return {sysid: recent[sysid] for sysid in group}

    def _open_episode(self, obs: Observation, kind: str) -> None:
        """Ouvre un épisode si ``min_drones`` drones concordent (hors période de silence)."""
        now = obs.received_at
        last = self._last_alert.get(kind)
        if last is not None and (now - last).total_seconds() < self.options["repeat_s"]:
            return
        if len(self._group(now, kind)) >= self.options["min_drones"]:
            marks = {sysid: drone.time_usec for sysid, drone in self._drones.items()}
            self._episodes[kind] = _Episode(now, marks)

    def _close_if_ready(self, obs: Observation, kind: str) -> Alert | None:
        """Émet l'alerte de l'épisode quand toute la flotte est touchée ou après ``gather_s``."""
        episode = self._episodes[kind]
        now = obs.received_at
        group = self._group(now, kind)
        everyone = self._vehicles <= set(group)
        if not everyone and self._episode_age(episode, obs) < self.options["gather_s"]:
            return None
        del self._episodes[kind]
        if len(group) < self.options["min_drones"]:  # le consensus s'est défait entre-temps
            return None
        self._last_alert[kind] = now
        return self._fleet_alert(obs, kind, group)

    @staticmethod
    def _episode_age(episode: _Episode, obs: Observation) -> float:
        """Âge de l'épisode sur l'horloge du drone qui parle, sinon à l'heure de réception."""
        mark = episode.marks.get(obs.sysid)
        if mark:
            vehicle = (obs.message.time_usec - mark) / 1e6
            if 0 <= vehicle <= MAX_VEHICLE_INTERVAL_S:
                return vehicle
        return (obs.received_at - episode.opened_at).total_seconds()

    def _consistent_group(self, events: dict[int, _Event]) -> list[int]:
        """Plus grand groupe de décalages de même direction et de même ampleur."""
        best: list[int] = []
        for ref_sysid, ref in events.items():
            ref_bearing = bearing_deg(ref.north, ref.east)
            group = [
                sysid
                for sysid, event in events.items()
                if angle_between_deg(ref_bearing, bearing_deg(event.north, event.east))
                <= self.options["max_angle_deg"]
                and max(ref.magnitude, event.magnitude)
                <= self.options["max_magnitude_ratio"] * min(ref.magnitude, event.magnitude)
            ]
            if len(group) > len(best) or (len(group) == len(best) and ref_sysid < min(best)):
                best = sorted(group)
        return best

    def _fleet_alert(self, obs: Observation, kind: str, events: dict[int, _Event]) -> Alert:
        lat = sum(e.lat for e in events.values()) / len(events)
        lon = sum(e.lon for e in events.values()) / len(events)
        radius = max(haversine_m(lat, lon, e.lat, e.lon) for e in events.values())
        drones = []
        for sysid, event in sorted(events.items()):
            entry = {"sysid": sysid, "name": self.fleet.emitter_name(sysid)}
            if kind == SPOOFING:
                entry |= {
                    # Entiers seulement dans ce tableau : Wazuh réécrit 1112.0 en 1112 ;
                    # un même champ entier ici et décimal là (1111.9) fait rejeter
                    # tout le document par l'indexeur (conflit de type, v0.5.2).
                    "shift_m": round(event.magnitude),
                    "bearing_deg": round(bearing_deg(event.north, event.east)),
                }
            else:
                eph = None if event.hdop is None else round(event.hdop * 100)
                entry |= {"satellites": event.satellites, "eph": eph}  # HDOP × 100 (MAVLink)
            drones.append(entry)
        unaffected = sorted(s for s in self._drones if s not in events)
        evidence = {
            "kind": kind,
            "drones": drones,
            "unaffected": unaffected,
            "zone": {"lat": round(lat, 6), "lon": round(lon, 6), "radius_m": round(radius)},
            "window_s": self.options["window_s"],
        }
        names = ", ".join(d["name"] or f"sysid {d['sysid']}" for d in drones)
        what = "leurrage GNSS probable" if kind == SPOOFING else "brouillage GNSS probable"
        description = (
            f"Alerte de flotte : {what} dans la zone ({lat:.5f}, {lon:.5f}, rayon "
            f"{radius:.0f} m) : {len(drones)} drones touchés ensemble ({names})"
        )
        return self.alert(obs, description, evidence, dedup_key=kind, emitter=FLEET_EMITTER)

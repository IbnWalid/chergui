"""Règle CHG-007 « cohérence interne » : le GPS d'un drone contredit ses autres capteurs.

Un drone publie plusieurs estimations de son état, issues de sources différentes :

- ``GPS_RAW_INT`` : la mesure brute du récepteur GNSS (position, altitude, vitesse) ;
- ``GLOBAL_POSITION_INT`` : l'estimation fusionnée de l'autopilote (EKF) ;
- ``VFR_HUD.groundspeed`` : la vitesse sol estimée ;
- ``SCALED_PRESSURE`` : la pression, d'où une altitude **barométrique**,
  indépendante du GNSS.

Un leurre GNSS ou un récepteur défaillant fait diverger la mesure GPS de ces
références. Trois contrôles, chacun avec son seuil (ADR-0008) :

- ``position`` : distance horizontale GPS ↔ estimation > ``max_position_m`` ;
- ``speed`` : |vitesse GPS − vitesse sol estimée| > ``max_speed_diff_mps`` ;
- ``altitude`` : variation de l'écart (altitude GPS − altitude baro) depuis sa
  référence > ``max_altitude_m``. On compare des **variations** : l'altitude-
  pression diffère de l'altitude vraie selon la météo. La référence suit
  lentement l'écart quand tout est cohérent (dérive météo), jamais pendant une
  divergence. Sans ``SCALED_PRESSURE``, l'altitude estimée (EKF, qu'ArduPilot
  cale sur le baromètre par défaut) sert de référence.

« Durable » : la divergence doit tenir ``hold_s`` secondes sans interruption ;
une alerte par épisode et par contrôle. Les sauts brefs relèvent de CHG-004.
"""

from dataclasses import dataclass, field
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.geo import haversine_m, pressure_altitude_m
from chergui.rules.base import Observation, Rule

FIX_3D = 3
UNKNOWN_VELOCITY = 0xFFFF  # GPS_RAW_INT.vel : 65535 = inconnue


@dataclass
class _Sample:
    """Dernière valeur d'une source et son heure de réception."""

    at: datetime
    values: dict


@dataclass
class _Drone:
    """État suivi pour un drone."""

    sources: dict[str, _Sample] = field(default_factory=dict)
    altitude_reference: float | None = None
    altitude_source: str | None = None
    reference_updated_at: datetime | None = None
    diverging_since: dict[str, datetime] = field(default_factory=dict)
    reported: set[str] = field(default_factory=set)


class InternalConsistency(Rule):
    """Alerte quand la mesure GPS d'un drone diverge durablement de ses autres capteurs."""

    id = "CHG-007"
    name = "internal_consistency"
    level = 10
    OPTIONS = {
        "max_position_m": (float, 50.0),
        "max_speed_diff_mps": (float, 5.0),
        "max_altitude_m": (float, 20.0),
        "hold_s": (float, 5.0),
        "max_age_s": (float, 2.0),
        "reference_time_constant_s": (float, 600.0),
    }

    def __init__(self, *args, **kwargs) -> None:
        """Valide les seuils (tous strictement positifs)."""
        super().__init__(*args, **kwargs)
        bad = sorted(k for k in self.OPTIONS if self.options[k] <= 0)
        if bad:
            raise ConfigError(f"rules.internal_consistency : valeurs > 0 attendues pour {bad}")
        self._drones: dict[tuple[int, int], _Drone] = {}

    def check(self, obs: Observation) -> list[Alert]:
        """Met à jour les sources du drone ; évalue les contrôles à chaque position estimée."""
        values = _extract(obs)
        if values is None or not self.fleet.is_allowed(obs.sysid, obs.compid):
            return []
        drone = self._drones.setdefault((obs.sysid, obs.compid), _Drone())
        drone.sources[obs.type] = _Sample(obs.received_at, values)
        if obs.type != "GLOBAL_POSITION_INT":
            return []
        return self._evaluate(obs, drone)

    def _fresh(self, drone: _Drone, msg_type: str, now: datetime) -> dict | None:
        sample = drone.sources.get(msg_type)
        if sample is None or (now - sample.at).total_seconds() > self.options["max_age_s"]:
            return None
        return sample.values

    def _evaluate(self, obs: Observation, drone: _Drone) -> list[Alert]:
        now = obs.received_at
        gps = self._fresh(drone, "GPS_RAW_INT", now)
        estimate = drone.sources["GLOBAL_POSITION_INT"].values
        if gps is None or gps["fix_type"] < FIX_3D or not gps["lat"] or not estimate["lat"]:
            return []
        measures = {}
        distance = haversine_m(gps["lat"], gps["lon"], estimate["lat"], estimate["lon"])
        measures["position"] = (distance, self.options["max_position_m"], "m")
        hud = self._fresh(drone, "VFR_HUD", now)
        if hud is not None and gps["vel"] is not None:
            measures["speed"] = (
                abs(gps["vel"] - hud["groundspeed"]),
                self.options["max_speed_diff_mps"],
                "m/s",
            )
        altitude = self._altitude_deviation(drone, gps, estimate, now)
        if altitude is not None:
            measures["altitude"] = (abs(altitude), self.options["max_altitude_m"], "m")
        alerts = []
        for check, (value, threshold, unit) in measures.items():
            alert = self._track(obs, drone, check, value, threshold, unit, gps, estimate)
            if alert is not None:
                alerts.append(alert)
        return alerts

    def _altitude_deviation(
        self, drone: _Drone, gps: dict, estimate: dict, now: datetime
    ) -> float | None:
        """Écart (GPS − référence indépendante) moins sa référence lente, en mètres."""
        baro = self._fresh(drone, "SCALED_PRESSURE", now)
        if baro is not None:
            source, reference_altitude = "baro", pressure_altitude_m(baro["press_abs"])
        else:
            source, reference_altitude = "estimate", estimate["alt"]
        offset = gps["alt"] - reference_altitude
        if drone.altitude_source != source:  # première mesure, ou changement de source
            drone.altitude_source, drone.altitude_reference = source, offset
            drone.reference_updated_at = now
            return 0.0
        deviation = offset - drone.altitude_reference
        calm = abs(deviation) < self.options["max_altitude_m"] / 2
        if calm and "altitude" not in drone.diverging_since:
            # Cohérent : la référence suit lentement (météo, dérive lente du GPS),
            # avec une constante de temps de reference_time_constant_s.
            elapsed = (now - drone.reference_updated_at).total_seconds()
            weight = min(1.0, max(0.0, elapsed) / self.options["reference_time_constant_s"])
            drone.altitude_reference += weight * (offset - drone.altitude_reference)
        drone.reference_updated_at = now
        return deviation

    def _track(self, obs, drone, check, value, threshold, unit, gps, estimate) -> Alert | None:
        """Gère l'épisode de divergence d'un contrôle ; renvoie l'alerte au bout de hold_s."""
        if value <= threshold:
            drone.diverging_since.pop(check, None)
            drone.reported.discard(check)
            return None
        since = drone.diverging_since.setdefault(check, obs.received_at)
        held = (obs.received_at - since).total_seconds()
        if held < self.options["hold_s"] or check in drone.reported:
            return None
        drone.reported.add(check)
        evidence = {
            "check": check,
            "value": round(value, 2),
            "threshold": threshold,
            "unit": unit,
            "held_s": round(held, 1),
            "gps": {
                "lat": gps["lat"],
                "lon": gps["lon"],
                "alt_m": round(gps["alt"], 1),
                "satellites": gps["satellites"],
                "hdop": gps["hdop"],
            },
            "estimate": {
                "lat": estimate["lat"],
                "lon": estimate["lon"],
                "alt_m": round(estimate["alt"], 1),
            },
        }
        if check == "altitude":
            evidence["altitude_source"] = drone.altitude_source
        labels = {"position": "position", "speed": "vitesse", "altitude": "altitude"}
        description = (
            f"Incohérence interne : {labels[check]} GPS de sysid {obs.sysid} en écart de "
            f"{value:.1f} {unit} (seuil {threshold:g} {unit}) depuis {held:.0f} s"
        )
        return self.alert(obs, description, evidence, dedup_key=check)


def _extract(obs: Observation) -> dict | None:
    """Convertit les messages utiles en unités SI ; ``None`` pour les autres."""
    m = obs.message
    if obs.type == "GPS_RAW_INT":
        return {
            "fix_type": m.fix_type,
            "lat": m.lat / 1e7,
            "lon": m.lon / 1e7,
            "alt": m.alt / 1000,
            "vel": None if m.vel == UNKNOWN_VELOCITY else m.vel / 100,
            "satellites": m.satellites_visible,
            "hdop": None if m.eph == UNKNOWN_VELOCITY else m.eph / 100,
        }
    if obs.type == "GLOBAL_POSITION_INT":
        return {"lat": m.lat / 1e7, "lon": m.lon / 1e7, "alt": m.alt / 1000}
    if obs.type == "VFR_HUD":
        return {"groundspeed": m.groundspeed}
    if obs.type == "SCALED_PRESSURE":
        return {"press_abs": m.press_abs}
    return None

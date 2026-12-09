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

Horloge (v0.5.1) : les durées (``hold_s``, fraîcheur ``max_age_s``, référence
d'altitude) se mesurent sur l'horloge **du drone**, ``time_boot_ms`` de
``GLOBAL_POSITION_INT`` et ``SCALED_PRESSURE``. Les messages sans horodatage
(``GPS_RAW_INT``, dont ``time_usec`` peut être une date UNIX, et ``VFR_HUD``)
reçoivent la dernière heure du drone connue. La règle fonctionne donc à
l'identique en direct et en analyse de fichier, où tous les messages ont la
même heure de réception. Un drone qui n'envoie pas ``time_boot_ms`` (valeur 0)
est mesuré à l'heure de réception. Si l'horloge du drone recule de plus de
``REBOOT_BACKSTEP_S``, c'est un redémarrage : son état est remis à zéro.
"""

from dataclasses import dataclass, field

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.geo import haversine_m, pressure_altitude_m
from chergui.rules.base import Observation, Rule

FIX_3D = 3
UNKNOWN_VELOCITY = 0xFFFF  # GPS_RAW_INT.vel : 65535 = inconnue
REBOOT_BACKSTEP_S = 1.0  # recul de l'horloge du drone au-delà duquel on suppose un redémarrage
TIMESTAMPED = ("GLOBAL_POSITION_INT", "SCALED_PRESSURE")  # messages porteurs de time_boot_ms


@dataclass
class _Sample:
    """Dernière valeur d'une source et son heure (secondes, horloge du drone)."""

    at: float
    values: dict


@dataclass
class _Drone:
    """État suivi pour un drone ; toutes les heures sont en secondes sur son horloge."""

    clock_source: str | None = None  # "vehicle" (time_boot_ms) ou "reception"
    clock: float | None = None
    sources: dict[str, _Sample] = field(default_factory=dict)
    altitude_reference: float | None = None
    altitude_source: str | None = None
    reference_updated_at: float | None = None
    diverging_since: dict[str, float] = field(default_factory=dict)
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
        key = (obs.sysid, obs.compid)
        drone = self._drones.setdefault(key, _Drone())
        if _rebooted(drone, obs):  # on repart d'un état vierge
            drone = self._drones[key] = _Drone()
        now = _tick(drone, obs)
        if now is None:  # aucune heure connue pour ce drone (pas encore de message horodaté)
            return []
        drone.sources[obs.type] = _Sample(now, values)
        if obs.type != "GLOBAL_POSITION_INT":
            return []
        return self._evaluate(obs, drone, now)

    def _fresh(self, drone: _Drone, msg_type: str, now: float) -> dict | None:
        sample = drone.sources.get(msg_type)
        if sample is None or now - sample.at > self.options["max_age_s"]:
            return None
        return sample.values

    def _evaluate(self, obs: Observation, drone: _Drone, now: float) -> list[Alert]:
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
            alert = self._track(obs, drone, now, check, value, threshold, unit, gps, estimate)
            if alert is not None:
                alerts.append(alert)
        return alerts

    def _altitude_deviation(
        self, drone: _Drone, gps: dict, estimate: dict, now: float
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
            elapsed = now - drone.reference_updated_at
            weight = min(1.0, max(0.0, elapsed) / self.options["reference_time_constant_s"])
            drone.altitude_reference += weight * (offset - drone.altitude_reference)
        drone.reference_updated_at = now
        return deviation

    def _track(self, obs, drone, now, check, value, threshold, unit, gps, estimate) -> Alert | None:
        """Gère l'épisode de divergence d'un contrôle ; renvoie l'alerte au bout de hold_s."""
        if value <= threshold:
            drone.diverging_since.pop(check, None)
            drone.reported.discard(check)
            return None
        since = drone.diverging_since.setdefault(check, now)
        held = now - since
        if held < self.options["hold_s"] or check in drone.reported:
            return None
        drone.reported.add(check)
        evidence = {
            "check": check,
            "value": round(value, 2),
            "threshold": threshold,
            "unit": unit,
            "held_s": round(held, 1),
            "clock": drone.clock_source,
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


def _rebooted(drone: _Drone, obs: Observation) -> bool:
    """Vrai si l'horloge du drone recule nettement : redémarrage (ou trame très en retard)."""
    return (
        drone.clock_source == "vehicle"
        and obs.type in TIMESTAMPED
        and drone.clock is not None
        and obs.message.time_boot_ms / 1000 < drone.clock - REBOOT_BACKSTEP_S
    )


def _tick(drone: _Drone, obs: Observation) -> float | None:
    """Avance l'horloge du drone et renvoie l'heure du message (``None`` si encore inconnue).

    Au premier message horodaté, le drone est rangé une fois pour toutes sur
    l'horloge du véhicule (``time_boot_ms`` > 0) ou, à défaut, sur l'heure de
    réception : on ne mélange jamais deux horloges pour un même drone.
    """
    if obs.type in TIMESTAMPED and drone.clock_source is None:
        drone.clock_source = "vehicle" if obs.message.time_boot_ms > 0 else "reception"
    if drone.clock_source == "reception":
        drone.clock = obs.received_at.timestamp()
    elif drone.clock_source == "vehicle" and obs.type in TIMESTAMPED:
        # léger désordre (< REBOOT_BACKSTEP_S) : l'horloge ne recule pas
        drone.clock = max(obs.message.time_boot_ms / 1000, drone.clock or 0.0)
    return drone.clock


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

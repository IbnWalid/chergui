"""Règle CHG-004 « saut GPS » : vitesse implicite irréaliste entre deux positions.

Entre deux GLOBAL_POSITION_INT successifs d'un même émetteur, on calcule la
distance (formule de Haversine) et le temps écoulé, donc une vitesse. Au-delà
de ``max_speed_mps``, la position a « sauté » : leurre GPS (spoofing), glitch
du récepteur, ou deux sources sous le même identifiant.

Temps écoulé : horloge du véhicule (``time_boot_ms``, précise) si elle avance
normalement ; sinon (redémarrage, deux sources mêlées, valeur incohérente),
heure de réception par le capteur. Garde-fous contre les faux positifs :
position (0, 0) ignorée (pas encore de fix GPS), distance minimale (bruit GPS),
intervalle minimal (un petit écart divisé par un temps quasi nul).
"""

import math
from dataclasses import dataclass
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.rules.base import Observation, Rule

EARTH_RADIUS_M = 6_371_008.8


@dataclass
class _LastFix:
    lat: float
    lon: float
    time_boot_ms: int
    received_at: datetime


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Renvoie la distance en mètres entre deux points (degrés), sur une Terre sphérique."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


class GpsJump(Rule):
    """Alerte quand deux positions successives impliquent une vitesse irréaliste."""

    id = "CHG-004"
    name = "gps_jump"
    level = 10
    OPTIONS = {
        "max_speed_mps": (float, 50.0),
        "min_distance_m": (float, 20.0),
        "min_interval_s": (float, 0.2),
        "max_interval_s": (float, 30.0),
    }

    def __init__(self, *args, **kwargs) -> None:
        """Valide les seuils et prépare la dernière position connue par émetteur."""
        super().__init__(*args, **kwargs)
        opts = self.options
        if not 0 < opts["min_interval_s"] < opts["max_interval_s"] or opts["max_speed_mps"] <= 0:
            raise ConfigError(
                "rules.gps_jump : max_speed_mps > 0 et 0 < min_interval_s < max_interval_s attendus"
            )
        if opts["min_distance_m"] < 0:
            raise ConfigError("rules.gps_jump.min_distance_m doit être positif ou nul")
        self._last: dict[tuple[int, int], _LastFix] = {}

    def check(self, obs: Observation) -> list[Alert]:
        """Compare la position reçue à la précédente du même émetteur."""
        if obs.type != "GLOBAL_POSITION_INT":
            return []
        message = obs.message
        if message.lat == 0 and message.lon == 0:
            return []  # pas encore de position GPS
        fix = _LastFix(message.lat / 1e7, message.lon / 1e7, message.time_boot_ms, obs.received_at)
        key = (obs.sysid, obs.compid)
        previous = self._last.get(key)
        self._last[key] = fix
        if previous is None:
            return []
        elapsed = self._elapsed(previous, fix)
        if elapsed is None:
            return []
        seconds, time_source = elapsed
        distance = haversine_m(previous.lat, previous.lon, fix.lat, fix.lon)
        speed = distance / max(seconds, self.options["min_interval_s"])
        if distance < self.options["min_distance_m"] or speed <= self.options["max_speed_mps"]:
            return []
        evidence = {
            "from": {"lat": previous.lat, "lon": previous.lon},
            "to": {"lat": fix.lat, "lon": fix.lon},
            "distance_m": round(distance, 1),
            "interval_s": round(seconds, 3),
            "time_source": time_source,
            "speed_mps": round(speed, 1),
            "max_speed_mps": self.options["max_speed_mps"],
        }
        description = (
            f"Saut GPS : sysid {obs.sysid} a parcouru {distance:.0f} m en {seconds:.2f} s "
            f"({speed:.0f} m/s, seuil {self.options['max_speed_mps']:g} m/s)"
        )
        return [self.alert(obs, description, evidence)]

    def _elapsed(self, previous: _LastFix, fix: _LastFix) -> tuple[float, str] | None:
        """Renvoie (secondes écoulées, source de temps), ou None si inexploitable."""
        limit = self.options["max_interval_s"]
        vehicle = (fix.time_boot_ms - previous.time_boot_ms) / 1000
        if 0 < vehicle <= limit:
            return vehicle, "vehicle"
        reception = (fix.received_at - previous.received_at).total_seconds()
        if 0 <= reception <= limit:
            return reception, "reception"
        return None  # silence trop long : nouvelle référence, sans alerte

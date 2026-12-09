"""Calculs géographiques communs aux règles de position (CHG-004, CHG-007, CHG-008).

Précision : Terre sphérique et approximation locale plane pour les décalages.
Largement suffisant pour comparer des positions distantes de quelques mètres à
quelques kilomètres ; ce n'est pas un outil de navigation.
"""

import math

EARTH_RADIUS_M = 6_371_008.8
SEA_LEVEL_HPA = 1013.25  # atmosphère standard (ISA)


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Renvoie la distance en mètres entre deux points (degrés), sur une Terre sphérique."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def offset_ne(lat1: float, lon1: float, lat2: float, lon2: float) -> tuple[float, float]:
    """Renvoie le décalage (nord, est) en mètres du point 2 par rapport au point 1."""
    north = math.radians(lat2 - lat1) * EARTH_RADIUS_M
    east = math.radians(lon2 - lon1) * EARTH_RADIUS_M * math.cos(math.radians((lat1 + lat2) / 2))
    return north, east


def bearing_deg(north: float, east: float) -> float:
    """Renvoie la direction d'un décalage, en degrés depuis le nord (0-360, sens horaire)."""
    return math.degrees(math.atan2(east, north)) % 360


def angle_between_deg(a: float, b: float) -> float:
    """Renvoie le plus petit écart entre deux directions, en degrés (0-180)."""
    diff = abs(a - b) % 360
    return min(diff, 360 - diff)


def pressure_altitude_m(pressure_hpa: float) -> float:
    """Altitude-pression (formule de l'atmosphère standard), en mètres.

    Décalée de l'altitude vraie selon la météo : les règles ne comparent que ses
    **variations**, jamais sa valeur absolue.
    """
    return 44_330.77 * (1 - (pressure_hpa / SEA_LEVEL_HPA) ** 0.190263)

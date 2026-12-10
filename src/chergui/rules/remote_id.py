"""Règle CHG-011 « incohérence Remote ID » : la position annoncée diffère de la télémétrie.

Le Remote ID (identification à distance, OpenDroneID / ASTM F3411, ASD-STAN) diffuse
l'identité et la position d'un drone. Sous MAVLink, l'autopilote ou un module Remote
ID échange ces informations par des messages ``OPEN_DRONE_ID_*`` ; la position est
dans ``OPEN_DRONE_ID_LOCATION`` (latitude et longitude en degrés × 10⁷).

Pour un même drone (même ``sysid``), cette position doit coïncider avec celle de la
télémétrie (``GLOBAL_POSITION_INT``). Un écart durable signale un Remote ID usurpé
ou falsifié (un émetteur annonce le drone ailleurs), un module mal configuré ou
défaillant. Tolérance, en mètres :

    max(min_distance_m, 2 × précision annoncée) + vitesse × écart de réception

La précision annoncée vient du champ ``horizontal_accuracy`` (énumération
``MAV_ODID_HOR_ACC``) ; le dernier terme couvre le déplacement du drone entre les
deux messages. L'écart doit tenir ``hold_s`` secondes : une alerte par épisode.

Positions ignorées : 0/0 (« inconnue » selon la spécification), télémétrie absente
ou plus vieille que ``max_age_s``. Le capteur ne voit que le Remote ID **transporté
par MAVLink**, pas la diffusion radio (Bluetooth, Wi-Fi) des modules.
"""

from dataclasses import dataclass
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.geo import haversine_m
from chergui.rules.base import Observation, Rule

# MAV_ODID_HOR_ACC : précision horizontale annoncée, en mètres (0 = inconnue).
NAUTICAL_MILE_M = 1852.0
HORIZONTAL_ACCURACY_M = {
    1: 10 * NAUTICAL_MILE_M,
    2: 4 * NAUTICAL_MILE_M,
    3: 2 * NAUTICAL_MILE_M,
    4: 1 * NAUTICAL_MILE_M,
    5: 0.5 * NAUTICAL_MILE_M,
    6: 0.3 * NAUTICAL_MILE_M,
    7: 0.1 * NAUTICAL_MILE_M,
    8: 0.05 * NAUTICAL_MILE_M,
    9: 30.0,
    10: 10.0,
    11: 3.0,
    12: 1.0,
}


@dataclass
class _Telemetry:
    """Dernière position de télémétrie d'un drone."""

    lat: float
    lon: float
    speed_mps: float
    received_at: datetime


class RemoteIdMismatch(Rule):
    """Alerte quand la position Remote ID d'un drone s'écarte durablement de sa télémétrie."""

    id = "CHG-011"
    name = "remote_id"
    level = 10
    OPTIONS = {
        "min_distance_m": (float, 30.0),
        "max_age_s": (float, 2.0),
        "hold_s": (float, 3.0),
    }

    def __init__(self, *args, **kwargs) -> None:
        """Valide les options (strictement positives)."""
        super().__init__(*args, **kwargs)
        bad = sorted(k for k in self.OPTIONS if self.options[k] <= 0)
        if bad:
            raise ConfigError(f"rules.remote_id : valeurs > 0 attendues ({bad})")
        self._telemetry: dict[int, _Telemetry] = {}
        self._since: dict[int, datetime] = {}  # début de l'écart en cours, par sysid
        self._reported: set[int] = set()

    def check(self, obs: Observation) -> list[Alert]:
        """Mémorise la télémétrie ; compare chaque position Remote ID à celle-ci."""
        m = obs.message
        if obs.type == "GLOBAL_POSITION_INT":
            if m.lat or m.lon:
                speed = ((m.vx**2 + m.vy**2) ** 0.5) / 100
                self._telemetry[obs.sysid] = _Telemetry(
                    m.lat / 1e7, m.lon / 1e7, speed, obs.received_at
                )
            return []
        if obs.type != "OPEN_DRONE_ID_LOCATION" or not (m.latitude or m.longitude):
            return []
        tel = self._telemetry.get(obs.sysid)
        if tel is None:
            return []
        age = abs((obs.received_at - tel.received_at).total_seconds())
        if age > self.options["max_age_s"]:
            return []
        lat, lon = m.latitude / 1e7, m.longitude / 1e7
        distance = haversine_m(lat, lon, tel.lat, tel.lon)
        accuracy = HORIZONTAL_ACCURACY_M.get(m.horizontal_accuracy)
        tolerance = max(self.options["min_distance_m"], 2 * (accuracy or 0)) + tel.speed_mps * age
        if distance <= tolerance:
            self._since.pop(obs.sysid, None)
            self._reported.discard(obs.sysid)
            return []
        since = self._since.setdefault(obs.sysid, obs.received_at)
        held = (obs.received_at - since).total_seconds()
        if held < self.options["hold_s"] or obs.sysid in self._reported:
            return []
        self._reported.add(obs.sysid)
        name = self.fleet.emitter_name(obs.sysid)
        who = f"{name} (sysid {obs.sysid})" if name else f"sysid {obs.sysid}"
        evidence = {
            # Entiers et coordonnées arrondies : voir docs/alert-format.md (types numériques).
            "distance_m": round(distance),
            "tolerance_m": round(tolerance),
            "held_s": round(held),
            "remote_id": {"lat": round(lat, 7), "lon": round(lon, 7)},
            "telemetry": {"lat": round(tel.lat, 7), "lon": round(tel.lon, 7)},
            "horizontal_accuracy": m.horizontal_accuracy,
            "remote_id_compid": obs.compid,
        }
        description = (
            f"Incohérence Remote ID : {who} annoncé à {distance:.0f} m de sa position de "
            f"télémétrie (tolérance {tolerance:.0f} m) depuis {held:.0f} s"
        )
        return [self.alert(obs, description, evidence)]

"""État affiché par le tableau de bord : positions, posture, dernières alertes, indicateur.

L'état est alimenté par la boucle du capteur (un fil d'exécution) et lu par le
serveur HTTP (d'autres fils) : chaque accès passe par un verrou, et le serveur
ne reçoit qu'un instantané (dictionnaire neuf), jamais les objets internes.
"""

import threading
from collections import deque
from datetime import datetime, timedelta

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.alerts import Alert
from chergui.audit import Auditor
from chergui.config import FleetConfig

MAX_ALERTS = 50
FLEET_WINDOW = timedelta(minutes=5)  # fenêtre de l'indicateur de flotte
STALE_AFTER = timedelta(seconds=10)  # drone « muet » au-delà
CRITICAL_LEVEL = 12


class DashboardState:
    """Agrège ce que le tableau de bord affiche ; sûr entre fils d'exécution."""

    def __init__(self, fleet: FleetConfig) -> None:
        """Prépare un état vide pour la flotte déclarée."""
        self.fleet = fleet
        self._lock = threading.Lock()
        self._auditor = Auditor(fleet)
        self._positions: dict[int, dict] = {}
        self._alerts: deque[dict] = deque(maxlen=MAX_ALERTS)
        self._recent: deque[Alert] = deque(maxlen=1000)  # pour l'indicateur de flotte
        self.source_status = "démarrage"

    def observe(self, message: mavlink.MAVLink_message, received_at: datetime) -> None:
        """Prend en compte un message : posture de la liaison, position des drones."""
        with self._lock:
            self._auditor.observe(message, received_at)
            if message.get_type() != "GLOBAL_POSITION_INT" or (message.lat == 0 == message.lon):
                return
            sysid = message.get_srcSystem()
            if sysid not in {e.sysid for e in self.fleet.emitters if e.role == "vehicle"}:
                return
            self._positions[sysid] = {
                "sysid": sysid,
                "name": self.fleet.emitter_name(sysid),
                "lat": message.lat / 1e7,
                "lon": message.lon / 1e7,
                "relative_alt_m": round(message.relative_alt / 1000, 1),
                "heading_deg": None if message.hdg == 0xFFFF else message.hdg / 100,
                "updated_at": received_at,
            }

    def add_alert(self, alert: Alert) -> None:
        """Ajoute une alerte émise par le moteur de règles."""
        with self._lock:
            self._alerts.appendleft(alert.to_dict())
            self._recent.append(alert)

    def snapshot(self, now: datetime) -> dict:
        """Instantané sérialisable en JSON de tout ce que la page affiche."""
        with self._lock:
            report = self._auditor.report()
            recent = [a for a in self._recent if now - a.timestamp <= FLEET_WINDOW]
            alerting_drones = {a.sysid for a in recent if a.category == "detection"}
            drones = []
            for sysid, position in sorted(self._positions.items()):
                entry = dict(position)
                entry["stale"] = now - position["updated_at"] > STALE_AFTER
                entry["updated_at"] = position["updated_at"].isoformat(timespec="seconds")
                entry["alerting"] = sysid in alerting_drones
                drones.append(entry)
            return {
                "generated_at": now.isoformat(timespec="seconds"),
                "source_status": self.source_status,
                "fleet": _fleet_indicator(recent, drones, self.fleet),
                "drones": drones,
                "links": [_link_summary(link) for link in report["links"]],
                "key_disclaimer": report["key_disclaimer"],
                "alerts": list(self._alerts),
            }


def _fleet_indicator(recent: list[Alert], drones: list[dict], fleet: FleetConfig) -> dict:
    """État global : « alerte », « vigilance » ou « nominal », avec sa raison."""
    detections = [a for a in recent if a.category == "detection"]
    fleet_wide = [a for a in detections if a.rule_id == "CHG-008"]
    declared = sum(1 for e in fleet.emitters if e.role == "vehicle")
    visible = sum(1 for d in drones if not d["stale"])
    if fleet_wide or any(a.level >= CRITICAL_LEVEL for a in detections):
        status = "alerte"
        reason = fleet_wide[-1].description if fleet_wide else "alerte de niveau ≥ 12 récente"
    elif detections:
        status, reason = "vigilance", f"{len(detections)} détection(s) en 5 min"
    else:
        status, reason = "nominal", "aucune détection en 5 min"
    return {
        "status": status,
        "reason": reason,
        "detections_5min": len(detections),
        "drones_visible": visible,
        "drones_declared": declared,
    }


def _link_summary(link: dict) -> dict:
    """Sous-ensemble du rapport d'audit utile à l'affichage."""
    sent, received = link["unsigned_commands_sent"], link["unsigned_commands_received"]
    return {
        "sysid": link["sysid"],
        "compid": link["compid"],
        "name": link["name"],
        "declared": link["declared"],
        "frames": link["frames"],
        "signed_ratio": link["signed_ratio"],
        "mavlink2_ratio": link["mavlink2_ratio"],
        "grade": link["posture"]["grade"],
        "score": link["posture"]["score"],
        "unsigned_critical": sent["critical"] + received["critical"],
    }

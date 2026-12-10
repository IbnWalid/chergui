"""Alertes produites par les règles, et leur format JSON (voir docs/alert-format.md)."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

SENSOR_NAME = "chergui"
FORMAT_VERSION = 1
# « detection » : comportement anormal observé ; « posture » : faiblesse de
# configuration (ex. liaison non signée), constatée même en fonctionnement normal ;
# « health » : santé du capteur lui-même (CHG-000 : signe de vie, alertes perdues).
CATEGORIES = ("detection", "posture", "health")
HEALTH_RULE = ("CHG-000", "sensor_health")


@dataclass
class Alert:
    """Une alerte : quelle règle, quel émetteur, pourquoi (preuves)."""

    rule_id: str
    rule_name: str
    level: int
    description: str
    sysid: int
    compid: int
    timestamp: datetime
    evidence: dict[str, Any] = field(default_factory=dict)
    # Clé complémentaire d'anti-répétition (ex. type de commande) ; vide = une
    # alerte par règle et par émetteur pendant le délai de silence.
    dedup_key: str = ""
    category: str = "detection"

    def to_dict(self) -> dict[str, Any]:
        """Renvoie l'alerte au format JSON documenté (docs/alert-format.md)."""
        return {
            "timestamp": self.timestamp.isoformat(timespec="milliseconds"),
            "sensor": SENSOR_NAME,
            "format_version": FORMAT_VERSION,
            "rule": {
                "id": self.rule_id,
                "name": self.rule_name,
                "level": self.level,
                "category": self.category,
            },
            "description": self.description,
            "sysid": self.sysid,
            "compid": self.compid,
            "evidence": self.evidence,
        }

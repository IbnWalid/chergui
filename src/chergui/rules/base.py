"""Base commune des règles de détection : observation en entrée, alertes en sortie."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.alerts import Alert
from chergui.config import FleetConfig, take_options
from chergui.decoder import has_signature


@dataclass(frozen=True)
class Observation:
    """Un message reçu, avec les métadonnées utiles aux règles."""

    message: mavlink.MAVLink_message
    received_at: datetime
    sysid: int
    compid: int
    type: str
    seq: int
    signature_present: bool
    # Répétition anormale d'une trame déjà vue (heure de la première apparition),
    # transmise aux seules règles qui le demandent (``sees_repeats``).
    repeat_of: datetime | None = None

    @classmethod
    def from_message(
        cls,
        message: mavlink.MAVLink_message,
        received_at: datetime,
        repeat_of: datetime | None = None,
    ) -> "Observation":
        """Construit une observation à partir d'un message décodé."""
        header = message.get_header()
        return cls(
            message=message,
            received_at=received_at,
            sysid=header.srcSystem,
            compid=header.srcComponent,
            type=message.get_type(),
            seq=header.seq,
            signature_present=has_signature(message),
            repeat_of=repeat_of,
        )


class Rule(ABC):
    """Règle de détection : observe les messages un par un, n'agit jamais sur le réseau.

    Une sous-classe définit ``id``, ``name``, ``level`` (échelle Wazuh 0-15),
    ``OPTIONS`` (schéma ``nom → (type, défaut)``) et ``check``.
    """

    id: ClassVar[str]
    name: ClassVar[str]
    level: ClassVar[int]
    category: ClassVar[str] = "detection"
    # Une règle ne voit les répétitions anormales que si elle le demande : les
    # autres compteraient deux fois la même trame (ex. CHG-002 sur ``seq``).
    sees_repeats: ClassVar[bool] = False
    OPTIONS: ClassVar[Mapping[str, tuple[type, Any]]] = {}

    def __init__(self, fleet: FleetConfig, options: Mapping[str, Any] | None = None) -> None:
        """Mémorise la flotte et valide les options de la règle."""
        self.fleet = fleet
        schema = {"enabled": (bool, True), **self.OPTIONS}
        self.options = take_options(options or {}, schema, f"rules.{self.name}")

    @property
    def enabled(self) -> bool:
        """Indique si la règle est active (option ``enabled``, vraie par défaut)."""
        return self.options["enabled"]

    @abstractmethod
    def check(self, obs: Observation) -> list[Alert]:
        """Examine une observation et renvoie les alertes éventuelles."""

    def tick(self, now: datetime) -> list[Alert]:
        """Reçoit l'heure, même sans message ; par défaut, rien à faire.

        Pour les règles qui détectent une **absence** (ex. CHG-009, liaison perdue).
        """
        return []

    def alert(
        self,
        obs: Observation,
        description: str,
        evidence: dict[str, Any],
        dedup_key: str = "",
        level: int | None = None,
        emitter: tuple[int, int] | None = None,
    ) -> Alert:
        """Fabrique une alerte de cette règle pour l'émetteur de l'observation.

        ``level`` remplace le niveau par défaut de la règle quand la gravité dépend
        du contexte (ex. signature attendue ou non). ``emitter`` remplace le couple
        (sysid, compid) de l'observation : une alerte de flotte porte (0, 0).
        """
        sysid, compid = emitter if emitter is not None else (obs.sysid, obs.compid)
        return self.alert_at(
            (sysid, compid), obs.received_at, description, evidence, dedup_key, level
        )

    def alert_at(
        self,
        emitter: tuple[int, int],
        at: datetime,
        description: str,
        evidence: dict[str, Any],
        dedup_key: str = "",
        level: int | None = None,
    ) -> Alert:
        """Fabrique une alerte sans observation (règle à horloge, depuis ``tick``)."""
        sysid, compid = emitter
        return Alert(
            rule_id=self.id,
            rule_name=self.name,
            level=self.level if level is None else level,
            description=description,
            sysid=sysid,
            compid=compid,
            timestamp=at,
            evidence=evidence,
            dedup_key=dedup_key,
            category=self.category,
        )

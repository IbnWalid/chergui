"""Règle CHG-002 « identifiant dupliqué » : numéros de séquence incohérents.

Chaque émetteur MAVLink incrémente un compteur ``seq`` (0-255, puis retour à 0)
à chaque trame qu'il envoie. Pour un même couple (sysid, compid), l'écart
``d = (seq - précédent) mod 256`` vaut donc 1, ou un peu plus en cas de pertes.

Si deux équipements utilisent le même identifiant (usurpation, ou drone mal
configuré), leurs compteurs indépendants s'entremêlent : écarts quelconques,
retours en arrière, numéros répétés, presque à chaque trame. On compte ces
incohérences dans une fenêtre glissante ; un redémarrage (``seq`` repart de 0)
ou une perte isolée n'en produisent qu'une et ne suffisent pas.

On ne se fie pas à la fréquence des HEARTBEAT : ArduPilot en émet en rafale
au démarrage (voir docs/JOURNAL.md, phase 1).
"""

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime

from chergui.alerts import Alert
from chergui.config import ConfigError
from chergui.rules.base import Observation, Rule

RECENT_SEQ = 12


@dataclass
class _EmitterState:
    last_seq: int
    recent: deque = field(default_factory=lambda: deque(maxlen=RECENT_SEQ))
    anomalies: deque = field(default_factory=deque)


class DuplicateId(Rule):
    """Alerte quand la suite des ``seq`` d'un émetteur révèle plusieurs sources."""

    id = "CHG-002"
    name = "duplicate_id"
    level = 12
    OPTIONS = {
        # Écart maximal encore attribué à des pertes de trames (et non à une 2e source).
        "max_gap": (int, 10),
        # Nombre d'incohérences, dans la fenêtre, qui déclenche l'alerte.
        "min_anomalies": (int, 5),
        "window_s": (float, 10.0),
    }

    def __init__(self, *args, **kwargs) -> None:
        """Valide les options et prépare l'état par émetteur."""
        super().__init__(*args, **kwargs)
        if not 1 <= self.options["max_gap"] <= 127:
            raise ConfigError("rules.duplicate_id.max_gap : entier entre 1 et 127 attendu")
        if self.options["min_anomalies"] < 1 or self.options["window_s"] <= 0:
            raise ConfigError("rules.duplicate_id : min_anomalies ≥ 1 et window_s > 0 attendus")
        self._states: dict[tuple[int, int], _EmitterState] = {}

    def check(self, obs: Observation) -> list[Alert]:
        """Met à jour la suite des ``seq`` de l'émetteur et alerte si elle est incohérente."""
        key = (obs.sysid, obs.compid)
        state = self._states.get(key)
        if state is None:
            state = self._states[key] = _EmitterState(last_seq=obs.seq)
            state.recent.append(obs.seq)
            return []
        gap = (obs.seq - state.last_seq) % 256
        state.last_seq = obs.seq
        state.recent.append(obs.seq)
        if 1 <= gap <= self.options["max_gap"]:
            return []
        return self._record_anomaly(obs, state, gap)

    def _record_anomaly(self, obs: Observation, state: _EmitterState, gap: int) -> list[Alert]:
        """Ajoute une incohérence à la fenêtre et alerte si le seuil est atteint."""
        now: datetime = obs.received_at
        state.anomalies.append(now)
        while (now - state.anomalies[0]).total_seconds() > self.options["window_s"]:
            state.anomalies.popleft()
        count = len(state.anomalies)
        if count < self.options["min_anomalies"]:
            return []
        state.anomalies.clear()  # repartir de zéro : la suivante demandera un nouveau faisceau
        evidence = {
            "anomalies": count,
            "window_s": self.options["window_s"],
            "last_gap": gap,
            "recent_seq": list(state.recent),
            "message_type": obs.type,
        }
        description = (
            f"Identifiant dupliqué probable : sysid {obs.sysid}, compid {obs.compid}, "
            f"{count} incohérences de numéros de séquence en {self.options['window_s']:g} s"
        )
        return [self.alert(obs, description, evidence)]

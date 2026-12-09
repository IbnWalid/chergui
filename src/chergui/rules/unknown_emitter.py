"""Règle CHG-001 « émetteur inconnu » : couple sysid/compid absent de la liste blanche.

Un sysid inconnu signale un équipement étranger à la flotte (station sol pirate,
drone intrus). Un sysid connu avec un compid inattendu signale un composant qui
n'a rien à faire là (ou une usurpation maladroite). Règle sans état.
"""

from chergui.alerts import Alert
from chergui.rules.base import Observation, Rule


class UnknownEmitter(Rule):
    """Alerte quand un message vient d'un couple (sysid, compid) non autorisé."""

    id = "CHG-001"
    name = "unknown_emitter"
    level = 10

    def check(self, obs: Observation) -> list[Alert]:
        """Renvoie une alerte si l'émetteur de l'observation n'est pas dans la liste blanche."""
        if self.fleet.is_allowed(obs.sysid, obs.compid):
            return []
        declared = self.fleet.emitter_name(obs.sysid)
        evidence = {"message_type": obs.type, "known_sysid": declared is not None}
        if declared is None:
            description = (
                f"Émetteur inconnu : sysid {obs.sysid}, compid {obs.compid} "
                "absent de la liste blanche"
            )
        else:
            allowed = sorted(next(e.compids for e in self.fleet.emitters if e.sysid == obs.sysid))
            evidence |= {"emitter_name": declared, "allowed_compids": allowed}
            description = (
                f"Composant inattendu : compid {obs.compid} pour {declared} (sysid {obs.sysid}), "
                f"autorisés : {allowed}"
            )
        return [self.alert(obs, description, evidence)]

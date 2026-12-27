"""Règle CHG-006 « rejeu probable » : trame répétée, ou horodatage de signature non croissant.

Deux indices, observables sans la clé de signature :

1. **Répétition anormale** (dédoublonnage, ``--dedup-window``) : la même trame,
   octet pour octet, revient par un chemin déjà vu ou depuis un tiers. Les
   recopies normales du routeur sont écartées en amont (``sensor.Deduplicator``).
2. **Horodatage de signature non croissant** : pour une trame signée, le bloc de
   signature porte un horodatage de 48 bits (10 µs depuis 2015). La spécification
   MAVLink impose qu'il croisse pour chaque flux (sysid, compid, link_id) ; un
   drone qui vérifie les signatures rejette justement les horodatages anciens.
   Une trame signée dont l'horodatage est inférieur ou égal au dernier vu sur son
   flux est donc une copie d'une trame ancienne : un rejeu, ou une horloge de
   signature remise à zéro (configuration à corriger elle aussi).

Angles morts (voir docs/threat-model.md, TM-011) : une trame **non signée**
rejouée après la fenêtre de dédoublonnage est indiscernable d'une trame neuve
(seul CHG-002 peut la trahir par son ``seq``) ; une trame signée rejouée sur un
flux dont le capteur n'a vu aucune trame plus récente (capteur redémarré,
segment non observé) passe aussi.
"""

from collections import OrderedDict
from datetime import UTC, datetime, timedelta

from chergui.alerts import Alert
from chergui.decoder import signature_info
from chergui.rules.base import Observation, Rule

SIGNING_EPOCH = datetime(2015, 1, 1, tzinfo=UTC)
TICK = timedelta(microseconds=10)
LEVEL_UNSIGNED_REPEAT = 10
LEVEL_SIGNED = 12
MAX_FUTURE = timedelta(days=1)  # avance tolérée de l'horloge de signature
MAX_STREAMS = 10_000  # flux (sysid, compid, link_id) suivis au plus : mémoire bornée


def signing_time(timestamp: int) -> datetime:
    """Convertit un horodatage de signature (unités de 10 µs depuis 2015) en date UTC."""
    return SIGNING_EPOCH + timestamp * TICK


class Replay(Rule):
    """Signale les répétitions anormales et les horodatages de signature non croissants."""

    id = "CHG-006"
    name = "replay"
    level = LEVEL_SIGNED
    sees_repeats = True

    def __init__(self, *args, **kwargs) -> None:
        """Prépare le suivi du dernier horodatage de signature par flux."""
        super().__init__(*args, **kwargs)
        self._last: OrderedDict[tuple[int, int, int], int] = OrderedDict()

    def check(self, obs: Observation) -> list[Alert]:
        """Examine une répétition signalée par le dédoublonnage, ou l'horodatage de signature."""
        info = signature_info(obs.message)
        if obs.repeat_of is not None:
            return [self._repeat_alert(obs, info)]
        if info is None:
            return []
        link_id, timestamp = info
        # Un horodatage très en avance ne sert pas de référence : une seule trame forgée
        # ferait passer toutes les trames légitimes suivantes pour des rejeux (v0.6.1).
        if signing_time(timestamp) > obs.received_at + MAX_FUTURE:
            return [self._future_alert(obs, link_id, timestamp)]
        key = (obs.sysid, obs.compid, link_id)
        last = self._last.get(key)
        if last is not None and timestamp <= last:
            return [self._timestamp_alert(obs, link_id, timestamp, last)]
        self._last[key] = timestamp
        self._last.move_to_end(key)
        if len(self._last) > MAX_STREAMS:
            self._last.popitem(last=False)
        return []

    def _repeat_alert(self, obs: Observation, info: tuple[int, int] | None) -> Alert:
        interval = (obs.received_at - obs.repeat_of).total_seconds()
        evidence = {
            "indicator": "identical_frame",
            "message_type": obs.type,
            "seq": obs.seq,
            "signed": info is not None,
            "interval_s": round(interval, 3),
        }
        if info is not None:
            evidence |= {"link_id": info[0], "signature_timestamp": info[1]}
        description = (
            f"Rejeu probable : trame {obs.type} de sysid {obs.sysid}/compid {obs.compid} "
            f"reçue à nouveau à l'identique {interval:.2f} s plus tard"
        )
        level = LEVEL_SIGNED if info is not None else LEVEL_UNSIGNED_REPEAT
        return self.alert(obs, description, evidence, dedup_key="identical", level=level)

    def _future_alert(self, obs: Observation, link_id: int, timestamp: int) -> Alert:
        when = signing_time(timestamp).isoformat(timespec="seconds")
        evidence = {
            "indicator": "future_signature_timestamp",
            "message_type": obs.type,
            "link_id": link_id,
            "signature_timestamp": timestamp,
            "signature_time": when,
        }
        description = (
            f"Horodatage de signature dans le futur ({when}) sur le flux sysid {obs.sysid}/"
            f"compid {obs.compid}/link_id {link_id} : trame forgée ou horloge déréglée"
        )
        return self.alert(obs, description, evidence, dedup_key=f"future:{link_id}")

    def _timestamp_alert(self, obs: Observation, link_id: int, timestamp: int, last: int) -> Alert:
        backwards_s = (last - timestamp) * TICK.total_seconds()
        evidence = {
            "indicator": "signature_timestamp",
            "message_type": obs.type,
            "link_id": link_id,
            "signature_timestamp": timestamp,
            "last_timestamp": last,
            "signature_time": signing_time(timestamp).isoformat(timespec="milliseconds"),
            "backwards_s": round(backwards_s, 5),
        }
        verb = "se répète" if timestamp == last else f"recule de {backwards_s:.3f} s"
        description = (
            f"Rejeu probable : horodatage de signature qui {verb} sur le flux "
            f"sysid {obs.sysid}/compid {obs.compid}/link_id {link_id} ({obs.type})"
        )
        return self.alert(obs, description, evidence, dedup_key=f"timestamp:{link_id}")

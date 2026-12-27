"""Boucles du capteur : octets reçus → messages → enregistrements JSON ou alertes.

- ``run`` (commande ``listen``) : une ligne JSON par message (journal du trafic).
- ``watch`` (commande ``watch``) : applique les règles, une ligne JSON par alerte.
"""

import json
from collections import Counter, OrderedDict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TextIO

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.alerts import HEALTH_RULE, Alert
from chergui.decoder import FrameDecoder, to_record
from chergui.engine import RuleEngine
from chergui.sources import Flow


def utc_now() -> datetime:
    """Renvoie l'heure courante en UTC (horloge par défaut du capteur)."""
    return datetime.now(UTC)


@dataclass
class SensorStats:
    """Compteurs de fin d'exécution, affichés sur la sortie d'erreur."""

    messages: int = 0
    bad_frames: int = 0
    alerts: int = 0
    # Copies écartées par le dédoublonnage : recopies normales du routeur, et
    # répétitions anormales (même chemin deux fois, ou autre émetteur).
    expected_copies: int = 0
    abnormal_repeats: int = 0
    lost_packets: int = 0  # jetés par le noyau avant d'atteindre le capteur (capture:)

    @property
    def duplicates(self) -> int:
        """Total des copies écartées (attendues + anormales)."""
        return self.expected_copies + self.abnormal_repeats


SEQ_CYCLE = 256  # seq tient sur un octet : il revient à la même valeur toutes les 256 trames


def frame_emitter(frame: bytes) -> tuple[int, int]:
    """(sysid, compid) lus dans l'en-tête brut d'une trame MAVLink 1 ou 2."""
    if frame[:1] == b"\xfd" and len(frame) > 6:
        return frame[5], frame[6]
    if len(frame) > 4:
        return frame[3], frame[4]
    return 0, 0


EXPECTED = "expected"
ABNORMAL = "abnormal"


@dataclass
class _Sighting:
    """Première apparition d'une trame et chemins par lesquels elle est passée."""

    first_seen: datetime
    first_flow: Flow | None
    flows: set
    emitter_count: int = 0  # trames distinctes de l'émetteur à la première apparition


class Deduplicator:
    """Classe les trames identiques (octet pour octet) vues il y a moins de ``window_s``.

    Avec une source « capture », un message passe par le routeur, qui le recopie
    vers chaque autre destinataire : A→R, puis R→B, R→C. Ces recopies sont
    **attendues** (chemin nouveau, émis depuis l'adresse IP du relais ou de
    l'émetteur d'origine).
    Une répétition est **anormale** si elle reprend un chemin déjà vu, si elle
    vient d'un tiers, ou si la source ne donne pas de chemin (UDP, TCP, fichier :
    une même trame n'y arrive jamais deux fois en fonctionnement normal).
    Deux envois légitimes d'un même émetteur diffèrent au moins par ``seq``…
    sauf quand ``seq`` (un octet) a fait le tour : un drone immobile qui émet vite
    (≈ 150 trames/s quand une station sol augmente les débits) renvoie, 1,7 s plus
    tard, une trame identique octet pour octet (ex. ``SIMSTATE``). Si l'émetteur a
    produit au moins ``SEQ_CYCLE - 1`` autres trames distinctes depuis la première
    apparition, la trame est une **nouvelle émission**, pas une répétition (v0.5.1).
    """

    def __init__(self, window_s: float, max_entries: int = 50_000) -> None:
        """Prépare une mémoire des trames récentes, bornée en durée et en taille."""
        self.window_s = window_s
        self.max_entries = max_entries
        self._seen: OrderedDict[bytes, _Sighting] = OrderedDict()
        self._emitted: Counter[tuple[int, int]] = Counter()  # trames distinctes par émetteur

    def classify(self, frame: bytes, now: datetime, flow: Flow | None = None) -> str | None:
        """Renvoie ``None`` (première vue), ``"expected"`` ou ``"abnormal"``."""
        self._expire(now)
        sighting = self._seen.get(frame)
        emitter = frame_emitter(frame)
        if sighting is not None and (
            self._emitted[emitter] - sighting.emitter_count >= SEQ_CYCLE - 1
        ):
            del self._seen[frame]  # seq a fait le tour : nouvelle émission légitime
            sighting = None
        if sighting is None:
            self._emitted[emitter] += 1
            self._seen[frame] = _Sighting(now, flow, {flow}, self._emitted[emitter])
            if len(self._seen) > self.max_entries:
                self._seen.popitem(last=False)
            return None
        first = sighting.first_flow
        # Le relais est reconnu à son adresse IP : un routeur écoute sur un port par
        # liaison (14551, 14552…) et recopie depuis le port de chaque destinataire.
        relay_or_origin = (
            first is not None and flow is not None and flow[0][0] in (first[0][0], first[1][0])
        )
        verdict = EXPECTED if flow not in sighting.flows and relay_or_origin else ABNORMAL
        sighting.flows.add(flow)
        return verdict

    def first_seen(self, frame: bytes) -> datetime | None:
        """Heure de première apparition d'une trame encore en mémoire."""
        sighting = self._seen.get(frame)
        return sighting.first_seen if sighting else None

    def _expire(self, now: datetime) -> None:
        while self._seen:
            oldest_frame, sighting = next(iter(self._seen.items()))
            if (now - sighting.first_seen).total_seconds() <= self.window_s:
                break
            del self._seen[oldest_frame]


MAX_STREAMS = 256  # liaisons décodées en parallèle : mémoire bornée
PARTIAL_MAX_S = 1.0  # au-delà, le reste d'une trame incomplète n'arrivera plus


@dataclass
class _Stream:
    """Décodeur d'une liaison, et heure depuis laquelle une trame y est incomplète."""

    decoder: FrameDecoder
    partial_since: datetime | None = None


class StreamDecoder:
    """Décode chaque liaison séparément (v0.6.1).

    Un décodeur commun à toute la capture mélangeait les liaisons : un datagramme
    contenant une amorce tronquée retenait les trames suivantes, venues d'**autres**
    émetteurs. Elles sortaient en retard, avec le chemin d'un autre datagramme, et le
    dédoublonnage prenait alors les recopies du routeur pour des rejeux.

    Une trame coupée entre deux datagrammes d'une même liaison reste reconstituée.
    Une amorce sans suite est abandonnée dès qu'un datagramme se suffit à lui-même, ou
    au bout de ``PARTIAL_MAX_S`` ; les trames qu'elle recouvrait sont retrouvées.
    Les sources sans chemin ni émetteur (TCP, fichier) sont un flux d'octets unique.
    """

    def __init__(self) -> None:
        """Prépare une table de décodeurs vide."""
        self._streams: OrderedDict[object, _Stream] = OrderedDict()
        self._closed_bad_frames = 0

    @property
    def bad_frames(self) -> int:
        """Total des fausses amorces écartées, toutes liaisons confondues."""
        return self._closed_bad_frames + sum(s.decoder.bad_frames for s in self._streams.values())

    def feed(self, chunk: bytes, now: datetime) -> Iterator[tuple[list, Flow | None]]:
        """Décode un bloc ; produit des couples ``(messages, chemin)``."""
        flow = getattr(chunk, "flow", None)
        key = flow or getattr(chunk, "peer", None)
        stream = self._streams.get(key)
        if stream is None:
            stream = self._streams[key] = _Stream(FrameDecoder(datagrams=key is not None))
            if len(self._streams) > MAX_STREAMS:
                old_key, old = self._streams.popitem(last=False)
                yield old.decoder.flush(), _as_flow(old_key)
                self._closed_bad_frames += old.decoder.bad_frames
        self._streams.move_to_end(key)
        if key is not None and stream.decoder.pending and _self_contained(chunk):
            # Vider AVANT d'ajouter le bloc : sinon l'amorce pourrait en prendre le début.
            yield stream.decoder.flush(), flow
        was_partial = stream.decoder.pending
        yield stream.decoder.feed(chunk), flow
        if not stream.decoder.pending:
            stream.partial_since = None
        elif not was_partial or stream.partial_since is None:
            stream.partial_since = now

    def expire(self, now: datetime) -> Iterator[tuple[list, Flow | None]]:
        """Vide les liaisons dont une trame reste incomplète depuis trop longtemps."""
        for key, stream in self._streams.items():
            since = stream.partial_since
            if key is None or since is None or (now - since).total_seconds() < PARTIAL_MAX_S:
                continue
            stream.partial_since = None
            yield stream.decoder.flush(), _as_flow(key)

    def flush(self) -> Iterator[tuple[list, Flow | None]]:
        """Vide toutes les liaisons (fin de la source)."""
        for key, stream in self._streams.items():
            yield stream.decoder.flush(), _as_flow(key)


def _as_flow(key: object) -> Flow | None:
    """Chemin correspondant à une clé de liaison, ou ``None`` si ce n'en est pas un."""
    return key if isinstance(key, tuple) and isinstance(key[0], tuple) else None


def _self_contained(chunk: bytes) -> bool:
    """Indique si un datagramme ne contient que des trames entières et valides."""
    decoder = FrameDecoder(datagrams=True)
    return bool(decoder.feed(chunk)) and not decoder.pending and not decoder.bad_frames


@dataclass(frozen=True)
class Received:
    """Un message reçu, avec son heure de réception.

    ``repeat_of`` : s'il s'agit d'une répétition anormale, heure de la première
    apparition de la trame identique ; sinon ``None``.
    ``message`` vaut ``None`` pour un signal d'inactivité : la source n'a rien reçu
    pendant ``sources.IDLE_S``, seule l'heure compte (règles sur une absence).
    """

    message: mavlink.MAVLink_message | None
    received_at: datetime
    repeat_of: datetime | None = None


def iter_messages(
    chunks: Iterable[bytes],
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
    dedup_window_s: float = 0.0,
) -> Iterator[Received]:
    """Décode les blocs d'octets et produit un :class:`Received` par message.

    ``stats`` est mis à jour au fil de l'eau : l'appelant garde un bilan juste
    même si la boucle est interrompue (Ctrl+C). En fin de source (fichier
    terminé, connexion fermée), le décodeur est vidé. Avec ``dedup_window_s``
    > 0, les recopies attendues sont écartées ; les répétitions anormales sont
    produites, marquées (``repeat_of``), pour que la règle de rejeu les examine.
    """
    decoder = StreamDecoder()
    last_expiry: datetime | None = None
    stats = stats if stats is not None else SensorStats()
    dedup = Deduplicator(dedup_window_s) if dedup_window_s > 0 else None

    def accept(messages, received_at, flow):
        for message in messages:
            repeat_of = None
            if dedup is not None:
                frame = bytes(message.get_msgbuf())
                verdict = dedup.classify(frame, received_at, flow)
                if verdict == EXPECTED:
                    stats.expected_copies += 1
                    continue
                if verdict == ABNORMAL:
                    stats.abnormal_repeats += 1
                    repeat_of = dedup.first_seen(frame)
            if repeat_of is None:
                stats.messages += 1
            yield Received(message, received_at, repeat_of)

    chunk = None
    for chunk in chunks:
        received_at = getattr(chunk, "captured_at", None) or clock()
        stats.lost_packets += getattr(chunk, "lost", 0)
        if last_expiry is None or (received_at - last_expiry).total_seconds() >= PARTIAL_MAX_S:
            last_expiry = received_at
            for messages, flow in decoder.expire(received_at):
                yield from accept(messages, received_at, flow)
        if not chunk:  # inactivité de la source
            stats.bad_frames = decoder.bad_frames
            yield Received(None, received_at)
            continue
        for messages, flow in decoder.feed(chunk, received_at):
            yield from accept(messages, received_at, flow)
        stats.bad_frames = decoder.bad_frames
    if chunk is None or getattr(chunk, "captured_at", None) is None:
        received_at = clock()  # sinon : fin de la capture, à l'heure de son dernier bloc
    for messages, flow in decoder.flush():
        yield from accept(messages, received_at, flow)
    stats.bad_frames = decoder.bad_frames


def run(
    chunks: Iterable[bytes],
    out: TextIO,
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
    dedup_window_s: float = 0.0,
) -> SensorStats:
    """Écrit une ligne JSON par message MAVLink (commande ``listen``).

    ``clock`` est injectable pour rendre les tests déterministes. La sortie est
    vidée à chaque ligne pour qu'un outil en aval (``jq``, Wazuh) la voie aussitôt.
    """
    stats = stats if stats is not None else SensorStats()
    for item in iter_messages(chunks, clock, stats, dedup_window_s):
        if item.message is None or item.repeat_of is not None:
            continue  # journal du trafic : une ligne par trame distincte
        out.write(json.dumps(to_record(item.message, item.received_at)) + "\n")
        out.flush()
    return stats


def heartbeat(now: datetime, started: datetime, interval_s: float, stats: SensorStats) -> Alert:
    """Signe de vie du capteur (CHG-000, niveau 3, catégorie ``health``).

    Son **absence** est le signal : la règle Wazuh de veille alerte quand aucun signe
    de vie n'est arrivé depuis plusieurs intervalles (capteur arrêté, bloqué, ou
    liaison d'alertes coupée). Il porte aussi un bilan pour suivre le capteur.
    """
    rule_id, rule_name = HEALTH_RULE
    return Alert(
        rule_id=rule_id,
        rule_name=rule_name,
        level=3,
        description=f"Signe de vie du capteur (toutes les {interval_s:g} s)",
        sysid=0,
        compid=0,
        timestamp=now,
        evidence={
            "event": "heartbeat",
            "interval_s": interval_s,
            "uptime_s": round((now - started).total_seconds()),
            "messages": stats.messages,
            "alerts": stats.alerts,
            "bad_frames": stats.bad_frames,
            "lost_packets": stats.lost_packets,
        },
        category="health",
    )


class LossMonitor:
    """Alerte (CHG-000) quand le noyau jette des paquets de façon durable (v0.7).

    Une rafale isolée ne figure que dans le signe de vie. Des pertes dans ``PERIODS``
    périodes de ``PERIOD_S`` secondes de suite signifient que le capteur ne suit plus :
    une alerte par épisode, et au plus une toutes les ``REPEAT_S`` secondes.
    """

    PERIOD_S = 10.0
    PERIODS = 3
    REPEAT_S = 300.0

    def __init__(self) -> None:
        """Prépare un suivi sans perte."""
        self._start: datetime | None = None
        self._base = 0  # total des pertes au début de la période
        self._streak = 0
        self._lost = 0
        self._reported = False
        self._last_alert: datetime | None = None

    def check(self, now: datetime, total: int) -> Alert | None:
        """Reçoit l'heure et le total des pertes ; renvoie l'alerte s'il y a lieu."""
        if self._start is None:
            self._start, self._base = now, 0
        if (now - self._start).total_seconds() < self.PERIOD_S:
            return None
        lost, self._start, self._base = total - self._base, now, total
        if lost == 0:
            self._streak = self._lost = 0
            self._reported = False
            return None
        self._streak += 1
        self._lost += lost
        recent = (
            self._last_alert is not None
            and (now - self._last_alert).total_seconds() < self.REPEAT_S
        )
        if self._streak < self.PERIODS or self._reported or recent:
            return None
        self._reported, self._last_alert = True, now
        duration = round(self._streak * self.PERIOD_S)
        rule_id, rule_name = HEALTH_RULE
        return Alert(
            rule_id=rule_id,
            rule_name=rule_name,
            level=10,
            description=(
                f"Capteur débordé : {self._lost} paquet(s) perdu(s) en {duration} s, "
                "détection dégradée (fausses CHG-002 et CHG-006 possibles)"
            ),
            sysid=0,
            compid=0,
            timestamp=now,
            evidence={
                "event": "packet_loss",
                "lost": self._lost,
                "duration_s": duration,
                "lost_total": total,
            },
            category="health",
        )


def watch(
    chunks: Iterable[bytes],
    engine: RuleEngine,
    outputs: Iterable[TextIO],
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
    dedup_window_s: float = 0.0,
    heartbeat_s: float = 0.0,
) -> SensorStats:
    """Applique les règles et écrit une ligne JSON par alerte dans chaque sortie.

    À chaque message, et quand la source est inactive, le moteur reçoit aussi
    l'heure (``engine.tick``) pour les règles qui agissent sur une absence. Avec
    ``heartbeat_s`` > 0, un signe de vie (CHG-000) part au démarrage puis à chaque
    intervalle ; il n'est pas compté dans ``stats.alerts``.
    """
    stats = stats if stats is not None else SensorStats()
    streams = list(outputs)

    def emit(alert: Alert) -> None:
        line = json.dumps(alert.to_dict(), ensure_ascii=False) + "\n"
        for stream in streams:
            stream.write(line)
            stream.flush()

    started = last_beat = None
    losses = LossMonitor()
    for item in iter_messages(chunks, clock, stats, dedup_window_s):
        now = item.received_at
        if heartbeat_s > 0 and (
            last_beat is None or (now - last_beat).total_seconds() >= heartbeat_s
        ):
            started = started or now
            last_beat = now
            emit(heartbeat(now, started, heartbeat_s, stats))
        loss = losses.check(now, stats.lost_packets)
        if loss is not None:
            emit(loss)
        alerts = []
        if item.message is not None:
            alerts += engine.process(item.message, now, item.repeat_of)
        alerts += engine.tick(now)
        for alert in alerts:
            emit(alert)
            stats.alerts += 1
    return stats

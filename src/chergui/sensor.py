"""Boucles du capteur : octets reçus → messages → enregistrements JSON ou alertes.

- ``run`` (commande ``listen``) : une ligne JSON par message (journal du trafic).
- ``watch`` (commande ``watch``) : applique les règles, une ligne JSON par alerte.
"""

import json
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TextIO

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from chergui.decoder import FrameDecoder, to_record
from chergui.engine import RuleEngine


def utc_now() -> datetime:
    """Renvoie l'heure courante en UTC (horloge par défaut du capteur)."""
    return datetime.now(UTC)


@dataclass
class SensorStats:
    """Compteurs de fin d'exécution, affichés sur la sortie d'erreur."""

    messages: int = 0
    bad_frames: int = 0
    alerts: int = 0
    duplicates: int = 0


class Deduplicator:
    """Écarte les trames identiques (octet pour octet) vues il y a moins de ``window_s``.

    Utile avec une source « capture » : un message diffusé, que le routeur recopie
    vers chaque drone, est capturé une fois par copie. Deux envois distincts d'un
    même émetteur diffèrent au moins par leur numéro ``seq`` : ils sont gardés.
    Limite assumée : un rejeu exact dans la fenêtre est aussi écarté.
    """

    def __init__(self, window_s: float, max_entries: int = 50_000) -> None:
        """Prépare une mémoire des trames récentes, bornée en durée et en taille."""
        self.window_s = window_s
        self.max_entries = max_entries
        self._seen: OrderedDict[bytes, datetime] = OrderedDict()

    def is_duplicate(self, frame: bytes, now: datetime) -> bool:
        """Indique si la trame a déjà été vue dans la fenêtre ; sinon la mémorise."""
        while self._seen:
            oldest_frame, seen_at = next(iter(self._seen.items()))
            if (now - seen_at).total_seconds() <= self.window_s:
                break
            del self._seen[oldest_frame]
        if frame in self._seen:
            return True
        self._seen[frame] = now
        if len(self._seen) > self.max_entries:
            self._seen.popitem(last=False)
        return False


def iter_messages(
    chunks: Iterable[bytes],
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
    dedup_window_s: float = 0.0,
) -> Iterator[tuple[mavlink.MAVLink_message, datetime]]:
    """Décode les blocs d'octets et produit ``(message, heure de réception)``.

    ``stats`` est mis à jour au fil de l'eau : l'appelant garde un bilan juste
    même si la boucle est interrompue (Ctrl+C). En fin de source (fichier
    terminé, connexion fermée), le décodeur est vidé. Avec ``dedup_window_s``
    > 0, les trames recopiées à l'identique sont écartées (voir ``Deduplicator``).
    """
    decoder = FrameDecoder()
    stats = stats if stats is not None else SensorStats()
    dedup = Deduplicator(dedup_window_s) if dedup_window_s > 0 else None

    def accept(messages, received_at):
        for message in messages:
            if dedup is not None and dedup.is_duplicate(bytes(message.get_msgbuf()), received_at):
                stats.duplicates += 1
                continue
            stats.messages += 1
            yield message, received_at

    for chunk in chunks:
        received_at = clock()
        yield from accept(decoder.feed(chunk), received_at)
        stats.bad_frames = decoder.bad_frames
    yield from accept(decoder.flush(), clock())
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
    for message, received_at in iter_messages(chunks, clock, stats, dedup_window_s):
        out.write(json.dumps(to_record(message, received_at)) + "\n")
        out.flush()
    return stats


def watch(
    chunks: Iterable[bytes],
    engine: RuleEngine,
    outputs: Iterable[TextIO],
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
    dedup_window_s: float = 0.0,
) -> SensorStats:
    """Applique les règles et écrit une ligne JSON par alerte dans chaque sortie."""
    stats = stats if stats is not None else SensorStats()
    streams = list(outputs)
    for message, received_at in iter_messages(chunks, clock, stats, dedup_window_s):
        for alert in engine.process(message, received_at):
            line = json.dumps(alert.to_dict(), ensure_ascii=False) + "\n"
            for stream in streams:
                stream.write(line)
                stream.flush()
            stats.alerts += 1
    return stats

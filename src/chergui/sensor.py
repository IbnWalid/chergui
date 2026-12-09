"""Boucles du capteur : octets reçus → messages → enregistrements JSON ou alertes.

- ``run`` (commande ``listen``) : une ligne JSON par message (journal du trafic).
- ``watch`` (commande ``watch``) : applique les règles, une ligne JSON par alerte.
"""

import json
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


def iter_messages(
    chunks: Iterable[bytes],
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
) -> Iterator[tuple[mavlink.MAVLink_message, datetime]]:
    """Décode les blocs d'octets et produit ``(message, heure de réception)``.

    ``stats`` est mis à jour au fil de l'eau : l'appelant garde un bilan juste
    même si la boucle est interrompue (Ctrl+C). En fin de source (fichier
    terminé, connexion fermée), le décodeur est vidé.
    """
    decoder = FrameDecoder()
    stats = stats if stats is not None else SensorStats()
    for chunk in chunks:
        received_at = clock()
        for message in decoder.feed(chunk):
            stats.messages += 1
            yield message, received_at
        stats.bad_frames = decoder.bad_frames
    received_at = clock()
    for message in decoder.flush():
        stats.messages += 1
        yield message, received_at
    stats.bad_frames = decoder.bad_frames


def run(
    chunks: Iterable[bytes],
    out: TextIO,
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
) -> SensorStats:
    """Écrit une ligne JSON par message MAVLink (commande ``listen``).

    ``clock`` est injectable pour rendre les tests déterministes. La sortie est
    vidée à chaque ligne pour qu'un outil en aval (``jq``, Wazuh) la voie aussitôt.
    """
    stats = stats if stats is not None else SensorStats()
    for message, received_at in iter_messages(chunks, clock, stats):
        out.write(json.dumps(to_record(message, received_at)) + "\n")
        out.flush()
    return stats


def watch(
    chunks: Iterable[bytes],
    engine: RuleEngine,
    outputs: Iterable[TextIO],
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
) -> SensorStats:
    """Applique les règles et écrit une ligne JSON par alerte dans chaque sortie."""
    stats = stats if stats is not None else SensorStats()
    streams = list(outputs)
    for message, received_at in iter_messages(chunks, clock, stats):
        for alert in engine.process(message, received_at):
            line = json.dumps(alert.to_dict(), ensure_ascii=False) + "\n"
            for stream in streams:
                stream.write(line)
                stream.flush()
            stats.alerts += 1
    return stats

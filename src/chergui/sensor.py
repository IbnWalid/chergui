"""Boucle principale du capteur : octets reçus → messages → une ligne JSON par message."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TextIO

from chergui.decoder import FrameDecoder, to_record


def utc_now() -> datetime:
    """Renvoie l'heure courante en UTC (horloge par défaut du capteur)."""
    return datetime.now(UTC)


@dataclass
class SensorStats:
    """Compteurs de fin d'exécution, affichés sur la sortie d'erreur."""

    messages: int = 0
    bad_frames: int = 0


def run(
    chunks: Iterable[bytes],
    out: TextIO,
    clock: Callable[[], datetime] = utc_now,
    stats: SensorStats | None = None,
) -> SensorStats:
    """Décode chaque bloc d'octets et écrit une ligne JSON par message MAVLink.

    ``clock`` est injectable pour rendre les tests déterministes. La sortie est
    vidée après chaque bloc pour qu'un outil en aval (Wazuh, ``jq``) voie les
    messages sans attendre. ``stats`` est mis à jour au fil de l'eau : l'appelant
    garde un bilan juste même si la boucle est interrompue (Ctrl+C).
    """
    decoder = FrameDecoder()
    if stats is None:
        stats = SensorStats()
    for chunk in chunks:
        _write(decoder.feed(chunk), clock(), out, stats)
        stats.bad_frames = decoder.bad_frames
    # Source terminée (fin de fichier, connexion fermée) : on vide le décodeur.
    _write(decoder.flush(), clock(), out, stats)
    stats.bad_frames = decoder.bad_frames
    return stats


def _write(messages: list, received_at: datetime, out: TextIO, stats: SensorStats) -> None:
    """Écrit une ligne JSON par message, puis vide la sortie."""
    for message in messages:
        out.write(json.dumps(to_record(message, received_at)) + "\n")
        stats.messages += 1
    out.flush()

"""Relais des alertes vers le SIEM, avec stockage sur disque et renvoi (``chergui forward``).

Le capteur écrit ses alertes dans un fichier local (une ligne JSON par alerte) :
c'est le **stockage**, sur disque, qui ne dépend pas du réseau. Ce relais, un
processus séparé, lit ce fichier et transmet chaque ligne au SIEM en syslog sur
TCP. Il retient dans un fichier d'état la position de la dernière ligne
**confirmée** : si le SIEM est injoignable, les alertes restent dans le fichier et
partent dans l'ordre au retour de la liaison, sans doublon (ADR-0012).

Confirmation : TCP n'a pas d'accusé de réception applicatif, mais le noyau sait
combien d'octets envoyés le destinataire n'a pas encore acquittés (``TIOCOUTQ``,
alias ``SIOCOUTQ`` sous Linux). Une ligne est confirmée quand tous ses octets ont
été acquittés par la pile TCP du SIEM ; c'est alors seulement que la position
avance. Après une coupure, seules les lignes non acquittées repartent.

Taille maximale : si le retard (octets écrits mais pas encore confirmés) dépasse
``max_backlog_bytes``, les plus anciennes lignes sont abandonnées, comptées, et un
avis de perte (CHG-000) est transmis en premier au retour de la liaison.

Ce module ne voit que des lignes de texte : il n'importe ni les sources MAVLink ni
pymavlink (vérifié par tests/test_charte.py). Il n'écrit que vers le SIEM.
"""

import fcntl
import json
import os
import socket
import struct
import sys
import termios
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

DEFAULT_MAX_BACKLOG_BYTES = 10 * 1024 * 1024
BATCH_BYTES = 64 * 1024
# Lecture par morceaux du retard à abandonner : la mémoire reste bornée quelle que
# soit la taille du fichier (conteneur du relais limité à 128 Mio).
CHUNK_BYTES = 1024 * 1024
# Une alerte fait quelques centaines d'octets ; au-delà, la ligne est abandonnée
# (comptée et signalée) plutôt que de bloquer le relais.
MAX_LINE_BYTES = 1024 * 1024
ACK_TIMEOUT_S = 10.0
POLL_S = 0.5
MAX_BACKOFF_S = 30.0


@dataclass
class State:
    """Position confirmée dans le fichier d'alertes, et compteur d'alertes abandonnées."""

    inode: int | None = None
    offset: int = 0
    dropped: int = 0

    @classmethod
    def load(cls, path: Path) -> "State | None":
        """Relit l'état ; ``None`` s'il n'existe pas encore (premier démarrage)."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        return cls(data.get("inode"), int(data["offset"]), int(data.get("dropped", 0)))

    def save(self, path: Path) -> None:
        """Écrit l'état de façon atomique (fichier temporaire, fsync, renommage)."""
        tmp = path.with_name(path.name + ".tmp")
        with tmp.open("w", encoding="utf-8") as handle:
            json.dump({"inode": self.inode, "offset": self.offset, "dropped": self.dropped}, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)


def parse_target(text: str) -> tuple[str, int]:
    """Lit la destination ``tcp:HÔTE:PORT`` (seul transport proposé)."""
    scheme, _, rest = text.partition(":")
    host, _, port = rest.rpartition(":")
    if scheme != "tcp" or not host or not port.isdigit() or not 0 < int(port) < 65536:
        raise ValueError(f"destination invalide {text!r} : attendu tcp:HÔTE:PORT")
    return host, int(port)


def syslog_line(record: bytes, hostname: str, now: datetime) -> bytes:
    """Habille une ligne JSON d'un en-tête syslog (RFC 3164) « date hôte chergui: ».

    Le décodeur Wazuh ``chergui`` s'accroche au nom de programme (program_name).
    """
    stamp = f"{now:%b} {now.day:2d} {now:%H:%M:%S}"
    return f"{stamp} {hostname} chergui: ".encode() + record.rstrip(b"\n") + b"\n"


def lines_confirmed(sizes: list[int], acked: int) -> int:
    """Nombre de lignes entièrement acquittées, pour ``acked`` octets confirmés.

    >>> lines_confirmed([10, 10, 10], 25)
    2
    """
    count = 0
    for size in sizes:
        if acked < size:
            break
        acked -= size
        count += 1
    return count


def unacked_bytes(sock: socket.socket) -> int:
    """Octets envoyés mais pas encore acquittés par le destinataire (Linux)."""
    raw = fcntl.ioctl(sock.fileno(), termios.TIOCOUTQ, struct.pack("i", 0))
    return struct.unpack("i", raw)[0]


def notice(dropped: int, now: datetime) -> bytes:
    """Avis de perte au format des alertes : CHG-000, santé du capteur."""
    record = {
        "timestamp": now.isoformat(timespec="milliseconds"),
        "sensor": "chergui",
        "format_version": 1,
        "rule": {"id": "CHG-000", "name": "sensor_health", "level": 10, "category": "health"},
        "description": (
            f"Relais : {dropped} alerte(s) abandonnée(s), retard trop grand ou ligne trop longue"
        ),
        "sysid": 0,
        "compid": 0,
        "evidence": {"event": "backlog_dropped", "dropped": dropped},
    }
    return json.dumps(record, ensure_ascii=False).encode() + b"\n"


class Forwarder:
    """Transmet les lignes du fichier d'alertes au SIEM, dans l'ordre, sans doublon."""

    def __init__(
        self,
        source: Path,
        target: tuple[str, int],
        state_path: Path,
        hostname: str = "capteur",
        max_backlog_bytes: int = DEFAULT_MAX_BACKLOG_BYTES,
        from_start: bool = False,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        log: TextIO = sys.stderr,
    ) -> None:
        """Reprend l'état enregistré, ou commence à la fin du fichier.

        Au premier démarrage, seule la suite est transmise (comme ``tail -F``),
        sauf ``from_start``.
        """
        if max_backlog_bytes <= 0:
            raise ValueError("max_backlog_bytes : valeur > 0 attendue")
        self.source = source
        self.target = target
        self.state_path = state_path
        self.hostname = hostname
        self.max_backlog_bytes = max_backlog_bytes
        self.clock = clock
        self.log = log
        self.sent = 0  # lignes confirmées depuis le démarrage
        self._sock: socket.socket | None = None
        self._wire = None
        self._pending_notice = 0
        state = State.load(state_path)
        if state is None:
            state = State()
            if not from_start:
                try:
                    stat = source.stat()
                    state = State(stat.st_ino, stat.st_size)
                except FileNotFoundError:
                    pass
            state.save(state_path)
        self.state = state

    # --- lecture du stockage ---------------------------------------------------

    def _pending(self) -> list[bytes]:
        """Lignes complètes pas encore confirmées (au plus ``BATCH_BYTES``)."""
        try:
            handle = self.source.open("rb")
        except FileNotFoundError:
            return []
        with handle:
            stat = os.fstat(handle.fileno())
            if self.state.inode != stat.st_ino or stat.st_size < self.state.offset:
                # Fichier remplacé ou tronqué (rotation) : on repart de son début.
                print("chergui forward : fichier d'alertes remplacé, relecture", file=self.log)
                self.state = State(stat.st_ino, 0, self.state.dropped)
                self.state.save(self.state_path)
            self._enforce_max_backlog(handle, stat.st_size)
            handle.seek(self.state.offset)
            lines: list[bytes] = []
            total = 0
            while total < BATCH_BYTES:
                line = handle.readline(MAX_LINE_BYTES + 1)
                if line.endswith(b"\n"):
                    lines.append(line)
                    total += len(line)
                    continue
                if len(line) > MAX_LINE_BYTES and not lines and self._drop_oversized(handle):
                    handle.seek(self.state.offset)  # ligne abandonnée : on lit la suite
                    continue
                break  # fin du fichier, ligne en cours d'écriture, ou trop longue plus loin
        return lines

    def _drop_oversized(self, handle) -> bool:
        """Abandonne la ligne trop longue en tête du retard (jusqu'à sa fin).

        Renvoie ``False`` si sa fin n'est pas encore écrite : on attendra.
        """
        handle.seek(self.state.offset)
        pos = self.state.offset
        while chunk := handle.read(CHUNK_BYTES):
            end = chunk.find(b"\n")
            if end >= 0:
                self._drop(pos + end + 1 - self.state.offset, 1, "ligne trop longue")
                return True
            pos += len(chunk)
        return False

    def _drop(self, size: int, count: int, why: str) -> None:
        """Avance la position de ``size`` octets (``count`` lignes abandonnées), le signale."""
        self.state.offset += size
        self.state.dropped += count
        self._pending_notice += count
        self.state.save(self.state_path)
        print(f"chergui forward : {count} alerte(s) abandonnée(s) ({why})", file=self.log)

    def _enforce_max_backlog(self, handle, size: int) -> None:
        """Abandonne les lignes les plus anciennes si le retard dépasse la taille maximale."""
        if size - self.state.offset <= self.max_backlog_bytes:
            return
        keep_from = size - self.max_backlog_bytes
        handle.seek(self.state.offset)
        pos, cut, dropped = self.state.offset, self.state.offset, 0
        while pos < keep_from:  # par morceaux : mémoire bornée
            chunk = handle.read(min(CHUNK_BYTES, keep_from - pos))
            if not chunk:
                break
            newlines = chunk.count(b"\n")
            if newlines:
                dropped += newlines
                cut = pos + chunk.rfind(b"\n") + 1  # au début d'une ligne
            pos += len(chunk)
        if dropped:
            self._drop(cut - self.state.offset, dropped, "taille maximale")

    # --- liaison avec le SIEM --------------------------------------------------

    def _connect(self) -> None:
        sock = socket.create_connection(self.target, timeout=ACK_TIMEOUT_S)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        self._sock, self._wire = sock, sock.makefile("wb")
        print(f"chergui forward : connecté à {self.target[0]}:{self.target[1]}", file=self.log)

    def _disconnect(self, abort: bool = False) -> None:
        """Ferme la connexion ; ``abort`` : brutalement (RST), file d'envoi effacée.

        Indispensable quand des octets ne sont pas acquittés : après un ``close()``
        ordinaire, le noyau continuerait de les retransmettre sur l'ancienne
        connexion, et au retour du réseau cette copie arriverait en plus du renvoi
        (doublon constaté dans le labo, scénario 9).
        """
        if abort and self._sock is not None:
            try:
                self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            except OSError:
                pass
        for closable in (self._wire, self._sock):
            try:
                if closable is not None:
                    closable.close()
            except OSError:
                pass
        self._sock = self._wire = None

    def _deliver(self, payloads: list[bytes]) -> int:
        """Envoie ``payloads`` et attend leur acquittement TCP.

        Renvoie le nombre de lignes confirmées : toutes, ou celles acquittées avant l'échec.
        """
        if self._sock is None:
            self._connect()
        sizes = [len(p) for p in payloads]
        try:
            for payload in payloads:
                self._wire.write(payload)
            self._wire.flush()
        except OSError:
            self._disconnect(abort=True)
            return 0  # rien n'est sûr : tout repartira
        deadline = time.monotonic() + ACK_TIMEOUT_S
        while (left := unacked_bytes(self._sock)) > 0:
            if time.monotonic() >= deadline:
                done = lines_confirmed(sizes, sum(sizes) - left)
                self._disconnect(abort=True)
                return done
            time.sleep(0.02)
        return len(payloads)

    # --- boucle ------------------------------------------------------------------

    def step(self) -> int:
        """Un tour : transmet ce qui attend ; renvoie le nombre de lignes confirmées.

        Lève ``OSError`` si le SIEM est injoignable (l'appelant réessaie plus tard).
        """
        lines = self._pending()
        now = self.clock()
        payloads = [syslog_line(line, self.hostname, now) for line in lines]
        if self._pending_notice:
            payloads.insert(0, syslog_line(notice(self._pending_notice, now), self.hostname, now))
        if not payloads:
            return 0
        done = self._deliver(payloads)
        if self._pending_notice and done:
            self._pending_notice = 0
            done -= 1
        if done:
            self.state.offset += sum(len(line) for line in lines[:done])
            self.state.save(self.state_path)
            self.sent += done
        if done < len(lines):
            raise ConnectionError("acquittement incomplet du SIEM")
        return done

    def run(self, stop: Callable[[], bool] = lambda: False) -> None:
        """Transmet en continu ; après un échec, réessaie avec un délai croissant (≤ 30 s)."""
        backoff = 1.0
        while not stop():
            try:
                done = self.step()
                backoff = 1.0
            except OSError as error:
                self._disconnect(abort=True)
                print(
                    f"chergui forward : SIEM injoignable ({error}), "
                    f"nouvel essai dans {backoff:g} s",
                    file=self.log,
                )
                time.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue
            if not done:
                time.sleep(POLL_S)
        self._disconnect()

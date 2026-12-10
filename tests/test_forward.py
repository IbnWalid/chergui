"""Tests du relais vers le SIEM (chergui forward) : ordre, reprise, coupure, taille maximale.

Un faux SIEM écoute en TCP sur 127.0.0.1 (port choisi par le système) et garde les
lignes reçues. Aucun trafic MAVLink ici : le relais ne transmet que du texte.
"""

import io
import json
import socket
import threading
import time
from datetime import UTC, datetime

import pytest

from chergui.forward import (
    Forwarder,
    State,
    lines_confirmed,
    parse_target,
    syslog_line,
)

NOW = datetime(2026, 12, 10, 9, 5, 7, tzinfo=UTC)


class FakeSiem:
    """Serveur syslog TCP minimal : accepte les connexions et garde chaque ligne."""

    def __init__(self, port: int = 0) -> None:
        self.lines: list[bytes] = []
        self._server = socket.create_server(("127.0.0.1", port))
        self.port = self._server.getsockname()[1]
        self._stop = False
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self._server.settimeout(0.1)
        while not self._stop:
            try:
                conn, _ = self._server.accept()
            except TimeoutError:
                continue
            threading.Thread(target=self._read, args=(conn,), daemon=True).start()

    def _read(self, conn: socket.socket) -> None:
        with conn, conn.makefile("rb") as stream:
            try:
                for line in stream:
                    self.lines.append(line)
            except ConnectionResetError:
                pass  # fermeture brutale par le relais (RST) : attendue

    def records(self) -> list[dict]:
        return [json.loads(line.split(b" chergui: ", 1)[1]) for line in self.lines]

    def close(self) -> None:
        self._stop = True
        self._thread.join()
        self._server.close()


@pytest.fixture
def siem():
    server = FakeSiem()
    yield server
    server.close()


def alert(n: int) -> bytes:
    return json.dumps({"rule": {"id": "CHG-001"}, "n": n}).encode() + b"\n"


def make(tmp_path, port, **kwargs) -> Forwarder:
    kwargs.setdefault("from_start", True)
    return Forwarder(
        tmp_path / "alerts.json",
        ("127.0.0.1", port),
        tmp_path / "state.json",
        clock=lambda: NOW,
        log=io.StringIO(),
        **kwargs,
    )


def wait_for(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "délai dépassé"
        time.sleep(0.01)


def test_lines_are_forwarded_in_order_with_a_syslog_header(tmp_path, siem):
    (tmp_path / "alerts.json").write_bytes(b"".join(alert(i) for i in range(5)))
    forwarder = make(tmp_path, siem.port)
    assert forwarder.step() == 5
    wait_for(lambda: len(siem.lines) == 5)
    assert [r["n"] for r in siem.records()] == [0, 1, 2, 3, 4]
    assert siem.lines[0].startswith(b"Dec 10 09:05:07 capteur chergui: {")


def test_state_survives_a_restart_without_duplicates(tmp_path, siem):
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0) + alert(1))
    make(tmp_path, siem.port).step()
    with path.open("ab") as handle:
        handle.write(alert(2))
    make(tmp_path, siem.port).step()  # nouveau processus, même état
    wait_for(lambda: len(siem.lines) == 3)
    assert [r["n"] for r in siem.records()] == [0, 1, 2]


def test_unreachable_siem_keeps_alerts_then_delivers_them_in_order(tmp_path):
    """Coupure : le SIEM est injoignable, les alertes s'accumulent sur disque ;
    au retour, toutes arrivent, dans l'ordre, une seule fois."""
    probe = socket.create_server(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()  # port libre, plus personne n'écoute
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0))
    forwarder = make(tmp_path, port)
    with pytest.raises(OSError):
        forwarder.step()
    with path.open("ab") as handle:
        handle.write(alert(1) + alert(2))
    with pytest.raises(OSError):
        forwarder.step()
    assert State.load(tmp_path / "state.json").offset == 0
    server = FakeSiem(port)
    try:
        assert forwarder.step() == 3
        wait_for(lambda: len(server.lines) == 3)
        assert [r["n"] for r in server.records()] == [0, 1, 2]
        assert forwarder.step() == 0
    finally:
        server.close()


def test_run_loop_retries_until_the_siem_comes_back(tmp_path):
    probe = socket.create_server(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    (tmp_path / "alerts.json").write_bytes(alert(0) + alert(1))
    forwarder = make(tmp_path, port)
    stop = threading.Event()
    thread = threading.Thread(target=forwarder.run, args=(stop.is_set,), daemon=True)
    thread.start()
    time.sleep(0.3)  # premier essai en échec
    server = FakeSiem(port)
    try:
        wait_for(lambda: len(server.lines) == 2, timeout=10)
    finally:
        stop.set()
        thread.join(timeout=5)
        server.close()
    assert "injoignable" in forwarder.log.getvalue()


def test_partial_line_waits_for_its_end(tmp_path, siem):
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0) + b'{"rule": {"id": "CHG')
    forwarder = make(tmp_path, siem.port)
    assert forwarder.step() == 1
    with path.open("ab") as handle:
        handle.write(b'-002"}, "n": 1}\n')
    assert forwarder.step() == 1
    wait_for(lambda: len(siem.lines) == 2)
    assert siem.records()[1]["rule"]["id"] == "CHG-002"


def test_first_start_skips_history_unless_from_start(tmp_path, siem):
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0) + alert(1))
    forwarder = make(tmp_path, siem.port, from_start=False)
    assert forwarder.step() == 0
    with path.open("ab") as handle:
        handle.write(alert(2))
    assert forwarder.step() == 1
    wait_for(lambda: len(siem.lines) == 1)
    assert siem.records()[0]["n"] == 2


def test_max_backlog_drops_oldest_and_reports_it(tmp_path, siem):
    path = tmp_path / "alerts.json"
    path.write_bytes(b"".join(alert(i) for i in range(10)))
    size = len(alert(0))
    forwarder = make(tmp_path, siem.port, max_backlog_bytes=3 * size)
    assert forwarder.step() == 3
    wait_for(lambda: len(siem.lines) == 4)
    first, *rest = siem.records()
    assert first["rule"]["id"] == "CHG-000"
    assert first["evidence"] == {"event": "backlog_dropped", "dropped": 7}
    assert [r["n"] for r in rest] == [7, 8, 9]
    assert State.load(tmp_path / "state.json").dropped == 7


def test_truncated_file_is_read_from_its_start(tmp_path, siem):
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0) + alert(1))
    forwarder = make(tmp_path, siem.port)
    forwarder.step()
    path.write_bytes(alert(2))  # tronqué puis réécrit (copytruncate)
    assert forwarder.step() == 1
    wait_for(lambda: len(siem.lines) == 3)


def test_rotated_file_is_read_from_its_start(tmp_path, siem):
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0))
    forwarder = make(tmp_path, siem.port)
    forwarder.step()
    path.rename(tmp_path / "alerts.json.1")  # rotation : l'ancien fichier est renommé
    path.write_bytes(alert(1))  # nouveau fichier, nouvel inode
    assert forwarder.step() == 1
    wait_for(lambda: len(siem.lines) == 2)
    assert [r["n"] for r in siem.records()] == [0, 1]


def test_lines_confirmed_counts_only_fully_acknowledged_lines():
    assert lines_confirmed([10, 10, 10], 30) == 3
    assert lines_confirmed([10, 10, 10], 29) == 2
    assert lines_confirmed([10, 10, 10], 0) == 0


def test_parse_target_and_options():
    assert parse_target("tcp:wazuh.manager:514") == ("wazuh.manager", 514)
    for bad in ("udp:h:514", "tcp:h", "tcp::514", "tcp:h:0", "tcp:h:x"):
        with pytest.raises(ValueError):
            parse_target(bad)
    with pytest.raises(ValueError):
        Forwarder(None, ("h", 1), None, max_backlog_bytes=0)


def test_syslog_line_pads_single_digit_days():
    line = syslog_line(b'{"a": 1}\n', "capteur", datetime(2026, 12, 9, 21, 0, 0, tzinfo=UTC))
    assert line == b'Dec  9 21:00:00 capteur chergui: {"a": 1}\n'


def test_abandoned_connection_is_reset_so_no_orphan_copy_arrives(tmp_path, siem, monkeypatch):
    """Sans acquittement, le relais abandonne la connexion et renverra la ligne. Un
    close() ordinaire laisserait le noyau retransmettre les octets en attente sur
    l'ancienne connexion : au retour du réseau, cette copie orpheline arriverait en
    plus du renvoi (doublon constaté dans le labo). Fermeture brutale : SO_LINGER 0."""
    import struct

    import chergui.forward as forward

    lingers = []
    real_close = socket.socket.close

    def spy_close(sock):
        if sock.fileno() != -1 and sock.type == socket.SOCK_STREAM:
            lingers.append(
                struct.unpack("ii", sock.getsockopt(socket.SOL_SOCKET, socket.SO_LINGER, 8))
            )
        real_close(sock)

    monkeypatch.setattr(forward, "ACK_TIMEOUT_S", 0.2)
    monkeypatch.setattr(forward, "unacked_bytes", lambda sock: 1)  # jamais acquitté
    monkeypatch.setattr(socket.socket, "close", spy_close)
    (tmp_path / "alerts.json").write_bytes(alert(0))
    forwarder = make(tmp_path, siem.port)
    with pytest.raises(OSError):
        forwarder.step()
    assert (1, 0) in lingers
    assert State.load(tmp_path / "state.json").offset == 0


def test_max_backlog_is_enforced_without_reading_it_all_at_once(tmp_path, siem, monkeypatch):
    """Retard énorme (coupure longue + rafale) : l'abandon se fait par morceaux,
    sans charger en mémoire toute la partie abandonnée (conteneur limité à 128 Mio)."""
    import chergui.forward as forward

    path = tmp_path / "alerts.json"
    path.write_bytes(b"".join(alert(i) for i in range(2000)))
    size = len(alert(0))
    reads = []
    real_open = forward.Path.open

    def spy_open(self, *args, **kwargs):
        handle = real_open(self, *args, **kwargs)
        if self == path:
            real_read = handle.read
            handle.read = lambda n=-1: reads.append(n) or real_read(n)
        return handle

    monkeypatch.setattr(forward, "CHUNK_BYTES", 4096)
    monkeypatch.setattr(forward.Path, "open", spy_open)
    forwarder = make(tmp_path, siem.port, max_backlog_bytes=5 * size)
    forwarder.step()
    assert State.load(tmp_path / "state.json").dropped == 1995
    assert max(n for n in reads if n is not None) <= max(4096, forward.BATCH_BYTES)
    wait_for(lambda: len(siem.lines) == 6)
    assert [r["n"] for r in siem.records()[1:]] == [1995, 1996, 1997, 1998, 1999]


def test_oversized_line_is_dropped_and_reported_not_fatal(tmp_path, siem, monkeypatch):
    """Une ligne plus longue que la taille maximale d'une ligne ne doit pas arrêter le
    relais pour toujours : elle est abandonnée, comptée et signalée, la suite passe."""
    import chergui.forward as forward

    monkeypatch.setattr(forward, "MAX_LINE_BYTES", 1024)
    path = tmp_path / "alerts.json"
    path.write_bytes(alert(0) + b"x" * 5000 + b"\n" + alert(2))
    forwarder = make(tmp_path, siem.port)
    for _ in range(3):
        forwarder.step()
    wait_for(lambda: len(siem.lines) == 3)
    records = siem.records()
    assert [r.get("n") for r in records if "n" in r] == [0, 2]
    assert any(r["rule"]["id"] == "CHG-000" for r in records)
    assert State.load(tmp_path / "state.json").dropped == 1

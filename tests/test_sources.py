"""Tests des sources : analyse de ``--source`` et lecture fichier / UDP."""

import socket
import threading

import pytest
from conftest import make_heartbeat

from chergui.sources import SourceSpec, iter_chunks, parse_source


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("udp:0.0.0.0:14560", SourceSpec("udp", "0.0.0.0", 14560)),  # noqa: S104 (simple chaîne analysée)
        ("tcp:127.0.0.1:5760", SourceSpec("tcp", "127.0.0.1", 5760)),
        ("tcp:routeur.lab:5760", SourceSpec("tcp", "routeur.lab", 5760)),
        ("file:captures/vol.bin", SourceSpec("file", "captures/vol.bin")),
        ("file:/data/a:b.bin", SourceSpec("file", "/data/a:b.bin")),
    ],
)
def test_parse_source_valid(text, expected):
    assert parse_source(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "udp",
        "udp:",
        "serial:/dev/ttyUSB0",
        "udp:14560",
        "tcp:hote:0",
        "tcp:hote:70000",
        "udp:hote:abc",
        "file:",
    ],
)
def test_parse_source_invalid(text):
    with pytest.raises(ValueError, match="source invalide"):
        parse_source(text)


def test_file_source_returns_all_bytes(tmp_path):
    data = make_heartbeat() * 5000  # plus grand qu'un bloc de lecture
    path = tmp_path / "capture.bin"
    path.write_bytes(data)
    assert b"".join(iter_chunks(parse_source(f"file:{path}"))) == data


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_udp_source_receives_datagrams():
    """Simule le routeur du labo : un datagramme local doit ressortir tel quel."""
    port = _free_udp_port()
    frame = make_heartbeat()
    received = []
    chunks = iter_chunks(parse_source(f"udp:127.0.0.1:{port}"))
    reader = threading.Thread(target=lambda: received.append(next(chunks)), daemon=True)
    reader.start()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as router:
        # On réémet tant que le capteur n'a pas encore ouvert sa socket.
        for _ in range(50):
            router.sendto(frame, ("127.0.0.1", port))
            reader.join(timeout=0.1)
            if received:
                break
    assert received == [frame]

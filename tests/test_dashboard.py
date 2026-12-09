"""Tests du tableau de bord : boucle locale seule, lecture seule, en-têtes, état affiché."""

import http.client
import json
import re
import threading
from datetime import timedelta
from importlib.resources import files
from pathlib import Path

import pytest
from conftest import FIXED_TIME

from chergui.alerts import Alert
from chergui.cli import main
from chergui.config import load_config
from chergui.dashboard.server import (
    CSP,
    DashboardServer,
    NotLoopbackError,
    allowed_hosts,
    parse_listen,
)
from chergui.dashboard.state import DashboardState
from chergui.decoder import FrameDecoder

REPO = Path(__file__).parent.parent
FLEET = load_config(REPO / "lab" / "fleet.yaml")
RECORDING = REPO / "tests/data/sitl_3drones_10s.bin"
STATIC = files("chergui.dashboard").joinpath("static")


def fed_state():
    """État alimenté par l'enregistrement du labo (3 drones), à l'heure FIXED_TIME."""
    state = DashboardState(FLEET)
    for message in FrameDecoder().feed(RECORDING.read_bytes()):
        state.observe(message, FIXED_TIME)
    return state


def alert(rule_id="CHG-004", level=10, sysid=1, category="detection", at=FIXED_TIME):
    return Alert(rule_id, "x", level, f"alerte {rule_id}", sysid, 1, at, category=category)


@pytest.fixture
def server():
    state = fed_state()
    srv = DashboardServer(("127.0.0.1", 0), state, lambda: FIXED_TIME, quiet=True)
    thread = threading.Thread(target=srv.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def request(srv, method, path, host=None):
    """Envoie une requête ; ``host`` (chaîne ou liste) remplace l'en-tête Host automatique."""
    connection = http.client.HTTPConnection(*srv.server_address[:2], timeout=5)
    connection.putrequest(method, path, skip_host=host is not None)
    for value in [host] if isinstance(host, str) else host or []:
        connection.putheader("Host", value)
    connection.endheaders()
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response, body


# --- Adresse d'écoute : boucle locale uniquement --------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("127.0.0.1:8765", ("127.0.0.1", 8765)),
        ("localhost:9000", ("127.0.0.1", 9000)),
        ("[::1]:8765", ("::1", 8765)),
        ("127.0.0.2:80", ("127.0.0.2", 80)),
    ],
)
def test_loopback_addresses_are_accepted(value, expected):
    assert parse_listen(value) == expected


@pytest.mark.parametrize("value", ["0.0.0.0:8765", "192.168.1.10:8765", "[::]:8765"])
def test_other_addresses_are_refused(value):
    with pytest.raises(NotLoopbackError, match="boucle locale"):
        parse_listen(value)


@pytest.mark.parametrize("value", ["exemple.org:80", "127.0.0.1", "127.0.0.1:0x10", ":80"])
def test_malformed_or_named_addresses_are_refused(value):
    with pytest.raises(ValueError):
        parse_listen(value)


def test_server_refuses_to_bind_outside_loopback():
    with pytest.raises(NotLoopbackError):
        # Le test vérifie justement le refus de cette adresse.
        DashboardServer(("0.0.0.0", 0), fed_state(), lambda: FIXED_TIME, quiet=True)  # noqa: S104


def test_cli_refuses_non_loopback(capsys):
    code = main(
        [
            "dashboard",
            "--source",
            f"file:{RECORDING}",
            "--config",
            str(REPO / "lab/fleet.yaml"),
            "--listen",
            "0.0.0.0:8765",
        ]
    )
    assert code == 2
    assert "boucle locale" in capsys.readouterr().err


# --- Routes et en-têtes ---------------------------------------------------------


@pytest.mark.parametrize("path", ["/", "/static/app.js", "/static/app.css", "/api/state"])
def test_routes_carry_security_headers(server, path):
    response, body = request(server, "GET", path)
    assert response.status == 200 and body
    assert response.getheader("Content-Security-Policy") == CSP
    assert "frame-ancestors 'none'" in CSP and "default-src 'none'" in CSP
    assert response.getheader("X-Content-Type-Options") == "nosniff"
    assert response.getheader("X-Frame-Options") == "DENY"
    assert response.getheader("Cache-Control") == "no-store"
    assert response.getheader("Server") == "chergui"  # ni version de Python, ni de Chergui


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS", "TRACE"])
def test_write_methods_are_refused(server, method):
    response, _ = request(server, method, "/api/state")
    assert response.status == 405
    assert response.getheader("Allow") == "GET, HEAD"
    assert response.getheader("Content-Security-Policy") == CSP


def test_head_has_no_body(server):
    response, body = request(server, "HEAD", "/api/state")
    assert response.status == 200 and body == b""


@pytest.mark.parametrize("path", ["/../../etc/passwd", "/static/../server.py", "/static/x.js"])
def test_only_listed_files_are_served(server, path):
    response, _ = request(server, "GET", path)
    assert response.status == 404
    assert response.getheader("Content-Security-Policy") == CSP


@pytest.mark.parametrize(
    "host",
    [
        "attaquant.example",
        "attaquant.example:{port}",
        "",
        "localhost",  # port obligatoire
        "127.0.0.1",
        "localhost:1",  # autre port
        "127.0.0.1:{port}0",
        "LOCALHOST:{port}",  # comparaison exacte
        "localhost.:{port}",
        "[::1]:{port}",  # écoute en IPv4 : pas de nom IPv6
        "127.0.0.2:{port}",
        "localhost:{port}@attaquant.example",
        "attaquant.example#localhost:{port}",
    ],
)
def test_foreign_host_header_is_refused(server, host):
    """Protection contre le « DNS rebinding » : seul ``127.0.0.1:PORT`` ou ``localhost:PORT``."""
    port = server.server_address[1]
    response, body = request(server, "GET", "/api/state", host=host.format(port=port))
    assert response.status == 421
    assert b"drone" not in body
    assert response.getheader("Content-Security-Policy") == CSP


def test_missing_or_duplicated_host_header_is_refused(server):
    port = server.server_address[1]
    assert request(server, "GET", "/api/state", host=[])[0].status == 421
    doubled = [f"localhost:{port}", "attaquant.example"]
    assert request(server, "GET", "/api/state", host=doubled)[0].status == 421


def test_head_with_foreign_host_is_refused(server):
    assert request(server, "HEAD", "/", host="attaquant.example")[0].status == 421


def test_allowed_hosts_follow_listen_family():
    assert allowed_hosts("127.0.0.1", 8765) == {"127.0.0.1:8765", "localhost:8765"}
    assert allowed_hosts("::1", 8765) == {"[::1]:8765", "localhost:8765"}


def test_local_host_names_are_accepted(server):
    port = server.server_address[1]
    for host in (f"localhost:{port}", f"127.0.0.1:{port}"):
        assert request(server, "GET", "/api/state", host=host)[0].status == 200


def test_state_json(server):
    server.state.add_alert(alert())
    _, body = request(server, "GET", "/api/state")
    state = json.loads(body)
    assert [d["name"] for d in state["drones"]] == ["drone1", "drone2", "drone3"]
    assert all(-90 <= d["lat"] <= 90 and not d["stale"] for d in state["drones"])
    assert [link["grade"] for link in state["links"]] == ["D", "D", "D"]
    assert state["alerts"][0]["rule"]["id"] == "CHG-004"
    assert state["fleet"]["status"] == "vigilance"
    assert "clé" in state["key_disclaimer"]


# --- Page : rien d'externe, aucun HTML construit depuis les données --------------


def test_page_loads_nothing_from_outside():
    for name in ("index.html", "app.css", "app.js"):
        text = STATIC.joinpath(name).read_text()
        urls = set(re.findall(r"https?://[^\s\"'`)]+", text))
        assert urls <= {"http://www.w3.org/2000/svg"}, (name, urls)  # espace de noms SVG


def test_page_has_no_inline_script_or_style():
    html = STATIC.joinpath("index.html").read_text()
    assert not re.search(r"<script(?![^>]*\bsrc=)", html)
    assert "<style" not in html and " style=" not in html and " on" not in html.lower()


def test_script_never_builds_html_from_data():
    """Les descriptions d'alertes viennent du trafic : jamais interprétées comme du HTML."""
    js = STATIC.joinpath("app.js").read_text()
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert forbidden not in js


# --- Indicateur de flotte ----------------------------------------------------------


def test_fleet_is_nominal_without_detections():
    state = fed_state()
    state.add_alert(alert("CHG-005", 4, category="posture"))  # posture : pas une détection
    fleet = state.snapshot(FIXED_TIME)["fleet"]
    assert (fleet["status"], fleet["drones_visible"], fleet["drones_declared"]) == ("nominal", 3, 3)


def test_fleet_alert_on_fleet_wide_gnss_alert():
    state = fed_state()
    state.add_alert(alert("CHG-008", 12, sysid=0))
    fleet = state.snapshot(FIXED_TIME)["fleet"]
    assert fleet["status"] == "alerte" and "CHG-008" in fleet["reason"]


def test_old_detections_and_silent_drones():
    state = fed_state()
    state.add_alert(alert())
    later = FIXED_TIME + timedelta(minutes=6)
    snapshot = state.snapshot(later)
    assert snapshot["fleet"]["status"] == "nominal"
    assert all(d["stale"] for d in snapshot["drones"])
    assert snapshot["fleet"]["drones_visible"] == 0
    assert len(snapshot["alerts"]) == 1  # l'historique affiché reste


def test_alert_marks_the_drone_on_the_map():
    state = fed_state()
    state.add_alert(alert(sysid=2))
    flags = {d["sysid"]: d["alerting"] for d in state.snapshot(FIXED_TIME)["drones"]}
    assert flags == {1: False, 2: True, 3: False}

"""Serveur HTTP du tableau de bord : lecture seule, boucle locale uniquement (ADR-0010).

Garanties, chacune testée (``tests/test_dashboard.py``) :

- écoute sur une adresse de boucle locale (127.0.0.1, ::1) : toute autre adresse
  est refusée avant l'ouverture de la socket ;
- en-tête ``Host`` vérifié : un seul, et exactement ``127.0.0.1:PORT`` ou
  ``localhost:PORT`` (``[::1]:PORT`` si l'écoute est en IPv6). Une page tierce qui
  ferait pointer un nom de domaine vers 127.0.0.1 (« DNS rebinding ») reçoit 421 ;
- ``http.server`` n'est pas prévu pour la production (pas de limite de débit, pas
  de TLS, pas d'authentification) : c'est pourquoi l'usage est strictement local ;
- uniquement ``GET`` et ``HEAD`` ; toute autre méthode reçoit 405. Aucune route
  n'écrit quoi que ce soit, ni n'émet vers un drone ;
- liste fermée de fichiers servis (pas de chemin construit depuis l'URL) ;
- en-têtes de sécurité sur **toutes** les réponses, erreurs comprises : CSP
  stricte (aucune ressource externe, aucun script en ligne), ``frame-ancestors
  'none'``, ``X-Content-Type-Options: nosniff``, ``Referrer-Policy: no-referrer``.

La seule écriture réseau du paquet ``chergui`` est ici : la réponse HTTP au
navigateur local (exception nommée dans ``tests/test_charte.py``). Rien n'est
jamais écrit sur la source MAVLink.
"""

import ipaddress
import json
import socket
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files

from chergui.dashboard.state import DashboardState

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
}
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/static/app.css": ("app.css", "text/css; charset=utf-8"),
}


class NotLoopbackError(ValueError):
    """Adresse d'écoute refusée : le tableau de bord ne sort pas de la machine."""


def parse_listen(value: str) -> tuple[str, int]:
    """Analyse ``HÔTE:PORT`` et vérifie que l'hôte est une adresse de boucle locale."""
    host, _, port_text = value.rpartition(":")
    host = host.strip("[]")
    if not host or not port_text.isdigit() or not 0 < int(port_text) < 65536:
        raise ValueError(f"adresse d'écoute invalide : {value!r} (attendu HÔTE:PORT)")
    return loopback_host(host), int(port_text)


def loopback_host(host: str) -> str:
    """Renvoie l'adresse IP de ``host`` s'il désigne la boucle locale, sinon lève une erreur."""
    if host == "localhost":
        host = "127.0.0.1"
    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise NotLoopbackError(f"adresse IP attendue, pas {host!r}") from error
    if not address.is_loopback:
        raise NotLoopbackError(
            f"{host} n'est pas une adresse de boucle locale : le tableau de bord "
            "n'écoute que sur 127.0.0.1 ou ::1 (pour un accès distant, tunnel SSH)"
        )
    return host


class DashboardServer(ThreadingHTTPServer):
    """Serveur HTTP multi-fils lié à une adresse de boucle locale."""

    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        state: DashboardState,
        clock: Callable[[], datetime],
        quiet: bool = False,
    ) -> None:
        """Vérifie l'adresse, puis ouvre la socket d'écoute."""
        host, port = loopback_host(address[0]), address[1]  # port 0 : choisi par le système
        if ":" in host:
            self.address_family = socket.AF_INET6
        self.state = state
        self.clock = clock
        self.quiet = quiet
        super().__init__((host, port), DashboardHandler)
        self.allowed_hosts = allowed_hosts(self.server_address[0], self.server_address[1])


def allowed_hosts(listen_host: str, port: int) -> frozenset[str]:
    """Valeurs exactes de l'en-tête ``Host`` acceptées (protection contre le DNS rebinding).

    Le port est obligatoire et doit être celui de l'écoute ; la comparaison est
    exacte (pas de majuscules, pas de point final, pas de nom sans port) : un
    navigateur légitime envoie toujours ``hôte:port`` tel qu'il a été tapé.
    """
    names = ["localhost", "[::1]" if ":" in listen_host else "127.0.0.1"]
    return frozenset(f"{name}:{port}" for name in names)


class DashboardHandler(BaseHTTPRequestHandler):
    """Répond aux requêtes ``GET``/``HEAD`` ; refuse tout le reste."""

    server: DashboardServer

    def version_string(self) -> str:
        """En-tête ``Server`` sans version de Python ni de Chergui (rien à cibler)."""
        return "chergui"

    def do_GET(self) -> None:  # noqa: N802 (nom imposé par http.server)
        """Sert la page, ses fichiers statiques ou l'état en JSON."""
        self._serve(include_body=True)

    def do_HEAD(self) -> None:  # noqa: N802
        """Comme GET, sans le corps."""
        self._serve(include_body=False)

    def _refuse_method(self) -> None:
        self._respond(
            405,
            b"methode refusee : tableau de bord en lecture seule\n",
            "text/plain; charset=utf-8",
            extra={"Allow": "GET, HEAD"},
        )

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_TRACE = do_CONNECT = _refuse_method

    def send_error(self, code, message=None, explain=None) -> None:
        """Erreurs de protocole de http.server, avec les mêmes en-têtes de sécurité."""
        text = f"{code} {message or ''}\n".encode("ascii", "replace")
        self._respond(code, text, "text/plain; charset=utf-8")

    def log_message(self, format, *args) -> None:  # noqa: A002 (signature héritée)
        """Journal d'accès sur stderr, sauf en mode silencieux (tests)."""
        if not self.server.quiet:
            super().log_message(format, *args)

    def _serve(self, include_body: bool) -> None:
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or hosts[0] not in self.server.allowed_hosts:
            self._respond(421, b"hote refuse\n", "text/plain; charset=utf-8", include_body)
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            snapshot = self.server.state.snapshot(self.server.clock())
            body = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
            self._respond(200, body, "application/json; charset=utf-8", include_body)
            return
        if path not in STATIC:
            self._respond(404, b"introuvable\n", "text/plain; charset=utf-8", include_body)
            return
        name, content_type = STATIC[path]
        body = files("chergui.dashboard").joinpath("static", name).read_bytes()
        self._respond(200, body, content_type, include_body)

    def _respond(
        self,
        code: int,
        body: bytes,
        content_type: str,
        include_body: bool = True,
        extra: dict[str, str] | None = None,
    ) -> None:
        self.send_response(code)
        for name, value in {**SECURITY_HEADERS, **(extra or {})}.items():
            self.send_header(name, value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if include_body:
            self.wfile.write(body)

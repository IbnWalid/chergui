"""Charte défensive vérifiée par analyse du code source (TM-005).

Le capteur (src/chergui) ne doit contenir aucun chemin d'émission : ni appel
d'envoi sur une socket, ni méthode MAVLink d'émission, ni objet pymavlink
capable d'écrire. L'analyse se fait sur l'arbre syntaxique (AST), plus précise
qu'une recherche de texte : un commentaire ou une chaîne ne déclenche rien,
un appel réel ne peut pas se cacher derrière une mise en forme inhabituelle.
"""

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).parent.parent / "src" / "chergui"
SOURCE_FILES = sorted(SRC.rglob("*.py"))

FORBIDDEN_METHODS = {
    "send",
    "sendto",
    "sendall",
    "sendmsg",
    "sendfile",
    "set_mode",
    "mavlink_connection",
}
FORBIDDEN_PREFIXES = ("arducopter_",)
# Seules écritures permises : la sortie des enregistrements et alertes (flux texte).
ALLOWED_WRITE_TARGETS = {"out", "stream", "handle"}
# Unique exception, nommée : la réponse HTTP du tableau de bord au navigateur local
# (socket liée à 127.0.0.1, voir ADR-0010). Ce module n'a aucun accès à la source
# MAVLink (test_dashboard_server_has_no_mavlink_path ci-dessous).
# Seconde exception, nommée : le relais vers le SIEM (forward.py, ADR-0012), qui ne
# transmet que les lignes du fichier d'alertes ; il n'a aucun accès à MAVLink
# (test_forwarder_has_no_mavlink_path ci-dessous).
ALLOWED_ATTRIBUTE_WRITES = {("server.py", "self.wfile"), ("forward.py", "self._wire")}


def _calls(path: Path):
    tree = ast.parse(path.read_text(), filename=str(path))
    return [node for node in ast.walk(tree) if isinstance(node, ast.Call)]


def _attr_name(call: ast.Call) -> str | None:
    return call.func.attr if isinstance(call.func, ast.Attribute) else None


def test_source_files_found():
    assert SOURCE_FILES, "aucun fichier source trouvé : chemin du test à corriger"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda p: p.name)
def test_no_emission_call(path):
    offenders = []
    for call in _calls(path):
        name = _attr_name(call)
        if name is None:
            continue
        if (
            name in FORBIDDEN_METHODS
            or name.endswith("_send")
            or name.startswith(FORBIDDEN_PREFIXES)
        ):
            offenders.append(f"{path.name}:{call.lineno} {name}()")
    assert not offenders, f"Charte violée, appels d'émission : {offenders}"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda p: p.name)
def test_writes_only_to_output_streams(path):
    offenders = []
    for call in _calls(path):
        if _attr_name(call) != "write":
            continue
        target = call.func.value
        if isinstance(target, ast.Name) and target.id in ALLOWED_WRITE_TARGETS:
            continue
        if (path.name, ast.unparse(target)) in ALLOWED_ATTRIBUTE_WRITES:
            continue
        offenders.append(f"{path.name}:{call.lineno}")
    assert not offenders, f"write() hors des flux de sortie autorisés : {offenders}"


@pytest.mark.parametrize("path", SOURCE_FILES, ids=lambda p: p.name)
def test_pymavlink_parser_has_no_output(path):
    """Tout objet ``MAVLink(...)`` doit être créé avec ``file=None``."""
    for call in _calls(path):
        if _attr_name(call) != "MAVLink":
            continue
        file_kw = [kw for kw in call.keywords if kw.arg == "file"]
        assert file_kw, f"{path.name}:{call.lineno} MAVLink() sans file=None explicite"
        value = file_kw[0].value
        assert isinstance(value, ast.Constant) and value.value is None, (
            f"{path.name}:{call.lineno} MAVLink() avec une sortie"
        )


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    return imported


def test_dashboard_server_has_no_mavlink_path():
    """Le serveur web n'importe ni les sources, ni pymavlink : il ne voit que l'état."""
    imported = _imports(SRC / "dashboard" / "server.py")
    assert not {m for m in imported if m.startswith(("chergui.sources", "pymavlink"))}


def test_forwarder_has_no_mavlink_path():
    """Le relais vers le SIEM n'importe rien de chergui ni pymavlink : que des lignes de texte."""
    imported = _imports(SRC / "forward.py")
    assert not {m for m in imported if m.startswith(("chergui", "pymavlink"))}

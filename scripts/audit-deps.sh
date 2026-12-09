#!/usr/bin/env bash
# Audite les dépendances verrouillées (uv.lock) contre les bases de vulnérabilités
# connues (PyPI / OSV) avec pip-audit. Lancé par pre-commit quand pyproject.toml
# ou uv.lock change, et en CI. Nécessite un accès réseau.
set -euo pipefail
cd "$(dirname "$0")/.."
requirements="$(mktemp)"
trap 'rm -f "$requirements"' EXIT
# Toutes les dépendances (exécution + dev), avec leurs empreintes, sans le projet lui-même.
uv export --frozen --all-groups --no-emit-project --format requirements-txt -o "$requirements" >/dev/null
uv run --frozen pip-audit --strict --require-hashes --disable-pip --progress-spinner off -r "$requirements"

#!/usr/bin/env bash
# Arrête le labo Chergui et supprime ses conteneurs et réseaux.
set -euo pipefail
cd "$(dirname "$0")"
docker compose down

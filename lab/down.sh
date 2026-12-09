#!/usr/bin/env bash
# Arrête le labo Chergui (y compris scénarios et Wazuh s'ils tournent) et supprime
# ses conteneurs et réseaux. Les volumes (alertes, données Wazuh) sont conservés :
# « docker compose -f lab/compose.yaml --profile '*' down -v » pour tout effacer.
set -euo pipefail
cd "$(dirname "$0")"
docker compose --profile '*' down

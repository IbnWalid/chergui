#!/usr/bin/env bash
# Scénario CHG-002 « identifiant dupliqué » : un 4e drone simulé démarre avec le
# sysid 2, déjà utilisé par drone2 (simple configuration SITL, service drone4).
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 1 : un 4e drone simulé reprend le sysid 2"
start=$(alert_count)
bounded "$MAX_WAIT_S" "${COMPOSE[@]}" --profile scenarios up -d drone4 >/dev/null 2>&1
trap 'bounded "$MAX_WAIT_S" "${COMPOSE[@]}" --profile scenarios rm -sf drone4 >/dev/null 2>&1' EXIT
conclude CHG-002 "$start" 60

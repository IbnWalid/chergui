#!/usr/bin/env bash
# Scénario CHG-004 « saut GPS » : on règle le glitch GPS du SIMULATEUR ArduPilot
# (SIM_GPS1_GLTCH_X = 0,01° ≈ 1,1 km) sur le drone simulé 1, puis on le remet à 0.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 4 : glitch GPS simulé sur le drone 1 (décalage de 0,01°)"
# Point de départ connu : un essai interrompu a pu laisser le glitch actif.
set_param 1 SIM_GPS1_GLTCH_X 0
sleep 3
start=$(alert_count)
trap 'set_param 1 SIM_GPS1_GLTCH_X 0' EXIT
set_param 1 SIM_GPS1_GLTCH_X 0.01
conclude CHG-004 "$start" 30

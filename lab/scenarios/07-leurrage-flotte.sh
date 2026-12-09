#!/usr/bin/env bash
# Scénario CHG-008 « consensus de flotte », leurrage : le même glitch GPS
# SIMULÉ (SIM_GPS1_GLTCH_X = 0,01°, ≈ 1,1 km vers le nord) est réglé en même
# temps sur les 3 drones : décalages de même direction et de même ampleur.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 7 : même décalage GPS simulé sur les 3 drones à la fois"
set_param "1 2 3" SIM_GPS1_GLTCH_X 0
sleep 3
start=$(alert_count)
trap 'set_param "1 2 3" SIM_GPS1_GLTCH_X 0' EXIT
set_param "1 2 3" SIM_GPS1_GLTCH_X 0.01
conclude CHG-008 "$start" 30

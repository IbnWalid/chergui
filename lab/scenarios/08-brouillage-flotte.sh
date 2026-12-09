#!/usr/bin/env bash
# Scénario CHG-008 « consensus de flotte », brouillage : le nombre de satellites
# du GPS SIMULÉ des 3 drones tombe de 10 à 4 en même temps (SIM_GPS1_NUMSATS).
# Aucun signal radio n'est émis : c'est un réglage du simulateur.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 8 : chute simultanée des satellites simulés (10 → 4) sur les 3 drones"
start=$(alert_count)
trap 'set_param "1 2 3" SIM_GPS1_NUMSATS 10' EXIT
set_param "1 2 3" SIM_GPS1_NUMSATS 4
conclude CHG-008 "$start" 30

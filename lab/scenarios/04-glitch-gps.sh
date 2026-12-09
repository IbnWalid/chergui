#!/usr/bin/env bash
# Scénario CHG-004 « saut GPS » : on règle le glitch GPS du SIMULATEUR ArduPilot
# (SIM_GPS1_GLTCH_X = 0,01° ≈ 1,1 km) sur le drone simulé 1, puis on le remet à 0.
# « param forceload » : MAVProxy envoie le paramètre sans télécharger toute la liste.
source "$(dirname "$0")/lib.sh"
set_glitch() {
    gcs "echo 'SIM_GPS1_GLTCH_X $1' > /tmp/glitch.parm && timeout 20 mavproxy.py --master=tcp:172.28.0.10:5760 --source-system=255 --target-system=1 --non-interactive --cmd='param forceload /tmp/glitch.parm'" || true
}
echo "▶ Scénario 4 : glitch GPS simulé sur le drone 1 (décalage de 0,01°)"
# Point de départ connu : un essai interrompu a pu laisser le glitch actif.
set_glitch 0
sleep 3
start=$(alert_count)
trap 'set_glitch 0' EXIT
set_glitch 0.01
conclude CHG-004 "$start" 30

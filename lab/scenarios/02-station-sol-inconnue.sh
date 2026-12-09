#!/usr/bin/env bash
# Scénario CHG-001 « émetteur inconnu » : une station sol MAVProxy se connecte au
# routeur avec le sysid 200, absent de la liste blanche (lab/fleet.yaml).
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 2 : une station sol au sysid 200 (hors liste blanche) se connecte"
start=$(alert_count)
gcs "timeout 15 mavproxy.py --master=tcp:172.28.0.10:5760 --source-system=200 --non-interactive" || true
conclude CHG-001 "$start" 20

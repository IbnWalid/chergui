#!/usr/bin/env bash
# Scénario CHG-003 « commande non signée » : la station sol officielle (sysid 255)
# demande un changement de mode au drone simulé 1, sans signature MAVLink2.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 3 : la station sol envoie une commande de changement de mode non signée"
start=$(alert_count)
gcs "timeout 15 mavproxy.py --master=tcp:172.28.0.10:5760 --source-system=255 --target-system=1 --non-interactive --cmd='mode GUIDED'" || true
conclude CHG-003 "$start" 20

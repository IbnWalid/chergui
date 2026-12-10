#!/usr/bin/env bash
# Lance le labo Chergui (3 drones SITL + routeur MAVLink) et vérifie qu'il tourne.
# La première exécution compile ArduPilot : comptez 10 à 20 minutes.
set -euo pipefail
cd "$(dirname "$0")"

docker compose up --build --detach
echo "Attente des HEARTBEAT des drones sysid 1, 2 et 3 (jusqu'à 60 s)…"
python3 check_heartbeats.py --sysids 1,2,3 --timeout 60
echo "Flux MAVLink agrégé disponible en lecture sur tcp:127.0.0.1:5760"
echo "Sortie JSON du capteur : docker compose -f lab/compose.yaml logs -f capteur"

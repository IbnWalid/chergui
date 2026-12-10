#!/usr/bin/env bash
# Scénario « coupure de la liaison d'alertes » (stockage et renvoi, ADR-0012) : le
# réseau entre le relais et Wazuh est coupé ; pendant la coupure, une station sol
# inconnue (sysid 201) se connecte et le capteur la signale (CHG-001), sur son disque.
# Le réseau rétabli, le relais doit transmettre l'alerte, une seule fois : le compte
# Wazuh de la période doit égaler celui du capteur. Sans Wazuh : scénario ignoré.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 9 : coupure du réseau relais → Wazuh pendant une détection"
relay=$("${COMPOSE[@]}" --profile wazuh ps -q --status running relais 2>/dev/null || true)
if [[ -z $relay ]]; then
    echo "  Wazuh et son relais ne tournent pas (./lab/wazuh/up.sh) : scénario ignoré"
    exit 0
fi
RELAY_IP=172.29.0.20   # adresse fixe du relais (lab/compose.yaml, allowed-ips de Wazuh)
network=$(docker inspect "$relay" --format '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}}{{"\n"}}{{end}}' | grep '_siem$')

since=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)
start=$(alert_count)
reconnect() {
    docker network inspect "$network" --format '{{range .Containers}}{{.IPv4Address}} {{end}}' \
        | grep -q "$RELAY_IP/" || bounded 30 docker network connect --ip "$RELAY_IP" "$network" "$relay"
}
trap reconnect EXIT
bounded 30 docker network disconnect "$network" "$relay"
echo "  Réseau relais → Wazuh coupé ; une station sol au sysid 201 se connecte au routeur"
gcs "timeout 15 mavproxy.py --master=tcp:172.28.0.10:5760 --source-system=201 --non-interactive" || true
conclude CHG-001 "$start" 20 || exit 1
echo "  Alerte écrite sur le disque du capteur pendant la coupure ; réseau rétabli"
reconnect
trap - EXIT
# Toutes les alertes du capteur depuis le début du scénario (hors signes de vie).
expected=$(alerts_since "$start" | grep -vc '"category": "health"' || true)
"$(dirname "$0")/../wazuh/check.sh" --since "$since" --expect "$expected"

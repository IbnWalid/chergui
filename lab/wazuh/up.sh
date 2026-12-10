#!/usr/bin/env bash
# Lance Wazuh (manager, indexeur, tableau de bord) à côté du labo, puis attend
# que le tableau de bord réponde. Le labo (./lab/up.sh) peut tourner avant ou après.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
COMPOSE=(docker compose -f "$HERE/../compose.yaml" --profile wazuh)
INDEXER_IMAGE=wazuh/wazuh-indexer:4.14.11

# OpenSearch (l'indexeur) refuse de démarrer si vm.max_map_count < 262144.
# On lit la valeur DANS la VM qui exécute les conteneurs (Docker Desktop : pas
# forcément la même que la distribution WSL) : voir lab/wazuh/README.md.
map_count=$(docker run --rm --entrypoint cat "$INDEXER_IMAGE" /proc/sys/vm/max_map_count)
if ((map_count < 262144)); then
    echo "vm.max_map_count = $map_count (< 262144) : l'indexeur ne démarrera pas." >&2
    echo "Corriger d'abord : voir lab/wazuh/README.md, section « vm.max_map_count »." >&2
    exit 1
fi

"$HERE/init.sh"
"${COMPOSE[@]}" up -d wazuh.indexer wazuh.manager wazuh.dashboard relais

echo "Attente du tableau de bord (1 à 3 minutes au premier lancement)…"
for _ in $(seq 1 90); do
    code=$(curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1:8443/app/login || true)
    if [[ $code == 200 ]]; then
        echo "Wazuh prêt : https://127.0.0.1:8443 (utilisateur admin)"
        echo "Mot de passe : grep INDEXER_PASSWORD lab/wazuh/secrets/wazuh.env"
        echo "Alertes Chergui : menu Threat Hunting (ou Discover), filtre rule.groups: chergui"
        exit 0
    fi
    sleep 5
done
echo "Le tableau de bord ne répond pas : ${COMPOSE[*]} logs wazuh.dashboard" >&2
exit 1

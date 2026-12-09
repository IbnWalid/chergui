#!/usr/bin/env bash
# Recharge les règles et le décodeur Chergui dans le gestionnaire Wazuh du labo.
# Un simple « docker restart » ne suffit pas : l'image ne recopie /wazuh-config-mount
# qu'au démarrage d'un conteneur NEUF (au redémarrage, son script d'initialisation
# échoue avant cette étape, faute de son dossier temporaire supprimé au premier
# démarrage). On recrée donc le conteneur ; volumes et secrets sont conservés.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose -f compose.yaml --profile wazuh up -d --force-recreate --no-deps wazuh.manager
echo "Attente du moteur d'analyse…"
for _ in $(seq 60); do
    # wazuh-control status sort en erreur dès qu'un service est arrêté (clusterd l'est
    # toujours sur un nœud seul) : on lit sa sortie sans tenir compte de son code.
    status=$(docker compose -f compose.yaml --profile wazuh exec -T wazuh.manager \
        /var/ossec/bin/wazuh-control status 2>/dev/null || true)
    if grep -q "wazuh-analysisd is running" <<< "$status"; then
        echo "Règles rechargées."
        exit 0
    fi
    sleep 2
done
echo "Le gestionnaire ne répond pas : docker compose -f lab/compose.yaml logs wazuh.manager" >&2
exit 1

#!/usr/bin/env bash
# Vérifie que les alertes Chergui sont arrivées dans l'indexeur Wazuh (donc
# visibles dans le tableau de bord). La requête part du conteneur manager, qui
# a déjà le mot de passe dans son environnement : rien de secret n'est affiché.
#
# Usage : check.sh [--since HORODATAGE]
#   --since 2026-12-09T22:00:00Z : ne compte que les alertes reçues par Wazuh à
#   partir de cet instant (ISO 8601, UTC). Sans option : tout l'historique.
# Affiche le total, puis la répartition par règle Chergui et par règle Wazuh.
# Code de sortie 1 si aucune alerte n'est trouvée.
set -euo pipefail
COMPOSE=(docker compose -f "$(dirname "$0")/../compose.yaml" --profile wazuh)
since=""
if [[ ${1:-} == --since ]]; then
    since=${2:?--since HORODATAGE (ex. 2026-12-09T22:00:00Z)}
    # Contrôle strict du format : la valeur est insérée dans la requête JSON.
    [[ $since =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$ ]] \
        || { echo "--since : format attendu AAAA-MM-JJTHH:MM:SSZ (UTC)" >&2; exit 2; }
fi
filters='{"term":{"rule.groups":"chergui"}}'
if [[ -n $since ]]; then
    filters+=",{\"range\":{\"timestamp\":{\"gte\":\"$since\"}}}"
fi
query="{\"query\":{\"bool\":{\"filter\":[$filters]}},\"aggs\":{\"chergui\":{\"terms\":{\"field\":\"data.rule.id\",\"size\":50}},\"wazuh\":{\"terms\":{\"field\":\"rule.id\",\"size\":50}}}}"
# shellcheck disable=SC2016  # $INDEXER_* sont développées DANS le conteneur
"${COMPOSE[@]}" exec -T -e QUERY="$query" wazuh.manager sh -c '
  curl -sf --cacert /etc/ssl/root-ca.pem -u "$INDEXER_USERNAME:$INDEXER_PASSWORD" \
    -H "Content-Type: application/json" \
    "https://wazuh.indexer:9200/wazuh-alerts-*/_search?size=0" -d "$QUERY"
' | SINCE="$since" python3 -c '
import json, os, sys
result = json.load(sys.stdin)
total = result["hits"]["total"]["value"]
since = os.environ["SINCE"]
scope = f"depuis {since}" if since else "depuis le début"
print(f"Alertes Chergui dans l'\''indexeur ({scope}) : {total}")
for name, label in (("chergui", "règle Chergui"), ("wazuh", "règle Wazuh")):
    buckets = sorted(result["aggregations"][name]["buckets"], key=lambda b: b["key"])
    if buckets:
        print(f"  par {label} : " + ", ".join(f"{b['\''key'\'']} {b['\''doc_count'\'']}" for b in buckets))
sys.exit(0 if total else 1)
'

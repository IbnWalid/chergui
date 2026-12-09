#!/usr/bin/env bash
# Vérifie que les alertes Chergui sont arrivées dans l'indexeur Wazuh (donc
# visibles dans le tableau de bord). La requête part du conteneur manager, qui
# a déjà le mot de passe dans son environnement : rien de secret n'est affiché.
set -euo pipefail
COMPOSE=(docker compose -f "$(dirname "$0")/../compose.yaml" --profile wazuh)
# shellcheck disable=SC2016  # $INDEXER_* sont développées DANS le conteneur
"${COMPOSE[@]}" exec -T wazuh.manager sh -c '
  curl -sf --cacert /etc/ssl/root-ca.pem -u "$INDEXER_USERNAME:$INDEXER_PASSWORD" \
    -H "Content-Type: application/json" \
    "https://wazuh.indexer:9200/wazuh-alerts-*/_search?size=0" \
    -d "{\"query\":{\"term\":{\"rule.groups\":\"chergui\"}},\"aggs\":{\"r\":{\"terms\":{\"field\":\"rule.id\"}}}}"
' | python3 -c '
import json, sys
result = json.load(sys.stdin)
total = result["hits"]["total"]["value"]
print(f"Alertes Chergui dans l'\''indexeur : {total}")
for bucket in result["aggregations"]["r"]["buckets"]:
    rule_id, count = bucket["key"], bucket["doc_count"]
    print(f"  règle Wazuh {rule_id} : {count}")
sys.exit(0 if total else 1)
'

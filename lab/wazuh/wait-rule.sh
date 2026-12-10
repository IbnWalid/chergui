#!/usr/bin/env bash
# Attend qu'une règle Wazuh apparaisse dans l'indexeur après un instant donné.
# Usage : wait-rule.sh RÈGLE DEPUIS [DÉLAI_S]
#   RÈGLE  identifiant Wazuh (ex. 100295, veille du signe de vie)
#   DEPUIS heure Wazuh (champ timestamp) en UTC, ex. 2026-12-10T13:00:00Z
#   DÉLAI_S attente maximale (180 par défaut)
# Affiche le nombre d'alertes trouvées et la description de la dernière.
# Code 0 si au moins une, 1 sinon. Comme check.sh, la requête part du conteneur
# manager, qui a déjà le mot de passe dans son environnement : rien n'est affiché.
set -euo pipefail
COMPOSE=(docker compose -f "$(dirname "$0")/../compose.yaml" --profile wazuh)
rule=${1:?RÈGLE (ex. 100295)}
since=${2:?DEPUIS (ex. 2026-12-10T13:00:00Z)}
limit=${3:-180}
[[ $rule =~ ^[0-9]+$ ]] || { echo "RÈGLE : nombre attendu" >&2; exit 2; }
[[ $since =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$ ]] \
    || { echo "DEPUIS : format AAAA-MM-JJTHH:MM:SSZ attendu" >&2; exit 2; }
[[ $limit =~ ^[0-9]+$ ]] || { echo "DÉLAI_S : nombre attendu" >&2; exit 2; }
query="{\"size\":1,\"sort\":[{\"timestamp\":\"desc\"}],\"query\":{\"bool\":{\"filter\":[{\"term\":{\"rule.id\":\"$rule\"}},{\"range\":{\"timestamp\":{\"gte\":\"$since\"}}}]}}}"
search() {
    # shellcheck disable=SC2016  # $INDEXER_* sont développées DANS le conteneur
    timeout 30 "${COMPOSE[@]}" exec -T -e QUERY="$query" wazuh.manager sh -c '
      curl -sf --max-time 20 --cacert /etc/ssl/root-ca.pem \
        -u "$INDEXER_USERNAME:$INDEXER_PASSWORD" -H "Content-Type: application/json" \
        "https://wazuh.indexer:9200/wazuh-alerts-*/_search" -d "$QUERY"' || true
}
deadline=$((SECONDS + limit))
while :; do
    found=$(search | python3 -c '
import json, sys
try:
    result = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
hits = result["hits"]
if hits["total"]["value"]:
    last = hits["hits"][0]["_source"]
    print(f"{hits['\''total'\'']['\''value'\'']} {last['\''timestamp'\'']} {last['\''rule'\'']['\''description'\'']}")
')
    if [[ -n $found ]]; then
        read -r count stamp description <<<"$found"
        echo "  Wazuh $rule : $count alerte(s), dernière à $stamp : $description"
        exit 0
    fi
    if ((SECONDS >= deadline)); then
        echo "  Wazuh $rule : aucune alerte depuis $since (attendu en $limit s)" >&2
        exit 1
    fi
    sleep 5
done

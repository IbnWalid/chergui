#!/usr/bin/env bash
# Vérifie que les alertes Chergui sont arrivées dans l'indexeur Wazuh (donc
# visibles dans le tableau de bord). La requête part du conteneur manager, qui
# a déjà le mot de passe dans son environnement : rien de secret n'est affiché.
#
# Usage : check.sh [--since HORODATAGE] [--expect N]
#   --since 2026-12-09T22:00:00Z : ne compte que les alertes ÉCRITES PAR LE CAPTEUR
#     à partir de cet instant (ISO 8601, UTC, millisecondes permises). Le filtre
#     porte sur l'horodatage du capteur (data.timestamp), pas sur l'heure de
#     traitement par Wazuh : le compte est ainsi comparable au fichier du capteur.
#     Sans option : tout l'historique.
#   --expect N : nombre d'alertes écrites par le capteur sur la même période ;
#     tout écart avec Wazuh est signalé et fait échouer le script.
# Le relais transmet, le manager analyse puis l'indexeur ingère : le compte monte
# quelques secondes après la dernière alerte. On attend donc qu'il se stabilise
# (deux lectures identiques à STEP_S d'intervalle et, avec --expect, au moins N ;
# MAX_WAIT_S au plus) avant
# d'afficher le total et la répartition par règle Chergui et par règle Wazuh.
# Code de sortie 1 si aucune alerte n'est trouvée ou si le compte diffère de N.
set -euo pipefail
COMPOSE=(docker compose -f "$(dirname "$0")/../compose.yaml" --profile wazuh)
STEP_S=5
MAX_WAIT_S=60
since=""
expect=""
while (($#)); do
    case $1 in
        --since) since=${2:?--since HORODATAGE (ex. 2026-12-09T22:00:00Z)}; shift 2 ;;
        --expect) expect=${2:?--expect N}; shift 2 ;;
        *) echo "option inconnue : $1 (voir l'en-tête du script)" >&2; exit 2 ;;
    esac
done
# Contrôle strict des formats : les valeurs entrent dans une requête JSON.
if [[ -n $since && ! $since =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z$ ]]; then
    echo "--since : format attendu AAAA-MM-JJTHH:MM:SSZ (UTC)" >&2
    exit 2
fi
if [[ -n $expect && ! $expect =~ ^[0-9]+$ ]]; then
    echo "--expect : nombre entier attendu" >&2
    exit 2
fi

filters='{"term":{"rule.groups":"chergui"}}'
if [[ -n $since ]]; then
    filters+=",{\"range\":{\"data.timestamp\":{\"gte\":\"$since\"}}}"
fi
# Hors santé du capteur (signes de vie, veille) : ce ne sont pas des alertes du bilan.
query="{\"query\":{\"bool\":{\"filter\":[$filters],\"must_not\":[{\"term\":{\"rule.groups\":\"chergui_health\"}}]}},\"aggs\":{\"chergui\":{\"terms\":{\"field\":\"data.rule.id\",\"size\":50}},\"wazuh\":{\"terms\":{\"field\":\"rule.id\",\"size\":50}}}}"

# Une lecture de l'indexeur (réponse JSON brute), bornée dans le temps.
search() {
    # shellcheck disable=SC2016  # $INDEXER_* sont développées DANS le conteneur
    timeout 30 "${COMPOSE[@]}" exec -T -e QUERY="$query" wazuh.manager sh -c '
      curl -sf --max-time 20 --cacert /etc/ssl/root-ca.pem \
        -u "$INDEXER_USERNAME:$INDEXER_PASSWORD" -H "Content-Type: application/json" \
        "https://wazuh.indexer:9200/wazuh-alerts-*/_search?size=0" -d "$QUERY"'
}
total_of() { python3 -c 'import json, sys; print(json.load(sys.stdin)["hits"]["total"]["value"])'; }

result=$(search)
previous=$(total_of <<<"$result")
waited=0
while ((waited < MAX_WAIT_S)); do
    # Déjà le compte attendu : inutile d'attendre davantage.
    [[ -n $expect && $previous == "$expect" ]] && break
    sleep "$STEP_S"
    waited=$((waited + STEP_S))
    result=$(search)
    current=$(total_of <<<"$result")
    # Stable, sauf s'il manque encore des alertes attendues : après une coupure, le
    # relais renvoie le retard à son prochain essai (jusqu'à 30 s plus tard).
    if [[ $current == "$previous" ]] && [[ -z $expect || $current -ge $expect ]]; then
        break
    fi
    previous=$current
done
stable="stabilisé"
((waited >= MAX_WAIT_S)) && stable="encore en mouvement après ${MAX_WAIT_S} s"

SINCE="$since" EXPECT="$expect" STABLE="$stable" python3 -c '
import json, os, sys
result = json.load(sys.stdin)
total = result["hits"]["total"]["value"]
since, expect = os.environ["SINCE"], os.environ["EXPECT"]
scope = f"depuis {since}" if since else "depuis le début"
print(f"Alertes Chergui dans l'\''indexeur ({scope}, compte {os.environ['\''STABLE'\'']}) : {total}")
for name, label in (("chergui", "règle Chergui"), ("wazuh", "règle Wazuh")):
    buckets = sorted(result["aggregations"][name]["buckets"], key=lambda b: b["key"])
    if buckets:
        print(f"  par {label} : " + ", ".join(f"{b['\''key'\'']} {b['\''doc_count'\'']}" for b in buckets))
if expect:
    if total == int(expect):
        print(f"  ✔ identique au bilan du capteur ({expect})")
    else:
        print(f"  ✘ écart avec le bilan du capteur : {expect} écrites, {total} dans Wazuh", file=sys.stderr)
        sys.exit(1)
sys.exit(0 if total else 1)
' <<<"$result"

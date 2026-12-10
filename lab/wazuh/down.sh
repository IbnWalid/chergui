#!/usr/bin/env bash
# Arrête Wazuh (manager, indexeur, tableau de bord) et le relais des alertes, sans
# toucher au labo : les drones, le routeur et le capteur continuent de tourner. Les
# alertes écrites pendant l'arrêt restent dans le fichier du capteur ; le relais
# les transmet au redémarrage (./lab/wazuh/up.sh).
#
# Usage : down.sh [--reset] [--dry-run]
#   --reset   supprime aussi les VOLUMES de Wazuh : alertes indexées, configuration
#             du manager et du tableau de bord, état du relais. Irréversible. Le volume
#             chergui-alerts (fichier d'alertes du capteur, partagé avec le
#             capteur) n'est jamais supprimé. Les certificats et les mots de passe
#             (lab/wazuh/certs/, lab/wazuh/secrets/) sont conservés : ./lab/wazuh/up.sh
#             repart avec les mêmes, sur des données vides.
#   --dry-run affiche ce qui serait fait, sans rien arrêter ni supprimer.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
COMPOSE=(docker compose -f "$HERE/../compose.yaml" --profile wazuh)
SERVICES=(relais wazuh.dashboard wazuh.manager wazuh.indexer)
reset=0
dry_run=0
for arg in "$@"; do
    case $arg in
        --reset) reset=1 ;;
        --dry-run) dry_run=1 ;;
        *) echo "option inconnue : $arg (usage : down.sh [--reset] [--dry-run])" >&2; exit 2 ;;
    esac
done

run() {
    if ((dry_run)); then
        echo "  (essai) $*"
    else
        "$@"
    fi
}

# Volumes nommés des services Wazuh, sauf ceux qu'un autre service utilise aussi
# (chergui-alerts : le capteur y écrit). Liste tirée de compose.yaml, pas recopiée.
wazuh_volumes() {
    "${COMPOSE[@]}" config --format json | python3 -c '
import json, sys
config = json.load(sys.stdin)
wazuh = set(sys.argv[1:])
def named(service):
    return {v["source"] for v in service.get("volumes", []) if v["type"] == "volume"}
mine = set().union(*(named(s) for n, s in config["services"].items() if n in wazuh))
shared = set().union(*(named(s) for n, s in config["services"].items() if n not in wazuh))
for key in sorted(mine - shared):
    print(config["volumes"][key]["name"])
' "${SERVICES[@]}"
}

echo "Arrêt de Wazuh (le labo continue de tourner)…"
run "${COMPOSE[@]}" rm --stop --force "${SERVICES[@]}"

if ((reset)); then
    mapfile -t volumes < <(wazuh_volumes)
    echo "Suppression des volumes de Wazuh (${#volumes[@]}) : ${volumes[*]}"
    for volume in "${volumes[@]}"; do
        if docker volume inspect "$volume" >/dev/null 2>&1; then
            run docker volume rm "$volume"
        fi
    done
    echo "Conservés : volume chergui-alerts, lab/wazuh/certs/, lab/wazuh/secrets/."
fi
echo "Relancer : ./lab/wazuh/up.sh"

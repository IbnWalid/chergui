#!/usr/bin/env bash
# Démo Chergui : lance les scénarios du labo (lab/scenarios/0*.sh, un par règle,
# CHG-001 à CHG-008) l'un après l'autre et affiche les
# alertes du capteur. Démarre le labo s'il ne tourne pas. Si Wazuh tourne
# (./lab/wazuh/up.sh), vérifie aussi que les alertes y sont arrivées.
# Option : --pause N (secondes entre deux scénarios, 5 par défaut).
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
COMPOSE=(docker compose -f "$LAB/compose.yaml")
pause=5
if [[ ${1:-} == --pause ]]; then pause=${2:?--pause N}; fi

title() { printf '\n\033[1m%s\033[0m\n' "$*"; }

if [[ -z $("${COMPOSE[@]}" ps -q --status running capteur 2>/dev/null) ]]; then
    title "Démarrage du labo (3 drones simulés, routeur, capteur)…"
    "$LAB/up.sh"
fi

source "$LAB/scenarios/lib.sh"
title "Ligne de base : 10 s de trafic normal"
start=$(alert_count)
sleep 10
baseline=$(count_category "$start" detection)
echo "  $baseline alerte(s) de détection — attendu : 0"
posture=$(alerts_since 0 | jq -s '[.[] | select(.rule.category == "posture")] | length')
echo "  Posture (CHG-005, liaisons sans signature, au plus une fois par heure) : $posture alerte(s) depuis le démarrage du capteur"

failed=0
scenarios=0
if ((baseline != 0)); then
    show_alerts "$start"
    echo "✘ Ligne de base non nulle" >&2
    failed=1
fi
for scenario in "$LAB"/scenarios/0*.sh; do
    echo
    scenarios=$((scenarios + 1))
    "$scenario" || failed=$((failed + 1))
    sleep "$pause"
done

if [[ -n $("${COMPOSE[@]}" --profile wazuh ps -q --status running wazuh.manager 2>/dev/null) ]]; then
    title "Wazuh"
    sleep 10   # le temps que le manager lise le fichier et que l'indexeur l'ingère
    "$LAB/wazuh/check.sh" || failed=$((failed + 1))
    echo "  Tableau de bord : https://127.0.0.1:8443 (Threat Hunting, rule.groups: chergui)"
fi

title "Bilan"
if ((failed == 0)); then
    echo "✔ $scenarios scénarios : toutes les règles attendues ont été détectées (CHG-001 à CHG-008)."
else
    echo "✘ $failed étape(s) en échec (voir ci-dessus)." >&2
    exit 1
fi

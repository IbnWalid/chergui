#!/usr/bin/env bash
# Démo Chergui : lance les scénarios du labo (lab/scenarios/[0-9]*.sh : un par
# règle CHG-001 à CHG-009, plus la coupure de la liaison d'alertes et l'arrêt du
# capteur, qui demandent Wazuh) l'un après l'autre et affiche les alertes du capteur.
# CHG-010 et CHG-011 n'ont pas de scénario réseau : radio absente du simulateur, et
# pas de faux Remote ID émis (charte) ; ils sont testés sur trames fabriquées.
# Démarre le labo s'il ne tourne pas. Si Wazuh tourne (./lab/wazuh/up.sh),
# vérifie aussi que les alertes DE CETTE DÉMO y sont toutes arrivées
# (check.sh --since … --expect …).
# Bilan : répartition des alertes de la démo par scénario et par règle ; les
# CHG-003 provoquées par le banc de test lui-même sont comptées à part.
# Option : --pause N (secondes entre deux scénarios, 5 par défaut).
set -euo pipefail
LAB="$(cd "$(dirname "$0")" && pwd)"
COMPOSE=(docker compose -f "$LAB/compose.yaml")
pause=5
if [[ ${1:-} == --pause ]]; then pause=${2:?--pause N}; fi
MAX_PER_RULE_AND_SCENARIO=20   # au-delà : agrégation à revoir (objectif v0.5.1)
# Objectif v0.5 : moins de 40 alertes pour 8 scénarios. La v0.6 en ajoute 3, dont
# la relance du capteur (une CHG-005 de posture par liaison, comme à tout démarrage).
MAX_DEMO_TOTAL=50

title() { printf '\n\033[1m%s\033[0m\n' "$*"; }

if [[ -z $("${COMPOSE[@]}" ps -q --status running capteur 2>/dev/null) ]]; then
    title "Démarrage du labo (3 drones simulés, routeur, capteur)…"
    "$LAB/up.sh"
fi

source "$LAB/scenarios/lib.sh"
# Ligne de départ PUIS heure de départ (à la milliseconde) : le bilan et Wazuh
# retiennent les alertes horodatées par le capteur à partir de cette heure ;
# une alerte écrite juste avant n'est comptée ni d'un côté ni de l'autre.
demo_start=$(alert_count)
demo_start_time=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)
title "Démo du $demo_start_time (UTC)"
cat <<'TXT'
  Les scénarios 4, 6, 7 et 8 règlent des paramètres du SIMULATEUR (SIM_*) par
  PARAM_SET non signé : le capteur les signale (CHG-003, commande critique non
  signée). C'est le comportement attendu ; ces alertes sont marquées « banc de
  test » et comptées à part dans le bilan.
TXT

title "Ligne de base : 10 s de trafic normal"
start=$(alert_count)
sleep 10
baseline=$(count_category "$start" detection)
echo "  $baseline alerte(s) de détection — attendu : 0"
cat <<'TXT'
  Posture (CHG-005) : une alerte par liaison sans signature, au plus une fois
  par heure et par processus du capteur. Elles apparaissent au démarrage du
  capteur et quand une nouvelle liaison se présente (stations sol des scénarios).
TXT

failed=0
scenarios=0
if ((baseline != 0)); then
    show_alerts "$start"
    echo "✘ Ligne de base non nulle" >&2
    failed=1
fi
boundaries=()   # ligne de départ de chaque scénario dans le fichier d'alertes
names=()
for scenario in "$LAB"/scenarios/[0-9]*.sh; do
    echo
    scenarios=$((scenarios + 1))
    boundaries+=("$(alert_count)")
    names+=("$(basename "$scenario" .sh)")
    run_scenario "$scenario" || failed=$((failed + 1))
    sleep "$pause"
done
boundaries+=("$(alert_count)")

title "Bilan des alertes de cette démo"
# Alertes de la démo, chacune étiquetée par son scénario (ou « base » avant le 1er).
tagged=$(
    for i in "${!names[@]}"; do
        from=${boundaries[$i]} to=${boundaries[$((i + 1))]}
        alerts_between "$from" "$to" | jq -c --arg s "${names[$i]}" '. + {scenario: $s}'
    done
    alerts_between "$demo_start" "${boundaries[0]}" | jq -c '. + {scenario: "base"}'
)
# Comparaison de chaînes ISO 8601 : même préfixe, heure du capteur en UTC.
tagged=$(jq -c --arg since "${demo_start_time%Z}" 'select(.timestamp >= $since)' <<<"$tagged")
report=$(jq -rs --argjson max "$MAX_PER_RULE_AND_SCENARIO" "
  def bench: $BENCH_JQ;
  def tag: if bench then \"CHG-003 (banc)\" else .rule.id end;
  (group_by(.scenario)[] | \"  \(.[0].scenario) : \" + ([group_by(tag)[] | \"\(.[0] | tag) \(length)\"] | join(\", \"))),
  ([group_by(.scenario)[] | group_by(tag)[] | select(length > \$max) | \"\(.[0].scenario) \(.[0] | tag)\"] | if length > 0 then \"  ✘ plus de \(\$max) alertes pour une règle dans un scénario : \" + join(\", \") else \"  ✔ aucune règle au-delà de \(\$max) alertes par scénario\" end),
  \"  Par règle : \" + ([group_by(tag)[] | \"\(.[0] | tag) \(length)\"] | join(\", \")),
  \"TOTAL \(length) \([.[] | select(bench)] | length) \([.[] | select(.rule.category == \"posture\")] | length)\"
" <<<"$tagged")
grep -v '^TOTAL' <<<"$report"
read -r _ total bench posture < <(grep '^TOTAL' <<<"$report")
grep -q '✘ plus de' <<<"$report" && failed=$((failed + 1))
echo "  Total : $total alerte(s), dont $bench du banc de test (CHG-003 attendues) et $posture de posture (CHG-005)"
if ((total >= MAX_DEMO_TOTAL)); then
    echo "  ✘ objectif : moins de $MAX_DEMO_TOTAL alertes pour la démo complète" >&2
    failed=$((failed + 1))
else
    echo "  ✔ moins de $MAX_DEMO_TOTAL alertes pour la démo complète"
fi
echo "  Note : des CHG-006 « reçue à nouveau à l'identique 0.00 s plus tard » peuvent"
echo "  apparaître quand des liaisons s'ouvrent ou se ferment au routeur (scénario 1 : 4e drone"
echo "  au sysid 2 ; fin des scénarios 4 à 8 : stations sol du banc ; scénario 11 : drone 3"
echo "  arrêté puis relancé). La même trame passe deux"
echo "  fois par le même chemin ; cause (routeur ou capture) à établir (docs/JOURNAL.md)."

if [[ -n $("${COMPOSE[@]}" --profile wazuh ps -q --status running wazuh.manager 2>/dev/null) ]]; then
    title "Wazuh (alertes de cette démo uniquement)"
    # check.sh attend que le compte de l'indexeur se stabilise (60 s au plus),
    # puis le compare au total écrit par le capteur pendant la démo.
    "$LAB/wazuh/check.sh" --since "$demo_start_time" --expect "$total" || failed=$((failed + 1))
    echo "  Tableau de bord : https://127.0.0.1:8443 (Threat Hunting, rule.groups: chergui)"
fi

title "Résultat"
if ((failed == 0)); then
    echo "✔ $scenarios scénarios : toutes les détections attendues ont eu lieu."
else
    echo "✘ $failed étape(s) en échec (voir ci-dessus)." >&2
    exit 1
fi

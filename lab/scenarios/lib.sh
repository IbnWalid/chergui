#!/usr/bin/env bash
# Fonctions communes aux scénarios du labo. Chaque scénario provoque une anomalie
# UNIQUEMENT par configuration du simulateur ou avec la station sol standard
# (MAVProxy), contre les drones SIMULÉS du réseau interne du labo. Aucun outil
# d'attaque, aucune cible réelle (charte du projet).
set -euo pipefail
export COMPOSE_IGNORE_ORPHANS=True

LAB="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMPOSE=(docker compose -f "$LAB/compose.yaml")
ALERTS=/var/log/chergui/alerts.json

# Nombre d'alertes déjà écrites par le capteur.
alert_count() {
    "${COMPOSE[@]}" exec -T capteur sh -c "wc -l < $ALERTS"
}

# Alertes écrites après la ligne $1.
alerts_since() {
    "${COMPOSE[@]}" exec -T capteur sh -c "tail -n +$(($1 + 1)) $ALERTS"
}

# Attend qu'une alerte de la règle $1 apparaisse après la ligne $2 (délai $3 s).
wait_for_rule() {
    local rule=$1 start=$2 deadline=$((SECONDS + $3))
    until alerts_since "$start" | grep -q "\"id\": \"$rule\""; do
        if ((SECONDS >= deadline)); then
            return 1
        fi
        sleep 1
    done
}

# Affiche les alertes écrites après la ligne $1, une par ligne, lisibles.
show_alerts() {
    alerts_since "$1" | jq -r '"  [\(.rule.id) · niveau \(.rule.level)\(if .rule.category == "posture" then " · posture" else "" end)] \(.description)"'
}

# Nombre d'alertes d'une catégorie ($2 : detection ou posture) après la ligne $1.
# Les alertes antérieures au champ « category » comptent comme détection.
count_category() {
    alerts_since "$1" | jq -s --arg c "$2" '[.[] | select((.rule.category // "detection") == $c)] | length'
}

# Lance la station sol MAVProxy du labo avec une commande shell ($1).
gcs() {
    "${COMPOSE[@]}" --profile scenarios run --rm --entrypoint sh gcs -c "$1" >/dev/null 2>&1
}

# Conclusion d'un scénario : $1 règle attendue, $2 ligne de départ, $3 délai.
conclude() {
    if wait_for_rule "$1" "$2" "$3"; then
        show_alerts "$2"
        echo "✔ $1 détectée"
    else
        show_alerts "$2"
        echo "✘ $1 non détectée en $3 s" >&2
        return 1
    fi
}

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
# Aucune attente sans fin (v0.5.2) : chaque attente du banc est bornée par
# MAX_WAIT_S, chaque commande Docker par bounded. Nom du scénario en cours,
# repris dans les messages d'échec.
MAX_WAIT_S=${MAX_WAIT_S:-60}
SCENARIO=${SCENARIO:-$(basename "$0" .sh)}
# Arrêté par timeout (SIGTERM) : on sort proprement, pour que le « trap … EXIT »
# du scénario remette le simulateur dans son état normal.
trap 'exit 143' TERM

# Lance une commande avec un délai maximal ($1, secondes) ; code 124 si dépassé.
bounded() {
    local limit=$1
    shift
    timeout --kill-after=5 "$limit" "$@"
}

# Nombre d'alertes déjà écrites par le capteur.
alert_count() {
    bounded 30 "${COMPOSE[@]}" exec -T capteur sh -c "wc -l < $ALERTS"
}

# Les signes de vie du capteur (CHG-000, catégorie health) ne sont pas des alertes
# de scénario : alerts_since et alerts_between les écartent (filtre dans le conteneur).
NOT_HEALTH="grep -v '\"category\": \"health\"' || true"

# Alertes écrites après la ligne $1.
alerts_since() {
    bounded 30 "${COMPOSE[@]}" exec -T capteur sh -c "tail -n +$(($1 + 1)) $ALERTS | { $NOT_HEALTH; }"
}

# Alertes écrites entre la ligne $1 (exclue) et la ligne $2 (incluse). La découpe
# se fait dans le conteneur : un « | head » ici fermerait le tube trop tôt, et
# docker compose exec sortirait en erreur (255), ce qui arrêterait la démo.
alerts_between() {
    (($2 > $1)) || return 0
    bounded 30 "${COMPOSE[@]}" exec -T capteur sh -c "sed -n '$(($1 + 1)),$2p' $ALERTS | { $NOT_HEALTH; }"
}

# Attend qu'une alerte de la règle $1 apparaisse après la ligne $2 (délai $3 s,
# plafonné à MAX_WAIT_S).
wait_for_rule() {
    local rule=$1 start=$2 limit=$3
    ((limit <= MAX_WAIT_S)) || limit=$MAX_WAIT_S
    local deadline=$((SECONDS + limit))
    until alerts_since "$start" | grep -q "\"id\": \"$rule\""; do
        if ((SECONDS >= deadline)); then
            return 1
        fi
        sleep 1
    done
}

# Filtre jq : vrai pour une alerte CHG-003 provoquée par le banc de test lui-même,
# c'est-à-dire le réglage NON SIGNÉ d'un paramètre du simulateur (SIM_*) par
# set_param. Comportement attendu du capteur, compté à part dans le bilan.
# shellcheck disable=SC2016
BENCH_JQ='(.rule.id == "CHG-003" and .evidence.message_type == "PARAM_SET" and ((.evidence.param_id // "") | startswith("SIM_")))'

# Affiche les alertes écrites après la ligne $1, une par ligne, lisibles.
show_alerts() {
    alerts_since "$1" | jq -r "\"  [\\(.rule.id) · niveau \\(.rule.level)\\(if .rule.category == \"posture\" then \" · posture\" else \"\" end)] \\(.description)\\(if $BENCH_JQ then \" (banc de test, attendu)\" else \"\" end)\""
}

# Nombre d'alertes d'une catégorie ($2 : detection ou posture) après la ligne $1.
# Les alertes antérieures au champ « category » comptent comme détection.
count_category() {
    alerts_since "$1" | jq -s --arg c "$2" '[.[] | select((.rule.category // "detection") == $c)] | length'
}

# Lance la station sol MAVProxy du labo avec une commande shell ($1).
gcs() {
    bounded "$MAX_WAIT_S" "${COMPOSE[@]}" --profile scenarios run --rm --entrypoint sh gcs -c "$1" >/dev/null 2>&1
}

# Conclusion d'un scénario : $1 règle attendue, $2 ligne de départ, $3 délai.
conclude() {
    if wait_for_rule "$1" "$2" "$3"; then
        show_alerts "$2"
        echo "✔ $1 détectée"
    else
        show_alerts "$2"
        echo "✘ Scénario $SCENARIO : $1 non détectée en $(($3 < MAX_WAIT_S ? $3 : MAX_WAIT_S)) s" >&2
        return 1
    fi
}

# Écart minimal entre deux réglages du banc. L'anti-répétition du labo est de 15 s : à
# 14 s d'écart, l'aller et le retour d'un réglage donnaient une alerte, à 16 s deux, et
# le total de la démo variait de 38 à 55 (v0.6.1). À 25 s, c'est toujours deux.
SETTING_GAP_S=${SETTING_GAP_S:-25}
SETTING_STAMP=${SETTING_STAMP:-$LAB/.dernier-reglage}

# Attend que SETTING_GAP_S se soient écoulées depuis le réglage précédent, y compris
# celui d'un autre scénario (heure gardée dans SETTING_STAMP), puis note l'heure.
space_settings() {
    local last=0 now wait_s
    [[ -r $SETTING_STAMP ]] && read -r last <"$SETTING_STAMP"
    [[ $last =~ ^[0-9]+$ ]] || last=0
    now=$(date +%s)
    wait_s=$((last + SETTING_GAP_S - now))
    # Borné : une horloge remise à l'heure ne bloque pas la démo.
    if ((wait_s > 0 && wait_s <= SETTING_GAP_S)); then sleep "$wait_s"; fi
    date +%s >"$SETTING_STAMP"
}

# Règle un paramètre du SIMULATEUR (SIM_*) sur un drone, ou sur toute la flotte :
#   set_param 2 SIM_GPS1_ALT_OFS 60      set_param 0 SIM_GPS1_NUMSATS 4
# « param forceload » : MAVProxy envoie le paramètre sans télécharger toute la liste.
# sysid 0 : message en diffusion, une seule station et UNE commande pour les trois
# drones, qui changent ainsi au même instant. Composant de la station : 190 + sysid,
# déclaré dans lab/fleet.yaml.
set_param() {
    local sysid=$1 name=$2 value=$3
    space_settings
    gcs "echo '$name $value' > /tmp/p.parm && timeout 12 mavproxy.py --master=tcp:172.28.0.10:5760 --source-system=255 --source-component=$((190 + sysid)) --target-system=$sysid --non-interactive --cmd='param forceload /tmp/p.parm'" || true
}

# Échoue si une alerte de la règle $1 est apparue après la ligne $2.
expect_no_rule() {
    if alerts_since "$2" | grep -q "\"id\": \"$1\""; then
        echo "✘ $1 inattendue" >&2
        return 1
    fi
    echo "✔ pas de $1 (attendu)"
}

# Lance un scénario ($1) avec un délai maximal global ($2 s, 240 par défaut) et
# nomme le scénario en cas d'échec ou de dépassement. Code de sortie du scénario.
run_scenario() {
    local path=$1 limit=${2:-240} name code=0
    name=$(basename "$path" .sh)
    # Bash ne traite SIGTERM qu'une fois la commande en cours terminée (bornée à
    # MAX_WAIT_S) ; le nettoyage du trap EXIT peut lui aussi durer MAX_WAIT_S.
    # SIGKILL n'arrive donc qu'après cette marge : le simulateur est remis en état.
    env SCENARIO="$name" timeout --kill-after=$((2 * MAX_WAIT_S + 15)) "$limit" "$path" || code=$?
    if ((code == 124 || code == 137)); then
        echo "✘ Scénario $name : délai maximal dépassé ($limit s), arrêté" >&2
    elif ((code != 0)); then
        echo "✘ Scénario $name : échec (code $code)" >&2
    fi
    return "$code"
}

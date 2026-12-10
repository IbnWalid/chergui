#!/usr/bin/env bash
# Scénario CHG-009 « liaison perdue » : le drone simulé 3 est arrêté (comme une
# panne ou une sortie de portée) ; après 10 s sans HEARTBEAT, le capteur doit
# signaler la perte, puis le retour quand le drone est relancé.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 11 : le drone 3 cesse d'émettre, puis revient"
start=$(alert_count)
restart() { bounded "$MAX_WAIT_S" "${COMPOSE[@]}" start drone3 >/dev/null 2>&1; }
trap restart EXIT
bounded "$MAX_WAIT_S" "${COMPOSE[@]}" stop drone3 >/dev/null 2>&1
echo "  Drone 3 arrêté ; perte attendue après 10 s sans HEARTBEAT"
if ! wait_for_rule CHG-009 "$start" 30; then
    show_alerts "$start"
    echo "✘ Scénario $SCENARIO : perte de liaison non signalée en 30 s" >&2
    exit 1
fi
lost=$(alert_count)
restart
trap - EXIT
echo "  Drone 3 relancé ; retour attendu"
conclude CHG-009 "$lost" 60 || exit 1
alerts_since "$start" | grep -q '"state": "restored"' \
    || { echo "✘ Scénario $SCENARIO : retour de liaison non signalé" >&2; exit 1; }
echo "✔ perte puis retour de la liaison signalés"

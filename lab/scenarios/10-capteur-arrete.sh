#!/usr/bin/env bash
# Scénario « capteur arrêté » (signe de vie) : le capteur écrit un signe de vie
# (CHG-000) toutes les 30 s ; on l'arrête, et Wazuh doit constater lui-même
# l'absence (veille chergui-veille.sh, règle 100295, après 90 s sans signe de vie).
# Le capteur est ensuite relancé et son signe de vie doit revenir dans Wazuh.
# Le capteur ne peut pas signaler sa propre disparition : c'est le rôle du SIEM.
# Sans Wazuh : scénario ignoré.
source "$(dirname "$0")/lib.sh"
WAZUH="$(dirname "$0")/../wazuh"
echo "▶ Scénario 10 : arrêt du capteur ; Wazuh doit constater l'absence de signe de vie"
if [[ -z $("${COMPOSE[@]}" --profile wazuh ps -q --status running wazuh.manager 2>/dev/null) ]]; then
    echo "  Wazuh ne tourne pas (./lab/wazuh/up.sh) : scénario ignoré"
    exit 0
fi
restart() { bounded 60 "${COMPOSE[@]}" start capteur >/dev/null 2>&1; }
trap restart EXIT
since=$(date -u +%Y-%m-%dT%H:%M:%SZ)
bounded 60 "${COMPOSE[@]}" stop capteur >/dev/null 2>&1
echo "  Capteur arrêté à $since ; attente de la veille Wazuh (60 à 120 s)…"
if ! "$WAZUH/wait-rule.sh" 100295 "$since" 180; then
    echo "✘ Scénario $SCENARIO : Wazuh n'a pas signalé l'absence du capteur" >&2
    exit 1
fi
echo "✔ absence du capteur signalée par Wazuh (100295)"
back=$(date -u +%Y-%m-%dT%H:%M:%SZ)
restart
trap - EXIT
if ! "$WAZUH/wait-rule.sh" 100290 "$back" 60; then
    echo "✘ Scénario $SCENARIO : pas de signe de vie après la relance du capteur" >&2
    exit 1
fi
echo "✔ capteur relancé, signe de vie de retour dans Wazuh"

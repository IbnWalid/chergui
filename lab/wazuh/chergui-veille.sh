#!/bin/bash
# Veille Wazuh du capteur Chergui : âge du dernier signe de vie reçu (règle 100290).
# Lancé par le manager toutes les 30 s (localfile command, ossec.conf) ; sa
# sortie est analysée par les règles Chergui : « silence » au-delà du SEUIL déclenche
# la règle 100295 (capteur arrêté, bloqué, ou liaison d'alertes coupée).
# Un signe de vie absent se constate ici, côté SIEM : le capteur ne peut pas
# signaler sa propre disparition.
# Usage : chergui-veille.sh [SEUIL_S] (90 par défaut : trois signes de vie manqués).
set -u
threshold=${1:-90}
log=/var/ossec/logs/alerts/alerts.json
now=$(date -u +%s)
# Dernière alerte 100290 du journal du jour ; son premier champ est l'heure Wazuh.
stamp=$(tac "$log" 2>/dev/null | grep -m1 '"id":"100290"' | grep -o '"timestamp":"[^"]*"' | head -1 | cut -d'"' -f4)
if [[ -n $stamp ]]; then
    age=$((now - $(date -u -d "$stamp" +%s)))
else
    # Aucun signe de vie dans le journal du jour (manager qui démarre, ou journal
    # tourné à minuit) : on compte depuis le plus récent des deux, pour ne pas crier
    # au silence pendant le délai normal d'arrivée du premier.
    uptime=$(ps -o etimes= -C wazuh-logcollector | head -1 | tr -d ' ')
    midnight=$((now - $(date -u -d "today 00:00" +%s)))
    age=$(( ${uptime:-0} < midnight ? ${uptime:-0} : midnight ))
fi
if ((age > threshold)); then
    echo "silence $age s (seuil $threshold s) : aucun signe de vie du capteur"
else
    echo "ok $age s"
fi

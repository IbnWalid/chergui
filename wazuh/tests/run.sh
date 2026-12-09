#!/usr/bin/env bash
# Passe chaque alerte de samples.txt dans wazuh-logtest (gestionnaire du labo) et
# vérifie la règle Wazuh retenue (identifiant attendu en tête de ligne).
set -euo pipefail
here=$(dirname "$0")
container=${WAZUH_MANAGER:-chergui-lab-wazuh.manager-1}
expected=$(cut -d' ' -f1 "$here/samples.txt")
got=$(cut -d' ' -f2- "$here/samples.txt" \
    | sed 's/^/Dec  9 21:00:00 capteur chergui: /' \
    | docker exec -i "$container" /var/ossec/bin/wazuh-logtest 2>&1 \
    | awk '/Phase 3/{p=1} p && /^[[:space:]]+id:/{gsub(/\047/, "", $2); print $2; p=0}')
failed=0
while read -r want have; do
    if [[ "$want" == "$have" ]]; then echo "✔ $want"; else echo "✘ attendu $want, obtenu ${have:-rien}"; failed=1; fi
done < <(paste -d' ' <(echo "$expected") <(echo "$got"))
[[ $(echo "$got" | grep -c .) -eq $(echo "$expected" | grep -c .) ]] || { echo "✘ nombre de résultats différent"; failed=1; }
exit $failed

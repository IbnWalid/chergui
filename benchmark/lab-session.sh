#!/usr/bin/env bash
# Enregistre une session étiquetée du labo SIMULÉ, pour « chergui bench » (ADR-0015).
#
#   ./benchmark/lab-session.sh anomalies DOSSIER   # environ 9 min
#   ./benchmark/lab-session.sh normal DOSSIER      # environ 21 min, vol compris
#
# Comme les scénarios du labo : réglages du simulateur et station sol MAVProxy, rien
# d'autre (charte). Les valeurs diffèrent de celles des scénarios, qui ont servi à mettre
# les règles au point ; certaines sont SOUS les seuils, pour mesurer ce qui est manqué.
# Chaque action est notée dans actions.jsonl ; benchmark/label.py en tire les étiquettes.
# Le DOSSIER doit être hors du dépôt : les captures ne sont jamais versionnées.
source "$(dirname "$0")/../lab/scenarios/lib.sh"

KIND=${1:?anomalies ou normal}
OUT=${2:?dossier de sortie, hors du dépôt}
mkdir -p "$OUT"
PCAP=$OUT/$KIND.pcap
LOG=$OUT/$KIND.actions.jsonl
RECORDER=chergui-enregistreur
: >"$LOG"

now() { date +%s.%N; }

# Note une action : $1 type, $2 début, puis des champs JSON.
note() {
    jq -nc --arg kind "$1" --argjson start "$2" --argjson end "$(now)" "\$ARGS.named + {$3}" >>"$LOG"
}

# Réglage du simulateur, noté : $1 sysid (0 : toute la flotte), $2 nom, $3 valeur.
setting() {
    local begin
    begin=$(now)
    set_param "$1" "$2" "$3"
    note setting "$begin" "sysid: $1, name: \"$2\", value: $3"
    echo "  $2 = $3 (sysid $1)"
}

# Suspend un drone simulé pendant $2 secondes.
silence() {
    local begin
    begin=$(now)
    bounded 30 "${COMPOSE[@]}" pause "drone$1" >/dev/null 2>&1
    sleep "$2"
    bounded 30 "${COMPOSE[@]}" unpause "drone$1" >/dev/null 2>&1
    note silence "$begin" "sysid: $1"
    echo "  drone $1 suspendu $2 s"
}

# Station sol ; $1 options MAVProxy, $2 commandes tapées (avec leurs pauses).
station() {
    gcs "{ sleep 5; $2; sleep 2; echo exit; } | timeout 50 mavproxy.py --master=tcp:172.28.0.10:5760 $1" || true
}

cleanup() {
    docker stop -t 5 "$RECORDER" >/dev/null 2>&1 || true
    bounded 30 "${COMPOSE[@]}" unpause >/dev/null 2>&1 || true
    bounded "$MAX_WAIT_S" "${COMPOSE[@]}" --profile scenarios rm -sf drone4 >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker run --rm --name "$RECORDER" --network "container:$("${COMPOSE[@]}" ps -q router)" \
    --user 0:0 --read-only --cap-drop ALL --cap-add NET_RAW --security-opt no-new-privileges:true \
    -v "$LAB/record.py:/record.py:ro" --entrypoint python chergui-capteur:dev -I /record.py \
    >"$PCAP" 2>"$OUT/$KIND.recorder.log" &
recorder=$!
sleep 15

case $KIND in
anomalies)
    setting 2 SIM_GPS1_GLTCH_X 0.003      # 333 m
    setting 2 SIM_GPS1_GLTCH_X 0
    setting 3 SIM_GPS1_GLTCH_Y 0.00016    # 15 m : sous le seuil de CHG-004 (20 m)
    setting 3 SIM_GPS1_GLTCH_Y 0
    setting 1 SIM_GPS1_ALT_OFS -35        # au-dessus du seuil de CHG-007 (20 m)
    setting 1 SIM_GPS1_ALT_OFS 0
    setting 3 SIM_GPS1_ALT_OFS 12         # en dessous
    setting 3 SIM_GPS1_ALT_OFS 0
    setting 0 SIM_GPS1_GLTCH_Y -0.004     # toute la flotte, 370 m
    setting 0 SIM_GPS1_GLTCH_Y 0
    setting 0 SIM_GPS1_NUMSATS 5          # 5 satellites perdus sur 10
    setting 0 SIM_GPS1_NUMSATS 10
    setting 0 SIM_GPS1_NUMSATS 7          # 3 perdus : sous le seuil de CHG-008 (4)
    setting 0 SIM_GPS1_NUMSATS 10
    silence 1 25
    sleep 15
    silence 3 6                           # sous le délai de CHG-009 (10 s)
    begin=$(now)
    station "--source-system=77 --source-component=190" "sleep 8"
    note station "$begin" "sysid: 77"
    begin=$(now)
    bounded "$MAX_WAIT_S" "${COMPOSE[@]}" --profile scenarios up -d drone4 >/dev/null 2>&1
    sleep 40
    bounded "$MAX_WAIT_S" "${COMPOSE[@]}" --profile scenarios rm -sf drone4 >/dev/null 2>&1
    note duplicate "$begin" "sysid: 2"
    sleep 20
    ;;
normal)
    # Vol simulé : décollage, trois points, retour. Les ordres de la station officielle ne
    # sont pas signés : ce sont de vraies occurrences de CHG-003. Le reste doit être muet.
    # Armement forcé : ce simulateur, sans disque, échoue aux contrôles de journal et de stockage.
    sleep 240
    for leg in "echo mode guided; sleep 2; echo arm throttle force; sleep 3; echo takeoff 30; sleep 4" \
        "echo guided 33.5745 -7.5880 40; sleep 3" "echo guided 33.5750 -7.5915 25; sleep 3" \
        "echo guided 33.5722 -7.5910 60; sleep 3" "echo mode rtl; sleep 3"; do
        station "--source-system=255 --source-component=230 --target-system=1" "$leg"
        sleep 50
    done
    sleep "${QUIET_S:-600}"
    ;;
*)
    echo "session inconnue : $KIND" >&2
    exit 2
    ;;
esac

docker stop -t 5 "$RECORDER" >/dev/null 2>&1 || true
wait "$recorder" || true
cat "$OUT/$KIND.recorder.log"
sha256sum "$PCAP"

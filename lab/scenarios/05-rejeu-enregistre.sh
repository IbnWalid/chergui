#!/usr/bin/env bash
# Scénario CHG-006 « rejeu probable », HORS LIGNE : le capteur analyse un
# enregistrement de trames signées dont une partie est rejouée
# (tests/data/signed_replay.bin, fabriqué par tests/data/make_signed_replay.py).
# Rien n'est réémis sur le réseau du labo : un rejeu ne se teste que sur des
# trames enregistrées (charte du projet). Le conteneur n'a même pas de réseau.
source "$(dirname "$0")/lib.sh"
echo "▶ Scénario 5 : rejeu de trames signées, analysé sur un enregistrement (hors ligne)"
alerts=$(bounded "$MAX_WAIT_S" docker run --rm --network none --read-only --cap-drop ALL \
    --security-opt no-new-privileges:true \
    -v "$LAB/../tests/data/signed_replay.bin:/data/replay.bin:ro" \
    -v "$LAB/fleet.yaml:/etc/chergui/fleet.yaml:ro" \
    chergui-capteur:dev watch --source file:/data/replay.bin --config /etc/chergui/fleet.yaml \
    2>/dev/null || true)
echo "$alerts" | jq -r 'select(.rule.id == "CHG-006") | "  [\(.rule.id) · niveau \(.rule.level)] \(.description)"'
if echo "$alerts" | grep -q '"id": "CHG-006"'; then
    echo "✔ CHG-006 détectée"
else
    echo "✘ Scénario $SCENARIO : CHG-006 non détectée" >&2
    exit 1
fi

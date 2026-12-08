#!/bin/bash
# Vérifie que le capteur (src/chergui) n'envoie jamais de message MAVLink.
# pymavlink : toutes les méthodes d'émission finissent par _send.
INPUT=$(cat)
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty')
[[ "$FILE_PATH" == *"/src/chergui/"* ]] || exit 0
[[ -f "$FILE_PATH" ]] || exit 0
if grep -nE '_send\(|arducopter_arm|\.set_mode' "$FILE_PATH" >&2; then
  echo "Charte violée : le capteur ne doit émettre aucun message MAVLink. Retire ces lignes." >&2
  exit 2
fi
exit 0

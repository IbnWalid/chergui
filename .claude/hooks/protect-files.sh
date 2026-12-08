#!/bin/bash
# Bloque toute modification de fichiers sensibles par Claude Code.
INPUT=$(cat)
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty')
PROTECTED=(".env" "/.ssh/" "/.aws/" "/.azure/" "secrets/" ".pem" ".key" ".git/")
for p in "${PROTECTED[@]}"; do
  if [[ "$FILE_PATH" == *"$p"* ]]; then
    echo "Bloqué : $FILE_PATH est un fichier protégé ($p)." >&2
    exit 2
  fi
done
exit 0

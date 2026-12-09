#!/bin/bash
# Bloque toute modification de fichiers sensibles par Claude Code.
# Exception unique : un modèle « .env.example » (ou « nom.env.example »), qui ne
# contient que des noms de variables, jamais de valeur. Les autres motifs
# (secrets/, .ssh/, .key…) s'appliquent quand même à ces fichiers.
INPUT=$(cat)
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty')
PROTECTED=(".env" "/.ssh/" "/.aws/" "/.azure/" "secrets/" ".pem" ".key" ".git/")
NAME=${FILE_PATH##*/}
for p in "${PROTECTED[@]}"; do
  if [[ $p == ".env" && ( $NAME == ".env.example" || $NAME == *.env.example ) \
        && ${FILE_PATH%/*} != *".env"* ]]; then
    continue
  fi
  if [[ "$FILE_PATH" == *"$p"* ]]; then
    echo "Bloqué : $FILE_PATH est un fichier protégé ($p)." >&2
    exit 2
  fi
done
exit 0

#!/bin/bash
# Formate et corrige le style de chaque fichier Python modifié.
INPUT=$(cat)
FILE_PATH=$(echo "$INPUT" | jq -r '.tool_input.file_path // empty')
[[ "$FILE_PATH" == *.py ]] || exit 0
cd "$CLAUDE_PROJECT_DIR" || exit 0
uv run ruff format "$FILE_PATH" >/dev/null 2>&1
uv run ruff check --fix --quiet "$FILE_PATH" >/dev/null 2>&1
exit 0

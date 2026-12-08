#!/bin/bash
# Empêche Claude de s'arrêter avec des tests en échec ou des tâches en cours.
INPUT=$(cat)
[ "$(echo "$INPUT" | jq -r '.stop_hook_active')" = "true" ] && exit 0
cd "$CLAUDE_PROJECT_DIR" || exit 0
if [ -f pyproject.toml ] && ! uv run pytest -q >/tmp/chergui-tests.log 2>&1; then
  echo "Tests en échec : corrige-les avant de t'arrêter." >&2
  tail -20 /tmp/chergui-tests.log >&2
  exit 2
fi
if [ -f docs/ROADMAP.md ] && \
   sed -n '/^## En cours/,/^## /p' docs/ROADMAP.md | grep -q '^- \[ \]'; then
  echo "Il reste des tâches dans « En cours » de docs/ROADMAP.md. Passe à la suivante, ou note dans docs/JOURNAL.md pourquoi tu es bloqué." >&2
  exit 2
fi
exit 0

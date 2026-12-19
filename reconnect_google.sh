#!/usr/bin/env bash
# Si te aparece en To Do "⚠️ Reconectar Google Keep": abre un Codespace y ejecuta  bash reconnect_google.sh
set -euo pipefail
cd "$(dirname "$0")"
unset GITHUB_TOKEN
gh auth status >/dev/null 2>&1 || gh auth login --hostname github.com --git-protocol https --web --scopes "repo,workflow"
[[ -d .venv ]] || { python3 -m venv .venv; .venv/bin/pip install -q -r app/requirements.txt; }
.venv/bin/python tools/setup.py google
gh secret set KEEP_MASTER_TOKEN < ~/keep-todo-secrets/keep_master_token
gh secret set KEEP_DEVICE_ID    < ~/keep-todo-secrets/keep_device_id
rm -rf ~/keep-todo-secrets
gh workflow run sync.yml
echo "Google reconectado. Marca como hecha la tarea de aviso en To Do."

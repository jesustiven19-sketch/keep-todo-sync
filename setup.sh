#!/usr/bin/env bash
# Configuración única. Ejecútalo en un Codespace de este repositorio:  bash setup.sh
set -euo pipefail
cd "$(dirname "$0")"
source <(grep -E '^[A-Z_]+=' config.env)
if [[ -z "${GOOGLE_EMAIL:-}" ]]; then
  read -rp "Tu correo de Google (el del Google Home): " GOOGLE_EMAIL
  sed -i "s|^GOOGLE_EMAIL=.*|GOOGLE_EMAIL=$GOOGLE_EMAIL|" config.env
fi
read -rp "Nombre de tu lista en Microsoft To Do [${MS_LIST_NAME:-Compras}]: " L
if [[ -n "$L" ]]; then sed -i "s|^MS_LIST_NAME=.*|MS_LIST_NAME=$L|" config.env; fi
S=~/keep-todo-secrets

echo "=== 0. Iniciar sesión en GitHub (para guardar las claves como secrets) ==="
unset GITHUB_TOKEN
if ! gh auth status >/dev/null 2>&1; then
  gh auth login --hostname github.com --git-protocol https --web --scopes "repo,workflow"
fi
gh auth setup-git

if [[ ! -d .venv ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r app/requirements.txt
fi

echo; echo "=== 1. Conectar Google Keep ==="
.venv/bin/python tools/setup.py google
echo; echo "=== 2. Conectar Microsoft To Do ==="
.venv/bin/python tools/setup.py microsoft
echo; echo "=== 3. Prueba en seco (no toca nada) ==="
.venv/bin/python tools/setup.py test

echo; echo "=== 4. Guardando las claves como secrets del repositorio ==="
[[ -s "$S/state_key" ]] || .venv/bin/python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode(),end='')" > "$S/state_key"
gh secret set KEEP_MASTER_TOKEN   < "$S/keep_master_token"
gh secret set KEEP_DEVICE_ID      < "$S/keep_device_id"
gh secret set MS_TOKEN_CACHE_INIT < "$S/ms_token_cache.json"
gh secret set STATE_KEY           < "$S/state_key"

echo; echo "=== 5. Subiendo el programa y lanzando la primera pasada ==="
git add -A
git -c user.name="$(gh api user -q .login)" -c user.email="$(gh api user -q .id)+$(gh api user -q .login)@users.noreply.github.com" \
  commit -qm "Sincronización Keep → To Do" || true
git push -q
sleep 5
gh workflow run sync.yml
echo "Primera pasada lanzada. Mírala en la pestaña Actions del repositorio."

rm -rf "$S"
echo; echo "Listo. Ya puedes cerrar y borrar este Codespace."

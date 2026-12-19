"""Configuración inicial (se usa una vez, desde Cloud Shell o tu portátil).

    python tools/setup.py google      # conecta Google Keep
    python tools/setup.py microsoft   # conecta Microsoft To Do
    python tools/setup.py test        # prueba en seco: enseña qué pasaría, sin tocar nada

Las claves se guardan en la carpeta ~/keep-todo-secrets (solo tú puedes leerla).
Nada de esto se manda a ningún sitio salvo a Google y Microsoft
(y luego, cifrado, a los "secrets" privados de tu repositorio de GitHub).
"""

import getpass
import os
import secrets
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "app"))

SECRETS_DIR = os.path.expanduser("~/keep-todo-secrets")
CONFIG_FILE = os.path.join(HERE, "..", "config.env")


def load_config() -> dict:
    cfg = {}
    with open(CONFIG_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def save_secret(name: str, value: str) -> str:
    os.makedirs(SECRETS_DIR, mode=0o700, exist_ok=True)
    path = os.path.join(SECRETS_DIR, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(value)
    os.chmod(path, 0o600)
    return path


def read_secret(name: str) -> str | None:
    try:
        with open(os.path.join(SECRETS_DIR, name), encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return None


# --------------------------------------------------------------------------- #
def cmd_google(cfg: dict) -> None:
    import gkeepapi
    import gpsoauth

    email = cfg["GOOGLE_EMAIL"]
    print(
        "\n1) Abre en el navegador (mejor en una ventana de incógnito):\n"
        "     https://accounts.google.com/EmbeddedSetup\n"
        f"2) Inicia sesión con {email} y pulsa 'Acepto'. La página se quedará cargando: es normal.\n"
        "3) Pulsa F12 > pestaña Application (Aplicación) > Cookies > accounts.google.com\n"
        "4) Copia el valor de la cookie 'oauth_token' (empieza por oauth2_4/).\n"
        "   Úsalo enseguida: caduca en pocos minutos y solo sirve una vez.\n"
    )
    if os.environ.get("TOKEN_FORM"):
        from token_form import wait_for_token

        token = wait_for_token()
    else:
        token = getpass.getpass("Pega aquí el oauth_token (no se verá al pegar) y pulsa Enter: ").strip()
    device_id = read_secret("keep_device_id") or secrets.token_hex(8)

    resp = gpsoauth.exchange_token(email, token, device_id)
    master = resp.get("Token")
    if not master:
        sys.exit(f"\nGoogle no devolvió el token. Respuesta: {resp.get('Error', resp)}\n"
                 "Repite los pasos con un oauth_token nuevo.")

    keep = gkeepapi.Keep()
    keep.authenticate(email, master, device_id=device_id)
    lists = [n.title for n in keep.all() if isinstance(n, gkeepapi.node.List) and not n.trashed]

    save_secret("keep_master_token", master)
    save_secret("keep_device_id", device_id)
    print("\nGoogle Keep conectado. Listas que veo en tu Keep:")
    for t in lists:
        print("   -", t or "(sin título)")
    print("\nComprueba que el nombre de tu lista de la compra está en KEEP_LIST_TITLES de config.env.")


def cmd_microsoft(cfg: dict) -> None:
    import msal

    from sync import MS_AUTHORITY, MS_DEFAULT_CLIENT_ID, MS_SCOPES

    cache = msal.SerializableTokenCache()
    old = read_secret("ms_token_cache.json")
    if old:
        cache.deserialize(old)
    app = msal.PublicClientApplication(cfg.get("MS_CLIENT_ID") or MS_DEFAULT_CLIENT_ID, authority=MS_AUTHORITY, token_cache=cache)
    flow = app.initiate_device_flow(scopes=MS_SCOPES)
    if "user_code" not in flow:
        sys.exit(f"Microsoft no inició el acceso: {flow.get('error_description', flow)}")
    print("\n" + flow["message"] + "\n(Entra con la cuenta donde tienes Microsoft To Do y acepta los permisos.)\n")
    result = app.acquire_token_by_device_flow(flow)
    if "access_token" not in result:
        sys.exit(f"No se pudo iniciar sesión: {result.get('error_description', result)}")
    save_secret("ms_token_cache.json", cache.serialize())

    import requests

    lists = requests.get(
        "https://graph.microsoft.com/v1.0/me/todo/lists",
        headers={"Authorization": f"Bearer {result['access_token']}"},
        timeout=20,
    ).json().get("value", [])
    names = [l["displayName"] for l in lists]
    print("Microsoft To Do conectado. Tus listas:")
    for n in names:
        print("   -", n)
    from sync import key

    if key(cfg["MS_LIST_NAME"]) not in {key(n) for n in names}:
        print(f"\nOjo: no veo la lista '{cfg['MS_LIST_NAME']}'. Corrige MS_LIST_NAME en config.env.")


def cmd_test(cfg: dict) -> None:
    from sync import Config, LocalStore, run_once

    os.environ.update(
        GOOGLE_EMAIL=cfg["GOOGLE_EMAIL"],
        KEEP_MASTER_TOKEN=read_secret("keep_master_token") or "",
        KEEP_DEVICE_ID=read_secret("keep_device_id") or "",
        KEEP_LIST_TITLES=cfg.get("KEEP_LIST_TITLES", ""),
        KEEP_ACTION=cfg.get("KEEP_ACTION", "delete"),
        MS_CLIENT_ID=cfg.get("MS_CLIENT_ID", ""),
        MS_LIST_NAME=cfg["MS_LIST_NAME"],
        DRY_RUN="0" if "--real" in sys.argv else "1",
    )
    import logging

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    result = run_once(Config.from_env(), LocalStore(SECRETS_DIR))
    print("\nResultado:", result.as_dict())
    if "--real" not in sys.argv:
        print("Era una prueba: no se ha tocado nada. Añade --real para hacerlo de verdad.")


if __name__ == "__main__":
    commands = {"google": cmd_google, "microsoft": cmd_microsoft, "test": cmd_test}
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]](load_config())

"""Ejecución en GitHub Actions.

    python app/run_github.py                 # una pasada
    python app/run_github.py --minutes 330   # pasadas cada 5 minutos durante 330 minutos

Lee los ajustes de config.env y las claves de los "secrets" del repositorio. El estado
(sesiones de Microsoft y Keep) vive en la carpeta state/, cifrado con STATE_KEY, y el
workflow lo guarda en la caché de Actions.

Reconectar Google: si el workflow se lanza a mano con el campo "oauth_token" relleno,
aquí se canjea por una clave nueva de Keep, que se guarda cifrada en state/.
"""

import argparse
import logging
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from sync import Config, EncryptedStore, run_once  # noqa: E402

ROOT = os.path.dirname(HERE)
MASTER_FILE = "keep_master_token"
log = logging.getLogger("keep-todo-sync")


def load_config_env(path: str) -> None:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if not os.environ.get(k.strip()):
                    os.environ[k.strip()] = v.strip().strip('"').strip("'")


def reconnect_google(store: EncryptedStore, oauth_token: str) -> bool:
    import gpsoauth

    email = os.environ.get("GOOGLE_EMAIL", "")
    device_id = os.environ.get("KEEP_DEVICE_ID", "")
    resp = gpsoauth.exchange_token(email, oauth_token.strip(), device_id)
    master = resp.get("Token")
    if not master:
        print(f"::error::Google no aceptó el oauth_token ({resp.get('Error', 'sin detalle')}). "
              "Saca uno nuevo y vuelve a lanzarlo enseguida: caduca en pocos minutos.")
        return False
    print(f"::add-mask::{master}")
    store.write(MASTER_FILE, master.encode())
    # sesión nueva: que Keep vuelva a sincronizar desde cero
    store.write("keep_state.json.gz", b"")
    print("Google reconectado: la nueva clave de Keep está guardada (cifrada).")
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=0, help="seguir revisando durante estos minutos")
    ap.add_argument("--every", type=float, default=5, help="minutos entre pasadas")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    load_config_env(os.path.join(ROOT, "config.env"))
    key = os.environ.get("STATE_KEY", "").strip()
    if not key:
        print("Falta el secret STATE_KEY", file=sys.stderr)
        return 1
    store = EncryptedStore(os.path.join(ROOT, "state"), key)

    new_token = os.environ.pop("NEW_OAUTH_TOKEN", "").strip()
    if new_token:
        print(f"::add-mask::{new_token}")
        if not reconnect_google(store, new_token):
            return 1

    # La clave de Keep guardada por una reconexión manda sobre la del secret.
    saved = store.read(MASTER_FILE)
    if saved:
        os.environ["KEEP_MASTER_TOKEN"] = saved.decode()

    cfg = Config.from_env()
    end = time.time() + args.minutes * 60
    keep = None
    keep_fail_streak = 0
    while True:
        t0 = time.time()
        try:
            result = run_once(cfg, store, keep)
            keep = result.keep
            print(f"Pasados a To Do: {len(result.moved)}", flush=True)
            if result.keep_login_failed:
                keep = None
                keep_fail_streak += 1
            else:
                keep_fail_streak = 0
        except Exception as exc:  # p. ej. Microsoft caído: se reintenta en la siguiente pasada
            print(f"::warning::Pasada con error: {exc.__class__.__name__}: {str(exc)[:200]}", flush=True)
        if time.time() >= end:
            break
        # Si Google rechaza la clave, no insistir cada 5 minutos (eso empeora las cosas):
        # se reintenta cada hora hasta que se reconecte.
        pause = args.every * 60 if keep_fail_streak == 0 else 60 * 60
        time.sleep(max(0, min(pause - (time.time() - t0), end - time.time())))
        if time.time() >= end:
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())

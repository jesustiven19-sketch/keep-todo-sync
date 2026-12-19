"""Una pasada desde GitHub Actions.

Lee los ajustes de config.env y las claves de los "secrets" del repositorio,
usa la carpeta state/ (restaurada desde la caché de Actions) cifrada con STATE_KEY,
y le dice al workflow si hay que guardar la caché.
"""

import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from sync import Config, EncryptedStore, run_once  # noqa: E402

ROOT = os.path.dirname(HERE)


def load_config_env(path: str) -> None:
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    load_config_env(os.path.join(ROOT, "config.env"))
    key = os.environ.get("STATE_KEY", "").strip()
    if not key:
        print("Falta el secret STATE_KEY", file=sys.stderr)
        return 1

    store = EncryptedStore(os.path.join(ROOT, "state"), key)
    try:
        result = run_once(Config.from_env(), store)
    finally:
        # aunque falle algo, si la sesión de Microsoft se renovó hay que guardarla
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a") as f:
                f.write(f"changed={'true' if store.changed else 'false'}\n")

    print(f"Pasados a To Do: {len(result.moved)}")
    # Si falla la conexión con Microsoft, run_once lanza una excepción y el
    # workflow sale en rojo: GitHub te avisa por correo.
    # Los errores de Keep ya se avisan con una tarea en To Do, así que no fallamos por ellos.
    return 0


if __name__ == "__main__":
    sys.exit(main())

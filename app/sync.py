"""Pasa los productos de la lista de la compra de Google Keep a Microsoft To Do.

Una pasada:
  1. Entra en Keep (con el estado guardado, para que la sincronización sea corta).
  2. Busca la lista de la compra y sus productos sin marcar.
  3. Si hay productos nuevos, entra en Microsoft To Do y crea las tareas que falten
     (sin duplicar lo que ya esté pendiente en la lista).
  4. Solo cuando la tarea existe en To Do, borra (o marca) el producto en Keep.
  5. Guarda el estado solo cuando ha cambiado algo, para no gastar operaciones.

Si algo falla a mitad, la siguiente pasada lo repite sin duplicar.
"""

from __future__ import annotations

import gzip
import json
import logging
import os
import time
import unicodedata
from dataclasses import dataclass, field

import gkeepapi
import gkeepapi.exception
import msal
import requests

log = logging.getLogger("keep-todo-sync")

GRAPH = "https://graph.microsoft.com/v1.0"
MS_AUTHORITY = "https://login.microsoftonline.com/consumers"
MS_SCOPES = ["Tasks.ReadWrite"]
# App pública oficial de Microsoft ("Microsoft Graph Command Line Tools"): no hay que registrar nada.
MS_DEFAULT_CLIENT_ID = "14d82eec-204b-4c2f-b7e8-296a70dab67e"
KEEP_STATE_MAX_AGE = 24 * 3600  # guarda el estado de Keep al menos una vez al día
REAUTH_TASK_TITLE = "⚠️ Reconectar Google Keep (sincronización de la compra)"


# --------------------------------------------------------------------------- #
# Configuración
# --------------------------------------------------------------------------- #
@dataclass
class Config:
    google_email: str
    keep_master_token: str
    keep_device_id: str | None
    keep_list_titles: list[str]
    keep_action: str  # "delete" o "check"
    ms_client_id: str
    ms_list_name: str
    dry_run: bool = False

    @classmethod
    def from_env(cls) -> "Config":
        def need(name: str) -> str:
            value = os.environ.get(name, "").strip()
            if not value:
                raise RuntimeError(f"Falta la variable de entorno {name}")
            return value

        titles = os.environ.get("KEEP_LIST_TITLES", "Mi lista de la compra,Lista de la compra,Compras,Shopping,Shopping list")
        action = os.environ.get("KEEP_ACTION", "delete").strip().lower()
        if action not in ("delete", "check"):
            raise RuntimeError("KEEP_ACTION tiene que ser 'delete' o 'check'")
        return cls(
            google_email=need("GOOGLE_EMAIL"),
            keep_master_token=need("KEEP_MASTER_TOKEN"),
            keep_device_id=os.environ.get("KEEP_DEVICE_ID", "").strip() or None,
            keep_list_titles=[t.strip() for t in titles.split(",") if t.strip()],
            keep_action=action,
            ms_client_id=os.environ.get("MS_CLIENT_ID", "").strip() or MS_DEFAULT_CLIENT_ID,
            ms_list_name=need("MS_LIST_NAME"),
            dry_run=os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes"),
        )


# --------------------------------------------------------------------------- #
# Almacén de estado: Cloud Storage en la nube, una carpeta en local
# --------------------------------------------------------------------------- #
class Store:
    def read(self, name: str) -> bytes | None: ...
    def write(self, name: str, data: bytes) -> None: ...
    def updated_at(self, name: str) -> float | None: ...


class LocalStore(Store):
    def __init__(self, folder: str):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)

    def _path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def read(self, name):
        try:
            with open(self._path(name), "rb") as f:
                return f.read()
        except FileNotFoundError:
            return None

    def write(self, name, data):
        path = self._path(name)
        with open(path + ".tmp", "wb") as f:
            f.write(data)
        os.replace(path + ".tmp", path)
        os.chmod(path, 0o600)

    def updated_at(self, name):
        try:
            return os.path.getmtime(self._path(name))
        except FileNotFoundError:
            return None


class EncryptedStore(Store):
    """Carpeta local con los archivos cifrados (para la caché de GitHub Actions).

    Lleva la cuenta de si algo cambió, para guardar la caché solo cuando hace falta.
    """

    def __init__(self, folder: str, key: str):
        from cryptography.fernet import Fernet

        self.inner = LocalStore(folder)
        self.fernet = Fernet(key.encode())
        self.changed = False

    def read(self, name):
        raw = self.inner.read(name + ".enc")
        if raw is None:
            return None
        try:
            return self.fernet.decrypt(raw)
        except Exception:
            log.warning("No pude descifrar %s (¿cambió STATE_KEY?); lo ignoro", name)
            return None

    def write(self, name, data):
        self.inner.write(name + ".enc", self.fernet.encrypt(data))
        self.changed = True

    def updated_at(self, name):
        return self.inner.updated_at(name + ".enc")


class GcsStore(Store):
    def __init__(self, bucket: str):
        from google.cloud import storage  # solo hace falta en la nube

        self.bucket = storage.Client().bucket(bucket)
        self._meta: dict[str, float] = {}

    def read(self, name):
        blob = self.bucket.blob(name)
        try:
            data = blob.download_as_bytes()
        except Exception as exc:  # NotFound u otros
            if exc.__class__.__name__ == "NotFound":
                return None
            raise
        if blob.updated:
            self._meta[name] = blob.updated.timestamp()
        return data

    def write(self, name, data):
        self.bucket.blob(name).upload_from_string(data)
        self._meta[name] = time.time()

    def updated_at(self, name):
        return self._meta.get(name)


# --------------------------------------------------------------------------- #
# Utilidades de texto
# --------------------------------------------------------------------------- #
_ARTICLES = ("un ", "una ", "unos ", "unas ")


def tidy(text: str) -> str:
    """'  un aceite de oliva ' -> 'Aceite de oliva' (el Asistente suele añadir 'un/una')."""
    text = " ".join(text.split())
    low = text.casefold()
    for art in _ARTICLES:
        if low.startswith(art) and len(text) > len(art):
            text = text[len(art):]
            break
    return text[:1].upper() + text[1:] if text else text


def key(text: str) -> str:
    """Clave para comparar sin mayúsculas ni tildes: 'Plátanos' == 'platanos'."""
    text = unicodedata.normalize("NFKD", " ".join(text.split()).casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


# --------------------------------------------------------------------------- #
# Microsoft To Do
# --------------------------------------------------------------------------- #
class MsAuthError(RuntimeError):
    pass


class TodoClient:
    TOKEN_FILE = "ms_token_cache.json"

    def __init__(self, cfg: Config, store: Store):
        self.cfg = cfg
        self.store = store
        self.cache = msal.SerializableTokenCache()
        raw = store.read(self.TOKEN_FILE)
        if raw:
            self.cache.deserialize(raw.decode())
        elif os.environ.get("MS_TOKEN_CACHE_INIT"):
            # primera vez: la sesión que se creó en la configuración
            self.cache.deserialize(os.environ["MS_TOKEN_CACHE_INIT"])
            self.cache.has_state_changed = True
        self.app = msal.PublicClientApplication(
            cfg.ms_client_id, authority=MS_AUTHORITY, token_cache=self.cache
        )
        self.session = requests.Session()
        self._list_id: str | None = None

    def _token(self) -> str:
        accounts = self.app.get_accounts()
        if not accounts:
            raise MsAuthError("No hay sesión de Microsoft guardada. Repite el inicio de sesión de Microsoft.")
        result = self.app.acquire_token_silent(MS_SCOPES, account=accounts[0])
        if not result or "access_token" not in result:
            detail = (result or {}).get("error_description", "sin detalle")
            raise MsAuthError(f"La sesión de Microsoft ha caducado: {detail}")
        return result["access_token"]

    def save_cache(self) -> None:
        if self.cache.has_state_changed:
            self.store.write(self.TOKEN_FILE, self.cache.serialize().encode())
            self.cache.has_state_changed = False

    def _call(self, method: str, url: str, **kw) -> dict:
        for attempt in range(3):
            resp = self.session.request(
                method, url, headers={"Authorization": f"Bearer {self._token()}"}, timeout=20, **kw
            )
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(int(resp.headers.get("Retry-After", 2 * (attempt + 1))))
                continue
            if resp.status_code == 401:
                raise MsAuthError(f"Microsoft rechazó el acceso: {resp.text[:200]}")
            resp.raise_for_status()
            return resp.json() if resp.content else {}
        raise RuntimeError("Microsoft no respondió tras varios intentos")

    def _pages(self, url: str):
        while url:
            data = self._call("GET", url)
            yield from data.get("value", [])
            url = data.get("@odata.nextLink")

    def list_names(self) -> list[str]:
        return [l["displayName"] for l in self._pages(f"{GRAPH}/me/todo/lists")]

    def list_id(self) -> str:
        if self._list_id:
            return self._list_id
        wanted = key(self.cfg.ms_list_name)
        for lst in self._pages(f"{GRAPH}/me/todo/lists"):
            if key(lst["displayName"]) == wanted:
                self._list_id = lst["id"]
                return self._list_id
        raise RuntimeError(f"No encuentro la lista '{self.cfg.ms_list_name}' en Microsoft To Do")

    def open_titles(self) -> set[str]:
        """Claves de las tareas pendientes (no completadas) de la lista."""
        base = f"{GRAPH}/me/todo/lists/{self.list_id()}/tasks"
        tasks = list(self._pages(base))
        return {key(t.get("title", "")) for t in tasks if t.get("status") != "completed"}

    def add(self, title: str, note: str | None = None) -> None:
        body: dict = {"title": title}
        if note:
            body["body"] = {"content": note, "contentType": "text"}
        if self.cfg.dry_run:
            log.info("[prueba] crearía una tarea en To Do")
            return
        self._call("POST", f"{GRAPH}/me/todo/lists/{self.list_id()}/tasks", json=body)


# --------------------------------------------------------------------------- #
# Google Keep
# --------------------------------------------------------------------------- #
class KeepSource:
    STATE_FILE = "keep_state.json.gz"

    def __init__(self, cfg: Config, store: Store):
        self.cfg = cfg
        self.store = store
        self.keep = gkeepapi.Keep()

    def login(self) -> None:
        state = None
        raw = self.store.read(self.STATE_FILE)
        if raw:
            try:
                state = json.loads(gzip.decompress(raw))
            except Exception:
                log.warning("Estado de Keep ilegible; hago una sincronización completa")
        try:
            self.keep.authenticate(
                self.cfg.google_email, self.cfg.keep_master_token, state=state, device_id=self.cfg.keep_device_id
            )
        except gkeepapi.exception.ResyncRequiredException:
            log.info("Keep pidió sincronizar de cero")
            self.keep = gkeepapi.Keep()
            self.keep.authenticate(
                self.cfg.google_email, self.cfg.keep_master_token, device_id=self.cfg.keep_device_id
            )

    def list_titles(self) -> list[str]:
        return [n.title for n in self.keep.all() if isinstance(n, gkeepapi.node.List) and not n.trashed]

    def shopping_list(self):
        wanted = [key(t) for t in self.cfg.keep_list_titles]
        candidates = [
            n
            for n in self.keep.all()
            if isinstance(n, gkeepapi.node.List) and not n.trashed and not n.archived and key(n.title) in wanted
        ]
        if not candidates:
            return None
        # Si hay varias con el mismo nombre, la que se tocó más recientemente.
        return max(candidates, key=lambda n: n.timestamps.updated)

    def save_state(self, force: bool) -> None:
        last = self.store.updated_at(self.STATE_FILE)
        if force or last is None or time.time() - last > KEEP_STATE_MAX_AGE:
            self.store.write(self.STATE_FILE, gzip.compress(json.dumps(self.keep.dump()).encode()))


# --------------------------------------------------------------------------- #
# Una pasada completa
# --------------------------------------------------------------------------- #
@dataclass
class Result:
    moved: list[str] = field(default_factory=list)
    skipped_duplicates: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    keep: object = None
    keep_login_failed: bool = False

    def as_dict(self) -> dict:
        return {"moved": self.moved, "duplicates": self.skipped_duplicates, "errors": self.errors}


def _notify_keep_problem(cfg: Config, store: Store, reason: str) -> None:
    """Deja una tarea de aviso en To Do (una sola vez) si Keep deja de funcionar."""
    try:
        todo = TodoClient(cfg, store)
        if key(REAUTH_TASK_TITLE) not in todo.open_titles():
            todo.add(
                REAUTH_TASK_TITLE,
                "La sincronización no puede leer tu lista de Google Keep. "
                "Repite el paso 'Conectar Google' de la guía (unos 2 minutos). "
                f"Detalle técnico: {reason[:300]}",
            )
        todo.save_cache()
    except Exception as exc:  # no queremos tapar el error original
        log.error("Tampoco pude avisar en To Do: %s", exc)


def run_once(cfg: Config, store: Store, keep: "KeepSource | None" = None) -> Result:
    """Una pasada. Si se le pasa una sesión de Keep ya abierta, la reutiliza (solo sincroniza)
    en vez de volver a iniciar sesión: así Google ve muchos menos inicios de sesión."""
    result = Result()

    if keep is not None and getattr(keep, "logged_in", False):
        try:
            keep.keep.sync()
        except Exception as exc:
            log.warning("La sesión de Keep caducó (%s); vuelvo a entrar", exc.__class__.__name__)
            keep.logged_in = False
    if keep is None:
        keep = KeepSource(cfg, store)
    result.keep = keep
    if not getattr(keep, "logged_in", False):
        try:
            keep.login()
            keep.logged_in = True
        except (gkeepapi.exception.LoginException, gkeepapi.exception.BrowserLoginRequiredException) as exc:
            log.error("No pude entrar en Google Keep: %s", exc)
            _notify_keep_problem(cfg, store, str(exc))
            result.errors.append(f"keep_login: {exc}")
            result.keep_login_failed = True
            return result

    note = keep.shopping_list()
    if note is None:
        # (repositorio público: no se escriben nombres de listas en el registro)
        msg = f"No encuentro la lista de la compra en Keep ({len(keep.list_titles())} listas revisadas)"
        log.error(msg)
        result.errors.append(msg)
        keep.save_state(force=False)
        return result

    pending = [item for item in note.unchecked if item.text and item.text.strip()]
    if not pending:
        keep.save_state(force=False)
        return result

    todo = TodoClient(cfg, store)
    try:
        existing = todo.open_titles()
        for item in pending:
            title = tidy(item.text)
            try:
                if key(title) in existing:
                    result.skipped_duplicates.append(title)
                else:
                    todo.add(title)
                    existing.add(key(title))
                    result.moved.append(title)
            except Exception as exc:
                log.error("No pude crear un producto en To Do: %s", exc)
                result.errors.append(f"todo_add: {exc}")
                continue  # lo dejo en Keep y se reintenta en la próxima pasada
            if not cfg.dry_run:
                if cfg.keep_action == "delete":
                    item.delete()
                else:
                    item.checked = True
    finally:
        todo.save_cache()

    if not cfg.dry_run:
        keep.keep.sync()
    keep.save_state(force=not cfg.dry_run)
    log.info("Pasada terminada: %d pasados, %d repetidos, %d errores",
             len(result.moved), len(result.skipped_duplicates), len(result.errors))
    return result

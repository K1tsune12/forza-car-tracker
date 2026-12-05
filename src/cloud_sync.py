"""
Cloud sync through a secret GitHub Gist (standard library only).

Every device (the desktop app, the Decky plugin) keeps its own files and, per
car, the time its owned state or tags last changed (tracker_data changes_*.json).
A sync pulls the gist's JSON, merges it with the local state car by car (the
newest change wins; on a tie an owned mark and tags are kept, never dropped),
saves the result locally and pushes it back when it differs.

The gist is found by its file name, so a second device only needs the token.
Each push is a gist revision, which doubles as a history / backup.

Preferences that make sense on every device (language, theme, filters...) sync
too, key by key with the same newest-wins rule. A device that has no use for
them (the Decky plugin) passes them through untouched.

After every sync that changed something, a copy of the merged document is kept
in a local backups folder (the newest BACKUP_KEEP), so nothing depends on
GitHub alone.

Gist file format (one file, FILE_NAME):
  {"format": 1, "app": "forza-car-tracker", "updated": <unix>, "device": "<name>",
   "games": {"fh6": {"owned": {"<car id>": [true, <unix>]},
                     "tags":  {"<car id>": [["tag", ...], <unix>]}}},
   "settings": {"<key>": [<value>, <unix>]}}
"""

import hashlib
import hmac
import http.client
import json
import os
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.request

from tracker_data import GAME_ORDER, app_dir, _read_json, _write_json

FILE_NAME = "forza-car-tracker-sync.json"
GIST_DESCRIPTION = "Forza Car Tracker sync (owned cars and tags)"
API = "https://api.github.com"
TOKEN_URL = ("https://github.com/settings/tokens/new?scopes=gist"
             "&description=Forza%20Car%20Tracker")
FORMAT = 1
AUTO_INTERVAL = 300        # seconds between background syncs
CHANGE_DELAY = 8           # seconds to wait after a local change before syncing
BACKUP_KEEP = 20           # local copies of the synced document to keep
BACKUP_PREFIX = "forza-sync-"


class SyncError(Exception):
    """A sync step failed; `kind` is a short machine-readable reason."""

    def __init__(self, kind, detail=""):
        super().__init__(detail or kind)
        self.kind = kind          # "auth", "network", "github", "format", "internal"
        self.detail = detail


# ----------------------------------------------------------------------------
# Token at rest: Windows DPAPI (tied to this Windows user); elsewhere sealed with a
# key derived from the machine id, so a copy of the file is useless on another
# machine; plain text (chmod 600) only if neither is available
# ----------------------------------------------------------------------------
def _dpapi(data, protect):
    import ctypes  # pylint: disable=import-outside-toplevel
    from ctypes import wintypes  # pylint: disable=import-outside-toplevel

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    crypt32 = ctypes.windll.crypt32
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
        raise OSError("DPAPI failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)


MACHINE_ID_FILES = ("/etc/machine-id", "/var/lib/dbus/machine-id")


def _machine_secret():
    for path in MACHINE_ID_FILES:
        try:
            with open(path, encoding="ascii") as f:
                mid = f.read().strip()
        except (OSError, ValueError):
            continue
        if mid:
            return mid.encode()
    return b""


def _machine_keys(secret, salt):
    key = hashlib.pbkdf2_hmac("sha256", b"forza-car-tracker\0" + secret, salt, 100_000, 64)
    return key[:32], key[32:]


def _keystream(key, nonce, size):
    """HMAC-SHA256 in counter mode."""
    out = bytearray()
    counter = 0
    while len(out) < size:
        out += hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:size])


def machine_seal(data, secret=None):
    """Encrypt and authenticate bytes with a key derived from the machine id."""
    secret = _machine_secret() if secret is None else secret
    if not secret:
        raise OSError("no machine id")
    salt, nonce = os.urandom(16), os.urandom(16)
    enc_key, mac_key = _machine_keys(secret, salt)
    body = bytes(a ^ b for a, b in zip(data, _keystream(enc_key, nonce, len(data))))
    tag = hmac.new(mac_key, salt + nonce + body, hashlib.sha256).digest()
    return (salt + nonce + tag + body).hex()


def machine_open(sealed, secret=None):
    """Reverse machine_seal; raises ValueError on another machine or a damaged file."""
    secret = _machine_secret() if secret is None else secret
    raw = bytes.fromhex(sealed)
    if not secret or len(raw) < 64:
        raise ValueError("cannot open")
    salt, nonce, tag, body = raw[:16], raw[16:32], raw[32:64], raw[64:]
    enc_key, mac_key = _machine_keys(secret, salt)
    if not hmac.compare_digest(tag, hmac.new(mac_key, salt + nonce + body,
                                             hashlib.sha256).digest()):
        raise ValueError("cannot open")
    return bytes(a ^ b for a, b in zip(body, _keystream(enc_key, nonce, len(body))))


def protect_token(token):
    if not token:
        return {}
    if sys.platform == "win32":
        try:
            return {"dpapi": _dpapi(token.encode(), True).hex()}
        except (OSError, AttributeError, ValueError):
            pass
    else:
        try:
            return {"machine": machine_seal(token.encode())}
        except (OSError, ValueError):
            pass
    return {"plain": token}


def unprotect_token(stored):
    if not isinstance(stored, dict):
        return ""
    if stored.get("dpapi") and sys.platform == "win32":
        try:
            return _dpapi(bytes.fromhex(stored["dpapi"]), False).decode()
        except (OSError, AttributeError, ValueError):
            return ""
    if stored.get("machine"):
        try:
            return machine_open(stored["machine"]).decode()
        except (ValueError, UnicodeDecodeError):
            return ""
    return stored.get("plain", "") or ""


# ----------------------------------------------------------------------------
# GitHub Gist client
# ----------------------------------------------------------------------------
def _ssl_context():
    try:
        import certifi  # pylint: disable=import-outside-toplevel
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs():
        for path in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
            if os.path.exists(path):
                ctx.load_verify_locations(path)
                break
    return ctx


class GistClient:
    """The four Gist API calls the sync needs."""

    def __init__(self, token, api=API, timeout=20):
        self.token = token
        self.api = api.rstrip("/")
        self.timeout = timeout
        self._ctx = _ssl_context() if self.api.startswith("https:") else None

    def _request(self, method, path, body=None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.api + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "forza-car-tracker",
            "Content-Type": "application/json",
        })
        try:
            with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
                raw = r.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise SyncError("auth", f"GitHub said {exc.code}") from exc
            raise SyncError("github", f"GitHub said {exc.code}") from exc
        except (urllib.error.URLError, OSError, TimeoutError, http.client.HTTPException) as exc:
            raise SyncError("network", str(getattr(exc, "reason", exc))) from exc
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError as exc:
            raise SyncError("github", "bad JSON from GitHub") from exc

    def user(self):
        return self._request("GET", "/user")

    def find_gist(self):
        """The id of the user's gist holding FILE_NAME, or None."""
        for page in range(1, 11):
            gists = self._request("GET", f"/gists?per_page=100&page={page}")
            if not isinstance(gists, list):
                break
            for g in gists:
                if FILE_NAME in (g.get("files") or {}):
                    return g.get("id")
            if len(gists) < 100:
                break
        return None

    def create_gist(self, content):
        g = self._request("POST", "/gists", {
            "description": GIST_DESCRIPTION, "public": False,
            "files": {FILE_NAME: {"content": content}}})
        return g.get("id")

    def read_gist(self, gist_id):
        """The sync file's text, or None if the gist no longer has it."""
        g = self._request("GET", f"/gists/{gist_id}")
        f = (g.get("files") or {}).get(FILE_NAME)
        if not f:
            return None
        if f.get("truncated") and f.get("raw_url"):
            req = urllib.request.Request(f["raw_url"], headers={"User-Agent": "forza-car-tracker"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout, context=self._ctx) as r:
                    return r.read().decode("utf-8")
            except (urllib.error.URLError, OSError, http.client.HTTPException) as exc:
                raise SyncError("network", str(exc)) from exc
            except UnicodeDecodeError as exc:
                raise SyncError("format", "the gist file is not text") from exc
        return f.get("content", "")

    def update_gist(self, gist_id, content):
        self._request("PATCH", f"/gists/{gist_id}", {"files": {FILE_NAME: {"content": content}}})


# ----------------------------------------------------------------------------
# Merge (pure functions, easy to test)
# ----------------------------------------------------------------------------
def local_entries(gd):
    """A game's local state as {"owned": {id: [bool, ts]}, "tags": {id: [list, ts]}}.
    Cars never touched and not owned are left out (they mean "not owned")."""
    owned_ts, tags_ts = gd.changes["owned"], gd.changes["tags"]
    owned = {}
    for cid in set(gd.owned) | set(owned_ts):
        owned[cid] = [cid in gd.owned, owned_ts.get(cid, 0)]
    tags = {}
    for cid in set(gd.tags) | set(tags_ts):
        tags[cid] = [sorted(gd.tags.get(cid, ())), tags_ts.get(cid, 0)]
    return {"owned": owned, "tags": tags}


def _clean(part, is_tags):
    out = {}
    if not isinstance(part, dict):
        return out
    for cid, rec in part.items():
        if not (isinstance(rec, list) and len(rec) == 2 and isinstance(rec[1], (int, float))):
            continue
        if is_tags:
            if isinstance(rec[0], list):
                out[str(cid)] = [sorted({str(t) for t in rec[0] if str(t).strip()}), rec[1]]
        else:
            out[str(cid)] = [bool(rec[0]), rec[1]]
    return out


def merge_part(local, remote, is_tags):
    """Merge one {id: [value, ts]} map: newest ts wins; on a tie keep the mark."""
    merged = dict(remote)
    for cid, (lval, lts) in local.items():
        if cid not in merged:
            merged[cid] = [lval, lts]
            continue
        rval, rts = merged[cid]
        if lts > rts:
            merged[cid] = [lval, lts]
        elif lts == rts:
            if is_tags:
                merged[cid] = [sorted(set(lval) | set(rval)), lts]
            else:
                merged[cid] = [bool(lval or rval), lts]
    return merged


def merge_game(local, remote):
    remote = remote if isinstance(remote, dict) else {}
    return {"owned": merge_part(local["owned"], _clean(remote.get("owned"), False), False),
            "tags": merge_part(local["tags"], _clean(remote.get("tags"), True), True)}


def apply_merged(gd, merged):
    """Turn merged entries back into a GameData state; True if it changed anything.
    Caller holds gd.lock. Ids this car list doesn't know are kept if they were
    already in the local files (a renamed car or an older list never loses a mark)
    and are not added from the cloud (they stay in the gist either way)."""
    def keep(cid):
        return cid in gd.car_by_id or cid in gd.owned or cid in gd.tags

    owned = {cid for cid, (v, _ts) in merged["owned"].items() if v and keep(cid)}
    tags = {cid: set(v) for cid, (v, _ts) in merged["tags"].items() if v and keep(cid)}
    changes = {"owned": {cid: ts for cid, (_v, ts) in merged["owned"].items() if ts},
               "tags": {cid: ts for cid, (_v, ts) in merged["tags"].items() if ts}}
    with gd.lock:
        same = (owned == set(gd.owned) and tags == {k: set(v) for k, v in gd.tags.items()}
                and changes == gd.changes)
        if same:
            return False
        gd.replace_state(owned, tags, changes)
    return True


def _plain(value):
    """A JSON round trip, so tuples and lists (etc.) compare equal."""
    return json.loads(json.dumps(value))


def clean_settings(part):
    if not isinstance(part, dict):
        return {}
    return {str(k): [rec[0], rec[1]] for k, rec in part.items()
            if isinstance(rec, list) and len(rec) == 2 and isinstance(rec[1], (int, float))}


def merge_settings(local, remote):
    """Merge {key: [value, ts]} maps: the newest ts wins, a tie keeps the remote value."""
    merged = dict(remote)
    for key, (lval, lts) in local.items():
        if key not in merged or lts > merged[key][1]:
            merged[key] = [lval, lts]
    return merged


def stamp_settings(current, seen, now=None, fresh=False):
    """Give each local preference a change time: unchanged since the last sync keeps
    its time, changed (or new since then) gets now. On a device that never synced
    (fresh=True) unknown ones get 1, older than anything in the gist, so a fresh
    install never overrides the cloud."""
    now = time.time() if now is None else now
    out = {}
    for key, value in current.items():
        value = _plain(value)
        old = seen.get(key)
        if isinstance(old, list) and len(old) == 2:
            out[key] = [value, old[1] if _plain(old[0]) == value else now]
        else:
            out[key] = [value, 1 if fresh else now]
    return out


def _canonical(games, settings=None):
    """Stable text for comparing documents (ignores 'updated' / 'device')."""
    return json.dumps({"games": games, "settings": settings or {}},
                      sort_keys=True, separators=(",", ":"))


# ----------------------------------------------------------------------------
# Sync service
# ----------------------------------------------------------------------------
class CloudSync:
    """Owns the token and gist id, syncs on demand and in the background."""

    def __init__(self, store, state_path=None, api=API, device=None, backup_dir=None):
        self.store = store
        self.api = api
        self.device = device or socket.gethostname() or "device"
        self.state_path = state_path or os.path.join(app_dir(), "cloud_sync.json")
        self.backup_dir = backup_dir or os.path.join(os.path.dirname(self.state_path),
                                                     "backups")
        raw = _read_json(self.state_path, {})
        raw = raw if isinstance(raw, dict) else {}
        self.token = unprotect_token(raw.get("token"))
        upgrade = bool(self.token and isinstance(raw.get("token"), dict)
                       and "plain" in raw["token"])
        self.gist_id = raw.get("gist_id") or ""
        self.login = raw.get("login") or ""
        self.last_sync = float(raw.get("last_sync") or 0)
        self._seen = clean_settings(raw.get("settings_seen"))  # as of the last sync
        # Synced preferences: settings_get() -> {key: value} for the keys this device
        # has; settings_apply({key: value}) gets the ones the cloud changed;
        # settings_keys lists every key this device syncs (saved here or not yet).
        # All unset = this device keeps the gist's preferences as they are.
        self.settings_get = None
        self.settings_apply = None
        self.settings_keys = ()
        if upgrade and "plain" not in protect_token(self.token):
            self._save()           # a token saved in plain text gets encrypted
        self.last_error = ""
        self.busy = False
        self.timeout = 20          # seconds per GitHub request
        self.on_applied = None     # callback after a sync changed local data
        self._lock = threading.Lock()
        self._sync_lock = threading.Lock()   # one sync at a time
        self._save_lock = threading.Lock()   # cloud_sync.json writers
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self._applying = False
        self._due = 0.0
        self._dirty = False        # local changes not pushed yet
        store.listeners.append(self._on_store_change)

    # ---- state ----
    @property
    def connected(self):
        return bool(self.token and self.gist_id)

    def gist_url(self):
        return f"https://gist.github.com/{self.gist_id}" if self.gist_id else ""

    def _save(self):
        with self._save_lock:
            _write_json(self.state_path, {"token": protect_token(self.token),
                                          "gist_id": self.gist_id, "login": self.login,
                                          "last_sync": self.last_sync,
                                          "settings_seen": self._seen})
        if sys.platform != "win32":
            try:
                os.chmod(self.state_path, 0o600)
            except OSError:
                pass

    def status(self):
        return {"connected": self.connected, "login": self.login, "gist_id": self.gist_id,
                "gist_url": self.gist_url(), "last_sync": self.last_sync,
                "error": self.last_error, "busy": self.busy}

    # ---- connect / disconnect ----
    def connect(self, token):
        """Check the token, find (or create) the sync gist, then sync. Raises SyncError."""
        token = (token or "").strip()
        if not token:
            raise SyncError("auth", "empty token")
        client = GistClient(token, self.api, self.timeout)
        login = (client.user() or {}).get("login", "")
        gist_id = client.find_gist()
        if not gist_id:
            gist_id = client.create_gist(self._document_text(self._local_games(),
                                                             self._local_settings()))
        with self._lock:
            self.token, self.gist_id, self.login = token, gist_id, login
            self.last_error = ""
            self._save()
        self.sync_now()
        return self.status()

    def disconnect(self):
        """Forget the token on this device (the gist stays on GitHub)."""
        with self._lock:
            self.token, self.gist_id, self.login = "", "", ""
            self.last_error = ""
            self._save()

    # ---- sync ----
    def _local_games(self):
        games = {}
        for key in GAME_ORDER:
            gd = self.store.game(key)
            with gd.lock:
                games[key] = local_entries(gd)
        return games

    def _local_settings(self):
        """This device's synced preferences with change times, or None if it has none."""
        if not self.settings_get:
            return None
        try:
            current = self.settings_get() or {}
        except Exception:  # pylint: disable=broad-except
            return None
        return stamp_settings(current, self._seen, fresh=not self.last_sync)

    def settings_pending(self):
        """True if a synced preference changed here since the last sync."""
        local = self._local_settings()
        return bool(local) and any(
            rec[1] > 1 and self._seen.get(k, [None, 0])[1] != rec[1] for k, rec in local.items())

    def _document_text(self, games, settings=None):
        doc = {"format": FORMAT, "app": "forza-car-tracker",
               "updated": int(time.time()), "device": self.device, "games": games}
        if settings:
            doc["settings"] = settings
        return json.dumps(doc, ensure_ascii=False, separators=(",", ":"))

    # ---- local backups ----
    def backups(self):
        """Backup file paths, newest first."""
        try:
            names = [n for n in os.listdir(self.backup_dir)
                     if n.startswith(BACKUP_PREFIX) and n.endswith(".json")]
        except OSError:
            return []
        return [os.path.join(self.backup_dir, n) for n in sorted(names, reverse=True)]

    def _backup(self, games, settings):
        """Keep a local copy of the synced document when it differs from the newest one."""
        canon = _canonical(games, settings)
        existing = self.backups()
        if existing:
            last = _read_json(existing[0], {})
            if isinstance(last, dict) and _canonical(last.get("games") or {},
                                                     last.get("settings")) == canon:
                return None
        os.makedirs(self.backup_dir, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = os.path.join(self.backup_dir, f"{BACKUP_PREFIX}{stamp}.json")
        n = 1
        while os.path.exists(path):
            n += 1
            path = os.path.join(self.backup_dir, f"{BACKUP_PREFIX}{stamp}-{n}.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(self._document_text(games, settings))
        for old in self.backups()[BACKUP_KEEP:]:
            try:
                os.remove(old)
            except OSError:
                pass
        return path

    def sync_now(self):
        """Pull, merge, save locally, push if needed. Returns True if local data changed.
        Raises SyncError only (anything unexpected becomes kind "internal")."""
        if not self.connected:
            raise SyncError("auth", "not connected")
        with self._sync_lock:
            with self._lock:
                self.busy = True
                self._dirty = False
            try:
                changed = self._sync_once()
                self.last_error = ""
                self.last_sync = time.time()
                self._save()
                return changed
            except SyncError as exc:
                self.last_error = exc.kind
                self._dirty = True
                raise
            except Exception as exc:  # pylint: disable=broad-except
                self.last_error = "internal"
                self._dirty = True
                raise SyncError("internal", f"{type(exc).__name__}: {exc}") from exc
            finally:
                self.busy = False

    def _sync_once(self):
        client = GistClient(self.token, self.api, self.timeout)
        text = client.read_gist(self.gist_id)
        if text is None:                       # the file or gist was removed: start over
            self.gist_id = client.find_gist() or client.create_gist(
                self._document_text(self._local_games(), self._local_settings()))
            text = client.read_gist(self.gist_id) or "{}"
        try:
            doc = json.loads(text) if text.strip() else {}
        except ValueError as exc:
            raise SyncError("format", "the gist file is not valid JSON") from exc
        try:
            version = int((doc.get("format") if isinstance(doc, dict) else 0) or FORMAT)
        except (TypeError, ValueError):
            version = FORMAT + 1
        if not isinstance(doc, dict) or version > FORMAT:
            raise SyncError("format", "made by a newer version")
        remote_games = doc.get("games") if isinstance(doc.get("games"), dict) else {}

        merged_games = dict(remote_games)      # keep games this device doesn't know
        local_changed = False
        for key in GAME_ORDER:
            gd = self.store.game(key)
            # snapshot, merge and apply under one lock, so a mark made at the same
            # moment (UI, web, plugin) is never overwritten
            with gd.lock:
                merged = merge_game(local_entries(gd), remote_games.get(key))
                merged_games[key] = merged
                self._applying = True
                try:
                    if apply_merged(gd, merged):
                        local_changed = True
                finally:
                    self._applying = False
        if local_changed:
            self._applying = True
            try:
                self.store.bump()
            finally:
                self._applying = False
            if self.on_applied:
                self.on_applied()

        remote_settings = clean_settings(doc.get("settings"))
        local_settings = self._local_settings()
        if local_settings is None:
            merged_settings = remote_settings
        else:
            merged_settings = merge_settings(local_settings, remote_settings)
            mine = set(local_settings) | set(self.settings_keys)
            incoming = {k: rec[0] for k, rec in merged_settings.items()
                        if k in mine and (k not in local_settings
                                          or _plain(rec[0]) != local_settings[k][0])}
            seen = {k: v for k, v in merged_settings.items() if k in mine}
            if incoming and self.settings_apply:
                if self.settings_apply(incoming) is False:
                    # not applied (the app is closing): remember the local values, so
                    # the cloud's newer ones still win on the next start
                    for k in incoming:
                        if k in local_settings:
                            seen[k] = local_settings[k]
                        else:
                            seen.pop(k, None)
                else:
                    local_changed = True
            self._seen = seen

        if _canonical(merged_games, merged_settings) != _canonical(remote_games,
                                                                   remote_settings):
            client.update_gist(self.gist_id, self._document_text(merged_games,
                                                                 merged_settings))
        try:
            self._backup(merged_games, merged_settings)
        except OSError:
            pass
        return local_changed

    # ---- background ----
    def _on_store_change(self, _version):
        if not self._applying and self.connected:
            self._dirty = True
            self._due = time.time() + CHANGE_DELAY
            self._wake.set()

    def request_sync(self):
        """Ask the background thread to sync soon."""
        self._due = time.time()
        self._wake.set()

    def start(self):
        if self._thread:
            return
        self._stop.clear()
        self._due = time.time() + 2            # first sync shortly after start
        self._thread = threading.Thread(target=self._loop, name="cloud-sync", daemon=True)
        self._thread.start()

    def stop(self, final_sync=False):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(3)
            self._thread = None
        if final_sync and self.connected and (self._dirty or self.settings_pending()):
            try:
                self.sync_now()
            except Exception:  # pylint: disable=broad-except
                pass

    def _loop(self):
        while not self._stop.is_set():
            now = time.time()
            if not self.connected:
                self._due = 0.0                # connect() syncs by itself
                self._wake.wait(60)
                self._wake.clear()
                continue
            if self._due and now >= self._due:
                self._due = 0.0
                try:
                    self.sync_now()
                except Exception:  # pylint: disable=broad-except
                    pass                       # kept in last_error, retried later
                # schedule the next periodic check
                if not self._due:
                    self._due = time.time() + AUTO_INTERVAL
            elif not self._due:
                self._due = now + AUTO_INTERVAL
            wait = max(0.5, min(60.0, (self._due or now + 60) - time.time()))
            self._wake.wait(wait)
            self._wake.clear()

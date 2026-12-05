"""
Data layer shared by the desktop window and the web server: the game registry,
file locations, persistence, and a per-game in-memory store.
"""

import os
import re
import sys
import json
import tempfile
import shutil
import time
import threading
import unicodedata

# Car Class categories in ascending order (the options shown are derived per
# game from its data: FH5 tops out at S2, FH6 at R).
CLASS_CATEGORIES = ["D", "C", "B", "A", "S1", "S2", "R"]
CLASS_RANK = {letter: i for i, letter in enumerate(CLASS_CATEGORIES)}


def norm_text(s):
    """Lowercase and strip accents, for accent-insensitive search / matching."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return s.lower()


# ----------------------------------------------------------------------------
# Paths
# ----------------------------------------------------------------------------
# Project root in dev = the folder above this file's src/ directory.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Hosts other than the desktop app (the Decky plugin) point these elsewhere
# with configure(): where the bundled data lives and where user data is saved.
_RESOURCE_ROOT = None
_DATA_DIR = None
_FROZEN_DIR = None      # cached choice of user-data folder for the .exe


def configure(data_dir=None, resource_root=None):
    """Override the user-data folder and the bundled-resource root."""
    global _DATA_DIR, _RESOURCE_ROOT, SETTINGS_FILE, LEGACY_OWNED_FILE  # pylint: disable=global-statement
    if data_dir:
        _DATA_DIR = data_dir
        os.makedirs(data_dir, exist_ok=True)
    if resource_root:
        _RESOURCE_ROOT = resource_root
    SETTINGS_FILE = os.path.join(app_dir(), "settings.json")
    LEGACY_OWNED_FILE = os.path.join(app_dir(), "owned_cars.json")


def resource_path(relative):
    """Path to a bundled resource, both in dev and inside a PyInstaller exe.

    PyInstaller bundles the data files flat at the root of _MEIPASS, so when
    frozen we look them up by base name; in dev `relative` is a path from the
    project root (e.g. "data/cars.json").
    """
    if _RESOURCE_ROOT:
        return os.path.join(_RESOURCE_ROOT, relative)
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, os.path.basename(relative))
    return os.path.join(PROJECT_ROOT, relative)


def _writable(folder):
    try:
        fd, tmp = tempfile.mkstemp(prefix=".write-test-", dir=folder)
        os.close(fd)
        os.remove(tmp)
        return True
    except OSError:
        return False


def app_dir():
    """Folder for user data: next to the .exe when frozen, else the project root.
    When the .exe sits in a folder it can't write to (Program Files, a protected
    folder), the data goes to %LOCALAPPDATA%\\Forza Car Tracker instead."""
    global _FROZEN_DIR  # pylint: disable=global-statement
    if _DATA_DIR:
        return _DATA_DIR
    if getattr(sys, "frozen", False):
        if _FROZEN_DIR is None:
            folder = os.path.dirname(sys.executable)
            if not _writable(folder):
                alt = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                                   "Forza Car Tracker")
                try:
                    os.makedirs(alt, exist_ok=True)
                    folder = alt
                except OSError:
                    pass
            _FROZEN_DIR = folder
        return _FROZEN_DIR
    return PROJECT_ROOT


SETTINGS_FILE = os.path.join(app_dir(), "settings.json")
# Progress used to live in a single owned_cars.json (FH6 only). It is migrated
# to the per-game owned_fh6.json on first run so nothing is lost.
LEGACY_OWNED_FILE = os.path.join(app_dir(), "owned_cars.json")

# Each supported game is fully independent: its own car list, progress and tags.
GAMES = {
    "fh6": {"label": "Forza Horizon 6", "short": "FH6",
            "cars": "data/cars.json", "owned": "owned_fh6.json"},
    "fh5": {"label": "Forza Horizon 5", "short": "FH5",
            "cars": "data/cars_fh5.json", "owned": "owned_fh5.json"},
}
GAME_ORDER = ["fh6", "fh5"]      # tab order, left to right
DEFAULT_GAME = "fh6"             # loaded on first launch


# ----------------------------------------------------------------------------
# Files
# ----------------------------------------------------------------------------
def _read_json(path, default):
    """Load a JSON file; a missing file gives `default`. A damaged one is copied to
    `<name>.corrupt-<time>` first, so the next save can never destroy the only copy."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except (ValueError, OSError):
        try:
            if os.path.getsize(path) > 0:
                shutil.copy2(path, f"{path}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        except OSError:
            pass
        return default


def _write_json(path, data):
    """Write JSON atomically (temp file, flushed to disk, then replace) so a crash or
    power loss never leaves a truncated file."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(5):        # antivirus / cloud folders can hold the file briefly
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.1 * (attempt + 1))


def load_game_file(game):
    """A game's bundled list: {"headers": [...], "cars": [...], "seasons": [...]}."""
    with open(resource_path(GAMES[game]["cars"]), "r", encoding="utf-8") as f:
        data = json.load(f)
    data.setdefault("seasons", [])
    return data


def owned_path(game):
    """Path to a game's progress file, next to the app."""
    return os.path.join(app_dir(), GAMES[game]["owned"])


def load_owned(game):
    """Owned-car ids for a game (migrates the legacy owned_cars.json to FH6)."""
    path = owned_path(game)
    if (game == DEFAULT_GAME and not os.path.exists(path)
            and os.path.exists(LEGACY_OWNED_FILE)):
        path = LEGACY_OWNED_FILE
    return set(_read_json(path, []))


def save_owned(game, owned):
    """Persist a game's set of owned car ids to its own file."""
    _write_json(owned_path(game), sorted(owned))


def tags_path(game):
    """Path to a game's user-tags file, next to the app."""
    return os.path.join(app_dir(), f"tags_{game}.json")


def load_tags(game):
    """Return {car_id: set(tags)} for a game (empty if none yet)."""
    raw = _read_json(tags_path(game), {})
    if not isinstance(raw, dict):
        return {}
    return {cid: set(tags) for cid, tags in raw.items() if tags}


def save_tags(game, tags):
    """Persist {car_id: iterable of tags} to the game's tags file."""
    _write_json(tags_path(game), {cid: sorted(t) for cid, t in tags.items() if t})


def changes_path(game):
    """Path to a game's change log: when each car's owned state / tags last changed."""
    return os.path.join(app_dir(), f"changes_{game}.json")


def load_changes(game):
    """{"owned": {car_id: unix time}, "tags": {car_id: unix time}} (empty if none)."""
    raw = _read_json(changes_path(game), {})
    out = {"owned": {}, "tags": {}}
    if isinstance(raw, dict):
        for key in out:
            part = raw.get(key)
            if isinstance(part, dict):
                out[key] = {str(k): float(v) for k, v in part.items()
                            if isinstance(v, (int, float))}
    return out


def save_changes(game, changes):
    _write_json(changes_path(game), changes)


def load_settings():
    """Return the saved settings dict (empty if none saved yet)."""
    data = _read_json(SETTINGS_FILE, {})
    return data if isinstance(data, dict) else {}


def save_settings(settings):
    """Persist the settings dict (theme, window, saved views...) to disk.
    A failed write only loses preferences, so it never stops the caller."""
    try:
        _write_json(SETTINGS_FILE, settings)
        return True
    except OSError:
        return False


def parse_class(text):
    """'835 S2' -> (835, 'S2'); missing parts come back as (None, '')."""
    parts = str(text or "").split()
    pi = int(parts[0]) if parts and parts[0].isdigit() else None
    letter = parts[-1] if parts and not parts[-1].isdigit() else ""
    return pi, letter


# ----------------------------------------------------------------------------
# In-memory store
# ----------------------------------------------------------------------------
class GameData:
    """One game's cars (with precomputed search fields), progress and tags."""

    def __init__(self, game, lock):
        self.game = game
        self.label = GAMES[game]["label"]
        self.lock = lock
        data = load_game_file(game)
        self.headers = data["headers"]
        self.seasons = data["seasons"]
        self.season_rank = {s["name"]: i for i, s in enumerate(self.seasons)}
        self.season_by_name = {s["name"]: s for s in self.seasons}
        self.latest_season = self.seasons[-1]["name"] if self.seasons else None
        self.cars = data["cars"]
        for i, c in enumerate(self.cars):
            c["_id"] = (c.get("Car Name", "") + " | " + c.get("Make", "")) or str(i)
            ym = re.match(r"\s*(\d{4})\b", c.get("Car Name", ""))
            c["_year"] = int(ym.group(1)) if ym else None
            c["_pi"], c["_class"] = parse_class(c.get("Car Class"))
            added = c.get("Added", "")
            c["_added_rank"] = self.season_rank.get(added, -1)
            season = self.season_by_name.get(added, {})
            c["_search"] = norm_text(" ".join(
                [str(c.get(h, "")) for h in self.headers]
                + [added, season.get("title", "")]))
        self.car_by_id = {c["_id"]: c for c in self.cars}
        self.owned = load_owned(game)
        self.tags = load_tags(game)
        # when each car last changed here (for merging with other devices)
        self.changes = load_changes(game)

        def distinct(field):
            return sorted({c.get(field, "") for c in self.cars if c.get(field)})

        self.makes = distinct("Make")
        self.countries = distinct("Country")
        self.car_types = distinct("Car Type")
        self.add_ons = distinct("Add-Ons")
        self.coll_tags = sorted({t.strip() for c in self.cars
                                 for t in c.get("Collection", "").split(",")
                                 if t.strip()})
        self.class_cats = sorted({c["_class"] for c in self.cars if c["_class"]},
                                 key=lambda L: CLASS_RANK.get(L, 99))
        self.years = sorted({c["_year"] for c in self.cars if c["_year"]})

    def all_tags(self):
        """Distinct tag names in use, sorted case-insensitively."""
        found = set()
        for t in list(self.tags.values()):
            found |= t
        return sorted(found, key=str.lower)

    def season_label(self, name):
        """'Series 9 · Legendary Explorers' style label for a season name."""
        s = self.season_by_name.get(name)
        if not s:
            return name
        return f"{s['name']} · {s['title']}" if s.get("title") else s["name"]

    def is_new(self, car):
        """True if the car arrived in the most recent season."""
        return bool(self.latest_season) and car.get("Added") == self.latest_season

    def set_owned(self, ids, value):
        """Mark ids owned / not owned; saves and returns True if anything changed."""
        with self.lock:
            changed = False
            now = time.time()
            for cid in ids:
                if cid not in self.car_by_id:
                    continue
                if value and cid not in self.owned:
                    self.owned.add(cid)
                elif not value and cid in self.owned:
                    self.owned.discard(cid)
                else:
                    continue
                self.changes["owned"][cid] = now
                changed = True
            if changed:
                save_owned(self.game, self.owned)
                save_changes(self.game, self.changes)
            return changed

    def apply_tags(self, ids, add, remove):
        """Add/remove tags on every id; saves and returns True if anything changed."""
        with self.lock:
            changed = False
            for cid in ids:
                cur = self.tags.get(cid, set())
                new = (cur | set(add)) - set(remove)
                if new != cur:
                    if new:
                        self.tags[cid] = new
                    else:
                        self.tags.pop(cid, None)
                    self.changes["tags"][cid] = time.time()
                    changed = True
            if changed:
                save_tags(self.game, self.tags)
                save_changes(self.game, self.changes)
            return changed

    def replace_state(self, owned, tags, changes):
        """Adopt a merged state (from cloud sync) and save it (the lock is reentrant)."""
        with self.lock:
            self.owned.clear()
            self.owned.update(owned)
            self.tags.clear()
            self.tags.update({cid: set(t) for cid, t in tags.items() if t})
            self.changes = changes
            save_owned(self.game, self.owned)
            save_tags(self.game, self.tags)
            save_changes(self.game, self.changes)


class DataStore:
    """Lazily loaded GameData per game plus a change counter, so the desktop
    window and the web server see (and announce) each other's edits."""

    def __init__(self):
        self.lock = threading.RLock()
        self._games = {}
        self.version = 0
        self.listeners = []       # called (outside the lock) after every bump

    def game(self, key):
        """The GameData for a game key, loading it on first use."""
        with self.lock:
            if key not in self._games:
                self._games[key] = GameData(key, self.lock)
            return self._games[key]

    def bump(self):
        """Record that progress or tags changed (watchers compare versions)."""
        with self.lock:
            self.version += 1
            version = self.version
        for listener in list(self.listeners):
            try:
                listener(version)
            # a listener's bug must never break saving progress
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        return version

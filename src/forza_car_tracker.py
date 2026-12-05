"""
Forza Horizon - Car Collection Tracker
--------------------------------------
A desktop app to track which cars you own across Forza Horizon games
(one tab per game), with smart search, filters, tags, light / dark themes
and optional access from a phone or browser on the same network.

Run:       python src/forza_car_tracker.py
Build exe: see packaging/build.bat  (PyInstaller)
"""

import os
import re
import sys
import time
import queue
import ctypes
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import car_query
from tracker_data import (GAMES, GAME_ORDER, DEFAULT_GAME, DataStore,
                          resource_path, app_dir, load_settings, save_settings)
from web_server import WebAccess, DEFAULT_PORT
import win_tray
import i18n
import cloud_sync
from i18n import tr

APP_VERSION = "1.5.0"

CHECK_ON = "☑"
CHECK_OFF = "☐"
# Dropdown labels for "no filter" / tag choices, in the current language
# (set by _refresh_labels). Saved views and car_query always use "All".
ALL = "All"
ANY_TAG = "(Any tag)"
NO_TAG = "(Untagged)"
# Show filter values (stored) and their label keys
SHOW_VALUES = (("All", "show_all"), ("Owned", "show_owned"), ("Not owned", "show_missing"))
OLD_TAG_LABELS = {"— Any tag —": "__any__", "— Untagged —": "__none__"}


def _refresh_labels():
    """Re-read the translated dropdown labels after a language change."""
    global ALL, ANY_TAG, NO_TAG  # pylint: disable=global-statement
    ALL, ANY_TAG, NO_TAG = tr("all"), tr("any_tag"), tr("no_tag")

# ----------------------------------------------------------------------------
# Themes
# ----------------------------------------------------------------------------
# Preferences shared through cloud sync (window size/position, web access and the
# start-with-Windows entry stay per device).
SYNCED_SETTINGS = ("language", "theme", "view", "columns", "minimize_to_tray",
                   "close_to_tray", "start_minimized")

THEMES = {
    "dark": {
        "bg": "#1e1f26", "panel": "#2a2c36", "card": "#24262f",
        "fg": "#e6e6e6", "muted": "#9aa0ad", "accent": "#4f8cff",
        "field_bg": "#2a2c36", "field_fg": "#ffffff",
        "tree_bg": "#23252e", "tree_fg": "#e6e6e6", "tree_alt": "#272a34",
        "sel_bg": "#3a5b9a", "sel_fg": "#ffffff",
        "heading_bg": "#2f323d", "heading_fg": "#cfd3dc",
        "owned_fg": "#5ad17a", "new_fg": "#ffc857", "border": "#3a3d49",
        "header_bg": "#121319", "bar_trough": "#2b3a57",
    },
    "light": {
        "bg": "#f3f4f7", "panel": "#ffffff", "card": "#ffffff",
        "fg": "#1c1e24", "muted": "#5d6470", "accent": "#2563eb",
        "field_bg": "#ffffff", "field_fg": "#1c1e24",
        "tree_bg": "#ffffff", "tree_fg": "#1c1e24", "tree_alt": "#f0f2f6",
        "sel_bg": "#cfe0ff", "sel_fg": "#0b1f44",
        "heading_bg": "#e7eaf0", "heading_fg": "#2a2e38",
        "owned_fg": "#1a9e4b", "new_fg": "#b7791f", "border": "#d4d8e0",
        "header_bg": "#1b1d24", "bar_trough": "#cfe0ff",
    },
}
# The header strip is dark in both themes (the logo is white).
HEADER_BTN = {"bg": "#2a2c36", "fg": "#e6e6e6", "muted": "#9aa0ad"}

# The search help text lives in i18n.py (one per language).


class Tooltip:
    """A small hover hint for a widget, styled by the app's current theme."""

    def __init__(self, app, widget, text):
        self.app, self.widget, self.text = app, widget, text
        self.tip = None
        self.after_id = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _e=None):
        self._hide()
        self.after_id = self.widget.after(550, self._show)

    def _show(self):
        t = THEMES[self.app.theme_name]
        self.tip = tk.Toplevel(self.widget)
        self.tip.wm_overrideredirect(True)
        x = self.widget.winfo_rootx() + 8
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip.wm_geometry(f"+{x}+{y}")
        tk.Label(self.tip, text=self.text, justify="left", bg=t["panel"], fg=t["fg"],
                 relief="solid", borderwidth=1, padx=8, pady=4,
                 font=("Segoe UI", 9)).pack()

    def _hide(self, _e=None):
        if self.after_id:
            self.widget.after_cancel(self.after_id)
            self.after_id = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


# ----------------------------------------------------------------------------
# App
# ----------------------------------------------------------------------------
class CarTracker(tk.Tk):
    """Main window: the car table, search and filters, themes, bulk actions."""

    def __init__(self):
        super().__init__()
        # Hidden until fully built, themed and positioned (no white flash).
        self.withdraw()
        self.configure(bg=THEMES["dark"]["bg"])
        self.title(f"Forza Horizon - Car Collection Tracker  v{APP_VERSION}")
        self.minsize(980, 560)
        try:
            self.iconbitmap(resource_path("assets/icon.ico"))
        except (tk.TclError, OSError):
            pass

        self.settings = load_settings()
        i18n.set_language(self.settings.get("language") or i18n.detect_language())
        _refresh_labels()
        self.store = DataStore()
        self.active_game = self.settings.get("game", DEFAULT_GAME)
        if self.active_game not in GAMES:
            self.active_game = DEFAULT_GAME
        self._load_game_data()
        self.theme_name = self.settings.get("theme", "dark")
        self._restore_geometry()

        self.search_var = tk.StringVar()
        self.filter_var = tk.StringVar(value="All")
        self.adv_vars = {f: tk.StringVar(value=ALL) for f in
                         ("Make", "Car Type", "Country", "Collection", "Add-Ons")}
        self.class_from_var = tk.StringVar(value=ALL)
        self.class_to_var = tk.StringVar(value=ALL)
        self.year_from_var = tk.StringVar(value=ALL)
        self.year_to_var = tk.StringVar(value=ALL)
        self.tag_filter_var = tk.StringVar(value=ALL)
        self.added_var = tk.StringVar(value=ALL)
        self.adv_open = False
        self.sort_col = None
        self.hidden_cols = set()      # columns hidden from the table (per game view)
        self.sort_reverse = False
        self._save_after = None      # pending debounced view-state save
        self._loading_view = False   # guard: don't persist while restoring state
        self._quitting = False       # set by quit_app; synced settings are not applied then
        self._applied_adv = None     # filters the table was last built with
        self._themed = []            # (widget, role) pairs restyled by apply_theme
        self._seen_version = self.store.version

        self.web = WebAccess(self.store, int(self.settings.get("web_port", DEFAULT_PORT)))
        self.web.lang = i18n.get_language()
        self.web_error = ""
        if self.settings.get("web_enabled"):
            self._start_web(save=False)

        # tray icon + single-instance wake-up window (Windows only)
        self._tray_events = queue.Queue()
        self.tray = win_tray.WinTray("Forza Car Tracker",
                                     resource_path("assets/icon.ico"),
                                     self._tray_events.put)
        self._update_tray_labels()
        self.tray.start()

        # cloud sync through a secret GitHub gist (off until a token is set)
        self.sync = cloud_sync.CloudSync(self.store)
        self.sync.settings_keys = SYNCED_SETTINGS
        self.sync.settings_get = self._synced_settings
        self.sync.settings_apply = self._queue_synced_settings
        self.sync.start()
        self.web.sync_info = lambda: ({"token": self.sync.token, "gist_id": self.sync.gist_id,
                                       "login": self.sync.login}
                                      if self.sync.connected else None)
        self.tray.web_on = self.web.running
        self._restore_zoomed = bool(self.settings.get("maximized"))
        self._normal_geometry = None
        self._refresh_startup_entry()

        self.style = ttk.Style(self)
        self._build_ui()
        self._build_advanced_panel()
        self._sync_game_widgets()
        self.apply_theme(self.theme_name)
        self._apply_view(self.active_game)
        self.refresh_table()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.bind("<Unmap>", self._on_unmap)
        self.bind("<Configure>", self._on_configure_root)
        self._sync_tray_icon()
        self.update_idletasks()
        start_hidden = (win_tray.MINIMIZED_FLAG in sys.argv[1:]
                        or self.settings.get("start_minimized"))
        if start_hidden and self._tray_enabled():
            pass                         # stay hidden: the tray icon brings it back
        elif start_hidden:
            self.iconify()
        else:
            self.deiconify()
            if self._restore_zoomed:
                self.state("zoomed")
        self._apply_titlebar_theme()
        self.after(700, self._watch_store)
        self.after(150, self._poll_tray)

    # ------------------------------------------------------------------
    # Game data
    # ------------------------------------------------------------------
    def _load_game_data(self):
        """Point the window at the active game's shared, cached data."""
        self.gd = self.store.game(self.active_game)
        self.headers = self.gd.headers
        self.cars = self.gd.cars
        self.owned = self.gd.owned
        self.tags = self.gd.tags
        self.car_by_id = self.gd.car_by_id

    def _added_options(self):
        """(label, key) pairs for the Added filter; empty for games without seasons."""
        gd = self.gd
        if not gd.seasons:
            return [(ALL, "All")]
        opts = [(ALL, "All"),
                (tr("newest_opt", s=i18n.season_name(gd.latest_season)), "__latest__"),
                (tr("post_opt"), "__post__")]
        opts += [(i18n.season_label(gd, s["name"]), s["name"])
                 for s in reversed(gd.seasons)]
        return opts

    def _tag_options(self):
        return [ALL, ANY_TAG, NO_TAG] + self.gd.all_tags()

    def switch_game(self, key):
        """Swap the table over to another game: its own cars, progress and filters."""
        if key == self.active_game or key not in GAMES:
            return
        self._save_view()
        self.active_game = key
        self._load_game_data()
        self._sync_game_widgets()
        self._apply_view(key)
        self.body.pack(in_=self._game_pages[key], fill="both", expand=True)
        self.game_tabs.select(GAME_ORDER.index(key))
        self.settings["game"] = key
        save_settings(self.settings)
        self.refresh_table()

    def _sync_game_widgets(self):
        """Refill every dropdown and show/hide season widgets for the active game."""
        gd = self.gd
        self._set_combo_values(self.adv_combos["Make"], [ALL] + gd.makes)
        self._set_combo_values(self.adv_combos["Car Type"], [ALL] + gd.car_types)
        self._set_combo_values(self.adv_combos["Country"], [ALL] + gd.countries)
        self._set_combo_values(self.adv_combos["Collection"], [ALL] + gd.coll_tags)
        self._set_combo_values(self.adv_combos["Add-Ons"], [ALL] + gd.add_ons)
        for combo in (self.class_from_combo, self.class_to_combo):
            self._set_combo_values(combo, [ALL] + gd.class_cats)
        years = [ALL] + [str(y) for y in gd.years]
        for combo in (self.year_from_combo, self.year_to_combo):
            self._set_combo_values(combo, years)
        self._set_combo_values(self.tag_combo, self._tag_options())
        opts = self._added_options()
        self._added_key = {label: key for label, key in opts}
        self._added_label = {key: label for label, key in opts}
        self._set_combo_values(self.added_combo, [label for label, _ in opts])

        has_seasons = bool(gd.seasons)
        self._apply_columns()
        self.added_combo.configure(state="normal" if has_seasons else "disabled")
        if has_seasons:
            self.new_btn.pack(side="left", padx=(0, 8), before=self.adv_btn)
            self.new_btn.configure(text=tr("new_btn", s=i18n.season_name(gd.latest_season)))
        else:
            self.new_btn.pack_forget()

    # ---- columns the user hid (right-click a column title) ----
    def _all_columns(self):
        return ["owned"] + self.headers + (["added"] if self.gd.seasons else []) + ["tags"]

    def _apply_columns(self):
        hidden = getattr(self, "hidden_cols", set())
        self.tree["displaycolumns"] = [c for c in self._all_columns()
                                       if c == "Car Name" or c not in hidden]

    def _load_hidden(self, game):
        cols = self.settings.get("columns")
        hidden = cols.get(game) if isinstance(cols, dict) else None
        if hidden is None:      # 1.5.0 test builds kept them inside the view
            views = self.settings.get("view")
            v = views.get(game) if isinstance(views, dict) else None
            hidden = v.get("hidden") if isinstance(v, dict) else None
            if isinstance(hidden, list):        # move them to their own key
                if not isinstance(cols, dict):
                    cols = self.settings["columns"] = {}
                cols[game] = [c for c in hidden if isinstance(c, str)]
        self.hidden_cols = {c for c in hidden if isinstance(c, str) and c != "Car Name"} \
            if isinstance(hidden, list) else set()

    def _toggle_column(self, col):
        if col in self.hidden_cols:
            self.hidden_cols.discard(col)
        else:
            self.hidden_cols.add(col)
            if col == self.sort_col:          # no title left to show or reset the sort
                self.sort_col, self.sort_reverse = None, False
                self.refresh_table()
        cols = self.settings.get("columns")
        if not isinstance(cols, dict):
            cols = self.settings["columns"] = {}
        cols[self.active_game] = sorted(self.hidden_cols)
        self._apply_columns()
        self._save_view()

    def _columns_menu(self, parent):
        """A menu of checkboxes, one per column; the car name can't be hidden."""
        t = THEMES[self.theme_name]
        menu = tk.Menu(parent, tearoff=0, bg=t["panel"], fg=t["fg"],
                       activebackground=t["accent"], activeforeground="#ffffff",
                       selectcolor=t["fg"], borderwidth=0)
        self._col_vars = {}
        for col in self._all_columns():
            if col == "Car Name":
                continue
            var = tk.BooleanVar(value=col not in self.hidden_cols)
            self._col_vars[col] = var
            menu.add_checkbutton(label=self._col_titles.get(col, col), variable=var,
                                 command=lambda c=col: self._toggle_column(c))
        return menu

    def _on_tab_changed(self, _event=None):
        try:
            idx = self.game_tabs.index(self.game_tabs.select())
        except tk.TclError:
            return
        self.switch_game(GAME_ORDER[idx])

    # ------------------------------------------------------------------
    # Window placement
    # ------------------------------------------------------------------
    def _virtual_desktop(self):
        """(x, y, w, h) of the whole virtual desktop spanning every monitor."""
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                x, y = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
                w, h = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
                if w > 0 and h > 0:
                    return x, y, w, h
            except (OSError, AttributeError, ValueError):
                pass
        return 0, 0, self.winfo_screenwidth(), self.winfo_screenheight()

    def _center_on_primary(self, w, h):
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}")

    def _restore_geometry(self):
        """Restore saved size/position if it still lands on a connected monitor."""
        m = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)",
                         self.settings.get("geometry") or "")
        if not m:
            self._center_on_primary(1240, 760)
            return
        w, h, x, y = (int(g) for g in m.groups())
        vx, vy, vw, vh = self._virtual_desktop()
        w, h = max(980, min(w, vw)), max(560, min(h, vh))
        margin = 120
        if x + w > vx + margin and x < vx + vw - margin and vy <= y < vy + vh - 40:
            self.geometry(f"{w}x{h}+{x}+{y}")
        else:
            self._center_on_primary(w, h)

    # ------------------------------------------------------------------
    # Widget helpers
    # ------------------------------------------------------------------
    def _reg(self, widget, role):
        """Remember a widget's style role so apply_theme can restyle it."""
        self._themed.append((widget, role))
        return widget

    def _button(self, parent, text, cmd, role="btn", **kw):
        b = tk.Button(parent, text=text, command=cmd, relief="flat", cursor="hand2",
                      borderwidth=0, padx=kw.pop("padx", 10), pady=kw.pop("pady", 4),
                      font=kw.pop("font", ("Segoe UI", 9)), **kw)
        return self._reg(b, role)

    def _label(self, parent, text="", role="label", **kw):
        return self._reg(tk.Label(parent, text=text, **kw), role)

    def _frame(self, parent, role="frame", **kw):
        return self._reg(tk.Frame(parent, **kw), role)

    def _sep(self, parent):
        s = self._frame(parent, "sep", width=1, height=22)
        s.pack(side="left", padx=8, pady=2)
        return s

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        # Native game tabs; the whole UI lives in one shared `body` frame that is
        # re-parented into the selected tab (no duplicated widgets).
        self.game_tabs = ttk.Notebook(self)
        self.game_tabs.pack(side="top", fill="both", expand=True)
        self._game_pages = {}
        for key in GAME_ORDER:
            page = self._frame(self.game_tabs)
            self.game_tabs.add(page, text="  " + GAMES[key]["label"] + "  ")
            self._game_pages[key] = page
        self.body = self._frame(self.game_tabs)
        self.body.pack(in_=self._game_pages[self.active_game], fill="both", expand=True)
        self.game_tabs.select(GAME_ORDER.index(self.active_game))
        self.game_tabs.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        self._build_header()
        self._build_toolbar()
        self._build_actions()
        self._build_info_row()
        self._build_footer()
        self._build_table()

        self.bind_all("<Control-a>", self._on_ctrl_a)
        self.bind_all("<Control-A>", self._on_ctrl_a)
        self.bind_all("<Control-d>", lambda e: (self.select_none(), "break")[1])
        self.bind_all("<Control-f>", self._focus_search)
        self.bind_all("<Control-F>", self._focus_search)

    def _build_header(self):
        self.header = self._frame(self.body, "head")
        self.header.pack(side="top", fill="x")
        try:
            self.logo_img = tk.PhotoImage(file=resource_path("assets/image.png"))
            self.logo_label = self._label(self.header, role="head_label",
                                          image=self.logo_img, borderwidth=0)
        except (tk.TclError, OSError):
            self.logo_img = None
            self.logo_label = self._label(self.header, "FORZA HORIZON", "head_title",
                                          font=("Segoe UI", 18, "bold"))
        self.logo_label.pack(side="left", padx=18, pady=10)

        right = self._frame(self.header, "head")
        right.pack(side="right", padx=16)
        self.settings_btn = self._button(right, tr("settings_btn"),
                                         self._open_settings_dialog, "head_btn")
        self.settings_btn.pack(side="right", padx=(6, 0))
        Tooltip(self, self.settings_btn, tr("settings_tip"))
        self.web_btn = self._button(right, "", self._open_web_dialog, "head_btn")
        self.web_btn.pack(side="right", padx=(6, 0))
        Tooltip(self, self.web_btn, tr("web_tip"))
        self.version_label = self._label(right, f"v{APP_VERSION}", "head_label",
                                         font=("Segoe UI", 9))
        self.version_label.pack(side="right", padx=(0, 10))

    def _build_toolbar(self):
        self.toolbar = self._frame(self.body)
        self.toolbar.pack(side="top", fill="x", padx=14, pady=(12, 8))

        # search box: icon + entry + clear + help, framed as one field
        self.search_box = self._frame(self.toolbar, "search_box",
                                      highlightthickness=1, borderwidth=0)
        self.search_box.pack(side="left", fill="x", expand=True)
        self._label(self.search_box, "🔍", "search_icon",
                    font=("Segoe UI", 10)).pack(side="left", padx=(8, 2))
        self.search_entry = self._reg(tk.Entry(
            self.search_box, textvariable=self.search_var, relief="flat",
            borderwidth=0, font=("Segoe UI", 10)), "search_entry")
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=5, padx=(2, 4))
        self.search_hint = self._label(self.search_box, tr("search_hint"), "search_hint",
                                       font=("Segoe UI", 10))
        self.search_hint.bind("<Button-1>", lambda e: self.search_entry.focus_set())
        if getattr(self, "_search_trace", None):
            self.search_var.trace_remove("write", self._search_trace)
        self._search_trace = self.search_var.trace_add("write", lambda *_: (
            self._update_search_hint(), self._on_view_changed(debounce=True)))
        self.search_entry.bind("<FocusIn>", lambda e: self._update_search_hint())
        self.search_entry.bind("<FocusOut>", lambda e: self._update_search_hint())
        self.search_entry.bind("<Escape>", lambda e: self.search_var.set(""))
        self.clear_btn = self._button(self.search_box, "✕", self.clear_all, "search_btn",
                                      padx=6)
        self.clear_btn.pack(side="left")
        Tooltip(self, self.clear_btn, tr("clear_tip"))
        self.help_btn = self._button(self.search_box, "?", self._show_search_help,
                                     "search_btn", padx=8, font=("Segoe UI", 9, "bold"))
        self.help_btn.pack(side="left", padx=(0, 2))
        Tooltip(self, self.help_btn, tr("help_tip"))

        # Show: segmented All / Owned / Missing
        seg = self._frame(self.toolbar)
        seg.pack(side="left", padx=(12, 8))
        self.show_btns = {}
        for value, key in SHOW_VALUES:
            b = self._button(seg, tr(key), lambda v=value: self._set_show(v), "seg", padx=12)
            b.pack(side="left", padx=(0, 1))
            self.show_btns[value] = b

        self.new_btn = self._button(self.toolbar, "★ New", self._toggle_new, "toggle",
                                    padx=12)
        Tooltip(self, self.new_btn, tr("new_tip"))
        self.adv_btn = self._button(self.toolbar, tr("filters_btn") + " ▾",
                                    self.toggle_advanced,
                                    "toggle", padx=12)
        self.adv_btn.pack(side="left")

    def _build_actions(self):
        self.actions = self._frame(self.body)
        self.actions.pack(side="top", fill="x", padx=14, pady=(0, 8))

        def act(text, cmd, tip=None, role="btn"):
            b = self._button(self.actions, text, cmd, role)
            b.pack(side="left", padx=(0, 4))
            if tip:
                Tooltip(self, b, tip)
            return b

        self._label(self.actions, tr("select"), "muted").pack(side="left", padx=(0, 6))
        act(tr("all_visible"), self.select_all_visible, "Ctrl+A")
        act(tr("none"), self.select_none, "Ctrl+D")
        self._sep(self.actions)
        self._label(self.actions, tr("mark"), "muted").pack(side="left", padx=(0, 6))
        self.check_btn = act(tr("owned_btn"), self.check_selected, tr("owned_tip"),
                             "ok_btn")
        self.uncheck_btn = act(tr("missing_btn"), self.uncheck_selected, tr("missing_tip"))
        self._sep(self.actions)
        act(tr("tags_btn"), self.edit_tags_selected, tr("tags_tip"))

        self.export_btn = self._reg(tk.Menubutton(
            self.actions, text=tr("export_btn"), relief="flat", cursor="hand2",
            borderwidth=0, padx=10, pady=4, font=("Segoe UI", 9)), "btn")
        self.export_menu = self._reg(tk.Menu(self.export_btn, tearoff=0), "menu")
        self.export_menu.add_command(label=tr("export_shown"), command=self.export_results)
        self.export_menu.add_command(label=tr("export_selected"),
                                     command=self.export_selected)
        self.export_btn.configure(menu=self.export_menu)
        self.export_btn.pack(side="left", padx=(0, 4))

        self.sel_label = self._label(self.actions, tr("n_selected", n=0), "muted",
                                     anchor="e")
        self.sel_label.pack(side="right")

    def _build_info_row(self):
        self.info_row = self._frame(self.body)
        self.info_row.pack(side="top", fill="x", padx=14, pady=(0, 6))
        self.info_row.columnconfigure(1, weight=1)
        self.shown_label = self._label(self.info_row, "", "label", anchor="w",
                                       font=("Segoe UI", 9, "bold"))
        self.shown_label.grid(row=0, column=0, sticky="w")
        self.filter_summary = self._label(self.info_row, "", "accent_text", anchor="w")
        self.filter_summary.grid(row=0, column=1, sticky="w", padx=(12, 0))
        self.hint_label = self._label(self.info_row, tr("hint_row"), "muted", anchor="e")
        self.hint_label.grid(row=0, column=2, sticky="e", padx=(12, 0))

    def _build_footer(self):
        self.footer = self._frame(self.body, "footer")
        self.footer.pack(side="bottom", fill="x")
        inner = self._frame(self.footer, "footer")
        inner.pack(fill="x", padx=14, pady=8)
        inner.columnconfigure(1, weight=1)
        self.count_label = self._label(inner, "", "footer_label", anchor="w",
                                       font=("Segoe UI", 11, "bold"))
        self.count_label.grid(row=0, column=0, sticky="w")
        self.progressbar = ttk.Progressbar(inner, orient="horizontal",
                                           mode="determinate", maximum=100)
        self.progressbar.grid(row=0, column=1, sticky="ew", padx=12)
        self.pct_label = self._label(inner, "", "footer_muted", anchor="e")
        self.pct_label.grid(row=0, column=2, sticky="e")
        self.season_label = self._label(inner, "", "footer_new", anchor="e")
        self.season_label.grid(row=0, column=3, sticky="e", padx=(14, 0))

    def _build_table(self):
        self.table_frame = self._frame(self.body)
        self.table_frame.pack(side="top", fill="both", expand=True, padx=14, pady=(0, 12))

        columns = ["owned"] + self.headers + ["added", "tags"]
        self.tree = ttk.Treeview(self.table_frame, columns=columns, show="headings",
                                 selectmode="extended")
        self._col_titles = {}
        for col in columns:
            title = tr("col_" + col)
            self._col_titles[col] = col if title == "col_" + col else title
        widths = {"owned": (54, 54), "Make": (105, 80), "Car Name": (280, 190),
                  "Car Type": (140, 100), "Car Class": (78, 66), "Country": (84, 70),
                  "Collection": (180, 110), "Add-Ons": (112, 64), "added": (76, 66),
                  "tags": (110, 70)}
        for col in columns:
            w, mw = widths.get(col, (110, 70))
            anchor = "center" if col == "owned" else "w"
            self.tree.heading(col, text=self._col_titles[col], anchor=anchor,
                              command=lambda c=col: self.sort_by(c))
            self.tree.column(col, width=w, minwidth=mw, anchor=anchor,
                             stretch=col != "owned")

        vsb = ttk.Scrollbar(self.table_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(self.table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        self.table_frame.rowconfigure(0, weight=1)
        self.table_frame.columnconfigure(0, weight=1)

        self.tree.bind("<Button-1>", self.on_click)
        self.tree.bind("<Double-1>", self.on_double_click)
        self.tree.bind("<space>", self.on_space)
        self.tree.bind("<Return>", self.on_space)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.update_sel_count())
        self.tree.bind("<Button-3>", self._on_tree_right_click)

    def _build_advanced_panel(self):
        """The collapsible filter card: three rows of labelled dropdowns."""
        self.adv_panel = self._frame(self.body, "card", highlightthickness=1)
        grid = self._frame(self.adv_panel, "card")
        grid.pack(fill="x", padx=14, pady=(12, 6))
        self.adv_combos = {}

        def field(row, col, text):
            lbl = self._label(grid, text, "card_label", anchor="w")
            lbl.grid(row=row, column=col * 2, sticky="w", padx=(0, 8), pady=5)
            cell = self._frame(grid, "card")
            cell.grid(row=row, column=col * 2 + 1, sticky="w", padx=(0, 22), pady=5)
            return cell

        def combo(parent, var, width):
            c = ttk.Combobox(parent, textvariable=var, values=[ALL], width=width)
            self._make_autocomplete(c, var)
            return c

        layout = (("Make", 0, 0), ("Car Type", 0, 1), ("Country", 0, 2),
                  ("Collection", 1, 0), ("Add-Ons", 1, 1))
        for name, row, col in layout:
            c = combo(field(row, col, tr("f_" + name)), self.adv_vars[name], 22)
            c.pack(side="left")
            self.adv_combos[name] = c
        cell = field(1, 2, tr("f_tags"))
        self.tag_combo = combo(cell, self.tag_filter_var, 22)
        self.tag_combo.pack(side="left")

        def range_cell(cell, from_var, to_var, width):
            a = combo(cell, from_var, width)
            a.pack(side="left")
            self._label(cell, tr("to"), "card_muted").pack(side="left", padx=6)
            b = combo(cell, to_var, width)
            b.pack(side="left")
            return a, b

        self.class_from_combo, self.class_to_combo = range_cell(
            field(2, 0, tr("f_class")), self.class_from_var, self.class_to_var, 8)
        self.year_from_combo, self.year_to_combo = range_cell(
            field(2, 1, tr("f_year")), self.year_from_var, self.year_to_var, 8)
        self.added_combo = combo(field(2, 2, tr("f_added")), self.added_var, 30)
        self.added_combo.pack(side="left")

        bottom = self._frame(self.adv_panel, "card")
        bottom.pack(fill="x", padx=14, pady=(2, 12))
        self._label(bottom, tr("filters_tip"), "card_muted").pack(side="left")
        self.adv_clear_btn = self._button(bottom, tr("clear_filters"), self.clear_filters)
        self.adv_clear_btn.pack(side="right")

    # ------------------------------------------------------------------
    # Toolbar behaviour
    # ------------------------------------------------------------------
    def _update_search_hint(self):
        try:
            focused = self.focus_get() is self.search_entry
        except (KeyError, tk.TclError):   # Tk raises while a combo popdown has focus
            focused = False
        if self.search_var.get() or focused:
            self.search_hint.place_forget()
        else:
            self.search_hint.place(in_=self.search_entry, x=2, rely=0.5, anchor="w")

    def _focus_search(self, _e=None):
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def _on_ctrl_a(self, event):
        if isinstance(event.widget, (tk.Entry, ttk.Entry, ttk.Combobox)):
            return None          # let text fields select their own text
        self.select_all_visible()
        return "break"

    def _set_show(self, value):
        self.filter_var.set(value)
        self._on_view_changed()

    def _toggle_new(self):
        latest = self._added_label.get("__latest__")
        if not latest:
            return
        self.added_var.set(ALL if self.added_var.get() == latest else latest)
        self._on_view_changed()

    def _show_search_help(self):
        dlg, t = self._dialog(tr("help_title"))
        tk.Label(dlg, text=tr("search_help"), justify="left", bg=t["bg"], fg=t["fg"],
                 font=("Consolas", 10)).pack(padx=18, pady=(16, 8))
        row = tk.Frame(dlg, bg=t["bg"])
        row.pack(fill="x", padx=18, pady=(0, 14))
        tk.Button(row, text=tr("close"), command=dlg.destroy, relief="flat", bg=t["accent"],
                  fg="#ffffff", activebackground=t["accent"], activeforeground="#ffffff",
                  cursor="hand2", padx=16).pack(side="right")
        self._show_dialog(dlg)

    def _style_dynamic(self):
        """State-dependent colours: Show segment, New toggle, Filters button."""
        t = THEMES[self.theme_name]
        cur = self.filter_var.get()
        for value, b in self.show_btns.items():
            on = value == cur
            b.configure(bg=t["accent"] if on else t["panel"],
                        fg="#ffffff" if on else t["fg"])
        new_on = self.added_var.get() == self._added_label.get("__latest__")
        self.new_btn.configure(bg=t["new_fg"] if new_on else t["panel"],
                               fg="#1b1b1b" if new_on else t["new_fg"],
                               activebackground=t["new_fg"])
        n = self._count_adv_active()
        arrow = "▴" if self.adv_open else "▾"
        self.adv_btn.configure(
            text=(tr("filters_btn_n", n=n) if n else tr("filters_btn")) + " " + arrow,
            bg=t["accent"] if n else t["panel"], fg="#ffffff" if n else t["fg"])
        self.tray.web_on = self.web.running
        self.web_btn.configure(text=tr("web_on") if self.web.running else tr("web_off"),
                               fg=THEMES["dark"]["owned_fg"] if self.web.running
                               else HEADER_BTN["fg"])

    # ------------------------------------------------------------------
    # Filters
    # ------------------------------------------------------------------
    def _set_adv_open(self, open_):
        self.adv_open = open_
        if open_:
            self.adv_panel.pack(after=self.toolbar, fill="x", padx=14, pady=(0, 8))
        else:
            self.adv_panel.pack_forget()
        self._style_dynamic()

    def toggle_advanced(self):
        self._set_adv_open(not self.adv_open)

    def _all_combos(self):
        return (list(self.adv_combos.values())
                + [self.class_from_combo, self.class_to_combo, self.year_from_combo,
                   self.year_to_combo, self.tag_combo, self.added_combo])

    @staticmethod
    def _combo_value(combo):
        """The combo's committed value; half-typed text that is not a real
        option counts as 'All' so it never hides every car mid-typing."""
        v = combo.get()
        return v if v in getattr(combo, "_all_values", ()) else ALL

    def _adv_filters(self):
        """The dropdown filters as the dict car_query.adv_match expects."""
        def canon(combo):
            v = self._combo_value(combo)
            return "All" if v == ALL else v

        adv = {f: canon(c) for f, c in self.adv_combos.items()}
        adv["class_from"] = canon(self.class_from_combo)
        adv["class_to"] = canon(self.class_to_combo)
        adv["year_from"] = canon(self.year_from_combo)
        adv["year_to"] = canon(self.year_to_combo)
        adv["added"] = self._added_key.get(self._combo_value(self.added_combo), "All")
        tag = self._combo_value(self.tag_combo)
        adv["tag"] = {ALL: "All", ANY_TAG: "__any__", NO_TAG: "__none__"}.get(tag, tag)
        return adv

    def _count_adv_active(self):
        return sum(1 for c in self._all_combos() if self._combo_value(c) != ALL)

    def _filter_summary_text(self):
        parts = []
        for name, combo in self.adv_combos.items():
            v = self._combo_value(combo)
            if v != ALL:
                parts.append(f"{tr('sum_' + name)}: {v}")
        for label, a, b in ((tr("sum_class"), self.class_from_combo, self.class_to_combo),
                            (tr("sum_year"), self.year_from_combo, self.year_to_combo)):
            va, vb = self._combo_value(a), self._combo_value(b)
            if va != ALL or vb != ALL:
                parts.append(f"{label}: {va if va != ALL else '…'}–"
                             f"{vb if vb != ALL else '…'}")
        for label, combo in ((tr("sum_added"), self.added_combo),
                             (tr("sum_tag"), self.tag_combo)):
            v = self._combo_value(combo)
            if v != ALL:
                parts.append(f"{label}: {v}")
        return (tr("summary_prefix") + "  ·  ".join(parts)) if parts else ""

    def _reset_advanced(self):
        """Set every dropdown back to 'All' and un-narrow the option lists."""
        for combo in self._all_combos():
            combo["values"] = getattr(combo, "_all_values", list(combo["values"]))
            combo.set(ALL)

    def clear_filters(self):
        """'Clear filters' in the panel: dropdowns only."""
        self._reset_advanced()
        self._on_view_changed()

    def clear_all(self):
        """The ✕ in the search box: search text AND every dropdown."""
        self._loading_view = True
        try:
            self.search_var.set("")
            self._reset_advanced()
        finally:
            self._loading_view = False
        self._on_view_changed()

    # ---- type-ahead dropdowns ----
    def _set_combo_values(self, combo, values):
        combo._all_values = list(values)
        combo["values"] = list(values)
        if combo.get() not in combo._all_values:
            combo.set(ALL)

    def _make_autocomplete(self, combo, var):
        """Typing narrows the list and inline-completes; the value is committed
        (and the filter applied) on pick, Enter or leaving the field."""
        combo._all_values = list(combo["values"])
        combo.bind("<KeyRelease>", lambda e, c=combo: self._combo_type(c, e))
        combo.bind("<<ComboboxSelected>>",
                   lambda e, c=combo, v=var: self._combo_commit(c, v))
        combo.bind("<Return>", lambda e, c=combo, v=var: self._combo_commit(c, v))
        combo.bind("<FocusOut>", lambda e, c=combo, v=var: self._combo_commit(c, v))

    @staticmethod
    def _combo_type(combo, event):
        if event.keysym in ("Up", "Down", "Left", "Right", "Return", "Escape", "Tab",
                            "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        allv = getattr(combo, "_all_values", list(combo["values"]))
        typed = combo.get()
        normt = car_query.norm_text(typed)
        if not normt:
            combo["values"] = allv
            return
        starts = [v for v in allv if car_query.norm_text(v).startswith(normt)]
        contains = [v for v in allv
                    if normt in car_query.norm_text(v) and v not in starts]
        combo["values"] = (starts + contains) or allv
        if starts and event.keysym not in ("BackSpace", "Delete"):
            combo.delete(0, "end")
            combo.insert(0, starts[0])
            combo.icursor(len(typed))
            combo.selection_range(len(typed), "end")

    def _combo_commit(self, combo, var):
        """Snap the field to a real option (or 'All') and apply if it changed.
        The textvariable already holds a picked value before this runs, so the
        check compares against what the table was last built with."""
        if self._loading_view:
            return
        allv = getattr(combo, "_all_values", list(combo["values"]))
        nt = car_query.norm_text(combo.get().strip())
        canon = next((v for v in allv if car_query.norm_text(v) == nt), None)
        combo["values"] = allv
        var.set(canon if canon is not None else ALL)
        if self._adv_filters() != self._applied_adv:
            self._on_view_changed()

    # ------------------------------------------------------------------
    # Saved view state (remembered per game)
    # ------------------------------------------------------------------
    def _on_view_changed(self, debounce=False):
        self.refresh_table()
        if self._loading_view:
            return
        if debounce:
            self._schedule_save_view()
        else:
            self._save_view()

    def _schedule_save_view(self):
        if self._save_after is not None:
            try:
                self.after_cancel(self._save_after)
            except (tk.TclError, ValueError):
                pass
        self._save_after = self.after(600, self._save_view)

    def _capture_view(self):
        adv = self._adv_filters()
        return {
            "search": self.search_var.get(),
            "show": self.filter_var.get(),
            "adv": {f: adv[f] for f in self.adv_vars},
            "class_from": adv["class_from"], "class_to": adv["class_to"],
            "year_from": adv["year_from"], "year_to": adv["year_to"],
            "tag": adv["tag"],
            "added": adv["added"],
            "sort_col": self.sort_col,
            "sort_reverse": self.sort_reverse,
        }

    def _save_view(self):
        self._save_after = None
        if self._loading_view:
            return
        self.settings.setdefault("view", {})[self.active_game] = self._capture_view()
        save_settings(self.settings)

    def _apply_view(self, game):
        """Restore a game's saved search / filters / sort (older saves included)."""
        views = self.settings.get("view")
        v = views.get(game) if isinstance(views, dict) else None
        v = v if isinstance(v, dict) else {}
        adv = v.get("adv") if isinstance(v.get("adv"), dict) else {}
        # a view can come from another device through sync: only strings count
        v = {k: x for k, x in v.items() if isinstance(x, (str, bool)) or x is None}
        adv = {k: x for k, x in adv.items() if isinstance(x, str)}
        self._loading_view = True
        try:
            self._reset_advanced()
            self.search_var.set(v.get("search", "") or "")
            show = v.get("show", "All")
            self.filter_var.set(show if show in ("All", "Owned", "Not owned") else "All")

            def put(combo, value):
                if value in getattr(combo, "_all_values", ()):
                    combo.set(value)

            for f, combo in self.adv_combos.items():
                put(combo, adv.get(f, ALL))
            # v1.4 saved a single "Car Class"; it becomes a one-class range
            old_cls = adv.get("Car Class", ALL)
            put(self.class_from_combo, v.get("class_from", old_cls))
            put(self.class_to_combo, v.get("class_to", old_cls))
            put(self.year_from_combo, v.get("year_from", ALL))
            put(self.year_to_combo, v.get("year_to", ALL))
            tag = v.get("tag", "All")
            tag = OLD_TAG_LABELS.get(tag, tag)
            put(self.tag_combo, {"__any__": ANY_TAG, "__none__": NO_TAG}.get(tag, tag))
            put(self.added_combo, self._added_label.get(v.get("added", "All"), ALL))
            self.sort_col = v.get("sort_col") or None
            if self.sort_col not in self._all_columns():
                self.sort_col = None
            self.sort_reverse = bool(v.get("sort_reverse", False))
            self._load_hidden(game)
            if self.sort_col in self.hidden_cols:
                self.sort_col, self.sort_reverse = None, False
            self._apply_columns()
        finally:
            self._loading_view = False
        self._set_adv_open(self._count_adv_active() > 0)

    # ------------------------------------------------------------------
    # Table
    # ------------------------------------------------------------------
    def visible_cars(self):
        """Cars passing the search text, the Show filter and the dropdowns."""
        with self.store.lock:
            return car_query.filter_cars(self.gd, self.search_var.get(),
                                         self.filter_var.get(), self._adv_filters())

    def sort_by(self, col):
        """Sort by a column; clicking it again reverses, a third time resets."""
        if self.sort_col == col:
            if self.sort_reverse:
                self.sort_col, self.sort_reverse = None, False
            else:
                self.sort_reverse = True
        else:
            self.sort_col, self.sort_reverse = col, False
        self.refresh_table()
        self._save_view()

    def _update_headings(self):
        for col, title in self._col_titles.items():
            arrow = ""
            if col == self.sort_col:
                arrow = "  ▼" if self.sort_reverse else "  ▲"
            self.tree.heading(col, text=title + arrow)

    def refresh_table(self, keep_selection=None):
        """Rebuild the table from the current filters/sort and update counters."""
        if keep_selection is None:
            keep_selection = self.tree.selection()
        self._applied_adv = self._adv_filters()
        cars = self.visible_cars()
        car_query.sort_cars(cars, self.sort_col, self.sort_reverse, self.gd)

        self.tree.delete(*self.tree.get_children())
        for i, c in enumerate(cars):
            owned = c["_id"] in self.owned
            values = ([CHECK_ON if owned else CHECK_OFF]
                      + [c.get(h, "") for h in self.headers]
                      + [i18n.season_name(c.get("Added", "")),
                         ", ".join(sorted(self.tags.get(c["_id"], ()), key=str.lower))])
            tags = ["even" if i % 2 else "odd"]
            if owned:
                tags.append("owned")
            elif self.gd.is_new(c):
                tags.append("new")
            self.tree.insert("", "end", iid=c["_id"], values=values, tags=tags)

        total, owned_n, shown = len(self.cars), len(self.owned), len(cars)
        pct = (owned_n / total * 100) if total else 0
        self.shown_label.configure(text=tr("showing", shown=shown, total=total))
        self.filter_summary.configure(text=self._filter_summary_text())
        self.count_label.configure(text=tr("owned_count", owned=owned_n, total=total))
        self.pct_label.configure(text=tr("pct_complete", pct=f"{pct:.1f}"))
        self.progressbar["value"] = pct
        if self.gd.latest_season:
            latest = [c for c in self.cars if self.gd.is_new(c)]
            got = sum(1 for c in latest if c["_id"] in self.owned)
            self.season_label.configure(
                text=f"★ {i18n.season_name(self.gd.latest_season)}: {got} / {len(latest)}")
        else:
            self.season_label.configure(text="")
        self._update_headings()
        self._style_dynamic()

        restore = [i for i in keep_selection if self.tree.exists(i)]
        if restore:
            self.tree.selection_set(restore)
            self.tree.see(restore[0])
        self.update_sel_count()

    def update_sel_count(self):
        self.sel_label.configure(text=tr("n_selected", n=len(self.tree.selection())))

    def _watch_store(self):
        """Pick up edits made from the web page (progress lives in the shared store)."""
        try:
            if self.store.version != self._seen_version:
                self._seen_version = self.store.version
                self._set_combo_values(self.tag_combo, self._tag_options())
                self.refresh_table()
        finally:
            self.after(700, self._watch_store)

    # ---- ownership ----
    def set_owned_for(self, iids, value):
        """Mark every id in `iids` as owned (True) or not (False)."""
        if self.gd.set_owned(iids, value):
            self._seen_version = self.store.bump()
            self.refresh_table(keep_selection=list(iids))

    def toggle(self, iid):
        if iid:
            self.set_owned_for([iid], iid not in self.owned)

    def check_selected(self):
        sel = self.tree.selection()
        if sel:
            self.set_owned_for(sel, True)

    def uncheck_selected(self):
        sel = self.tree.selection()
        if sel:
            self.set_owned_for(sel, False)

    def toggle_selected(self):
        """Space: if every selected car is owned uncheck them all, else check all."""
        sel = self.tree.selection()
        if sel:
            self.set_owned_for(sel, not all(i in self.owned for i in sel))

    def select_all_visible(self):
        items = self.tree.get_children()
        if items:
            self.tree.selection_set(items)
            self.tree.focus_set()
            self.tree.focus(items[0])
            self.tree.see(items[0])
        self.update_sel_count()

    def select_none(self):
        self.tree.selection_remove(*self.tree.selection())
        self.update_sel_count()

    def _column_id_at(self, x):
        col = self.tree.identify_column(x)
        try:
            return self.tree.column(col, "id")
        except tk.TclError:
            return ""

    def on_click(self, event):
        """Clicking the 'Have' checkbox toggles just that row."""
        if self.tree.identify_region(event.x, event.y) != "cell":
            return None
        if self._column_id_at(event.x) == "owned":
            self.toggle(self.tree.identify_row(event.y))
            return "break"
        return None

    def on_double_click(self, event):
        """Double-click toggles the car, or edits its tags on the Tags cell."""
        if self.tree.identify_region(event.x, event.y) != "cell":
            return None
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        if self._column_id_at(event.x) == "tags":
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self._open_tag_dialog([iid])
            return "break"
        if self._column_id_at(event.x) != "owned":
            self.toggle(iid)
        return "break"

    def on_space(self, _event):
        self.toggle_selected()
        return "break"

    def _on_tree_right_click(self, event):
        """Context menu: mark, tags, quick filters by this car, copy names.
        On a column title: which columns to show."""
        if self.tree.identify_region(event.x, event.y) == "heading":
            menu = self._columns_menu(self)
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
                self.after_idle(menu.destroy)
            return "break"
        row = self.tree.identify_row(event.y)
        if row and row not in self.tree.selection():
            self.tree.selection_set(row)
            self.tree.focus(row)
        ids = self._selected_or_focused()
        if not ids:
            return "break"
        car = self.car_by_id[ids[0]]
        t = THEMES[self.theme_name]
        menu = tk.Menu(self, tearoff=0, bg=t["panel"], fg=t["fg"],
                       activebackground=t["accent"], activeforeground="#ffffff",
                       borderwidth=0)
        menu.add_command(label=tr("cm_owned"), command=self.check_selected)
        menu.add_command(label=tr("cm_missing"), command=self.uncheck_selected)
        menu.add_command(label=tr("cm_tags"), command=self.edit_tags_selected)
        menu.add_separator()

        def add_filter(term):
            cur = self.search_var.get().strip()
            self.search_var.set((cur + " " + term).strip())

        def quoted(v):
            return f'"{v}"' if " " in v else v

        menu.add_command(label=tr("cm_make", v=car.get("Make", "")),
                         command=lambda: add_filter(f"make:{quoted(car.get('Make', ''))}"))
        menu.add_command(label=tr("cm_type", v=car.get("Car Type", "")),
                         command=lambda: add_filter(
                             f"type:{quoted(car.get('Car Type', ''))}"))
        if car.get("_class"):
            menu.add_command(label=tr("cm_class", v=car["_class"]),
                             command=lambda: add_filter(f"class:{car['_class']}"))
        if self.gd.seasons and car.get("Added"):
            menu.add_command(label=tr("cm_added", v=i18n.season_name(car["Added"])),
                             command=lambda: add_filter(
                                 f"added:{quoted(car['Added'])}"))
        menu.add_separator()
        menu.add_command(label=tr("cm_copy1") if len(ids) == 1
                         else tr("cm_copyn", n=len(ids)),
                         command=lambda: self._copy_names(ids))
        menu.add_separator()
        menu.add_cascade(label=tr("cm_columns"), menu=self._columns_menu(menu))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            self.after_idle(menu.destroy)
        return "break"

    def _copy_names(self, ids):
        self.clipboard_clear()
        self.clipboard_append("\n".join(self.car_by_id[i].get("Car Name", "")
                                        for i in ids))

    # ------------------------------------------------------------------
    # Tags
    # ------------------------------------------------------------------
    def _selected_or_focused(self):
        sel = list(self.tree.selection())
        if not sel and self.tree.focus():
            sel = [self.tree.focus()]
        return [i for i in sel if i in self.car_by_id]

    def edit_tags_selected(self):
        ids = self._selected_or_focused()
        if not ids:
            self._message(tr("col_tags"), tr("tags_select_first"))
            return
        self._open_tag_dialog(ids)

    def _apply_tag_changes(self, ids, add, remove):
        if self.gd.apply_tags(ids, add, remove):
            self._seen_version = self.store.bump()
            self._set_combo_values(self.tag_combo, self._tag_options())
            self.refresh_table()

    def _open_tag_dialog(self, ids):
        """Toggle existing tags and create new ones; only boxes the user changes
        are applied, so a tag some (not all) selected cars have is left alone."""
        dlg, t = self._dialog(tr("tags_title", n=len(ids)))
        tk.Label(dlg, text=tr("tags_head", n=len(ids)), bg=t["bg"], fg=t["fg"],
                 font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=16, pady=(16, 8))
        box = tk.Frame(dlg, bg=t["card"], highlightthickness=1,
                       highlightbackground=t["border"])
        box.pack(fill="both", padx=16)
        states, initial = {}, {}
        all_tags = self.gd.all_tags()
        for tag in all_tags:
            have = sum(1 for cid in ids if tag in self.tags.get(cid, set()))
            allhave = have == len(ids)
            var = tk.BooleanVar(value=allhave)
            states[tag], initial[tag] = var, allhave
            text = (tag if have in (0, len(ids))
                    else f"{tag}   " + tr("tags_in", have=have, n=len(ids)))
            tk.Checkbutton(box, text=text, variable=var, bg=t["card"], fg=t["fg"],
                           selectcolor=t["panel"], activebackground=t["card"],
                           activeforeground=t["fg"], anchor="w", highlightthickness=0,
                           padx=8).pack(fill="x", anchor="w", pady=1)
        if not all_tags:
            tk.Label(box, text=tr("tags_none"), bg=t["card"],
                     fg=t["muted"], padx=8, pady=6).pack(anchor="w")

        newrow = tk.Frame(dlg, bg=t["bg"])
        newrow.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(newrow, text=tr("tags_new"), bg=t["bg"], fg=t["fg"]).pack(side="left")
        newvar = tk.StringVar()
        ent = tk.Entry(newrow, textvariable=newvar, bg=t["field_bg"], fg=t["field_fg"],
                       insertbackground=t["field_fg"], relief="flat",
                       highlightthickness=1, highlightbackground=t["border"],
                       highlightcolor=t["accent"])
        ent.pack(side="left", fill="x", expand=True, padx=(6, 0), ipady=4)

        def apply_and_close():
            add = {tg for tg, v in states.items() if v.get() and not initial[tg]}
            remove = {tg for tg, v in states.items() if not v.get() and initial[tg]}
            if newvar.get().strip():
                add.add(newvar.get().strip())
            self._apply_tag_changes(ids, add, remove)
            dlg.destroy()

        self._dialog_buttons(dlg, t, [(tr("apply"), apply_and_close, True),
                                      (tr("cancel"), dlg.destroy, False)])
        ent.bind("<Return>", lambda e: apply_and_close())
        self._show_dialog(dlg, focus=ent, wait=False)

    # ------------------------------------------------------------------
    # Web access
    # ------------------------------------------------------------------
    def _start_web(self, save=True):
        try:
            self.web.start()
            self.web_error = ""
        except OSError as exc:
            self.web_error = tr("web_port_error", port=self.web.port,
                                err=exc.strerror or exc)
        if save:
            self.settings["web_enabled"] = self.web.running
            save_settings(self.settings)

    def _stop_web(self):
        self.web.stop()
        self.settings["web_enabled"] = False
        save_settings(self.settings)

    def _open_web_dialog(self):
        dlg, t = self._dialog(tr("web_title"))
        content = tk.Frame(dlg, bg=t["bg"])
        content.pack(fill="both", expand=True)

        def big_entry(parent, text, size):
            e = tk.Entry(parent, bg=t["field_bg"], fg=t["field_fg"], relief="flat",
                         readonlybackground=t["field_bg"], font=("Segoe UI", size),
                         highlightthickness=1, highlightbackground=t["border"],
                         justify="center", width=max(len(text) + 2, 12))
            e.insert(0, text)
            e.configure(state="readonly")
            return e

        def render():
            for w in content.winfo_children():
                w.destroy()
            on = self.web.running
            tk.Label(content, text=tr("web_head"),
                     bg=t["bg"], fg=t["fg"], font=("Segoe UI", 11, "bold")
                     ).pack(anchor="w", padx=18, pady=(16, 2))
            tk.Label(content, text=tr("web_sub"), bg=t["bg"], fg=t["muted"],
                     wraplength=460, justify="left").pack(anchor="w", padx=18)

            status = tk.Frame(content, bg=t["card"], highlightthickness=1,
                              highlightbackground=t["border"])
            status.pack(fill="x", padx=18, pady=12)
            dot = t["owned_fg"] if on else t["muted"]
            tk.Label(status, text="●", bg=t["card"], fg=dot,
                     font=("Segoe UI", 14)).pack(side="left", padx=(12, 6), pady=8)
            tk.Label(status, text=tr("web_is_on") if on else tr("web_is_off"),
                     bg=t["card"], fg=t["fg"], font=("Segoe UI", 10, "bold")
                     ).pack(side="left")
            tk.Button(status, text=tr("turn_off") if on else tr("turn_on"), relief="flat",
                      cursor="hand2", padx=14, pady=3,
                      bg=t["panel"] if on else t["accent"],
                      fg=t["fg"] if on else "#ffffff",
                      activebackground=t["accent"], activeforeground="#ffffff",
                      command=lambda: (self._stop_web() if on else self._start_web(),
                                       self._style_dynamic(), render())
                      ).pack(side="right", padx=10)
            if self.web_error and not on:
                tk.Label(content, text=self.web_error, bg=t["bg"], fg="#e26d6d",
                         wraplength=440, justify="left").pack(anchor="w", padx=18)
            if on:
                urls = self.web.urls() or [f"http://<this-PC-IP>:{self.web.port}"]
                tk.Label(content, text=tr("web_step1"), bg=t["bg"], fg=t["fg"]
                         ).pack(anchor="w", padx=18, pady=(4, 4))
                for u in urls:
                    row = tk.Frame(content, bg=t["bg"])
                    row.pack(fill="x", padx=18, pady=2)
                    big_entry(row, u, 12).pack(side="left", ipady=4)
                    tk.Button(row, text=tr("copy"), relief="flat", cursor="hand2", padx=10,
                              bg=t["panel"], fg=t["fg"], activebackground=t["accent"],
                              activeforeground="#ffffff",
                              command=lambda u=u: (self.clipboard_clear(),
                                                   self.clipboard_append(u))
                              ).pack(side="left", padx=6)
                tk.Label(content, text=tr("web_step2"),
                         bg=t["bg"], fg=t["fg"]).pack(anchor="w", padx=18, pady=(12, 4))
                row = tk.Frame(content, bg=t["bg"])
                row.pack(fill="x", padx=18)
                code = self.web.code
                big_entry(row, f"{code[:3]} {code[3:]}", 20).pack(side="left", ipady=2)
                tk.Button(row, text=tr("new_code"), relief="flat", cursor="hand2", padx=10,
                          bg=t["panel"], fg=t["fg"], activebackground=t["accent"],
                          activeforeground="#ffffff",
                          command=lambda: (self.web.regenerate_code(), render())
                          ).pack(side="left", padx=8)
                tk.Label(content, text=tr("web_new_code_note"),
                         bg=t["bg"], fg=t["muted"]).pack(anchor="w", padx=18, pady=(4, 0))
                tk.Label(content, text=tr("web_firewall"),
                         bg=t["bg"], fg=t["muted"]).pack(anchor="w", padx=18, pady=(2, 0))
            self._dialog_buttons(content, t, [(tr("close"), dlg.destroy, True)])

        render()
        self._show_dialog(dlg, wait=False)

    # ------------------------------------------------------------------
    # Tray, start with Windows
    # ------------------------------------------------------------------
    def _tray_enabled(self):
        return bool(win_tray.IS_WINDOWS and self.tray.hwnd and (
            self.settings.get("minimize_to_tray") or self.settings.get("close_to_tray")))

    def _sync_tray_icon(self):
        """The tray icon is there whenever a tray option is on."""
        if self._tray_enabled():
            self.tray.show_icon()
        else:
            self.tray.hide_icon()

    def _queue_synced_settings(self, values):
        """Called by the sync thread; False while closing (the values can't be applied)."""
        if self._quitting:
            return False
        self._tray_events.put(("settings", values))
        return True

    def _synced_settings(self):
        """The preferences shared through cloud sync (read from the sync thread)."""
        values = {"language": i18n.get_language(), "theme": self.theme_name}
        for key in SYNCED_SETTINGS:
            if key not in values and key in self.settings:
                values[key] = self.settings[key]
        return values

    def _apply_synced_settings(self, values):
        """Preferences changed on another device (runs on the Tk thread)."""
        lang = values.get("language")
        if lang in i18n.LANGUAGE_CODES and lang != i18n.get_language():
            self.set_language(lang)
        for key in ("minimize_to_tray", "close_to_tray", "start_minimized"):
            if key in values:
                self.settings[key] = bool(values[key])
        if isinstance(values.get("columns"), dict):
            self.settings["columns"] = values["columns"]
            if not isinstance(values.get("view"), dict):
                self._apply_view(self.active_game)
        if isinstance(values.get("view"), dict):
            self.settings["view"] = values["view"]
            self._apply_view(self.active_game)
        theme = values.get("theme")
        if theme in THEMES and theme != self.theme_name:
            self.apply_theme(theme)
            self.settings["theme"] = theme
        save_settings(self.settings)
        self._sync_tray_icon()
        self.refresh_table()

    def _poll_tray(self):
        """Run tray clicks and synced settings (queued by other threads) on the Tk thread."""
        while True:
            try:
                event = self._tray_events.get_nowait()
            except queue.Empty:
                break
            try:
                if isinstance(event, tuple) and event[0] == "settings":
                    self._apply_synced_settings(event[1])
                elif event == "open":
                    self.show_window()
                elif event == "web":
                    if self.web.running:
                        self._stop_web()
                    else:
                        self._start_web()
                    self._style_dynamic()
                elif event == "quit":
                    self.quit_app()
                    return
            # one bad event must not stop the tray (Open/Quit would die with it)
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        self.after(150, self._poll_tray)

    def _on_configure_root(self, event=None):
        """Track maximized state and normal geometry for restore / saving."""
        if event is not None and event.widget is not self:
            return
        state = self.state()
        if state == "zoomed":
            self._restore_zoomed = True
        elif state == "normal":
            self._restore_zoomed = False
            self._normal_geometry = self.geometry()

    def _on_unmap(self, event):
        if event.widget is self and self.settings.get("minimize_to_tray"):
            self.after_idle(self._iconic_to_tray)

    def _iconic_to_tray(self):
        if self._tray_enabled() and self.state() == "iconic":
            self.withdraw()

    def hide_to_tray(self):
        self._save_view()
        self.withdraw()

    def show_window(self):
        """Bring the window back from the tray / taskbar and to the front."""
        self.deiconify()
        if self._restore_zoomed:
            self.state("zoomed")
        self.lift()
        self.attributes("-topmost", True)
        self.after(150, lambda: self.attributes("-topmost", False))
        self.focus_force()
        self._apply_titlebar_theme()

    def _refresh_startup_entry(self):
        """Keep the Run entry pointing at this exe if it was moved (frozen only)."""
        if not getattr(sys, "frozen", False):
            return
        cmd = win_tray.get_startup()
        if cmd:
            minimized = win_tray.MINIMIZED_FLAG in cmd
            if cmd != win_tray.launch_command(minimized):
                win_tray.set_startup(True, minimized)

    # ------------------------------------------------------------------
    # Settings dialog
    # ------------------------------------------------------------------
    def _open_settings_dialog(self):
        dlg, _t = self._dialog(tr("set_title"))
        content = tk.Frame(dlg)
        content.pack(fill="both", expand=True)
        win = win_tray.IS_WINDOWS
        state = {"port_msg": ""}
        self._settings_dlg = dlg

        def set_opt(key, var):
            self.settings[key] = bool(var.get())
            save_settings(self.settings)
            self._sync_tray_icon()

        def set_theme(name):
            if name != self.theme_name:
                self.apply_theme(name)
                self.refresh_table()
                dlg.configure(bg=THEMES[name]["bg"])
                self._apply_titlebar_theme(dlg)
                render()

        def change_startup(enabled, minimized):
            if not win_tray.set_startup(enabled, minimized):
                self._message(tr("start_windows"), tr("startup_error"), kind="error")
            render()

        def apply_port(entry):
            raw = entry.get().strip()
            if not raw.isdigit() or not 1024 <= int(raw) <= 65535:
                state["port_msg"] = tr("port_invalid")
                render()
                return
            port = int(raw)
            was_on = self.web.running
            if was_on:
                self.web.stop()
            self.web.port = port
            self.settings["web_port"] = port
            save_settings(self.settings)
            if was_on:
                self._start_web()
            state["port_msg"] = (self.web_error if was_on and not self.web.running
                                 else tr("port_set", port=port))
            self._style_dynamic()
            render()

        def set_lang(code):
            if code != i18n.get_language():
                self.set_language(code)
                dlg.title(tr("set_title"))
                render()

        def open_web():
            dlg.destroy()
            self._open_web_dialog()

        def open_folder(folder):
            if hasattr(os, "startfile"):
                os.startfile(folder)  # pylint: disable=no-member

        def run_sync_job(job):
            """Run a network step off the Tk thread, re-render when it ends."""
            state["sync_busy"] = True
            state["sync_msg"] = ""
            render()
            result = {}

            def work():
                try:
                    job()
                except cloud_sync.SyncError as exc:
                    result["err"] = exc.kind
                except Exception:  # pylint: disable=broad-exception-caught
                    result["err"] = "internal"

            th = threading.Thread(target=work, daemon=True)
            th.start()

            def wait():
                if th.is_alive():
                    dlg.after(250, wait)
                    return
                state["sync_busy"] = False
                if result.get("err"):
                    state["sync_msg"] = tr("sync_err_" + result["err"])
                if dlg.winfo_exists():
                    render()
            dlg.after(250, wait)

        def sync_connect(entry):
            token = entry.get().strip()
            if token:
                run_sync_job(lambda: self.sync.connect(token))

        def sync_disconnect():
            self.sync.disconnect()
            state["sync_msg"] = ""
            state["pair"] = ""
            render()

        def sync_pair():
            if not self.web.running:
                state["pair"] = ""
                state["sync_msg"] = tr("sync_pair_need_web")
            else:
                state["sync_msg"] = ""
                state["pair"] = self.web.start_pairing()
            render()

        def when(ts):
            if not ts:
                return tr("sync_never")
            fmt = "%Y-%m-%d %H:%M" if i18n.get_language() == "en" else "%d/%m/%Y %H:%M"
            return time.strftime(fmt, time.localtime(ts))

        def render():
            t = THEMES[self.theme_name]
            for w in content.winfo_children():
                w.destroy()
            content.configure(bg=t["bg"])
            cols = tk.Frame(content, bg=t["bg"])
            cols.pack(fill="both", expand=True, padx=(0, 4))
            left = tk.Frame(cols, bg=t["bg"], width=470)
            right = tk.Frame(cols, bg=t["bg"], width=470)
            left.pack(side="left", fill="y", anchor="n")
            right.pack(side="left", fill="y", anchor="n")
            column = {"cur": left}

            def section(title):
                parent = column["cur"]
                tk.Label(parent, text=title.upper(), bg=t["bg"], fg=t["muted"],
                         font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=20,
                                                            pady=(14, 4))
                card = tk.Frame(parent, bg=t["card"], highlightthickness=1,
                                highlightbackground=t["border"])
                card.pack(fill="x", padx=(18, 4))
                return card

            def check(parent, text, value, cmd, hint=None, indent=0, enabled=True):
                var = tk.BooleanVar(value=bool(value))
                cb = tk.Checkbutton(parent, text=text, variable=var, bg=t["card"],
                                    fg=t["fg"], selectcolor=t["field_bg"],
                                    activebackground=t["card"], activeforeground=t["fg"],
                                    disabledforeground=t["muted"], highlightthickness=0,
                                    bd=0, anchor="w", cursor="hand2",
                                    font=("Segoe UI", 10),
                                    command=lambda: cmd(var))
                cb.pack(fill="x", padx=(12 + indent, 12), pady=(8, 0 if hint else 8))
                if not enabled:
                    cb.configure(state="disabled", cursor="arrow")
                if hint:
                    tk.Label(parent, text=hint, bg=t["card"], fg=t["muted"],
                             font=("Segoe UI", 8), justify="left"
                             ).pack(anchor="w", padx=(36 + indent, 12), pady=(0, 6))
                return cb

            def small_btn(parent, text, cmd, primary=False):
                return tk.Button(parent, text=text, command=cmd, relief="flat",
                                 cursor="hand2", padx=12, pady=2,
                                 bg=t["accent"] if primary else t["panel"],
                                 fg="#ffffff" if primary else t["fg"],
                                 activebackground=t["accent"], activeforeground="#ffffff")

            # Appearance
            def seg_button(parent, label, on, cmd):
                tk.Button(parent, text=label, relief="flat", cursor="hand2", padx=12,
                          pady=2, bg=t["accent"] if on else t["panel"],
                          fg="#ffffff" if on else t["fg"],
                          activebackground=t["accent"], activeforeground="#ffffff",
                          command=cmd).pack(side="left")

            card = section(tr("set_appearance"))
            row = tk.Frame(card, bg=t["card"])
            row.pack(fill="x", padx=12, pady=(10, 4))
            tk.Label(row, text=tr("set_language"), bg=t["card"], fg=t["fg"],
                     font=("Segoe UI", 10)).pack(side="left")
            seg = tk.Frame(row, bg=t["card"])
            seg.pack(side="right")
            for code, label in i18n.LANGUAGES:
                seg_button(seg, label, code == i18n.get_language(),
                           lambda c=code: set_lang(c))
            row = tk.Frame(card, bg=t["card"])
            row.pack(fill="x", padx=12, pady=(4, 10))
            tk.Label(row, text=tr("set_theme"), bg=t["card"], fg=t["fg"],
                     font=("Segoe UI", 10)).pack(side="left")
            seg = tk.Frame(row, bg=t["card"])
            seg.pack(side="right")
            for name, label in (("dark", tr("theme_dark")), ("light", tr("theme_light"))):
                on = self.theme_name == name
                tk.Button(seg, text=label, relief="flat", cursor="hand2", padx=14, pady=2,
                          bg=t["accent"] if on else t["panel"],
                          fg="#ffffff" if on else t["fg"],
                          activebackground=t["accent"], activeforeground="#ffffff",
                          command=lambda n=name: set_theme(n)).pack(side="left")

            # Window
            card = section(tr("set_window"))
            check(card, tr("min_tray"), self.settings.get("minimize_to_tray"),
                  lambda v: set_opt("minimize_to_tray", v),
                  hint=tr("min_tray_hint") if win else tr("only_windows"), enabled=win)
            check(card, tr("close_tray"), self.settings.get("close_to_tray"),
                  lambda v: set_opt("close_to_tray", v),
                  hint=tr("close_tray_hint"), enabled=win)
            check(card, tr("start_min"), self.settings.get("start_minimized"),
                  lambda v: set_opt("start_minimized", v), hint=tr("start_min_hint"))

            # Startup
            card = section(tr("set_startup"))
            cmd = win_tray.get_startup()
            startup_on = cmd is not None
            startup_min = (win_tray.MINIMIZED_FLAG in cmd) if cmd else True
            check(card, tr("start_windows"), startup_on,
                  lambda v: change_startup(bool(v.get()), startup_min), enabled=win)
            check(card, tr("start_windows_min"), startup_min,
                  lambda v: change_startup(True, bool(v.get())),
                  indent=22, enabled=win and startup_on)

            # Web access
            column["cur"] = right
            card = section(tr("set_web"))
            row = tk.Frame(card, bg=t["card"])
            row.pack(fill="x", padx=12, pady=(10, 4))
            on = self.web.running
            tk.Label(row, text="●", bg=t["card"], fg=t["owned_fg"] if on else t["muted"],
                     font=("Segoe UI", 12)).pack(side="left")
            urls = self.web.urls() if on else []
            word = tr("web_state_on") if on else tr("web_state_off")
            status = f"{word} · {urls[0]}" if on and urls else word
            tk.Label(row, text=status, bg=t["card"], fg=t["fg"],
                     font=("Segoe UI", 10)).pack(side="left", padx=(4, 0))
            small_btn(row, tr("manage"), open_web, primary=True).pack(side="right")
            row = tk.Frame(card, bg=t["card"])
            row.pack(fill="x", padx=12, pady=(4, 10))
            tk.Label(row, text=tr("port"), bg=t["card"], fg=t["fg"],
                     font=("Segoe UI", 10)).pack(side="left")
            port_entry = tk.Entry(row, width=7, bg=t["field_bg"], fg=t["field_fg"],
                                  insertbackground=t["field_fg"], relief="flat",
                                  highlightthickness=1, highlightbackground=t["border"],
                                  highlightcolor=t["accent"], font=("Segoe UI", 10),
                                  justify="center")
            port_entry.insert(0, str(self.web.port))
            port_entry.pack(side="left", padx=8, ipady=2)
            port_entry.bind("<Return>", lambda e: apply_port(port_entry))
            small_btn(row, tr("apply"), lambda: apply_port(port_entry)).pack(side="left")
            if state["port_msg"]:
                tk.Label(row, text=state["port_msg"], bg=t["card"], fg=t["muted"],
                         font=("Segoe UI", 8)).pack(side="left", padx=8)

            # Cloud sync
            card = section(tr("sync_title"))
            tk.Label(card, text=tr("sync_desc"), bg=t["card"], fg=t["muted"],
                     font=("Segoe UI", 9), wraplength=400, justify="left"
                     ).pack(anchor="w", padx=12, pady=(10, 6))
            busy = state.get("sync_busy") or self.sync.busy
            if self.sync.connected:
                row = tk.Frame(card, bg=t["card"])
                row.pack(fill="x", padx=12)
                tk.Label(row, text="●", bg=t["card"],
                         fg="#e26d6d" if self.sync.last_error else t["owned_fg"],
                         font=("Segoe UI", 12)).pack(side="left")
                tk.Label(row, text=tr("sync_connected", login=self.sync.login or "?"),
                         bg=t["card"], fg=t["fg"], font=("Segoe UI", 10)
                         ).pack(side="left", padx=(4, 0))
                tk.Label(card, text=tr("sync_last", when=when(self.sync.last_sync)),
                         bg=t["card"], fg=t["muted"], font=("Segoe UI", 9)
                         ).pack(anchor="w", padx=12, pady=(2, 0))
                tk.Label(card, text=tr("sync_auto"), bg=t["card"], fg=t["muted"],
                         font=("Segoe UI", 8), wraplength=400, justify="left"
                         ).pack(anchor="w", padx=12, pady=(2, 6))
                row = tk.Frame(card, bg=t["card"])
                row.pack(fill="x", padx=12, pady=(0, 10))
                b = small_btn(row, tr("sync_syncing") if busy else tr("sync_now"),
                              lambda: run_sync_job(self.sync.sync_now), primary=True)
                b.pack(side="left")
                if busy:
                    b.configure(state="disabled")
                small_btn(row, tr("sync_open_gist"),
                          lambda: webbrowser.open(self.sync.gist_url())
                          ).pack(side="left", padx=6)
                small_btn(row, tr("sync_disconnect"), sync_disconnect).pack(side="right")
                row = tk.Frame(card, bg=t["card"])
                row.pack(fill="x", padx=12, pady=(0, 10))
                small_btn(row, tr("sync_pair"), sync_pair).pack(side="left")
                if state.get("pair") and self.web.pairing_active() \
                        and self.web.pair_code == state["pair"]:
                    code = state["pair"]
                    until = time.strftime("%H:%M", time.localtime(self.web.pair_until))
                    box = tk.Frame(card, bg=t["card"])
                    box.pack(fill="x", padx=12, pady=(0, 10))
                    tk.Label(box, text=tr("sync_pair_code", code=f"{code[:3]} {code[3:]}",
                                          until=until),
                             bg=t["card"], fg=t["accent"], font=("Segoe UI", 11, "bold"),
                             wraplength=400, justify="left").pack(anchor="w")
                    tk.Label(box, text=tr("sync_pair_hint"), bg=t["card"], fg=t["muted"],
                             font=("Segoe UI", 8), wraplength=400, justify="left"
                             ).pack(anchor="w")
            else:
                tk.Label(card, text=tr("sync_token_label"), bg=t["card"], fg=t["fg"],
                         font=("Segoe UI", 9)).pack(anchor="w", padx=12)
                row = tk.Frame(card, bg=t["card"])
                row.pack(fill="x", padx=12, pady=(4, 6))
                tok = tk.Entry(row, show="•", bg=t["field_bg"], fg=t["field_fg"],
                               insertbackground=t["field_fg"], relief="flat",
                               highlightthickness=1, highlightbackground=t["border"],
                               highlightcolor=t["accent"], font=("Segoe UI", 10))
                tok.pack(side="left", fill="x", expand=True, ipady=3)
                tok.bind("<Return>", lambda e: sync_connect(tok))
                b = small_btn(row, tr("sync_connecting") if busy else tr("sync_connect"),
                              lambda: sync_connect(tok), primary=True)
                b.pack(side="left", padx=(6, 0))
                if busy:
                    b.configure(state="disabled")
                row = tk.Frame(card, bg=t["card"])
                row.pack(fill="x", padx=12, pady=(0, 10))
                small_btn(row, tr("sync_create_token"),
                          lambda: webbrowser.open(cloud_sync.TOKEN_URL)).pack(side="left")
                tk.Label(row, text=tr("sync_token_hint"), bg=t["card"], fg=t["muted"],
                         font=("Segoe UI", 8), wraplength=280, justify="left"
                         ).pack(side="left", padx=8)
            msg = state.get("sync_msg") or (
                tr("sync_err_" + self.sync.last_error) if self.sync.last_error else "")
            if msg:
                tk.Label(card, text=msg, bg=t["card"], fg="#e26d6d", font=("Segoe UI", 9),
                         wraplength=400, justify="left").pack(anchor="w", padx=12,
                                                              pady=(0, 10))

            # Data
            card = section(tr("set_data"))
            tk.Label(card, text=tr("data_where"), bg=t["card"],
                     fg=t["muted"], font=("Segoe UI", 9)).pack(anchor="w", padx=12,
                                                               pady=(10, 2))
            row = tk.Frame(card, bg=t["card"])
            row.pack(fill="x", padx=12, pady=(0, 10))
            folder = app_dir()
            small_btn(row, tr("open_folder"), lambda: open_folder(folder)).pack(side="right")
            tk.Label(row, text=folder, bg=t["card"], fg=t["fg"], font=("Segoe UI", 9),
                     wraplength=300, justify="left").pack(side="left")
            tk.Label(card, text=tr("data_backups"), bg=t["card"], fg=t["muted"],
                     font=("Segoe UI", 9), wraplength=400,
                     justify="left").pack(anchor="w", padx=12, pady=(0, 2))
            row = tk.Frame(card, bg=t["card"])
            row.pack(fill="x", padx=12, pady=(0, 10))
            backups = self.sync.backup_dir

            def open_backups():
                os.makedirs(backups, exist_ok=True)
                open_folder(backups)
            small_btn(row, tr("open_backups"), open_backups).pack(side="right")
            tk.Label(row, text=backups, bg=t["card"], fg=t["fg"], font=("Segoe UI", 9),
                     wraplength=300, justify="left").pack(side="left")

            foot = self._dialog_buttons(content, t, [(tr("close"), dlg.destroy, True)])
            tk.Label(foot, text=f"Forza Car Tracker v{APP_VERSION}", bg=t["bg"],
                     fg=t["muted"], font=("Segoe UI", 8)).pack(side="left")

        render()
        self._show_dialog(dlg, wait=False)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    def export_cars_txt(self, cars, suggested, title):
        if not cars:
            self._message(tr("export_title"), tr("export_nothing"))
            return
        path = filedialog.asksaveasfilename(
            title=tr("export_dialog"), defaultextension=".txt", initialfile=suggested,
            filetypes=[(tr("export_txt"), "*.txt"), (tr("export_all_files"), "*.*")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                heading = f"{GAMES[self.active_game]['label']} - {title} ({len(cars)})"
                f.write(heading + "\n" + "=" * len(heading) + "\n\n")
                for i, c in enumerate(cars, 1):
                    mark = "[x]" if c["_id"] in self.owned else "[ ]"
                    parts = [c.get("Car Type", ""), c.get("Car Class", ""),
                             c.get("Country", ""), c.get("Collection", ""),
                             c.get("Add-Ons", ""),
                             i18n.season_name(c.get("Added", ""))
                             if c.get("Added") != "Launch" else ""]
                    details = " - ".join(p for p in parts if p)
                    f.write(f"{i:>3}. {mark} {c.get('Car Name', '')}\n")
                    if details:
                        f.write(f"      {details}\n")
        except OSError as exc:
            self._message(tr("export_error"), str(exc), kind="error")
            return
        self._message(tr("export_title"), tr("export_done", n=len(cars), path=path))

    def export_results(self):
        cars = self.visible_cars()
        car_query.sort_cars(cars, self.sort_col, self.sort_reverse, self.gd)
        self.export_cars_txt(cars, "forza_cars_results.txt", tr("export_results_head"))

    def export_selected(self):
        cars = [self.car_by_id[i] for i in self.tree.selection() if i in self.car_by_id]
        self.export_cars_txt(cars, "forza_cars_selected.txt", tr("export_selected_head"))

    # ------------------------------------------------------------------
    # Language
    # ------------------------------------------------------------------
    def _update_tray_labels(self):
        self.tray.labels = {"open": tr("tray_open"), "web": tr("tray_web"),
                            "quit": tr("tray_quit")}

    def set_language(self, code):
        """Switch the interface language and rebuild the window in place."""
        if code == i18n.get_language() or code not in i18n.LANGUAGE_CODES:
            return
        self._save_view()
        i18n.set_language(code)
        _refresh_labels()
        self.settings["language"] = code
        save_settings(self.settings)
        self.web.lang = code
        self._update_tray_labels()
        self._rebuild_ui()

    def _rebuild_ui(self):
        """Recreate every widget of the main window (texts are set at build time)."""
        keep = list(self.tree.selection())
        self.game_tabs.destroy()
        self._themed = []
        self._build_ui()
        self._build_advanced_panel()
        self._sync_game_widgets()
        self.apply_theme(self.theme_name)
        self._apply_view(self.active_game)
        self.refresh_table(keep_selection=keep)

    # ------------------------------------------------------------------
    # Theming
    # ------------------------------------------------------------------
    def toggle_theme(self):
        self.apply_theme("light" if self.theme_name == "dark" else "dark")
        self.refresh_table()

    def apply_theme(self, name):
        """Apply the named theme ('light'/'dark') to every widget."""
        self.theme_name = name
        t = THEMES[name]
        # theme_use() resets every style, so all configure() calls come after it
        self.style.theme_use("clam")
        self.configure(bg=t["bg"])

        roles = {
            "frame": {"bg": t["bg"]},
            "head": {"bg": t["header_bg"]},
            "head_label": {"bg": t["header_bg"], "fg": HEADER_BTN["muted"]},
            "head_title": {"bg": t["header_bg"], "fg": "#ffffff"},
            "head_btn": {"bg": HEADER_BTN["bg"], "fg": HEADER_BTN["fg"],
                         "activebackground": t["accent"], "activeforeground": "#ffffff"},
            "label": {"bg": t["bg"], "fg": t["fg"]},
            "muted": {"bg": t["bg"], "fg": t["muted"]},
            "accent_text": {"bg": t["bg"], "fg": t["accent"]},
            "sep": {"bg": t["border"]},
            "btn": {"bg": t["panel"], "fg": t["fg"], "activebackground": t["accent"],
                    "activeforeground": "#ffffff"},
            "ok_btn": {"bg": t["panel"], "fg": t["owned_fg"],
                       "activebackground": t["accent"], "activeforeground": "#ffffff"},
            "seg": {"activebackground": t["accent"], "activeforeground": "#ffffff"},
            "toggle": {"activeforeground": "#ffffff", "activebackground": t["accent"]},
            "card": {"bg": t["card"], "highlightbackground": t["border"],
                     "highlightcolor": t["border"]},
            "card_label": {"bg": t["card"], "fg": t["fg"]},
            "card_muted": {"bg": t["card"], "fg": t["muted"]},
            "footer": {"bg": t["panel"]},
            "footer_label": {"bg": t["panel"], "fg": t["fg"]},
            "footer_muted": {"bg": t["panel"], "fg": t["muted"]},
            "footer_new": {"bg": t["panel"], "fg": t["new_fg"]},
            "search_box": {"bg": t["field_bg"], "highlightbackground": t["border"],
                           "highlightcolor": t["accent"]},
            "search_icon": {"bg": t["field_bg"], "fg": t["muted"]},
            "search_hint": {"bg": t["field_bg"], "fg": t["muted"]},
            "search_entry": {"bg": t["field_bg"], "fg": t["field_fg"],
                             "insertbackground": t["field_fg"]},
            "search_btn": {"bg": t["field_bg"], "fg": t["muted"],
                           "activebackground": t["panel"], "activeforeground": t["fg"]},
            "menu": {"bg": t["panel"], "fg": t["fg"], "activebackground": t["accent"],
                     "activeforeground": "#ffffff", "borderwidth": 0},
        }
        for widget, role in self._themed:
            try:
                widget.configure(**roles[role])
            except tk.TclError:
                pass

        # notebook (game tabs): no light borders around the page
        self.style.configure("TNotebook", background=t["header_bg"], borderwidth=0,
                             bordercolor=t["header_bg"], lightcolor=t["header_bg"],
                             darkcolor=t["header_bg"], tabmargins=(8, 6, 8, 0))
        # Tabs sit on the dark header strip in both themes: the selected one is
        # a lit panel with accent text, the others blend into the strip.
        self.style.configure("TNotebook.Tab", background=t["header_bg"],
                             foreground=HEADER_BTN["muted"], padding=(18, 7),
                             borderwidth=0, bordercolor=t["header_bg"],
                             lightcolor=t["header_bg"], darkcolor=t["header_bg"],
                             focuscolor=HEADER_BTN["bg"], font=("Segoe UI", 10, "bold"))
        self.style.map("TNotebook.Tab",
                       background=[("selected", HEADER_BTN["bg"]),
                                   ("active", "#1c1e27")],
                       foreground=[("selected", "#ffffff"), ("active", HEADER_BTN["fg"])],
                       lightcolor=[("selected", HEADER_BTN["bg"])],
                       darkcolor=[("selected", HEADER_BTN["bg"])],
                       expand=[("selected", (0, 0, 0, 0))])

        for st in ("TProgressbar", "Horizontal.TProgressbar"):
            self.style.configure(st, background=t["accent"], troughcolor=t["bar_trough"],
                                 bordercolor=t["bar_trough"], lightcolor=t["accent"],
                                 darkcolor=t["accent"], borderwidth=0, thickness=14)

        self.style.configure("Treeview", background=t["tree_bg"],
                             fieldbackground=t["tree_bg"], foreground=t["tree_fg"],
                             rowheight=27, borderwidth=0, bordercolor=t["tree_bg"],
                             lightcolor=t["tree_bg"], darkcolor=t["tree_bg"],
                             font=("Segoe UI", 9))
        self.style.map("Treeview", background=[("selected", t["sel_bg"])],
                       foreground=[("selected", t["sel_fg"])])
        self.style.configure("Treeview.Heading", background=t["heading_bg"],
                             foreground=t["heading_fg"], relief="flat", padding=(8, 6),
                             borderwidth=0, bordercolor=t["heading_bg"],
                             lightcolor=t["heading_bg"], darkcolor=t["heading_bg"],
                             font=("Segoe UI", 9, "bold"))
        self.style.map("Treeview.Heading", background=[("active", t["accent"])],
                       foreground=[("active", "#ffffff")])

        self.style.configure("TCombobox", fieldbackground=t["field_bg"],
                             background=t["panel"], foreground=t["field_fg"],
                             arrowcolor=t["fg"], bordercolor=t["border"],
                             lightcolor=t["field_bg"], darkcolor=t["field_bg"],
                             insertcolor=t["field_fg"], relief="flat", padding=4)
        self.style.map("TCombobox",
                       fieldbackground=[("readonly", t["field_bg"]),
                                        ("disabled", t["panel"])],
                       foreground=[("readonly", t["field_fg"]), ("disabled", t["muted"])],
                       background=[("active", t["panel"]), ("pressed", t["panel"])],
                       arrowcolor=[("active", t["accent"]), ("disabled", t["muted"])],
                       bordercolor=[("focus", t["accent"])],
                       selectbackground=[("focus", t["accent"])],
                       selectforeground=[("focus", "#ffffff")])
        self.option_add("*TCombobox*Listbox.background", t["field_bg"])
        self.option_add("*TCombobox*Listbox.foreground", t["field_fg"])
        self.option_add("*TCombobox*Listbox.selectBackground", t["accent"])
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.option_add("*TCombobox*Listbox.borderWidth", 0)
        for combo in self._all_combos():
            try:   # restyle drop-downs that already exist so a toggle applies now
                popdown = self.tk.call("ttk::combobox::PopdownWindow", combo)
                self.tk.call(popdown + ".f.l", "configure", "-background", t["field_bg"],
                             "-foreground", t["field_fg"], "-selectbackground",
                             t["accent"], "-selectforeground", "#ffffff")
            except tk.TclError:
                pass

        for orient in ("Vertical.TScrollbar", "Horizontal.TScrollbar"):
            self.style.configure(orient, background=t["heading_bg"], troughcolor=t["bg"],
                                 bordercolor=t["bg"], lightcolor=t["heading_bg"],
                                 darkcolor=t["heading_bg"], arrowcolor=t["muted"],
                                 relief="flat", borderwidth=0, gripcount=0)
            self.style.map(orient, background=[("active", t["accent"]),
                                               ("pressed", t["accent"])],
                           arrowcolor=[("active", "#ffffff")])

        self.tree.tag_configure("odd", background=t["tree_bg"], foreground=t["tree_fg"])
        self.tree.tag_configure("even", background=t["tree_alt"], foreground=t["tree_fg"])
        self.tree.tag_configure("new", foreground=t["new_fg"])
        self.tree.tag_configure("owned", foreground=t["owned_fg"])

        self._update_search_hint()
        self._style_dynamic()
        self.settings["theme"] = name
        save_settings(self.settings)
        self._apply_titlebar_theme()

    def _apply_titlebar_theme(self, win=None):
        """Tint a window's Windows title bar to match the theme (DWM; no-op elsewhere)."""
        if sys.platform != "win32":
            return
        win = win or self
        try:
            win.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
            want_dark = ctypes.c_int(1 if self.theme_name == "dark" else 0)
            # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 2004+/11); 19 = older builds
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(want_dark),
                        ctypes.sizeof(want_dark)) == 0:
                    break
        except (OSError, AttributeError, tk.TclError):
            pass

    # ---- themed dialogs ----
    def _dialog(self, title):
        t = THEMES[self.theme_name]
        dlg = tk.Toplevel(self)
        dlg.withdraw()               # hidden until the title bar is themed
        dlg.title(title)
        dlg.configure(bg=t["bg"])
        dlg.transient(self)
        dlg.resizable(False, False)
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        return dlg, t

    @staticmethod
    def _dialog_buttons(parent, t, buttons):
        row = tk.Frame(parent, bg=t["bg"])
        row.pack(fill="x", padx=16, pady=14)
        for text, cmd, primary in buttons:
            tk.Button(row, text=text, command=cmd, relief="flat", cursor="hand2",
                      padx=16, pady=3, bg=t["accent"] if primary else t["panel"],
                      fg="#ffffff" if primary else t["fg"], activebackground=t["accent"],
                      activeforeground="#ffffff").pack(side="right", padx=(6, 0))
        return row

    def _show_dialog(self, dlg, focus=None, wait=True):
        dlg.update_idletasks()
        px, py = self.winfo_rootx(), self.winfo_rooty()
        pw, ph = self.winfo_width(), self.winfo_height()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        dlg.geometry(f"+{px + max(0, (pw - w) // 2)}+{py + max(0, (ph - h) // 3)}")
        self._apply_titlebar_theme(dlg)
        dlg.deiconify()
        (focus or dlg).focus_set()
        dlg.grab_set()
        if wait:
            self.wait_window(dlg)

    def _message(self, title, text, kind="info"):
        """Theme-matching replacement for messagebox popups."""
        dlg, t = self._dialog(title)
        icon = "⚠" if kind in ("error", "warn") else "ℹ"
        icon_fg = "#e26d6d" if kind == "error" else (
            "#e0a106" if kind == "warn" else t["accent"])
        row = tk.Frame(dlg, bg=t["bg"])
        row.pack(fill="both", padx=18, pady=(18, 4))
        tk.Label(row, text=icon, bg=t["bg"], fg=icon_fg,
                 font=("Segoe UI", 20, "bold")).pack(side="left", padx=(0, 12))
        tk.Label(row, text=text, bg=t["bg"], fg=t["fg"], justify="left",
                 wraplength=380).pack(side="left", anchor="w")
        self._dialog_buttons(dlg, t, [(tr("ok"), dlg.destroy, True)])
        dlg.bind("<Return>", lambda e: dlg.destroy())
        self._show_dialog(dlg)

    # ------------------------------------------------------------------
    def on_close(self):
        """X button: hide to the tray if that option is on, otherwise quit."""
        if self.settings.get("close_to_tray") and self._tray_enabled():
            self.hide_to_tray()
        else:
            self.quit_app()

    def quit_app(self):
        """Save view state, theme and window geometry, stop the servers, close.
        Nothing here may keep the window from closing."""
        self._quitting = True
        if self._save_after is not None:
            try:
                self.after_cancel(self._save_after)
            except (tk.TclError, ValueError):
                pass
            self._save_after = None
        steps = (self._drain_synced_settings, self._save_on_quit, self.withdraw,
                 self.web.stop, self._final_sync, self.tray.stop)
        for step in steps:
            try:
                step()
            except Exception:  # pylint: disable=broad-exception-caught
                pass
        self.destroy()

    def _drain_synced_settings(self):
        """Apply preferences the sync thread queued but the Tk loop hasn't run yet,
        so the final sync doesn't push the old local values back over them."""
        while True:
            try:
                event = self._tray_events.get_nowait()
            except queue.Empty:
                return
            if isinstance(event, tuple) and event[0] == "settings":
                try:
                    self._apply_synced_settings(event[1])
                except Exception:  # pylint: disable=broad-exception-caught
                    pass

    def _save_on_quit(self):
        self.settings.setdefault("view", {})[self.active_game] = self._capture_view()
        self.settings["theme"] = self.theme_name
        self._on_configure_root()
        self.settings["maximized"] = self._restore_zoomed
        if self._normal_geometry:
            self.settings["geometry"] = self._normal_geometry
        save_settings(self.settings)

    def _final_sync(self):
        self.sync.timeout = 6           # don't hold the close for long
        self.sync.stop(final_sync=True)

if __name__ == "__main__":
    if not win_tray.claim_single_instance():
        sys.exit(0)          # the running copy was asked to show its window
    try:
        app = CarTracker()
        app.mainloop()
    # Intentionally broad: the top-level safety net shows any startup failure
    # instead of the window vanishing silently.
    except Exception as exc:  # pylint: disable=broad-exception-caught
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(tr("error_title"), str(exc))
        except tk.TclError:
            print("Error:", exc)
        raise

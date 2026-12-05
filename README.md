# 🏎️ Forza Horizon Car Collection Tracker

A desktop app to track which **Forza Horizon 6** and **Forza Horizon 5** cars
you own: smart search, filters, tags, series tracking, light/dark themes and
cloud sync with your other PCs and the **Steam Deck**. Built with Python +
Tkinter (no runtime dependencies) and packaged into a single Windows `.exe`.

[![Release](https://img.shields.io/github/v/release/K1tsune12/forza-car-tracker?color=4f8cff)](https://github.com/K1tsune12/forza-car-tracker/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/K1tsune12/forza-car-tracker/total?color=5ad17a)](https://github.com/K1tsune12/forza-car-tracker/releases)
![Platform](https://img.shields.io/badge/platform-Windows-0078d6)
![Python](https://img.shields.io/badge/python-3.x-ffc857)
[![Steam Deck](https://img.shields.io/badge/Steam%20Deck-plugin-c77dff)](https://github.com/K1tsune12/decky-forza-car-tracker)

## ⬇️ Download

Grab the latest **Forza-Car-Tracker-vX.Y.Z.exe** from
[Releases](https://github.com/K1tsune12/forza-car-tracker/releases/latest) and
run it: single file, no install. Your progress is saved next to the app, so
updating is just replacing the `.exe`.

On a **Steam Deck**? The
[Decky plugin](https://github.com/K1tsune12/decky-forza-car-tracker) shows the
same lists in Gaming Mode and syncs with this app.

## ✨ Features

- 🎮 **Two games in tabs**: **Forza Horizon 6** (681 cars) and **Forza Horizon 5**
  (902 cars). Each game keeps its own progress, tags and view.
- ☑️ **Check off the cars you own**: click the *Have* box, double-click a row or
  press **Space**. Progress is saved automatically.
- ★ **New cars**: every FH6 car records the series it arrived in (*Added*
  column). The **★ New (Series N)** button shows the newest series in one click,
  and the footer counts how many of them you have.
- 🔍 **Smart search** with field filters (see below). Results update as you type.
- ☰ **Filters panel**: Make, Car Type, Country, Collection, Add-Ons, Tags, a
  Class range (e.g. A to S1), a Year range and Added. Filters apply as soon as
  you pick a value, and a summary shows what is active.
- 🏷️ **Tags**: label cars (e.g. *to tune later*) and filter by them.
- 🖱️ **Right-click menu**: mark owned/missing, edit tags, filter by this make,
  type, class or series, copy names.
- 🧱 **Columns**: right-click a column title to hide or show columns; each game
  keeps its own choice.
- 🌐 **Web access**: open the list on a phone, Steam Deck or browser on the same
  network while the app is open (see below).
- ☁️ **Cloud sync**: keep progress in step across PCs and the Steam Deck plugin
  through a secret GitHub gist (see below).
- 🔔 **Tray and startup**: minimize or close to the tray, start with Windows,
  start minimized.
- 🌍 **Languages**: English, Português (Brasil) and Español, chosen in
  Settings (the first launch follows the Windows language). The web page follows
  the same choice. Car data stays as the game lists it in English.
- ⚙️ **Settings window**: language, theme, tray, startup, web access port and the
  data folder in one place.
- 💾 **Remembers** your search, filters and sort per game, plus window size,
  position and theme.
- ⤓ **Export to TXT**: the current results or just the selected cars.

## 🔍 Search syntax

Every term must match. Text is case and accent insensitive.

| Example | Meaning |
|---|---|
| `ferrari 2024` | words in any field or tag |
| `"track toys"` | an exact phrase |
| `-suv` | exclude |
| `make:ferrari,porsche` | field filter; commas mean "any of" |
| `class:S1` `class:A-S1` `class:600-700` `pi:>800` | class letter, letter range or PI |
| `year:2020-2024` `year:>2000` `year:1990s` | years |
| `added:new` `added:9` `added:7-9` `added:launch` | when the car arrived |
| `collection:seasonal` `addon:none` `tag:photo` `tag:any` | collection, add-ons, tags |
| `is:owned` `is:missing` `is:new` `is:tagged` `is:carpass` | status |

Example: `added:new is:missing` lists what you still need from the newest series.

Portuguese and Spanish field names work too: `marca:`, `tipo:`, `classe:` /
`clase:`, `pais:`, `ano:`, `serie:novo` / `serie:nuevo`, `status:falta`,
`estado:tengo`.

## 🌐 Web access (phone, Steam Deck, browser)

1. Click **🌐 Web** in the header and turn it on.
2. On the other device, open the address shown (e.g. `http://192.168.0.10:47390`).
3. Enter the 6-digit code once. The device stays signed in; **New code** signs
   every device out.

Changes sync both ways while the app is open. Only devices on your local
network can reach it; if Windows Firewall asks, allow private networks. With
*Keep running in the tray when closed* on, web access keeps working after you
close the window.

## ☁️ Cloud sync (PC, Steam Deck, other PCs)

Progress, tags and preferences (language, theme, filters, tray options) can sync
through a **secret GitHub gist** on your account:

1. Open **⚙ Settings, Cloud sync** and click **Create token…**. GitHub opens
   with only the `gist` permission ticked; create the token and paste it.
2. Click **Connect**. The app finds its gist (`forza-car-tracker-sync.json`) or
   creates one. On another PC, paste the same token and it finds the same gist.

After that it syncs by itself a few seconds after a change, every 5 minutes and
when the app closes. Each car remembers when it was last changed, so marks and
unmarks made on different devices merge instead of overwriting each other
(newest change wins). Every sync is a gist revision, so GitHub keeps a full
history you can roll back to, and every sync that changed something also keeps
a local copy in the `backups` folder (the newest 20; **Settings, Data, Backups**
opens it). Window size and position, web access and *Start with Windows* stay
per device. A fresh install (after formatting, or on a new PC) never overrides
the cloud: connect with your token and everything comes back. On Windows the
token is stored encrypted for your user account (DPAPI), so after a format you
paste it again (or create a new one; the gist stays on your account).

A secret gist is unlisted, not private: anyone with its exact link can read it.
It only holds car ids, owned marks, tags and the preferences above.

**Steam Deck plugin:** [decky-forza-car-tracker](https://github.com/K1tsune12/decky-forza-car-tracker)
shows the same lists in Gaming Mode. With web access on, **Settings, Cloud sync,
Pair a device** shows a one-time code (valid 3 minutes) that lets the plugin copy
the sync setup from this app, so you never type the token on the Deck. The web
access code can't be used for pairing, so sharing it never shares your token.
Pair on your home network: web access is plain HTTP, so the token crosses the
local network unencrypted during pairing.

## 🐍 Run from source

```bash
python src/forza_car_tracker.py
```

Requires Python 3.x (standard library + Tkinter only). Add `--minimized` to
start hidden. Opening the app a second time brings the running window to the
front instead of starting another copy.

## 📦 Build the executable

Run `packaging/build.bat` (Windows). It installs PyInstaller and produces
`dist/Forza Car Tracker.exe`, a single self-contained file with the car lists,
logo and icon bundled in.

## 🗂️ Project layout

```
forza-car-tracker/
  src/forza_car_tracker.py    The desktop window
  src/tracker_data.py         Game registry, files and shared data store
  src/car_query.py            Search syntax, filters and sorting
  src/web_server.py           LAN web access (HTTP server + mobile page)
  src/win_tray.py             Tray icon, single instance, start with Windows
  src/i18n.py                 Interface translations (en, pt-BR, es)
  src/cloud_sync.py           GitHub gist sync and merge
  data/cars.json              Forza Horizon 6 cars and series
  data/cars_fh5.json          Forza Horizon 5 cars
  assets/image.png            Forza Horizon logo (header)
  assets/icon.png, icon.ico   App icon
  packaging/build.bat         Builds the .exe with PyInstaller
```

## 💾 Your data

Your data lives next to the app (next to the `.exe` when built, or the project
root from source): `owned_fh6.json` / `owned_fh5.json` (progress),
`tags_fh6.json` / `tags_fh5.json` (tags), `settings.json` (preferences and
saved views), `web_access.json` (web code and signed-in devices),
`changes_fh6.json` / `changes_fh5.json` (when each car was last changed, for
sync), `cloud_sync.json` (sync token and gist) and `backups/` (local copies of
the synced data). An older
single-file `owned_cars.json` is migrated to FH6 automatically.

## ⚠️ Disclaimer

This is an unofficial fan-made tool. *Forza Horizon*, its logo and the car
list are property of Microsoft / Playground Games. Not affiliated with or
endorsed by them.

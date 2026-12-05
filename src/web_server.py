"""
Optional LAN access: while the desktop app runs, a phone, a Steam Deck or any
browser on the same network can browse the list and tick cars.

Access needs a 6-digit code shown in the desktop app; a device that entered it
gets a long-lived cookie. Changing the code signs every device out.
"""

import os
import json
import hmac
import time
import socket
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from tracker_data import GAMES, GAME_ORDER, app_dir, resource_path
import car_query

DEFAULT_PORT = 47390
ACCESS_FILE = os.path.join(app_dir(), "web_access.json")
COOKIE = "fct_token"
MAX_TOKENS = 30
PAIR_SECONDS = 180        # a pairing code lives 3 minutes
PAIR_MAX_FAILS = 10       # wrong pairing codes (all addresses) before it is cancelled
MAX_BODY = 16 * 1024


def _read_access():
    try:
        with open(ACCESS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):      # missing, unreadable, not JSON, not UTF-8
        pass
    return {}


def _write_access(data):
    tmp = ACCESS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, ACCESS_FILE)


def lan_addresses():
    """IPv4 addresses this PC is reachable on in the local network."""
    found = []
    try:
        # connect() on UDP sends nothing; it only picks the outgoing interface
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            found.append(s.getsockname()[0])
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in found:
                found.append(ip)
    except OSError:
        pass
    return [ip for ip in found if not ip.startswith(("127.", "169.254."))]


class WebAccess:
    """Runs the HTTP server in a background thread and owns the access code."""

    def __init__(self, store, port=DEFAULT_PORT):
        self.store = store
        self.port = port
        self.lang = "en"          # page language, follows the desktop app setting
        # () -> {"token", "gist_id", "login"} or None: lets the Decky plugin copy
        # the cloud-sync setup with a one-time pairing code (start_pairing), which is
        # separate from the browsing code, so sharing that one never shares the token
        self.sync_info = None
        self.pair_code = ""
        self.pair_until = 0.0
        self._pair_fails = []     # times of wrong pairing codes (all addresses)
        self._httpd = None
        self._thread = None
        self._lock = threading.Lock()
        self._fails = {}          # ip -> (count, first_fail_time)
        data = _read_access()
        code = data.get("code")
        valid = isinstance(code, str) and len(code) == 6 and code.isdigit()
        self.code = code if valid else self._new_code()
        tokens = data.get("tokens")
        self.tokens = [t for t in tokens if isinstance(t, str) and t] \
            if isinstance(tokens, list) else []
        self._save()

    # ---- access code / devices ----
    @staticmethod
    def _new_code():
        return f"{secrets.randbelow(1_000_000):06d}"

    def _save(self):
        with self._lock:
            try:
                _write_access({"code": self.code, "tokens": self.tokens[-MAX_TOKENS:]})
            except OSError:
                pass        # read-only folder: the code just lasts until the app closes

    def regenerate_code(self):
        """New code; every device that used the old one must sign in again."""
        self.code = self._new_code()
        self.tokens = []
        self._save()
        return self.code

    def check_token(self, token):
        token = str(token or "").encode("utf-8")
        return bool(token) and any(hmac.compare_digest(token, t.encode("utf-8"))
                                   for t in self.tokens)

    def check_code(self, ip, code):
        """True for the right code; wrong guesses are rate limited per address."""
        count, first = self._fails.get(ip, (0, 0.0))
        if count >= 5 and time.time() - first < 60:
            return False
        if not hmac.compare_digest(str(code).strip().encode("utf-8"),
                                   self.code.encode("utf-8")):
            if time.time() - first >= 60:
                count, first = 0, time.time()
            self._fails[ip] = (count + 1, first)
            return False
        self._fails.pop(ip, None)
        return True

    def try_login(self, ip, code):
        """Return a new device token for a correct code, else None (rate limited)."""
        if not self.check_code(ip, code):
            return None
        token = secrets.token_urlsafe(24)
        self.tokens.append(token)
        self.tokens = self.tokens[-MAX_TOKENS:]
        self._save()
        return token

    # ---- one-time pairing code for the Decky plugin ----
    def start_pairing(self):
        """A new single-use pairing code, valid for PAIR_SECONDS."""
        self.pair_code = self._new_code()
        self.pair_until = time.time() + PAIR_SECONDS
        self._pair_fails = []
        return self.pair_code

    def pairing_active(self):
        return bool(self.pair_code) and time.time() < self.pair_until

    def check_pairing(self, ip, code):
        """True once for the right code while it is valid; then the code is spent.
        Wrong guesses count per address (check_code's limit) and in total: too many
        from anywhere cancel the code."""
        now = time.time()
        if not self.pairing_active():
            return False
        count, first = self._fails.get(ip, (0, 0.0))
        if count >= 5 and now - first < 60:
            return False
        if hmac.compare_digest(str(code).strip().encode("utf-8"),
                               self.pair_code.encode("utf-8")):
            self.pair_code, self.pair_until = "", 0.0
            self._fails.pop(ip, None)
            return True
        if now - first >= 60:
            count, first = 0, now
        self._fails[ip] = (count + 1, first)
        self._pair_fails = [t for t in self._pair_fails if now - t < PAIR_SECONDS] + [now]
        if len(self._pair_fails) >= PAIR_MAX_FAILS:
            self.pair_code, self.pair_until = "", 0.0
        return False

    def locked_out(self, ip):
        count, first = self._fails.get(ip, (0, 0.0))
        return count >= 5 and time.time() - first < 60

    # ---- server ----
    @property
    def running(self):
        return self._httpd is not None

    def urls(self):
        return [f"http://{ip}:{self.port}" for ip in lan_addresses()]

    def start(self):
        """Start listening on every interface (raises OSError if the port is busy)."""
        if self._httpd:
            return
        handler = type("Handler", (_Handler,), {"access": self})
        httpd = ThreadingHTTPServer(("0.0.0.0", self.port), handler)
        httpd.daemon_threads = True
        self._httpd = httpd
        self._thread = threading.Thread(target=httpd.serve_forever,
                                        name="web-access", daemon=True)
        self._thread.start()

    def stop(self):
        httpd, self._httpd = self._httpd, None
        if httpd:
            httpd.shutdown()
            httpd.server_close()


# ----------------------------------------------------------------------------
# Request handling
# ----------------------------------------------------------------------------
def _car_json(c, gd):
    return {
        "id": c["_id"], "make": c.get("Make", ""), "name": c.get("Car Name", ""),
        "type": c.get("Car Type", ""), "cls": c.get("_class", ""),
        "pi": c.get("_pi"), "country": c.get("Country", ""),
        "coll": c.get("Collection", ""), "addon": c.get("Add-Ons", ""),
        "added": c.get("Added", ""), "new": gd.is_new(c),
        "owned": c["_id"] in gd.owned,
        "tags": sorted(gd.tags.get(c["_id"], ()), key=str.lower),
    }


class _Handler(BaseHTTPRequestHandler):
    access = None                 # set on the subclass made by WebAccess.start
    server_version = "ForzaCarTracker"

    # pythonw / windowed exe have no stderr: never log to it
    def log_message(self, format, *args):  # pylint: disable=redefined-builtin
        return

    def log_error(self, format, *args):  # pylint: disable=redefined-builtin
        return

    # ---- helpers ----
    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _token(self):
        for part in self.headers.get("Cookie", "").split(";"):
            name, _, value = part.strip().partition("=")
            if name == COOKIE:
                return value
        return ""

    def _authed(self):
        return self.access.check_token(self._token())

    def _body(self):
        # JSON only: a plain form on another site can't send this type without
        # a CORS preflight, which this server never answers
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            return {}
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        if n <= 0 or n > MAX_BODY:
            return {}
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    def _file(self, rel, ctype):
        try:
            with open(resource_path(rel), "rb") as f:
                data = f.read()
        except OSError:
            self._send(404, {"error": "not found"})
            return
        self._send(200, data, ctype, {"Cache-Control": "max-age=86400"})

    # ---- routes ----
    def do_HEAD(self):  # pylint: disable=invalid-name
        self.do_GET()

    def do_GET(self):  # pylint: disable=invalid-name
        url = urlparse(self.path)
        path = url.path
        if path in ("/", "/index.html"):
            lang = self.access.lang if self.access.lang in ("en", "pt", "es") else "en"
            self._send(200, PAGE.replace("__LANG__", lang), "text/html; charset=utf-8")
        elif path == "/logo.png":
            self._file("assets/image.png", "image/png")
        elif path == "/favicon.ico":
            self._file("assets/icon.ico", "image/x-icon")
        elif not path.startswith("/api/"):
            self._send(404, {"error": "not found"})
        elif not self._authed():
            self._send(401, {"error": "code required"})
        elif path == "/api/version":
            self._send(200, {"version": self.access.store.version})
        elif path == "/api/meta":
            self._meta()
        elif path == "/api/cars":
            self._cars(parse_qs(url.query))
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):  # pylint: disable=invalid-name
        path = urlparse(self.path).path
        data = self._body()
        ip = self.client_address[0]
        if path == "/api/login":
            if self.access.locked_out(ip):
                self._send(429, {"error": "too many attempts, wait a minute"})
                return
            token = self.access.try_login(ip, data.get("code", ""))
            if not token:
                self._send(403, {"error": "wrong code"})
                return
            cookie = (f"{COOKIE}={token}; Max-Age=31536000; Path=/; "
                      "HttpOnly; SameSite=Strict")
            self._send(200, {"ok": True}, headers={"Set-Cookie": cookie})
        elif path == "/api/sync-share":
            # pairing for the Decky plugin: the one-time code shown in the desktop
            # app (Settings, Cloud sync, Pair a device) proves it is you
            if self.access.locked_out(ip):
                self._send(429, {"error": "too many attempts, wait a minute"})
            elif not self.access.pairing_active():
                self._send(410, {"error": "no pairing code active"})
            elif not self.access.check_pairing(ip, data.get("code", "")):
                self._send(403, {"error": "wrong code"})
            else:
                info = self.access.sync_info() if self.access.sync_info else None
                if not info:
                    self._send(409, {"error": "cloud sync is not set up in the desktop app"})
                else:
                    self._send(200, info)
        elif not self._authed():
            self._send(401, {"error": "code required"})
        elif path == "/api/owned":
            game = data.get("game")
            ids = data.get("ids") or ([data["id"]] if data.get("id") else [])
            if game not in GAMES or not isinstance(ids, list):
                self._send(400, {"error": "bad request"})
                return
            store = self.access.store
            gd = store.game(game)
            if gd.set_owned([str(i) for i in ids], bool(data.get("owned"))):
                store.bump()
            self._send(200, {"ok": True, "version": store.version,
                             "owned": len(gd.owned), "total": len(gd.cars)})
        else:
            self._send(404, {"error": "not found"})

    def _meta(self):
        store = self.access.store
        games = []
        for key in GAME_ORDER:
            gd = store.game(key)
            with store.lock:
                owned = len(gd.owned)
                latest = [c for c in gd.cars if gd.is_new(c)]
                latest_owned = sum(1 for c in latest if c["_id"] in gd.owned)
            games.append({
                "key": key, "label": GAMES[key]["label"], "short": GAMES[key]["short"],
                "total": len(gd.cars), "owned": owned,
                "latest": gd.latest_season,
                "latestLabel": gd.season_label(gd.latest_season) if gd.latest_season else "",
                "latestTotal": len(latest), "latestOwned": latest_owned,
                "seasons": [{"name": s["name"], "label": gd.season_label(s["name"])}
                            for s in reversed(gd.seasons)],
                "classes": gd.class_cats,
                "tags": gd.all_tags(),
            })
        self._send(200, {"games": games, "version": store.version})

    def _cars(self, qs):
        def arg(name, default=""):
            return (qs.get(name) or [default])[0]

        game = arg("game", GAME_ORDER[0])
        if game not in GAMES:
            self._send(400, {"error": "unknown game"})
            return
        store = self.access.store
        gd = store.game(game)
        adv = {"added": arg("added", "All") or "All",
               "class_from": arg("cls", "All") or "All",
               "class_to": arg("cls", "All") or "All",
               "tag": arg("tag", "All") or "All"}
        show = {"owned": "Owned", "missing": "Not owned"}.get(arg("show"), "All")
        sort = arg("sort", "")
        with store.lock:
            cars = car_query.filter_cars(gd, arg("q"), show, adv)
            col, rev = {
                "name": ("Car Name", False), "make": ("Make", False),
                "pi": ("Car Class", True), "pi_asc": ("Car Class", False),
                "added": ("added", True), "missing": ("owned", False),
            }.get(sort, (None, False))
            if col:
                car_query.sort_cars(cars, col, rev, gd)
            rows = [_car_json(c, gd) for c in cars]
            owned = len(gd.owned)
        self._send(200, {"game": game, "count": len(rows), "total": len(gd.cars),
                         "owned": owned, "version": store.version, "cars": rows})



# ----------------------------------------------------------------------------
# The page (single file, no external requests)
# ----------------------------------------------------------------------------
PAGE = r"""<!DOCTYPE html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#121319">
<title>Forza Car Tracker</title>
<link rel="icon" href="/favicon.ico">
<style>
:root{--bg:#1e1f26;--panel:#2a2c36;--panel2:#23252e;--fg:#e6e6e6;--muted:#9aa0ad;
--accent:#4f8cff;--owned:#5ad17a;--new:#ffc857;--border:#3a3d49;--head:#121319}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--fg);
font:15px/1.35 "Segoe UI",system-ui,-apple-system,Roboto,sans-serif}
button,input,select{font:inherit;color:inherit}
header{position:sticky;top:0;z-index:5;background:var(--head);
padding:10px 14px calc(10px) 14px;box-shadow:0 2px 10px #0006}
.top{display:flex;align-items:center;gap:12px}
.top img{height:30px}
.tabs{display:flex;gap:6px;margin-left:auto}
.tab{background:var(--panel);border:0;border-radius:8px;padding:6px 12px;
color:var(--muted);font-weight:600;cursor:pointer}
.tab.on{background:var(--accent);color:#fff}
.prog{display:flex;align-items:center;gap:10px;margin-top:10px;font-size:13px;color:var(--muted)}
.bar{flex:1;height:8px;background:#2b3a57;border-radius:6px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--accent);width:0}
.prog b{color:var(--fg)}
.controls{padding:10px 14px 4px;display:flex;flex-direction:column;gap:8px}
.search{display:flex;align-items:center;background:var(--panel);border:1px solid var(--border);
border-radius:10px;padding:0 10px}
.search input{flex:1;background:none;border:0;outline:0;padding:10px 6px;min-width:0}
.search button{background:none;border:0;color:var(--muted);font-size:18px;cursor:pointer;padding:4px}
.row{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.chip{background:var(--panel);border:1px solid var(--border);border-radius:999px;
padding:6px 12px;cursor:pointer;font-size:14px}
.chip.on{background:var(--accent);border-color:var(--accent);color:#fff}
.chip.newc.on{background:var(--new);border-color:var(--new);color:#1b1b1b}
select{background:var(--panel);border:1px solid var(--border);border-radius:999px;padding:6px 10px}
.count{font-size:13px;color:var(--muted);padding:2px 14px 6px}
#list{padding:0 10px 40px}
.car{display:flex;align-items:center;gap:12px;background:var(--panel2);border-radius:12px;
padding:10px 12px;margin:6px 0;border:1px solid transparent}
.car.own{border-color:#2f5d3d}
.car.isnew{border-color:#6b5a2a}
.chk{flex:none;width:34px;height:34px;border-radius:50%;border:2px solid var(--border);
background:none;display:grid;place-items:center;cursor:pointer;font-size:18px;color:transparent}
.own .chk{background:var(--owned);border-color:var(--owned);color:#10331c}
.info{flex:1;min-width:0}
.name{font-weight:600;overflow:hidden;text-overflow:ellipsis}
.own .name{color:var(--owned)}
.sub{color:var(--muted);font-size:13px;margin-top:2px}
.badges{display:flex;gap:6px;flex-wrap:wrap;margin-top:5px}
.b{font-size:11px;padding:2px 7px;border-radius:6px;background:var(--panel);color:var(--muted)}
.b.new{background:var(--new);color:#1b1b1b;font-weight:700}
.b.tag{background:#2b3a57;color:#cfe0ff}
.cls{flex:none;min-width:58px;text-align:center;border-radius:8px;padding:4px 6px;
font-weight:700;font-size:13px;color:#111}
.cls small{display:block;font-weight:600;font-size:11px;opacity:.75}
.D{background:#4fc3f7}.C{background:#ffd54f}.B{background:#ffa04d}.A{background:#ff6b6b}
.S1{background:#c77dff}.S2{background:#6e8bff}.R{background:#e8e8e8}
.login{max-width:340px;margin:18vh auto 0;padding:24px;background:var(--panel2);border-radius:14px;text-align:center}
.login img{height:40px;margin-bottom:10px}
.login input{width:100%;font-size:28px;letter-spacing:8px;text-align:center;background:var(--panel);
border:1px solid var(--border);border-radius:10px;padding:10px;margin:14px 0}
.login button{width:100%;background:var(--accent);border:0;border-radius:10px;padding:12px;color:#fff;font-weight:600}
.err{color:#ff8a8a;min-height:20px;font-size:14px}
.empty{color:var(--muted);text-align:center;padding:40px 0}
.help{font-size:12px;color:var(--muted);padding:0 2px}
.help code{background:var(--panel);padding:1px 5px;border-radius:5px}
</style>
</head>
<body>
<div id="app"></div>
<script>
const LANG="__LANG__";
const I18N={
en:{enter:"Enter the code shown in the desktop app",win:"(Web access window)",connect:"Connect",
 err:"Error",unreach:"Cannot reach the app",wrong:"Wrong code",many:"Too many attempts, wait a minute",
 search:"Search: ferrari, make:porsche, class:A-S1, added:new, -suv",clear:"Clear",
 s_make:"Sort: A-Z by make",s_name:"Sort: by year",s_pi:"Sort: PI high-low",s_pia:"Sort: PI low-high",
 s_added:"Sort: newest first",s_missing:"Sort: missing first",all:"All",missing:"Missing",owned:"Owned",
 newc:"New",any:"Added: any time",newest:"Newest series",post:"Any series after launch",
 ownedOf:"owned",showing:"Showing {a} of {b} cars",none:"No cars match.",toggle:"Toggle owned",
 badge:"NEW",launch:"Launch",series:"Series"},
pt:{enter:"Digite o código que aparece no app do PC",win:"(janela Acesso web)",connect:"Conectar",
 err:"Erro",unreach:"Não foi possível falar com o app",wrong:"Código errado",many:"Muitas tentativas, espere um minuto",
 search:"Buscar: ferrari, marca:porsche, classe:A-S1, serie:novo, -suv",clear:"Limpar",
 s_make:"Ordem: marca A-Z",s_name:"Ordem: por ano",s_pi:"Ordem: PI maior primeiro",s_pia:"Ordem: PI menor primeiro",
 s_added:"Ordem: mais novos primeiro",s_missing:"Ordem: faltando primeiro",all:"Todos",missing:"Faltando",owned:"Tenho",
 newc:"Novos",any:"Adicionado: qualquer época",newest:"Série mais nova",post:"Qualquer série após o lançamento",
 ownedOf:"na garagem",showing:"Mostrando {a} de {b} carros",none:"Nenhum carro encontrado.",toggle:"Marcar como meu",
 badge:"NOVO",launch:"Lançamento",series:"Série"},
es:{enter:"Escribe el código que aparece en la app del PC",win:"(ventana Acceso web)",connect:"Conectar",
 err:"Error",unreach:"No se pudo contactar con la app",wrong:"Código incorrecto",many:"Demasiados intentos, espera un minuto",
 search:"Buscar: ferrari, marca:porsche, clase:A-S1, serie:nuevo, -suv",clear:"Borrar",
 s_make:"Orden: marca A-Z",s_name:"Orden: por año",s_pi:"Orden: PI mayor primero",s_pia:"Orden: PI menor primero",
 s_added:"Orden: más nuevos primero",s_missing:"Orden: faltantes primero",all:"Todos",missing:"Faltan",owned:"Tengo",
 newc:"Nuevos",any:"Añadido: cualquier momento",newest:"Serie más nueva",post:"Cualquier serie tras el lanzamiento",
 ownedOf:"en el garaje",showing:"Mostrando {a} de {b} coches",none:"Ningún coche coincide.",toggle:"Marcar como mío",
 badge:"NUEVO",launch:"Lanzamiento",series:"Serie"}};
const T=I18N[LANG]||I18N.en;
const ser=s=>String(s||"").replace(/^Launch\b/,T.launch).replace(/^Series (\d+)/,T.series+" $1");
const $=s=>document.querySelector(s);
const st={game:localStorage.game||"fh6",q:localStorage.q||"",show:localStorage.show||"all",
added:localStorage.added||"All",sort:localStorage.sort||"",meta:null,version:-1,timer:null};
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function api(path,body){
  const r=await fetch(path,body?{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)}:{});
  if(r.status===401){login();throw new Error("auth")}
  const j=await r.json();if(!r.ok)throw new Error(j.error||r.status);return j;
}
function login(msg){
  clearInterval(st.timer);
  $("#app").innerHTML=`<div class="login"><img src="/logo.png" alt=""><div>${T.enter}<br><small style="color:var(--muted)">${T.win}</small></div>
  <input id="code" inputmode="numeric" maxlength="6" autocomplete="one-time-code"><div class="err" id="err">${esc(msg||"")}</div>
  <button id="go">${T.connect}</button></div>`;
  const go=async()=>{try{const r=await fetch("/api/login",{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({code:$("#code").value})});const j=await r.json();
    if(!r.ok){$("#err").textContent=r.status===403?T.wrong:r.status===429?T.many:(j.error||T.err);return}start()}catch(e){$("#err").textContent=T.unreach}};
  $("#go").onclick=go;$("#code").onkeyup=e=>{if(e.key==="Enter")go()};$("#code").focus();
}
function shell(){
  $("#app").innerHTML=`<header><div class="top"><img src="/logo.png" alt="Forza Horizon"><div class="tabs" id="tabs"></div></div>
  <div class="prog"><span id="cnt"></span><div class="bar"><i id="bar"></i></div><span id="pct"></span></div></header>
  <div class="controls">
   <div class="search"><span>&#128269;</span><input id="q" type="search" placeholder="${T.search}" autocomplete="off"><button id="qx" title="${T.clear}">&times;</button></div>
   <div class="row" id="shows"></div>
   <div class="row"><select id="added"></select><select id="sort">
    <option value="">${T.s_make}</option><option value="name">${T.s_name}</option>
    <option value="pi">${T.s_pi}</option><option value="pi_asc">${T.s_pia}</option>
    <option value="added">${T.s_added}</option><option value="missing">${T.s_missing}</option></select></div>
  </div><div class="count" id="count"></div><div id="list"></div>`;
  $("#q").value=st.q;
  let deb;$("#q").oninput=()=>{clearTimeout(deb);deb=setTimeout(()=>{st.q=$("#q").value;localStorage.q=st.q;load()},250)};
  $("#qx").onclick=()=>{$("#q").value="";st.q="";localStorage.q="";load()};
  $("#added").onchange=e=>{st.added=e.target.value;localStorage.added=st.added;renderChips();load()};
  $("#sort").value=st.sort;$("#sort").onchange=e=>{st.sort=e.target.value;localStorage.sort=st.sort;load()};
}
function curGame(){return st.meta.games.find(g=>g.key===st.game)||st.meta.games[0]}
function renderChips(){
  const g=curGame();
  $("#tabs").innerHTML=st.meta.games.map(x=>`<button class="tab ${x.key===st.game?"on":""}" data-g="${x.key}">${esc(x.short)}</button>`).join("");
  document.querySelectorAll(".tab").forEach(b=>b.onclick=()=>{st.game=b.dataset.g;localStorage.game=st.game;st.added="All";localStorage.added="All";refreshMeta()});
  const shows=[["all",T.all],["missing",T.missing],["owned",T.owned]];
  let h=shows.map(([k,l])=>`<button class="chip ${st.show===k?"on":""}" data-s="${k}">${l}</button>`).join("");
  if(g.latest)h+=`<button class="chip newc ${st.added==="__latest__"?"on":""}" id="newc">&#9733; ${T.newc} (${esc(ser(g.latest))}) ${g.latestOwned}/${g.latestTotal}</button>`;
  $("#shows").innerHTML=h;
  document.querySelectorAll("[data-s]").forEach(b=>b.onclick=()=>{st.show=b.dataset.s;localStorage.show=st.show;renderChips();load()});
  if($("#newc"))$("#newc").onclick=()=>{st.added=st.added==="__latest__"?"All":"__latest__";localStorage.added=st.added;renderChips();load()};
  const sel=$("#added");
  sel.style.display=g.seasons.length?"":"none";
  sel.innerHTML=`<option value="All">${T.any}</option><option value="__latest__">${T.newest}</option><option value="__post__">${T.post}</option>`+
    g.seasons.map(s=>`<option value="${esc(s.name)}">${esc(ser(s.label))}</option>`).join("");
  sel.value=st.added;
  $("#cnt").innerHTML=`<b>${g.owned}</b> / ${g.total} ${T.ownedOf}`;
  const p=g.total?g.owned/g.total*100:0;$("#bar").style.width=p+"%";$("#pct").textContent=p.toFixed(1)+"%";
}
async function refreshMeta(){st.meta=await api("/api/meta");st.version=st.meta.version;
  if(!st.meta.games.some(g=>g.key===st.game))st.game=st.meta.games[0].key;renderChips();await load()}
async function load(){
  const p=new URLSearchParams({game:st.game,q:st.q,show:st.show,added:st.added,sort:st.sort});
  const d=await api("/api/cars?"+p);st.version=d.version;
  $("#count").textContent=T.showing.replace("{a}",d.count).replace("{b}",d.total);
  if(!d.cars.length){$("#list").innerHTML=`<div class="empty">${T.none}</div>`;return}
  $("#list").innerHTML=d.cars.map(c=>`<div class="car ${c.owned?"own":""} ${c.new&&!c.owned?"isnew":""}" data-id="${esc(c.id)}">
   <button class="chk" aria-label="${T.toggle}">&#10003;</button>
   <div class="info"><div class="name">${esc(c.name)}</div>
   <div class="sub">${esc(c.type)} &middot; ${esc(c.country)}${c.addon?" &middot; "+esc(c.addon):""}</div>
   <div class="badges">${c.new?`<span class="b new">${T.badge}</span>`:""}${c.added&&c.added!=="Launch"?`<span class="b">${esc(ser(c.added))}</span>`:""}
   <span class="b">${esc(c.coll)}</span>${c.tags.map(t=>`<span class="b tag">${esc(t)}</span>`).join("")}</div></div>
   <div class="cls ${esc(c.cls)}">${esc(c.cls)}<small>${c.pi??""}</small></div></div>`).join("");
  document.querySelectorAll(".chk").forEach(b=>b.onclick=async()=>{
    const card=b.closest(".car"),own=!card.classList.contains("own");card.classList.toggle("own",own);
    try{const r=await api("/api/owned",{game:st.game,id:card.dataset.id,owned:own});st.version=r.version;
      const g=curGame();g.owned=r.owned;renderChips();refreshMetaQuiet()}catch(e){card.classList.toggle("own",!own)}});
}
async function refreshMetaQuiet(){try{st.meta=await api("/api/meta");st.version=st.meta.version;renderChips()}catch(e){}}
async function poll(){try{const v=await api("/api/version");if(v.version!==st.version){await refreshMetaQuiet();await load()}}catch(e){}}
async function start(){shell();try{await refreshMeta();clearInterval(st.timer);st.timer=setInterval(poll,3000)}catch(e){}}
start();
</script>
</body>
</html>
"""

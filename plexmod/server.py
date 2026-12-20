"""HTTP-Server (nur Standardbibliothek) mit JSON-API und Web-Oberfläche."""
from __future__ import annotations

import base64
import gzip
import hmac
import json
import mimetypes
import os
import re
import socket
import threading
import time
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from . import naming as N
from .config import Config
from .fixer import Fixer, PlanError
from .mediainfo import MediaInfo
from .plex import PlexError, refresh_movie_sections
from .ratings import Ratings
from .renames import RenameListError, build_export
from .scanner import Scanner
from .tmdb import Tmdb, TmdbError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


class App:
    def __init__(self) -> None:
        self.config = Config()
        self.media = MediaInfo(self.config.data_dir, bool(self.config["use_ffprobe"]))
        self.tmdb = Tmdb(self.config.data_dir, self.config)
        self.ratings = Ratings(self.config.data_dir, self.config)
        self.scanner = Scanner(self.config, self.media, self.tmdb, self.ratings)
        self.fixer = Fixer(self.config, self.scanner)
        self.last_apply = None

    # ------------------------------------------------------------------ Hilfen
    def item(self, item_id: str) -> dict:
        it = self.scanner.by_id.get(item_id)
        if not it:
            raise ApiError(404, "Film nicht gefunden – bitte neu scannen")
        return it

    def capabilities(self) -> dict:
        return {
            "ffprobe": bool(self.media.ffprobe),
            "ffmpeg": bool(self.media.ffmpeg),
            "tmdb": self.tmdb.enabled,
            "ratings": self.ratings.enabled,
            "plex": bool(self.config["plex_url"] and self.config["plex_token"]),
            "version": __version__,
        }

    def detail(self, it: dict) -> dict:
        out = dict(self.scanner.summary(it))
        out.update({
            "dir_abs": it["dir_abs"],
            "folder_name": it["folder_name"],
            "owns_folder": it["owns_folder"],
            "in_root": it["in_root"],
            "issues_full": it["issues"],
            "parsed": it["parsed"],
            "folder_parse": it.get("folder_parse"),
            "file_parse": it.get("file_parse"),
            "match": it.get("match"),
            "embedded_title": it.get("embedded_title"),
            "mt_info": it.get("mt_info"),
            "file_list": [{"name": f["name"], "size": f["size"], "part": f["part"],
                           "media": f.get("media")} for f in it["files"]],
            "subs": it["subs"], "images": it["images"], "nfos": it["nfos"],
            "junk": it["junk"], "folder_files": it["folder_files"], "extras_dirs": it["extras_dirs"],
            "duplicates": [dict(self.scanner.summary(self.scanner.by_id[i]), dir_abs=self.scanner.by_id[i]["dir_abs"])
                           for g in self.scanner.duplicates if it["id"] in g["items"]
                           for i in g["items"] if i != it["id"] and i in self.scanner.by_id],
            "quality": next((g.get("quality") for g in self.scanner.duplicates if it["id"] in g["items"]), None),
        })
        return out

    def autofix_proposals(self) -> list[dict]:
        props = []
        targets: dict[str, str] = {}
        with self.scanner.lock:
            items = [i for i in self.scanner.items if i["needs_fix"]]
        for it in items:
            s = it.get("suggestion")
            entry = {"id": it["id"], "from": os.path.join(it["dir"], it["primary"]) if it["dir"] else it["primary"],
                     "library": it["library"], "issues": [i["code"] for i in it["issues"]]}
            if not s:
                entry.update(status="manual", reason="Titel/Jahr unklar – manuell zuordnen")
                props.append(entry)
                continue
            entry["suggestion"] = s
            req = {"title": s["title"], "year": s["year"], "edition": s.get("edition"),
                   "tmdb_id": s.get("tmdb_id"), "imdb_id": s.get("imdb_id"), "trash_junk": False}
            try:
                target = self.fixer.target_from_request(it, req)
                plan = self.fixer.plan(it, target)
            except PlanError as exc:
                entry.update(status="conflict", reason=str(exc))
                props.append(entry)
                continue
            if plan["noop"]:
                continue
            key = it["library"] + "|" + target["folder"].lower()
            if key in targets:
                entry.update(status="conflict", reason="Gleicher Zielordner wie ein anderer Film – Duplikat?")
            else:
                targets[key] = it["id"]
                entry.update(status="ready" if s.get("auto_ok") else "check",
                             to=target["folder"], ops=len(plan["ops"]),
                             reason="" if s.get("auto_ok") else
                             f"Liste und TMDB sind sich uneinig. TMDB schlägt vor: {s['alt']['folder']}" if s.get("alt")
                             else "Unsicherer Treffer – bitte prüfen")
            props.append(entry)
        order = {"ready": 0, "check": 1, "conflict": 2, "manual": 3}
        props.sort(key=lambda p: (order[p["status"]], p["from"].lower()))
        return props

    def after_change(self) -> None:
        self.scanner.scan_now()
        if self.config["plex_url"] and self.config["plex_token"]:
            threading.Thread(target=self._plex_refresh_quiet, daemon=True).start()

    def _plex_refresh_quiet(self) -> None:
        try:
            refresh_movie_sections(self.config["plex_url"], self.config["plex_token"])
        except PlexError as exc:
            print(f"[plex] {exc}")


class ApiError(Exception):
    def __init__(self, status: int, msg: str) -> None:
        super().__init__(msg)
        self.status = status
        self.msg = msg


ROUTES: list = []


def route(method: str, pattern: str):
    rx = re.compile("^" + pattern + "$")

    def deco(fn):
        ROUTES.append((method, rx, fn))
        return fn
    return deco


# ---------------------------------------------------------------------- API-Routen
@route("GET", r"/api/state")
def api_state(app: App, req, q, body):
    sc = app.scanner
    with sc.lock:
        items = [sc.summary(i) for i in sc.items]
        return {"version": sc.version, "status": dict(sc.status), "stats": sc.stats(), "items": items,
                "duplicates": sc.duplicates, "empty_dirs": sc.empty_dirs, "renames": sc.renames_info(),
                "capabilities": app.capabilities(), "media_pending": app.media.pending(), "media": app.media.progress()}


@route("GET", r"/api/status")
def api_status(app: App, req, q, body):
    sc = app.scanner
    with sc.lock:
        return {"version": sc.version, "status": dict(sc.status), "media_pending": app.media.pending(), "media": app.media.progress()}


@route("POST", r"/api/scan")
def api_scan(app: App, req, q, body):
    if body.get("full"):
        # alles auf null wie beim allerersten Start (im Hintergrund, kann kurz auf den Abbruch warten)
        threading.Thread(target=app.scanner.reset_all, daemon=True).start()
        return {"ok": True}
    with app.scanner.lock:
        for it in app.scanner.items:
            it.pop("match_failed", None)
    app.scanner.start_scan()
    return {"ok": True}


@route("GET", r"/api/item/(?P<id>[0-9a-f]{12})")
def api_item(app: App, req, q, body, id):
    return app.detail(app.item(id))


@route("GET", r"/api/thumb/(?P<id>[0-9a-f]{12})")
def api_thumb(app: App, req, q, body, id):
    it = app.item(id)
    try:
        frac = float(q.get("f", ["0.3"])[0])
    except ValueError:
        frac = 0.3
    # auf 0,5-%-Schritte runden (Scrubber) -> begrenzt die Anzahl zwischengespeicherter Bilder
    frac = min(0.995, max(0.005, round(frac * 200) / 200))
    width = 960 if q.get("w", ["480"])[0] == "960" else 480
    f = next(f for f in it["files"] if f["name"] == it["primary"])
    data = app.media.thumbnail(Path(it["dir_abs"]) / f["name"], frac, it.get("duration"), width)
    if not data:
        raise ApiError(404, "Kein Vorschaubild (ffmpeg fehlt?)")
    return RawResponse(data, "image/jpeg", cache=True)


@route("GET", r"/api/poster/(?P<id>[0-9a-f]{12})")
def api_poster(app: App, req, q, body, id):
    it = app.item(id)
    for name in sorted(it["folder_files"] + it["images"]):
        low = name.lower()
        if low.startswith(("poster", "folder", "cover")) or "-poster" in low:
            p = Path(it["dir_abs"]) / name
            ctype = mimetypes.guess_type(name)[0] or "image/jpeg"
            return RawResponse(p.read_bytes(), ctype, cache=True)
    raise ApiError(404, "Kein lokales Poster")


@route("GET", r"/api/tmdb/search")
def api_tmdb_search(app: App, req, q, body):
    query = (q.get("q") or [""])[0]
    year = (q.get("year") or [""])[0]
    try:
        return {"results": app.tmdb.search(query, int(year) if year.isdigit() else None)}
    except TmdbError as exc:
        raise ApiError(502, str(exc)) from exc
    finally:
        app.tmdb.flush()


@route("GET", r"/api/tmdb/movie/(?P<mid>\d+)")
def api_tmdb_movie(app: App, req, q, body, mid):
    try:
        return app.tmdb.details(int(mid))
    except TmdbError as exc:
        raise ApiError(502, str(exc)) from exc
    finally:
        app.tmdb.flush()


@route("POST", r"/api/parse")
def api_parse(app: App, req, q, body):
    name = body.get("name", "")
    p = N.parse_name(name, is_file=True)
    p["unclear"] = N.is_unclear_title(p["title"])
    return p


@route("POST", r"/api/plan")
def api_plan(app: App, req, q, body):
    it = app.item(body.get("id", ""))
    try:
        target = app.fixer.target_from_request(it, body)
        plan = app.fixer.plan(it, target)
    except PlanError as exc:
        raise ApiError(400, str(exc)) from exc
    return plan


@route("POST", r"/api/apply")
def api_apply(app: App, req, q, body):
    it = app.item(body.get("id", ""))
    try:
        target = app.fixer.target_from_request(it, body)
        plan = app.fixer.plan(it, target)
    except PlanError as exc:
        raise ApiError(400, str(exc)) from exc
    if plan["noop"]:
        return {"ok": True, "noop": True}
    batch = app.fixer.apply([plan], f"Umbenannt: {target['folder']}")
    if body.get("tmdb_id"):
        try:
            m = app.tmdb.details(int(body["tmdb_id"]))
            m = dict(m, confidence=1.0)
        except (TmdbError, ValueError):
            m = None
    else:
        m = None
    app.after_change()
    if m:
        # Neuer Ordner -> neues Item; Match direkt setzen
        for new in app.scanner.items:
            if new["dir_abs"].endswith(os.sep + target["folder"]):
                app.scanner.set_match(new, m)
    return {"ok": not batch["errors"], "errors": batch["errors"], "batch": batch["id"]}


@route("GET", r"/api/autofix")
def api_autofix(app: App, req, q, body):
    return {"proposals": app.autofix_proposals()}


@route("POST", r"/api/autofix")
def api_autofix_apply(app: App, req, q, body):
    ids = set(body.get("ids") or [])
    plans = []
    skipped = []
    for p in app.autofix_proposals():
        if p["id"] not in ids or p["status"] not in ("ready", "check"):
            continue
        it = app.item(p["id"])
        s = p["suggestion"]
        try:
            target = app.fixer.target_from_request(it, {
                "title": s["title"], "year": s["year"], "edition": s.get("edition"),
                "tmdb_id": s.get("tmdb_id"), "imdb_id": s.get("imdb_id"),
                "trash_junk": bool(body.get("trash_junk"))})
            plans.append(app.fixer.plan(it, target))
        except PlanError as exc:
            skipped.append(f"{p['from']}: {exc}")
    if not plans:
        return {"ok": True, "count": 0, "errors": skipped}
    batch = app.fixer.apply(plans, f"Auto-Fix: {len(plans)} Film(e)")
    app.after_change()
    return {"ok": not batch["errors"], "count": len(plans), "errors": skipped + batch["errors"],
            "batch": batch["id"]}


@route("POST", r"/api/trash-item")
def api_trash_item(app: App, req, q, body):
    it = app.item(body.get("id", ""))
    plan = app.fixer.trash_plan(it)
    if body.get("preview"):
        return plan
    batch = app.fixer.apply([plan], f"In Papierkorb: {it['dir'] or it['primary']}")
    app.after_change()
    return {"ok": not batch["errors"], "errors": batch["errors"], "batch": batch["id"]}


@route("POST", r"/api/trash-empty-dirs")
def api_trash_empty_dirs(app: App, req, q, body):
    ids = set(body.get("ids") or [])
    plans = []
    for e in app.scanner.empty_dirs:
        if e["id"] in ids:
            plans.append({"item": None, "library": e["lib"],
                          "ops": [{"op": "trash", "src": e["path"], "src_rel": e["rel"]}]})
    if not plans:
        return {"ok": True, "count": 0}
    batch = app.fixer.apply(plans, f"Leere Ordner entfernt: {len(plans)}")
    app.after_change()
    return {"ok": not batch["errors"], "errors": batch["errors"], "count": len(plans)}


@route("POST", r"/api/match")
def api_match(app: App, req, q, body):
    """TMDB-Treffer zuordnen, ohne umzubenennen (z.B. für Poster/Duplikate)."""
    it = app.item(body.get("id", ""))
    try:
        m = dict(app.tmdb.details(int(body["tmdb_id"])), confidence=1.0)
    except (TmdbError, ValueError, KeyError) as exc:
        raise ApiError(400, str(exc)) from exc
    app.scanner.set_match(it, m)
    return app.detail(it)


@route("GET", r"/api/history")
def api_history(app: App, req, q, body):
    return {"history": app.fixer.history()[:100]}


@route("GET", r"/api/renames/export")
def api_renames_export(app: App, req, q, body):
    """rename.json: alte Namen -> Titel/Jahr, aus dem Verlauf."""
    with app.scanner.lock:
        return build_export(app.fixer.journal(), app.scanner.items, app.scanner._sure_match)


@route("POST", r"/api/renames/import")
def api_renames_import(app: App, req, q, body):
    try:
        skipped = app.scanner.renames.load(body.get("data"), body.get("name"))
    except RenameListError as exc:
        raise ApiError(400, str(exc)) from exc
    app.scanner.refresh_suggestions()
    return dict(app.scanner.renames_info(), skipped=skipped)


@route("POST", r"/api/renames/clear")
def api_renames_clear(app: App, req, q, body):
    app.scanner.renames.clear()
    app.scanner.refresh_suggestions()
    return {"ok": True}


@route("POST", r"/api/undo")
def api_undo(app: App, req, q, body):
    try:
        res = app.fixer.undo(body.get("batch", ""))
    except PlanError as exc:
        raise ApiError(400, str(exc)) from exc
    app.after_change()
    return res


@route("GET", r"/api/trash")
def api_trash(app: App, req, q, body):
    return {"trash": app.fixer.trash_info()}


@route("POST", r"/api/trash/empty")
def api_trash_empty(app: App, req, q, body):
    if body.get("confirm") != "LEEREN":
        raise ApiError(400, "Bestätigung fehlt")
    return app.fixer.empty_trash()


@route("GET", r"/api/settings")
def api_settings(app: App, req, q, body):
    return {"settings": app.config.public(), "detected_libraries": [str(p) for p in app.config.library_roots()],
            "data_dir": str(app.config.data_dir), "capabilities": app.capabilities()}


@route("GET", r"/api/ratings")
def api_ratings_info(app: App, req, q, body):
    return app.scanner.ratings_info()


@route("POST", r"/api/ratings/check")
def api_ratings_check(app: App, req, q, body):
    ok, msg = app.ratings.check()
    if ok:
        app.scanner.start_ratings()
    return dict(app.scanner.ratings_info(), ok=ok, message=msg)


@route("POST", r"/api/settings")
def api_settings_save(app: App, req, q, body):
    old_key = app.config["tmdb_api_key"]
    old_omdb = app.config["omdb_api_key"]
    old_libs = (app.config["plex_root"], list(app.config["libraries"] or []))
    app.config.update(body.get("settings") or {})
    if app.config["omdb_api_key"] != old_omdb:
        app.ratings.blocked_until = 0
        app.ratings.last_error = None
        app.scanner.start_ratings()
    if app.config["tmdb_api_key"] != old_key:
        for it in app.scanner.items:
            it.pop("match_failed", None)
    if (app.config["plex_root"], list(app.config["libraries"] or [])) != old_libs or \
            app.config["tmdb_api_key"] != old_key:
        app.scanner.start_scan()
    else:
        with app.scanner.lock:
            for it in app.scanner.items:
                it["suggestion"] = app.scanner.suggest(it)
            app.scanner.version += 1
    return api_settings(app, req, q, body)


@route("POST", r"/api/plex/refresh")
def api_plex_refresh(app: App, req, q, body):
    try:
        names = refresh_movie_sections(app.config["plex_url"], app.config["plex_token"])
    except PlexError as exc:
        raise ApiError(502, str(exc)) from exc
    return {"ok": True, "sections": names}


class RawResponse:
    def __init__(self, data: bytes, ctype: str, cache: bool = False) -> None:
        self.data, self.ctype, self.cache = data, ctype, cache


# ---------------------------------------------------------------------- Handler
class Handler(BaseHTTPRequestHandler):
    app: App = None  # type: ignore
    server_version = f"plex-modifier/{__version__}"

    def log_message(self, fmt, *args):  # nur Fehler loggen
        if args and str(args[1] if len(args) > 1 else "").startswith(("4", "5")):
            super().log_message(fmt, *args)

    def _auth_ok(self) -> bool:
        user, pw = self.app.config["auth_user"], self.app.config["auth_password"]
        if not user:
            return True
        hdr = self.headers.get("Authorization", "")
        if not hdr.startswith("Basic "):
            return False
        try:
            u, _, p = base64.b64decode(hdr[6:]).decode("utf-8").partition(":")
        except (ValueError, UnicodeDecodeError):
            return False
        return hmac.compare_digest(u, user) and hmac.compare_digest(p, pw)

    def _send(self, status: int, data: bytes, ctype: str, cache: bool = False) -> None:
        gz = len(data) > 1400 and "gzip" in self.headers.get("Accept-Encoding", "") and \
            not ctype.startswith("image/")
        if gz:
            data = gzip.compress(data, 5)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if gz:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Cache-Control", "max-age=86400" if cache else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _handle(self, method: str) -> None:
        if not self._auth_ok():
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="Plex Modifier"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        url = urlparse(self.path)
        path = url.path
        if method in ("GET", "HEAD") and not path.startswith("/api/"):
            return self._static(path)
        q = parse_qs(url.query)
        body = {}
        if method == "POST":
            # einfacher CSRF-Schutz: nur JSON-Requests annehmen
            if "application/json" not in self.headers.get("Content-Type", ""):
                return self._json(415, {"error": "JSON erwartet"})
            length = int(self.headers.get("Content-Length") or 0)
            if length > (20_000_000 if path == "/api/renames/import" else 2_000_000):
                return self._json(413, {"error": "Anfrage zu groß"})
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json(400, {"error": "Ungültiges JSON"})
        for m, rx, fn in ROUTES:
            if m != method:
                continue
            mt = rx.match(path)
            if not mt:
                continue
            try:
                res = fn(self.app, self, q, body, **mt.groupdict())
            except ApiError as exc:
                return self._json(exc.status, {"error": exc.msg})
            except Exception as exc:  # noqa: BLE001
                traceback.print_exc()
                return self._json(500, {"error": f"Interner Fehler: {exc}"})
            if isinstance(res, RawResponse):
                return self._send(200, res.data, res.ctype, res.cache)
            return self._json(200, res)
        self._json(404, {"error": "Unbekannter Endpunkt"})

    def _static(self, path: str) -> None:
        if path in ("", "/"):
            path = "/index.html"
        target = (STATIC_DIR / path.lstrip("/")).resolve()
        if STATIC_DIR not in target.parents or not target.is_file():
            target = STATIC_DIR / "index.html"
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript",):
            ctype += "; charset=utf-8"
        self._send(200, target.read_bytes(), ctype)

    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_HEAD(self):  # noqa: N802
        self._handle("HEAD")

    def do_POST(self):  # noqa: N802
        self._handle("POST")


def _port_free(bind: str, port: int) -> bool:
    # SO_REUSEADDR wie beim echten Server: Verbindungen im TIME_WAIT (nach einem
    # Neustart) zählen nicht als belegt.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((bind if bind != "0.0.0.0" else "", port))
            return True
        except OSError:
            return False


def _find_port(bind: str, start: int, wait: float = 20.0) -> int:
    # Erst eine Weile auf den eingestellten Port warten (alter Prozess beendet sich
    # evtl. noch), damit die Adresse stabil bleibt. Nur im Notfall ausweichen.
    deadline = time.monotonic() + wait
    while True:
        if _port_free(bind, start):
            return start
        if time.monotonic() >= deadline:
            break
        time.sleep(1)
    for port in range(start + 1, start + 100):
        if _port_free(bind, port):
            return port
    raise SystemExit("Kein freier Port gefunden")


def _lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main() -> None:
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    app = App()
    Handler.app = app
    bind = app.config["bind"] or "0.0.0.0"
    port = _find_port(bind, int(app.config["port"] or 8787))
    if port != int(app.config["port"]):
        print(f"[plex-modifier] Port {app.config['port']} belegt – nutze {port}")
    try:
        (app.config.data_dir / "port").write_text(str(port), encoding="utf-8")
    except OSError:
        pass
    httpd = ThreadingHTTPServer((bind, port), Handler)
    httpd.daemon_threads = True
    libs = ", ".join(str(p) for p in app.config.library_roots()) or "(keine gefunden!)"
    print(f"[plex-modifier] v{__version__} – Bibliotheken: {libs}")
    print(f"[plex-modifier] Daten: {app.config.data_dir}")
    print(f"[plex-modifier] ffprobe: {'ja' if app.media.ffprobe else 'nein'}, "
          f"TMDB: {'ja' if app.tmdb.enabled else 'nein'}")
    print(f"[plex-modifier] Web-Oberfläche: http://{_lan_ip()}:{port}/", flush=True)
    app.scanner.start_scan()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.media.flush()
        app.tmdb.flush()

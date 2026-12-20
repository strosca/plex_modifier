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
import urllib.error
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

from . import __version__
from . import layout as L
from . import folders as F
from . import stereo as S
from . import naming as N
from . import system
from .config import Config
from .fixer import Fixer, PlanError, id_tag_for, stereo_label
from .mediainfo import MediaInfo
from .kodi import KodiError, check as kodi_check, update_library
from .ratings import Ratings
from .renames import RenameListError, build_export
from .scanner import Scanner
from .tmdb import Tmdb, TmdbError

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


KODI_DELAY = 20  # Sekunden Ruhe, bevor Kodi nach Umbenennungen neu einliest


class App:
    def __init__(self) -> None:
        self.config = Config()
        self.media = MediaInfo(self.config.data_dir, bool(self.config["use_ffprobe"]))
        self.tmdb = Tmdb(self.config.data_dir, self.config)
        self.ratings = Ratings(self.config.data_dir, self.config)
        self.scanner = Scanner(self.config, self.media, self.tmdb, self.ratings)
        self.fixer = Fixer(self.config, self.scanner)
        self._kodi_timer = None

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
            "system": system.NAME, "example_path": system.EXAMPLE_PATH, "ffmpeg_hint": system.FFMPEG_HINT,
            "kodi": bool(self.config["kodi_url"]),
            "own_folder": self.scanner.layout.own_folder, "id_in_name": self.scanner.layout.has_id,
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
            "file_list": [{"name": f["name"], "size": f["size"], "part": f["part"], "stereo": f.get("stereo"),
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
            entry = {"id": it["id"], "from": f"{it['dir']}/{it['primary']}" if it["dir"] else it["primary"],
                     "library": it["library"], "issues": [i["code"] for i in it["issues"]]}
            if not s:
                entry.update(status="manual", reason="Titel/Jahr unklar – manuell zuordnen")
                props.append(entry)
                continue
            entry["suggestion"] = s
            req = {"title": s["title"], "year": s["year"], "edition": s.get("edition"),
                   "tmdb_id": s.get("tmdb_id"), "imdb_id": s.get("imdb_id"), "original_title": s.get("original_title"), "trash_junk": False}
            try:
                target = self.fixer.target_from_request(it, req)
                plan = self.fixer.plan(it, target)
            except PlanError as exc:
                entry.update(status="conflict", reason=str(exc))
                props.append(entry)
                continue
            if plan["noop"]:
                continue
            key = it["library"] + "|" + (target["folder"] if target["own_folder"] else target["name"]).lower()
            if key in targets:
                entry.update(status="conflict", reason="Gleiches Ziel wie ein anderer Film – Duplikat?")
            else:
                targets[key] = it["id"]
                entry.update(status="ready" if s.get("auto_ok") else "check",
                             to=s["show"], ops=len(plan["ops"]),
                             reason="" if s.get("auto_ok") else
                             f"Liste und TMDB sind sich uneinig. TMDB schlägt vor: {s['alt']['show']}" if s.get("alt")
                             else "Unsicherer Treffer – bitte prüfen")
            props.append(entry)
        order = {"ready": 0, "check": 1, "conflict": 2, "manual": 3}
        props.sort(key=lambda p: (order[p["status"]], p["from"].lower()))
        return props

    def after_change(self) -> None:
        self.scanner.scan_now()
        if self.config["kodi_url"]:
            # mehrere Änderungen kurz nacheinander -> ein einziger Scan in Kodi
            if self._kodi_timer:
                self._kodi_timer.cancel()
            self._kodi_timer = threading.Timer(KODI_DELAY, self._kodi_update_quiet)
            self._kodi_timer.daemon = True
            self._kodi_timer.start()

    def kodi_update(self) -> None:
        c = self.config
        update_library(c["kodi_url"], c["kodi_user"], c["kodi_password"],
                       # fehlt eine Platte, würde Kodi beim Bereinigen alle ihre Filme vergessen
                       bool(c["kodi_clean"]) and all(f["state"] == "ok" for f in self.scanner.folders()))

    def _kodi_update_quiet(self) -> None:
        try:
            self.kodi_update()
        except KodiError as exc:
            print(f"[kodi] {exc}", flush=True)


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
    folders = sc.folders()
    with sc.lock:
        items = [sc.summary(i) for i in sc.items]
        return {"version": sc.version, "status": dict(sc.status), "stats": sc.stats(), "items": items,
                "duplicates": sc.duplicates, "empty_dirs": sc.empty_dirs, "renames": sc.renames_info(), "folders": folders,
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
    if body.get("stereo"):
        app.scanner.set_stereo(it, body["stereo"])
    if plan["noop"]:
        return {"ok": True, "noop": True}
    batch = app.fixer.apply([plan], f"Umbenannt: {target['name'].rsplit('/', 1)[-1]}")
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
            here = new["dir_abs"] if target["own_folder"] else \
                os.path.join(new["dir_abs"], N.split_ext(new["primary"])[0])
            if here == plan["film"]["key"]:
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
                "tmdb_id": s.get("tmdb_id"), "imdb_id": s.get("imdb_id"), "original_title": s.get("original_title"),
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
    return {"settings": app.config.public(), "folders": app.scanner.folders(),
            "layouts": [{"key": k, "label": a, "desc": b, "format": f} for k, (a, b, f) in L.PRESETS.items()],
            "layout_fields": L.FIELDS, "stereo_labels": S.LABELS, "data_dir": str(app.config.data_dir), "capabilities": app.capabilities()}


@route("GET", r"/api/folders/browse")
def api_folders_browse(app: App, req, q, body):
    try:
        return F.browse((q.get("path") or [""])[0])
    except F.FolderError as exc:
        raise ApiError(400, str(exc)) from exc


@route("POST", r"/api/folders/check")
def api_folders_check(app: App, req, q, body):
    try:
        r = F.check_new(body.get("path") or "", [str(p) for p in body.get("existing") or []])
    except F.FolderError as exc:
        raise ApiError(400, str(exc)) from exc

    class Cfg:
        @staticmethod
        def configured_roots():
            return [Path(p) for p in r["paths"]]
    return {"note": r["note"], "folders": F.status(Cfg, app.scanner.items, app.scanner.seen)}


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
    new = body.get("settings") or {}
    if new.get("layout") == "custom":
        try:
            L.Layout(str(new.get("layout_custom") or ""))
        except L.LayoutError as exc:
            raise ApiError(400, f"Ablageformat: {exc}") from exc
    if new.get("libraries"):
        libs = new["libraries"] if isinstance(new["libraries"], list) else str(new["libraries"]).splitlines()
        clash = F.overlapping([system.normalize_path(p) for p in libs if str(p).strip()])
        if clash:
            raise ApiError(400, clash)
    old_libs = (app.config["media_root"], list(app.config["libraries"] or []), app.scanner.layout.format)
    app.config.update(new)
    if app.config["omdb_api_key"] != old_omdb:
        app.ratings.blocked_until = 0
        app.ratings.last_error = None
        app.scanner.start_ratings()
    if app.config["tmdb_api_key"] != old_key:
        for it in app.scanner.items:
            it.pop("match_failed", None)
    if (app.config["media_root"], list(app.config["libraries"] or []), app.scanner.layout.format) != old_libs or \
            app.config["tmdb_api_key"] != old_key:
        app.scanner.start_scan()
    else:
        with app.scanner.lock:
            for it in app.scanner.items:
                it["suggestion"] = app.scanner.suggest(it)
            app.scanner.version += 1
    return api_settings(app, req, q, body)


@route("POST", r"/api/layout/preview")
def api_layout_preview(app: App, req, q, body):
    """Vorschau eines Ablageformats, ohne etwas zu speichern."""
    try:
        lay = L.Layout(L.format_of(body.get("layout") or "", body.get("custom") or ""))
    except L.LayoutError as exc:
        return {"ok": False, "error": str(exc)}
    tag = body.get("id_tag") or "none"

    def path(title, year, tmdb, imdb, ext, **kw):
        folder, stem = lay.render(titel=title, jahr=year, id=id_tag_for(tag, tmdb, imdb), **kw)
        return "/".join(x for x in (folder, stem) if x) + ext

    samples = [path("Matrix", 1999, 603, "tt0133093", ".mkv", original="The Matrix", aufloesung="1080p"),
               path("Matrix", 1999, 603, "tt0133093", ".de.srt", original="The Matrix", aufloesung="1080p"),
               path("Das Boot", 1981, 387, "tt0082096", ".mkv", original="Das Boot", edition="Director's Cut",
                    aufloesung="2160p"),
               path("Avatar", 2009, 19995, "tt0499549", ".mkv", original="Avatar", stereo="3D HSBS", aufloesung="1080p")]
    # ein paar Filme aus der eigenen Bibliothek, die sich ändern würden
    mine = []
    with app.scanner.lock:
        for it in app.scanner.items:
            s = it.get("suggestion")
            if len(mine) >= 3:
                break
            if not s or s.get("conflict"):
                continue
            ext = os.path.splitext(it["primary"])[1]
            cur = f"{it['dir']}/{it['primary']}" if it["dir"] else it["primary"]
            new = path(s["title"], s["year"], s.get("tmdb_id"), s.get("imdb_id"), ext, original=s.get("original_title"),
                       edition=s.get("edition"), aufloesung=it.get("resolution"),
                       stereo=stereo_label(next(f for f in it["files"] if f["name"] == it["primary"]), s["title"]))
            if new != cur and not lay.conforms(it["dir"], N.split_ext(it["primary"])[0], len(it["files"]) > 1):
                mine.append({"from": cur, "to": new})
    return {"ok": True, "format": lay.format, "own_folder": lay.own_folder, "has_id": lay.has_id, "samples": samples,
            "mine": mine, **app.scanner.layout_stats(lay)}


@route("POST", r"/api/kodi/refresh")
def api_kodi_refresh(app: App, req, q, body):
    try:
        app.kodi_update()
    except KodiError as exc:
        raise ApiError(502, str(exc)) from exc
    return {"ok": True}


@route("POST", r"/api/kodi/check")
def api_kodi_check(app: App, req, q, body):
    """Verbindung mit den (noch ungespeicherten) Eingaben testen."""
    pw = body.get("password") or ""
    if pw == "********":
        pw = app.config["kodi_password"]
    try:
        return {"ok": True, "version": kodi_check(body.get("url") or "", body.get("user") or "", pw)}
    except KodiError as exc:
        return {"ok": False, "error": str(exc)}


class RawResponse:
    def __init__(self, data: bytes, ctype: str, cache: bool = False) -> None:
        self.data, self.ctype, self.cache = data, ctype, cache


# ---------------------------------------------------------------------- Handler
class Handler(BaseHTTPRequestHandler):
    app: App = None  # type: ignore
    server_version = f"kodi-modifier/{__version__}"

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
            self.send_header("WWW-Authenticate", 'Basic realm="Kodi Modifier"')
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
    # gleiche Optionen wie beim echten Server, siehe system.set_port_options
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        system.set_port_options(s)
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


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # macht system.set_port_options passend zum System

    def server_bind(self) -> None:
        system.set_port_options(self.socket)
        super().server_bind()


def running_instance(config: Config) -> Optional[str]:
    """Adresse eines schon laufenden Kodi Modifiers (z.B. nach doppeltem Doppelklick)."""
    ports = [int(config["port"] or 8788)]
    try:
        ports.insert(0, int((config.data_dir / "port").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for port in dict.fromkeys(ports):
        url = f"http://127.0.0.1:{port}/"
        try:
            with urllib.request.urlopen(url + "api/status", timeout=2) as resp:
                server = resp.headers.get("Server", "")
        except urllib.error.HTTPError as exc:   # 401: läuft, aber mit Login
            server = exc.headers.get("Server", "")
        except (OSError, ValueError):
            continue
        if server.startswith("kodi-modifier/"):
            return url
    return None


def main(desktop: bool = False) -> None:
    """desktop: von Hand gestartet (start.py), dann die Oberfläche gleich im Browser öffnen."""
    if desktop:
        url = running_instance(Config())
        if url:
            print(f"Der Kodi Modifier läuft schon: {url}")
            if system.has_display():
                webbrowser.open(url)
            return
    mimetypes.add_type("application/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    app = App()
    Handler.app = app
    bind = app.config["bind"] or system.DEFAULT_BIND
    port = _find_port(bind, int(app.config["port"] or 8788), 0 if desktop else 20)
    if port != int(app.config["port"]):
        print(f"[kodi-modifier] Port {app.config['port']} belegt – nutze {port}")
    try:
        (app.config.data_dir / "port").write_text(str(port), encoding="utf-8")
    except OSError:
        pass
    httpd = Server((bind, port), Handler)
    libs = ", ".join(str(p) for p in app.config.library_roots()) or "(keine gefunden!)"
    print(f"[kodi-modifier] v{__version__} – Bibliotheken: {libs}")
    print(f"[kodi-modifier] Daten: {app.config.data_dir}")
    print(f"[kodi-modifier] ffprobe: {'ja' if app.media.ffprobe else 'nein'}, "
          f"TMDB: {'ja' if app.tmdb.enabled else 'nein'}")
    if desktop and not app.media.ffprobe:
        print(f"[kodi-modifier] Tipp: Mit ffmpeg erkennt das Programm Laufzeit und Auflösung: {system.FFMPEG_HINT}")
    local = bind.startswith("127.")
    print(f"[kodi-modifier] Web-Oberfläche: http://{'localhost' if local else _lan_ip()}:{port}/", flush=True)
    if desktop:
        print("\nDieses Fenster offen lassen, solange du den Kodi Modifier benutzt. Beenden: Fenster schließen oder Strg+C.",
              flush=True)
        if system.has_display():
            threading.Thread(target=webbrowser.open, args=(f"http://127.0.0.1:{port}/",), daemon=True).start()
    app.scanner.start_scan()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        app.media.flush()
        app.tmdb.flush()

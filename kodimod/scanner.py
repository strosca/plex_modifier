"""Durchsucht die Film-Bibliotheken und prüft die Namen gegen das gewählte Ablageformat."""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Optional

from . import layout as L
from . import naming as N
from . import quality as Q
from . import stereo as S
from .fixer import id_tag_for, stereo_label
from .folders import Seen
from .folders import status as folder_status
from .mediainfo import file_key
from .ratings import LimitReached, RatingsError
from .renames import RenameList
from .tmdb import TmdbError

SYSTEM_DIRS = {"@eadir", "$recycle.bin", "lost+found", "system volume information", ".trash",
               "#recycle", "@recycle", ".@__thumb", "@tmp", "plex versions", ".grab"}
FOLDER_ART = re.compile(r"^(poster|folder|cover|default|movie|fanart|backdrop|background|art|banner|"
                        r"logo|clearlogo|clearart|disc|discart|landscape|thumb|theme)(-\d+)?\.", re.I)
SAMPLE_RE = re.compile(r"(?:^|[\s._-])sample(?:$|[\s._-])", re.I)

SEVERITY = {"error": 3, "warn": 2, "info": 1}

ISSUE_TEXT = {
    "loose_file": ("error", "Datei liegt lose im Bibliotheksordner – das gewählte Format sieht einen eigenen Ordner pro Film vor."),
    "shared_folder": ("error", "Mehrere verschiedene Filme liegen im selben Ordner."),
    "folder_format": ("error", "Ordnername entspricht nicht dem gewählten Format."),
    "no_year": ("error", "Erscheinungsjahr fehlt im Namen – Kodi braucht es, um gleichnamige Filme zu unterscheiden."),
    "unclear": ("error", "Titel ist nicht erkennbar – bitte manuell zuordnen."),
    "release_junk": ("warn", "Release-Tags im Namen (z.B. 1080p, x264, German)."),
    "file_mismatch": ("warn", "Dateiname entspricht nicht dem gewählten Format."),
    "sub_mismatch": ("warn", "Untertitel-Dateien passen nicht zum Dateinamen des Films."),
    "duplicate": ("warn", "Film ist mehrfach vorhanden."),
    "location": ("warn", "Film liegt nicht an der Stelle, die das gewählte Format vorsieht."),
    "own_folder": ("warn", "Film liegt in einem eigenen Ordner, das gewählte Format sieht keinen vor."),
    "extras_dir": ("info", "Bonusmaterial erkennt Kodi nur in einem Ordner namens „Extras“. Andere Ordner liest es "
                           "eventuell als eigene Filme ein."),
    "stereo_tag": ("warn", "3D-Film, aber am Dateinamen erkennt Kodi das nicht. Er braucht eine Angabe wie „3D HSBS“."),
    "stereo_kind": ("info", "3D-Film, die Bildanordnung ist unbekannt. Unter „Anpassen“ auswählen, dann schaltet Kodi "
                            "von selbst auf 3D."),
    "nested": ("info", "Ordner ist in einem Unterordner verschachtelt."),
    "junk_files": ("info", "Überflüssige Dateien im Ordner (Samples, .txt, .url …)."),
    "versions": ("info", "Mehrere Versionen desselben Films im Ordner."),
    "id_mismatch": ("warn", "Die ID im Namen passt nicht zum erkannten TMDB-Treffer."),
    "mediathek": ("warn", "MediathekView-Benennung (Rubrik vorne, Sender-Zusätze, Nummer) – Titel wurde "
                          "herausgelöst, ggf. abgeschnitten."),
    "episode": ("warn", "Sieht nach einer Serienfolge aus – gehört eher in eine Serien-Bibliothek."),
}


def _hid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8", "surrogateescape")).hexdigest()[:12]


def _is_sample(name: str, size: int) -> bool:
    stem, _ = N.split_ext(name)
    return bool(SAMPLE_RE.search(stem)) and size < 1_500_000_000


def _is_local_extra(name: str) -> bool:
    stem, _ = N.split_ext(name)
    return stem.lower().endswith(N.LOCAL_EXTRA_SUFFIXES)


class Scanner:
    def __init__(self, config, mediainfo, tmdb, ratings=None) -> None:
        self.ratings = ratings
        self._ratings_thread: Optional[threading.Thread] = None
        self._ratings_timer: Optional[threading.Timer] = None
        self.config = config
        self.media = mediainfo
        self.tmdb = tmdb
        self.renames = RenameList(config.data_dir)
        self.seen = Seen(config.data_dir)
        self.stereo = S.Choices(config.data_dir)
        self.lock = threading.RLock()
        self.items: list[dict] = []
        self.by_id: dict[str, dict] = {}
        self.empty_dirs: list[dict] = []
        self.duplicates: list[dict] = []
        self.version = 0
        self.status = {"scanning": False, "enriching": False, "progress": 0, "total": 0,
                       "last_scan": None, "duration": None, "error": None, "message": ""}
        self._scan_thread: Optional[threading.Thread] = None
        self._enrich_thread: Optional[threading.Thread] = None
        self._enrich_cancel = threading.Event()
        self._rescan_requested = False
        self.media.on_update = self._on_media_update

    # ------------------------------------------------------------------ Steuerung
    def start_scan(self) -> bool:
        with self.lock:
            if self.status["scanning"]:
                self._rescan_requested = True
                return False
            self.status["scanning"] = True
            self.status["error"] = None
        self._scan_thread = threading.Thread(target=self._scan_safe, daemon=True)
        self._scan_thread.start()
        return True

    def reset_all(self) -> None:
        """Alles auf null: laufenden Abgleich abbrechen, Caches leeren, Scan wie beim ersten Start."""
        self._enrich_cancel.set()
        t = self._enrich_thread
        if t and t.is_alive():
            t.join(timeout=30)
        self._enrich_cancel.clear()
        self.tmdb.clear()
        self.media.clear()
        with self.lock:
            self.items, self.by_id, self.duplicates = [], {}, []
            self.status.update(error=None, enriching=False, enrich_done=0, enrich_total=0, message="")
            self.version += 1
        self.start_scan()

    def scan_now(self) -> None:
        """Synchroner Scan (z.B. direkt nach Umbenennungen)."""
        if self._scan_thread and self._scan_thread.is_alive():
            self._scan_thread.join()
        with self.lock:
            self.status["scanning"] = True
        self._scan_safe()

    def _scan_safe(self) -> None:
        try:
            self._scan()
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            with self.lock:
                self.status["error"] = str(exc)
        finally:
            with self.lock:
                self.status["scanning"] = False
                again = self._rescan_requested
                self._rescan_requested = False
            if again:
                self.start_scan()
            else:
                self._start_enrich()

    def _on_media_update(self) -> None:
        with self.lock:
            changed = False
            for it in self.items:
                before = (it.get("embedded_title"), it.get("duration"), it.get("media_state"))
                self._attach_media(it)
                if (it.get("embedded_title"), it.get("duration"), it.get("media_state")) != before:
                    it.pop("match_failed", None)
                    if self._match_stale(it):
                        it.pop("match", None)  # Laufzeit kam erst jetzt -> neu abgleichen
                    self._evaluate(it)
                    changed = True
            if changed:
                self.duplicates = self._find_duplicates(self.items)
            self.version += 1
        if changed:
            self._start_enrich()

    # ------------------------------------------------------------------ Scan
    def _scan(self) -> None:
        t0 = time.time()
        roots = self.config.library_roots()
        # Fortschritt = Anzahl der Einträge direkt im Bibliotheksordner (meist ein Ordner pro Film)
        total = 0
        for lib in roots:
            try:
                with os.scandir(lib) as entries:
                    total += sum(1 for _ in entries)
            except OSError:
                pass
        with self.lock:
            self.status.update(progress=0, total=max(total, 1), message="Ordner einlesen")
        items: list[dict] = []
        empty: list[dict] = []
        if not roots:
            with self.lock:
                self.status["error"] = ("Kein Filmordner erreichbar. In den Einstellungen nachsehen, ob er stimmt "
                                        "und die Platte angeschlossen ist." if self.config.configured_roots() else None)
        for lib in roots:
            excl = self.config.excluded_top_dirs(lib)
            self._walk(lib, lib, excl, items, empty)
        with self.lock:
            self.status.update(progress=self.status["total"], message="Auswerten")

        # Matches aus vorherigem Scan übernehmen (TMDB-Anreicherung)
        with self.lock:
            old = {it["id"]: it for it in self.items}
        for it in items:
            prev = old.get(it["id"])
            if prev and prev.get("match") and prev.get("match_key") == it.get("match_key"):
                it["match"] = prev["match"]
            self._attach_media(it)
            if self._match_stale(it):
                it.pop("match", None)
            self._evaluate(it)
        dups = self._find_duplicates(items)
        items.sort(key=lambda i: (N.normalize_for_compare(i["parsed"]["title"]), i["parsed"]["year"] or 0))
        with self.lock:
            self.items = items
            self.by_id = {i["id"]: i for i in items}
            self.empty_dirs = empty
            self.duplicates = dups
            counts = {str(r): 0 for r in roots}
            for it in items:
                counts[it["library"]] += 1
            self.seen.update(counts)
            self.version += 1
            self.status.update(last_scan=time.time(), duration=round(time.time() - t0, 2),
                               progress=len(items), total=len(items), message="")

    @property
    def layout(self) -> L.Layout:
        return L.from_config(self.config)

    def _walk(self, lib: Path, d: Path, excl: set, items: list, empty: list) -> bool:
        """Rekursiv; gibt zurück, ob im Teilbaum Videos liegen."""
        try:
            entries = list(os.scandir(d))
        except OSError:
            return True  # nicht lesbar -> nicht als leer melden
        files, subdirs, extras_dirs = [], [], []
        for e in entries:
            name = e.name
            try:
                if e.is_dir(follow_symlinks=False):
                    low = name.lower()
                    if name.startswith(".") or low in SYSTEM_DIRS:
                        continue
                    if d == lib and name in excl:
                        continue
                    if low in N.EXTRAS_DIRS:
                        extras_dirs.append(name)
                        continue
                    subdirs.append(Path(e.path))
                elif e.is_file():
                    st = e.stat()
                    files.append((name, st.st_size, st.st_mtime))
            except OSError:
                continue

        child_video = False
        for sd in sorted(subdirs):
            if self._walk(lib, sd, excl, items, empty):
                child_video = True
            if d == lib:
                with self.lock:
                    self.status["progress"] += 1

        videos, subs, images, nfos, txts, junk = [], [], [], [], [], []
        for name, size, mtime in files:
            _, ext = N.split_ext(name)
            if ext == ".txt" and size < 65536:
                txts.append(name)  # evtl. MediathekView-Infodatei – Zuordnung unten
            elif ext in N.VIDEO_EXT:
                if _is_sample(name, size):
                    junk.append(name)
                elif _is_local_extra(name):
                    continue
                else:
                    videos.append({"name": name, "size": size, "mtime": mtime})
            elif ext in N.SUB_EXT:
                subs.append(name)
            elif ext in N.IMAGE_EXT:
                images.append(name)
            elif ext == ".nfo":
                nfos.append(name)
            elif ext in N.JUNK_EXT or name.lower() in ("thumbs.db", ".ds_store", "desktop.ini"):
                junk.append(name)

        if not videos:
            if not child_video and d != lib:
                # nur den obersten leeren Ordner melden
                rel = d.relative_to(lib)
                if not any(str(rel).startswith(e["rel"] + os.sep) for e in empty if e["lib"] == str(lib)):
                    empty[:] = [e for e in empty
                                if not (e["lib"] == str(lib) and e["rel"].startswith(str(rel) + os.sep))]
                    size = sum(f[1] for f in files)
                    empty.append({"id": _hid("empty", str(d)), "lib": str(lib), "rel": str(rel),
                                  "path": str(d), "files": len(files), "size": size,
                                  "has_extras": bool(extras_dirs)})
            return child_video

        groups = self._group_videos(d, lib, videos)
        is_root = d == lib
        rel_dir = "" if is_root else d.relative_to(lib).as_posix()
        parts = [] if is_root else list(d.relative_to(lib).parts)
        depth = len(parts)
        in_category = self.layout.is_category(parts)   # "A", "1990er": auch mit nur einem Film kein Filmordner
        owns = (not is_root) and len(groups) == 1 and not child_video and not in_category

        claimed: set = set()
        for g in groups:
            g["files"].sort(key=lambda f: (f["part"] or 0, -f["size"]))
            primary = max(g["files"], key=lambda f: f["size"])
            item = {
                "id": _hid(str(d / primary["name"])),
                "library": str(lib),
                "dir": rel_dir,
                "dir_abs": str(d),
                "folder_name": "" if is_root else d.name,
                "owns_folder": owns,
                "in_root": is_root,
                "in_category": in_category,
                "shared": (not is_root) and len(groups) > 1,
                "has_children": child_video,
                "depth": depth,
                "files": g["files"],
                "primary": primary["name"],
                "size": sum(f["size"] for f in g["files"]),
                "added": max(f["mtime"] for f in g["files"]),
                "extras_dirs": extras_dirs if owns else [],
                "subs": [], "images": [], "nfos": [], "junk": [],
                "folder_files": [],
            }
            stems = [N.split_ext(f["name"])[0] for f in g["files"]]
            for coll, key in ((subs, "subs"), (images, "images"), (nfos, "nfos"), (txts, "nfos")):
                for name in coll:
                    if any(name.lower().startswith(s.lower()) for s in stems):
                        item[key].append(name)
                        claimed.add(name)
            for name in item["nfos"]:
                if name.lower().endswith(".txt"):
                    try:
                        text = (d / name).read_bytes().decode("utf-8", "replace")
                        info = N.parse_mediathek_info(text)
                        if info:
                            item["mt_info"] = info
                    except OSError:
                        pass
            items.append(item)
            g["item"] = item

        if owns:
            it = groups[0]["item"]
            for name in subs:
                if name not in claimed:
                    it["subs"].append(name)
            # Untertitel in "Subs"/"Subtitles"-Ordnern -> mit aufnehmen und neben den Film legen
            for ed in extras_dirs:
                if ed.lower() not in ("subs", "subtitles"):
                    continue
                try:
                    for e in os.scandir(d / ed):
                        if e.is_file() and N.split_ext(e.name)[1] in N.SUB_EXT:
                            it["subs"].append(f"{ed}/{e.name}")
                except OSError:
                    pass
            for name in images + nfos:
                if name not in claimed:
                    it["folder_files"].append(name)
            it["junk"] = junk + [t for t in txts if t not in claimed]
        else:
            for g in groups:
                g["item"]["junk"] = []

        for g in groups:
            it = g["item"]
            fparse = N.parse_name(it["folder_name"], is_file=False) if it["folder_name"] else None
            pparse = N.parse_name(it["primary"], is_file=True, folder=it["folder_name"] or None)
            it["folder_parse"] = fparse
            it["file_parse"] = pparse
            base = self._merge_parse(fparse if owns else None, pparse)
            # schon sauber benannt: Titel, Jahr und Edition stehen eindeutig fest
            vals = L.recognise(L.known_layouts(self.config), it["folder_name"] if owns else "", N.split_ext(it["primary"])[0])
            it["clean"] = bool(vals)
            if vals:
                base.update(title=vals.get("titel") or vals["original"], year=int(vals["jahr"]),
                            edition=vals.get("edition") or base.get("edition"))
            it["parsed"] = it["parsed_base"] = base
            it["match_key"] = f"{it['parsed']['title']}|{it['parsed']['year']}|{it['parsed'].get('tmdb')}"
        return True

    def _group_videos(self, d: Path, lib: Path, videos: list) -> list[dict]:
        folder_parse = N.parse_name(d.name, is_file=False) if d != lib else None
        folder_clear = folder_parse and not N.is_unclear_title(folder_parse["title"])
        groups: dict[str, dict] = {}
        for v in videos:
            p = N.parse_name(v["name"], is_file=True)
            stem, _ = N.split_ext(v["name"])
            if re.fullmatch(r"(?:cd|disc|disk|dvd|part|pt)[\s._-]?(\d{1,2})", stem, re.I):
                p["part"] = int(re.search(r"\d+", stem).group(0))
                p["title"] = ""
            v["part"] = p["part"]
            v["name_stereo"], v["name_maybe"] = p["stereo"], p["stereo_maybe"]
            vals = L.recognise(L.known_layouts(self.config), "", stem)
            if vals:
                p["title"], p["year"] = vals.get("titel") or vals["original"], int(vals["jahr"])
                v["name_stereo"] = v["name_stereo"] or S.canon(vals.get("3d"))
            v["parsed_title"] = p["title"]
            title_unclear = N.is_unclear_title(p["title"])
            if folder_clear and (title_unclear or N.similarity(p["title"], folder_parse["title"]) >= 0.8):
                key = "__folder__"
            elif title_unclear:
                key = "__unclear__" if d != lib else "__u__" + v["name"]
            else:
                # 2D und 3D desselben Films sind zwei Filme (im gemeinsamen Filmordner bleiben sie zusammen)
                key = N.normalize_for_compare(p["title"]) + ("~3d" if p["stereo"] else "") + f"|{p['year'] or ''}"
                # gleicher Titel ohne/mit Jahr zusammenlegen
                for existing in list(groups):
                    if existing.split("|")[0] == key.split("|")[0] and (
                            existing.endswith("|") or key.endswith("|")):
                        key = existing
                        break
            groups.setdefault(key, {"files": []})["files"].append(v)
        # unklare Dateien in Ordner mit genau einer erkannten Gruppe -> dazu
        if "__unclear__" in groups and len(groups) == 2:
            other = next(k for k in groups if k != "__unclear__")
            groups[other]["files"].extend(groups.pop("__unclear__")["files"])
        return list(groups.values())

    @staticmethod
    def _merge_parse(fp: Optional[dict], pp: dict) -> dict:
        def good(p):
            return p and p["title"] and not N.is_unclear_title(p["title"])

        if pp.get("mediathek") and good(pp) and not (fp and fp["year"]):
            # MediathekView: Ordner ist oft nur das Thema (Rubrik) -> Dateiname gewinnt
            base, other = pp, None
            src = "mediathek"
        elif good(fp) and (fp["year"] or not pp["year"]):
            base, other = fp, pp
            src = "folder"
        elif good(pp):
            base, other = pp, fp
            src = "file"
        elif good(fp):
            base, other = fp, pp
            src = "folder"
        else:
            base, other = pp, fp
            src = "file"
        out = dict(base)
        if other:
            for k in ("year", "edition", "tmdb", "imdb", "resolution", "stereo_maybe", "title3d"):
                if not out.get(k) and other.get(k):
                    # Jahr nur übernehmen, wenn Titel ähnlich
                    if k == "year" and other.get("title") and base.get("title") and \
                            N.similarity(other["title"], base["title"]) < 0.6:
                        continue
                    out[k] = other[k]
        out["source"] = src
        return out

    # ------------------------------------------------------------------ Bewertung
    @staticmethod
    def _match_stale(it: dict) -> bool:
        """Treffer ohne Laufzeit ermittelt, die jetzt bekannt ist, und er war unsicher/mehrdeutig."""
        m = it.get("match")
        return bool(m and it.get("duration") and not m.get("with_duration")
                    and (m.get("ambiguous") or m.get("confidence", 0) < 0.8))

    def _attach_media(self, it: dict) -> None:
        """Mediainfos übernehmen; media_state sagt, warum ggf. keine Laufzeit da ist."""
        if not self.media.available:
            it["media_state"] = "none"
            return
        d = Path(it["dir_abs"])
        for f in it["files"]:
            info = self.media.get(d / f["name"])
            if info is not None:
                f["media"] = info
            else:
                f.pop("media", None)
        prim = next((f for f in it["files"] if f["name"] == it["primary"]), None)
        pm = prim.get("media") if prim else None
        if pm is None:
            it["media_state"], it["media_msg"] = "pending", None
        elif pm.get("error"):
            it["media_state"], it["media_msg"] = "error", pm.get("error_msg")
        elif not pm.get("duration"):
            it["media_state"], it["media_msg"] = "noduration", pm.get("duration_msg")
        else:
            it["media_state"], it["media_msg"] = "ok", None
        if pm and not pm.get("error"):
            m = pm
            it["resolution"] = Q.resolution_label(m.get("width"), m.get("height"))
            it["duration"] = m.get("duration")
            it["vcodec"] = m.get("vcodec")
            it["hdr"] = m.get("hdr")
            it["embedded_title"] = m.get("title")
        elif not it.get("resolution"):
            it["resolution"] = it["parsed"].get("resolution")

    def _find_stereo(self, it: dict) -> None:
        """3D-Angabe je Datei: von Hand gewählt > Name > Videodaten > "3D" im Titel, das TMDB nicht kennt."""
        files = it["files"]
        folder = (it.get("folder_parse") or {}) if it["owns_folder"] else {}
        tagged = any(f.get("name_stereo") for f in files)
        m = self._sure_match(it)
        not_title = bool(m) and not any(S.TITLE_3D.search(m.get(k) or "") for k in ("title", "original_title"))
        for f in files:
            name = f.get("name_stereo") or (None if tagged else folder.get("stereo"))
            media = (f.get("media") or {}).get("stereo") or {}
            chosen = self.stereo.values.get(file_key(Path(it["dir_abs"]) / f["name"])) if self.stereo.values else None
            maybe = f.get("name_maybe") or folder.get("stereo_maybe")
            f["stereo_set"], f["stereo_guess"], f["stereo_embedded"] = bool(chosen), False, False
            if chosen:
                f["stereo"] = None if chosen == "none" else chosen
            elif name and name != "3D":
                f["stereo"] = name
            elif media:
                f["stereo"], f["stereo_embedded"] = media["label"], bool(media["embedded"])
            elif name:
                f["stereo"] = name
            elif maybe and not_title:
                f["stereo"], f["stereo_guess"] = "3D", True
            else:
                f["stereo"] = None
        labels = {f["stereo"] for f in files}
        it["stereo"] = labels.pop() if len(labels) == 1 else "2D + 3D" if None in labels else "3D"
        prim = next(f for f in files if f["name"] == it["primary"])
        md = prim.get("media") or {}
        if md and not md.get("error"):
            it["resolution"] = Q.resolution_label(md.get("width"), md.get("height"), prim["stereo"])

    def _evaluate(self, it: dict) -> None:
        codes: list[str] = []
        self._find_stereo(it)
        p = dict(it["parsed_base"])
        # Eingebetteter Titel (Container-Metadaten) als zusätzliche Quelle
        emb = it.get("embedded_title")
        if emb:
            ep = N.parse_name(emb, is_file=False)
            if ep["title"] and ep["year"] and not N.is_unclear_title(ep["title"]):
                if N.is_unclear_title(p["title"]):
                    p.update(title=ep["title"], year=ep["year"], source="embedded")
                elif not p["year"] and N.similarity(p["title"], ep["title"]) >= 0.8:
                    p.update(year=ep["year"], source="embedded")
        # MediathekView: Infodatei hat den vollständigen (nicht abgeschnittenen) Titel
        mt = (it.get("file_parse") or {}).get("mediathek")
        info = it.get("mt_info") or {}
        alts: list[str] = list(mt["candidates"][1:]) if mt and p.get("source") == "mediathek" else []
        if info.get("Titel") and (mt or N.is_unclear_title(p["title"])):
            full = N.clean_broadcast_title(info["Titel"])
            if full and not N.is_unclear_title(full):
                if p["title"] and p["title"] != full:
                    alts.insert(0, p["title"])
                p["title"] = full
                p["source"] = "mediathek"
                if mt:
                    mt = dict(mt, maybe_truncated=False)
        # "Avatar 3D (2009)" oder "Step Up 3D (2010)"? TMDB beide Schreibweisen anbieten
        if p.get("stereo_maybe") and S.TITLE_3D.search(p["title"]):
            alts.insert(0, re.sub(r"\s+", " ", S.TITLE_3D.sub(" ", p["title"])).strip(" -"))
        elif p.get("title3d"):
            alts.insert(0, p["title"] + " 3D")
        p["alt_titles"] = [a for a in alts if a != p["title"]]
        p["truncated"] = bool(mt and mt.get("maybe_truncated"))
        it["parsed"] = p
        if mt:
            codes.append("mediathek")
            if mt.get("episode"):
                codes.append("episode")
        codes.extend(self._check_place(it))
        for f in it["files"]:
            if f["stereo"] and not f["stereo_guess"] and not f["stereo_embedded"] and \
                    not (f["stereo"] == "3D" and f.get("name_stereo")) and \
                    not S.understood(N.split_ext(f["name"])[0], f["stereo"]):
                codes.append("stereo_tag")
            if f["stereo"] == "3D" and not f["stereo_set"]:
                codes.append("stereo_kind")
        if N.is_unclear_title(p["title"]):
            codes.append("unclear")
        elif not p["year"]:
            codes.append("no_year")  # auch mit TMDB-Treffer: das Jahr muss in den Namen
        m = it.get("match")
        if m and p.get("tmdb") and str(m.get("id")) != str(p["tmdb"]):
            codes.append("id_mismatch")
        seen = []
        for c in codes:
            if c not in seen:
                seen.append(c)
        it["issues"] = [{"code": c, "severity": ISSUE_TEXT[c][0], "text": ISSUE_TEXT[c][1]} for c in seen]
        self._set_status(it)
        it["suggestion"] = self.suggest(it)
        r = self.ratings.cached(self._imdb_id(it)) if self.ratings else None
        it["ratings"] = r

    def _check_place(self, it: dict) -> list[str]:
        """Ordner, Dateiname und Ort gegen das gewählte Format prüfen."""
        lay = self.layout
        title_ok = not N.is_unclear_title(it["parsed"]["title"])
        codes: list[str] = []
        stems = [N.split_ext(f["name"])[0] for f in it["files"]]
        multi = len(stems) > 1
        parts = list(Path(it["dir"]).parts) if it["dir"] else []

        def file_codes(known):
            """-> (Codes, Werte aus dem Dateinamen)"""
            got = [lay.match_file(s, known, multi) for s in stems]
            if all(got):
                return [], got[0]
            # Nur das Jahr fehlt: dafür gibt es schon "Jahr fehlt"
            return ([] if known is None and title_ok and not it["file_parse"]["year"] else ["file_mismatch"]), None

        vals = None
        if lay.own_folder and not it["owns_folder"]:
            codes.append("loose_file" if it["in_root"] or it.get("in_category") else "shared_folder")
            if it["file_parse"]["junk"] and title_ok:
                codes.append("release_junk")
        elif lay.own_folder:
            known = lay.match_folder(it["folder_name"])
            fp = it["folder_parse"]
            if known:
                fc, vals = file_codes(known)
                codes.extend(fc)
                parts = parts[:-1]
            elif title_ok and fp and not fp["year"] and not fp["junk"]:
                codes.append("no_year")  # Ordner ist nur wegen des fehlenden Jahres falsch
            else:
                codes.append("folder_format")
                if fp and fp["junk"]:
                    codes.append("release_junk")
            low = [s.lower() for s in stems]
            if any(not any(s.lower().startswith(st) for st in low) for s in it["subs"]):
                codes.append("sub_mismatch")
        elif it["owns_folder"]:
            codes.append("own_folder")
            if it["file_parse"]["junk"] and title_ok:
                codes.append("release_junk")
        else:
            fc, vals = file_codes(None)
            codes.extend(fc)
            if fc and it["file_parse"]["junk"] and title_ok:
                codes.append("release_junk")

        if vals and not lay.right_place(parts, vals):
            # Sammlungsordner wie "Harry Potter/" stören Kodi nicht; alte Sortierordner ("A", "1990er") räumen wir auf
            sorting = any(L.SORT_DIR_RE.fullmatch(p) for p in parts)
            codes.append("location" if lay.cats or sorting else "nested")
        elif it["owns_folder"] and it["depth"] > 1 and not vals and not lay.cats:
            codes.append("nested")
        if it["owns_folder"]:
            kinds = [f["stereo"] for f in it["files"]]
            if multi and not any(f["part"] for f in it["files"]) and len(set(kinds)) < len(kinds):
                codes.append("versions")
            if it["junk"]:
                codes.append("junk_files")
            if any(x.lower() not in ("extras", "subs", "subtitles", "sample", "samples") for x in it["extras_dirs"]):
                codes.append("extras_dir")
        return codes

    @staticmethod
    def _set_status(it: dict) -> None:
        sev = max((SEVERITY[i["severity"]] for i in it["issues"]), default=0)
        it["status"] = {3: "error", 2: "warn", 1: "info", 0: "ok"}[sev]
        it["needs_fix"] = any(i["severity"] in ("error", "warn") and i["code"] != "duplicate"
                              for i in it["issues"])

    def name_for(self, it: dict, sugg: dict, lay: Optional[L.Layout] = None) -> dict:
        """Pfad nach dem gewählten Format. folder = Ziel ohne Endung (Filmordner bzw. Datei), show = Anzeige."""
        lay = lay or self.layout
        tag = id_tag_for(self.config["folder_id_tag"], sugg.get("tmdb_id"), sugg.get("imdb_id"))
        labels = {f["name"]: stereo_label(f, sugg["title"]) for f in it["files"]}
        common = set(labels.values())
        folder, stem = lay.render(titel=sugg["title"], jahr=sugg["year"], original=sugg.get("original_title"),
                                  edition=sugg.get("edition"), id=tag, aufloesung=it.get("resolution"),
                                  stereo=labels[it["primary"]], folder_stereo=common.pop() if len(common) == 1 else None)
        ext = os.path.splitext(it["primary"])[1]
        path = f"{folder}/{stem}" if folder else stem
        if not lay.own_folder:
            return {"folder": path, "show": path + ext}
        same = folder.rsplit("/", 1)[-1] == stem
        return {"folder": folder, "show": folder + "/" + ("" if same else stem + ext)}

    @staticmethod
    def _same_film(hit: dict, m: dict) -> bool:
        """Meinen Listeneintrag und TMDB-Treffer denselben Film?"""
        if hit.get("tmdb_id") and m.get("id"):
            return int(hit["tmdb_id"]) == int(m["id"])
        if not m.get("year") or abs(hit["year"] - m["year"]) > 1:
            return False
        return max(N.similarity(hit["title"], m.get("title") or ""),
                   N.similarity(hit["title"], m.get("original_title") or "")) >= 0.88

    def _list_suggestion(self, it: dict, base: Optional[dict]) -> Optional[dict]:
        """Vorschlag aus der importierten Liste, abgeglichen mit TMDB.

        tmdb_state: "ok" bestätigt · "dispute" TMDB nennt einen anderen Film · "none" kein klarer
        Treffer · "pending" Abgleich läuft noch · "off" kein TMDB-Key
        """
        hit = self.renames.lookup(it)
        if not hit:
            return None
        m = it.get("match")
        same = None
        if m and m.get("ambiguous"):
            same = next((a for a in m["ambiguous"] if self._same_film(hit, a)), None)
        elif m and self._same_film(hit, m):
            same = m
        if same:
            state = "ok"
        elif base and base["source"] == "tmdb":
            state = "dispute"
        elif m or it.get("match_failed"):
            state = "none"
        else:
            state = "pending" if self.tmdb.enabled else "off"
        title = hit["title"]
        if same and self.config["title_language"] == "original":
            title = same.get("original_title") or title
        sugg = {"title": title, "year": hit["year"], "edition": hit["edition"],
                "tmdb_id": same["id"] if same else hit["tmdb_id"],
                "imdb_id": same.get("imdb_id") if same else None,
                "original_title": same.get("original_title") if same else None,
                "source": "list", "confidence": 0.98 if same else 0.9,
                "list_via": hit["via"], "list_old": hit["old"], "list_runtime": hit["runtime"],
                "list_minutes": round(hit["seconds"] / 60) if hit["seconds"] else None,
                "file_minutes": round(it["duration"] / 60) if it.get("duration") else None,
                "tmdb_state": state}
        if state in ("dispute", "pending") or hit["runtime"] == "other":
            sugg["confidence"] = 0.7  # nur nach Prüfung übernehmen
        if state == "dispute":
            sugg["alt"] = dict(base, **self.name_for(it, base))
        return sugg

    def _target_taken(self, it: dict, folder: str) -> bool:
        target, cur = Path(it["library"]) / folder, Path(it["dir_abs"])
        try:
            if self.layout.own_folder:
                if target == cur or not target.is_dir() or os.path.samefile(target, cur):
                    return False
                with os.scandir(target) as entries:
                    return any(e.is_file() and N.split_ext(e.name)[1] in N.VIDEO_EXT for e in entries)
            own = {f["name"] for f in it["files"]} if target.parent == cur else set()
            return any((target.parent / (target.name + ext)).exists() and target.name + ext not in own
                       for ext in {N.split_ext(f["name"])[1] for f in it["files"]} | {".mkv", ".mp4", ".avi"})
        except OSError:
            return False

    def folders(self) -> list[dict]:
        with self.lock:
            items = list(self.items)
        return folder_status(self.config, items, self.seen)

    def layout_stats(self, lay: L.Layout) -> dict:
        """Wie viele Filme passen schon zu diesem Format? (für die Vorschau in den Einstellungen)"""
        with self.lock:
            ok = sum(1 for it in self.items if all(
                lay.conforms(it["dir"], N.split_ext(f["name"])[0], len(it["files"]) > 1) for f in it["files"]))
            return {"movies": len(self.items), "fit": ok}

    def set_stereo(self, it: dict, value: str) -> None:
        """3D-Angabe von Hand festlegen ("none" = kein 3D) und merken."""
        if value != "none" and value not in S.LABELS:
            raise ValueError(value)
        self.stereo.set([file_key(Path(it["dir_abs"]) / f["name"]) for f in it["files"]], value)
        with self.lock:
            self._evaluate(it)
            self.duplicates = self._find_duplicates(self.items)
            self.version += 1

    def refresh_suggestions(self) -> None:
        """Nach Import/Entfernen der Liste: alle Vorschläge neu berechnen."""
        with self.lock:
            for it in self.items:
                it["suggestion"] = self.suggest(it)
            self.duplicates = self._find_duplicates(self.items)
            self.version += 1

    def renames_info(self) -> Optional[dict]:
        with self.lock:
            if not self.renames.active:
                return None
            hits = [i["suggestion"] for i in self.items
                    if i["needs_fix"] and (i.get("suggestion") or {}).get("source") == "list"]
            return dict(self.renames.meta, matched=len(hits),
                        disputed=sum(1 for s in hits if s["tmdb_state"] == "dispute"))

    def suggest(self, it: dict) -> Optional[dict]:
        """Vorschlag für den neuen Namen (aus der Liste, TMDB oder dem Dateinamen)."""
        p = it["parsed"]
        m = it.get("match")
        lang_mode = self.config["title_language"]
        sugg = None
        sure = m if m and not m.get("ambiguous") and m.get("confidence", 0) >= 0.8 else {}
        # ab 60 % vorschlagen (unter 80 % nur zum Prüfen, nicht im Auto-Fix vorausgewählt);
        # mehrdeutige Treffer (gleichnamige Filme) muss der Nutzer selbst wählen
        if it.get("clean") and it["owns_folder"]:
            # Name ist schon sauber, nur Ort oder Aufbau passt nicht (z.B. Format gewechselt): Titel nicht anfassen
            sugg = {"title": p["title"], "year": p["year"], "edition": p.get("edition"),
                    "tmdb_id": sure.get("id") or p.get("tmdb"), "imdb_id": sure.get("imdb_id") or p.get("imdb"),
                    "original_title": sure.get("original_title"), "source": "name", "confidence": 0.95}
        elif m and m.get("confidence", 0) >= 0.6 and m.get("year") and not m.get("ambiguous"):
            title = m["original_title"] if lang_mode == "original" else m["title"]
            if lang_mode == "parsed" and p["title"] and not N.is_unclear_title(p["title"]):
                title = p["title"]
            sugg = {"title": title, "year": m["year"], "edition": p.get("edition"),
                    "tmdb_id": m.get("id"), "imdb_id": m.get("imdb_id"), "source": "tmdb",
                    "original_title": m.get("original_title"),
                    "confidence": m["confidence"],
                    "year_from_name": bool(p["year"]),
                    "tmdb_runtime": m.get("runtime"),
                    "file_minutes": round(it["duration"] / 60) if it.get("duration") else None}
            if p["year"] and abs(p["year"] - m["year"]) > 1:
                sugg["confidence"] = min(sugg["confidence"], 0.6)
        elif p["title"] and p["year"] and not N.is_unclear_title(p["title"]):
            sugg = {"title": p["title"], "year": p["year"], "edition": p.get("edition"),
                    "tmdb_id": p.get("tmdb"), "imdb_id": p.get("imdb"), "source": "name",
                    "confidence": 0.85 if not it["file_parse"]["junk"] or it["owns_folder"] else 0.8}
        sugg = self._list_suggestion(it, sugg) or sugg
        if not sugg:
            return None
        sugg.update(self.name_for(it, sugg))
        sugg["auto_ok"] = sugg["confidence"] >= 0.8
        mt = (it.get("file_parse") or {}).get("mediathek")
        if mt and mt.get("episode"):
            sugg["auto_ok"] = False
        # Ziel gibt es schon (anderer Film dort)? -> kein Auto-Fix
        if self._target_taken(it, sugg["folder"]):
            sugg["conflict"] = "Am Ziel liegt schon ein Film – vermutlich ein Duplikat."
            sugg["auto_ok"] = False
        return sugg

    # ------------------------------------------------------------------ Duplikate
    @staticmethod
    def _is_3d(it: dict) -> bool:
        return bool(it.get("stereo")) and it["stereo"] != "2D + 3D"

    def _find_duplicates(self, items: list) -> list[dict]:
        groups: dict[str, list] = {}
        for it in items:
            p = it["parsed"]
            m = it.get("match")
            # 2D und 3D sind keine Duplikate voneinander
            ed = N.normalize_for_compare(p.get("edition") or "") + ("|3d" if self._is_3d(it) else "")
            if m and m.get("confidence", 0) >= 0.9:
                key = f"tmdb:{m['id']}|{ed}"
            elif p.get("tmdb"):
                key = f"tmdb:{p['tmdb']}|{ed}"
            elif p["year"] and not N.is_unclear_title(p["title"]):
                key = f"t:{N.normalize_for_compare(p['title'])}|{p['year']}|{ed}"
            else:
                continue
            groups.setdefault(key, []).append(it)
        # Vorschlag zeigt auf einen Ordner, in dem schon ein anderer Film liegt
        # (z.B. "Honig im Kopf" ohne Jahr -> "Honig im Kopf (2014)" gibt es schon)
        owner = {os.path.normcase(it["dir_abs"]): it for it in items if it["owns_folder"]}
        for it in items:
            owner.setdefault(os.path.normcase(os.path.join(it["dir_abs"], N.split_ext(it["primary"])[0])), it)
        for it in items:
            s = it.get("suggestion") or {}
            if not s.get("folder"):
                continue
            target = os.path.normcase(str(Path(it["library"]) / s["folder"]))
            other = owner.get(target)
            if other is not None and other is not it and self._is_3d(other) == self._is_3d(it):
                groups.setdefault(f"dir:{target}", [other]).append(it)
        # identische Dateigrößen (> 200 MB) – sehr wahrscheinlich gleiche Datei
        by_size: dict[int, list] = {}
        for it in items:
            for f in it["files"]:
                if f["size"] > 200_000_000:
                    by_size.setdefault(f["size"], []).append(it)
        # Alle Hinweise (TMDB-ID, Titel+Jahr, Zielordner, Dateigröße) zu einer Gruppe pro Film
        # zusammenführen – überlappende Gruppen werden verschmolzen, nie doppelt angezeigt.
        parent: dict[str, str] = {}

        def find(x: str) -> str:
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        cands = [(key, "title", [i["id"] for i in its]) for key, its in groups.items()]
        cands += [(f"size:{size}", "size", [i["id"] for i in its]) for size, its in by_size.items()]
        cands = [(k, kind, list(dict.fromkeys(ids))) for k, kind, ids in cands]
        cands = [c for c in cands if len(c[2]) > 1]
        for _, _, ids in cands:
            for other in ids[1:]:
                parent[find(other)] = find(ids[0])
        merged: dict[str, dict] = {}
        for key, kind, ids in cands:
            g = merged.setdefault(find(ids[0]), {"key": key, "kind": kind, "items": []})
            if kind == "title":
                g["kind"] = "title"  # Titel-Treffer ist aussagekräftiger als nur gleiche Größe
            g["items"].extend(i for i in ids if i not in g["items"])
        out = list(merged.values())
        by_id = {it["id"]: it for it in items}
        for g in out:
            g["quality"] = Q.compare([by_id[i] for i in g["items"]])
        dup_ids = {i for g in out for i in g["items"]}
        for it in items:
            it["issues"] = [i for i in it["issues"] if i["code"] != "duplicate"]
            if it["id"] in dup_ids:
                it["issues"].append({"code": "duplicate", "severity": "warn", "text": ISSUE_TEXT["duplicate"][1]})
                self._set_status(it)
        return out

    # ------------------------------------------------------------------ TMDB-Anreicherung
    def _start_enrich(self) -> None:
        if not self.tmdb.enabled:
            return
        if self._enrich_thread and self._enrich_thread.is_alive():
            return
        self._enrich_thread = threading.Thread(target=self._enrich, daemon=True)
        self._enrich_thread.start()

    def _enrich(self) -> None:
        try:
            # Durchläufe wiederholen, bis nichts mehr offen ist (z.B. weil während des Abgleichs
            # ein neuer Scan lief oder Laufzeiten nachkamen und Treffer verworfen wurden)
            for _ in range(5):
                with self.lock:
                    todo = [it for it in self.items if not it.get("match") and not it.get("match_failed")]
                if not todo or self._enrich_cancel.is_set():
                    break
                if not self._enrich_pass(todo):
                    break
        finally:
            with self.lock:
                self.duplicates = self._find_duplicates(self.items)
                self.status.update(enriching=False, message="")
                self.version += 1
            self.tmdb.flush()
        if not self._enrich_cancel.is_set():
            self.start_ratings()

    # ------------------------------------------------------------------ IMDb / Rotten Tomatoes
    @staticmethod
    def _sure_match(it: dict) -> Optional[dict]:
        """TMDB-Treffer, der sicher genug ist, um ihm Bewertungen zuzuordnen."""
        m = it.get("match")
        if not m or m.get("ambiguous"):
            return None
        return m if (m.get("confidence", 0) >= 0.8 or it["parsed"].get("tmdb")) else None

    def _imdb_id(self, it: dict) -> Optional[str]:
        if it["parsed"].get("imdb"):
            return it["parsed"]["imdb"]
        m = self._sure_match(it)
        return m.get("imdb_id") if m else None

    def _retry_ratings(self, delay: float) -> None:
        """Später erneut versuchen (Key noch nicht aktiviert, Netz weg, Tageslimit)."""
        if self._ratings_timer:
            self._ratings_timer.cancel()
        self._ratings_timer = threading.Timer(max(30.0, delay), self.start_ratings)
        self._ratings_timer.daemon = True
        self._ratings_timer.start()

    def ratings_info(self) -> dict:
        with self.lock:
            cands = [it for it in self.items if self._sure_match(it) or it["parsed"].get("imdb")]
            have = sum(1 for it in self.items if it.get("ratings"))
        r = self.ratings
        return {"enabled": bool(r and r.enabled), "with_ratings": have, "candidates": len(cands),
                "movies": len(self.items), "error": r.last_error if r else None,
                "blocked_until": r.blocked_until if r and r.blocked_until > time.time() else 0,
                "running": bool(self._ratings_thread and self._ratings_thread.is_alive())}

    def start_ratings(self) -> None:
        if not self.ratings or not self.ratings.enabled:
            return
        if self._ratings_thread and self._ratings_thread.is_alive():
            return
        self._ratings_thread = threading.Thread(target=self._ratings_run, daemon=True)
        self._ratings_thread.start()

    def _ratings_run(self) -> None:
        with self.lock:
            cands = [it for it in self.items if self._sure_match(it) or it["parsed"].get("imdb")]
        todo = []
        for it in cands:
            imdb = self._imdb_id(it)
            if not imdb:
                m = self._sure_match(it)
                try:  # IMDb-ID steht in den TMDB-Details (einmalig, danach im Cache)
                    imdb = self.tmdb.details(int(m["id"])).get("imdb_id")
                except (TmdbError, ValueError, TypeError, KeyError):
                    imdb = None
                if imdb:
                    with self.lock:
                        m["imdb_id"] = imdb
            if imdb and self.ratings.needs_fetch(imdb):
                todo.append((it, imdb))
        self.tmdb.flush()
        with self.lock:
            # bereits bekannte Bewertungen sofort anzeigen
            for it in cands:
                it["ratings"] = self.ratings.cached(self._imdb_id(it))
            self.version += 1
            self.status.update(ratings=bool(todo), ratings_done=0, ratings_total=len(todo), ratings_note=None)
        done = 0
        try:
            for it, imdb in todo:
                if self._enrich_cancel.is_set():
                    break
                try:
                    r = self.ratings.fetch(imdb)
                except LimitReached as exc:
                    with self.lock:
                        self.status["ratings_note"] = str(exc)
                    self.ratings.last_error = str(exc)
                    self._retry_ratings(self.ratings.blocked_until - time.time())
                    break
                except RatingsError as exc:
                    print(f"[kodi-modifier] Bewertungen: {exc}", flush=True)
                    self.ratings.last_error = str(exc)
                    with self.lock:
                        self.status["ratings_note"] = str(exc)
                    self._retry_ratings(600)   # z.B. Key erst später aktiviert
                    break
                self.ratings.last_error = None
                done += 1
                with self.lock:
                    it["ratings"] = r
                    self.status["ratings_done"] = done
                    if done % 20 == 0:
                        self.version += 1
                if done % 50 == 0:
                    self.ratings.flush()
        finally:
            self.ratings.flush()
            with self.lock:
                self.status["ratings"] = False
                self.version += 1

    def _enrich_pass(self, todo: list) -> bool:
        """Ein Abgleich-Durchlauf. False = abgebrochen (Fehler oder Reset)."""
        with self.lock:
            self.status.update(enriching=True, enrich_done=0, enrich_total=len(todo),
                               message=f"TMDB-Abgleich: 0/{len(todo)}")
        done = 0
        stop = threading.Event()

        def lookup(it):
            if stop.is_set() or self._enrich_cancel.is_set():
                return it, None, None
            p = it["parsed"]
            if N.is_unclear_title(p["title"]) and not p.get("tmdb"):
                return it, None, "skip"
            try:
                m = self.tmdb.best_match(p["title"], p["year"], p.get("tmdb"),
                                         alt_titles=tuple(p.get("alt_titles") or ()),
                                         duration=it.get("duration"),
                                         truncated=bool(p.get("truncated")))
                return it, m, None
            except TmdbError as exc:
                stop.set()
                return it, None, exc

        # mehrere Filme gleichzeitig – die Drosselung im TMDB-Client hält das Limit ein
        with ThreadPoolExecutor(max_workers=6) as pool:
            for it, m, err in pool.map(lookup, todo):
                if isinstance(err, TmdbError):
                    with self.lock:
                        self.status["error"] = str(err)
                    continue
                if self._enrich_cancel.is_set():
                    continue
                with self.lock:
                    if err == "skip":
                        it["match_failed"] = True  # unklarer Titel -> nur manuell
                    elif not stop.is_set():
                        if m and m.get("confidence", 0) >= 0.55:
                            m["with_duration"] = bool(it.get("duration"))
                            it["match"] = m
                        else:
                            it["match_failed"] = True
                        self._evaluate(it)
                    done += 1
                    self.status["message"] = f"TMDB-Abgleich: {done}/{len(todo)}"
                    self.status["enrich_done"] = done
                    if done % 25 == 0:
                        self.duplicates = self._find_duplicates(self.items)
                        self.version += 1
                if done % 25 == 0:
                    self.tmdb.flush()
        return not stop.is_set() and not self._enrich_cancel.is_set()

    def set_match(self, it: dict, match: Optional[dict]) -> None:
        with self.lock:
            it["match"] = match
            self._evaluate(it)
            self.duplicates = self._find_duplicates(self.items)
            self.version += 1

    # ------------------------------------------------------------------ Ausgabe
    def stats(self) -> dict:
        with self.lock:
            its = self.items
            return {
                "movies": len(its),
                "size": sum(i["size"] for i in its),
                "errors": sum(1 for i in its if i["status"] == "error"),
                "warnings": sum(1 for i in its if i["status"] == "warn"),
                "ok": sum(1 for i in its if i["status"] in ("ok", "info")),
                "needs_fix": sum(1 for i in its if i["needs_fix"]),
                "duplicates": len(self.duplicates),
                "empty_dirs": len(self.empty_dirs),
                "libraries": [str(p) for p in self.config.library_roots()],
            }

    @staticmethod
    def summary(it: dict) -> dict:
        p = it["parsed"]
        m = it.get("match") or {}
        return {
            "id": it["id"],
            "title": (m.get("title") if m.get("confidence", 0) >= 0.8 else None) or p["title"],
            "parsed_title": p["title"],
            "year": (m.get("year") if m.get("confidence", 0) >= 0.8 else None) or p["year"],
            "edition": p.get("edition"),
            "library": it["library"],
            "dir": it["dir"],
            "primary": it["primary"],
            "files": len(it["files"]),
            "size": it["size"],
            "added": it["added"],
            "resolution": it.get("resolution"),
            "hdr": it.get("hdr"),
            "stereo": it.get("stereo"),
            "vcodec": it.get("vcodec"),
            "duration": it.get("duration"),
            "media_state": it.get("media_state"),
            "media_msg": it.get("media_msg"),
            "status": it["status"],
            "needs_fix": it["needs_fix"],
            "issues": [i["code"] for i in it["issues"]],
            "poster": None if m.get("ambiguous") else m.get("poster"),
            "local_poster": any(FOLDER_ART.match(n) and n.lower().startswith(("poster", "folder", "cover"))
                                for n in it["folder_files"]),
            "tmdb_id": m.get("id"),
            "vote": m.get("vote"),
            "ambiguous": m.get("ambiguous"),
            "imdb_id": (m.get("imdb_id") if not m.get("ambiguous") else None) or p.get("imdb"),
            "imdb": (it.get("ratings") or {}).get("imdb"),
            "imdb_votes": (it.get("ratings") or {}).get("imdb_votes"),
            "rt": (it.get("ratings") or {}).get("rt"),
            "metascore": (it.get("ratings") or {}).get("metascore"),
            "suggestion": it.get("suggestion"),
        }

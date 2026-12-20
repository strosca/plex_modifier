"""Umbenennungsliste (rename.json): aus dem Verlauf exportieren, importieren und alte Namen wiedererkennen.

Die Liste enthält nur Namen (alter Datei-/Ordnername, neuer Titel), keine Pfade. Gedacht ist sie für
jemanden, der dieselben Filme noch unter den alten Namen hat. Größe und Endung spielen keine Rolle,
damit auch neu kodierte Filme erkannt werden.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from pathlib import Path
from typing import Optional

from . import naming as N

FORMAT = "plex-modifier-renames"   # absichtlich gleich: Listen sind mit dem Plex Modifier austauschbar
MAX_ENTRIES = 50_000
SAME_FILE_SECONDS = 5      # neu kodiert bleibt die Laufzeit praktisch gleich
OTHER_FILE_SECONDS = 120   # ab hier ist es vermutlich ein anderer Film oder Schnitt

# "Titel (Jahr) {tmdb=1} {edition-X}" – Rückfalllösung für Einträge ohne gespeicherten Titel
CLEAN_RE = re.compile(r"^(?P<title>.+?) \((?P<year>\d{4})\)(?P<tags>(?: \{[^}]*\})*)$")
SIDECAR_EXT = set(N.SUB_EXT) | set(N.IMAGE_EXT) | {".nfo", ".txt"}
GENERIC_RE = re.compile(
    r"(?:vts|video|movie|film|hauptfilm|clip|rec|record|recording|track|title|titel|dsc|img|mov|vid|untitled|"
    r"unbenannt|unknown|unbekannt|new|neu|neuer|folder|ordner|bdmv|stream|main|output|file|datei|download|"
    r"dvd|disc|disk|cd|ts|teil|part|pt|rip|test|[a-z]?\d{1,3}|\d{5,})")


class RenameListError(Exception):
    pass


def name_key(stem: str) -> str:
    """Vergleichsschlüssel: HandBrake & Co. ändern gern Unterstriche, Punkte oder Großschreibung."""
    t = unicodedata.normalize("NFC", stem or "").translate(N.UMLAUT_TO_ASCII)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c)).casefold()
    return re.sub(r"[\W_]+", " ", t).strip()


def is_generic(key: str) -> bool:
    """"title_t00", "VTS_01_1", "film 2" – solche Namen hat jeder, sie beweisen allein nichts."""
    return len(key) < 3 or all(GENERIC_RE.fullmatch(w) for w in key.split())


def parse_clean(folder: str) -> Optional[dict]:
    m = CLEAN_RE.match(folder)
    if not m:
        return None
    tags = {k.lower(): v.strip() for k, v in N.TAG_RE.findall(m.group("tags"))}
    tmdb = tags.get("tmdb", "")
    return {"title": m.group("title"), "year": int(m.group("year")), "edition": tags.get("edition") or None,
            "tmdb_id": int(tmdb) if tmdb.isdigit() else None}


# ---------------------------------------------------------------------- Export
def from_journal(journal: list) -> dict[str, dict]:
    """Verlauf nachspielen: heutiges Ziel (Filmordner bzw. Datei ohne Endung) -> ursprüngliche Namen.

    Mehrfach umbenannte Filme zählen einmal (erster alter Name -> letzter neuer Name),
    Rückgängiggemachtes zählt nicht.
    """
    films: dict[str, dict] = {}
    by_file: dict[str, str] = {}   # heutiger Dateipfad -> Schlüssel in films
    for batch in journal:
        if batch.get("undone"):
            continue
        for op in batch.get("ops") or []:
            if op.get("op") != "move":
                continue
            src, dst = os.path.normpath(str(op.get("src") or "")), os.path.normpath(str(op.get("dst") or ""))
            ext = N.split_ext(os.path.basename(dst))[1]
            if ext in SIDECAR_EXT:
                continue
            info = op.get("film") or {}
            if ext not in N.VIDEO_EXT:  # Ordner verschoben
                f = films.pop(src, None) or {"folder": os.path.basename(src), "files": {}, "info": None}
                f["files"] = {os.path.join(dst, os.path.basename(p)): o for p, o in f["files"].items()}
                f["info"] = info or None
                films[dst] = f
                by_file.update({p: dst for p in f["files"]})
                continue
            key = os.path.normpath(info.get("key") or os.path.dirname(dst))
            old_key = by_file.pop(src, None)
            old = films.get(old_key) if old_key else None
            orig = (old["files"].pop(src, None) if old else None) or os.path.basename(src)
            new = films.setdefault(key, {"folder": None, "files": {}, "info": None})
            if old and old is not new:
                new["folder"] = new["folder"] or old["folder"]
                if not old["files"]:
                    films.pop(old_key)
            new["files"][dst] = orig
            new["info"] = info or None
            by_file[dst] = key
    return films


def build_export(journal: list, items: list, sure_match) -> dict:
    """rename.json erzeugen. items/sure_match liefern TMDB-ID und Laufzeit, soweit bekannt."""
    by_dir = {os.path.normpath(i["dir_abs"]) if i.get("owns_folder") else os.path.join(os.path.normpath(i["dir_abs"]), N.split_ext(i["primary"])[0]): i
              for i in items}
    entries = []
    for path, film in from_journal(journal).items():
        info = film["info"]
        clean = {k: info.get(k) for k in ("title", "year", "edition", "tmdb_id")} if info \
            else parse_clean(os.path.basename(path))
        if not clean:
            continue
        new_folder = os.path.basename(path)
        files = []
        for cur, orig in film["files"].items():
            stem = N.split_ext(orig)[0]
            if stem != N.split_ext(os.path.basename(cur))[0] and stem not in files:
                files.append(stem)
        folder = film["folder"] if film["folder"] != new_folder else None
        if not files and not folder:
            continue
        it = by_dir.get(path)
        seconds = None
        if it:
            m = sure_match(it)
            if not clean["tmdb_id"] and m and m.get("id") and abs((m.get("year") or 0) - clean["year"]) <= 1:
                clean["tmdb_id"] = m["id"]
            if it.get("duration") and len(it["files"]) == 1:
                seconds = round(it["duration"])
        entries.append({"old_files": files, "old_folder": folder, **clean, "seconds": seconds})
    entries.sort(key=lambda e: (e["title"].lower(), e["year"]))
    return {"format": FORMAT, "version": 1, "created": time.strftime("%Y-%m-%d"), "entries": entries}


# ---------------------------------------------------------------------- Import
def _text(v, limit: int = 300) -> Optional[str]:
    return v.strip()[:limit] or None if isinstance(v, str) else None


def _posint(v) -> Optional[int]:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else None


def clean_entry(e) -> Optional[dict]:
    """Eintrag aus einer fremden Datei prüfen; None = unbrauchbar."""
    if not isinstance(e, dict):
        return None
    title = N.sanitize_title(_text(e.get("title")) or "")
    year = _posint(e.get("year"))
    files = e.get("old_files") if isinstance(e.get("old_files"), list) else []
    files = [t for t in (_text(f) for f in files[:50]) if t]
    folder = _text(e.get("old_folder"))
    if not title or not year or not 1880 <= year <= N.max_year() or not (files or folder):
        return None
    return {"old_files": files, "old_folder": folder, "title": title, "year": year,
            "edition": _text(e.get("edition"), 100), "tmdb_id": _posint(e.get("tmdb_id")),
            "seconds": _posint(e.get("seconds"))}


class RenameList:
    """Die importierte Liste. Es gibt immer höchstens eine, ein neuer Import ersetzt sie."""

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "rename-import.json"
        self.lock = threading.Lock()
        self.meta: Optional[dict] = None
        self._files: dict[str, list] = {}
        self._folders: dict[str, list] = {}
        try:
            self._use(json.loads(self.path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError):
            pass

    @property
    def active(self) -> bool:
        return self.meta is not None

    def _use(self, data: dict) -> None:
        files: dict[str, list] = {}
        folders: dict[str, list] = {}
        for e in data["entries"]:
            for k in {name_key(f) for f in e["old_files"]}:
                files.setdefault(k, []).append(e)
            if e["old_folder"]:
                folders.setdefault(name_key(e["old_folder"]), []).append(e)
        self._files, self._folders = files, folders
        self.meta = {"name": data["name"], "imported": data["imported"], "entries": len(data["entries"])}

    def load(self, data, name: str) -> int:
        """Importieren. Rückgabe: Anzahl unbrauchbarer Einträge."""
        if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("entries"), list):
            raise RenameListError("Das ist keine rename.json aus dem Plex oder Kodi Modifier.")
        if data.get("version") != 1:
            raise RenameListError("Die Datei stammt aus einer neueren Version – bitte den Kodi Modifier aktualisieren.")
        if len(data["entries"]) > MAX_ENTRIES:
            raise RenameListError("Die Liste ist zu groß.")
        entries = [c for c in map(clean_entry, data["entries"]) if c]
        if not entries:
            raise RenameListError("Die Liste enthält keine brauchbaren Einträge.")
        out = {"name": _text(name, 120) or "rename.json", "imported": time.time(), "entries": entries}
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            self._use(out)
        return len(data["entries"]) - len(entries)

    def clear(self) -> None:
        with self.lock:
            self.path.unlink(missing_ok=True)
            self.meta, self._files, self._folders = None, {}, {}

    def lookup(self, it: dict) -> Optional[dict]:
        """Eintrag zum heutigen Datei- oder Ordnernamen. None, wenn unbekannt oder nicht eindeutig."""
        if not self.active:
            return None
        tries = [("Dateiname", self._files, N.split_ext(it["primary"])[0])]
        if it.get("owns_folder"):
            tries.append(("Ordnername", self._folders, it["folder_name"]))
        for via, index, old in tries:
            key = name_key(old)
            found = index.get(key)
            if not found:
                continue
            dur = it.get("duration")

            def gap(e):
                return abs(dur - e["seconds"]) if dur and e["seconds"] else None

            same = [e for e in found if gap(e) is not None and gap(e) <= SAME_FILE_SECONDS]
            # Allerweltsnamen oder mehrere Filme mit demselben alten Namen: nur die Laufzeit entscheidet
            pool = same or ([] if is_generic(key) else found)
            if len({(e["title"], e["year"], e["edition"]) for e in pool}) != 1:
                continue
            e = pool[0]
            g = gap(e)
            return dict(e, via=via, old=old,
                        runtime=None if g is None else "same" if g <= SAME_FILE_SECONDS
                        else "other" if g > OTHER_FILE_SECONDS else None)
        return None

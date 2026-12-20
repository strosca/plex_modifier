"""Filmordner auf einer oder mehreren Platten: Zustand, Auswahl und Prüfung."""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Optional

from . import system
from .config import MOVIE_DIR_RE, NON_MOVIE_DIR_RE

HIDDEN = {"$recycle.bin", "system volume information", "lost+found", "recovery", "config.msi"}


# "Filme", "Kinderfilme", "Movies 4K" – aber nicht ein Film, der zufällig mit "Film" anfängt
FILMS_RE = re.compile(r"(?:meine?[ _-])?(?:spiel|kino|kinder)?(?:filme?|movies?|kino|cinema)"
                      r"(?:[ _-](?:hd|uhd|4k|neu|alt|\d+))?", re.I)


class FolderError(Exception):
    pass


def _subdirs(p: Path) -> list[Path]:
    out = []
    with os.scandir(p) as it:
        for e in it:
            try:
                if e.is_dir() and not e.name.startswith(".") and e.name.lower() not in HIDDEN:
                    out.append(Path(e.path))
            except OSError:
                continue
    return sorted(out, key=lambda d: d.name.lower())


class Seen:
    """Merkt sich die Filmzahl je Ordner, um eine abgezogene Platte von einem leeren Ordner zu unterscheiden."""

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "folders.json"
        try:
            self.counts = {str(k): int(v) for k, v in json.loads(self.path.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, AttributeError, TypeError):
            self.counts = {}

    def update(self, counts: dict[str, int]) -> None:
        new = {**self.counts, **{k: v for k, v in counts.items() if v}}
        if new != self.counts:
            self.counts = new
            try:
                self.path.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass


def status(config, items: list, seen: Seen) -> list[dict]:
    """Je Filmordner: state "ok" | "missing" (nicht da) | "empty" (da, aber leer: Platte nicht eingehängt?)"""
    count: dict[str, int] = {}
    for it in items:
        count[it["library"]] = count.get(it["library"], 0) + 1
    out = []
    for p in config.configured_roots():
        key, d = str(p), {"path": str(p), "movies": count.get(str(p), 0), "before": seen.counts.get(str(p), 0)}
        try:
            names = [n for n in os.listdir(p) if not n.startswith(".")]
            d["state"] = "empty" if not names and d["before"] else "ok"
            use = shutil.disk_usage(p)
            d.update(free=use.free, total=use.total, writable=os.access(p, os.W_OK))
        except OSError:
            d["state"] = "missing"
        d["key"] = key
        out.append(d)
    return out


def browse(path: str) -> dict:
    """Unterordner für die Ordnerauswahl; ohne Pfad die Laufwerke."""
    path = system.normalize_path(path)
    if not path:
        return {"path": "", "parent": None, "dirs": [{"name": d, "path": d} for d in system.drives()]}
    p = Path(path)
    try:
        dirs = [{"name": d.name, "path": str(d)} for d in _subdirs(p)]
    except OSError as exc:
        raise FolderError(f"„{path}“ lässt sich nicht öffnen ({exc.strerror or exc})") from exc
    return {"path": str(p), "parent": "" if p.parent == p else str(p.parent), "dirs": dirs}


def check_new(path: str, existing: list[str]) -> dict:
    """Ordner vor dem Hinzufügen prüfen. Enthält er selbst einen Filmordner ("E:\\" mit "Filme"), wird der genommen."""
    path = system.normalize_path(path)
    p = Path(path) if path else None
    if not p or not p.is_dir():
        raise FolderError(f"Den Ordner „{path or '?'}“ gibt es nicht.")
    note = None
    use = [p]
    try:
        subs = _subdirs(p)
    except OSError as exc:
        raise FolderError(f"„{path}“ lässt sich nicht lesen ({exc.strerror or exc})") from exc
    if not MOVIE_DIR_RE.search(p.name):
        films = [d for d in subs if FILMS_RE.fullmatch(d.name)]
        if films:
            use = films
            note = f"In „{p}“ liegt schon ein Filmordner, der Rest bleibt unberührt."
    if use == [p]:
        if p.parent == p and not system.WINDOWS:
            raise FolderError("Das ganze System geht nicht. Bitte den Ordner mit den Filmen wählen.")
        if _other_drive_inside(p, subs):
            raise FolderError(f"In „{p}“ sind mehrere Platten eingehängt. Bitte pro Platte den Filmordner einzeln hinzufügen.")
        other = [d.name for d in subs if NON_MOVIE_DIR_RE.search(d.name)]
        if other:
            note = f"Achtung: Hier liegt auch „{other[0]}“. Wähle besser nur den Ordner mit den Filmen."
    for u in use:
        clash = overlapping([*existing, str(u)])
        if clash:
            raise FolderError(clash)
    return {"paths": [str(u) for u in use], "note": note}


def _other_drive_inside(p: Path, subs: list[Path]) -> bool:
    try:
        dev = p.stat().st_dev
        return any(d.stat().st_dev != dev for d in subs)
    except OSError:
        return False


def overlapping(paths: list[str]) -> Optional[str]:
    """Ineinander liegende Ordner würden Filme doppelt zählen."""
    norm = [(p, os.path.normcase(os.path.realpath(p))) for p in paths]
    for i, (a, na) in enumerate(norm):
        for b, nb in norm[i + 1:]:
            if na == nb:
                return f"„{b}“ ist schon dabei."
            if nb.startswith(na.rstrip(os.sep) + os.sep) or na.startswith(nb.rstrip(os.sep) + os.sep):
                return f"„{a}“ und „{b}“ liegen ineinander. Bitte nur einen davon nehmen."
    return None

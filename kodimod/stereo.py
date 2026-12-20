"""3D-Filme erkennen und so kennzeichnen, dass Kodi sie als 3D abspielt.

Kodi liest die Bildanordnung aus den Videodaten oder aus dem Dateinamen. Dort braucht es beides, getrennt durch
Leerzeichen, Punkt, Binde- oder Unterstrich: "3D" und (H)SBS bzw. (H)TAB, z.B. "Avatar (2009) - 3D HSBS.mkv".

Kennzeichnungen ("Label") im Programm: "3D HSBS", "3D SBS", "3D HTAB", "3D TAB", "3D MVC" oder nur "3D",
wenn die Anordnung unbekannt ist. None heißt 2D.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Optional

LABELS = {
    "3D HSBS": "nebeneinander, halbe Breite",
    "3D SBS": "nebeneinander, volle Breite",
    "3D HTAB": "übereinander, halbe Höhe",
    "3D TAB": "übereinander, volle Höhe",
    "3D MVC": "Blu-ray 3D, zweites Bild in eigener Spur",
    "3D": "Anordnung unbekannt",
}
TAG = r"3D(?:[-. _](?:H?SBS|H?TAB|MVC))?"

# So sucht Kodi selbst (Voreinstellung in advancedsettings.xml)
KODI_3D = re.compile(r"[-. _]3d[-. _]", re.I)
KODI_SBS = re.compile(r"[-. _]h?sbs[-. _]", re.I)
KODI_TAB = re.compile(r"[-. _]h?tab[-. _]", re.I)

YEAR_RE = re.compile(r"(?<!\d)(?:1[89]|20)\d{2}(?!\d)")
THREE_D = re.compile(r"(?<![A-Za-z0-9])3d(?![A-Za-z0-9])", re.I)
TITLE_3D = re.compile(r"(?<![A-Za-z0-9])3-?d(?![A-Za-z0-9])", re.I)
CLEAN_TAG = re.compile(r"(?:\s-\s|[-. _]+)3D(?:[-. _](H?SBS|H?TAB|MVC))?(?=$|[-. _])", re.I)

_S = r"[-. _]?"
_SIDE = rf"(?:sbs|side{_S}by{_S}side)"
_OVER = rf"(?:tab|ou|tb|over{_S}under|top{_S}(?:and{_S})?bottom)"


def _rx(body: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9])(?:3d{_S})?(?:{body})(?![A-Za-z0-9])", re.I)


# (Label, Muster, auch ohne "3D" im Namen eindeutig?)
KINDS = [
    ("3D HSBS", _rx(rf"(?:h{_S}|half{_S}){_SIDE}"), True),
    ("3D HTAB", _rx(rf"half{_S}{_OVER}|htab"), True),
    ("3D SBS", _rx(rf"(?:fsbs|full{_S}{_SIDE})"), True),
    ("3D TAB", _rx(rf"(?:ftab|full{_S}{_OVER})"), True),
    ("3D HTAB", _rx(rf"h[-._]?{_OVER}"), False),
    ("3D TAB", _rx(rf"f[-._]?{_OVER}"), False),
    ("3D SBS", _rx(_SIDE), False),
    ("3D TAB", _rx(_OVER), False),
    ("3D MVC", _rx("mvc"), False),
]


def family(label: Optional[str]) -> Optional[str]:
    """"SBS", "TAB", "MVC", "3D" oder None"""
    return None if not label else next((f for f in ("SBS", "TAB", "MVC") if label.endswith(f)), "3D")


def split(stem: str) -> dict:
    """3D-Angaben aus einem Namen lösen: {label, maybe, rest, title3d}

    maybe:   "3D" steht vor dem Jahr, gehört also vielleicht zum Titel ("Step Up 3D (2010)") und bleibt in rest
    title3d: "3D" wurde aus dem Titelteil entfernt, der Titel könnte es aber enthalten
    """
    s = re.sub(r"(?i)(?<![a-z0-9])(blu-?ray|bd)3d(?![a-z0-9])", r"\1 3D" if " " in stem else r"\1.3D", stem)
    gap = " " if " " in s.strip() else "."
    out = {"label": None, "maybe": False, "rest": stem, "title3d": False}
    has_3d = bool(re.search(r"(?i)(?<![a-z0-9])3d", s))
    hit = None
    for label, rx, strong in KINDS:
        hit = next((m for m in rx.finditer(s) if m.start() > 0), None) if strong or has_3d else None
        if hit:
            out["label"] = label
            break
    if hit:
        s = s[:hit.start()] + gap + "\0" + gap + s[hit.end():]
    year = next((m for m in YEAR_RE.finditer(s) if m.start() > 0), None)

    def drop(m):
        if m.start() == 0:
            return m.group(0)
        # hinter dem Jahr oder als eigener Zusatz am Ende ("2009 - Avatar - 3D")
        after_year = (year and m.start() > year.start()) or (
            s[:m.start()].endswith(" - ") and re.match(r"\s*(?:$|[\[{(])", s[m.end():]))
        beside = re.match(r"[-. _()\[\]]*\0", s[m.end():]) or re.search(r"\0[-. _()\[\]]*$", s[:m.start()])
        if after_year or beside:
            out["label"] = out["label"] or "3D"
            return ""
        if out["label"]:
            out["title3d"] = True
            return ""
        out["maybe"] = True
        return m.group(0)
    s = THREE_D.sub(drop, s)
    if out["label"]:
        s = s.replace("\0", "")
        s = re.sub(r"\(\s*\)|\[[\s._-]*\]", "", s)
        s = re.sub(r"([._ ])[._ ]+", r"\1", s)
        out["rest"] = re.sub(r"[-. _]+$", "", s)
    return out


def in_name(stem: str) -> Optional[str]:
    """Was der Dateiname für Kodi und für uns aussagt: "SBS", "TAB", "MVC", "3D" oder None."""
    name = stem + ".x"
    if KODI_3D.search(name):
        if KODI_SBS.search(name):
            return "SBS"
        if KODI_TAB.search(name):
            return "TAB"
    got = strip_tag(stem)
    return family(got[1]) if got else None


def strip_tag(stem: str) -> Optional[tuple[str, str]]:
    """"Avatar (2009).3D.HSBS" -> ("Avatar (2009)", "3D HSBS"); None ohne saubere Kennzeichnung hinter dem Jahr."""
    year = YEAR_RE.search(stem)
    tags = [m for m in CLEAN_TAG.finditer(stem) if year and m.start() >= year.end()]
    # Nur "3D" ohne Anordnung zählt als eigener Zusatz (" - 3D") oder direkt hinter dem Jahr, sonst gehört es zum Titel
    m = next((t for t in tags if t.group(1)), None) or next(
        (t for t in reversed(tags) if t.group(0).startswith(" - ") or re.search(r"\d[)\]]?$", stem[:t.start()])
         or TITLE_3D.search(stem[year.end():t.start()])), None)
    if not m:
        return None
    return stem[:m.start()] + stem[m.end():], f"3D {(m.group(1) or '').upper()}".strip()


def understood(stem: str, label: Optional[str]) -> bool:
    """Reicht der Dateiname, damit die 3D-Angabe ankommt?"""
    want, have = family(label), in_name(stem)
    if want in (None, "3D", "MVC"):
        return want is None or have is not None
    return want == have


# ---------------------------------------------------------------------- Videodaten
def _full_side(w: int, h: int) -> bool:
    return bool(h) and w / h >= 2.9


def _full_over(w: int, h: int) -> bool:
    return h >= 1000 and w / h < 1.3


def from_probe(stream: dict) -> Optional[dict]:
    """{label, embedded} aus ffprobe-Daten. embedded: steht in der Datei, Kodi sieht es ohne Hilfe des Namens."""
    w, h = stream.get("width") or 0, stream.get("height") or 0
    kind = ""
    for sd in stream.get("side_data_list") or []:
        if str(sd.get("side_data_type", "")).lower().startswith("stereo"):
            kind = str(sd.get("type") or "").lower()
    tags = {str(k).lower(): str(v).lower() for k, v in (stream.get("tags") or {}).items()}
    mode = tags.get("stereo_mode", "")
    if "side by side" in kind or mode in ("left_right", "right_left"):
        return {"label": "3D SBS" if _full_side(w, h) else "3D HSBS", "embedded": True}
    if "top and bottom" in kind or mode in ("top_bottom", "bottom_top"):
        return {"label": "3D TAB" if _full_over(w, h) else "3D HTAB", "embedded": True}
    if mode.startswith("block_") or stream.get("profile") in ("Stereo High", "Multiview High"):
        return {"label": "3D MVC", "embedded": True}
    # Zwei volle Bilder in einem: solche Maße hat kein 2D-Film
    if w == 3840 and 700 <= h <= 1200:
        return {"label": "3D SBS", "embedded": False}
    if w == 1920 and 1560 <= h <= 2160:
        return {"label": "3D TAB", "embedded": False}
    return None


def canon(text: str) -> Optional[str]:
    """"3d.hsbs" -> "3D HSBS" """
    t = re.sub(r"[-. _]+", " ", text or "").strip().upper()
    return t if t in LABELS else None


def one_view(w: Optional[int], h: Optional[int], label: Optional[str]) -> tuple[int, int, Optional[bool]]:
    """Größe eines einzelnen Bildes und ob es die volle Auflösung hat (None: 2D)."""
    w, h = w or 0, h or 0
    guess = label or (from_probe({"width": w, "height": h}) or {}).get("label")
    fam = family(guess)
    if fam is None:
        return w, h, None
    if fam in ("SBS", "3D") and _full_side(w, h):
        return w // 2, h, True
    if fam in ("TAB", "3D") and _full_over(w, h):
        return w, h // 2, True
    return w, h, fam == "MVC"


# ---------------------------------------------------------------------- Festlegungen von Hand
class Choices:
    """Unter „Anpassen“ gewählte 3D-Angaben. Hängen an der Datei selbst und überleben Umbenennungen."""

    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "stereo.json"
        self.lock = threading.Lock()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.values = {str(k): v for k, v in data.items() if v == "none" or v in LABELS}
        except (OSError, ValueError, AttributeError):
            self.values = {}

    def set(self, keys: list, value: str) -> None:
        with self.lock:
            self.values.update({k: value for k in keys if k})
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.values), encoding="utf-8")
            os.replace(tmp, self.path)

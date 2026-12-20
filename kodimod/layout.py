"""Ablageformat: aus einer Vorlage wie "{titel} ({jahr})/{titel} ({jahr})" Pfade bauen und prüfen.

Die Vorlage ist ein Pfad unterhalb der Bibliothek, ohne Dateiendung. "/" trennt Ordner.
    {titel} {original} {jahr} {edition} {3d} {id} {aufloesung} {buchstabe} {jahrzehnt}
Was in < > steht, fällt weg, wenn der Platzhalter darin leer ist: "< - {edition}>".

Enthält der letzte Ordner den Titel, bekommt jeder Film seinen eigenen Ordner ("own_folder").
Sonst liegen die Dateien nebeneinander, direkt in der Bibliothek oder in Sammelordnern wie "A", "B".

Die 3D-Angabe darf nie verloren gehen: Fehlt {3d} in der Vorlage, hängt sie trotzdem hinten am Namen.
"""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Optional

from . import naming as N
from . import stereo as S

_NAME = "{titel} ({jahr})< - {edition}>< - {3d}>< {id}>"
STANDARD = f"{_NAME}/{_NAME}"
PRESETS = {
    "standard": ("Ein Ordner pro Film", "Von Kodi empfohlen. Poster und NFO liegen beim Film.", STANDARD),
    "letter": ("Nach Anfangsbuchstabe", "Wie oben, zusätzlich in A, B, C … sortiert. Der, Die, Das und The zählen nicht.",
               "{buchstabe}/" + STANDARD),
    "decade": ("Nach Jahrzehnt", "Wie oben, zusätzlich in 1990er, 2000er … sortiert.", "{jahrzehnt}/" + STANDARD),
    "flat": ("Alle Filme in einem Ordner", "Keine Unterordner. Für große Sammlungen rät Kodi davon ab.", _NAME),
}

FIELDS = {
    "titel": "Titel", "original": "Originaltitel", "jahr": "Erscheinungsjahr", "edition": "Edition, z.B. Extended",
    "3d": "3D-Angabe für Kodi, z.B. 3D HSBS", "id": "TMDB- oder IMDb-ID, siehe Einstellung „ID im Namen“", "aufloesung": "Auflösung, z.B. 1080p",
    "buchstabe": "Anfangsbuchstabe", "jahrzehnt": "Jahrzehnt, z.B. 1990er",
}
ALIASES = {"auflösung": "aufloesung", "title": "titel", "year": "jahr", "originaltitel": "original"}
OPTIONAL = {"edition", "id", "aufloesung", "3d"}   # hat nicht jeder Film
FREE_TEXT = {"titel", "original", "edition"}
PATTERNS = {
    "titel": r"[^/]+?", "original": r"[^/]+?", "edition": r"(?!3D\b)[^/]+?", "3d": S.TAG, "jahr": r"(?:18|19|20)\d\d",
    "id": r"[\[{](?:tmdb|imdb|tvdb)(?:id)?[=-][^\]}/]+[\]}]", "aufloesung": r"(?:\d{3,4}p|SD)",
    "buchstabe": r"(?:[A-Z]|0-9)", "jahrzehnt": r"\d{3}0er",
}
SORT_DIR_RE = re.compile(r"[A-Za-z]|0-9|#|\d{4}|\d{3}0er")   # Sammelordner eines anderen Formats
ARTICLE_RE = re.compile(r"^(?:the|der|die|das|a|an|ein|eine|le|la|les|el)\s+(?=\S)", re.I)
PART_RE = re.compile(r"\s+-\s+(?:cd|disc|disk|dvd|part|pt)(\d{1,2})$", re.I)
TOKEN_RE = re.compile(r"\{([^{}<>/]*)\}|<([^<>/]*)>|([^{}<>/]+)")


class LayoutError(Exception):
    pass


def letter(title: str) -> str:
    t = ARTICLE_RE.sub("", (title or "").strip())
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c))
    c = next((c for c in t if c.isalnum()), "0").upper()
    return c if "A" <= c <= "Z" else "0-9"


JUNK_RE = re.compile(r"(?<![\w-])(?:(?:2160|1080|720|576|480)[pi]|[xh]\.?26[45]|hevc|xvid|divx|blu-?ray|bdrip|brrip|dvdrip|"
                     r"webrip|web-?dl|hdtv|dts|e?ac3|aac)(?![\w])", re.I)
EDITION_JUNK_RE = re.compile(r"(?<!\w)(?:german|ger|deutsch|dl|uhd|4k|hdr|dubbed|subbed|internal|proper|repack)(?!\w)", re.I)


def has_junk(text: str, edition: bool = False) -> bool:
    """Eindeutige Release-Tags. Wörter wie "Web" oder "German" gibt es auch in echten Titeln."""
    return bool(JUNK_RE.search(text) or (edition and EDITION_JUNK_RE.search(text)))


def _parse(seg: str, inner: bool = False) -> list:
    """Segment -> [("lit", text) | ("ph", name) | ("opt", [...])]"""
    out, pos = [], 0
    while pos < len(seg):
        m = TOKEN_RE.match(seg, pos)
        if not m or (inner and m.group(2) is not None):
            raise LayoutError("Klammern { } und < > müssen paarweise stehen und dürfen nicht verschachtelt sein.")
        pos = m.end()
        if m.group(1) is not None:
            name = ALIASES.get(m.group(1).strip().lower(), m.group(1).strip().lower())
            if name not in FIELDS:
                raise LayoutError(f"Den Platzhalter {{{m.group(1)}}} gibt es nicht.")
            if name in OPTIONAL and not inner:
                raise LayoutError(f"{{{name}}} hat nicht jeder Film. Bitte samt Trennzeichen in < > setzen, "
                                  f"z.B. < - {{{name}}}>.")
            out.append(("ph", name))
        elif m.group(2) is not None:
            sub = _parse(m.group(2), True)
            if not any(k == "ph" for k, _ in sub):
                raise LayoutError("In < > muss ein Platzhalter stehen.")
            out.append(("opt", sub))
        else:
            if re.search(r'[:"|?*\\\x00-\x1f]', m.group(3)):
                raise LayoutError('Diese Zeichen sind in Namen nicht erlaubt: : " | ? * \\')
            out.append(("lit", m.group(3)))
    return out


def _grp(name: str) -> str:
    return "d3" if name == "3d" else name   # Gruppennamen dürfen nicht mit einer Ziffer beginnen


def _flat(tokens: list) -> list:
    return [t for k, v in tokens for t in (_flat(v) if k == "opt" else [(k, v)])]


def _names(tokens: list) -> set:
    return {v for k, v in _flat(tokens) if k == "ph"}


class Layout:
    def __init__(self, fmt: str) -> None:
        self.format = "/".join(p.strip() for p in (fmt or "").strip().strip("/").split("/"))
        if not self.format:
            raise LayoutError("Das Format ist leer.")
        segs = self.format.split("/")
        if "" in segs:
            raise LayoutError("Zwischen zwei / muss ein Ordnername stehen.")
        if len(segs) > 5:
            raise LayoutError("Höchstens vier Ordnerebenen.")
        parsed = [_parse(s) for s in segs]
        self.file = parsed[-1]
        if not {"titel", "original"} & _names(self.file) or "jahr" not in _names(self.file):
            raise LayoutError("Im Dateinamen müssen {titel} oder {original} und {jahr} stehen, sonst findet Kodi den Film nicht.")
        dirs = parsed[:-1]
        with_title = [i for i, d in enumerate(dirs) if {"titel", "original"} & _names(d)]
        if with_title and with_title != [len(dirs) - 1]:
            raise LayoutError("Der Ordner mit dem Titel muss direkt über der Datei liegen.")
        self.own_folder = bool(with_title)
        self.folder = dirs[-1] if with_title else None
        self.cats = dirs[:-1] if with_title else dirs
        if self.folder and "jahr" not in _names(self.folder):
            raise LayoutError("Im Filmordner muss auch {jahr} stehen, sonst landen gleichnamige Filme im selben Ordner.")
        for raw, toks in zip(segs, parsed):
            self._check_segment(raw, toks, toks in self.cats)
        # Vorlage ohne {3d}: Angabe selbst anhängen, an die Datei für Kodi, an den Ordner gegen Verwechslung mit 2D
        self.auto_file = "3d" not in _names(self.file)
        self.auto_folder = self.own_folder and "3d" not in _names(self.folder)
        self._check_3d_visible()
        self.names = set().union(*map(_names, parsed))
        self.has_id = any("id" in _names(p) for p in parsed)

    def _check_3d_visible(self) -> None:
        if self.auto_file:
            return
        base = {"titel": "X", "original": "X", "jahr": "2000", "buchstabe": "X", "jahrzehnt": "2000er", "3d": "3D HSBS"}
        for n in range(8):
            v = {**base, **{k: x for i, (k, x) in enumerate((("edition", "E"), ("id", "{tmdb=1}"), ("aufloesung", "SD")))
                            if n >> i & 1}}
            if S.in_name(self._render(self.file, v).strip()) != "SBS":
                raise LayoutError("{3d} muss zwischen Leerzeichen, Punkt, Binde- oder Unterstrich stehen, "
                                  "z.B. < - {3d}>. In Klammern erkennt Kodi es nicht.")

    @staticmethod
    def _check_segment(raw: str, toks: list, is_cat: bool) -> None:
        if all(k == "opt" for k, _ in toks):
            raise LayoutError(f"„{raw}“ wäre bei manchen Filmen leer.")
        if raw.startswith("."):
            raise LayoutError("Namen dürfen nicht mit einem Punkt beginnen, solche Ordner sind versteckt.")
        if is_cat and all(k == "lit" for k, _ in toks):
            from .config import NON_MOVIE_DIR_RE
            if raw.lower() in N.EXTRAS_DIRS or NON_MOVIE_DIR_RE.search(raw):
                raise LayoutError(f"Ein Ordner „{raw}“ wird beim Scannen übersprungen, bitte anders nennen.")
        # "Star Wars - Episode IV": ohne klare Grenze wäre nicht erkennbar, was Titel und was Edition ist
        prev, clear = None, True
        for kind, val in _flat(toks):
            if kind == "lit":
                clear = clear or bool(re.search(r"[\[\](){}]", val))
            elif val in FREE_TEXT:
                if prev and not clear:
                    raise LayoutError(f"Zwischen {{{prev}}} und {{{val}}} braucht es eine klare Grenze, "
                                      f"z.B. das Jahr oder Klammern: [{{{val}}}].")
                prev, clear = val, False
            elif val in ("jahr", "id", "aufloesung"):
                clear = True

    # ------------------------------------------------------------------ Bauen
    def _derive(self, values: dict) -> dict:
        v = {k: str(x) if x else "" for k, x in values.items()}
        v["original"] = v.get("original") or v.get("titel", "")
        # nach dem Titel sortieren, der auch im Namen steht – nur der lässt sich später nachprüfen
        base = v.get("titel") if "titel" in self.names and v.get("titel") else v["original"]
        v["buchstabe"] = letter(base)
        v["jahrzehnt"] = f"{v['jahr'][:3]}0er" if v.get("jahr") else ""
        return v

    def _render(self, toks: list, v: dict) -> str:
        out = []
        for kind, val in toks:
            if kind == "lit":
                out.append(val)
            elif kind == "ph":
                out.append(v.get(val, ""))
            elif all(v.get(n) for n in _names(val)):
                out.append(self._render(val, v))
        return re.sub(r"\s+", " ", "".join(out))

    def render(self, *, titel: str, jahr: int, original: Optional[str] = None, edition: Optional[str] = None,
               id: Optional[str] = None, aufloesung: Optional[str] = None, stereo: Optional[str] = None,
               folder_stereo: Optional[str] = "") -> tuple[str, str]:
        """-> (Ordner relativ zur Bibliothek oder "", Dateiname ohne Endung)

        folder_stereo: 3D-Angabe für den Ordner, falls anders als bei der Datei (2D und 3D im selben Ordner)
        """
        ed = N.sanitize_title(edition or "").replace("{", "").replace("}", "")
        v = self._derive({"titel": N.sanitize_title(titel), "original": N.sanitize_title(original or ""), "jahr": jahr,
                          "edition": ed, "id": id, "aufloesung": aufloesung, "3d": stereo})
        fv = v if folder_stereo == "" else {**v, "3d": folder_stereo or ""}
        dirs = [self._render(c, v).strip() for c in self.cats]
        if self.folder:
            dirs.append(self._render(self.folder, fv).strip() + (f" - {fv['3d']}" if self.auto_folder and fv["3d"] else ""))
        return "/".join(d.rstrip(". ") for d in dirs), self._render(self.file, v).strip().rstrip(". ") + \
            (f" - {v['3d']}" if self.auto_file and v["3d"] else "")

    # ------------------------------------------------------------------ Erkennen
    def _regex(self, toks: list, known: dict, seen: set) -> str:
        out = []
        for kind, val in toks:
            if kind == "lit":
                out.append(re.escape(val))
            elif kind == "opt":
                names = _names(val)
                if names <= set(known):
                    out.append(self._regex(val, known, seen) if all(known[n] for n in names) else "")
                elif any(n in known and not known[n] for n in names):
                    continue
                else:
                    out.append(f"(?:{self._regex(val, known, seen)})?")
            elif val in known:
                out.append(re.escape(known[val]))
            elif val in seen:
                out.append(f"(?P={_grp(val)})")
            else:
                seen.add(val)
                out.append(f"(?P<{_grp(val)}>{PATTERNS[val]})")
        return "".join(out)

    def _match(self, toks: list, name: str, known: Optional[dict] = None) -> Optional[dict]:
        known = {k: v for k, v in (known or {}).items() if k not in ("id", "aufloesung", "3d")}  # dürfen abweichen
        m = re.fullmatch(self._regex(toks, known, set()), name)
        if not m:
            return None
        got = {"3d" if k == "d3" else k: v or "" for k, v in m.groupdict().items()}
        if has_junk(got.get("edition", ""), True) or any(has_junk(got.get(k, "")) for k in ("titel", "original")):
            return None
        if got.get("jahr") and int(got["jahr"]) > N.max_year():
            return None
        return {**known, **got}

    def match_folder(self, name: str) -> Optional[dict]:
        return self._match_3d(self.folder, name) if self.folder else None

    def _match_3d(self, toks: list, name: str, known: Optional[dict] = None) -> Optional[dict]:
        """Wie _match, lässt aber jede 3D-Angabe gelten, die Kodi versteht ("Avatar (2009).3D.HSBS")."""
        bare = S.strip_tag(name)
        tries = [(name, None)] + ([bare] if bare else [])
        if "3d" not in _names(toks):
            tries.reverse()   # sonst hielte z.B. "{jahr} - {titel}" die Angabe für einen Teil des Titels
        for text, label in tries:
            got = self._match(toks, text, known)
            if got:
                return {**got, "3d": label} if label else got
        return None

    def match_file(self, stem: str, known: Optional[dict] = None, versions: bool = False) -> Optional[dict]:
        """versions: mehrere Dateien eines Films, dann ist ein Zusatz wie " - 1080p" erlaubt."""
        stem = PART_RE.sub("", stem)
        got = self._match_3d(self.file, stem, known)
        if not got and versions and " - " in stem:
            got = self._match_3d(self.file, stem.rsplit(" - ", 1)[0], known)
        return got

    def is_category(self, parts: list) -> bool:
        """Ist das einer der Sammelordner ("A", "1990er") und kein Filmordner?"""
        return 0 < len(parts) <= len(self.cats) and all(
            re.fullmatch(self._regex(c, {}, set()), p) for c, p in zip(self.cats, parts))

    def right_place(self, parents: list, values: dict) -> bool:
        """Liegen Film(ordner) in den richtigen Sammelordnern?"""
        v = self._derive(values)
        return [self._render(c, v).strip().rstrip(". ") for c in self.cats] == list(parents)

    def conforms(self, rel_dir: str, stem: str, versions: bool = False) -> bool:
        parts = [p for p in rel_dir.replace("\\", "/").split("/") if p]
        vals = {}
        if self.own_folder:
            vals = self.match_folder(parts.pop()) if parts else None
            if vals is None:
                return False
        got = self.match_file(stem, vals, versions)
        return bool(got) and self.right_place(parts, got)


@lru_cache(maxsize=64)
def get(fmt: str) -> Layout:
    return Layout(fmt)


def format_of(layout: str, custom: str) -> str:
    return (custom or "") if layout == "custom" else PRESETS.get(layout, PRESETS["standard"])[2]


def from_config(config) -> Layout:
    try:
        return get(format_of(config["layout"], config["layout_custom"]))
    except LayoutError:
        return get(STANDARD)


def known_layouts(config) -> list:
    """Das gewählte Format, "Titel (Jahr)" und früher benutzte Formate."""
    out = [from_config(config), get(STANDARD)]
    for fmt in config["layout_known"] or []:
        try:
            out.append(get(str(fmt)))
        except LayoutError:
            pass
    return list(dict.fromkeys(out))


def recognise(layouts: list, folder: str, stem: str) -> Optional[dict]:
    """Titel/Jahr/Edition aus einem bereits sauberen Namen."""
    for lay in layouts:
        if folder and lay.folder:
            vals = lay.match_folder(folder)
            if vals and lay.match_file(stem, vals, True):
                return vals
        elif not folder:
            vals = lay.match_file(stem)
            if vals:
                return vals
    return None

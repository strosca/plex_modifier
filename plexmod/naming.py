"""Parsen von Datei-/Ordnernamen und Erzeugen Plex-konformer Namen.

Plex-Konvention für Filme:
    /Filme/Titel (Jahr)/Titel (Jahr).mkv
    /Filme/Titel (Jahr) {tmdb-603}/Titel (Jahr) {tmdb-603}.mkv
    /Filme/Titel (Jahr) {edition-Director's Cut}/Titel (Jahr) {edition-Director's Cut}.mkv
    /Filme/Titel (Jahr)/Titel (Jahr) - pt1.mkv   (mehrteilig)
"""
from __future__ import annotations

import datetime
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

VIDEO_EXT = {
    ".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".mpg", ".mpeg", ".ts",
    ".m2ts", ".mts", ".webm", ".flv", ".vob", ".divx", ".xvid", ".ogm", ".3gp", ".iso",
}
SUB_EXT = {".srt", ".ass", ".ssa", ".sub", ".idx", ".vtt", ".smi", ".sup", ".ttml"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tbn", ".webp"}
JUNK_EXT = {".txt", ".url", ".lnk", ".exe", ".bat", ".html", ".htm", ".sfv", ".md5",
            ".par2", ".torrent", ".part", ".!qb", ".crdownload", ".db", ".ds_store"}

# Unterordner, die Plex als Extras behandelt (bzw. die wir nicht als Film zählen)
EXTRAS_DIRS = {
    "behind the scenes", "deleted scenes", "featurettes", "interviews", "scenes",
    "shorts", "trailers", "other", "extras", "sample", "samples", "subs", "subtitles",
    "featurette", "trailer", "bonus",
}
LOCAL_EXTRA_SUFFIXES = (
    "-behindthescenes", "-deleted", "-featurette", "-interview", "-scene",
    "-short", "-trailer", "-other", "-extra",
)

TAG_RE = re.compile(r"\{(tmdb|imdb|tvdb|edition)-([^}]*)\}", re.I)
ALT_ID_RE = re.compile(r"\[(tmdbid|imdbid|tvdbid|tmdb|imdb)[-=]([^\]]+)\]", re.I)
IMDB_RE = re.compile(r"\b(tt\d{7,9})\b")
PART_RE = re.compile(r"(?:^|[\s._-]+)(?:cd|disc|disk|dvd|part|pt)[\s._-]?(\d{1,2})$", re.I)
PLEX_PART_RE = re.compile(r"\s+-\s+(?:cd|disc|disk|dvd|part|pt)(\d{1,2})$", re.I)
YEAR_RE = re.compile(r"(?<![0-9])(1[89][0-9]{2}|20[0-9]{2})(?![0-9])")
PLEX_FOLDER_RE = re.compile(r"^(?P<title>.+?) \((?P<year>\d{4})\)(?P<tags>(?: \{[a-zA-Z]+-[^}]+\})*)$")
ID_TAG_RE = re.compile(r"\s*\{(?:tmdb|imdb|tvdb)-[^}]*\}", re.I)
ILLEGAL_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

JUNK_TOKENS = {
    # Auflösung / Qualität
    "480p", "480i", "576p", "576i", "720p", "720i", "1080p", "1080i", "2160p", "4k", "uhd",
    "hd", "fhd", "sd", "hdr", "hdr10", "hdr10+", "hdr10plus", "dv", "dovi", "sdr", "10bit", "8bit",
    "hq", "lq", "3d", "hsbs", "hou", "sbs",
    # Quelle
    "bluray", "blu-ray", "bdrip", "brrip", "bd", "bd25", "bd50", "bdremux", "remux", "dvdrip",
    "dvd", "dvd5", "dvd9", "dvdr", "dvdscr", "webrip", "web-dl", "webdl", "web", "hdtv", "hdrip",
    "tvrip", "satrip", "dsr", "pdtv", "cam", "ts", "telesync", "tc", "r5", "scr", "screener",
    "amzn", "nf", "dsnp", "hmax", "atvp", "pcok", "hulu", "itunes", "maxdome", "sky",
    # Codecs
    "x264", "x265", "h264", "h265", "h.264", "h.265", "hevc", "avc", "xvid", "divx", "mpeg2",
    "vc1", "vc-1", "av1", "vp9",
    # Audio
    "aac", "aac2", "ac3", "eac3", "dd", "dd5", "dd51", "dd+", "ddp", "ddp5", "ddp51", "dts",
    "dts-hd", "dtshd", "dts-ma", "dtsma", "dts-x", "truehd", "atmos", "flac", "mp3", "lpcm",
    "pcm", "opus", "5.1", "7.1", "2.0", "ma", "dl", "dual", "ml", "md", "ld", "mic", "line",
    # Sprache
    "german", "ger", "deutsch", "english", "eng", "multi", "multisubs", "subbed", "dubbed",
    "french", "spanish", "italian", "vostfr", "ac3d", "dtsd",
    # Release-Kram
    "proper", "repack", "rerip", "internal", "readnfo", "nfofix", "limited", "retail", "complete",
    "custom", "fs", "ws", "fullscreen", "widescreen", "rip", "dubbed", "synced", "untouched",
    "hybrid", "open", "matte",
}

EDITION_PATTERNS = [
    (re.compile(r"\bdirector'?s[\s._-]*cut\b", re.I), "Director's Cut"),
    (re.compile(r"\bextended[\s._-]*(?:edition|cut|version|fassung)?\b", re.I), "Extended"),
    (re.compile(r"\bunrated\b", re.I), "Unrated"),
    (re.compile(r"\buncut\b", re.I), "Uncut"),
    (re.compile(r"\bfinal[\s._-]*cut\b", re.I), "Final Cut"),
    (re.compile(r"\btheatrical[\s._-]*(?:cut|edition|version)?\b", re.I), "Theatrical"),
    (re.compile(r"\bultimate[\s._-]*(?:edition|cut)\b", re.I), "Ultimate"),
    (re.compile(r"\bspecial[\s._-]*edition\b", re.I), "Special Edition"),
    (re.compile(r"\bcollector'?s[\s._-]*(?:edition|cut)?\b", re.I), "Collector's Edition"),
    (re.compile(r"\banniversary[\s._-]*edition\b", re.I), "Anniversary Edition"),
    (re.compile(r"\bremastered\b", re.I), "Remastered"),
    (re.compile(r"\bimax\b", re.I), "IMAX"),
    (re.compile(r"\bcriterion\b", re.I), "Criterion"),
    (re.compile(r"\bkinofassung\b", re.I), "Kinofassung"),
]

UNCLEAR_RE = re.compile(
    r"^(?:vts|video|movie|film|clip|rec|record|recording|track|title|titel|dsc|img|mov|vid|"
    r"untitled|unbenannt|unknown|unbekannt|new folder|neuer ordner|bdmv|stream|main|output|"
    r"file|datei|download|dvd|disc|disk)?[\s_-]*\d*(?:[\s_-]+\d+)*$",
    re.I,
)
HEX_RE = re.compile(r"^[0-9a-f]{8,}$", re.I)

SMALL_WORDS = {"a", "an", "the", "of", "and", "or", "in", "on", "at", "to", "for", "der", "die",
               "das", "und", "oder", "im", "am", "vom", "zum", "zur", "von", "mit", "ein", "eine"}

LANG_CODES = {
    "de", "deu", "ger", "german", "deutsch", "en", "eng", "english", "fr", "fre", "fra", "french",
    "es", "spa", "spanish", "it", "ita", "italian", "nl", "dut", "nld", "ja", "jpn", "ru", "rus",
    "pl", "pol", "tr", "tur", "pt", "por", "sv", "swe", "da", "dan", "no", "nor", "fi", "fin",
    "zh", "chi", "zho", "ko", "kor", "cs", "cze", "ces", "hu", "hun",
}
SUB_FLAGS = {"forced", "sdh", "cc", "hi", "default", "full"}


def max_year() -> int:
    return datetime.date.today().year + 2


def split_ext(name: str) -> tuple[str, str]:
    idx = name.rfind(".")
    if idx <= 0:
        return name, ""
    return name[:idx], name[idx:].lower()


def _is_junk_token(tok: str) -> bool:
    t = tok.lower().strip("()[]{}-_.,")
    if not t:
        return False
    if t in JUNK_TOKENS:
        return True
    # x264-GROUP, WEB-DL, DTS-HD.MA …
    parts = re.split(r"[-.]", t)
    if len(parts) > 1 and parts[0] in JUNK_TOKENS:
        return True
    if re.fullmatch(r"\d{3,4}[pi]", t):
        return True
    if re.fullmatch(r"(?:dd|ddp|eac3|ac3|dts|aac)\d(?:[ .]?\d)?", t):
        return True
    return False


def smart_titlecase(title: str) -> str:
    words = title.split(" ")
    out = []
    for i, w in enumerate(words):
        if not w:
            continue
        lw = w.lower()
        if i > 0 and lw in SMALL_WORDS:
            out.append(lw)
        elif re.fullmatch(r"[ivxlc]+", lw) and len(lw) <= 4 and i > 0:
            out.append(w.upper())  # römische Ziffern: Rocky II
        else:
            out.append(w[:1].upper() + w[1:].lower())
    return " ".join(out)


def sanitize_title(title: str) -> str:
    """Titel für Datei-/Ordnernamen tauglich machen (auch für SMB/Windows-Clients)."""
    t = unicodedata.normalize("NFC", title or "")
    t = t.replace(": ", " - ").replace(":", "-")
    t = t.replace("/", "-").replace("\\", "-")
    t = t.replace("?", "").replace("*", "").replace('"', "'")
    t = t.replace("<", "").replace(">", "").replace("|", "-")
    t = re.sub(r"[\x00-\x1f]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = t.rstrip(". ")
    return t


def parse_name(name: str, is_file: bool = True, folder: Optional[str] = None) -> dict:
    """Extrahiert Titel, Jahr, Edition, IDs und Teilnummer aus einem Namen."""
    res = {
        "title": "", "year": None, "edition": None, "part": None,
        "tmdb": None, "imdb": None, "tvdb": None, "junk": False, "resolution": None,
    }
    stem = name
    if is_file:
        s, ext = split_ext(name)
        if ext in VIDEO_EXT or ext in SUB_EXT or ext in IMAGE_EXT or ext in (".nfo", ".txt"):
            stem = s

    mt = parse_mediathek(stem, folder)
    if mt:
        res["mediathek"] = mt
        res["junk"] = True
        stem = mt["candidates"][0] if mt["candidates"] else stem

    for m in TAG_RE.finditer(stem):
        kind, val = m.group(1).lower(), m.group(2).strip()
        if kind == "edition":
            res["edition"] = val
        else:
            res[kind] = val
    stem = TAG_RE.sub(" ", stem)
    for m in ALT_ID_RE.finditer(stem):
        kind = m.group(1).lower().replace("id", "")
        res[kind] = m.group(2).strip()
    stem = ALT_ID_RE.sub(" ", stem)
    m = IMDB_RE.search(stem)
    if m:
        res["imdb"] = res["imdb"] or m.group(1)
        stem = stem[:m.start()] + " " + stem[m.end():]

    stem = stem.strip()
    m = PART_RE.search(stem)
    if m and m.start() > 0:
        res["part"] = int(m.group(1))
        stem = stem[:m.start()]

    s = stem
    if " " not in s.strip():
        if re.search(r"[._]", s):
            res["junk"] = True
        s = re.sub(r"[._]+", " ", s)
    else:
        s = s.replace("_", " ")
    # [2019] -> (2019), restliche [..]-Blöcke entfernen (Gruppen, Webseiten …)
    s = re.sub(r"\[\s*((?:1[89]|20)\d{2})\s*\]", r"(\1)", s)
    if re.search(r"\[[^\]]*\]", s):
        res["junk"] = True
    s = re.sub(r"\[[^\]]*\]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()

    rm = re.search(r"\b(2160|1080|720|576|480)[pi]\b|\b4k\b|\buhd\b", s, re.I)
    if rm:
        res["resolution"] = {"4k": "2160p", "uhd": "2160p"}.get(rm.group(0).lower(), rm.group(0).lower())

    for pat, ed in EDITION_PATTERNS:
        em = pat.search(s)
        if em and em.start() > 0:
            res["edition"] = res["edition"] or ed
            s = s[:em.start()] + " " + s[em.end():]
            s = re.sub(r"\s+", " ", s).strip()
    if res["edition"]:
        s = re.sub(r"(?i)\s+(?:edition|cut|version|fassung)\b", " ", s).strip()

    tokens = s.split(" ")
    # Position der Tokens im String
    positions, pos = [], 0
    for tok in tokens:
        idx = s.find(tok, pos)
        positions.append(idx)
        pos = idx + len(tok)
    junk_idx = None
    for i, tok in enumerate(tokens):
        if i > 0 and _is_junk_token(tok):
            junk_idx = positions[i]
            res["junk"] = True
            break
    limit = junk_idx if junk_idx is not None else len(s)

    year_match = None
    paren = [m for m in re.finditer(r"\((1[89]\d{2}|20\d{2})\)", s) if m.start() > 0]
    paren = [m for m in paren if int(m.group(1)) <= max_year()]
    if paren:
        year_match = paren[-1]
        year_val = int(year_match.group(1))
    else:
        cands = [m for m in YEAR_RE.finditer(s)
                 if m.start() > 0 and m.start() < limit and int(m.group(1)) <= max_year()]
        if not cands:
            # Jahr direkt hinter Junk (z.B. "Film German 2019 1080p")
            cands = [m for m in YEAR_RE.finditer(s) if m.start() > 0 and int(m.group(1)) <= max_year()]
        if cands:
            year_match = cands[-1]
            year_val = int(year_match.group(1))
            res["junk"] = res["junk"] or bool(junk_idx is not None)
    if year_match is not None:
        res["year"] = year_val
        cut = min(year_match.start(), limit)
        title = s[:cut]
    else:
        title = s[:limit]

    title = re.sub(r"[\s(\[{-]+$", "", title)
    title = re.sub(r"^[\s)\]}-]+", "", title)
    title = re.sub(r"\(\s*\)", "", title)
    if year_match is None and junk_idx is None:
        # "film-GRUPPE" ohne weitere Infos
        title = re.sub(r"-[A-Za-z0-9]{2,12}$", "", title) if re.search(r"\w-[A-Z0-9]{2,12}$", title) else title
    title = re.sub(r"\s+", " ", title).strip(" -")
    letters = re.sub(r"[^A-Za-zÄÖÜäöüß]", "", title)
    if letters and (letters.islower() or (letters.isupper() and len(letters) > 4)):
        title = smart_titlecase(title)
    res["title"] = title
    return res


# ---------------------------------------------------------------- MediathekView
# MediathekView speichert standardmäßig "Thema-Titel-Nr.mp4", z.B.
#   "Aktuelles und Gesellschaft - Perspektivwechsel-No Other Land (Originalversion mit Untertitel)-09.mp4"
# Das Thema (Rubrik) kann selbst " - " enthalten; getrennt wird mit "-" ohne Leerzeichen.
TIGHT_HYPHEN_RE = re.compile(r"(?<=[^\s-])-(?=[^\s-])")
BROADCAST_NOTE_RE = re.compile(
    r"\s*[(\[](?:[^()\[\]]*(?:untertitel|original|omu|\bov\b|\but\b|audiodeskription|hörfassung|"
    r"gebärdensprache|gebaerdensprache|spielfilm|fernsehfilm|dokumentarfilm|kinofilm|\bfilm\b|"
    r"fsk|16:9|\bhd\b|\bsd\b|deutsch|synchron|klare sprache|wiederholung|vom \d|ard|zdf|arte|"
    r"3sat|\bndr\b|\bwdr\b|\bswr\b|\bbr\b|\bmdr\b|\bhr\b|\brbb\b|\bsr\b|\bkika\b|\bphoenix\b)"
    r"[^()\[\]]*)[)\]]",
    re.I,
)
BROADCAST_PREFIX_RE = re.compile(
    r"^(?:(?:spielfilm|fernsehfilm|kinofilm|dokumentarfilm|film|der film|filmtipp|"
    r"montagskino|sommerkino|fernsehfilm der woche|filmmittwoch(?: im ersten)?|"
    r"kino(?: im ersten)?|das kleine fernsehspiel)\s*[:|–-]\s*)+",
    re.I,
)
BROADCAST_SUFFIX_RE = re.compile(
    r"\s*[|–-]\s*(?:spielfilm|fernsehfilm|kinofilm|dokumentarfilm|film|ganzer film|arte|zdf|ard|"
    r"3sat|ard mediathek|zdfmediathek|mediathek)\s*$",
    re.I,
)
EPISODE_RE = re.compile(r"\b(?:S\d{1,2}\s*/?\s*E\d{1,3}|Folge\s+\d+|Staffel\s+\d+|Episode\s+\d+)\b|\(\d{1,3}/\d{1,3}\)",
                        re.I)


def clean_broadcast_title(title: str) -> str:
    """Entfernt Sender-Zusätze wie "(Originalversion mit Untertitel)" oder "Spielfilm:"."""
    t = title.strip()
    for _ in range(3):
        before = t
        t = BROADCAST_NOTE_RE.sub("", t).strip()
        t = BROADCAST_PREFIX_RE.sub("", t).strip()
        t = BROADCAST_SUFFIX_RE.sub("", t).strip()
        if t == before:
            break
    return re.sub(r"\s+", " ", t).strip(" -|–")


def parse_mediathek(stem: str, folder: Optional[str] = None) -> Optional[dict]:
    """Erkennt MediathekView-Dateinamen und liefert Thema + Titelkandidaten.

    folder: Name des Ordners – MediathekView legt Dateien oft in einen Ordner pro Thema.
    """
    if YEAR_RE.search(stem) and re.search(r"\((?:1[89]|20)\d{2}\)", stem):
        return None  # sieht schon nach "Titel (Jahr)" aus
    # Bindestriche, die keine MediathekView-Trenner sind, vorher entfernen:
    #  - Plex-Tags wie "{edition-Extended Cut}", "{tmdb-123}" und [Klammer-Zusätze]
    #  - reine Release-Tag-Wörter wie "GER-ENG", "DL-AC3"
    stem = re.sub(r"\s*\{[^}]*\}|\s*\[[^\]]*\]", "", stem).strip()
    def _tag_word(w: str) -> bool:
        parts = [p for p in w.split("-") if p]
        return "-" in w and len(parts) >= 2 and all(_is_junk_token(p) for p in parts)

    stem = " ".join(w for w in stem.split(" ") if not _tag_word(w)).strip()
    if not stem:
        return None
    if folder and len(folder) > 2 and stem.lower().startswith(folder.lower() + "-"):
        rest_str = stem[len(folder) + 1:]
        num = re.search(r"-(\d{1,4})$", rest_str)
        title_part = rest_str[:num.start()] if num else rest_str
        return _mediathek_result(folder, [title_part], num.group(1) if num else None, stem)
    parts = TIGHT_HYPHEN_RE.split(stem)
    if len(parts) < 2:
        return None
    number = None
    if re.fullmatch(r"\d{1,4}", parts[-1].strip()):
        number = parts.pop().strip()
    elif not (" - " in parts[0] and len(parts) >= 2 and parts[1][:1].isupper()):
        return None  # kein typisches MediathekView-Muster
    if len(parts) < 2:
        return None
    return _mediathek_result(parts[0], parts[1:], number, stem)


def _mediathek_result(thema: str, rest: list, number: Optional[str], stem: str) -> Optional[dict]:
    thema = thema.strip()
    rest = [p.strip() for p in rest]
    # "Titel" nur aus Release-Tags (z.B. "ENG", "x264") -> kein MediathekView-Name
    if all(all(_is_junk_token(w) for w in re.split(r"[\s-]+", p) if w) for p in rest):
        return None
    cands: list[str] = []

    def add(t):
        t = clean_broadcast_title(t)
        if t and t not in cands and not is_unclear_title(t):
            cands.append(t)

    add("-".join(rest))           # Titel inkl. evtl. Bindestriche ("Spider-Man")
    if len(rest) > 1:
        add(rest[-1])             # nur letzter Teil
        add(rest[0])
    if " - " in thema:            # Thema "Rubrik - Reihe": evtl. ist die Reihe der Titel
        add(thema.split(" - ")[-1] + " - " + "-".join(rest))
    add(thema + " - " + "-".join(rest))
    if not cands:
        return None
    raw_title = "-".join(rest)
    return {
        "thema": thema,
        "raw_title": raw_title,
        "number": number,
        "candidates": cands,
        "episode": bool(EPISODE_RE.search(raw_title)),
        # MediathekView kürzt lange Namen: fehlende Nummer/ abruptes Ende -> evtl. abgeschnitten
        "maybe_truncated": number is None or len(stem) >= 95,
    }


def parse_mediathek_info(text: str) -> dict:
    """Liest die optionale MediathekView-Infodatei (.txt) mit vollständigem Titel."""
    info: dict = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(Sender|Thema|Titel|Datum|Dauer)\s*:\s*(.+?)\s*$", line, re.I)
        if m and m.group(1).capitalize() not in info:
            info[m.group(1).capitalize()] = m.group(2)
    if "Titel" not in info:
        return {}
    # Beschreibung: längster Absatz ohne URL
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    keyline = re.compile(r"^\s*(Sender|Thema|Titel|Datum|Zeit|Dauer|Größe|Groesse|Website|Url|Untertitel)\b", re.I)
    desc = [p for p in paras
            if not keyline.match(p) and "http" not in p and len(p) > 40]
    if desc:
        info["Beschreibung"] = max(desc, key=len)[:800]
    return info


def is_unclear_title(title: str) -> bool:
    t = (title or "").strip()
    if len(t) < 2:
        return True
    if re.fullmatch(r"\d{2,4}", t):  # "1917", "300", "2012" sind echte Titel
        return False
    if not re.search(r"[A-Za-zÄÖÜäöüß]", t) and not re.fullmatch(r"\d{2,4}", t):
        return True
    if HEX_RE.match(t.replace(" ", "")):
        return True
    if UNCLEAR_RE.match(t):
        return True
    return False


def build_folder_name(title: str, year: Optional[int], edition: Optional[str] = None,
                      id_tag: Optional[str] = None) -> str:
    name = sanitize_title(title)
    if year:
        name += f" ({int(year)})"
    if id_tag:
        name += " {" + id_tag + "}"
    if edition:
        name += " {edition-" + sanitize_title(edition).replace("{", "").replace("}", "") + "}"
    return name


def build_file_stem(folder_name: str, part: Optional[int] = None) -> str:
    return folder_name + (f" - pt{part}" if part else "")


def strip_id_tags(name: str) -> str:
    return ID_TAG_RE.sub("", name).strip()


def check_folder_name(name: str) -> list[str]:
    """Liefert Problem-Codes für einen Filmordnernamen (leer = konform)."""
    problems = []
    m = PLEX_FOLDER_RE.match(name)
    if not m:
        problems.append("folder_format")
        return problems
    title = m.group("title")
    if any(_is_junk_token(t) for t in title.split(" ")[1:]):
        problems.append("release_junk")
    if ILLEGAL_CHARS_RE.search(name.replace("{", "").replace("}", "")) or title != title.strip():
        problems.append("folder_format")
    year = int(m.group("year"))
    if year < 1880 or year > max_year():
        problems.append("folder_format")
    return problems


def check_file_name(file_name: str, folder_name: str) -> list[str]:
    """Prüft, ob der Dateiname zum (konformen) Ordnernamen passt."""
    stem, _ = split_ext(file_name)
    stem = PLEX_PART_RE.sub("", stem)
    if stem == folder_name or strip_id_tags(stem) == strip_id_tags(folder_name):
        return []
    return ["file_mismatch"]


def subtitle_suffix(sub_name: str, video_stem: str) -> str:
    """Ermittelt den Sprach-/Flag-Anteil eines Untertitelnamens, z.B. '.de.forced'."""
    stem, ext = split_ext(sub_name)
    if video_stem and stem.lower().startswith(video_stem.lower()):
        rest = stem[len(video_stem):]
        if not rest or rest.startswith("."):
            return rest
    parts = re.split(r"[._\s-]+", stem)
    found = []
    for p in reversed(parts):
        lp = p.lower()
        if lp in LANG_CODES or lp in SUB_FLAGS:
            found.insert(0, lp)
        else:
            break
    return ("." + ".".join(found)) if found else ""


UMLAUT_TO_ASCII = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})
_ASCII_UMLAUT_RE = re.compile(r"(?<![qQ])([AaOoUu])([eE])")
_TO_UMLAUT = {"a": "ä", "o": "ö", "u": "ü", "A": "Ä", "O": "Ö", "U": "Ü"}


def umlaut_variant(title: str) -> Optional[str]:
    """'Baerenbrueder' -> 'Bärenbrüder' (für die TMDB-Suche). None, wenn es nichts umzuwandeln gibt.

    Wandelt bewusst alle ae/oe/ue um – auch falsche wie in "Michael"; die Variante wird nur
    zusätzlich gesucht, bewertet wird immer gegen den echten Titel.
    """
    if not title or re.search(r"[äöüÄÖÜ]", title):
        return None
    out = _ASCII_UMLAUT_RE.sub(lambda m: _TO_UMLAUT[m.group(1)], title)
    return out if out != title else None


# Zahlwörter -> Ziffern, damit "Ocean's Eleven" == "Oceans 11" (deutsch nach Umlaut-Umschrift)
_EN_NUMS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
            "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]
_DE_NUMS = ["null", "eins", "zwei", "drei", "vier", "fuenf", "sechs", "sieben", "acht", "neun", "zehn", "elf",
            "zwoelf", "dreizehn", "vierzehn", "fuenfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn", "zwanzig"]
NUMBER_WORDS = {w: str(i) for nums in (_EN_NUMS, _DE_NUMS) for i, w in enumerate(nums)}
_NUMBER_WORD_RE = re.compile(r"\b(" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True)) + r")\b")


def number_variant(title: str) -> Optional[str]:
    """'Oceans 11' -> 'Oceans Eleven' (zusätzliche TMDB-Suche). Jahreszahlen bleiben."""
    if not title:
        return None
    out = re.sub(r"(?<![\d.,-])\b([1-9]|1\d|20)\b(?![\d.,-])",
                 lambda m: _EN_NUMS[int(m.group(1))].capitalize(), title)
    return out if out != title else None


_ROMANS = {2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}


def _and_to_amp(t: str) -> str:
    return re.sub(r"\s+(?:und|and)\s+", " & ", t, flags=re.I)


def _ss_to_sz(t: str) -> str:
    # "Weiss" -> "Weiß", "Strasse" -> "Straße" (nur nach Vokal, am Wortende bzw. vor e/en)
    return re.sub(r"(?<=[aeiouäöüAEIOUÄÖÜ])ss(?=\b|e\b|en\b)", "ß", t)


def query_variants(title: str) -> list:
    """Andere Schreibweisen eines Titels für die TMDB-Suche – wahrscheinlichste zuerst.

    TMDB findet nur, was (fast) wörtlich im Titel steht: "Leroy und Stitch" findet "Leroy & Stitch"
    nicht, "Baerenbrueder" nicht "Bärenbrüder". Bewertet wird später immer gegen den echten Namen.
    """
    t = (title or "").strip()
    out: list = []

    def add(v):
        v = re.sub(r"\s+", " ", v or "").strip(" -:")
        if v and v != t and v not in out and len(v) >= 2:
            out.append(v)

    if re.search(r"\s(?:und|and)\s", t, re.I):
        add(_and_to_amp(t))                                   # "Leroy und Stitch" -> "Leroy & Stitch"
    if "&" in t:
        add(t.replace("&", "und"))
        add(t.replace("&", "and"))
    add(umlaut_variant(t))                                    # "Baerenbrueder" -> "Bärenbrüder"
    main = SUBTITLE_SPLIT_RE.split(t, 1)[0].strip()
    if main != t and len(main) >= 3:
        add(main)                                             # "Bambi 2 - Der Herr der Wälder" -> "Bambi 2"
    add(re.sub(r"\b(?:teil|part)\s+(?=\d)", "", t, flags=re.I))  # "Harry Potter Teil 2" -> "... 2"
    add(re.sub(r"\b([2-9]|10)\b(?=\s*(?:$|[-–:]))",           # "Rocky 2" -> "Rocky II"
               lambda m: _ROMANS[int(m.group(1))], t))
    add(number_variant(t))                                    # "Oceans 11" -> "Oceans Eleven"
    add(re.sub(r"['’`´]", "", t))                             # "Ocean's" -> "Oceans"
    add(_ss_to_sz(t))                                         # "Weiss" -> "Weiß"
    # alles zusammen ("Baeren und Schluessel" -> "Bären & Schlüssel")
    combo = _ss_to_sz(umlaut_variant(_and_to_amp(t)) or _and_to_amp(t))
    add(combo)
    return out


def normalize_for_compare(title: str) -> str:
    # Umlaute als ae/oe/ue: "Bärenbrüder" == "Baerenbrueder"
    t = unicodedata.normalize("NFC", title or "").translate(UMLAUT_TO_ASCII)
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower().replace("&", " and ").replace("ß", "ss")
    t = re.sub(r"['’`´]", "", t)  # "Ocean's" == "Oceans"
    t = re.sub(r"^(the|der|die|das|a|an|le|la|les|el)\s+", "", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    # gleichbedeutende Wörter: "Leroy und Stitch" == "Leroy & Stitch", "Batman vs. Superman" == "versus"
    t = re.sub(r"\bund\b", "and", t)
    t = re.sub(r"\bversus\b", "vs", t)
    t = re.sub(r"\bmr\b", "mister", t)
    # Fortsetzungen vereinheitlichen: "Bambi II" = "Bambi 2", "Teil 2"/"Part 2" = "2"
    t = _NUMBER_WORD_RE.sub(lambda m: NUMBER_WORDS[m.group(1)], t)
    t = re.sub(r"\b(teil|part|chapter|kapitel|episode)\s+(?=\d)", "", t)
    t = re.sub(r"\b(ii|iii|iv|v|vi|vii|viii|ix|x)\b", lambda m: str(ROMAN[m.group(1)]), t)
    return re.sub(r"\s+", " ", t).strip()


ROMAN = {"ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
SUBTITLE_SPLIT_RE = re.compile(r"\s+[-–—:|]\s+|:\s+")


def similarity(a: str, b: str) -> float:
    """Titelähnlichkeit 0..1 – berücksichtigt Untertitel ("Bambi 2 – Der Herr der Wälder")."""
    na, nb = normalize_for_compare(a), normalize_for_compare(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if na.replace(" ", "") == nb.replace(" ", ""):
        return 0.98  # nur Leerzeichen/Bindestriche anders: "Spiderman" / "Spider-Man"
    best = SequenceMatcher(None, na, nb).ratio()
    # Haupttitel ohne Untertitel vergleichen (in beide Richtungen)
    for x, y in ((a, b), (b, a)):
        main = SUBTITLE_SPLIT_RE.split(y, 1)[0]
        if main != y:
            nm, nx = normalize_for_compare(main), normalize_for_compare(x)
            if nm and nm == nx:
                best = max(best, 0.90)  # Haupttitel identisch, nur Untertitel fehlt
            elif nm:
                best = max(best, SequenceMatcher(None, nx, nm).ratio() - 0.07)
    return best

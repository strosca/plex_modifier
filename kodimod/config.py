"""Konfiguration: JSON-Datei im Datenverzeichnis, überschreibbar per Umgebungsvariablen."""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

DEFAULTS = {
    "media_root": "/Medien",
    "libraries": [],            # leer = automatisch unter media_root erkennen
    "layout": "standard",       # Ablageformat, siehe layout.PRESETS, oder "custom"
    "layout_custom": "",        # Vorlage für "custom"
    "bind": "0.0.0.0",
    "port": 8788,               # (Plex Modifier: 8787) belegt -> nächster freier Port
    "tmdb_api_key": "",         # v3-API-Key oder v4-Read-Access-Token
    "tmdb_language": "de-DE",
    "omdb_api_key": "",         # für IMDb- und Rotten-Tomatoes-Bewertungen (omdbapi.com)
    "title_language": "local",  # "local" (z.B. deutscher Titel) oder "original"
    "folder_id_tag": "none",    # "none" | "tmdb" | "imdb"
    "use_ffprobe": True,
    "kodi_url": "",             # z.B. http://192.168.1.20:8080
    "kodi_user": "",
    "kodi_password": "",
    "kodi_clean": False,        # Einträge zu alten Pfaden entfernen (Kodi „Bibliothek bereinigen“)
    "auth_user": "",
    "auth_password": "",
    "trash_dir_name": ".kodimod-trash",
}

SECRET_KEYS = {"tmdb_api_key", "omdb_api_key", "kodi_password", "auth_password"}

MOVIE_DIR_RE = re.compile(r"(movie|film|kino|cinema)", re.I)
NON_MOVIE_DIR_RE = re.compile(
    r"(^tv|tv[\s_-]?show|serie|shows|music|musik|audio|hörbuch|hoerbuch|podcast|photo|foto|"
    r"bilder|pictures|anime[\s_-]?serie|doku[\s_-]?serie|\.(?:kodi|plex)mod-trash|lost\+found|^\.)",
    re.I,
)


def normalize_path(p: str) -> str:
    """Nutzereingaben säubern: Leerzeichen/Anführungszeichen, ~, fehlender führender Slash."""
    p = str(p or "").strip().strip('"').strip("'").strip()
    if not p:
        return p
    p = os.path.expanduser(p)
    if os.name == "posix" and not p.startswith("/"):
        p = "/" + p  # "mnt/medien/Filme" -> "/mnt/medien/Filme"
    if len(p) > 1:
        p = p.rstrip("/\\") or p
    return p


def _default_data_dir() -> Path:
    env = os.environ.get("KODIMOD_DATA")
    if env:
        return Path(env)
    sysdir = Path("/var/lib/kodi-modifier")
    try:
        sysdir.mkdir(parents=True, exist_ok=True)
        if os.access(sysdir, os.W_OK):
            return sysdir
    except OSError:
        pass
    return Path.home() / ".local" / "share" / "kodi-modifier"


class Config:
    def __init__(self) -> None:
        self.data_dir = _default_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = Path(os.environ.get("KODIMOD_CONFIG", str(self.data_dir / "config.json")))
        self._lock = threading.Lock()
        self.values = dict(DEFAULTS)
        if self.path.exists():
            try:
                self.values.update(json.loads(self.path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as exc:
                print(f"[config] Konnte {self.path} nicht lesen: {exc}")
        env_map = {
            "KODIMOD_ROOT": "media_root", "KODIMOD_PORT": "port", "KODIMOD_BIND": "bind",
            "TMDB_API_KEY": "tmdb_api_key", "OMDB_API_KEY": "omdb_api_key",
            "KODI_URL": "kodi_url", "KODI_USER": "kodi_user", "KODI_PASSWORD": "kodi_password",
        }
        for env, key in env_map.items():
            if os.environ.get(env):
                self.values[key] = int(os.environ[env]) if key == "port" else os.environ[env]
        self._normalize()
        if not self.path.exists():
            self.save()

    def _normalize(self) -> None:
        self.values["media_root"] = normalize_path(self.values.get("media_root")) or DEFAULTS["media_root"]
        self.values["libraries"] = [normalize_path(p) for p in (self.values.get("libraries") or []) if str(p).strip()]

    def __getitem__(self, key):
        return self.values.get(key, DEFAULTS.get(key))

    def get(self, key, default=None):
        return self.values.get(key, default)

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.values, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass

    def update(self, changes: dict) -> None:
        for key, val in changes.items():
            if key not in DEFAULTS:
                continue
            if key in SECRET_KEYS and val == "********":
                continue  # Platzhalter aus der UI -> unverändert lassen
            if key == "port":
                val = int(val)
            if key == "libraries":
                if isinstance(val, str):
                    val = [v.strip() for v in val.splitlines() if v.strip()]
                val = [str(v) for v in val]
            self.values[key] = val
        self._normalize()
        self.save()

    def public(self) -> dict:
        out = {}
        for key in DEFAULTS:
            val = self.values.get(key, DEFAULTS[key])
            if key in SECRET_KEYS:
                val = "********" if val else ""
            out[key] = val
        return out

    # ------------------------------------------------------------------ Bibliotheken
    def library_roots(self) -> list[Path]:
        """Liefert die Film-Bibliotheksordner (konfiguriert oder automatisch erkannt)."""
        libs = [Path(p) for p in self.values.get("libraries") or [] if p]
        if libs:
            return [p for p in libs if p.is_dir()]
        root = Path(self["media_root"])
        if not root.is_dir():
            return []
        subdirs = []
        try:
            subdirs = sorted(d for d in root.iterdir() if d.is_dir())
        except OSError:
            pass
        movie_dirs = [d for d in subdirs if MOVIE_DIR_RE.search(d.name) and not NON_MOVIE_DIR_RE.search(d.name)]
        if movie_dirs:
            return movie_dirs
        return [root]

    def excluded_top_dirs(self, lib_root: Path) -> set[str]:
        """Bei Auto-Erkennung mit media_root als Bibliothek: Serien/Musik-Ordner überspringen."""
        if self.values.get("libraries"):
            return {self["trash_dir_name"]}
        if lib_root == Path(self["media_root"]):
            try:
                return {d.name for d in lib_root.iterdir()
                        if d.is_dir() and NON_MOVIE_DIR_RE.search(d.name)} | {self["trash_dir_name"]}
            except OSError:
                pass
        return {self["trash_dir_name"]}

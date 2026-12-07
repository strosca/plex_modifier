"""IMDb- und Rotten-Tomatoes-Bewertungen über die OMDb-API (omdbapi.com), mit Cache.

TMDB liefert diese Werte nicht. OMDb braucht einen (kostenlosen) Key; das Gratis-Kontingent
sind 1000 Anfragen pro Tag – deshalb wird jede Bewertung 30 Tage zwischengespeichert und
bei erreichtem Tageslimit bis zum nächsten Tag pausiert.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from .tmdb import _OPENER

API = "https://www.omdbapi.com/"
MAX_AGE = 30 * 86400        # Bewertungen nach 30 Tagen auffrischen
MISS_AGE = 7 * 86400        # "OMDb kennt den Film nicht" nach 7 Tagen erneut versuchen


class RatingsError(Exception):
    pass


class LimitReached(RatingsError):
    pass


def parse_omdb(data: dict) -> dict:
    """OMDb-Antwort -> {"imdb": 7.8, "imdb_votes": 123456, "rt": 93, "metascore": 80}."""
    def num(v, cast=float):
        try:
            return cast(str(v).replace(",", "").replace("%", "").split("/")[0])
        except (TypeError, ValueError):
            return None

    out = {"imdb": num(data.get("imdbRating")), "imdb_votes": num(data.get("imdbVotes"), int),
           "rt": None, "metascore": num(data.get("Metascore"), int)}
    for r in data.get("Ratings") or []:
        if r.get("Source") == "Rotten Tomatoes":
            out["rt"] = num(r.get("Value"), int)
    return out


class Ratings:
    def __init__(self, data_dir: Path, config) -> None:
        self.config = config
        self.cache_path = data_dir / "ratings_cache.json"
        self._lock = threading.Lock()
        self._cache: dict = {}
        self._dirty = False
        self.blocked_until = 0.0     # Tageslimit erreicht -> bis dahin keine Anfragen
        self.last_error: Optional[str] = None
        if self.cache_path.exists():
            try:
                self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}

    @property
    def key(self) -> str:
        return str(self.config["omdb_api_key"] or "").strip()

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def check(self) -> tuple:
        """Testet den Key mit einer echten Abfrage. -> (ok, Meldung). Verbraucht 1 Anfrage."""
        if not self.enabled:
            return False, "Kein OMDb-Key eingetragen"
        try:
            data = self._get("tt0111161")
        except RatingsError as exc:
            self.last_error = str(exc)
            return False, str(exc)
        if data.get("Response") == "False":
            msg = self._error_text(str(data.get("Error", "")))
            self.last_error = msg
            return False, msg
        self.last_error = None
        self.blocked_until = 0
        return True, "Key funktioniert"

    @staticmethod
    def _error_text(err: str) -> str:
        e = err.lower()
        if "limit" in e:
            return "OMDb-Tageslimit erreicht – geht morgen automatisch weiter"
        if "invalid api key" in e or "no api key" in e or "unauthorized" in e:
            return ("OMDb-Key ungültig oder noch nicht aktiviert – bitte den Aktivierungslink "
                    "in der E-Mail von OMDb anklicken")
        return f"OMDb: {err or 'unbekannter Fehler'}"

    def _get(self, imdb_id: str) -> dict:
        params = urllib.parse.urlencode({"i": imdb_id, "apikey": self.key})
        req = urllib.request.Request(f"{API}?{params}", headers={"User-Agent": "plex-modifier/1.0"})
        try:
            with _OPENER.open(req, timeout=12) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                data = json.loads(exc.read().decode("utf-8"))
            except (ValueError, OSError):
                data = {}
            if data.get("Response") == "False":
                return data
            if exc.code == 401:
                return {"Response": "False", "Error": "Invalid API key!"}
            raise RatingsError(f"OMDb-Fehler {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise RatingsError(f"OMDb nicht erreichbar: {exc}") from exc

    def cached(self, imdb_id: Optional[str]) -> Optional[dict]:
        if not imdb_id:
            return None
        with self._lock:
            e = self._cache.get(imdb_id)
        return None if not e or e.get("missing") else e

    def needs_fetch(self, imdb_id: Optional[str]) -> bool:
        if not imdb_id or not self.enabled:
            return False
        with self._lock:
            e = self._cache.get(imdb_id)
        if not e:
            return True
        return time.time() - e.get("ts", 0) > (MISS_AGE if e.get("missing") else MAX_AGE)

    def fetch(self, imdb_id: str) -> Optional[dict]:
        """Holt die Bewertung (eine Anfrage). LimitReached, wenn das Tageskontingent aufgebraucht ist."""
        if time.time() < self.blocked_until:
            raise LimitReached("OMDb-Tageslimit erreicht – geht morgen automatisch weiter")
        data = self._get(imdb_id)
        if data.get("Response") == "False":
            err = str(data.get("Error", ""))
            if "limit" in err.lower():
                self.blocked_until = _next_utc_midnight()
                raise LimitReached(self._error_text(err))
            if any(k in err.lower() for k in ("invalid api key", "no api key", "unauthorized")):
                raise RatingsError(self._error_text(err))
            entry = {"missing": True, "ts": time.time()}   # z.B. "Incorrect IMDb ID."
        else:
            entry = dict(parse_omdb(data), ts=time.time())
        with self._lock:
            self._cache[imdb_id] = entry
            self._dirty = True
        return None if entry.get("missing") else entry

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            data = json.dumps(self._cache)
            self._dirty = False
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, self.cache_path)


def _next_utc_midnight() -> float:
    now = time.time()
    return now - (now % 86400) + 86400 + 60

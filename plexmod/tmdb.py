"""Minimaler TMDB-Client (themoviedb.org) mit persistentem Cache."""
from __future__ import annotations

import http.client
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from .naming import normalize_for_compare, query_variants, similarity

API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/"


class _IPv4FirstHTTPSConnection(http.client.HTTPSConnection):
    """Verbindet zuerst per IPv4, mit kurzem Timeout pro Adresse.

    Python probiert (anders als curl/Browser) IPv6 und IPv4 nicht parallel. Ist IPv6 auf dem
    Server kaputt, hängt sonst jede Anfrage bis zum Timeout, bevor IPv4 versucht wird.
    """

    def connect(self) -> None:
        infos = socket.getaddrinfo(self.host, self.port, 0, socket.SOCK_STREAM)
        infos.sort(key=lambda i: 0 if i[0] == socket.AF_INET else 1)
        last_err: Optional[OSError] = None
        sock = None
        for family, stype, proto, _canon, addr in infos:
            s = socket.socket(family, stype, proto)
            s.settimeout(min(self.timeout or 10, 4))
            try:
                s.connect(addr)
                sock = s
                break
            except OSError as exc:
                last_err = exc
                s.close()
        if sock is None:
            raise last_err or OSError(f"Keine Verbindung zu {self.host}")
        sock.settimeout(self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _IPv4FirstHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_IPv4FirstHTTPSConnection, req, context=self._context)


_OPENER = urllib.request.build_opener(_IPv4FirstHandler())


class TmdbError(Exception):
    pass


# Füllwörter, die allein als Suche nichts taugen
_STOPWORDS = {"und", "and", "der", "die", "das", "the", "a", "an", "of", "von", "vom", "im", "in", "am", "an",
              "zu", "zum", "zur", "mit", "auf", "aus", "ein", "eine", "le", "la", "les", "de", "el", "teil", "part"}


def fuzzy_queries(title: str) -> list:
    """Teil-Suchen für Tippfehler ("Bernhard und Bianca" -> "und Bianca", "Bernhard und", "Bianca" …).

    TMDB findet nur Titel, die alle Suchwörter enthalten – ein falsch geschriebenes Wort verhindert
    jeden Treffer. Lässt man jeweils ein Wort weg, ist das falsche irgendwann nicht mehr dabei.
    """
    words = re.findall(r"[\w'’]+", title or "")
    if not words:
        return []
    out: list = []
    if len(words) >= 2:
        for i, w in enumerate(words):
            if len(w) >= 3 and w.lower() not in _STOPWORDS:
                rest = words[:i] + words[i + 1:]
                if any(len(x) >= 3 and x.lower() not in _STOPWORDS for x in rest):
                    out.append(" ".join(rest))
    singles = sorted((w for w in words if len(w) >= 4 and w.lower() not in _STOPWORDS), key=len, reverse=True)
    out += [w for w in singles[:2] if len(words) > 1]
    seen, res = set(), []
    for q in out:
        if q.lower() not in seen and q.lower() != (title or "").lower():
            seen.add(q.lower())
            res.append(q)
    return res[:6]


class Tmdb:
    def __init__(self, data_dir: Path, config) -> None:
        self.config = config
        self.cache_path = data_dir / "tmdb_cache.json"
        self._lock = threading.Lock()
        self._cache: dict = {}
        self._dirty = False
        self._last_call = 0.0
        self._rate_lock = threading.Lock()
        if self.cache_path.exists():
            try:
                self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}

    @property
    def enabled(self) -> bool:
        return bool(self.config["tmdb_api_key"])

    @property
    def lang(self) -> str:
        return self.config["tmdb_language"] or "de-DE"

    def _request(self, path: str, params: dict) -> dict:
        key = self.config["tmdb_api_key"]
        if not key:
            raise TmdbError("Kein TMDB-API-Key konfiguriert")
        headers = {"Accept": "application/json", "User-Agent": "plex-modifier/1.0"}
        params = dict(params)
        if key.startswith("eyJ"):  # v4 Read Access Token
            headers["Authorization"] = f"Bearer {key}"
        else:
            params["api_key"] = key
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        # Rate-Limit über alle Threads: max. ~35 Anfragen/s (TMDB erlaubt ca. 40-50/s)
        with self._rate_lock:
            wait = 0.028 - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.time()
        req = urllib.request.Request(url, headers=headers)
        for attempt in range(3):
            try:
                with _OPENER.open(req, timeout=12) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429 and attempt < 2:
                    time.sleep(2)
                    continue
                if exc.code == 401:
                    raise TmdbError("TMDB-API-Key ungültig (401)") from exc
                raise TmdbError(f"TMDB-Fehler {exc.code}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < 2:
                    time.sleep(1)
                    continue
                raise TmdbError(f"TMDB nicht erreichbar: {exc}") from exc
        raise TmdbError("TMDB nicht erreichbar")

    def _cached(self, key: str, fn):
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        val = fn()
        with self._lock:
            self._cache[key] = val
            self._dirty = True
        return val

    def clear(self) -> None:
        """Zwischengespeicherte Suchergebnisse verwerfen (z.B. nach Logik-Updates)."""
        with self._lock:
            self._cache = {}
            self._dirty = True
        self.flush()

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            data = json.dumps(self._cache, ensure_ascii=False)
            self._dirty = False
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, self.cache_path)

    @staticmethod
    def _slim(r: dict) -> dict:
        date = r.get("release_date") or ""
        return {
            "id": r.get("id"),
            "title": r.get("title") or "",
            "original_title": r.get("original_title") or "",
            "original_language": r.get("original_language"),
            "year": int(date[:4]) if date[:4].isdigit() else None,
            "overview": (r.get("overview") or "")[:600],
            "poster": (IMG + "w342" + r["poster_path"]) if r.get("poster_path") else None,
            "backdrop": (IMG + "w780" + r["backdrop_path"]) if r.get("backdrop_path") else None,
            "vote": r.get("vote_average"),
            "popularity": r.get("popularity") or 0,
        }

    def search(self, query: str, year: Optional[int] = None) -> list[dict]:
        """Suche (z.B. im Dialog). Nichts gefunden -> andere Schreibweisen probieren
        ("Leroy und Stitch" -> "Leroy & Stitch", "Baerenbrueder" -> "Bärenbrüder")."""
        results = self._search_raw(query, year)
        if not results:
            # außerhalb des Caches, damit auch alte leere Cache-Einträge davon profitieren
            for variant in query_variants(query)[:6]:
                results = self._search_raw(variant, year)
                if results:
                    break
        if not results:
            # Tippfehler abfedern ("Bernhard" statt "Bernard"): Teil-Suchen, nach Ähnlichkeit sortiert
            found: dict = {}
            for q in fuzzy_queries(query):
                for r in self._search_raw(q, year):
                    found.setdefault(r["id"], r)
                if any(self._title_score(query, r, False) >= 0.85 for r in found.values()):
                    break
            ranked = sorted(found.values(), key=lambda r: -self._title_score(query, r, False))
            results = [r for r in ranked if self._title_score(query, r, False) >= 0.5][:20]
        return results

    def _search_raw(self, query: str, year: Optional[int] = None) -> list[dict]:
        query = (query or "").strip()
        if not query:
            return []
        key = f"s|{self.lang}|{query.lower()}|{year or ''}"

        def run():
            params = {"query": query, "language": self.lang, "include_adult": "false"}
            if year:
                params["year"] = str(year)
            data = self._request("/search/movie", params)
            results = [self._slim(r) for r in data.get("results", [])[:20]]
            if year and not results:
                # Jahr evtl. falsch -> ohne Jahr nochmal
                data = self._request("/search/movie", {"query": query, "language": self.lang,
                                                       "include_adult": "false"})
                results = [self._slim(r) for r in data.get("results", [])[:20]]
            return results

        return self._cached(key, run)

    def details(self, movie_id: int) -> dict:
        key = f"d|{self.lang}|{movie_id}"

        def run():
            data = self._request(f"/movie/{int(movie_id)}", {"language": self.lang})
            slim = self._slim(data)
            slim["runtime"] = data.get("runtime")
            slim["imdb_id"] = data.get("imdb_id")
            slim["genres"] = [g.get("name") for g in data.get("genres", [])]
            return slim

        return self._cached(key, run)

    @staticmethod
    def _title_score(query: str, r: dict, truncated: bool) -> float:
        sim = max(similarity(query, r["title"]), similarity(query, r["original_title"]))
        if truncated:
            # abgeschnittener Titel: Präfix-Treffer zählt fast wie exakter Treffer
            q = normalize_for_compare(query)
            for t in (r["title"], r["original_title"]):
                nt = normalize_for_compare(t)
                if len(q) >= 6 and nt.startswith(q):
                    sim = max(sim, 0.92)
                elif len(q) >= 10 and nt.startswith(q.rsplit(" ", 1)[0]):
                    sim = max(sim, 0.85)  # letztes Wort nur angeschnitten
        return sim

    def best_match(self, title: str, year: Optional[int], tmdb_id: Optional[str] = None,
                   alt_titles: tuple = (), duration: Optional[int] = None,
                   truncated: bool = False) -> Optional[dict]:
        """Bester Treffer inkl. Konfidenz (0..1).

        alt_titles: weitere Titelkandidaten (z.B. aus MediathekView-Namen)
        duration:   Laufzeit der Datei in Sekunden – passende TMDB-Laufzeit erhöht die Sicherheit
        """
        if tmdb_id and str(tmdb_id).isdigit():
            try:
                d = dict(self.details(int(tmdb_id)))
                d["confidence"] = 1.0
                return d
            except TmdbError:
                pass
        # (Suchbegriff, eigentlicher Titel, Abzug): erst der Titel, dann seine Schreibvarianten
        # ("Leroy und Stitch" -> "Leroy & Stitch"), dann weitere Kandidaten (z.B. MediathekView)
        queries: list[tuple[str, str, float]] = []
        seen_q: set = set()
        for si, src in enumerate(t for t in (title, *alt_titles) if t):
            limit = 7 if si == 0 else 3
            for vi, q in enumerate([src, *query_variants(src)][:limit]):
                if q.lower() not in seen_q:
                    seen_q.add(q.lower())
                    queries.append((q, src, 0.03 * si + (0.01 if vi else 0.0)))
        if not queries:
            return None
        scored: list[tuple[float, dict]] = []
        best_raw = 0.0
        # letzte Stufe: Teil-Suchen gegen Tippfehler – nur wenn bis dahin nichts Gutes gefunden wurde
        fuzzy = [(q, title, 0.02) for q in fuzzy_queries(title)] if title else []
        for n, (query, src, penalty) in enumerate(queries[:12] + fuzzy):
            if n >= len(queries[:12]) and best_raw >= 0.85:
                break
            results = self._search_raw(query, year)
            for r in results[:10]:
                raw = max(self._title_score(src, r, truncated), self._title_score(query, r, truncated) - 0.02)
                best_raw = max(best_raw, raw)
                sim = raw
                if year and r["year"]:
                    diff = abs(year - r["year"])
                    sim -= 0.0 if diff == 0 else (0.08 if diff == 1 else 0.4)
                elif not year:
                    sim -= 0.12
                sim -= penalty  # spätere Kandidaten minimal abwerten
                sim += min(r["popularity"], 100) / 5000  # minimaler Tiebreaker
                scored.append((sim, r))
            # Titel praktisch exakt gefunden -> keine weiteren Schreibweisen nötig (spart Anfragen)
            if best_raw >= 0.95:
                break
        if not scored:
            return None
        # Laufzeitabgleich für die besten Kandidaten
        scored.sort(key=lambda x: -x[0])
        uniq, seen = [], set()
        for sim, r in scored:
            if r["id"] not in seen:
                seen.add(r["id"])
                uniq.append((sim, r))
        top = uniq[0][0]
        runner_up = uniq[1][0] if len(uniq) > 1 else 0.0
        # Laufzeit nur abfragen, wenn sie etwas entscheiden kann (spart Anfragen):
        # kein Jahr im Namen, unsicherer Titel oder knapper Zweitplatzierter
        need_runtime = bool(duration) and (not year or top < 0.9 or runner_up >= top - 0.15)
        rescored = []
        for sim, r in uniq:
            r = dict(r)
            if need_runtime and len(rescored) < 3 and sim >= 0.5 and sim >= top - 0.2:
                try:
                    det = self.details(r["id"])
                    r["runtime"], r["imdb_id"] = det.get("runtime"), det.get("imdb_id")
                except TmdbError:
                    pass
                if r.get("runtime"):
                    diff_min = abs(duration / 60 - r["runtime"])
                    sim += 0.1 if diff_min <= 5 else (0.0 if diff_min <= 12 else -0.15)
            rescored.append((sim, r))
        rescored.sort(key=lambda x: -x[0])
        best_score, best = rescored[0]
        out = dict(best)
        # Mehrdeutig? (z.B. "101 Dalmatiner" 1961 und 1996) -> nicht automatisch übernehmen
        if not year and len(rescored) > 1 and rescored[1][0] >= best_score - 0.06 and rescored[1][0] >= 0.7:
            best_score = min(best_score, 0.7)
            out["ambiguous"] = [{"id": r["id"], "title": r["title"], "original_title": r["original_title"],
                                 "year": r["year"], "runtime": r.get("runtime"), "poster": r.get("poster")}
                                for s, r in rescored[:4] if s >= best_score - 0.15]
        out["confidence"] = round(max(0.0, min(1.0, best_score)), 3)
        return out

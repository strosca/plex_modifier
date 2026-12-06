"""Optionale Anbindung an den Plex Media Server: Bibliotheks-Scan anstoßen."""
from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


class PlexError(Exception):
    pass


def _get(base: str, path: str, token: str) -> bytes:
    url = base.rstrip("/") + path
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(url + sep + urllib.parse.urlencode({"X-Plex-Token": token}),
                                 headers={"Accept": "application/xml"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise PlexError("Plex-Token ungültig (401)") from exc
        raise PlexError(f"Plex-Fehler {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise PlexError(f"Plex nicht erreichbar: {exc}") from exc


def refresh_movie_sections(base: str, token: str) -> list[str]:
    if not base or not token:
        raise PlexError("Plex-URL und Token in den Einstellungen hinterlegen")
    root = ET.fromstring(_get(base, "/library/sections", token))
    names = []
    for d in root.iter("Directory"):
        if d.get("type") == "movie":
            _get(base, f"/library/sections/{d.get('key')}/refresh", token)
            names.append(d.get("title") or d.get("key"))
    if not names:
        raise PlexError("Keine Film-Bibliothek in Plex gefunden")
    return names

"""Optionale Anbindung an Kodi über JSON-RPC: Bibliothek aktualisieren.

In Kodi muss dafür „Steuerung über HTTP erlauben“ eingeschaltet sein (Einstellungen > Dienste > Steuerung).
"""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request


class KodiError(Exception):
    pass


def endpoint(url: str) -> str:
    u = (url or "").strip().rstrip("/")
    if not u:
        raise KodiError("Kodi-Adresse in den Einstellungen hinterlegen")
    if "://" not in u:
        u = "http://" + u
    if not u.startswith(("http://", "https://")):
        raise KodiError("Die Kodi-Adresse muss mit http:// oder https:// beginnen")
    return u if u.endswith("/jsonrpc") else u + "/jsonrpc"


def call(url: str, user: str, password: str, method: str, params: dict | None = None):
    headers = {"Content-Type": "application/json"}
    if user or password:
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params:
        body["params"] = params
    req = urllib.request.Request(endpoint(url), data=json.dumps(body).encode(), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise KodiError("Kodi lehnt Benutzer oder Passwort ab (401)") from exc
        raise KodiError(f"Kodi antwortet mit Fehler {exc.code}") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise KodiError(f"Kodi nicht erreichbar – läuft es, und ist die Steuerung über HTTP erlaubt? ({getattr(exc, 'reason', exc)})") from exc
    except ValueError as exc:
        raise KodiError("Unter dieser Adresse antwortet kein Kodi") from exc
    if not isinstance(data, dict) or "result" not in data:
        err = data.get("error", {}).get("message") if isinstance(data, dict) and isinstance(data.get("error"), dict) else None
        raise KodiError(f"Kodi meldet: {err or 'unerwartete Antwort'}")
    return data["result"]


def check(url: str, user: str, password: str) -> str:
    r = call(url, user, password, "Application.GetProperties", {"properties": ["name", "version"]})
    v = r.get("version") or {}
    return f"{r.get('name') or 'Kodi'} {v.get('major', '?')}.{v.get('minor', 0)}"


def update_library(url: str, user: str, password: str, clean: bool = False) -> None:
    """Neue Pfade einlesen; clean entfernt vorher die Einträge der alten Pfade. Kodi arbeitet beides nacheinander ab."""
    if clean:
        call(url, user, password, "VideoLibrary.Clean", {"showdialogs": False})
    call(url, user, password, "VideoLibrary.Scan", {"showdialogs": False})

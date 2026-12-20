"""Technische Infos (ffprobe) und Vorschaubilder (ffmpeg) – beides optional."""
from __future__ import annotations

import hashlib
import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from . import stereo, system


def file_key(path: Path) -> Optional[str]:
    """Schlüssel, der Umbenennungen überlebt (Inode + Größe + mtime)."""
    try:
        st = path.stat()
    except OSError:
        return None
    return f"{st.st_dev}:{st.st_ino}:{st.st_size}:{int(st.st_mtime)}"


ERROR_RETRY = 600  # fehlgeschlagene Analysen nach 10 min erneut versuchen


def parse_hms(value) -> float:
    """'01:19:23.123000000' (MKV-Tag DURATION) -> Sekunden."""
    try:
        parts = str(value).strip().split(":")
        sec = 0.0
        for part in parts:
            sec = sec * 60 + float(part)
        return sec
    except (TypeError, ValueError):
        return 0.0


def extract_duration(data: dict) -> int:
    """Laufzeit aus ffprobe-JSON: Container, sonst längste Spur (Feld oder MKV-Tag DURATION)."""
    try:
        dur = float((data.get("format") or {}).get("duration") or 0)
    except (TypeError, ValueError):
        dur = 0.0
    if dur <= 0:
        for st in data.get("streams", []):
            cand = 0.0
            try:
                cand = float(st.get("duration") or 0)
            except (TypeError, ValueError):
                pass
            if cand <= 0:
                tags = st.get("tags") or {}
                for k, v in tags.items():
                    if k.upper().startswith("DURATION"):
                        cand = parse_hms(v)
                        break
            dur = max(dur, cand)
    return round(dur)


class MediaInfo:
    def __init__(self, data_dir: Path, enabled: bool = True) -> None:
        self.ffprobe = system.find_tool("ffprobe") if enabled else None
        self.ffmpeg = system.find_tool("ffmpeg") if enabled else None
        self.cache_path = data_dir / "mediainfo.json"
        self.thumb_dir = data_dir / "thumbs"
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._cache: dict = {}
        self._dirty = 0
        self._queue: "queue.Queue[tuple[Path, str]]" = queue.Queue()
        self._pending: set = set()
        self.on_update: Optional[Callable[[], None]] = None
        if self.cache_path.exists():
            try:
                self._cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._cache = {}
            # Fehler und Einträge ohne Laufzeit oder 3D-Prüfung (ältere Versionen) neu analysieren
            self._cache = {k: v for k, v in self._cache.items()
                           if isinstance(v, dict) and not v.get("error") and v.get("duration")
                           and "stereo" in v}
        if self.ffprobe:
            for _ in range(2):
                threading.Thread(target=self._worker, daemon=True).start()

    @property
    def available(self) -> bool:
        return bool(self.ffprobe)

    def get(self, path: Path) -> Optional[dict]:
        key = file_key(path)
        if key is None:
            return None
        with self._lock:
            info = self._cache.get(key)
            if info and info.get("error") and time.time() - info.get("ts", 0) > ERROR_RETRY:
                del self._cache[key]
                info = None
            if info is None and self.ffprobe and key not in self._pending:
                if not self._pending:
                    self.batch_total = 0  # neue Runde -> Zähler zurücksetzen
                self._pending.add(key)
                self.batch_total += 1
                self._queue.put((path, key))
        return info

    batch_total = 0

    def pending(self) -> int:
        return len(self._pending)

    def progress(self) -> dict:
        with self._lock:
            pend = len(self._pending)
            return {"pending": pend, "total": self.batch_total if pend else 0}

    def _worker(self) -> None:
        while True:
            path, key = self._queue.get()
            info = self._probe(path)
            with self._lock:
                self._cache[key] = info
                self._pending.discard(key)
                self._dirty += 1
                flush = self._dirty >= 25 or not self._pending
            if flush:
                self.flush()
                if self.on_update:
                    try:
                        self.on_update()
                    except Exception:  # noqa: BLE001
                        pass

    def clear(self) -> None:
        """Gelesene Mediainfos und Vorschaubilder verwerfen."""
        with self._lock:
            self._cache = {}
            self._dirty = 1
        for f in self.thumb_dir.glob("*"):
            try:
                f.unlink()
            except OSError:
                pass
        self.flush()

    def flush(self) -> None:
        with self._lock:
            if not self._dirty:
                return
            # Fehler nicht dauerhaft speichern -> nach Neustart wird erneut versucht
            data = json.dumps({k: v for k, v in self._cache.items() if not v.get("error")})
            self._dirty = 0
        tmp = self.cache_path.with_suffix(".tmp")
        tmp.write_text(data, encoding="utf-8")
        os.replace(tmp, self.cache_path)

    def _probe(self, path: Path) -> dict:
        def fail(msg: str) -> dict:
            return {"error": True, "error_msg": msg[:300], "ts": time.time()}

        try:
            out = subprocess.run(
                [self.ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                capture_output=True, timeout=180, check=False, **system.NO_WINDOW,
            )
        except subprocess.TimeoutExpired:
            return fail("ffprobe hat nach 3 min nicht geantwortet (Laufwerk im Ruhezustand/langsam?)")
        except OSError as exc:
            return fail(f"ffprobe ließ sich nicht starten: {exc}")
        err = out.stderr.decode("utf-8", "replace").strip().splitlines()
        err_msg = err[-1] if err else ""
        try:
            data = json.loads(out.stdout.decode("utf-8", "replace") or "{}")
        except ValueError:
            data = {}
        if not data.get("format") and not data.get("streams"):
            return fail(err_msg or f"ffprobe lieferte nichts (Exit-Code {out.returncode})")
        fmt = data.get("format", {})
        info: dict = {
            "duration": extract_duration(data),
            "bitrate": int(fmt.get("bit_rate") or 0),
            "title": (fmt.get("tags") or {}).get("title") or (fmt.get("tags") or {}).get("TITLE"),
            "audio": [], "subs": [], "stereo": None,
        }
        for st in data.get("streams", []):
            ctype = st.get("codec_type")
            lang = (st.get("tags") or {}).get("language")
            if ctype == "video" and "width" not in info and st.get("disposition", {}).get("attached_pic") != 1:
                info["width"] = st.get("width")
                info["height"] = st.get("height")
                info["vcodec"] = st.get("codec_name")
                hdr = st.get("color_transfer") in ("smpte2084", "arib-std-b67")
                info["hdr"] = hdr
                info["stereo"] = stereo.from_probe(st)
            elif ctype == "audio":
                info["audio"].append({"lang": lang, "codec": st.get("codec_name"), "ch": st.get("channels")})
            elif ctype == "subtitle":
                info["subs"].append(lang or "?")
        if not info["stereo"] and info.get("vcodec") in ("h264", "hevc"):
            info["stereo"] = self._probe_frame(path, info.get("width") or 0, info.get("height") or 0)
        if not info["duration"]:
            info["duration_msg"] = err_msg or "Datei enthält keine Laufzeitangabe (evtl. unvollständig/defekt)"
        return info

    def _probe_frame(self, path: Path, w: int, h: int) -> Optional[dict]:
        """Viele SBS/TAB-Videos tragen die 3D-Angabe nur im Bildstrom: ein einzelnes Bild ansehen."""
        try:
            out = subprocess.run(
                [self.ffprobe, "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+#1", "-show_frames",
                 "-show_entries", "frame=side_data_list:frame_tags=stereo_mode", "-print_format", "json", str(path)],
                capture_output=True, timeout=60, check=False, **system.NO_WINDOW,
            )
            frames = json.loads(out.stdout.decode("utf-8", "replace") or "{}").get("frames") or []
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
        if not frames:
            return None
        # je nach ffmpeg-Version steht die Anordnung in den Tags oder in den Zusatzdaten des Bildes
        got = stereo.from_probe({"width": w, "height": h, "tags": frames[0].get("tags"),
                                 "side_data_list": frames[0].get("side_data_list")})
        return dict(got, embedded=False) if got else None   # ob Kodi das auswertet, ist nicht sicher: lieber im Namen

    def thumbnail(self, path: Path, fraction: float, duration: Optional[int], width: int = 480) -> Optional[bytes]:
        """JPEG-Standbild bei `fraction` der Laufzeit (zur Identifikation unklarer Filme)."""
        if not self.ffmpeg:
            return None
        key = file_key(path) or str(path)
        wkey = "" if width == 480 else f"|w{width}"
        name = hashlib.sha1(f"{key}|{fraction:.3f}{wkey}".encode()).hexdigest() + ".jpg"
        target = self.thumb_dir / name
        if target.exists():
            return target.read_bytes()
        seek = max(1, int((duration or 0) * fraction)) if duration else int(600 * fraction + 30)
        try:
            out = subprocess.run(
                [self.ffmpeg, "-v", "error", "-ss", str(seek), "-i", str(path), "-frames:v", "1",
                 "-vf", f"scale={int(width)}:-2", "-q:v", "4", "-f", "image2", "-c:v", "mjpeg", "pipe:1"],
                capture_output=True, timeout=45, check=False, **system.NO_WINDOW,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if not out.stdout:
            return None
        try:
            target.write_bytes(out.stdout)
        except OSError:
            pass
        return out.stdout

"""Alles, was sich zwischen Windows und Linux (auch Raspberry Pi OS) unterscheidet, an einer Stelle."""
from __future__ import annotations

import errno
import ntpath
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Optional

WINDOWS = os.name == "nt"
NAME = "Windows" if WINDOWS else "Linux"

# Auf dem Laptop nur für ihn selbst erreichbar (keine Firewall-Nachfrage, sicher im fremden WLAN),
# auf dem Server im ganzen Heimnetz.
DEFAULT_BIND = "127.0.0.1" if WINDOWS else "0.0.0.0"
DEFAULT_ROOT = "" if WINDOWS else "/Medien"
EXAMPLE_PATH = r"E:\Filme" if WINDOWS else "/mnt/hdd1/Filme"
FFMPEG_HINT = "winget install Gyan.FFmpeg" if WINDOWS else "sudo apt install ffmpeg"
NO_WINDOW = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if WINDOWS else {}


def data_dir() -> Path:
    env = os.environ.get("KODIMOD_DATA")
    if env:
        return Path(env)
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Kodi Modifier"
    sysdir = Path("/var/lib/kodi-modifier")
    try:
        sysdir.mkdir(parents=True, exist_ok=True)
        if os.access(sysdir, os.W_OK):
            return sysdir
    except OSError:
        pass
    return Path.home() / ".local" / "share" / "kodi-modifier"


def normalize_path(p: str, windows: bool = WINDOWS) -> str:
    """Nutzereingaben säubern: Leerzeichen/Anführungszeichen, ~, Schrägstriche am Ende."""
    p = str(p or "").strip().strip('"').strip("'").strip()
    if not p:
        return p
    p = os.path.expanduser(p)
    if windows:
        p = ntpath.normpath(p)
        return p + "\\" if len(p) == 2 and p[1] == ":" else p   # "E:" allein wäre der aktuelle Ordner auf E
    if not p.startswith("/"):
        p = "/" + p  # "mnt/medien/Filme" -> "/mnt/medien/Filme"
    return p.rstrip("/") or "/"


def drives() -> list[str]:
    """Startpunkte für die Ordnerauswahl: Laufwerke bzw. übliche Einhängepunkte."""
    if WINDOWS:
        return [f"{c}:\\" for c in "CDEFGHIJKLMNOPQRSTUVWXYZAB" if os.path.exists(f"{c}:\\")]
    user = os.environ.get("USER") or ""
    return [p for p in ("/mnt", f"/media/{user}" if user else "/media", "/media", "/srv", str(Path.home()), "/")
            if os.path.isdir(p)]


def find_tool(name: str) -> Optional[str]:
    """ffmpeg/ffprobe suchen; unter Windows auch dort, wo winget und übliche Anleitungen es ablegen."""
    found = shutil.which(name)
    if found or not WINDOWS:
        return found
    local = os.environ.get("LOCALAPPDATA") or ""
    for d in (Path(__file__).resolve().parent.parent / "ffmpeg" / "bin", Path(r"C:\ffmpeg\bin"),
              Path(local) / "Microsoft" / "WinGet" / "Links"):
        exe = d / f"{name}.exe"
        if exe.is_file():
            return str(exe)
    return None


def set_port_options(sock: socket.socket) -> None:
    """Linux: Neustart ohne Wartezeit. Windows: REUSEADDR hieße dort, dass zwei Programme denselben Port bekommen."""
    if WINDOWS:
        sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", -5), 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def rename(src: Path, dst: Path, windows: bool = WINDOWS, wait: float = 4.0) -> None:
    """os.rename; Windows sperrt geöffnete Dateien, z.B. während ffprobe sie liest -> kurz erneut versuchen."""
    end = time.monotonic() + wait
    while True:
        try:
            os.rename(src, dst)
            return
        except PermissionError as exc:
            if not windows:
                raise
            if time.monotonic() >= end:
                raise PermissionError(errno.EACCES, f"„{Path(src).name}“ ist gerade geöffnet (Player, Explorer oder Kodi?) "
                                                    "oder schreibgeschützt") from exc
            time.sleep(0.25)


def has_display() -> bool:
    return WINDOWS or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

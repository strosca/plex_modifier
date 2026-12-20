"""Auflösung einstufen und Kopien desselben Films nach Bildqualität vergleichen.

Alle Richtwerte sind Faustregeln und stehen gesammelt hier oben.
"""
from __future__ import annotations

import math
from typing import Optional

from . import stereo as S

# Auflösungsklasse: (Label, ab Breite, ab Höhe, nominelle Megapixel, Richtwert in Mbit/s für H.264)
# Breite ODER Höhe genügt: Breitbildfilme ohne schwarze Balken sind z.B. 1920x784 (= 1080p),
# 4:3-Filme dagegen 1440x1080 (= 1080p).
CLASSES = [
    ("2160p", 3200, 1600, 8.29, 25.0),
    ("1080p", 1800, 900, 2.07, 8.0),
    ("720p", 1200, 650, 0.92, 4.0),
    ("576p", 1000, 500, 0.41, 2.0),
    ("SD", 1, 1, 0.30, 1.5),
]
CLASS = {c[0]: c for c in CLASSES}

# Wie viel H.264-Bitrate ersetzt 1 Mbit/s dieses Codecs?
CODEC_FACTOR = {
    "av1": 1.9, "hevc": 1.6, "vp9": 1.4, "h264": 1.0, "vc1": 0.85, "wmv3": 0.8,
    "mpeg4": 0.65, "msmpeg4v3": 0.6, "mpeg2video": 0.5, "mpeg1video": 0.4,
}

# Ton in kbit/s pro Kanal (ffprobe nennt die Bitrate je Spur bei MKV meist nicht)
AUDIO_KBIT_PER_CH = {
    "aac": 64, "opus": 56, "vorbis": 64, "mp3": 80, "mp2": 96, "ac3": 90, "eac3": 100,
    "dts": 250, "truehd": 600, "flac": 400, "alac": 400,
}

TIE = 0.90            # ab 90 % der besten Wertung gilt eine Kopie als fast gleich gut
DURATION_DIFF = 0.03  # ab 3 % Unterschied wird auf einen anderen Schnitt hingewiesen
HALF_3D = 0.6         # halbe Bildbreite/-höhe je Auge gegenüber vollem 3D
PAL_RATIO = (1.036, 1.048)  # 24 -> 25 Bilder/s: gut 4 % kürzer, gleicher Inhalt

GERMAN = {"de", "deu", "ger"}


def resolution_label(width: Optional[int], height: Optional[int], stereo: Optional[str] = None) -> Optional[str]:
    """Bei 3D zählt ein einzelnes Bild: 3840x1080 sind zwei Full-HD-Bilder nebeneinander, kein 4K."""
    w, h, _ = S.one_view(width, height, stereo)
    if not w and not h:
        return None
    return next(c[0] for c in CLASSES if w >= c[1] or h >= c[2])


def _audio_bps(tracks: list) -> float:
    total = 0.0
    for t in tracks or []:
        codec = t.get("codec") or ""
        per_ch = 768 if codec.startswith("pcm") else AUDIO_KBIT_PER_CH.get(codec, 80)
        total += per_ch * 1000 * (t.get("ch") or 2)
    return total


def rate(media: Optional[dict], size: int = 0, stereo: Optional[str] = None) -> Optional[dict]:
    """Bildqualität einer Datei; None, wenn Auflösung oder Bitrate nicht bestimmbar sind."""
    if not media or media.get("error"):
        return None
    label = resolution_label(media.get("width"), media.get("height"), stereo)
    full = S.one_view(media.get("width"), media.get("height"), stereo)[2]
    total = media.get("bitrate") or 0
    if not total and size and media.get("duration"):
        total = size * 8 / media["duration"]
    if not label or not total:
        return None
    # Schätzung deckeln, damit ein Ausreißer beim Ton nicht die ganze Bitrate auffrisst
    video = total - min(_audio_bps(media.get("audio")), total * 0.5)
    effective = video * CODEC_FACTOR.get(media.get("vcodec") or "", 1.0)
    _, _, _, megapixel, target = CLASS[label]
    fill = effective / 1e6 / target
    # Zu wenig Bitrate: nutzbare Auflösung sinkt anteilig. Mehr als genug: höchstens 10 % Bonus.
    factor = fill if fill < 1 else 1 + 0.1 * min(1.0, math.log2(fill) / 2)
    if full is False:
        factor *= HALF_3D
    return {"label": label, "full_3d": full, "video_bitrate": int(video), "effective_bitrate": int(effective),
            "target_bitrate": int(target * 1e6), "score": round(megapixel * factor, 3)}


# ---------------------------------------------------------------------- Vergleich
def _num(x: float) -> str:
    return f"{x:.1f}".replace(".", ",")


def _fmt_dur(sec: float) -> str:
    m = round(sec / 60)
    return f"{m // 60} h {m % 60:02d} min"


def _channels(media: dict) -> int:
    return max((a.get("ch") or 0 for a in media.get("audio") or []), default=0)


def _ch_name(ch: int) -> str:
    return {1: "Mono", 2: "Stereo", 6: "5.1", 8: "7.1"}.get(ch, f"{ch} Kanäle")


def _langs(media: dict) -> tuple[bool, bool]:
    """(Deutsch vorhanden, mindestens eine Spur ohne Sprachangabe)"""
    langs = [(a.get("lang") or "und").lower().split("-")[0] for a in media.get("audio") or []]
    return any(x in GERMAN for x in langs), "und" in langs


def _entry(it: dict) -> dict:
    prim = next((f for f in it["files"] if f["name"] == it["primary"]), None) or {}
    media = prim.get("media") or {}
    if media.get("error"):
        media = {}
    parts = [f for f in it["files"] if f.get("part")]
    if len(parts) > 1:  # mehrteiliger Film: Laufzeiten addieren
        durs = [(f.get("media") or {}).get("duration") for f in parts]
        duration = sum(durs) if all(durs) else None
    else:
        duration = media.get("duration")
    return {"id": it["id"], "size": it["size"], "media": media, "duration": duration,
            "label": it.get("resolution"), "broken": it.get("media_state") == "error",
            "stereo": prim.get("stereo"),
            "q": rate(media, prim.get("size") or 0, prim.get("stereo"))}


def _advantages(a: dict, b: dict) -> list[str]:
    """Was spricht für a gegenüber b?"""
    out = []
    qa, qb = a["q"], b["q"]
    ma, mb = a["media"], b["media"]
    if CLASS[qa["label"]][3] > CLASS[qb["label"]][3]:
        out.append(f"{qa['label']} statt {qb['label']}")
    elif CLASS[qa["label"]][3] < CLASS[qb["label"]][3] and qb["effective_bitrate"] < qb["target_bitrate"]:
        target = qb["target_bitrate"] / CODEC_FACTOR.get(mb.get("vcodec") or "", 1.0) / 1e6
        out.append(f"{qb['label']}-Kopie hat zu wenig Bitrate ({_num(qb['video_bitrate'] / 1e6)} "
                   f"statt ca. {_num(target)} Mbit/s)")
    if qa["full_3d"] and qb["full_3d"] is False:
        out.append("volle statt halbe 3D-Auflösung")
    ratio = qa["effective_bitrate"] / max(qb["effective_bitrate"], 1)
    if ratio >= 1.15:
        note = " (nach Codec umgerechnet)" if ma.get("vcodec") != mb.get("vcodec") else ""
        out.append(f"{_num(ratio)}× so viel Videobitrate{note}")
    if ma.get("hdr") and not mb.get("hdr"):
        out.append("HDR")
    ca, cb = _channels(ma), _channels(mb)
    if ca > cb > 0:
        out.append(f"{_ch_name(ca)} statt {_ch_name(cb)}")
    return out


def _warnings(best: dict, others: list[dict]) -> list[str]:
    out = []
    if best["stereo"] == "3D MVC" and any(o["stereo"] != "3D MVC" for o in others):
        out.append("3D MVC (Blu-ray 3D) spielen nur wenige Geräte ab – erst testen, bevor du die andere Kopie löschst.")
    if best["media"].get("audio"):
        german, unknown = _langs(best["media"])
        if not german and unknown:
            out.append("Tonsprache der besten Kopie ist unbekannt – vor dem Löschen prüfen, ob Deutsch dabei ist.")
        elif not german and any(_langs(o["media"])[0] for o in others):
            out.append("Die beste Kopie hat keinen deutschen Ton, eine andere schon.")
    for o in others:
        if not best["duration"] or not o["duration"]:
            continue
        long, short = max(best["duration"], o["duration"]), min(best["duration"], o["duration"])
        ratio = long / short
        if ratio <= 1 + DURATION_DIFF or PAL_RATIO[0] <= ratio <= PAL_RATIO[1]:
            continue
        msg = (f"Laufzeit weicht ab: beste Kopie {_fmt_dur(best['duration'])}, andere "
               f"{_fmt_dur(o['duration'])} – anderer Schnitt oder unvollständige Datei?")
        if msg not in out:
            out.append(msg)
    return out


def compare(items: list[dict]) -> Optional[dict]:
    """Beste Kopie bestimmen und begründen: {best, reason, warnings, provisional, ratings}."""
    entries = [_entry(it) for it in items]
    if len(entries) < 2:
        return None
    readable = [e for e in entries if not e["broken"]] or entries
    provisional = any(e["q"] is None for e in readable)
    reason = ""
    if provisional:
        # Ohne Bitrate bei allen Kopien wäre die Wertung unfair -> nur Auflösung, dann Größe
        best = max(readable, key=lambda e: (CLASS.get(e["label"] or "", (0, 0, 0, 0))[3], e["size"]))
        reason = "Vorläufig nach Auflösung und Dateigröße – die Bitrate ist noch nicht für alle Kopien bekannt."
    else:
        top = max(e["q"]["score"] for e in readable)
        close = [e for e in readable if e["q"]["score"] >= top * TIE]
        best = max(close, key=lambda e: (bool(e["media"].get("hdr")), _channels(e["media"]),
                                         e["q"]["effective_bitrate"], e["size"]))
        rest = [e for e in readable if e is not best]
        if rest:
            second = max(rest, key=lambda e: e["q"]["score"])
            adv = _advantages(best, second)
            if second in close:
                reason = "Fast gleichwertig" + (f", Vorteil: {', '.join(adv)}" if adv else "")
            else:
                reason = "Besser: " + (", ".join(adv) or "höhere Gesamtwertung")
    others = [e for e in entries if e is not best]
    warnings = _warnings(best, others)
    broken = sum(1 for e in others if e["broken"] and not best["broken"])
    if broken:
        text = f"{broken} Kopie(n) nicht lesbar und deshalb nicht gewertet."
        if not reason:
            reason = "Einzige lesbare Kopie"
        warnings.append(text)
    return {"best": best["id"], "reason": reason, "warnings": warnings, "provisional": provisional,
            "ratings": {e["id"]: e["q"] for e in entries if e["q"]}}

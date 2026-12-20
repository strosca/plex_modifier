"""Auflösung aus Breite/Höhe und Vergleich von Duplikaten nach Auflösung, Bitrate und Codec."""
import unittest

from kodimod import quality as Q
from kodimod.fixer import Fixer


def copy(id, w, h, mbit, codec="h264", dur=8400, audio=(("deu", "aac", 2),), size=5_000_000_000, **kw):
    media = {"width": w, "height": h, "bitrate": int(mbit * 1e6), "vcodec": codec, "duration": dur,
             "hdr": kw.get("hdr", False), "audio": [{"lang": a, "codec": c, "ch": n} for a, c, n in audio]}
    return {"id": id, "primary": f"{id}.mkv", "size": size, "media_state": "ok",
            "resolution": Q.resolution_label(w, h),
            "files": [{"name": f"{id}.mkv", "size": size, "part": None, "media": media}]}


class ResolutionTest(unittest.TestCase):
    def test_labels(self):
        for w, h, want in [(1920, 784, "1080p"), (1920, 1080, "1080p"), (1440, 1080, "1080p"), (1280, 534, "720p"),
                           (1280, 720, "720p"), (960, 720, "720p"), (3840, 1600, "2160p"), (3840, 1500, "2160p"),
                           (1024, 576, "576p"), (720, 576, "576p"), (720, 400, "SD"), (None, 1080, "1080p"),
                           (None, None, None)]:
            self.assertEqual(Q.resolution_label(w, h), want, (w, h))

    def test_filename_label_uses_width(self):
        f = {"name": "x.mkv", "media": {"width": 1920, "height": 784}}
        self.assertEqual(Fixer._version_label(f, 0), "1080p")


class CompareTest(unittest.TestCase):
    def best(self, *items):
        r = Q.compare(list(items))
        self.assertEqual(Q.compare(list(reversed(items)))["best"], r["best"])  # Reihenfolge egal
        return r

    def test_720p_high_bitrate_beats_starved_1080p(self):
        r = self.best(copy("a", 1280, 720, 10), copy("b", 1920, 1080, 2.7))
        self.assertEqual(r["best"], "a")
        self.assertIn("zu wenig Bitrate", r["reason"])

    def test_casino_royale(self):
        r = self.best(copy("tv", 1920, 1080, 5.5, dur=8340, audio=(("deu", "aac", 2), ("eng", "aac", 2))),
                      copy("bd", 1920, 784, 15.5, dur=8700, audio=((None, "dts", 6), (None, "dts", 6))))
        self.assertEqual(r["best"], "bd")
        self.assertIn("Videobitrate", r["reason"])
        self.assertIn("5.1 statt Stereo", r["reason"])
        self.assertEqual(len(r["warnings"]), 1)  # Tonsprache ja, Laufzeit (25 Bilder/s) nein
        self.assertIn("Tonsprache", r["warnings"][0])

    def test_decent_1080p_beats_720p(self):
        self.assertEqual(self.best(copy("a", 1920, 1080, 6), copy("b", 1280, 720, 10))["best"], "a")

    def test_codec_counts(self):
        r = self.best(copy("a", 1920, 1080, 4, "hevc"), copy("b", 1920, 1080, 5))
        self.assertEqual(r["best"], "a")
        self.assertIn("nach Codec umgerechnet", r["reason"])

    def test_near_tie_uses_audio(self):
        r = self.best(copy("a", 1920, 1080, 10, audio=(("deu", "ac3", 6),)), copy("b", 1920, 1080, 10))
        self.assertEqual(r["best"], "a")
        self.assertTrue(r["reason"].startswith("Fast gleichwertig"))

    def test_missing_bitrate_is_derived_from_size(self):
        r = self.best(copy("a", 1920, 1080, 0, size=10_000_000_000), copy("b", 1920, 1080, 3))
        self.assertEqual((r["best"], r["provisional"]), ("a", False))

    def test_pending_media_is_provisional(self):
        b = copy("b", 1920, 1080, 8)
        del b["files"][0]["media"]
        b.update(media_state="pending", resolution=None)
        r = self.best(copy("a", 1280, 720, 10), b)
        self.assertEqual((r["best"], r["provisional"]), ("a", True))

    def test_broken_copy_never_wins(self):
        b = copy("b", 3840, 2160, 40, size=90_000_000_000)
        b["files"][0]["media"] = {"error": True}
        b["media_state"] = "error"
        r = self.best(copy("a", 1280, 720, 5), b)
        self.assertEqual((r["best"], r["provisional"], r["reason"]), ("a", False, "Einzige lesbare Kopie"))

    def test_warnings(self):
        r = self.best(copy("a", 1920, 1080, 12, audio=(("eng", "aac", 2),), dur=9600), copy("b", 1280, 720, 3))
        self.assertEqual(r["best"], "a")
        self.assertIn("keinen deutschen Ton", r["warnings"][0])
        self.assertIn("Laufzeit weicht ab", r["warnings"][1])


if __name__ == "__main__":
    unittest.main()

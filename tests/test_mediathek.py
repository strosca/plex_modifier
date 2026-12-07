"""MediathekView-Dateinamen: Erkennung, Umbenennung, abgeschnittene Titel."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from plexmod import naming as N

MV = "Aktuelles und Gesellschaft - Perspektivwechsel-No Other Land (Originalversion mit Untertitel)-09"


class ParseTests(unittest.TestCase):
    def test_mediathek_name(self):
        p = N.parse_name(MV + ".mp4")
        self.assertEqual(p["title"], "No Other Land")
        self.assertEqual(p["mediathek"]["thema"], "Aktuelles und Gesellschaft - Perspektivwechsel")
        self.assertEqual(p["mediathek"]["number"], "09")

    def test_variants(self):
        self.assertEqual(N.parse_name("Spielfilm-Spider-Man (Hörfassung)-3.mp4")["title"], "Spider-Man")
        self.assertEqual(N.parse_name("Filme im Ersten-Das Lehrerzimmer-12.mp4")["title"], "Das Lehrerzimmer")
        self.assertTrue(N.parse_name("Tatort-Folge 1234 Mord im Revier-4.mp4")["mediathek"]["episode"])
        trunc = N.parse_name("Kino - Arthouse-Die unerträgliche Leichtigkeit des Se.mp4")
        self.assertEqual(trunc["title"], "Die unerträgliche Leichtigkeit des Se")
        self.assertTrue(trunc["mediathek"]["maybe_truncated"])

    def test_no_false_positives(self):
        for n in ["Spider-Man (2002).mkv", "Ant-Man.mkv", "The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv",
                  "Der Herr der Ringe - Die Gefährten (2001).mkv", "X-Men - Zukunft ist Vergangenheit (2014).mkv",
                  # Release-Tags / Plex-Tags mit Bindestrich sind keine MediathekView-Trenner
                  "Arielle 2 - Sehnsucht nach dem Meer GER-ENG.mkv",
                  "Der Herr der Ringe 3 - Die Rückkehr des Königs {edition-Extended Cut}.mkv",
                  "Findet Nemo - Das Original DL-AC3.mkv"]:
            self.assertNotIn("mediathek", N.parse_name(n), n)
        p = N.parse_name("Arielle 2 - Sehnsucht nach dem Meer GER-ENG.mkv")
        self.assertEqual(p["title"], "Arielle 2 - Sehnsucht nach dem Meer")
        p = N.parse_name("Der Herr der Ringe 3 - Die Rückkehr des Königs {edition-Extended Cut}.mkv")
        self.assertEqual((p["title"], p["edition"]), ("Der Herr der Ringe 3 - Die Rückkehr des Königs", "Extended Cut"))

    def test_clean(self):
        self.assertEqual(N.clean_broadcast_title("Spielfilm: Der Name der Rose (Audiodeskription)"), "Der Name der Rose")
        self.assertEqual(N.clean_broadcast_title("Oppenheimer | Film"), "Oppenheimer")

    def test_info_file(self):
        info = N.parse_mediathek_info(
            "Sender:      ARD\nThema:       Filme im Ersten\nTitel:       Die unerträgliche Leichtigkeit des Seins\n\n"
            "Datum:       03.12.2026\nDauer:       02:51:00\n\nWebsite\nhttps://example.org\n\n"
            "Prag 1968: Der Chirurg Tomas lebt in einer freien Beziehung, bis er Tereza kennenlernt und ...\n")
        self.assertEqual(info["Titel"], "Die unerträgliche Leichtigkeit des Seins")
        self.assertEqual(info["Sender"], "ARD")
        self.assertTrue(info["Beschreibung"].startswith("Prag 1968"))


class ScanFixTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lib = self.tmp / "Plex" / "Filme"
        self.lib.mkdir(parents=True)
        for ext in (".mp4", ".ass", ".srt", ".ttml", ".vtt"):
            (self.lib / (MV + ext)).write_bytes(b"x" * (5000 if ext == ".mp4" else 10))
        d = self.lib / "Filme im Ersten"
        d.mkdir()
        (d / "Filme im Ersten-Die unerträgliche Leichtigkeit des Se.mp4").write_bytes(b"x" * 6000)
        (d / "Filme im Ersten-Die unerträgliche Leichtigkeit des Se.txt").write_text(
            "Sender:      ARD\nThema:       Filme im Ersten\nTitel:       Die unerträgliche Leichtigkeit des Seins "
            "(mit Audiodeskription)\n", encoding="utf-8")
        os.environ["PLEXMOD_DATA"] = str(self.tmp / "data")
        os.environ["PLEXMOD_ROOT"] = str(self.tmp / "Plex")
        from plexmod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.app.scanner.scan_now()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scan_and_rename(self):
        from plexmod.server import api_apply
        its = {i["primary"]: i for i in self.app.scanner.items}
        nol = its[MV + ".mp4"]
        self.assertEqual(nol["parsed"]["title"], "No Other Land")
        self.assertIn("mediathek", [i["code"] for i in nol["issues"]])
        self.assertEqual(len(nol["subs"]), 4)

        lei = next(i for i in self.app.scanner.items if i["primary"].startswith("Filme im Ersten"))
        self.assertEqual(lei["parsed"]["title"], "Die unerträgliche Leichtigkeit des Seins")  # aus Infodatei
        self.assertFalse(lei["junk"])  # Infodatei ist kein Junk

        res = api_apply(self.app, None, {}, {"id": nol["id"], "title": "No Other Land", "year": 2024})
        self.assertTrue(res["ok"], res)
        files = sorted(p.name for p in (self.lib / "No Other Land (2024)").iterdir())
        self.assertEqual(files, ["No Other Land (2024).de.ass", "No Other Land (2024).de.srt",
                                 "No Other Land (2024).de.ttml", "No Other Land (2024).de.vtt",
                                 "No Other Land (2024).mp4"])


class TruncatedTmdbTest(unittest.TestCase):
    def test_prefix_and_runtime(self):
        from plexmod.tmdb import Tmdb

        class Cfg(dict):
            def __getitem__(self, k):
                return self.get(k)

        t = Tmdb(Path(tempfile.mkdtemp()), Cfg(tmdb_api_key="x", tmdb_language="de-DE"))
        movies = {
            1: {"id": 1, "title": "Die unerträgliche Leichtigkeit des Seins", "original_title":
                "The Unbearable Lightness of Being", "release_date": "1988-02-05", "popularity": 10, "runtime": 171},
            2: {"id": 2, "title": "Die unerträgliche Leichtigkeit", "original_title": "x",
                "release_date": "2015-01-01", "popularity": 1, "runtime": 90},
        }

        def req(path, params):
            if path.startswith("/movie/"):
                return movies[int(path.split("/")[-1])]
            return {"results": list(movies.values())}

        t._request = req
        m = t.best_match("Die unerträgliche Leichtigkeit des Se", None, truncated=True, duration=171 * 60)
        self.assertEqual(m["id"], 1)
        self.assertGreaterEqual(m["confidence"], 0.8)

    def test_ambiguous_title(self):
        from plexmod.tmdb import Tmdb

        class Cfg(dict):
            def __getitem__(self, k):
                return self.get(k)

        movies = {
            12230: {"id": 12230, "title": "101 Dalmatiner", "original_title": "One Hundred and One Dalmatians",
                    "release_date": "1961-01-25", "popularity": 30, "runtime": 79},
            11674: {"id": 11674, "title": "101 Dalmatiner", "original_title": "101 Dalmatians",
                    "release_date": "1996-11-27", "popularity": 25, "runtime": 103},
        }
        t = Tmdb(Path(tempfile.mkdtemp()), Cfg(tmdb_api_key="x", tmdb_language="de-DE"))
        t._request = lambda path, params: (movies[int(path.split("/")[-1])] if path.startswith("/movie/")
                                           else {"results": list(movies.values())})
        m = t.best_match("101 Dalmatiner", None)
        self.assertLess(m["confidence"], 0.8)       # ohne Laufzeit: mehrdeutig -> nicht automatisch
        self.assertEqual(len(m["ambiguous"]), 2)
        m = t.best_match("101 Dalmatiner", None, duration=103 * 60)
        self.assertEqual(m["id"], 11674)            # Laufzeit entscheidet
        self.assertGreaterEqual(m["confidence"], 0.8)


if __name__ == "__main__":
    unittest.main()

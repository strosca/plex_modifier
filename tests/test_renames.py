"""rename.json: Export aus dem Verlauf, Import und Abgleich mit TMDB."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from kodimod.renames import build_export, from_journal, is_generic, name_key, parse_clean


def mv(src, dst):
    return {"op": "move", "src": src, "dst": dst}


def batch(*ops, undone=False):
    return {"ops": list(ops), "undone": undone}


def entry(old, title, year, **kw):
    return dict({"old_files": [old], "old_folder": None, "title": title, "year": year}, **kw)


def export(journal, items=()):
    return build_export(journal, list(items), lambda it: it.get("match"))["entries"]


class ExportTest(unittest.TestCase):
    def test_folder_and_file(self):
        j = [batch(mv("/F/kraut.x264-ABC", "/F/Titanic (1997)"),
                   mv("/F/Titanic (1997)/rueben.mkv", "/F/Titanic (1997)/Titanic (1997).mkv"),
                   mv("/F/Titanic (1997)/rueben.srt", "/F/Titanic (1997)/Titanic (1997).srt"))]
        e, = export(j)
        self.assertEqual((e["old_files"], e["old_folder"], e["title"], e["year"]),
                         (["rueben"], "kraut.x264-ABC", "Titanic", 1997))
        self.assertNotIn("/F", json.dumps(e))  # keine Pfade

    def test_chain_keeps_first_name_only(self):
        j = [batch({"op": "mkdir", "path": "/F/Falsch (1990)"}, mv("/F/alt.avi", "/F/Falsch (1990)/Falsch (1990).avi")),
             batch(mv("/F/Falsch (1990)", "/F/Richtig (1991)"),
                   mv("/F/Richtig (1991)/Falsch (1990).avi", "/F/Richtig (1991)/Richtig (1991).avi"))]
        e, = export(j)
        self.assertEqual((e["old_files"], e["old_folder"], e["title"]), (["alt"], None, "Richtig"))

    def test_undone_and_trash_ignored(self):
        j = [batch(mv("/F/a.mkv", "/F/A (2000)/A (2000).mkv"), undone=True),
             batch({"op": "trash", "src": "/F/b", "dst": "/F/.kodimod-trash/x/b"})]
        self.assertEqual(export(j), [])
        self.assertEqual(from_journal(j), {})

    def test_parts_and_edition(self):
        d = "/F/Troja (2004) {tmdb-652} {edition-Director's Cut}"
        stem = os.path.basename(d)
        e, = export([batch(mv("/F/troja cd1.avi", f"{d}/{stem} - pt1.avi"), mv("/F/troja cd2.avi", f"{d}/{stem} - pt2.avi"))])
        self.assertEqual(e["old_files"], ["troja cd1", "troja cd2"])
        self.assertEqual((e["title"], e["edition"], e["tmdb_id"]), ("Troja", "Director's Cut", 652))

    def test_id_and_runtime_from_library(self):
        it = {"dir_abs": "/F/A (2000)", "owns_folder": True, "duration": 5400.4, "files": [1],
              "match": {"id": 7, "year": 2000}}
        j = [batch(mv("/F/aa.mkv", "/F/A (2000)/A (2000).mkv"))]
        e, = export(j, [it])
        self.assertEqual((e["tmdb_id"], e["seconds"]), (7, 5400))
        it["match"]["year"] = 1950  # offensichtlich falscher Treffer wird nicht weitergegeben
        self.assertIsNone(export(j, [it])[0]["tmdb_id"])

    def test_helpers(self):
        self.assertEqual(name_key("Mein_Film.DVD-Rip"), name_key("mein film dvd rip"))
        for n in ("title_t00", "VTS_01_1", "film 2", "video", "00012"):
            self.assertTrue(is_generic(name_key(n)), n)
        for n in ("titanic", "kraut rüben", "film noir", "a8f3c2d1e4"):
            self.assertFalse(is_generic(name_key(n)), n)
        self.assertIsNone(parse_clean("Irgendwas"))


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.app = None

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, files, sub="a", duration=None):
        os.environ["KODIMOD_DATA"] = str(self.tmp / sub / "data")
        os.environ["KODIMOD_ROOT"] = str(self.tmp / sub / "Plex")
        os.environ.pop("TMDB_API_KEY", None)
        for rel in files:
            p = self.tmp / sub / "Plex" / "Filme" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        from kodimod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.app.scanner.scan_now()
        for it in self.app.scanner.items:
            it["duration"] = duration
        return self.app

    def load(self, *entries):
        from kodimod.server import api_renames_import
        data = {"format": "plex-modifier-renames", "version": 1, "entries": list(entries)}
        return api_renames_import(self.app, None, {}, {"name": "rename.json", "data": data})

    def sugg(self, match=None):
        it = self.app.scanner.items[0]
        if match:
            self.app.scanner.set_match(it, dict({"confidence": 0.95, "original_title": match["title"]}, **match))
        return it["suggestion"]

    def test_round_trip(self):
        from kodimod.server import api_apply, api_autofix, api_autofix_apply, api_renames_export
        names = ["kraut ruebe 07.mkv", "wirrer ordner/xx_yy_film.mkv"]
        app = self.make(names)
        for old, (t, y) in zip(("kraut ruebe 07.mkv", "xx_yy_film.mkv"), (("Titanic", 1997), ("Das Boot", 1981))):
            it = next(i for i in app.scanner.items if i["primary"] == old)
            self.assertTrue(api_apply(app, None, {}, {"id": it["id"], "title": t, "year": y})["ok"])
        data = json.loads(json.dumps(api_renames_export(app, None, {}, {})))
        self.assertEqual(len(data["entries"]), 2)
        # der Kumpel: gleiche Namen, andere Endung (nicht neu kodiert)
        app = self.make([n.replace(".mkv", ".avi") for n in names] + ["Anderer Film (2001)/Anderer Film (2001).mkv"], "b")
        r = self.load(*data["entries"])
        self.assertEqual((r["entries"], r["matched"], r["disputed"]), (2, 2, 0))
        props = api_autofix(app, None, {}, {})["proposals"]
        self.assertEqual({p["status"] for p in props}, {"ready"})
        self.assertEqual(api_autofix_apply(app, None, {}, {"ids": [p["id"] for p in props]})["count"], 2)
        self.assertTrue((self.tmp / "b/Plex/Filme/Titanic (1997)/Titanic (1997).avi").exists())
        self.assertTrue((self.tmp / "b/Plex/Filme/Das Boot (1981)/Das Boot (1981).avi").exists())

    def test_tmdb_confirms(self):
        self.make(["wirr.mkv"])
        self.load(entry("wirr", "Der Titel - Teil Eins", 2000))
        s = self.sugg({"id": 5, "title": "Der Titel: Teil Eins", "year": 2001})
        self.assertEqual((s["source"], s["tmdb_state"], s["tmdb_id"], s["auto_ok"]), ("list", "ok", 5, True))
        self.assertEqual(s["folder"], "Der Titel - Teil Eins (2000)")

    def test_tmdb_disagrees_is_never_automatic(self):
        self.make(["Titanic.mkv"])
        r0 = self.load(entry("Titanic", "Titanic", 1953, tmdb_id=16535))
        self.assertEqual(r0["disputed"], 0)
        s = self.sugg({"id": 597, "title": "Titanic", "year": 1997})
        self.assertEqual((s["tmdb_state"], s["auto_ok"], s["folder"]), ("dispute", False, "Titanic (1953)"))
        self.assertEqual((s["tmdb_id"], s["alt"]["tmdb_id"], s["alt"]["folder"]), (16535, 597, "Titanic (1997)"))
        p, = self.app.autofix_proposals()
        self.assertEqual(p["status"], "check")
        self.assertIn("Titanic (1997)", p["reason"])
        self.assertEqual(self.app.scanner.renames_info()["disputed"], 1)

    def test_ambiguous_tmdb_is_resolved_by_list(self):
        self.make(["101 Dalmatiner.mkv"])
        self.load(entry("101 Dalmatiner", "101 Dalmatiner", 1961))
        s = self.sugg({"id": 2, "title": "101 Dalmatiner", "year": 1996, "confidence": 0.7, "ambiguous": [
            {"id": 2, "title": "101 Dalmatiner", "original_title": "101 Dalmatians", "year": 1996},
            {"id": 1, "title": "101 Dalmatiner", "original_title": "One Hundred and One Dalmatians", "year": 1961}]})
        self.assertEqual((s["tmdb_state"], s["tmdb_id"], s["year"]), ("ok", 1, 1961))

    def test_generic_name_needs_runtime(self):
        self.make(["title_t00.mkv"], duration=6000)
        e = entry("title_t00", "Titanic", 1997)
        self.assertEqual(self.load(e)["matched"], 0)
        self.assertEqual(self.load(dict(e, seconds=7000))["matched"], 0)
        self.assertEqual(self.load(dict(e, seconds=6002), dict(e, title="Alien", year=1979, seconds=7000))["matched"], 1)
        self.assertEqual(self.sugg()["title"], "Titanic")

    def test_different_runtime_needs_check(self):
        self.make(["wirr.mkv"], duration=6000)
        self.load(entry("wirr", "Titanic", 1997, seconds=9000))
        s = self.sugg()
        self.assertEqual((s["list_runtime"], s["auto_ok"]), ("other", False))

    def test_bad_files_rejected_and_list_kept(self):
        from kodimod.server import ApiError, api_renames_clear, api_renames_import
        self.make(["wirr.mkv"])
        self.load(entry("wirr", "Titanic", 1997))
        good = {"format": "plex-modifier-renames", "version": 1}
        for bad in (None, [], {"entries": []}, dict(good, entries=[{"title": "x"}]), dict(good, version=2, entries=[])):
            with self.assertRaises(ApiError):
                api_renames_import(self.app, None, {}, {"data": bad})
        self.assertEqual(self.sugg()["source"], "list")
        r = self.load(entry("wirr", "../../etc/x", 1997), entry("x", "Kein Jahr", None), "quatsch")
        self.assertEqual((r["entries"], r["skipped"]), (1, 2))
        self.assertNotIn("/", self.sugg()["folder"])
        # übersteht einen Neustart, Entfernen stellt den normalen Ablauf wieder her
        app = self.make([])
        self.assertEqual(app.scanner.renames_info()["matched"], 1)
        api_renames_clear(app, None, {}, {})
        self.assertIsNone(app.scanner.renames_info())
        self.assertNotEqual((app.scanner.items[0]["suggestion"] or {}).get("source"), "list")


if __name__ == "__main__":
    unittest.main()

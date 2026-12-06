"""Integrationstest: Fake-Bibliothek scannen, korrigieren und rückgängig machen."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

FILES = {
    "The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv": 1000,
    "The.Matrix.1999.1080p.BluRay.x264-GROUP.de.srt": 10,
    "Inception (2010)/Inception (2010).mkv": 2000,
    "Inception (2010)/poster.jpg": 10,
    "Avatar.2009.German.DL.1080p.BluRay/avatar-1080p.mkv": 3000,
    "Avatar.2009.German.DL.1080p.BluRay/avatar-sample.mkv": 30,
    "Avatar.2009.German.DL.1080p.BluRay/RARBG.txt": 5,
    "Avatar.2009.German.DL.1080p.BluRay/Subs/eng.srt": 5,
    "Pulp Fiction/Pulp Fiction.avi": 4000,
    "Sammlung/Aliens (1986)/Aliens.1986.mkv": 6000,
    "Mixed/Heat (1995).mkv": 7000,
    "Mixed/Ronin (1998).mkv": 8000,
    "VTS_01_1.VOB": 9000,
    "Kill Bill Vol 1 2003/cd1.avi": 10000,
    "Kill Bill Vol 1 2003/cd2.avi": 11000,
    "Inception.2010.720p.mkv": 12000,
    "Leer/info.txt": 3,
}


class FixerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lib = self.tmp / "Plex" / "Filme"
        for rel, size in FILES.items():
            p = self.lib / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x" * size)
        (self.tmp / "Plex" / "Serien" / "Show").mkdir(parents=True)
        (self.tmp / "Plex" / "Serien" / "Show" / "S01E01.mkv").write_bytes(b"y")
        os.environ["PLEXMOD_DATA"] = str(self.tmp / "data")
        os.environ["PLEXMOD_ROOT"] = str(self.tmp / "Plex")
        os.environ.pop("TMDB_API_KEY", None)
        from plexmod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.app.scanner.scan_now()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def items(self):
        return {(i["dir"] + "/" if i["dir"] else "") + i["primary"]: i for i in self.app.scanner.items}

    def files_now(self):
        return sorted(p.relative_to(self.lib).as_posix() for p in self.lib.rglob("*")
                      if p.is_file() and ".plexmod-trash" not in p.parts)

    def test_scan(self):
        self.assertEqual([p.name for p in self.app.config.library_roots()], ["Filme"])
        its = self.items()
        self.assertEqual(len(its), 10)  # Serien-Ordner wird nicht gescannt
        codes = lambda k: [i["code"] for i in its[k]["issues"]]  # noqa: E731
        self.assertIn("loose_file", codes("The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv"))
        self.assertIn("shared_folder", codes("Mixed/Heat (1995).mkv"))
        self.assertIn("no_year", codes("Pulp Fiction/Pulp Fiction.avi"))
        self.assertIn("unclear", codes("VTS_01_1.VOB"))
        self.assertIn("duplicate", codes("Inception.2010.720p.mkv"))
        self.assertEqual(its["Inception (2010)/Inception (2010).mkv"]["status"], "warn")  # nur Duplikat
        self.assertTrue(its["Inception.2010.720p.mkv"]["suggestion"]["conflict"])
        self.assertEqual([e["rel"] for e in self.app.scanner.empty_dirs], ["Leer"])

    def test_autofix_and_undo(self):
        from plexmod.server import api_autofix, api_autofix_apply, api_undo
        before = self.files_now()
        props = api_autofix(self.app, None, {}, {})["proposals"]
        ready = [p["id"] for p in props if p["status"] == "ready"]
        self.assertEqual(len(ready), 6)
        res = api_autofix_apply(self.app, None, {}, {"ids": ready, "trash_junk": True})
        self.assertTrue(res["ok"], res)
        after = self.files_now()
        for f in ["The Matrix (1999)/The Matrix (1999).mkv", "The Matrix (1999)/The Matrix (1999).de.srt",
                  "Avatar (2009)/Avatar (2009).mkv", "Avatar (2009)/Avatar (2009).eng.srt",
                  "Kill Bill Vol 1 (2003)/Kill Bill Vol 1 (2003) - pt1.avi",
                  "Heat (1995)/Heat (1995).mkv", "Ronin (1998)/Ronin (1998).mkv",
                  "Aliens (1986)/Aliens (1986).mkv"]:
            self.assertIn(f, after)
        self.assertFalse((self.lib / "Mixed").exists())
        self.assertFalse((self.lib / "Avatar (2009)" / "Subs").exists())
        self.assertNotIn("Avatar (2009)/RARBG.txt", after)  # im Papierkorb
        self.assertTrue((self.lib / ".plexmod-trash" / ".plexignore").exists())

        u = api_undo(self.app, None, {}, {"batch": res["batch"]})
        self.assertTrue(u["ok"], u)
        self.assertEqual(self.files_now(), before)

    def test_manual_plan(self):
        from plexmod.server import api_apply, api_plan
        it = self.items()["VTS_01_1.VOB"]
        plan = api_plan(self.app, None, {}, {"id": it["id"], "title": "Der Pate: Teil II", "year": 1974,
                                             "tmdb_id": 240, "id_tag": "tmdb"})
        self.assertEqual(plan["folder"], "Der Pate - Teil II (1974) {tmdb-240}")
        res = api_apply(self.app, None, {}, {"id": it["id"], "title": "Der Pate: Teil II", "year": 1974,
                                             "id_tag": "none"})
        self.assertTrue(res["ok"])
        self.assertIn("Der Pate - Teil II (1974)/Der Pate - Teil II (1974).VOB", self.files_now())

    def test_target_exists(self):
        from plexmod.server import ApiError, api_plan
        it = self.items()["Inception.2010.720p.mkv"]
        with self.assertRaises(ApiError):
            api_plan(self.app, None, {}, {"id": it["id"], "title": "Inception", "year": 2010})

    def test_path_escape_rejected(self):
        plan = {"item": None, "library": str(self.lib),
                "ops": [{"op": "move", "src": str(self.lib / "VTS_01_1.VOB"), "dst": str(self.tmp / "evil.VOB")}]}
        batch = self.app.fixer.apply([plan], "test")
        self.assertTrue(batch["errors"])
        self.assertTrue((self.lib / "VTS_01_1.VOB").exists())


class TmdbMatchTest(unittest.TestCase):
    def test_best_match(self):
        from plexmod.tmdb import Tmdb

        class Cfg(dict):
            def __getitem__(self, k):
                return self.get(k)

        t = Tmdb(Path(tempfile.mkdtemp()), Cfg(tmdb_api_key="x", tmdb_language="de-DE"))
        t._request = lambda path, params: {"results": [
            {"id": 603, "title": "Matrix", "original_title": "The Matrix", "release_date": "1999-03-30",
             "popularity": 80},
            {"id": 604, "title": "Matrix Reloaded", "original_title": "The Matrix Reloaded",
             "release_date": "2003-05-15", "popularity": 60},
        ]}
        m = t.best_match("The Matrix", 1999)
        self.assertEqual(m["id"], 603)
        self.assertGreaterEqual(m["confidence"], 0.9)
        m = t.best_match("Matrix Reloaded", 2003)
        self.assertEqual(m["id"], 604)


if __name__ == "__main__":
    unittest.main()

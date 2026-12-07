"""Zielordner existiert schon: mit Film -> Duplikat, ohne Film -> Dateien hineinverschieben."""
import os
import shutil
import tempfile
import unittest
from pathlib import Path


class TargetExistsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lib = self.tmp / "Plex" / "Filme"
        os.environ["PLEXMOD_DATA"] = str(self.tmp / "data")
        os.environ["PLEXMOD_ROOT"] = str(self.tmp / "Plex")
        os.environ.pop("TMDB_API_KEY", None)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, files):
        for rel in files:
            p = self.lib / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        from plexmod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.app.scanner.scan_now()
        return {i["dir"]: i for i in self.app.scanner.items}

    def match(self, it, year):
        self.app.scanner.set_match(it, {"id": 254470, "title": "Honig im Kopf", "original_title": "Honig im Kopf",
                                        "year": year, "confidence": 0.88})

    def test_target_with_film_is_duplicate(self):
        its = self.make(["Honig im Kopf/Honig im Kopf.mkv", "Honig im Kopf (2014)/Honig im Kopf (2014).mkv"])
        self.match(its["Honig im Kopf"], 2014)
        dups = self.app.scanner.duplicates
        self.assertEqual(len(dups), 1)
        self.assertEqual(set(dups[0]["items"]), {its["Honig im Kopf"]["id"], its["Honig im Kopf (2014)"]["id"]})

    def test_target_without_film_is_merged(self):
        from plexmod.server import api_apply, api_plan, api_undo
        its = self.make(["Honig im Kopf/Honig im Kopf.mkv", "Honig im Kopf/poster.jpg",
                         "Honig im Kopf (2014)/folder.jpg"])
        it = its["Honig im Kopf"]
        req = {"id": it["id"], "title": "Honig im Kopf", "year": 2014, "id_tag": "none"}
        plan = api_plan(self.app, None, {}, req)
        self.assertTrue(plan["warnings"])
        res = api_apply(self.app, None, {}, req)
        self.assertTrue(res["ok"], res)
        files = sorted(p.relative_to(self.lib).as_posix() for p in self.lib.rglob("*")
                       if p.is_file() and ".plexmod-trash" not in p.parts)
        self.assertEqual(files, ["Honig im Kopf (2014)/Honig im Kopf (2014).mkv",
                                 "Honig im Kopf (2014)/folder.jpg", "Honig im Kopf (2014)/poster.jpg"])
        self.assertFalse((self.lib / "Honig im Kopf").exists())  # alter Ordner aufgeräumt
        self.assertTrue(api_undo(self.app, None, {}, {"batch": res["batch"]})["ok"])
        self.assertTrue((self.lib / "Honig im Kopf" / "Honig im Kopf.mkv").exists())


class MergeGroupsTest(TargetExistsTest):
    def test_overlapping_groups_are_one(self):
        # 3 Kopien: zwei per Titel+Jahr gleich, die dritte nur per TMDB-Treffer -> eine Gruppe, nicht zwei
        its = self.make(["Die Tribute von Panem - Mockingjay Teil 2 (2015)/Die Tribute von Panem - Mockingjay Teil 2 (2015).mkv",
                         "Die.Tribute.von.Panem.Mockingjay.Teil.2.HQX (2015)/Die.Tribute.von.Panem.Mockingjay.Teil.2.HQX (2015).mkv",
                         "Die Tribute von Panem - The Hunger Games Mockingjay Teil 2 (2015)/x.mkv"])
        m = {"id": 131634, "title": "Die Tribute von Panem - Mockingjay Teil 2", "original_title": "The Hunger Games: Mockingjay - Part 2",
             "year": 2015, "confidence": 0.95}
        for i, it in enumerate(its.values()):
            # eine Kopie nur mit 85 % -> per TMDB nur 2 verbunden, per Zielordner aber alle 3
            self.app.scanner.set_match(it, dict(m, confidence=0.85 if i == 2 else 0.95))
        dups = self.app.scanner.duplicates
        self.assertEqual(len(dups), 1, dups)
        self.assertEqual(len(dups[0]["items"]), 3)


if __name__ == "__main__":
    unittest.main()

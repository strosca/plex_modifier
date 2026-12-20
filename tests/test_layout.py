"""Ablageformate: bauen, erkennen, umsortieren und zurück."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from kodimod import kodi
from kodimod.layout import PRESETS, STANDARD, Layout, LayoutError, get, letter


class FormatTest(unittest.TestCase):
    def test_render(self):
        kw = dict(titel="Star Wars: Episode IV", jahr=1977, edition="Director's Cut", id="{tmdb=11}")
        n = "Star Wars - Episode IV (1977) - Director's Cut {tmdb=11}"
        self.assertEqual(get(STANDARD).render(**kw), (n, n))
        self.assertEqual(get(PRESETS["letter"][2]).render(**kw), (f"S/{n}", n))
        self.assertEqual(get(PRESETS["decade"][2]).render(titel="Alien", jahr=1979), ("1970er/Alien (1979)", "Alien (1979)"))
        self.assertEqual(get(PRESETS["flat"][2]).render(titel="Alien", jahr=1979), ("", "Alien (1979)"))
        own = Layout("{jahr}/{original} ({jahr})/{titel} ({jahr})< [{auflösung}]>")
        self.assertEqual(own.render(titel="Matrix", original="The Matrix", jahr=1999, aufloesung="1080p"),
                         ("1999/The Matrix (1999)", "Matrix (1999) [1080p]"))

    def test_letter(self):
        for t, c in {"Das Boot": "B", "The Matrix": "M", "Über uns": "U", "300": "0-9", "Der": "D", "...": "0-9"}.items():
            self.assertEqual(letter(t), c, t)

    def test_every_preset_recognises_its_own_names(self):
        fmts = [p[2] for p in PRESETS.values()] + [
            "{jahr} - {titel}< [{edition}]>/{jahr} - {titel}< [{edition}]>",
            "Spielfilme/{jahrzehnt}/{titel} ({jahr})/{titel} ({jahr})< [{aufloesung}]>",
            "{buchstabe}/{original} ({jahr})/{original} ({jahr})< {id}>"]
        for f in fmts:
            lay = Layout(f)
            for t, o, y, e in (("Das Boot", "The Boat", 1981, "Extended"), ("Star Wars - Episode IV", None, 1977, None),
                               ("2001 (Odyssee)", None, 1968, "Open Matte"), ("Charlotte's Web", "Z", 2006, None)):
                for i in (None, "{tmdb=1}"):
                    d, s = lay.render(titel=t, original=o, jahr=y, edition=e, id=i, aufloesung="1080p")
                    self.assertTrue(lay.conforms(d, s), (f, d, s))
                    self.assertTrue(lay.conforms(d, s + " - pt2"), (f, d, s))
                    self.assertFalse(lay.conforms(d + "x", s), (f, d, s))

    def test_rejects_other_names(self):
        s = get(STANDARD)
        self.assertFalse(s.conforms("Avatar (2009) {edition-Extended}", "Avatar (2009) {edition-Extended}"))  # Plex
        self.assertFalse(s.conforms("Avatar (2009) - German 1080p", "Avatar (2009) - German 1080p"))
        self.assertFalse(s.conforms("Avatar (2009)", "Avatar (2010)"))
        self.assertFalse(s.conforms("Avatar (2009) - Extended", "Avatar (2009)"))
        self.assertTrue(s.conforms("Avatar (2009) {tmdb=1}", "Avatar (2009)"))
        self.assertFalse(get(PRESETS["letter"][2]).conforms("B/Avatar (2009)", "Avatar (2009)"))

    def test_invalid(self):
        for f in ("", "{titel}", "{titel}/{titel} ({jahr})", "{foo} {titel} ({jahr})", "{titel} ({jahr", "a//{titel} ({jahr})",
                  "{titel} ({jahr}) {id}", "../{titel} ({jahr})", ".x/{titel} ({jahr})", "{titel}: {jahr}", "Extras/{titel} ({jahr})",
                  "Serien/{titel} ({jahr})", "{jahr} {titel}< - {edition}>", "<{edition}>/{titel} ({jahr})",
                  "{titel} ({jahr})/CD/{titel} ({jahr})", "<<{id}>>{titel} ({jahr})", "a\\{titel} ({jahr})"):
            with self.assertRaises(LayoutError, msg=f):
                Layout(f)


class SwitchTest(unittest.TestCase):
    FILES = ["Das Boot (1981)/Das Boot (1981).mkv", "Das Boot (1981)/Das Boot (1981).de.srt", "Das Boot (1981)/poster.jpg",
             "Das Boot (1981)/movie.nfo", "Alien (1979)/Alien (1979) - pt1.avi", "Alien (1979)/Alien (1979) - pt2.avi",
             "Heat (1995)/Heat (1995).mkv", "Heat (1995)/Extras/Making of.mkv"]

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lib = self.tmp / "M" / "Filme"
        for f in self.FILES:
            (self.lib / f).parent.mkdir(parents=True, exist_ok=True)
            (self.lib / f).write_bytes(f.encode())
        os.environ.update(KODIMOD_DATA=str(self.tmp / "data"), KODIMOD_ROOT=str(self.tmp / "M"))
        os.environ.pop("TMDB_API_KEY", None)
        from kodimod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.app.scanner.scan_now()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def now(self):
        return sorted(p.relative_to(self.lib).as_posix() for p in self.lib.rglob("*") if p.is_file())

    def switch(self, layout, custom=""):
        self.app.config.update({"layout": layout, "layout_custom": custom})
        self.app.scanner.scan_now()

    def fix_all(self):
        from kodimod.server import api_autofix, api_autofix_apply
        props = api_autofix(self.app, None, {}, {})["proposals"]
        self.assertEqual({p["status"] for p in props}, {"ready"}, props)
        r = api_autofix_apply(self.app, None, {}, {"ids": [p["id"] for p in props]})
        self.assertTrue(r["ok"], r)
        self.assertEqual([i["primary"] for i in self.app.scanner.items if i["needs_fix"]], [])
        return r["batch"]

    def test_clean_library_has_no_problems(self):
        self.assertEqual([i["issues"] for i in self.app.scanner.items if i["needs_fix"]], [])

    def test_letter_and_back(self):
        before = self.now()
        self.switch("letter")
        self.fix_all()
        self.assertIn("B/Das Boot (1981)/poster.jpg", self.now())
        self.assertIn("H/Heat (1995)/Extras/Making of.mkv", self.now())
        self.switch("decade")
        self.fix_all()
        self.assertIn("1980er/Das Boot (1981)/Das Boot (1981).de.srt", self.now())
        self.assertFalse((self.lib / "B").exists())
        self.switch("standard")
        self.fix_all()
        self.assertEqual(self.now(), before)
        self.assertFalse((self.lib / "1980er").exists())

    def test_undo_letter(self):
        from kodimod.server import api_undo
        before = self.now()
        self.switch("letter")
        self.assertTrue(api_undo(self.app, None, {}, {"batch": self.fix_all()})["ok"])
        self.assertEqual(self.now(), before)
        self.assertFalse((self.lib / "A").exists())

    def test_flat_and_back(self):
        from kodimod.server import api_undo
        before = self.now()
        self.switch("flat")
        b = self.fix_all()
        for f in ("Das Boot (1981).mkv", "Das Boot (1981).de.srt", "Das Boot (1981)-poster.jpg", "Das Boot (1981).nfo",
                  "Alien (1979) - pt2.avi", "Heat (1995).mkv", "Heat (1995)/Extras/Making of.mkv"):
            self.assertIn(f, self.now())
        self.assertFalse((self.lib / "Das Boot (1981)").exists())
        self.assertTrue(api_undo(self.app, None, {}, {"batch": b})["ok"])
        self.assertEqual(self.now(), before)
        self.switch("flat")
        self.fix_all()
        self.switch("standard")
        self.fix_all()
        self.assertIn("Das Boot (1981)/Das Boot (1981).mkv", self.now())
        self.assertIn("Das Boot (1981)/Das Boot (1981)-poster.jpg", self.now())
        self.assertIn("Alien (1979)/Alien (1979) - pt1.avi", self.now())

    def test_flat_never_overwrites(self):
        (self.lib / "Heat (1995).mkv").write_bytes(b"andere Kopie")
        self.switch("flat")
        it = next(i for i in self.app.scanner.items if i["dir"] == "Heat (1995)")
        self.assertTrue(it["suggestion"]["conflict"])
        from kodimod.server import ApiError, api_plan
        with self.assertRaises(ApiError):
            api_plan(self.app, None, {}, {"id": it["id"], "title": "Heat", "year": 1995})
        self.assertIn("duplicate", [x["code"] for x in it["issues"]])

    def test_custom_flat_by_letter_single_film(self):
        self.switch("custom", "{buchstabe}/{titel} ({jahr})")
        self.fix_all()
        self.assertIn("B/Das Boot (1981).mkv", self.now())   # einziger Film in "B": kein Filmordner

    def test_preview_changes_nothing(self):
        from kodimod.server import api_layout_preview, api_settings_save, ApiError
        before = self.now()
        r = api_layout_preview(self.app, None, {}, {"layout": "letter", "id_tag": "tmdb"})
        self.assertEqual((r["ok"], r["movies"], r["fit"]), (True, 3, 0))
        self.assertEqual(r["samples"][0], "M/Matrix (1999) {tmdb=603}/Matrix (1999) {tmdb=603}.mkv")
        self.assertIn({"from": "Das Boot (1981)/Das Boot (1981).mkv", "to": "B/Das Boot (1981)/Das Boot (1981).mkv"}, r["mine"])
        self.assertEqual(api_layout_preview(self.app, None, {}, {"layout": "standard"})["fit"], 3)
        self.assertFalse(api_layout_preview(self.app, None, {}, {"layout": "custom", "custom": "{titel}"})["ok"])
        with self.assertRaises(ApiError):
            api_settings_save(self.app, None, {}, {"settings": {"layout": "custom", "layout_custom": "{titel}"}})
        self.assertEqual((self.now(), self.app.config["layout"]), (before, "standard"))

    def test_export_from_flat(self):
        from kodimod.server import api_apply, api_renames_export
        (self.lib / "kraut 7.mkv").write_bytes(b"x")
        (self.lib / "rueben 8.mkv").write_bytes(b"y")
        self.switch("flat")
        self.fix_all_names = {"kraut 7.mkv": ("Titanic", 1997), "rueben 8.mkv": ("Ronin", 1998)}
        for old, (t, y) in self.fix_all_names.items():
            it = next(i for i in self.app.scanner.items if i["primary"] == old)
            self.assertTrue(api_apply(self.app, None, {}, {"id": it["id"], "title": t, "year": y})["ok"])
        e = {x["title"]: x for x in api_renames_export(self.app, None, {}, {})["entries"]}
        self.assertEqual({k: v["old_files"] for k, v in e.items()}, {"Titanic": ["kraut 7"], "Ronin": ["rueben 8"]})


class KodiTest(unittest.TestCase):
    def test_update(self):
        seen = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                ok = self.headers.get("Authorization") == "Basic a29kaTpwdw=="
                seen.append((self.path, body["method"]))
                res = {"name": "Kodi", "version": {"major": 21, "minor": 2}} if "Get" in body["method"] else "OK"
                out = json.dumps({"result": res}).encode()
                self.send_response(200 if ok else 401)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        url = f"127.0.0.1:{srv.server_port}/"
        self.assertEqual(kodi.check(url, "kodi", "pw"), "Kodi 21.2")
        kodi.update_library(url, "kodi", "pw", clean=True)
        self.assertEqual([m for _, m in seen[1:]], ["VideoLibrary.Clean", "VideoLibrary.Scan"])
        self.assertEqual({p for p, _ in seen}, {"/jsonrpc"})
        with self.assertRaisesRegex(kodi.KodiError, "401"):
            kodi.check(url, "kodi", "falsch")
        srv.shutdown()
        srv.server_close()
        with self.assertRaisesRegex(kodi.KodiError, "nicht erreichbar"):
            kodi.check(url, "kodi", "pw")


if __name__ == "__main__":
    unittest.main()

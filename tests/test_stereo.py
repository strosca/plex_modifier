"""3D-Filme: erkennen, kennzeichnen, nichts verlieren, nicht unnötig bemängeln."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from kodimod import naming as N
from kodimod import quality as Q
from kodimod import stereo as S
from kodimod.layout import PRESETS, STANDARD, Layout, LayoutError, get


class NameTest(unittest.TestCase):
    def test_detect(self):
        for name, title, label in [
                ("Avatar.2009.3D.HSBS.German.1080p", "Avatar", "3D HSBS"), ("Avatar.3D.2009.1080p.H-SBS", "Avatar", "3D HSBS"),
                ("Gravity 2013 3D Half-OU", "Gravity", "3D HTAB"), ("Gravity.2013.BluRay.3D.HOU.x264", "Gravity", "3D HTAB"),
                ("Tron.Legacy.2010.3DSBS", "Tron Legacy", "3D SBS"), ("Avatar [3D] [Half-SBS] (2009)", "Avatar", "3D HSBS"),
                ("Avatar.2009.BluRay3D.MVC", "Avatar", "3D MVC"), ("Life of Pi (2012) (3D SBS)", "Life of Pi", "3D SBS"),
                ("Avatar (2009) - Extended - 3D TAB", "Avatar", "3D TAB"), ("Avatar (2009) - 3D", "Avatar", "3D"),
                ("Step Up 3D (2010)", "Step Up 3D", None), ("The Tab (2010)", "The Tab", None),
                ("SBS News 2019", "SBS News", None), ("Ou est la main (2010)", "Ou est la main", None)]:
            p = N.parse_name(name + ".mkv")
            self.assertEqual((p["title"], p["stereo"]), (title, label), name)
        self.assertTrue(N.parse_name("Step Up 3D (2010).mkv")["stereo_maybe"])

    def test_probe(self):
        p = lambda **k: (S.from_probe(k) or {}).get("label")  # noqa: E731
        self.assertEqual(p(width=1920, height=1080, side_data_list=[{"side_data_type": "Stereo 3D", "type": "side by side"}]), "3D HSBS")
        self.assertEqual(p(width=3840, height=1080, tags={"stereo_mode": "left_right"}), "3D SBS")
        self.assertEqual(p(width=1920, height=800, tags={"STEREO_MODE": "top_bottom"}), "3D HTAB")
        self.assertEqual(p(width=1920, height=1080, tags={"stereo_mode": "block_lr"}), "3D MVC")
        self.assertEqual((p(width=3840, height=1080), p(width=1920, height=2160)), ("3D SBS", "3D TAB"))
        for w, h in ((1920, 1080), (3840, 1600), (3840, 2160), (1920, 800), (1440, 1080), (720, 576)):
            self.assertIsNone(p(width=w, height=h, tags={"stereo_mode": "mono"}), (w, h))

    def test_every_format_is_visible_to_kodi(self):
        fmts = [p[2] for p in PRESETS.values()] + ["{jahr} - {titel}< [{edition}]>/{jahr} - {titel}< [{edition}]>",
                                                   "{titel} ({jahr})/{titel} ({jahr})< [{aufloesung}]>< {id}>",
                                                   "{titel} ({jahr})/{jahr} {titel}<.{3d}>< {id}>"]
        for f in fmts:
            lay = Layout(f)
            for label in S.LABELS:
                d, s = lay.render(titel="Step Up 3D", jahr=2010, edition="Extended", id="{tmdb=1}", aufloesung="1080p", stereo=label)
                self.assertTrue(S.understood(s, label), (f, s))
                self.assertTrue(lay.conforms(d, s), (f, d, s))
                self.assertEqual(S.canon(lay.match_file(s)["3d"]), label, (f, s))
                if "SBS" in label:
                    self.assertTrue(S.KODI_3D.search(s + ".mkv") and S.KODI_SBS.search(s + ".mkv"), s)
        self.assertEqual(get(STANDARD).render(titel="Avatar", jahr=2009, stereo="3D HSBS")[1], "Avatar (2009) - 3D HSBS")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "braucht ffmpeg")
    def test_real_files(self):
        from kodimod.mediainfo import MediaInfo
        tmp = Path(tempfile.mkdtemp())
        m = MediaInfo(tmp)
        for name, size, args, want in (
                ("a.mkv", "320x180", [], None), ("b.mkv", "320x180", ["-x264-params", "frame-packing=3"], "3D HSBS"),
                ("c.mp4", "320x180", ["-x264-params", "frame-packing=4"], "3D HTAB"),
                ("d.mkv", "320x180", ["-metadata:s:v", "stereo_mode=block_lr"], "3D MVC")):
            r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc=s={size}:r=24:d=1", "-c:v", "libx264",
                                "-preset", "ultrafast", *args, str(tmp / name)], capture_output=True)
            if r.returncode:
                self.skipTest("ffmpeg ohne x264")
            self.assertEqual((m._probe(tmp / name)["stereo"] or {}).get("label"), want, name)
        shutil.rmtree(tmp, ignore_errors=True)

    def test_brackets_rejected(self):
        for f in ("{titel} ({jahr})< [{3d}]>", "{titel} ({jahr})< {3d}><[{aufloesung}]>", "{titel} ({jahr}) {3d}"):
            with self.assertRaises(LayoutError, msg=f):
                Layout(f)

    def test_quality(self):
        self.assertEqual(Q.resolution_label(3840, 1080, "3D SBS"), "1080p")   # zwei Full-HD-Bilder, kein 4K
        self.assertEqual(Q.resolution_label(1920, 2160, "3D TAB"), "1080p")
        self.assertEqual(Q.resolution_label(3840, 2160), "2160p")
        m = {"width": 1920, "height": 1080, "bitrate": 12_000_000, "vcodec": "h264"}
        half, full = Q.rate(m, 0, "3D HSBS"), Q.rate(dict(m, width=3840), 0, "3D SBS")
        self.assertLess(half["score"], full["score"])


class LibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.lib = self.tmp / "M" / "Filme"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, *files, **cfg):
        for f in files:
            (self.lib / f).parent.mkdir(parents=True, exist_ok=True)
            (self.lib / f).write_bytes(f.encode())
        os.environ.update(KODIMOD_DATA=str(self.tmp / "data"), KODIMOD_ROOT=str(self.tmp / "M"))
        os.environ.pop("TMDB_API_KEY", None)
        from kodimod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.app.config.update(cfg)
        self.app.scanner.scan_now()
        return {i["primary"]: i for i in self.app.scanner.items}

    def codes(self, it):
        return [i["code"] for i in it["issues"]]

    def now(self):
        return sorted(p.relative_to(self.lib).as_posix() for p in self.lib.rglob("*") if p.is_file())

    def fix(self):
        from kodimod.server import api_autofix, api_autofix_apply
        r = api_autofix_apply(self.app, None, {}, {"ids": [p["id"] for p in api_autofix(self.app, None, {}, {})["proposals"]]})
        self.assertTrue(r["ok"], r)
        self.assertEqual([(i["primary"], self.codes(i)) for i in self.app.scanner.items if i["needs_fix"]], [])

    def test_names_kodi_understands_are_no_problem(self):
        its = self.make("Avatar (2009) - 3D HSBS/Avatar (2009) - 3D HSBS.mkv", "Hugo (2011)/Hugo (2011).3D.HTAB.mkv",
                        "Gravity (2013)/Gravity (2013).mkv", "Gravity (2013)/Gravity (2013) - 3D SBS.mkv",
                        "Tron (2010) - 3D MVC/Tron (2010) - 3D MVC.mkv", "Step Up 3D (2010)/Step Up 3D (2010).mkv")
        self.assertEqual({k: self.codes(i) for k, i in its.items() if i["issues"]}, {})
        self.assertEqual({i["parsed"]["title"]: i["stereo"] for i in its.values()},
                         {"Avatar": "3D HSBS", "Hugo": "3D HTAB", "Gravity": "2D + 3D", "Tron": "3D MVC", "Step Up 3D": None})

    def test_autofix_keeps_3d_and_separates_2d(self):
        self.make("Avatar.2009.3D.Half-OU.German.1080p.mkv", "Avatar.2009.German.1080p.mkv", "kram/Hugo.2011.3D.H-SBS.x264-A.mkv",
                  "Pi.2012.3D.German.1080p.mkv", "Pi.2012.3D.German.1080p.de.srt")
        self.assertEqual(self.app.scanner.duplicates, [])
        self.fix()
        self.assertEqual(self.now(), [
            "Avatar (2009) - 3D HTAB/Avatar (2009) - 3D HTAB.mkv", "Avatar (2009)/Avatar (2009).mkv",
            "Hugo (2011) - 3D HSBS/Hugo (2011) - 3D HSBS.mkv", "Pi (2012) - 3D/Pi (2012) - 3D.de.srt", "Pi (2012) - 3D/Pi (2012) - 3D.mkv"])
        self.assertEqual([self.codes(i) for i in self.app.scanner.items if i["stereo"] == "3D"], [["stereo_kind"]])  # nur Hinweis

    def test_survives_every_format_switch(self):
        first = ["Avatar (2009) - 3D HSBS/Avatar (2009) - 3D HSBS.mkv", "Avatar (2009)/Avatar (2009).mkv",
                 "Pi (2012) - 3D/Pi (2012) - 3D.mkv", "Tron (2010) - 3D MVC/Tron (2010) - 3D MVC.mkv"]
        self.make(*first)
        for lay, custom in (("flat", ""), ("custom", "{jahr}/{titel} ({jahr})/{titel} ({jahr})"),
                            ("custom", "{jahr} {titel}/{jahr} {titel}<.{3d}>"), ("custom", "{jahr} - {titel}"), ("letter", ""), ("standard", "")):
            self.app.config.update({"layout": lay, "layout_custom": custom})
            self.app.scanner.scan_now()
            self.fix()
            names = [f.rsplit("/", 1)[-1] for f in self.now()]
            self.assertEqual([sum(x in f for f in names) for x in ("3D HSBS", "3D MVC", "3D")], [1, 1, 3], names)
        self.assertEqual(self.now(), first)

    def test_2d_and_3d_in_one_folder_keep_their_names(self):
        its = self.make("Avatar.2009.x264-A/Avatar.2009.x264-A.mkv", "Avatar.2009.x264-A/Avatar.2009.3D.HSBS.mkv")
        self.assertEqual(len(its), 1)
        self.fix()
        self.assertEqual(self.now(), ["Avatar (2009)/Avatar (2009) - 3D HSBS.mkv", "Avatar (2009)/Avatar (2009).mkv"])

    def test_choice_by_hand_is_remembered(self):
        from kodimod.server import ApiError, api_apply, api_plan
        it, = self.make("Pi (2012) - 3D/Pi (2012) - 3D.mkv").values()
        req = {"id": it["id"], "title": "Pi", "year": 2012}
        self.assertTrue(api_plan(self.app, None, {}, req)["noop"])
        with self.assertRaises(ApiError):
            api_plan(self.app, None, {}, dict(req, stereo="../x"))
        self.assertTrue(api_apply(self.app, None, {}, dict(req, stereo="3D"))["noop"])   # "unbekannt" ist in Ordnung
        self.assertEqual(self.codes(it), [])
        self.assertTrue(api_apply(self.app, None, {}, dict(req, stereo="3D HTAB"))["ok"])
        self.assertEqual(self.now(), ["Pi (2012) - 3D HTAB/Pi (2012) - 3D HTAB.mkv"])
        it, = self.app.scanner.items
        self.assertTrue(api_apply(self.app, None, {}, dict(req, id=it["id"], stereo="none"))["ok"])
        self.assertEqual(self.now(), ["Pi (2012)/Pi (2012).mkv"])
        it, = self.make().values()   # Neustart
        self.assertEqual((it["stereo"], self.codes(it)), (None, []))

    def test_embedded_info_needs_no_name(self):
        it, = self.make("Pi (2012)/Pi (2012).mkv").values()
        f = it["files"][0]
        f["media"] = {"width": 1920, "height": 1080, "stereo": {"label": "3D HSBS", "embedded": True}}
        self.app.scanner._evaluate(it)
        self.assertEqual((it["stereo"], self.codes(it)), ("3D HSBS", []))
        f["media"]["stereo"] = {"label": "3D SBS", "embedded": False}   # nur an den Maßen erkannt: Kodi braucht den Namen
        self.app.scanner._evaluate(it)
        self.assertEqual((self.codes(it), it["suggestion"]["folder"]), (["stereo_tag"], "Pi (2012) - 3D SBS"))

    def test_3d_in_title_is_decided_by_tmdb(self):
        its = self.make("Step.Up.3D.2010.x264.mkv", "Avatar.3D.2009.x264.mkv")
        m = dict(confidence=.95, original_title="")
        a, b = its["Step.Up.3D.2010.x264.mkv"], its["Avatar.3D.2009.x264.mkv"]
        self.assertIn("Avatar", b["parsed"]["alt_titles"])
        self.app.scanner.set_match(a, dict(m, id=1, title="Step Up 3D", year=2010))
        self.app.scanner.set_match(b, dict(m, id=2, title="Avatar", year=2009))
        self.assertEqual(a["suggestion"]["folder"], "Step Up 3D (2010)")
        self.assertEqual(b["suggestion"]["folder"], "Avatar (2009) - 3D")   # Angabe geht nicht verloren


if __name__ == "__main__":
    unittest.main()

"""Windows/Linux-Unterschiede, mehrere Platten, Start als echtes Programm."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

from kodimod import folders as F
from kodimod import system

ROOT = Path(__file__).resolve().parent.parent


class SystemTest(unittest.TestCase):
    def test_windows_paths(self):
        for raw, want in {"D:\\": "D:\\", "d:": "d:\\", "E:/Filme/": "E:\\Filme", '"E:\\Meine Filme"': "E:\\Meine Filme",
                          "\\\\nas\\filme\\": "\\\\nas\\filme\\", "": ""}.items():
            self.assertEqual(system.normalize_path(raw, windows=True), want, raw)

    @unittest.skipIf(system.WINDOWS, "nur Linux")
    def test_linux_paths(self):
        for raw, want in {"mnt/hdd1/": "/mnt/hdd1", "/": "/", " '/a b' ": "/a b"}.items():
            self.assertEqual(system.normalize_path(raw, windows=False), want, raw)

    def test_rename_waits_for_locked_file(self):
        calls, real = [], os.rename

        def fake(a, b):
            calls.append(a)
            if len(calls) < 3:
                raise PermissionError(13, "gesperrt")
        os.rename = fake
        try:
            system.rename(Path("a"), Path("b"), windows=True)
            self.assertEqual(len(calls), 3)
            calls.clear()
            with self.assertRaises(PermissionError):
                system.rename(Path("a"), Path("b"), windows=False)
            os.rename = lambda a, b: (_ for _ in ()).throw(PermissionError(13, "gesperrt"))
            with self.assertRaisesRegex(PermissionError, "geöffnet"):
                system.rename(Path("a"), Path("b"), windows=True, wait=0)
        finally:
            os.rename = real

    @unittest.skipUnless(system.WINDOWS, "nur Windows")
    def test_real_lock_on_windows(self):
        d = Path(tempfile.mkdtemp())
        (d / "film").mkdir()
        (d / "film" / "a.mkv").write_bytes(b"x")
        with open(d / "film" / "a.mkv", "rb"):
            with self.assertRaises(PermissionError):
                system.rename(d / "film" / "a.mkv", d / "film" / "b.mkv", wait=0.3)
        system.rename(d / "film", d / "Film (2000)")
        self.assertTrue((d / "Film (2000)" / "a.mkv").exists())
        shutil.rmtree(d, ignore_errors=True)


class DisksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp()))
        for f in ("hdd1/Filme/Heat (1995)/Heat (1995).mkv", "hdd1/Serien/Show/S01E01.mkv", "hdd2/heat.1995.1080p.mkv",
                  "hdd2/Ronin.1998.mkv"):
            p = self.tmp / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        os.environ.update(KODIMOD_DATA=str(self.tmp / "data"), KODIMOD_ROOT=str(self.tmp / "nix"))
        os.environ.pop("TMDB_API_KEY", None)
        from kodimod.server import App
        self.app = App()
        self.app.media.ffprobe = None
        self.a, self.b = str(self.tmp / "hdd1" / "Filme"), str(self.tmp / "hdd2")
        self.app.config.update({"libraries": [self.a, self.b]})
        self.app.scanner.scan_now()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_duplicates_across_disks_stay_on_their_disk(self):
        from kodimod.server import api_autofix, api_autofix_apply, api_undo
        dup, = self.app.scanner.duplicates
        self.assertEqual({self.app.scanner.by_id[i]["library"] for i in dup["items"]}, {self.a, self.b})
        r = api_autofix_apply(self.app, None, {}, {"ids": [p["id"] for p in api_autofix(self.app, None, {}, {})["proposals"]]})
        self.assertTrue(r["ok"], r)
        self.assertTrue((self.tmp / "hdd2" / "Heat (1995)" / "Heat (1995).mkv").exists())
        self.assertTrue(api_undo(self.app, None, {}, {"batch": r["batch"]})["ok"])
        self.assertTrue((self.tmp / "hdd2" / "heat.1995.1080p.mkv").exists())

    def test_missing_disk_is_reported_and_kodi_not_cleaned(self):
        import kodimod.server as srv
        self.assertEqual([(f["state"], f["movies"]) for f in self.app.scanner.folders()], [("ok", 1), ("ok", 2)])
        os.rename(self.tmp / "hdd2", self.tmp / "weg")
        self.app.scanner.scan_now()
        f = self.app.scanner.folders()[1]
        self.assertEqual((f["state"], f["movies"], f["before"]), ("missing", 0, 2))
        (self.tmp / "hdd2").mkdir()   # Linux: Einhängepunkt da, Platte nicht
        self.app.scanner.scan_now()
        self.assertEqual(self.app.scanner.folders()[1]["state"], "empty")
        self.app.config.update({"kodi_url": "x", "kodi_clean": True})
        seen, real = [], srv.update_library
        srv.update_library = lambda *a: seen.append(a[3])
        try:
            self.app.kodi_update()
            os.rmdir(self.tmp / "hdd2")
            os.rename(self.tmp / "weg", self.tmp / "hdd2")
            self.app.scanner.scan_now()
            self.app.kodi_update()
        finally:
            srv.update_library = real
        self.assertEqual(seen, [False, True])

    def test_choose_folders(self):
        r = F.check_new(str(self.tmp / "hdd1"), [])
        self.assertEqual(r["paths"], [self.a])   # "Filme" auf der Platte, "Serien" bleibt draußen
        self.assertEqual(F.check_new(self.b, [self.a])["paths"], [self.b])
        for path, have in ((self.a, [self.a]), (str(self.tmp / "hdd1" / "Filme" / "Heat (1995)"), [self.a]),
                           (str(self.tmp / "gibtsnicht"), [])):
            with self.assertRaises(F.FolderError, msg=path):
                F.check_new(path, have)
        b = F.browse(str(self.tmp / "hdd1"))
        self.assertEqual([d["name"] for d in b["dirs"]], ["Filme", "Serien"])
        self.assertEqual(b["parent"], str(self.tmp))
        self.assertTrue(F.browse("")["dirs"])
        from kodimod.server import ApiError, api_settings_save
        with self.assertRaises(ApiError):
            api_settings_save(self.app, None, {}, {"settings": {"libraries": [self.a, str(self.tmp / "hdd1")]}})


class StartTest(unittest.TestCase):
    def test_start_py_runs_and_detects_second_start(self):
        tmp = Path(tempfile.mkdtemp())
        env = {k: v for k, v in os.environ.items() if not k.startswith("KODIMOD_") and k not in ("DISPLAY", "WAYLAND_DISPLAY")}
        env.update(KODIMOD_DATA=str(tmp), KODIMOD_PORT="8933", KODIMOD_BIND="127.0.0.1", PYTHONIOENCODING="utf-8", BROWSER="none")
        cmd = [sys.executable, "-c", "import runpy,webbrowser; webbrowser.open=lambda *a: True; "
               f"runpy.run_path({str(ROOT / 'start.py')!r}, run_name='__main__')"]
        p = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            for _ in range(60):
                try:
                    with urllib.request.urlopen("http://127.0.0.1:8933/api/state", timeout=2) as r:
                        st = json.load(r)
                    break
                except OSError:
                    time.sleep(0.25)
            else:
                p.kill()
                self.fail(p.stdout.read().decode("utf-8", "replace"))
            self.assertEqual(st["capabilities"]["system"], system.NAME)
            self.assertEqual(st["folders"], [] if not Path("/Medien").is_dir() else st["folders"])
            with urllib.request.urlopen("http://127.0.0.1:8933/app.js", timeout=5) as r:
                self.assertIn("javascript", r.headers["Content-Type"])
            again = subprocess.run(cmd, env=env, capture_output=True, timeout=30)
            self.assertIn("läuft schon", again.stdout.decode("utf-8", "replace"))
        finally:
            p.kill()
            p.wait()
            p.stdout.close()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

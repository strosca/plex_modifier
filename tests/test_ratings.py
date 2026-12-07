"""IMDb-/Rotten-Tomatoes-Bewertungen über OMDb (simuliert)."""
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from plexmod.ratings import LimitReached, Ratings, parse_omdb

OMDB = {
    "Title": "Inception", "imdbRating": "8.8", "imdbVotes": "2,612,345", "Metascore": "74",
    "Ratings": [{"Source": "Internet Movie Database", "Value": "8.8/10"},
                {"Source": "Rotten Tomatoes", "Value": "87%"}, {"Source": "Metacritic", "Value": "74/100"}],
    "imdbID": "tt1375666", "Response": "True",
}


class ParseTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_omdb(OMDB), {"imdb": 8.8, "imdb_votes": 2612345, "rt": 87, "metascore": 74})

    def test_missing_values(self):
        r = parse_omdb({"imdbRating": "N/A", "imdbVotes": "N/A", "Metascore": "N/A", "Ratings": []})
        self.assertEqual(r, {"imdb": None, "imdb_votes": None, "rt": None, "metascore": None})


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        lib = self.tmp / "Plex" / "Filme"
        for n in ["Inception (2010)", "Unbekannt (2001)"]:
            (lib / n).mkdir(parents=True)
            (lib / n / (n + ".mkv")).write_bytes(b"x")
        os.environ.update(PLEXMOD_DATA=str(self.tmp / "data"), PLEXMOD_ROOT=str(self.tmp / "Plex"),
                          TMDB_API_KEY="x", OMDB_API_KEY="y")

    def tearDown(self):
        for k in ("TMDB_API_KEY", "OMDB_API_KEY"):
            os.environ.pop(k, None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_scan_to_ratings(self):
        from plexmod.server import App
        app = App()
        app.media.ffprobe = None

        def tmdb_fake(path, params):
            if path == "/movie/27205":
                return {"id": 27205, "title": "Inception", "original_title": "Inception",
                        "release_date": "2010-07-15", "imdb_id": "tt1375666", "runtime": 148}
            if "inception" in params.get("query", "").lower():
                return {"results": [{"id": 27205, "title": "Inception", "original_title": "Inception",
                                     "release_date": "2010-07-15", "popularity": 80}]}
            return {"results": []}

        omdb_calls = []

        def omdb_fake(imdb_id):
            omdb_calls.append(imdb_id)
            entry = dict(parse_omdb(OMDB), ts=time.time())
            app.ratings._cache[imdb_id] = entry
            return entry

        app.tmdb._request = tmdb_fake
        app.ratings.fetch = omdb_fake
        app.scanner.scan_now()
        for t in (app.scanner._enrich_thread, app.scanner._ratings_thread):
            deadline = time.time() + 10
            while time.time() < deadline and (t is None or t.is_alive()):
                time.sleep(0.05)
                t = t or app.scanner._ratings_thread
        sums = {app.scanner.summary(i)["title"]: app.scanner.summary(i) for i in app.scanner.items}
        inc = sums["Inception"]
        self.assertEqual((inc["imdb"], inc["rt"], inc["imdb_id"]), (8.8, 87, "tt1375666"))
        self.assertIsNone(sums["Unbekannt"]["imdb"])
        self.assertEqual(omdb_calls, ["tt1375666"])

        # zweiter Lauf: aus dem Cache, keine neue OMDb-Anfrage
        app.scanner._ratings_run()
        self.assertEqual(omdb_calls, ["tt1375666"])

    def test_daily_limit(self):
        class Cfg(dict):
            def __getitem__(self, k):
                return self.get(k)

        r = Ratings(self.tmp, Cfg(omdb_api_key="y"))
        r.blocked_until = time.time() + 3600
        with self.assertRaises(LimitReached):
            r.fetch("tt1375666")
        self.assertTrue(r.needs_fetch("tt1375666"))


if __name__ == "__main__":
    unittest.main()

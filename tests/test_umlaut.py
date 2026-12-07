"""Umlaute: 'Baerenbrueder' soll bei TMDB als 'Bärenbrüder' gefunden werden."""
import tempfile
import unittest
from pathlib import Path

from plexmod.naming import normalize_for_compare, similarity, umlaut_variant
from plexmod.tmdb import Tmdb


class UmlautTests(unittest.TestCase):
    def test_variant(self):
        self.assertEqual(umlaut_variant("Baerenbrueder"), "Bärenbrüder")
        self.assertEqual(umlaut_variant("Die Schoene und das Biest"), "Die Schöne und das Biest")
        self.assertEqual(umlaut_variant("Aerger im Paradies"), "Ärger im Paradies")
        self.assertEqual(umlaut_variant("Quest"), None)  # "qu" bleibt
        self.assertIsNone(umlaut_variant("Bärenbrüder"))  # hat schon Umlaute
        self.assertIsNone(umlaut_variant("Matrix"))

    def test_compare(self):
        self.assertEqual(normalize_for_compare("Bärenbrüder"), normalize_for_compare("Baerenbrueder"))
        self.assertEqual(similarity("Baerenbrueder", "Bärenbrüder"), 1.0)
        self.assertEqual(similarity("Die fabelhafte Welt der Amelie", "Die fabelhafte Welt der Amélie"), 1.0)
        self.assertEqual(similarity("Strasse", "Straße"), 1.0)

    def test_tmdb_finds_umlaut_title(self):
        movies = [{"id": 10009, "title": "Bärenbrüder", "original_title": "Brother Bear",
                   "release_date": "2003-10-23", "popularity": 20}]
        calls = []

        def fake(path, params):
            calls.append(params["query"])
            # wie TMDB: ae/ue findet den Umlaut-Titel nicht
            return {"results": [m for m in movies if params["query"].lower() in m["title"].lower()]}

        t = Tmdb(Path(tempfile.mkdtemp()), {"tmdb_api_key": "x", "tmdb_language": "de-DE"})
        t._request = fake
        self.assertEqual([r["title"] for r in t.search("Baerenbrueder")], ["Bärenbrüder"])
        m = t.best_match("Baerenbrueder", 2003)
        self.assertEqual(m["id"], 10009)
        self.assertGreaterEqual(m["confidence"], 0.9)
        self.assertIn("Bärenbrüder", calls)


class VariantTests(unittest.TestCase):
    def test_variants(self):
        from plexmod.naming import query_variants
        self.assertEqual(query_variants("Leroy und Stitch")[0], "Leroy & Stitch")
        self.assertIn("Fast and Furious 7", query_variants("Fast & Furious 7"))
        self.assertIn("Rocky II", query_variants("Rocky 2"))
        self.assertIn("Bambi 2", query_variants("Bambi 2 - Der Herr der Wälder"))
        self.assertIn("Harry Potter 2", query_variants("Harry Potter Teil 2"))
        self.assertIn("Der weiße Hai", query_variants("Der weisse Hai"))
        self.assertEqual(query_variants("Matrix"), [])

    def test_compare(self):
        self.assertEqual(similarity("Leroy und Stitch", "Leroy & Stitch"), 1.0)
        self.assertEqual(similarity("Fast and Furious", "Fast & Furious"), 1.0)
        self.assertGreaterEqual(similarity("Spiderman", "Spider-Man"), 0.95)
        self.assertEqual(similarity("Der weisse Hai", "Der weiße Hai"), 1.0)

    def test_tmdb_and_variant(self):
        calls = []

        def fake(path, params):
            calls.append(params["query"])
            m = {"id": 11544, "title": "Leroy & Stitch", "original_title": "Leroy & Stitch",
                 "release_date": "2006-06-23", "popularity": 15}
            return {"results": [m] if "&" in params["query"] else []}  # wie TMDB: "und" findet nichts

        t = Tmdb(Path(tempfile.mkdtemp()), {"tmdb_api_key": "x", "tmdb_language": "de-DE"})
        t._request = fake
        self.assertEqual([r["title"] for r in t.search("Leroy und Stitch")], ["Leroy & Stitch"])
        m = t.best_match("Leroy und Stitch", None)
        self.assertEqual(m["id"], 11544)
        self.assertGreaterEqual(m["confidence"], 0.85)

    def test_exact_hit_stops_early(self):
        calls = []

        def fake(path, params):
            calls.append(params["query"])
            return {"results": [{"id": 1, "title": "Fast & Furious 7", "original_title": "Furious 7",
                                 "release_date": "2015-04-01", "popularity": 50}]}

        t = Tmdb(Path(tempfile.mkdtemp()), {"tmdb_api_key": "x", "tmdb_language": "de-DE"})
        t._request = fake
        t.best_match("Fast & Furious 7", None)  # ohne Jahr: trotzdem nur eine Anfrage
        self.assertEqual(calls, ["Fast & Furious 7"])


class TypoTests(unittest.TestCase):
    MOVIES = [
        {"id": 11319, "title": "Bernard und Bianca - Die Mäusepolizei", "original_title": "The Rescuers",
         "release_date": "1977-06-22", "popularity": 30, "runtime": 77},
        {"id": 11135, "title": "Bernard und Bianca im Känguruland", "original_title": "The Rescuers Down Under",
         "release_date": "1990-11-16", "popularity": 20, "runtime": 77},
        {"id": 5, "title": "Bianca", "original_title": "Bianca", "release_date": "1984-01-01", "popularity": 2},
    ]

    def fake(self, path, params):
        if path.startswith("/movie/"):
            return next(m for m in self.MOVIES if m["id"] == int(path.split("/")[-1]))
        # wie TMDB: alle Suchwörter müssen im Titel vorkommen
        words = params["query"].lower().split()
        return {"results": [m for m in self.MOVIES if all(w in m["title"].lower() for w in words)]}

    def tmdb(self):
        t = Tmdb(Path(tempfile.mkdtemp()), {"tmdb_api_key": "x", "tmdb_language": "de-DE"})
        t._request = self.fake
        return t

    def test_dialog_search_typo(self):
        res = self.tmdb().search("Bernhard und Bianca")
        self.assertEqual(res[0]["id"], 11319)

    def test_best_match_typo(self):
        m = self.tmdb().best_match("Bernhard und Bianca", None, duration=77 * 60)
        self.assertEqual(m["id"], 11319)
        self.assertGreaterEqual(m["confidence"], 0.8)


class NumberTests(unittest.TestCase):
    def test_compare(self):
        from plexmod.naming import number_variant
        self.assertEqual(similarity("Oceans 11", "Ocean's Eleven"), 1.0)
        self.assertEqual(similarity("Zwei Asse trumpfen auf", "2 Asse trumpfen auf"), 1.0)
        self.assertLess(similarity("Oceans 11", "Ocean's 7-11"), 0.95)
        self.assertEqual(number_variant("Oceans 11"), "Oceans Eleven")
        self.assertIsNone(number_variant("Blade Runner 2049"))
        self.assertIsNone(number_variant("101 Dalmatiner"))

    def test_tmdb_prefers_written_number(self):
        movies = {
            161: {"id": 161, "title": "Ocean's Eleven", "original_title": "Ocean's Eleven",
                  "release_date": "2001-12-07", "popularity": 40, "runtime": 116},
            299: {"id": 299, "title": "Frankie und seine Spießgesellen", "original_title": "Ocean's 11",
                  "release_date": "1960-08-10", "popularity": 10, "runtime": 127},
            73: {"id": 73, "title": "Ocean's 7-11", "original_title": "Ocean's 7-11",
                 "release_date": "2008-01-01", "popularity": 1, "runtime": 90},
        }

        def fake(path, params):
            if path.startswith("/movie/"):
                return movies[int(path.split("/")[-1])]
            q = params["query"].lower()
            # wie bei TMDB: "Oceans 11" findet nur "7-11", "Oceans Eleven" die richtigen
            if "11" in q:
                return {"results": [movies[73]]}
            return {"results": [movies[161], movies[299]] if "eleven" in q else []}

        t = Tmdb(Path(tempfile.mkdtemp()), {"tmdb_api_key": "x", "tmdb_language": "de-DE"})
        t._request = fake
        m = t.best_match("Oceans 11", None, duration=117 * 60)  # Datei 1 h 57 min
        self.assertEqual(m["id"], 161)


if __name__ == "__main__":
    unittest.main()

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


if __name__ == "__main__":
    unittest.main()

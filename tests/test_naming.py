import unittest

from plexmod import naming as N


class ParseTests(unittest.TestCase):
    def check(self, name, title, year, **kw):
        p = N.parse_name(name)
        self.assertEqual(p["title"], title, name)
        self.assertEqual(p["year"], year, name)
        for k, v in kw.items():
            self.assertEqual(p[k], v, f"{name}: {k}")

    def test_release_names(self):
        self.check("The.Matrix.1999.1080p.BluRay.x264-GROUP.mkv", "The Matrix", 1999, resolution="1080p", junk=True)
        self.check("Blade.Runner.2049.2017.German.DL.2160p.UHD.mkv", "Blade Runner 2049", 2017, resolution="2160p")
        self.check("[ www.site.org ] Inception 2010 720p.mkv", "Inception", 2010)
        self.check("1917.2019.German.1080p.mkv", "1917", 2019)
        self.check("2001 A Space Odyssey 1968.avi", "2001 A Space Odyssey", 1968)

    def test_plex_names(self):
        self.check("Blade Runner 2049 (2017).mkv", "Blade Runner 2049", 2017, junk=False)
        self.check("Der Herr der Ringe - Die Gefährten (2001) {tmdb-120}.mkv",
                   "Der Herr der Ringe - Die Gefährten", 2001, tmdb="120")
        self.check("Mr. & Mrs. Smith (2005).mkv", "Mr. & Mrs. Smith", 2005)
        self.check("Rocky II (1979) - pt1.mkv", "Rocky II", 1979, part=1)
        self.check("Avatar (2009) {edition-Extended}.mkv", "Avatar", 2009, edition="Extended")

    def test_editions(self):
        self.check("alien.directors.cut.1979.mkv", "Alien", 1979, edition="Director's Cut")
        self.check("Avatar.Extended.Collectors.Edition.2009.German.DL.1080p.mkv", "Avatar", 2009, edition="Extended")
        self.check("Extended Family (2020).mkv", "Extended Family", 2020, edition=None)

    def test_unclear(self):
        for t in ["VTS 01 1", "a8f3c2d19e0b", "Movie", "", "Video 3", "Neuer Ordner"]:
            self.assertTrue(N.is_unclear_title(t), t)
        for t in ["1917", "300", "Alien", "Up"]:
            self.assertFalse(N.is_unclear_title(t), t)

    def test_checks(self):
        self.assertEqual(N.check_folder_name("The Matrix (1999)"), [])
        self.assertEqual(N.check_folder_name("Avatar (2009) {tmdb-19995} {edition-Extended}"), [])
        self.assertIn("folder_format", N.check_folder_name("The.Matrix.1999"))
        self.assertIn("folder_format", N.check_folder_name("Pulp Fiction"))
        self.assertEqual(N.check_file_name("The Matrix (1999) - pt1.mkv", "The Matrix (1999) {tmdb-603}"), [])
        self.assertEqual(N.check_file_name("Matrix.mkv", "The Matrix (1999)"), ["file_mismatch"])

    def test_similarity_sequels_and_subtitles(self):
        self.assertEqual(N.similarity("Bambi 2", "Bambi II"), 1.0)
        self.assertEqual(N.similarity("Rocky 3", "Rocky III"), 1.0)
        self.assertGreaterEqual(N.similarity("Bambi 2", "Bambi 2 - Der Herr der Wälder"), 0.9)
        self.assertGreaterEqual(N.similarity("Shrek 2", "Shrek 2: Der tollkühne Held kehrt zurück"), 0.9)
        self.assertLess(N.similarity("Bambi 2", "Bambi"), 0.9)
        self.assertLess(N.similarity("Matrix", "Matrix Reloaded"), 0.8)

    def test_build(self):
        self.assertEqual(N.build_folder_name("Star Wars: Episode IV", 1977, "Director's Cut", "tmdb-11"),
                         "Star Wars - Episode IV (1977) {tmdb-11} {edition-Director's Cut}")
        self.assertEqual(N.sanitize_title('What? "Now" / Then.'), "What 'Now' - Then")
        self.assertEqual(N.subtitle_suffix("The.Matrix.1999.German.forced.srt", "x"), ".german.forced")
        self.assertEqual(N.subtitle_suffix("The Matrix (1999).de.srt", "The Matrix (1999)"), ".de")


if __name__ == "__main__":
    unittest.main()

"""Laufzeit aus ffprobe-Ausgaben und Neu-Abgleich, wenn die Laufzeit nachkommt."""
import unittest

from plexmod.mediainfo import extract_duration, parse_hms
from plexmod.scanner import Scanner


class DurationTests(unittest.TestCase):
    def test_format_duration(self):
        self.assertEqual(extract_duration({"format": {"duration": "4763.4"}}), 4763)

    def test_mkv_tag_fallback(self):
        # MKV ohne Container-Laufzeit, nur Spur-Tag DURATION
        data = {"format": {}, "streams": [
            {"codec_type": "video", "tags": {"DURATION": "01:19:23.123000000"}},
            {"codec_type": "audio", "tags": {"DURATION-eng": "01:19:20.000000000"}},
        ]}
        self.assertEqual(extract_duration(data), 79 * 60 + 23)

    def test_stream_duration_fallback(self):
        data = {"format": {"duration": "N/A"}, "streams": [{"duration": "600.5"}]}
        self.assertEqual(extract_duration(data), 600)

    def test_nothing(self):
        self.assertEqual(extract_duration({"format": {}, "streams": [{"tags": {}}]}), 0)
        self.assertEqual(parse_hms("kaputt"), 0.0)

    def test_match_stale(self):
        amb = {"duration": 4763, "match": {"confidence": 0.7, "ambiguous": [{}, {}]}}
        self.assertTrue(Scanner._match_stale(amb))
        # schon mit Laufzeit ermittelt -> nicht erneut
        amb["match"]["with_duration"] = True
        self.assertFalse(Scanner._match_stale(amb))
        # sicherer Treffer bleibt
        self.assertFalse(Scanner._match_stale({"duration": 4763, "match": {"confidence": 0.95}}))
        # ohne Laufzeit nichts zu tun
        self.assertFalse(Scanner._match_stale({"match": {"confidence": 0.6}}))


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concert_alert.matching import Matcher  # noqa: E402

ARTISTS = [{"name": n} for n in ["Steve Vai", "Pond", "Tim Akkerman", "Tim Akkerman & The Ivy League",
                                 "Angus & Julia Stone", "Mø", "Sigur Rós"]]


class MatchingTest(unittest.TestCase):
    def setUp(self):
        self.m = Matcher(ARTISTS, {"Residentie Orkest plays Vai": "Steve Vai"})

    def name(self, s):
        a, how = self.m.match(s)
        return (a["name"], how) if a else None

    def test_prefix_with_separator(self):
        self.assertEqual(self.name("STEVE VAI & RESIDENTIE ORKEST"), ("Steve Vai", "prefix"))
        self.assertEqual(self.name("Steve Vai (live with orchestra)"), ("Steve Vai", "prefix"))
        self.assertEqual(self.name("Steve Vai - Inviolate Tour"), ("Steve Vai", "prefix"))
        self.assertEqual(self.name("Steve Vai met Metropole Orkest"), ("Steve Vai", "prefix"))

    def test_no_match_without_separator(self):
        self.assertIsNone(self.name("Pond Lake"))
        self.assertIsNone(self.name("Steve Vaillant"))
        self.assertIsNone(self.name("Mø & friends"))  # 'mø' too short for prefix rule

    def test_exact_and_longest_prefix(self):
        self.assertEqual(self.name("Angus & Julia Stone"), ("Angus & Julia Stone", "exact"))
        self.assertEqual(self.name("SIGUR ROS"), ("Sigur Rós", "exact"))
        self.assertEqual(self.name("TIM AKKERMAN & THE IVY LEAGUE"), ("Tim Akkerman & The Ivy League", "exact"))
        self.assertEqual(self.name("Tim Akkerman & The Ivy League + strings"),
                         ("Tim Akkerman & The Ivy League", "prefix"))

    def test_alias(self):
        self.assertEqual(self.name("RESIDENTIE ORKEST PLAYS VAI"), ("Steve Vai", "alias"))


if __name__ == "__main__":
    unittest.main()

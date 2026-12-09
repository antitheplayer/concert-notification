"""Regressions found in the first live days (Dec 2026)."""
import os
import sys
import tempfile
import unittest
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concert_alert import http  # noqa: E402
from concert_alert.venues import common, doornroosje  # noqa: E402

DR = "https://www.doornroosje.nl/event/"


class DoornroosjeVariants(unittest.TestCase):
    def test_reordered_attributes_and_extra_whitespace(self):
        page = ('<h2 data-x="1" class="c-program__month mb-4">\n december 2026 \n</h2>'
                '<a class="c-program__item js-open-overlay" data-id="9" href="' + DR + 'belle-sebastian/">'
                '<div class="c-program__date" aria-hidden="true">\n<span>di</span> <span> 08 </span> <span>Dec.</span></div>'
                '<span class="c-program__title--main">Belle &amp; Sebastian</span></a>')
        items = doornroosje.listing_items(page, date(2026, 12, 7))
        self.assertEqual([(i["id"], i["date"]) for i in items], [("belle-sebastian", "2026-12-08")])

    def test_no_month_header_infers_year(self):
        page = ('<a href="' + DR + 'max-cooper/" class="c-program__item"><div class="c-program__date"><span>vr</span>'
                '<span>16</span><span>apr</span></div><span class="c-program__title--main">Max Cooper</span></a>'
                '<a href="' + DR + 'xmas/" class="c-program__item"><div class="c-program__date"><span>vr</span>'
                '<span>18</span><span>dec</span></div><span class="c-program__title--main">Xmas</span></a>')
        items = doornroosje.listing_items(page, date(2026, 12, 9))
        self.assertEqual({i["id"]: i["date"] for i in items}, {"max-cooper": "2027-04-16", "xmas": "2026-12-18"})


class EmptyListingAlarm(unittest.TestCase):
    def test_saves_copy_and_keeps_last_five(self):
        old = os.getcwd()
        os.chdir(tempfile.mkdtemp())
        try:
            for i in range(7):
                common.check_listing("doornroosje", f"<title>Even geduld</title>{i}", 0)
                common.check_listing("doornroosje", "fine", 3)  # non-empty: nothing saved
            files = sorted(Path("debug").glob("doornroosje-*.html"))
            self.assertLessEqual(len(files), 5)
            self.assertTrue(files)
        finally:
            os.chdir(old)


class TimeoutRetry(unittest.TestCase):
    def test_read_timeout_is_retried(self):
        calls = []

        class Resp:
            headers = type("H", (), {"get_content_charset": staticmethod(lambda: "utf-8")})()
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b"ok"

        def flaky(req, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise TimeoutError("The read operation timed out")
            return Resp()

        orig, sleep = urllib.request.urlopen, http.time.sleep
        urllib.request.urlopen, http.time.sleep = flaky, lambda s: None
        try:
            self.assertEqual(http.request_text("https://example.org"), "ok")
        finally:
            urllib.request.urlopen, http.time.sleep = orig, sleep
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()

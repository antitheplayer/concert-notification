"""Paradiso scraper tests. Fixtures are real JSON-LD captured from paradiso.nl (Dec 2026),
plus a few synthetic events (marked) to exercise reminders and the stop condition.

    python -m unittest discover -s tests -v
"""
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from concert_alert import config, http, pipeline  # noqa: E402
from concert_alert.db import DB  # noqa: E402
from concert_alert.notify import Notifier  # noqa: E402
from concert_alert.venues import paradiso  # noqa: E402
from concert_alert.venues.common import names_from_title  # noqa: E402

AMS = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


def ld_page(obj: dict) -> str:
    return ('<html><head><title>x</title><script type="application/ld+json">'
            + json.dumps(obj, ensure_ascii=False) + "</script></head><body>…</body></html>")


def loc(name):
    return {"@type": "Place", "name": name, "address": {
        "@type": "PostalAddress", "streetAddress": "Weteringschans 6-8", "addressLocality": "Amsterdam",
        "postalCode": "1017 SG", "addressRegion": "NH", "addressCountry": "NL"}}


def event(name, start, venue="Paradiso", performers=None, availability="InStock", valid_from=None, eid=""):
    obj = {"@context": "https://schema.org", "@type": "Event", "name": name, "startDate": start,
           "eventStatus": "https://schema.org/EventScheduled", "location": loc(venue),
           "url": f"https://www.paradiso.nl/en/program/x/{eid}",
           "offers": {"@type": "Offer", "url": "https://tickets.paradiso.nl/abc", "price": 20,
                      "priceCurrency": "EUR", "availability": f"https://schema.org/{availability}",
                      "validFrom": valid_from or "2026-03-06T09:00:00+00:00"}}
    if performers is not None:
        obj["performer"] = [{"@type": "PerformingGroup", "name": p} for p in performers]
    return obj


# Sitemap order = event date, newest first (as on the real site).
PAGES = {
    # real: no performer[] -> title fallback
    "2956522": event("Mula", "2027-12-16T18:30:00+01:00", valid_from="2026-11-25T09:00:00+00:00", eid="2956522"),
    # real
    "2959116": event("Cloudy June - Berlin Melancholia Tour", "2027-12-02T18:30:00+01:00",
                     performers=["Cloudy June"], valid_from="2026-12-02T14:00:00+00:00", eid="2959116"),
    # synthetic: sale opens tomorrow 10:00 local -> reminder
    "2999001": event("Pond", "2027-06-06T18:30:00+02:00", performers=["Pond"],
                     valid_from="2026-12-08T09:00:00+00:00", eid="2999001"),
    # real: other room, starts 20:30 local
    "2830365": event("Kids With Buns", "2026-12-07T19:30:00+01:00", venue="Bitterzoet",
                     performers=["Kids With Buns"], eid="2830365"),
    # real: sold out
    "2932710": event("Lelo - 19:30", "2026-12-07T18:30:00+01:00", performers=["Lelo"],
                     availability="SoldOut", valid_from="2026-09-18T08:00:00+00:00", eid="2932710"),
}
PAST_IDS = [str(2800000 + i) for i in range(20)]  # synthetic past events
for i, pid in enumerate(PAST_IDS):
    d = (NOW - timedelta(days=i + 1)).strftime("%Y-%m-%d")
    PAGES[pid] = event(f"Old Band {i}", f"{d}T19:00:00+01:00", performers=[f"Old Band {i}"], eid=pid)

ORDER = list(PAGES)  # dict order: upcoming (desc) then past


def sitemap_file(ids):
    urls = "".join(
        f"<url><loc>https://www.paradiso.nl/programma/x/{i}</loc><lastmod>2026-12-01T00:00:00+01:00</lastmod>"
        f'<xhtml:link href="https://www.paradiso.nl/en/program/x/{i}" hreflang="en" rel="alternate"/>'
        f'<xhtml:link href="https://www.paradiso.nl/programma/x/{i}" hreflang="nl" rel="alternate"/></url>'
        for i in ids)
    return f'<?xml version="1.0"?><urlset>{urls}</urlset>'


class FakeWeb:
    def __init__(self):
        self.calls = []

    def text(self, url, **kw):
        self.calls.append(url)
        if url == paradiso.SITEMAP_INDEX:
            return ("<sitemapindex><sitemap><loc>https://www.paradiso.nl/sitemap/event_2.xml</loc></sitemap>"
                    "<sitemap><loc>https://www.paradiso.nl/sitemap/event_1.xml</loc></sitemap>"
                    "<sitemap><loc>https://www.paradiso.nl/sitemap/newsArticle_1.xml</loc></sitemap></sitemapindex>")
        if url.endswith("/sitemap/event_1.xml"):
            return sitemap_file(ORDER)
        if url.endswith("/sitemap/event_2.xml"):
            return sitemap_file(["1000"])
        eid = url.rstrip("/").split("/")[-1]
        return ld_page(PAGES[eid])

    def json(self, method, url, *, params=None, **kw):
        if url.endswith("/me/top/artists"):
            names = ["Mula", "Kids With Buns", "Cloudy June", "Lelo", "Pond"]
            return {"items": [{"id": f"sp{n.replace(' ', '')}", "name": n} for n in names]}
        if url.endswith("/me/tracks"):
            return {"items": [], "next": None}
        if url.endswith("/me/following"):
            return {"artists": {"items": [], "cursors": {}, "next": None}}
        raise AssertionError(url)

    def page_fetches(self):
        return [c for c in self.calls if "/program/" in c]


class ParsingTests(unittest.TestCase):
    def test_start_time_fix(self):
        # Page says "Starts 19:30" (winter) / "Main programme 20:30" (summer)
        w = datetime.fromisoformat(paradiso.fix_start("2026-12-07T18:30:00+01:00")).astimezone(AMS)
        s = datetime.fromisoformat(paradiso.fix_start("2027-04-13T18:30:00+02:00")).astimezone(AMS)
        self.assertEqual((w.hour, w.minute), (19, 30))
        self.assertEqual((s.hour, s.minute), (20, 30))

    def test_names_from_title(self):
        self.assertEqual(names_from_title("Bente + Brittneysgat"), ["Bente", "Brittneysgat"])
        self.assertEqual(names_from_title("Lelo - 19:30"), ["Lelo"])
        self.assertEqual(names_from_title("Cloudy June - Berlin Melancholia Tour"), ["Cloudy June"])
        self.assertEqual(names_from_title("Charlotte Sands: Satellite Tour UK & EUROPE 2027"),
                         ["Charlotte Sands"])
        self.assertEqual(names_from_title("Angus & Julia Stone"), ["Angus & Julia Stone"])

    def test_parse_real_page(self):
        ev = paradiso.parse_event(ld_page(PAGES["2932710"]), "2932710", "u")
        self.assertEqual((ev.performers, ev.status, ev.venue, ev.city), (["Lelo"], "soldout", "Paradiso", "Amsterdam"))
        self.assertIsNotNone(ev.lat)


class ParadisoPipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "config.toml").write_text(
            (Path(__file__).resolve().parents[1] / "config.example.toml").read_text())
        (self.tmp / "spotify_token.json").write_text(json.dumps(
            {"access_token": "x", "refresh_token": "y", "expires_at": time.time() + 3600}))
        self.cfg = config.load(self.tmp / "config.toml")
        self.cfg.ticketmaster_api_key = ""      # Ticketmaster off: venues only
        self.cfg.venues = ["paradiso"]
        self.web = FakeWeb()
        self._orig = (http.request_json, http.request_text, paradiso.REQUEST_DELAY_S)
        http.request_json, http.request_text = self.web.json, self.web.text
        paradiso.REQUEST_DELAY_S = 0
        self.db = DB(self.cfg.db_path)

    def tearDown(self):
        http.request_json, http.request_text, paradiso.REQUEST_DELAY_S = self._orig
        self.db.close()

    def test_runs(self):
        n1 = Notifier(self.cfg, dry_run=True)
        s1 = pipeline.run(self.cfg, self.db, n1, now=NOW)
        shows = {r["artist"]: r for r in self.db.upcoming("2026-12-07")}
        self.assertEqual(set(shows), {"Mula", "Cloudy June", "Pond", "Kids With Buns", "Lelo"})
        self.assertEqual(shows["Kids With Buns"]["venue"], "Bitterzoet")
        self.assertEqual(shows["Kids With Buns"]["local_time"], "20:30:00")  # corrected from JSON-LD
        self.assertAlmostEqual(shows["Mula"]["distance_km"], 57, delta=5)     # Delft -> Amsterdam
        # stop condition: 5 upcoming + STOP_AFTER_PAST past pages, never reaches event_2.xml
        self.assertEqual(len(self.web.page_fetches()), 5 + paradiso.STOP_AFTER_PAST)
        self.assertFalse(any(c.endswith("event_2.xml") for c in self.web.calls))
        # digest + exactly one reminder (Pond); sold-out Lelo gets none
        self.assertEqual((s1["announced"], s1["reminders"]), (5, 1))
        self.assertIn("Pond: tickets in 21h", n1.sent[1]["title"])

        # second run an hour later: everything cached -> no page fetches, nothing new
        self.web.calls.clear()
        n2 = Notifier(self.cfg, dry_run=True)
        s2 = pipeline.run(self.cfg, self.db, n2, now=NOW + timedelta(hours=1))
        self.assertEqual(self.web.page_fetches(), [])
        self.assertEqual((s2["announced"], s2["reminders"]), (0, 0))

    def test_sold_out_message(self):
        # not a first run: individual announcements
        self.db.set_meta("events_checked_at", "2026-01-01T00:00:00+00:00")
        n = Notifier(self.cfg, dry_run=True)
        pipeline.run(self.cfg, self.db, n, now=NOW)
        lelo = next(m for m in n.sent if m["title"].startswith("Lelo"))
        self.assertIn("Sold out", lelo["message"])
        self.assertTrue(lelo["click"].startswith("https://www.paradiso.nl/"))


if __name__ == "__main__":
    unittest.main()


class LiveSnapshotTest(unittest.TestCase):
    """First 60 sitemap entries as served by paradiso.nl on 2026-12-07 (JSON-LD fields only)."""

    @classmethod
    def setUpClass(cls):
        rows = json.loads((Path(__file__).parent / "fixtures" / "paradiso_live_2026-12-07.json").read_text())
        cls.events = {}
        for eid, name, start, venue, city, perf, avail, valid, status in rows:
            obj = {"@context": "https://schema.org", "@type": "Event", "name": name, "startDate": start,
                   "eventStatus": f"https://schema.org/{status}",
                   "location": {"@type": "Place", "name": venue, "address": {"addressLocality": city,
                                                                             "addressCountry": "NL"}},
                   "offers": {"availability": f"https://schema.org/{avail}", "validFrom": valid}}
            if perf:
                obj["performer"] = [{"@type": "PerformingGroup", "name": p} for p in perf]
            cls.events[eid] = paradiso.parse_event(ld_page(obj), eid, f"u/{eid}")

    def test_all_parse_and_sorted_newest_first(self):
        starts = [e.start_utc for e in self.events.values()]
        self.assertTrue(all(starts))
        self.assertEqual(starts, sorted(starts, reverse=True))

    def test_incomplete_performer_lists_are_completed_from_title(self):
        self.assertEqual(self.events["2942205"].performers, ["Osees", "DMBQ"])
        self.assertEqual(self.events["2933871"].performers, ["Florence Road", "Heidi Curtis"])
        self.assertEqual(self.events["2959019"].performers, ["Chuck Prophet and his Cumbia Shoes"])
        self.assertEqual(self.events["2953331"].performers, ["Nep"])
        self.assertEqual(self.events["2960604"].performers, ["The Wailers"])  # em-dash title
        self.assertEqual(self.events["2958978"].performers, ["Angus & Julia Stone"])

    def test_times_and_status(self):
        pond = datetime.fromisoformat(self.events["2953783"].start_utc).astimezone(AMS)
        self.assertEqual((pond.date().isoformat(), pond.hour, pond.minute), ("2027-06-06", 20, 30))
        self.assertEqual(self.events["2950383"].status, "soldout")
        self.assertEqual(self.events["2961094"].sale_start, "2026-12-11T09:00:00+00:00")
        self.assertEqual({e.venue for e in self.events.values()},
                         {"Paradiso", "Tolhuistuin", "Bitterzoet", "Zonnehuis"})
        self.assertTrue(all(e.lat for e in self.events.values()))

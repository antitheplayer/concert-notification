"""Fixes from week 2 (Dec 2026): Doornroosje host variant, refresh bursts."""
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from concert_alert import http  # noqa: E402
from concert_alert.db import DB  # noqa: E402
from concert_alert.matching import Matcher  # noqa: E402
from concert_alert.venues import common, doornroosje, paradiso  # noqa: E402
from concert_alert.venues.common import VenueEvent  # noqa: E402
import test_paradiso as tp  # noqa: E402  (reuses its real Paradiso fixtures)

# Real fragment from the page served on 13 Dec 2026, when links had no "www." (images removed)
DR_NO_WWW = '<h2 class="c-program__month">december 2026</h2><div class="c-program__items"><a href="https://doornroosje.nl/event/rikas/" class="c-program__item  js-open-overlay "><div class="c-program__date"><span>zo</span><span>13</span><span>dec</span></div><div class="c-program__content"><h3 class="c-program__title "><span class="c-program__title--main">Rikas</span><span class="c-program__title--small">+ Yasmin Hass</span></h3><div class="c-program__status">Uitverkocht | resale tickets</div><div class="c-program__info-container"><div class="c-program__info c-program__info--subtitle">Zonnige mix van indiepop, jangle surf, funk & Latin-invloeden</div></div></div></a><a href="https://doornroosje.nl/event/haevn-9/" class="c-program__item  js-open-overlay "><div class="c-program__date"><span>di</span><span>15</span><span>dec</span></div><div class="c-program__content"><h3 class="c-program__title "><span class="c-program__title--main">HAEVN</span><span class="c-program__title--small">+ Alex Apolline</span></h3><div class="c-program__info-container"><div class="c-program__info">\n                                        De Vereeniging\n                                      </div><div class="c-program__info c-program__info--subtitle">Elektronische indiepop in De Vereeniging!</div></div></div></a></div></div></a>'


class DoornroosjeHostVariant(unittest.TestCase):
    def test_links_without_www(self):
        items = doornroosje.listing_items(DR_NO_WWW, date(2026, 12, 13))
        self.assertEqual([(i["id"], i["date"], i["performers"], i["status"]) for i in items][:1],
                         [("rikas", "2026-12-13", ["Rikas", "Yasmin Hass"], "soldout")])
        self.assertEqual(items[1]["id"], "haevn-9")


def cached_row(fetched_at, performers):
    ev = VenueEvent(source="x", event_id="1", url="u", title=performers[0], performers=performers,
                    start_utc="2027-06-01T18:00:00+00:00", venue="v", city="c", country="NL")
    return {"fetched_at": fetched_at.isoformat(), "data": ev.to_json()}


class RefreshPolicy(unittest.TestCase):
    NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)

    def test_rules(self):
        m = Matcher([{"name": "Mula"}])
        b = [25]
        f = lambda days, who: common.needs_refresh(cached_row(self.NOW - timedelta(days=days), [who]), self.NOW, m, b)  # noqa: E731
        self.assertFalse(f(2, "Mula"))           # fresh
        self.assertTrue(f(4, "Mula"))            # your artist: every 3 days
        self.assertFalse(f(4, "Somebody Else"))  # not yours: not after 3 days...
        self.assertTrue(f(31, "Somebody Else"))  # ...but after 30
        self.assertEqual(b, [24])

    def test_budget(self):
        b = [25]
        due = sum(common.needs_refresh(cached_row(self.NOW - timedelta(days=40), ["X"]), self.NOW,
                                       Matcher([{"name": "Mula"}]), b) for _ in range(100))
        self.assertEqual(due, 25)


class ParadisoNoBurst(unittest.TestCase):
    def test_only_your_artists_refetched_after_3_days(self):
        web = tp.FakeWeb()
        orig = (http.request_text, paradiso.REQUEST_DELAY_S)
        http.request_text, paradiso.REQUEST_DELAY_S = web.text, 0
        db = DB(Path(tempfile.mkdtemp()) / "c.db")
        try:
            t0 = tp.NOW - timedelta(days=4)
            paradiso.fetch_upcoming(db, t0)            # fills the cache 4 days ago
            web.calls.clear()
            evs = paradiso.fetch_upcoming(db, tp.NOW, matcher=Matcher([{"name": "Mula"}]))
        finally:
            http.request_text, paradiso.REQUEST_DELAY_S = orig
            db.close()
        refetched = [c.rsplit("/", 1)[-1] for c in web.page_fetches()]
        self.assertEqual(refetched, ["2956522"])        # only Mula's page, not all 5 upcoming
        self.assertEqual(len(evs), 5)


if __name__ == "__main__":
    unittest.main()

"""MOJO agenda. Fixture markup is real (mojo.nl/agenda, 2026-12-14), images stripped."""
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
from concert_alert.venues import mojo, paard  # noqa: E402

AMS = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 14, 16, 0, tzinfo=timezone.utc)


def item(day, mon, title, sub, href):
    return (f'<li class="c-agenda-item agenda-item--has-image" js-hook-inview data-inview-threshold="0.45"> '
            f'<a href="{href}" target="_blank" class="agenda-item__link"> <div class="agenda-item__content"> '
            f'<div class="agenda-item__date"> <span class="agenda-item__date-day">{day}</span> '
            f'<span class="agenda-item__date-month">{mon}</span> </div> <div class="agenda-item__text"> '
            f'<h3 class="agenda-item__title u-h5"> {title} </h3> <div class="agenda-item__subtitle u-text--small"> '
            f'{sub} </div> </div> <div class="agenda-item__actions"> <div class="agenda-item__label--link"> '
            f'Meer info op website van de locatie </div> </div> </div> <div class="agenda-item__image-wrapper"> '
            f'<figure/> </div> </a> </li>')


def pagination(cur, last):
    return (f'<nav class="c-pagination" role="navigation"> <ol class="pagination__list"> <li class="pagination__item">'
            f' <a class="pagination__link" href="?" js-hook-async-link> 1 </a> </li> <li class="pagination__item '
            f'pagination__item--active"> {cur} </li> <li class="pagination__item"> <a class="pagination__link" '
            f'href="?page={last}" js-hook-async-link> {last} </a> </li> </ol> </nav>')


PAGE1 = ('<div class="c-agenda-list" js-hook-async-content="agenda-list"> <h2 class="agenda-list__title u-h--reset '
         'u-text--large">december 2026</h2> <ul class="agenda-list__items">'
         + item("15", "dec.", "UB40 ft. Ali Campbell", "Ahoy &#x2014; Rotterdam", "/concerten/ub40-ft-ali-campbell")
         + item("16", "dec.", "De Niemanders | Theatertour", "Schouwburg Concertzaal Tilburg &#x2014; Tilburg",
                "https://www.schouwburgconcertzaaltilburg.nl/")
         + '</ul></div>' + pagination(1, 2))
PAGE2 = ('<div class="c-agenda-list"> <h2 class="agenda-list__title u-h--reset u-text--large">maart 2027</h2> '
         '<ul class="agenda-list__items">'
         + item("30", "mrt.", "KALEO", "Ziggo Dome &#x2014; Amsterdam", "/concerten/kaleo")
         + '</ul> <h2 class="agenda-list__title u-h--reset u-text--large">juni 2027</h2> <ul class="agenda-list__items">'
         + item("06", "jun.", "Steve Vai", "Amare &#x2014; Den Haag", "https://www.amare.nl/")
         + item("07", "jun.", "Nickelback", "Ziggo Dome &#x2014; Amsterdam", "/concerten/nickelback")
         + item("12", "jun.", "Far Away Band", "Simplon &#x2014; Groningen", "https://simplon.nl/")
         + '</ul></div>' + pagination(2, 2))


class FakeWeb:
    def __init__(self, paard_listing=""):
        self.calls, self.paard_listing = [], paard_listing

    def text(self, url, **kw):
        self.calls.append(url)
        if url == mojo.LISTING:
            return PAGE1
        if url == mojo.LISTING + "?page=2":
            return PAGE2
        if url == paard.LISTING:
            return self.paard_listing
        if url.startswith("https://www.paard.nl/event/steve-vai"):
            return ('<script type="application/ld+json">{"@type":"Event","name":"STEVE VAI","url":'
                    '"https://www.paard.nl/event/steve-vai/","startDate":"2027-06-06T20:00","location":'
                    '{"name":"AMARE"},"offers":{"availability":"http://schema.org/InStock","validFrom":"2026-12-15T10:00"}}'
                    '</script>')
        raise AssertionError(url)

    def json(self, method, url, *, params=None, **kw):
        if url.endswith("/me/top/artists"):
            names = ["KALEO", "Steve Vai", "Nickelback", "UB40", "Far Away Band"]
            return {"items": [{"id": f"sp{i}", "name": n} for i, n in enumerate(names)]}
        return {"artists": {"items": [], "next": None}} if "following" in url else {"items": [], "next": None}

    def mojo_pages(self):
        return [c for c in self.calls if c.startswith(mojo.LISTING)]


class ParseTest(unittest.TestCase):
    def test_parse(self):
        evs = mojo.parse_page(PAGE1) + mojo.parse_page(PAGE2)
        got = [(datetime.fromisoformat(e.start_utc).astimezone(AMS).date().isoformat(), e.title, e.venue, e.city)
               for e in evs]
        self.assertEqual(got[:3], [("2026-12-15", "UB40 ft. Ali Campbell", "Ahoy", "Rotterdam"),
                                   ("2026-12-16", "De Niemanders | Theatertour", "Schouwburg Concertzaal Tilburg", "Tilburg"),
                                   ("2027-03-30", "KALEO", "Ziggo Dome", "Amsterdam")])
        self.assertEqual(evs[1].performers, ["De Niemanders"])      # "|" splits off the tour name
        self.assertEqual(evs[0].url, "https://www.mojo.nl/concerten/ub40-ft-ali-campbell")
        self.assertEqual(mojo.last_page(PAGE1), 2)
        self.assertTrue(evs[0].extra["time_unknown"])


class PipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.toml").write_text((Path(__file__).resolve().parents[1] / "config.example.toml").read_text())
        (tmp / "spotify_token.json").write_text(json.dumps(
            {"access_token": "x", "refresh_token": "y", "expires_at": time.time() + 3600}))
        self.cfg = config.load(tmp / "config.toml")
        self.cfg.ticketmaster_api_key = ""
        self.db = DB(self.cfg.db_path)
        self._orig = (http.request_json, http.request_text, mojo.REQUEST_DELAY_S, paard.REQUEST_DELAY_S)
        mojo.REQUEST_DELAY_S = paard.REQUEST_DELAY_S = 0

    def tearDown(self):
        http.request_json, http.request_text, mojo.REQUEST_DELAY_S, paard.REQUEST_DELAY_S = self._orig
        self.db.close()

    def run_with(self, web, venues, now):
        http.request_json, http.request_text = web.json, web.text
        self.cfg.venues = venues
        n = Notifier(self.cfg, dry_run=True)
        stats = pipeline.run(self.cfg, self.db, n, now=now)
        return n, stats

    def test_mojo_alone_and_cache(self):
        self.cfg.extended_radius_km = self.cfg.home_radius_km  # 90 km for everyone in this test
        web = FakeWeb()
        n, s = self.run_with(web, ["mojo"], NOW)
        shows = {(r["artist"], r["city"], r["local_time"]) for r in self.db.upcoming("2026-12-14")}
        self.assertIn(("KALEO", "Amsterdam", None), shows)          # no fake 20:00 time
        self.assertIn(("Steve Vai", "Den Haag", None), shows)
        self.assertNotIn("Far Away Band", {a for a, _, _ in shows})  # Groningen ~190 km > 90 km
        self.assertEqual(len(web.mojo_pages()), 2)
        # 6 h later: within the 12 h window -> no Mojo requests at all
        web.calls.clear()
        self.run_with(web, ["mojo"], NOW + timedelta(hours=6))
        self.assertEqual(web.mojo_pages(), [])

    def test_venue_source_replaces_mojo_entry_without_second_alert(self):
        # run 1: only Mojo knows Steve Vai at Amare (announced in the first-run digest)
        self.run_with(FakeWeb(), ["mojo"], NOW)
        vai = [r for r in self.db.upcoming("2026-12-14") if r["artist"] == "Steve Vai"]
        self.assertEqual([r["show_key"][:5] for r in vai], ["mojo|"])
        # run 2: Paard now lists it too -> Paard's version (time + sale date) replaces Mojo's,
        # inherits "announced", and no second announcement is sent
        listing = ('<script type="application/ld+json">{"@type":"Event","name":"STEVE VAI","url":'
                   '"https://www.paard.nl/event/steve-vai/","startDate":"2027-06-06T19:00","location":{"name":"AMARE"},'
                   '"offers":{"availability":"http://schema.org/InStock","validFrom":"8390-01-01T00:00"}}</script>')
        n2, s2 = self.run_with(FakeWeb(listing), ["paard", "mojo"], NOW + timedelta(hours=1))
        vai = [r for r in self.db.upcoming("2026-12-14") if r["artist"] == "Steve Vai"]
        self.assertEqual(len(vai), 1)
        self.assertTrue(vai[0]["show_key"].startswith("paard|"))
        self.assertEqual((vai[0]["local_time"], vai[0]["announced"]), ("20:00:00", 1))
        self.assertEqual(s2["announced"], 0)
        # its sale (15 Dec 10:00) is 17 h away -> the reminder Mojo could never have given
        self.assertEqual(s2["reminders"], 1)


if __name__ == "__main__":
    unittest.main()

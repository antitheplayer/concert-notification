"""TivoliVredenburg, 013, Rotown, Doornroosje. Fixtures are real HTML/JSON-LD fragments
captured from the sites on 2026-12-07 (images/SVGs stripped), plus filler where noted.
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
from concert_alert.matching import Matcher  # noqa: E402
from concert_alert.notify import Notifier  # noqa: E402
from concert_alert.venues import doornroosje, rotown, tivoli, zero13  # noqa: E402

AMS = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


def local(iso):
    return datetime.fromisoformat(iso).astimezone(AMS).strftime("%Y-%m-%d %H:%M")


# ---------------------------------------------------------------- TivoliVredenburg (real)
T = "https://www.tivolivredenburg.nl/agenda/"
TIVOLI_PAGE1 = (
    '<ul><li class="agenda-list-item agenda-list-item--small "> <a class="agenda-list-item__figure '
    'agenda-list-item__figure-link" href="' + T + '35088672/kingfishr-07-12-2026" aria-label="Kingfishr">'
    '<picture class="rounded agenda-list-item__figure gray-filter"><img loading="lazy" alt="Kingfishr">'
    '<span class="agenda-list-item__label">Uitverkocht</span></picture></a> <div class="agenda-list-item__body '
    'test flow"> <time class="agenda-list-item__time"> ma 7 dec 2026 </time> <h2 class="agenda-list-item__title">'
    ' <a class="agenda-list-item__title-link link" href="' + T + '35088672/kingfishr-07-12-2026">Kingfishr</a> '
    '</h2> <p class="agenda-list-item__text"> Ierse folkband bekend van Killeagh </p> </div> </li>'
    '<li class="agenda-list-item agenda-list-item--small "> <a class="agenda-list-item__figure '
    'agenda-list-item__figure-link" href="' + T + '36267182/polyphia-08-12-2026" aria-label="Polyphia"><picture/>'
    '</a> <div class="agenda-list-item__body test flow"> <time class="agenda-list-item__time"> di 8 dec 2026 '
    '</time> <h2 class="agenda-list-item__title"> <a class="agenda-list-item__title-link link" href="' + T +
    '36267182/polyphia-08-12-2026">Polyphia</a> </h2> <p class="agenda-list-item__text"> Amerikaanse '
    'instrumentale rockband </p> </div> </li></ul>')
TIVOLI_POLYPHIA = (
    '<script type="application/ld+json">{"@context":"https:\\/\\/schema.org","@graph":[]}</script>'
    '<script type="application/ld+json">{"@context":"http:\\/\\/schema.org","@type":"MusicEvent","name":"Polyphia",'
    '"url":"https:\\/\\/www.tivolivredenburg.nl\\/agenda\\/36267182\\/polyphia-08-12-2026","startDate":'
    '"2026-12-08T18:00","endDate":"2026-12-08T22:45","location":{"@type":"LocalBusiness","name":"TivoliVredenburg",'
    '"address":"Vredenburgkade 11, Utrecht, NL"},"offers":{"@type":"offer","url":"https:\\/\\/ticket.'
    'tivolivredenburg.nl\\/nl\\/buyingflow\\/tickets\\/61632\\/124885","price":"53.5","priceCurrency":"EUR",'
    '"availability":"http:\\/\\/schema.org\\/InStock","validFrom":"2026-11-16T15:00"}}</script>')

# ---------------------------------------------------------------- 013 (real)
ZERO13 = (
    '<div class="heading-din text-4xl text-white/20" x-show="showYear([145171,156627]) && active"> 2026 </div>'
    '<article x-show="showEvent(145171)"> <a href="https://www.013.nl/programma/145171/queensrÿche" '
    'class="group/item inline-flex" @click.prevent="$store.reactive.go($el)" > <div class="relative"> '
    '<h2 class="heading-din mb-1 text-lg md:text-4xl">Queensrÿche</h2> <p class="text-xs leading-snug md:hidden">'
    'Grondlegger van progmetal</p> </div> <time datetime="2026-12-07T20:00:00+01:00" class="heading-din"> '
    'ma 07 dec </time> </a> </article>'
    '<article x-show="showEvent(156627)"> <a href="https://www.013.nl/programma/156627/quizm-top-2000-editie" '
    'class="group/item"> <div class="relative"> <h2 class="heading-din mb-1 text-lg md:text-4xl">Quiz&#039;m - '
    'Top 2000 Editie</h2> <div class="ribbon_basic ribbon_small"> Uitverkocht </div> </div> '
    '<time datetime="2026-12-15T20:00:00+01:00" class="heading-din"> di 15 dec </time> </a> </article>')

# ---------------------------------------------------------------- Rotown (real blocks; Tramhaus location from its page)
def rotown_ld(name, start, room, url, avail="InStock"):
    return ('<script type="application/ld+json">' + json.dumps({
        "@context": "http://schema.org", "@type": "Event", "name": name, "startDate": start, "url": url,
        "location": {"@type": "Place", "address": "Nieuwe Binnenweg 19, Rotterdam, NL", "name": room},
        "offers": {"@type": "offer", "availability": f"http://schema.org/{avail}", "category": "primary",
                   "price": 29, "priceCurrency": "EUR"}}) + "</script>")


ROTOWN = ('<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"WebPage"}]}</script>'
          + rotown_ld("Clean Pete’s Kerstshow", "2026-12-10T20:30", "Theater Rotterdam",
                      "https://www.rotown.nl/agenda/clean-petes-kerstshow-1/")
          + rotown_ld("Tramhaus", "2026-12-11T19:30", "Maassilo", "https://www.rotown.nl/agenda/tramhaus-1/")
          + rotown_ld("Old Show", "2026-12-01T20:00", "Rotown", "https://www.rotown.nl/agenda/old/", "SoldOut"))

# ---------------------------------------------------------------- Doornroosje (real fragments)
DR = "https://www.doornroosje.nl/event/"
DOORNROOSJE = (
    '<div class="c-program"><h2 class="c-program__month">december 2026</h2><div class="c-program__group">'
    '<a href="' + DR + 'belle-sebastian/" class="c-program__item js-open-overlay "><div class="c-program__date">'
    '<span>di</span><span>08</span><span>dec</span></div><div class="c-program__content"><h3 class="c-program__title ">'
    '<span class="c-program__title--main">Belle &amp; Sebastian</span><span class="c-program__title--small">+ Radhika'
    '</span></h3><div class="c-program__status">Uitverkocht | resale tickets</div><div class="c-program__info-container">'
    '<div class="c-program__info c-program__info--subtitle">Het album</div></div></div></a>'
    '<a href="' + DR + 'rianne/" class="c-program__item js-open-overlay "><div class="c-program__date"><span>wo</span>'
    '<span>09</span><span>dec</span></div><div class="c-program__content"><h3 class="c-program__title "><span '
    'class="c-program__title--main">Rianne</span></h3><div class="c-program__status">Afgelast</div></div></a></div>'
    '<h2 class="c-program__month">april 2027</h2><div class="c-program__group">'
    '<a href="' + DR + 'max-cooper/" class="c-program__item c-program__item--samedate js-open-overlay "><div '
    'class="c-program__date"><span>vr</span><span>16</span><span>apr</span></div><div class="c-program__content">'
    '<h3 class="c-program__title "><span class="c-program__title--main">Max Cooper</span></h3><div '
    'class="c-program__info-container"></div></div></a></div></div>')
DR_MAX_COOPER = (
    '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Event","endDate":'
    '"2027-04-16T23:30:00+00:00","eventStatus":"https://schema.org/EventScheduled","location":{"@type":"Place",'
    '"address":{"@type":"PostalAddress","addressLocality":"","postalCode":"","streetAddress":""},"name":'
    '"Doornroosje - Rode zaal"},"name":"Max Cooper","performer":{"@type":"PerformingGroup","name":"Max Cooper"},'
    '"startDate":"2027-04-16T20:15:00+00:00"}</script>'
    '<div class="js-order-button"><a href="https://ticketshop.doornroosje.nl/9dcd" class="c-btn c-btn--event '
    'is-disabled" target="_blank" rel="noopener noreferrer" data-insale="2026-12-11T11:00:00+01:00"><span '
    'class="c-btn__price">€ 31,00</span><span class="c-btn__labels js-button-label" data-state="Tickets">'
    'Verkoop start 11 dec 11:00</span></a></div><div class="c-event-data__label">zaal open:</div>'
    '<div class="c-event-data__value">19:30 uur</div><div class="c-event-data__label">start:</div>'
    '<div class="c-event-data__value">20:15 uur</div>')
DR_BELLE = ('<script type="application/ld+json">{"@context":"https://schema.org","@type":"Event","name":'
            '"Belle & Sebastian","startDate":"2026-12-08T20:30:00+00:00","location":{"name":"Doornroosje"}}</script>'
            '<div class="c-sold-out js-soldout"><a href="x" class="c-sold-out__title">Uitverkocht</a></div>')

ARTISTS = ["Polyphia", "Kingfishr", "Queensrÿche", "Tramhaus", "Belle & Sebastian", "Radhika", "Max Cooper", "Rianne"]


class FakeWeb:
    def __init__(self):
        self.calls = []

    def text(self, url, **kw):
        self.calls.append(url)
        pages = {T: TIVOLI_PAGE1, T + "36267182/polyphia-08-12-2026": TIVOLI_POLYPHIA,
                 T + "35088672/kingfishr-07-12-2026": "<html>no json-ld</html>",
                 zero13.LISTING: ZERO13, rotown.LISTING: ROTOWN, doornroosje.LISTING: DOORNROOSJE,
                 DR + "max-cooper/": DR_MAX_COOPER, DR + "belle-sebastian/": DR_BELLE}
        if url in pages:
            return pages[url]
        if url.startswith(T + "page/"):
            raise http.HttpError(404, "", url)
        raise AssertionError(url)

    def json(self, method, url, *, params=None, **kw):
        if url.endswith("/me/top/artists"):
            return {"items": [{"id": f"sp{i}", "name": n} for i, n in enumerate(ARTISTS)]}
        if url.endswith("/me/following") or url.endswith("/me/tracks"):
            return {"artists": {"items": [], "next": None}} if "following" in url else {"items": [], "next": None}
        raise AssertionError(url)


class ParseTests(unittest.TestCase):
    def test_tivoli_listing_and_page(self):
        items = tivoli.listing_items(TIVOLI_PAGE1)
        self.assertEqual([(i["id"], i["title"], i["date"], i["status"]) for i in items],
                         [("35088672", "Kingfishr", "2026-12-07", "soldout"),
                          ("36267182", "Polyphia", "2026-12-08", "scheduled")])
        ev = tivoli.parse_event(TIVOLI_POLYPHIA, items[1], NOW)
        self.assertEqual(local(ev.start_utc), "2026-12-08 18:00")
        self.assertEqual(local(ev.sale_start), "2026-11-16 15:00")

    def test_013(self):
        evs = zero13.parse_listing(ZERO13)
        self.assertEqual([(e.event_id, e.title, local(e.start_utc), e.status) for e in evs],
                         [("145171", "Queensrÿche", "2026-12-07 20:00", "scheduled"),
                          ("156627", "Quiz'm - Top 2000 Editie", "2026-12-15 20:00", "soldout")])

    def test_rotown(self):
        evs = rotown.parse_listing(ROTOWN)
        tram = next(e for e in evs if e.title == "Tramhaus")
        self.assertEqual((local(tram.start_utc), tram.venue, tram.city), ("2026-12-11 19:30", "Maassilo", "Rotterdam"))
        self.assertEqual(next(e for e in evs if e.title == "Old Show").status, "soldout")

    def test_doornroosje(self):
        items = doornroosje.listing_items(DOORNROOSJE)
        self.assertEqual([(i["id"], i["date"], i["performers"], i["status"]) for i in items],
                         [("belle-sebastian", "2026-12-08", ["Belle & Sebastian", "Radhika"], "soldout"),
                          ("rianne", "2026-12-09", ["Rianne"], "cancelled"),
                          ("max-cooper", "2027-04-16", ["Max Cooper"], "scheduled")])
        ev = doornroosje.parse_event(DR_MAX_COOPER, items[2])
        self.assertEqual(local(ev.start_utc), "2027-04-16 20:15")  # '+00:00' label ignored
        self.assertEqual(ev.sale_start, "2026-12-11T10:00:00+00:00")  # data-insale, 11:00 CET
        self.assertEqual(ev.venue, "Doornroosje - Rode zaal")

    def test_candidate_filter_limits_page_fetches(self):
        web = FakeWeb()
        orig = http.request_text
        http.request_text = web.text
        try:
            tmp = Path(tempfile.mkdtemp())
            db = DB(tmp / "c.db")
            m = Matcher([{"name": "Max Cooper"}])
            evs = doornroosje.fetch_upcoming(db, NOW, matcher=m)
        finally:
            http.request_text = orig
        self.assertEqual([e.title for e in evs], ["Max Cooper"])
        self.assertNotIn(DR + "belle-sebastian/", web.calls)  # not one of your artists -> never fetched


class PipelineTest(unittest.TestCase):
    def test_all_four(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.toml").write_text((Path(__file__).resolve().parents[1] / "config.example.toml").read_text())
        (tmp / "spotify_token.json").write_text(json.dumps(
            {"access_token": "x", "refresh_token": "y", "expires_at": time.time() + 3600}))
        cfg = config.load(tmp / "config.toml")
        cfg.ticketmaster_api_key, cfg.venues = "", ["tivoli", "013", "rotown", "doornroosje"]
        cfg.extended_radius_km = 300
        web = FakeWeb()
        orig = (http.request_json, http.request_text, tivoli.REQUEST_DELAY_S, doornroosje.REQUEST_DELAY_S)
        http.request_json, http.request_text = web.json, web.text
        tivoli.REQUEST_DELAY_S = doornroosje.REQUEST_DELAY_S = 0
        db = DB(cfg.db_path)
        try:
            n = Notifier(cfg, dry_run=True)
            s = pipeline.run(cfg, db, n, now=NOW)
            shows = {(r["artist"], r["status"]) for r in db.upcoming("2026-12-07")}
        finally:
            http.request_json, http.request_text, tivoli.REQUEST_DELAY_S, doornroosje.REQUEST_DELAY_S = orig
            db.close()
        self.assertEqual(shows, {("Polyphia", "scheduled"), ("Kingfishr", "soldout"), ("Queensrÿche", "scheduled"),
                                 ("Tramhaus", "scheduled"), ("Belle & Sebastian", "soldout"),
                                 ("Radhika", "soldout"), ("Max Cooper", "scheduled")})  # Rianne cancelled
        # Max Cooper's sale (11 Dec) is not within 26 h of NOW; nothing else has a future sale date
        self.assertEqual(s["reminders"], 0)


if __name__ == "__main__":
    unittest.main()

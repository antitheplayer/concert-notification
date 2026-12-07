"""Paard + Melkweg scrapers. Fixtures are real fragments captured from paard.nl and
melkweg.nl on 2026-12-07 (only the parts the parsers read), plus filler pages.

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
from concert_alert.venues import melkweg, paard  # noqa: E402

AMS = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
PLACE = {"@type": "Place", "address": "Prinsegracht 12, Den Haag, NL", "sameAs": "https://www.paard.nl"}


def ld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False) + "</script>"


def paard_ev(name, start, room, url, availability="InStock", valid="8390-05-27T00:13"):
    return {"@context": "http://schema.org", "@type": "Event", "name": name, "startDate": start,
            "location": {**PLACE, "name": room}, "url": url,
            "offers": {"@type": "offer", "availability": f"http://schema.org/{availability}",
                       "priceCurrency": "EUR", "validFrom": valid}}


P = "https://www.paard.nl/event/"
# ---- real listing blocks (descriptions/images dropped). Times here are an hour early, validFrom junk.
PAARD_LISTING = [
    paard_ev("Haagse Popweek", "2026-12-04T23:00", "", P + "haagse-popweek/"),
    paard_ev("JAKE XERXES FUSSELL", "2026-12-07T19:00", "Kleine Zaal", P + "jake-xerxes-fussell/", valid="8390-04-20T05:10"),
    paard_ev("TESSA ROSE JACKSON", "2026-12-09T19:00", "GR8", P + "tessa-rose-jackson-3/", "SoldOut", "8390-04-08T01:30"),
    paard_ev("John Illsley [GEANNULEERD]", "2027-01-19T19:30", "Grolsch Zaal", P + "john-illsley-of-dire-straits/"),
    paard_ev("KENSINGTON", "2027-04-15T18:00", "Grolsch Zaal", P + "kensington-7/", valid="8390-07-10T11:10"),
    paard_ev("MULA: Extra show", "2027-12-04T18:00", "Grolsch Zaal", P + "mula-extra-show-2/", valid="8390-06-30T15:03"),
]
# ---- real event-page blocks + body fragments
PAARD_PAGES = {
    "jake-xerxes-fussell": ld(paard_ev("JAKE XERXES FUSSELL", "2026-12-07T20:00", "Kleine Zaal",
                                       P + "jake-xerxes-fussell/", valid="2026-05-08T10:00"))
    + '<section class="content"> <div class="content__container"> <p><strong>SUPPORT: NATHAN SALSBURG</p> '
      '<p></strong>Sinds zijn debuut album in 2011 mag <strong>Nathan Salsburg</strong> zich rekenen...</p>',
    # page says InStock although the listing says SoldOut (real inconsistency)
    "tessa-rose-jackson-3": ld(paard_ev("TESSA ROSE JACKSON", "2026-12-09T20:00", "GR8",
                                        P + "tessa-rose-jackson-3/", valid="2026-04-03T10:00"))
    + '<section class="content"><div class="content__container"><p>Met haar album The Lighthouse...</p>',
    "john-illsley-of-dire-straits": ld(paard_ev("John Illsley [GEANNULEERD]", "2027-01-19T20:30", "Grolsch Zaal",
                                                P + "john-illsley-of-dire-straits/", valid="2026-06-08T15:42")),
    "kensington-7": ld(paard_ev("KENSINGTON", "2027-04-15T19:00", "Grolsch Zaal", P + "kensington-7/",
                                valid="2026-12-10T10:00"))
    + '<section class="content"><div class="content__container"><p>Het afgelopen jaar heeft de band...</p>',
    "mula-extra-show-2": ld(paard_ev("MULA: Extra show", "2027-12-04T19:00", "Grolsch Zaal",
                                     P + "mula-extra-show-2/", valid="2026-11-28T10:00")),
}

M = "https://www.melkweg.nl/"
# ---- real sitemap lines (+ the same format for the other sampled events)
MELKWEG_SITEMAP = "\n".join(
    f"<url><loc>{M}{lang}/agenda/{slug}</loc><lastmod>2026-12-07T18:39:21.707Z</lastmod>"
    "<changefreq>daily</changefreq><priority>0.7</priority></url>"
    for lang, slug in [("en", ""), ("en", "amble-28-02-2027"), ("en", "kadavar-09-12-2026"),
                       ("en", "3x3-eyes-1991-12-12-2026"), ("en", "blendsworld-30-01-2027"),
                       ("en", "basement-02-02-2027"), ("en", "no-need-to-pretend-11-10-2026"),
                       ("nl", "adamlar-28-01-2027"), ("nl", "amble-28-02-2027"), ("nl", "kadavar-09-12-2026")]
).replace(f"{M}en/agenda/</loc>", f"{M}en/agenda</loc>") + \
    f"\n<url><loc>{M}en/oyster-festival/ayrtn</loc></url>"


def mw_page(title, profile, start, presale, status, locations, artists=None):
    md = {"name": title, "profile": profile, "starttime": start, "start_presale": presale,
          "status": status, "locations": locations, "private_event": False,
          "ticketLink": "https://www.ticketmaster.nl/event/1?brand=nl_melkweg"}
    if artists:
        md["artists"] = artists
    nd = {"props": {"pageProps": {"pageData": {"attributes": {
        "title": title, "starttime": start, "template": "event", "metadata": md}}}}, "page": "/[[...slug]]"}
    return f'<html><head></head><body><script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script></body></html>'


MELKWEG_PAGES = {  # real metadata values
    "kadavar-09-12-2026": mw_page("Kadavar", "Concert", "2026-12-09T18:00:00.000000Z", "2026-07-08T10:00:00.000000Z",
                                  "Gepubliceerd", ["UP"], "Support: Scott Hepple & The Sun Band"),
    "amble-28-02-2027": mw_page("Amble", "Concert", "2027-02-28T18:00:00.000000Z", "2026-05-29T08:00:00.000000Z",
                                "Uitverkocht", ["MAX"]),
    "3x3-eyes-1991-12-12-2026": mw_page("3x3 Eyes (1991)", "Film", "2026-12-12T18:00:00.000000Z",
                                        "2026-05-01T08:00:00.000000Z", "Gepubliceerd", ["CINEMA"]),
    "blendsworld-30-01-2027": mw_page(
        "Blendsworld", "Clubnacht", "2027-01-30T22:00:00.000000Z", "2026-11-02T09:00:00.000000Z", "Gepubliceerd",
        ["MAX"], "A-Z: Funky QLA / Henry X b2b Piero Farho / Kitty Amor / Mörda / Ricks / Thakzin / Host: Gary Black"),
    "basement-02-02-2027": mw_page("Basement", "Concert", "2027-02-02T18:00:00.000000Z", "2026-08-28T09:00:00.000000Z",
                                   "Gepubliceerd", ["MAX"], "Supports: Fleshwater / Béton Armé"),
    # filler: a Dutch-only page, sale opening soon
    "adamlar-28-01-2027": mw_page("Adamlar", "Concert", "2027-01-28T18:00:00.000000Z", "2026-12-08T09:00:00.000000Z",
                                  "Gepubliceerd", ["OZ"]),
}

SPOTIFY_ARTISTS = ["Jake Xerxes Fussell", "Nathan Salsburg", "Tessa Rose Jackson", "John Illsley", "Kensington",
                   "Kadavar", "Scott Hepple & The Sun Band", "Amble", "Béton Armé", "Thakzin", "Adamlar"]


class FakeWeb:
    def __init__(self):
        self.calls = []

    def text(self, url, **kw):
        self.calls.append(url)
        if url == paard.LISTING:
            return "<html><body>" + "".join(ld(e) for e in PAARD_LISTING) + "</body></html>"
        if url.startswith(P):
            return "<html><head></head><body>" + PAARD_PAGES[url.rstrip("/").split("/")[-1]] + "</body></html>"
        if url == melkweg.SITEMAP:
            return '<?xml version="1.0"?><urlset>' + MELKWEG_SITEMAP + "</urlset>"
        if url.startswith(M):
            return MELKWEG_PAGES[url.rstrip("/").split("/")[-1]]
        raise AssertionError(url)

    def json(self, method, url, *, params=None, **kw):
        if url.endswith("/me/top/artists"):
            return {"items": [{"id": "sp" + str(i), "name": n} for i, n in enumerate(SPOTIFY_ARTISTS)]}
        if url.endswith("/me/tracks"):
            return {"items": [], "next": None}
        if url.endswith("/me/following"):
            return {"artists": {"items": [], "cursors": {}, "next": None}}
        raise AssertionError(url)

    def pages(self, host):
        return [c for c in self.calls if host in c and ("/event/" in c and not c.endswith("/event/")
                                                        or "/agenda/" in c)]


class ParseTests(unittest.TestCase):
    def test_paard_page(self):
        ev = paard.parse_event("<html>" + PAARD_PAGES["jake-xerxes-fussell"], "jake-xerxes-fussell", "u", NOW)
        local = datetime.fromisoformat(ev.start_utc).astimezone(AMS)
        self.assertEqual((local.hour, local.minute), (20, 0))  # page: "Start 20:00"
        self.assertEqual(ev.performers, ["JAKE XERXES FUSSELL", "NATHAN SALSBURG"])
        self.assertEqual(ev.sale_start, "2026-05-08T08:00:00+00:00")  # 10:00 CEST
        self.assertEqual(ev.venue, "Paard (Kleine Zaal)")

    def test_paard_listing(self):
        page = "".join(ld(e) for e in PAARD_LISTING)
        self.assertEqual(paard.listing_items(page)[1], ("jake-xerxes-fussell", P + "jake-xerxes-fussell/", "2026-12-07"))
        st = paard.listing_status(page)
        self.assertEqual((st["tessa-rose-jackson-3"], st["john-illsley-of-dire-straits"], st["kensington-7"]),
                         ("soldout", "cancelled", "scheduled"))

    def test_melkweg_sitemap(self):
        items = melkweg.sitemap_items(MELKWEG_SITEMAP)
        urls = {slug: url for slug, url, _ in items}
        self.assertEqual(len(items), 7)                              # en/nl duplicates merged, non-agenda dropped
        self.assertTrue(urls["amble-28-02-2027"].startswith(M + "en/"))  # English preferred
        self.assertTrue(urls["adamlar-28-01-2027"].startswith(M + "nl/"))  # Dutch-only kept
        self.assertEqual(dict((s, d) for s, _, d in items)["kadavar-09-12-2026"], "2026-12-09")

    def test_melkweg_pages(self):
        k = melkweg.parse_event(MELKWEG_PAGES["kadavar-09-12-2026"], "kadavar", "u")
        self.assertEqual(k.performers, ["Kadavar", "Scott Hepple & The Sun Band"])
        self.assertEqual((k.venue, k.status, k.start_utc), ("Melkweg (Upstairs)", "scheduled", "2026-12-09T18:00:00+00:00"))
        self.assertIsNone(melkweg.parse_event(MELKWEG_PAGES["3x3-eyes-1991-12-12-2026"], "x", "u"))  # film
        self.assertEqual(melkweg.parse_event(MELKWEG_PAGES["amble-28-02-2027"], "a", "u").status, "soldout")
        b = melkweg.parse_event(MELKWEG_PAGES["blendsworld-30-01-2027"], "b", "u")
        self.assertIn("Thakzin", b.performers)
        self.assertIn("Gary Black", b.performers)


class VenuePipelineTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.toml").write_text((Path(__file__).resolve().parents[1] / "config.example.toml").read_text())
        (tmp / "spotify_token.json").write_text(json.dumps(
            {"access_token": "x", "refresh_token": "y", "expires_at": time.time() + 3600}))
        self.cfg = config.load(tmp / "config.toml")
        self.cfg.ticketmaster_api_key = ""
        self.cfg.venues = ["paard", "melkweg"]
        self.web = FakeWeb()
        self._orig = (http.request_json, http.request_text, paard.REQUEST_DELAY_S, melkweg.REQUEST_DELAY_S)
        http.request_json, http.request_text = self.web.json, self.web.text
        paard.REQUEST_DELAY_S = melkweg.REQUEST_DELAY_S = 0
        self.db = DB(self.cfg.db_path)

    def tearDown(self):
        http.request_json, http.request_text, paard.REQUEST_DELAY_S, melkweg.REQUEST_DELAY_S = self._orig
        self.db.close()

    def test_runs(self):
        n1 = Notifier(self.cfg, dry_run=True)
        s1 = pipeline.run(self.cfg, self.db, n1, now=NOW)
        shows = {(r["artist"], r["venue"]): r for r in self.db.upcoming("2026-12-07")}
        self.assertEqual(set(a for a, _ in shows), {
            "Jake Xerxes Fussell", "Nathan Salsburg", "Tessa Rose Jackson", "Kensington",   # Paard
            "Kadavar", "Scott Hepple & The Sun Band", "Amble", "Béton Armé", "Thakzin", "Adamlar"})  # Melkweg
        # cancelled John Illsley dropped; past Haagse Popweek never fetched; film never stored as a show
        self.assertNotIn(P + "haagse-popweek/", self.web.calls)
        self.assertEqual(shows[("Tessa Rose Jackson", "Paard (GR8)")]["status"], "soldout")  # from the listing
        self.assertEqual(shows[("Nathan Salsburg", "Paard (Kleine Zaal)")]["headliner"], 0)
        self.assertLess(shows[("Kensington", "Paard (Grolsch Zaal)")]["distance_km"], 10)   # Delft -> Den Haag
        # one reminder: Adamlar's sale opens in 21h; Kensington's (10 Dec) not yet due
        self.assertEqual(s1["reminders"], 1)
        self.assertIn("Adamlar: tickets in 21h", n1.sent[-1]["title"])

        # two days later: everything still cached (refresh every 3 days) -> no page fetches;
        # Kensington's sale (10 Dec 10:00) is now 21h away
        self.web.calls.clear()
        n2 = Notifier(self.cfg, dry_run=True)
        s2 = pipeline.run(self.cfg, self.db, n2, now=NOW + timedelta(days=2))
        self.assertEqual(self.web.pages("paard") + self.web.pages("melkweg"), [])
        self.assertEqual((s2["announced"], s2["reminders"]), (0, 1))
        self.assertIn("Kensington: tickets in 21h", n2.sent[0]["title"])


if __name__ == "__main__":
    unittest.main()

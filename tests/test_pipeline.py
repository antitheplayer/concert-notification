"""Offline end-to-end test: fakes Spotify + Ticketmaster, runs the pipeline 3 times.

    python -m unittest discover -s tests -v
"""
import copy
import json
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from concert_alert import config, http, pipeline, spotify  # noqa: E402
from concert_alert import ticketmaster as tm  # noqa: E402
from concert_alert.db import DB  # noqa: E402
from concert_alert.notify import Notifier  # noqa: E402

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
MUSIC = [{"segment": {"name": "Music"}}]


def venue(vid, name, city, cc, lat=None, lon=None):
    v = {"id": vid, "name": name, "city": {"name": city}, "country": {"countryCode": cc}}
    if lat is not None:
        v["location"] = {"latitude": str(lat), "longitude": str(lon)}
    return v


def event(eid, date, ven, attractions, public=None, presales=(), status="onsale", cls=MUSIC, name=None):
    sales = {"public": {"startDateTime": public} if public else {"startTBD": True}}
    if presales:
        sales["presales"] = [{"name": n, "startDateTime": s} for n, s in presales]
    return {"id": eid, "name": name or eid, "url": f"https://tm.example/{eid}", "classifications": cls,
            "dates": {"start": {"localDate": date, "localTime": "20:00:00"}, "status": {"code": status}},
            "sales": sales, "_embedded": {"venues": [ven], "attractions": [{"id": a} for a in attractions]}}


ZIGGO = venue("vZiggo", "Ziggo Dome", "Amsterdam", "NL", 52.3135, 4.9372)
LANXESS = venue("vLanxess", "Lanxess Arena", "Köln", "DE", 50.9384, 6.9830)
PARIS = venue("vParis", "Accor Arena", "Paris", "FR", 48.8386, 2.3786)
LOTTO = venue("vLotto", "Lotto Arena", "Antwerpen", "BE", 51.2296, 4.4417)
FOREST = venue("vForest", "Forest National", "Brussels", "BE", 50.8106, 4.3255)
BERLIN = venue("vBerlin", "Uber Arena", "Berlin", "DE", 52.5053, 13.4430)
TIVOLI = venue("vTivoli", "TivoliVredenburg", "Utrecht", "NL", 52.0907, 5.1214)
AHOY = venue("vAhoy", "Ahoy", "Rotterdam", "NL")  # no coordinates on purpose

EVENTS = {
    "tmA": [
        event("a1", "2027-06-10", ZIGGO, ["tmA"], public="2026-12-09T09:00:00Z",
              presales=[("Artist presale", "2026-12-08T20:00:00Z")]),
        event("a1-vip", "2027-06-10", ZIGGO, ["tmA"], public="2026-12-09T09:00:00Z"),  # duplicate listing
        event("a-park", "2027-06-10", ZIGGO, ["tmA"], cls=[{"segment": {"name": "Miscellaneous"}}]),
        event("a2", "2027-06-12", LANXESS, ["tmA"], public="2026-11-01T09:00:00Z"),
        event("a3", "2027-06-14", PARIS, ["tmA"]),
        event("a-past", "2026-11-01", ZIGGO, ["tmA"]),
        event("a-cxl", "2027-07-01", TIVOLI, ["tmA"], status="cancelled"),
    ],
    "tmB": [
        event("b1", "2027-03-01", LOTTO, ["tmB"]),          # sale TBA
        event("b2", "2027-03-03", FOREST, ["tmB"]),
        event("b3", "2027-03-05", BERLIN, ["tmB"]),
    ],
    "tmC": [
        event("c1", "2027-02-01", TIVOLI, ["tmX", "tmC"], public="2026-12-08T14:00:00Z"),  # support, too weak
        event("c2", "2027-02-02", AHOY, ["tmC"], public="2026-11-20T09:00:00Z"),
    ],
}

ATTRACTIONS = {
    "Arctic Monkeys": [
        {"id": "tmTrib", "name": "Arctic Monkeys Tribute", "classifications": MUSIC},
        {"id": "tmA", "name": "Arctic Monkeys", "classifications": MUSIC,
         "externalLinks": {"spotify": [{"url": "https://open.spotify.com/artist/spA"}]}},
    ],
    "Sigur Rós": [{"id": "tmB", "name": "Sigur Ros", "classifications": MUSIC}],
    "The Black Keys": [{"id": "tmC", "name": "Black Keys", "classifications": MUSIC}],
    "Nobody": [],
}


def artist(sid, name):
    return {"id": sid, "name": name}


def saved(*artist_lists):
    return {"track": {"artists": [artist(i, n) for i, n in artist_lists]}}


# 51 saved songs over two pages: Sigur Rós x8 (already top-ranked), "Saved Only" x4,
# "Feature Guy" only as a featured artist x2 (counts half -> 1.0)
SAVED_PAGES = [
    {"items": [saved(("spB", "Sigur Rós"))] * 8 + [saved(("spS", "Saved Only"))] * 4
              + [saved(("spS", "Saved Only"), ("spF", "Feature Guy"))] * 0
              + [saved(("spX", "Filler X"))] * 36
              + [saved(("spX", "Filler X"), ("spF", "Feature Guy"))] * 2, "next": "page2"},
    {"items": [saved(("spX", "Filler X"))], "next": None},
]


def fake_request_json(method, url, *, params=None, **kw):
    params = params or {}
    if url.endswith("/me/top/artists"):
        tr = params["time_range"]
        items = [artist("spA", "Arctic Monkeys")]
        if tr == "medium_term":
            items += [artist(f"filler{i}", f"Filler {i}") for i in range(19)] + [artist("spB", "Sigur Rós")]
        if tr == "short_term":
            items += [artist(f"filler{i}", f"Filler {i}") for i in range(48)] + [artist("spD", "Nobody")]
        return {"items": items}
    if url.endswith("/me/following"):
        return {"artists": {"items": [artist("spA", "Arctic Monkeys"), artist("spB", "Sigur Rós"),
                                      artist("spC", "The Black Keys")], "cursors": {"after": None},
                            "next": None}}
    if url.endswith("/me/tracks"):
        return SAVED_PAGES[params["offset"] // 50]
    if url.endswith("/attractions.json"):
        return {"_embedded": {"attractions": ATTRACTIONS.get(params["keyword"], [])}}
    if url.endswith("/events.json"):
        return {"_embedded": {"events": EVENTS.get(params["attractionId"], [])}, "page": {"totalPages": 1}}
    raise AssertionError(f"unexpected request {method} {url}")


class UnitTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(tm.normalize("The Black Keys"), tm.normalize("Black Keys"))
        self.assertEqual(tm.normalize("Sigur Rós"), "sigurros")
        self.assertEqual(tm.normalize("Simon & Garfunkel"), "simonandgarfunkel")

    def test_pick_prefers_spotify_link_over_tribute(self):
        self.assertEqual(tm.pick_attraction(ATTRACTIONS["Arctic Monkeys"], "spA", "Arctic Monkeys"),
                         ("tmA", "spotify-link"))

    def test_haversine(self):
        d = tm.haversine_km(52.0116, 4.3571, 50.9384, 6.9830)  # Delft -> Cologne
        self.assertAlmostEqual(d, 214, delta=5)


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "config.toml").write_text(
            (Path(__file__).resolve().parents[1] / "config.example.toml").read_text())
        (self.tmp / "spotify_token.json").write_text(json.dumps(
            {"access_token": "x", "refresh_token": "y", "expires_at": time.time() + 3600}))
        self.cfg = config.load(self.tmp / "config.toml")
        self.cfg.ticketmaster_api_key = "test"
        self.cfg.venues = []
        self._orig = http.request_json
        http.request_json = fake_request_json
        tm.MIN_INTERVAL_S = 0
        self.db = DB(self.cfg.db_path)
        self._events = copy.deepcopy(EVENTS)

    def tearDown(self):
        http.request_json = self._orig
        EVENTS.clear()
        EVENTS.update(self._events)
        self.db.close()

    def test_pause_months(self):
        self.cfg.pause_months = [12]  # NOW is in December
        self.assertEqual(pipeline.run(self.cfg, self.db, Notifier(self.cfg, dry_run=True), now=NOW),
                         {"paused": True})

    def test_taste_weights(self):
        taste = spotify.fetch_taste(self.cfg)
        self.assertEqual(taste["spA"]["weight"], 1.0)
        # top-list weight would be 0.4*(1-20/50)+0.1 = 0.34; 8 saved songs give 0.35, max wins
        self.assertEqual(taste["spC"]["weight"], 0.2)
        self.assertLess(taste["spD"]["weight"], 0.01)
        # saved songs: new artists weighted by song count, existing ones keep the higher weight
        self.assertAlmostEqual(taste["spS"]["weight"], 0.30, places=4)   # 4 songs
        self.assertAlmostEqual(taste["spF"]["weight"], 0.20, places=4)   # 2 features = 1.0
        self.assertAlmostEqual(taste["spX"]["weight"], 0.40, places=4)   # 39 songs, capped
        self.assertAlmostEqual(taste["spB"]["weight"], 0.35, places=4)   # max(top-list 0.34, saved 8 songs 0.35)

    def test_saved_tracks_permission_missing(self):
        def deny(method, url, **kw):
            if url.endswith("/me/tracks"):
                raise http.HttpError(403, "Insufficient client scope", url)
            return fake_request_json(method, url, **kw)
        http.request_json = deny
        taste = spotify.fetch_taste(self.cfg)   # must not crash
        self.assertNotIn("spS", taste)

    def test_three_runs(self):
        # Run 1: first run -> one digest, plus a reminder for the Ziggo presale+public sale
        n1 = Notifier(self.cfg, dry_run=True)
        s1 = pipeline.run(self.cfg, self.db, n1, now=NOW)
        keys = {r["show_key"] for r in self.db.upcoming("2026-12-08")}
        self.assertEqual(keys, {"tmA|vZiggo|2027-06-10", "tmA|vLanxess|2027-06-12",
                                "tmB|vLotto|2027-03-01", "tmB|vForest|2027-03-03",
                                "tmC|vAhoy|2027-02-02"})
        self.assertEqual(s1, {"shows_in_range": 5, "announced": 5, "reminders": 1})  # VIP dup merged
        self.assertIn("5 shows", n1.sent[0]["title"])
        self.assertIn("Arctic Monkeys: tickets in 8h", n1.sent[1]["title"])  # presale kept
        self.assertEqual(n1.sent[1]["message"].count("\n"), 2)  # 2 sale lines + venue line
        self.assertEqual(n1.sent[1]["priority"], 5)
        matches = {a["name"]: a["tm_match"] for a in self.db.all_artists()}
        self.assertEqual(matches["The Black Keys"], "name")
        self.assertIsNone(matches["Nobody"])

        # Run 2 (+3h): a new Rotterdam show for Sigur Rós -> one individual announcement, no repeat reminder
        EVENTS["tmB"].append(event("b4", "2027-03-07", AHOY, ["tmB"], public="2027-01-07T09:00:00Z"))
        n2 = Notifier(self.cfg, dry_run=True)
        s2 = pipeline.run(self.cfg, self.db, n2, now=NOW + timedelta(hours=3))
        self.assertEqual((s2["announced"], s2["reminders"]), (1, 0))
        self.assertEqual(n2.sent[0]["title"], "Sigur Rós — Rotterdam")
        self.assertIn("Public sale: Thu 07 Jan 10:00", n2.sent[0]["message"])  # shown in CET

        # Run 3 (+2 days): Antwerp sale date gets announced, 10h away -> reminder
        EVENTS["tmB"][0] = event("b1", "2027-03-01", LOTTO, ["tmB"], public="2026-12-11T10:00:00Z")
        n3 = Notifier(self.cfg, dry_run=True)
        s3 = pipeline.run(self.cfg, self.db, n3, now=NOW + timedelta(days=2, hours=12))
        self.assertEqual((s3["announced"], s3["reminders"]), (0, 1))
        self.assertIn("Sigur Rós: tickets in 10h", n3.sent[0]["title"])


if __name__ == "__main__":
    unittest.main()

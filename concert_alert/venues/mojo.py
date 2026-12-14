"""MOJO concert agenda (Live Nation Netherlands) - a nationwide agenda, not just Mojo's own
shows: Ziggo Dome, AFAS Live, Ahoy, GelreDome, Concertgebouw, Luxor, Simplon, ... plus many
club shows that the venue scrapers also cover.

How it works (checked Dec 2026):
  * https://www.mojo.nl/agenda?page=N is server-rendered, 10 events per page, ~100 pages.
    The pagination links give the last page; asking beyond it returns the last page again.
  * Each page has month headers (<h2 class="agenda-list__title">december 2026</h2>) and
    items with day + short month ("15", "dec."), title, "Venue — City" and a link (Mojo's
    own event page for Mojo shows, otherwise the venue's website).
  * No times, no sale dates, no sold-out labels: Mojo gives "new show" alerts with a date
    only, no sale reminders. Venue scrapers run first and win on duplicates.
  * ~100 requests per crawl, so the agenda is crawled at most every 12 hours; runs in
    between use the cached result.
"""
from __future__ import annotations

import hashlib
import html
import re
import sys
import time
from datetime import datetime, timedelta

from .. import http
from .common import VenueEvent, check_listing, local_naive_to_utc, names_from_title

SOURCE = "mojo"
BASE = "https://www.mojo.nl"
LISTING = BASE + "/agenda"
REQUEST_DELAY_S = 1.0
RECRAWL_HOURS = 12
MAX_PAGES = 250
META_KEY = "mojo_crawled_at"

MONTHS = {m: i for i, m in enumerate(
    ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
     "september", "oktober", "november", "december"], 1)}
SHORT = {"jan": 1, "feb": 2, "mrt": 3, "maa": 3, "apr": 4, "mei": 5, "jun": 6, "jul": 7,
         "aug": 8, "sep": 9, "okt": 10, "nov": 11, "dec": 12}

# Rough city coordinates for distance filtering. Unknown Dutch cities get no coordinates,
# which the pipeline treats as "in your country, distance unknown" (kept).
CITY_COORDS = {
    "amsterdam": (52.3676, 4.9041), "rotterdam": (51.9244, 4.4777), "den haag": (52.0705, 4.3007),
    "utrecht": (52.0907, 5.1214), "tilburg": (51.5555, 5.0913), "eindhoven": (51.4416, 5.4697),
    "nijmegen": (51.8126, 5.8372), "arnhem": (51.9851, 5.8987), "groningen": (53.2194, 6.5665),
    "zwolle": (52.5168, 6.0830), "enschede": (52.2215, 6.8937), "haarlem": (52.3874, 4.6462),
    "leiden": (52.1601, 4.4970), "delft": (52.0116, 4.3571), "breda": (51.5719, 4.7683),
    "'s-hertogenbosch": (51.6978, 5.3037), "den bosch": (51.6978, 5.3037), "maastricht": (50.8514, 5.6910),
    "leeuwarden": (53.2012, 5.7999), "amersfoort": (52.1561, 5.3878), "apeldoorn": (52.2112, 5.9699),
    "hilversum": (52.2292, 5.1669), "heerlen": (50.8882, 5.9795), "venlo": (51.3704, 6.1724),
    "zaandam": (52.4420, 4.8292), "almere": (52.3508, 5.2647), "dordrecht": (51.8133, 4.6901),
    "zoetermeer": (52.0607, 4.4940), "deventer": (52.2550, 6.1639), "alkmaar": (52.6324, 4.7534),
    "biddinghuizen": (52.4500, 5.6950), "landgraaf": (50.9070, 6.0296), "hoofddorp": (52.3061, 4.6907),
    "nieuwegein": (52.0290, 5.0800), "roermond": (51.1942, 5.9870), "helmond": (51.4793, 5.6570),
    "antwerpen": (51.2194, 4.4025), "brussel": (50.8503, 4.3517), "gent": (51.0543, 3.7174),
}

_TOKEN_RE = re.compile(
    r'<h2\b[^>]*class="[^"]*agenda-list__title[^"]*"[^>]*>\s*([^<]+?)\s*</h2>'
    r'|<li\b[^>]*class="[^"]*c-agenda-item\b[^"]*"[^>]*>(.*?)</li>', re.S)
_HREF_RE = re.compile(r'<a\b[^>]*\bhref="([^"]*)"')
_DAY_RE = re.compile(r'agenda-item__date-day"[^>]*>\s*(\d{1,2})\s*<')
_MON_RE = re.compile(r'agenda-item__date-month"[^>]*>\s*([^<]+?)\s*<')
_TITLE_RE = re.compile(r'agenda-item__title[^"]*"[^>]*>\s*(.*?)\s*</h3>', re.S)
_SUB_RE = re.compile(r'agenda-item__subtitle[^"]*"[^>]*>\s*(.*?)\s*</div>', re.S)
_PAGE_RE = re.compile(r'href="\?page=(\d+)"')


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


def last_page(page: str) -> int:
    nums = [int(n) for n in _PAGE_RE.findall(page)]
    return max(nums) if nums else 1


def parse_page(page: str) -> list[VenueEvent]:
    out, year, month = [], None, None
    for head, body in _TOKEN_RE.findall(page):
        if head:
            parts = _text(head).casefold().split()
            if len(parts) == 2 and parts[0] in MONTHS and parts[1].isdigit():
                month, year = MONTHS[parts[0]], int(parts[1])
            continue
        day, mon, title = _DAY_RE.search(body), _MON_RE.search(body), _TITLE_RE.search(body)
        if not (day and mon and title and year):
            continue
        m = SHORT.get(mon.group(1).casefold().strip(". ")[:3])
        if m is None:
            continue
        y = year + 1 if month and m < month else year
        date = f"{y}-{m:02d}-{int(day.group(1)):02d}"
        name = _text(title.group(1))
        sub = _SUB_RE.search(body)
        venue, _, city = (_text(sub.group(1)) if sub else "").partition(" — ")
        venue, city = venue.strip() or "?", city.strip() or "?"
        lat, lon = CITY_COORDS.get(city.casefold(), (None, None))
        href = _HREF_RE.search(body)
        url = href.group(1) if href else LISTING
        if url.startswith("/"):
            url = BASE + url
        event_id = hashlib.sha1(f"{date}|{name}|{venue}|{city}".encode()).hexdigest()[:16]
        out.append(VenueEvent(
            source=SOURCE, event_id=event_id, url=url, title=name, performers=names_from_title(name),
            start_utc=local_naive_to_utc(f"{date}T20:00"), venue=venue, city=city, country="NL",
            lat=lat, lon=lon, status="scheduled", sale_start=None, extra={"time_unknown": True}))
    return out


def crawl() -> list[VenueEvent]:
    first = http.request_text(LISTING)
    events = parse_page(first)
    check_listing(SOURCE, first, len(events))
    n_pages = min(last_page(first), MAX_PAGES)
    for n in range(2, n_pages + 1):
        time.sleep(REQUEST_DELAY_S)
        try:
            events += parse_page(http.request_text(f"{LISTING}?page={n}"))
        except Exception as e:  # one bad page shouldn't lose the other 99
            print(f"warning: {SOURCE} page {n}: {e}", file=sys.stderr)
    unique = {e.event_id: e for e in events}
    print(f"{SOURCE}: crawled {n_pages} pages, {len(unique)} events")
    return list(unique.values())


def fetch_upcoming(db, now: datetime, **_) -> list[VenueEvent]:
    last = db.get_meta(META_KEY)
    if last and now - datetime.fromisoformat(last) < timedelta(hours=RECRAWL_HOURS):
        rows = db.conn.execute(
            "SELECT data FROM venue_events WHERE source=? AND fetched_at>=? AND data IS NOT NULL",
            (SOURCE, last)).fetchall()
        events = [VenueEvent.from_json(r["data"]) for r in rows]
        print(f"{SOURCE}: {len(events)} events from cache (crawled {last[:16]})")
    else:
        events = crawl()
        stamp = now.isoformat()
        for ev in events:
            db.put_venue_event(SOURCE, ev.event_id, ev.to_json(), ev.start_utc, stamp)
        if events:
            db.set_meta(META_KEY, stamp)
    return [e for e in events if e.start_utc and datetime.fromisoformat(e.start_utc) >= now - timedelta(hours=12)]

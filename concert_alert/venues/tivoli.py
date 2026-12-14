"""TivoliVredenburg (Utrecht).

How it works (checked Dec 2026):
  * /agenda/ and /agenda/page/2/ ... /agenda/page/37/ list ~730 upcoming events,
    20 per page (a lot of it classical). Each card has the title, a URL with the
    date in it (/agenda/36267182/polyphia-08-12-2026) and a status label such as
    "Uitverkocht". Past the last page the site answers 404.
  * Event pages have schema.org JSON-LD (MusicEvent): startDate and offers.validFrom
    as local wall-clock time, offers.availability.
  * To keep it light, event pages are fetched only for events whose title matches
    one of your artists. Downside: an artist of yours who is only a support act
    (not in the title) is not found here.
"""
from __future__ import annotations

import html
import re
import sys
import time
from datetime import datetime

from .. import http
from .common import (check_listing, VenueEvent, fetch_cached, is_candidate, jsonld_events, local_naive_to_utc,
                     names_from_title, status_from_label)

SOURCE = "tivoli"
BASE = "https://www.tivolivredenburg.nl"
REQUEST_DELAY_S = 1.0
MAX_PAGES = 60
COORDS = (52.0928, 5.1110)  # Vredenburgkade 11, Utrecht

_ITEM_RE = re.compile(r'<li class="agenda-list-item\b.*?</li>', re.S)
_URL_RE = re.compile(r'href="(https://www\.tivolivredenburg\.nl/agenda/(\d+)/[^"]*?-(\d{2})-(\d{2})-(\d{4}))/?"')
_TITLE_RE = re.compile(r'class="agenda-list-item__title-link[^"]*"[^>]*>(.*?)</a>', re.S)
_LABEL_RE = re.compile(r'class="agenda-list-item__label">\s*([^<]*?)\s*<')


def listing_items(page: str) -> list[dict]:
    out = []
    for block in _ITEM_RE.findall(page):
        u, t = _URL_RE.search(block), _TITLE_RE.search(block)
        if not (u and t):
            continue
        label = _LABEL_RE.search(block)
        out.append({"id": u.group(2), "url": u.group(1), "date": f"{u.group(5)}-{u.group(4)}-{u.group(3)}",
                    "title": html.unescape(re.sub(r"<[^>]+>", "", t.group(1))).strip(),
                    "status": status_from_label(label.group(1) if label else "")})
    return out


def crawl_listing() -> list[dict]:
    items, seen = [], set()
    for n in range(1, MAX_PAGES + 1):
        if n > 1:
            time.sleep(REQUEST_DELAY_S)
        try:
            page = http.request_text(f"{BASE}/agenda/" if n == 1 else f"{BASE}/agenda/page/{n}/")
        except http.HttpError as e:
            if e.status == 404:
                break  # past the last page
            raise
        new = [it for it in listing_items(page) if it["id"] not in seen]
        if n == 1:
            check_listing(SOURCE, page, len(new))
        if not new:
            break
        seen.update(it["id"] for it in new)
        items += new
    else:
        print(f"warning: {SOURCE}: stopped at {MAX_PAGES} listing pages", file=sys.stderr)
    return items


def parse_event(page: str, item: dict, now: datetime | None = None) -> VenueEvent | None:
    events = jsonld_events(page)
    ev = events[0] if events else {}
    offers = ev.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    status = item.get("status", "scheduled")
    if status == "scheduled" and "SoldOut" in str(offers.get("availability", "")):
        status = "soldout"
    start = local_naive_to_utc(ev.get("startDate")) or local_naive_to_utc(item["date"] + "T20:00")
    return VenueEvent(
        source=SOURCE, event_id=item["id"], url=item["url"], title=item["title"],
        performers=names_from_title(item["title"]), start_utc=start,
        venue="TivoliVredenburg", city="Utrecht", country="NL", lat=COORDS[0], lon=COORDS[1],
        status=status,
        sale_start=local_naive_to_utc(offers.get("validFrom"), max_year=(now or datetime.now()).year + 3),
    )


def fetch_upcoming(db, now: datetime, matcher=None, **_) -> list[VenueEvent]:
    items = crawl_listing()
    cands = {it["id"]: it for it in items if is_candidate(matcher, names_from_title(it["title"]))}
    print(f"{SOURCE}: {len(items)} listed, {len(cands)} match your artists")
    events = fetch_cached(db, SOURCE, [(i, it["url"], it["date"]) for i, it in cands.items()],
                          lambda p, i, u: parse_event(p, cands[i], now), now, delay_s=REQUEST_DELAY_S,
                          matcher=matcher)
    for ev in events:  # the listing is current every run; cached pages may not be
        if cands.get(ev.event_id, {}).get("status", "scheduled") != "scheduled":
            ev.status = cands[ev.event_id]["status"]
    return events

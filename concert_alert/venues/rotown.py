"""Rotown (Rotterdam) - also its shows at Maassilo, Theater Rotterdam etc.

How it works (checked Dec 2026): the homepage embeds a schema.org JSON-LD Event
block for every upcoming event (~115): name, startDate (local wall-clock time,
matches the event page), location.name, offers.availability. One request per run,
no event pages - which also respects robots.txt's "Crawl-delay: 10".
Rotown doesn't publish sale dates, so there are no sale reminders.
"""
from __future__ import annotations

import html
from datetime import datetime

from .. import http
from .common import check_listing, VenueEvent, jsonld_events, local_naive_to_utc, names_from_title, status_from_label

SOURCE = "rotown"
LISTING = "https://www.rotown.nl/"
COORDS = (51.9175, 4.4698)  # Nieuwe Binnenweg 19; its other venues are all in Rotterdam


def parse_listing(page: str) -> list[VenueEvent]:
    out = []
    for ev in jsonld_events(page):
        url = ev.get("url") or ""
        if "/agenda/" not in url:
            continue
        name = html.unescape(ev.get("name", "")).strip()
        offers = ev.get("offers") or {}
        if isinstance(offers, list):
            offers = offers[0] if offers else {}
        avail = str(offers.get("availability") or "")
        status = "soldout" if "SoldOut" in avail else status_from_label(name)
        room = html.unescape((ev.get("location") or {}).get("name") or "").strip()
        out.append(VenueEvent(
            source=SOURCE, event_id=url.rstrip("/").rsplit("/", 1)[-1], url=url, title=name,
            performers=names_from_title(name), start_utc=local_naive_to_utc(ev.get("startDate")),
            venue=room if room and room != "Rotown" else "Rotown", city="Rotterdam", country="NL",
            lat=COORDS[0], lon=COORDS[1], status=status, sale_start=None))
    return out


def fetch_upcoming(db, now: datetime, **_) -> list[VenueEvent]:
    page = http.request_text(LISTING)
    parsed = parse_listing(page)
    check_listing(SOURCE, page, len(parsed))
    events = [e for e in parsed if e.start_utc and datetime.fromisoformat(e.start_utc) >= now]
    print(f"{SOURCE}: {len(events)} upcoming events (listing only)")
    return events

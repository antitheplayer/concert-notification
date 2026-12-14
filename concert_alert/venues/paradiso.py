"""Paradiso (Amsterdam) - also covers shows it promotes at Bitterzoet, Tolhuistuin, Parallel etc.

How it works (no API key, no internal endpoints):
  * https://www.paradiso.nl/sitemap.xml lists every event ever, split into
    event_1.xml, event_2.xml, ... of 100 URLs each, sorted by event date
    NEWEST FIRST. So we walk it from the top and stop once we hit a run of
    events that are already in the past.
  * Each event page carries schema.org JSON-LD: name, startDate, location,
    performer[], offers.validFrom (= ticket sale start), availability.
  * Pages are cached in SQLite, so after the first run only new events (and
    a periodic refresh of upcoming ones) are fetched. robots.txt allows this.

Known data quirk (checked Dec 2026): JSON-LD `startDate` holds the UTC clock
time but labels it with the local offset, e.g. a show starting 19:30 CET is
written "18:30:00+01:00", and 20:30 CEST is "18:30:00+02:00". `offers.validFrom`
is correct UTC. `fix_start` compensates; if Paradiso ever fixes their output,
show times will be off by 1-2 h (dates stay right except for post-midnight shows).
"""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Iterator

from .. import http
from ..ticketmaster import normalize
from .common import VenueEvent, jsonld_events, names_from_title, needs_refresh, IDLE_REFRESH_BUDGET

SOURCE = "paradiso"
BASE = "https://www.paradiso.nl"
SITEMAP_INDEX = BASE + "/sitemap.xml"
REQUEST_DELAY_S = 1.0          # be polite: one page per second
STOP_AFTER_PAST = 15           # consecutive past events before we stop walking
MAX_FETCHES_PER_RUN = 700      # hard cap; the first run needs ~one per upcoming event

# Paradiso's own address; its other rooms (Bitterzoet, Tolhuistuin, Parallel, ...)
# are all in central Amsterdam, a few km at most - irrelevant at our resolution.
CITY_COORDS = {"amsterdam": (52.3622, 4.8838)}

_SITEMAP_FILE_RE = re.compile(r"<loc>([^<]*/sitemap/event_(\d+)\.xml)</loc>")
_URL_BLOCK_RE = re.compile(r"<url>(.*?)</url>", re.S)
_LOC_ID_RE = re.compile(r"<loc>[^<]*/(\d+)</loc>")
_EN_LINK_RE = re.compile(r'<xhtml:link\s+href="([^"]+)"\s+hreflang="en"')


def fix_start(start: str) -> str | None:
    """'2026-12-07T18:30:00+01:00' (really 18:30 UTC) -> '2026-12-07T18:30:00+00:00'."""
    try:
        naive = datetime.fromisoformat(start).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None
    return naive.replace(tzinfo=timezone.utc).isoformat()


def sitemap_entries() -> Iterator[tuple[str, str]]:
    """Yield (event_id, english_url) newest event first, fetching sitemap files lazily."""
    index = http.request_text(SITEMAP_INDEX)
    files = sorted(((int(n), url) for url, n in _SITEMAP_FILE_RE.findall(index)))
    for _, url in files:
        for block in _URL_BLOCK_RE.findall(http.request_text(url)):
            m = _LOC_ID_RE.search(block)
            if not m:
                continue
            en = _EN_LINK_RE.search(block)
            yield m.group(1), en.group(1) if en else f"{BASE}/en/program/x/{m.group(1)}"


def parse_event(html: str, event_id: str, url: str) -> VenueEvent | None:
    events = jsonld_events(html)
    if not events:
        return None
    ev = events[0]
    loc = ev.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    addr = loc.get("address") or {}
    city = addr.get("addressLocality") or "Amsterdam"
    lat, lon = CITY_COORDS.get(city.casefold(), (None, None))

    performers = [p.get("name", "").strip() for p in (ev.get("performer") or [])
                  if isinstance(p, dict) and p.get("name")]
    # performer[] is often incomplete ("Osees + DMBQ" lists only Osees) or missing
    # entirely, so add names parsed from the title that aren't already there.
    seen = {normalize(p) for p in performers}
    for name in names_from_title(ev.get("name", "")):
        if normalize(name) not in seen:
            performers.append(name)
            seen.add(normalize(name))

    offers = ev.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    availability = str(offers.get("availability", ""))
    ev_status = str(ev.get("eventStatus", ""))
    if "Cancelled" in ev_status:
        status = "cancelled"
    elif "Postponed" in ev_status or "Rescheduled" in ev_status:
        status = "postponed"
    elif "SoldOut" in availability:
        status = "soldout"
    else:
        status = "scheduled"

    return VenueEvent(
        source=SOURCE, event_id=str(event_id), url=ev.get("url") or url,
        title=ev.get("name", ""), performers=performers,
        start_utc=fix_start(ev.get("startDate")),
        venue=loc.get("name") or "Paradiso", city=city,
        country=addr.get("addressCountry") or "NL", lat=lat, lon=lon,
        status=status, sale_start=offers.get("validFrom"),
        extra={"ticket_url": offers.get("url"), "price": offers.get("price")},
    )


def fetch_upcoming(db, now: datetime, matcher=None, **_) -> list[VenueEvent]:
    """Walk the sitemap newest-first, using the cache; return upcoming events.
    Cached pages are re-fetched per common.needs_refresh (often for your artists' shows,
    rarely and rate-limited for everything else)."""
    upcoming: list[VenueEvent] = []
    past_streak = fetches = 0
    budget = [IDLE_REFRESH_BUDGET]

    for event_id, url in sitemap_entries():
        cached = db.get_venue_event(SOURCE, event_id)
        ev = None
        if cached:
            ev = VenueEvent.from_json(cached["data"]) if cached["data"] else None
            start = datetime.fromisoformat(cached["start_utc"]) if cached["start_utc"] else None
            is_past = start is not None and start < now
            fresh = is_past or not needs_refresh(cached, now, matcher, budget)
            if is_past or fresh:
                if is_past:
                    past_streak += 1
                    if past_streak >= STOP_AFTER_PAST:
                        break
                    continue
                past_streak = 0
                if ev:
                    upcoming.append(ev)
                continue

        if fetches >= MAX_FETCHES_PER_RUN:
            print(f"paradiso: hit fetch cap ({MAX_FETCHES_PER_RUN}); continuing next run", file=sys.stderr)
            break
        if fetches:
            time.sleep(REQUEST_DELAY_S)
        fetches += 1
        if fetches % 50 == 0:
            print(f"  paradiso: fetched {fetches} event pages...")
        try:
            ev = parse_event(http.request_text(url), event_id, url)
        except http.HttpError as e:
            print(f"warning: paradiso {event_id}: {e}", file=sys.stderr)
            continue
        db.put_venue_event(SOURCE, event_id, ev.to_json() if ev else None,
                           ev.start_utc if ev else None, now.isoformat())

        if ev and ev.start_utc and datetime.fromisoformat(ev.start_utc) < now:
            past_streak += 1
            if past_streak >= STOP_AFTER_PAST:
                break
            continue
        past_streak = 0
        if ev:
            upcoming.append(ev)

    print(f"paradiso: {len(upcoming)} upcoming events ({fetches} pages fetched)")
    return upcoming

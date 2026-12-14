"""Paard (Den Haag).

How it works (checked Dec 2026):
  * https://www.paard.nl/event/ (the programme page) embeds a schema.org JSON-LD
    Event block for EVERY upcoming event - one request lists the whole programme.
    But its times are an hour early and its offers.validFrom is junk (years like 8390),
    so it is only used for discovery (URL + date).
  * Each event page has a correct JSON-LD Event: startDate (= show start, local
    wall-clock time, no offset), offers.validFrom (sale start, local), availability
    (InStock / SoldOut / Discontinued = cancelled), location.name (the room).
  * The support act is only in the page body: "<strong>SUPPORT: NATHAN SALSBURG</strong>".
robots.txt only disallows /wp-admin.
"""
from __future__ import annotations

import html
import re
from datetime import datetime

from .. import http
from .common import (check_listing, VenueEvent, fetch_cached, jsonld_events, local_naive_to_utc,
                     names_from_title, parse_lineup, text_of)

SOURCE = "paard"
LISTING = "https://www.paard.nl/event/"
REQUEST_DELAY_S = 1.0
COORDS = (52.0766, 4.3090)  # Prinsegracht 12, Den Haag

_SUPPORT_RE = re.compile(r"(?i)\bsupports?\s*:\s*([^\n]+)")


def _slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1]


def _status(availability: str, name: str) -> str:
    upper = name.upper()
    if "Discontinued" in availability or "GEANNULEERD" in upper or "AFGELAST" in upper:
        return "cancelled"
    if "VERPLAATST" in upper:
        return "postponed"
    if "SoldOut" in availability or "UITVERKOCHT" in upper:
        return "soldout"
    return "scheduled"


def listing_status(page: str) -> dict[str, str]:
    """slug -> status as shown on the programme page. More reliable than the event
    page: e.g. Tessa Rose Jackson was SoldOut in the listing but InStock on its page."""
    return {_slug(ev.get("url") or ""): _status(str((ev.get("offers") or {}).get("availability", "")),
                                                 html.unescape(ev.get("name", "")))
            for ev in jsonld_events(page)}


def listing_items(page: str):
    """[(slug, url, 'YYYY-MM-DD')] from the programme page's JSON-LD blocks."""
    seen, out = set(), []
    for ev in jsonld_events(page):
        url = ev.get("url") or ""
        if "/event/" not in url or url.rstrip("/").endswith("/event"):
            continue
        slug = _slug(url)
        if slug in seen:
            continue
        seen.add(slug)
        out.append((slug, url, (ev.get("startDate") or "")[:10] or None))
    return out


def parse_event(page: str, event_id: str, url: str, now: datetime | None = None) -> VenueEvent | None:
    events = jsonld_events(page)
    if not events:
        return None
    # the page may also embed related events; take the one describing this page
    ev = next((e for e in events if _slug(e.get("url") or "") == event_id), events[0])
    max_year = (now or datetime.now()).year + 3
    name = html.unescape(ev.get("name", "")).strip()
    offers = ev.get("offers") or {}
    status = _status(str(offers.get("availability", "")), name)

    performers = names_from_title(name)
    m = _SUPPORT_RE.search(text_of(page))
    if m:
        performers += [p for p in parse_lineup(m.group(1)) if p not in performers]

    loc = ev.get("location") or {}
    room = html.unescape(loc.get("name") or "").strip()
    return VenueEvent(
        source=SOURCE, event_id=event_id, url=ev.get("url") or url, title=name,
        performers=performers, start_utc=local_naive_to_utc(ev.get("startDate")),
        venue=f"Paard ({room})" if room else "Paard", city="Den Haag", country="NL",
        lat=COORDS[0], lon=COORDS[1], status=status,
        sale_start=local_naive_to_utc(offers.get("validFrom"), max_year=max_year),
    )


def fetch_upcoming(db, now: datetime, matcher=None, **_) -> list[VenueEvent]:
    page = http.request_text(LISTING)
    check_listing(SOURCE, page, len(listing_items(page)))
    events = fetch_cached(db, SOURCE, listing_items(page), lambda p, i, u: parse_event(p, i, u, now),
                          now, delay_s=REQUEST_DELAY_S, matcher=matcher)
    # The listing is re-read every run, so it also keeps cached pages' status current.
    statuses = listing_status(page)
    for ev in events:
        if statuses.get(ev.event_id, "scheduled") != "scheduled":
            ev.status = statuses[ev.event_id]
    return events

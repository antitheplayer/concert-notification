"""Melkweg (Amsterdam).

How it works (checked Dec 2026):
  * https://www.melkweg.nl/server-sitemap-index.xml lists the current agenda,
    ~250 events in /en/ and /nl/ versions. The URL ends in the date:
    /en/agenda/kadavar-09-12-2026. Past events are skipped without fetching.
  * Each event page is a Next.js page whose embedded __NEXT_DATA__ JSON holds
    the event record (pageProps.pageData.attributes.metadata):
      name, artists ("Support: A / B"), profile (Concert / Clubnacht / Film / ...),
      starttime (UTC, = doors), start_presale (UTC), status ("Gepubliceerd",
      "Uitverkocht", ...), locations (["MAX"], ["OZ"], ...).
    This is the page's own server-rendered data, not an authenticated API.
  * Tickets are sold via Ticketmaster, so with a TM key the same show can come
    from both sources; the pipeline's same-artist/same-day/same-city dedupe handles it.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime

from .. import http
from .common import check_listing, VenueEvent, fetch_cached, names_from_title, parse_lineup

SOURCE = "melkweg"
SITEMAP = "https://www.melkweg.nl/server-sitemap-index.xml"
REQUEST_DELAY_S = 1.0
COORDS = (52.3647, 4.8812)  # Lijnbaansgracht 234a
KEEP_PROFILES = {"concert", "clubnacht"}  # skip Film, Expo, Verhuur (rentals), Overig
ROOMS = {"MAX": "Max", "OZ": "Oude Zaal", "UP": "Upstairs", "ANN / Annie": "Annie",
         "ANN": "Annie", "CINEMA": "Cinema", "EXPO": "Expo"}

_AGENDA_RE = re.compile(r"<loc>(https://www\.melkweg\.nl/(en|nl)/agenda/([^<]+?-(\d{2})-(\d{2})-(\d{4})))/?</loc>")
_NEXT_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def sitemap_items(xml: str):
    """[(slug, url, 'YYYY-MM-DD')], English URL preferred, Dutch-only events kept."""
    by_slug: dict[str, tuple] = {}
    for url, lang, slug, dd, mm, yyyy in _AGENDA_RE.findall(xml):
        if slug not in by_slug or lang == "en":
            by_slug[slug] = (slug, url, f"{yyyy}-{mm}-{dd}")
    return sorted(by_slug.values(), key=lambda x: x[2])


def _utc(s: str | None) -> str | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return None


def parse_event(page: str, event_id: str, url: str) -> VenueEvent | None:
    m = _NEXT_RE.search(page)
    if not m:
        return None
    try:
        attrs = json.loads(m.group(1))["props"]["pageProps"]["pageData"]["attributes"]
    except (KeyError, TypeError, json.JSONDecodeError):
        return None
    md = attrs.get("metadata") or {}
    if (md.get("profile") or "").casefold() not in KEEP_PROFILES or md.get("private_event"):
        return None

    name = html.unescape(md.get("name") or attrs.get("title") or "").strip()
    performers = names_from_title(name)
    performers += [p for p in parse_lineup(md.get("artists")) if p not in performers]

    st = (md.get("status") or "").casefold()
    if "geannuleerd" in st or "afgelast" in st or "cancel" in st:
        status = "cancelled"
    elif "verplaatst" in st or "postpon" in st:
        status = "postponed"
    elif "uitverkocht" in st or "sold" in st:
        status = "soldout"
    else:
        status = "scheduled"

    rooms = [ROOMS.get(r, r) for r in md.get("locations") or []]
    return VenueEvent(
        source=SOURCE, event_id=event_id, url=url, title=name, performers=performers,
        start_utc=_utc(md.get("starttime") or attrs.get("starttime")),
        venue=f"Melkweg ({', '.join(rooms)})" if rooms else "Melkweg",
        city="Amsterdam", country="NL", lat=COORDS[0], lon=COORDS[1], status=status,
        sale_start=_utc(md.get("start_presale")),
        extra={"ticket_url": md.get("ticketLink"), "profile": md.get("profile")},
    )


def fetch_upcoming(db, now: datetime, matcher=None, **_) -> list[VenueEvent]:
    xml = http.request_text(SITEMAP)
    items = sitemap_items(xml)
    check_listing(SOURCE, xml, len(items))
    return fetch_cached(db, SOURCE, items, parse_event, now, delay_s=REQUEST_DELAY_S, matcher=matcher)

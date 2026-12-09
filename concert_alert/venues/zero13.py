"""013 (Tilburg).

How it works (checked Dec 2026): https://www.013.nl/programma lists every upcoming
event (~140) on one page. Each card is an <article x-show="showEvent(ID)"> with the
title, a <time datetime="2026-12-15T20:00:00+01:00"> (correct offset) and an
"Uitverkocht" ribbon when sold out. That is all we need, so no event pages are
fetched. 013 does not publish ticket sale dates, so there are no sale reminders.
"""
from __future__ import annotations

import html
import re
from datetime import datetime

from .. import http
from .common import check_listing, VenueEvent, names_from_title, status_from_label

SOURCE = "013"
LISTING = "https://www.013.nl/programma"
COORDS = (51.557738, 5.092839)  # from 013's own JSON-LD

_ART_RE = re.compile(r'<article x-show="showEvent\((\d+)\)">(.*?)</article>', re.S)
_HREF_RE = re.compile(r'href="(https://www\.013\.nl/programma/\d+/[^"]+)"')
_TITLE_RE = re.compile(r"<h2[^>]*>(.*?)</h2>", re.S)
_TIME_RE = re.compile(r'<time datetime="([^"]+)"')
_RIBBON_RE = re.compile(r'class="ribbon_basic[^"]*">\s*([^<]*?)\s*<')


def parse_listing(page: str) -> list[VenueEvent]:
    out = []
    for event_id, block in _ART_RE.findall(page):
        href, title, when = _HREF_RE.search(block), _TITLE_RE.search(block), _TIME_RE.search(block)
        if not (title and when):
            continue
        start = _to_utc(when.group(1))
        if not start:
            continue
        name = html.unescape(re.sub(r"<[^>]+>", "", title.group(1))).strip()
        ribbon = " ".join(_RIBBON_RE.findall(block))
        out.append(VenueEvent(
            source=SOURCE, event_id=event_id, url=href.group(1) if href else LISTING, title=name,
            performers=names_from_title(name), start_utc=start,
            venue="013", city="Tilburg", country="NL", lat=COORDS[0], lon=COORDS[1],
            status=status_from_label(ribbon), sale_start=None))
    return out


def _to_utc(s: str) -> str | None:
    from datetime import timezone
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.astimezone(timezone.utc).isoformat() if d.tzinfo else None


def fetch_upcoming(db, now: datetime, **_) -> list[VenueEvent]:
    page = http.request_text(LISTING)
    parsed = parse_listing(page)
    check_listing(SOURCE, page, len(parsed))
    events = [e for e in parsed if e.start_utc and datetime.fromisoformat(e.start_utc) >= now]
    print(f"{SOURCE}: {len(events)} upcoming events (listing only)")
    return events

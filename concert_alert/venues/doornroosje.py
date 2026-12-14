"""Doornroosje (Nijmegen) - also its shows at Merleyn, De Vereeniging, Waalhalla, ...

How it works (checked Dec 2026):
  * /programma/ lists every upcoming event (~120) on one page, grouped under
    <h2 class="c-program__month">december 2026</h2>. Each item has the day
    ("di 08 dec"), the title, the support ("+ Radhika") and a status
    ("Uitverkocht | resale tickets", "Afgelast", "Verplaatst", "Laatste kaarten").
  * Event pages (fetched only for events matching your artists) have the ticket
    button with data-insale="2026-12-11T11:00:00+01:00" (sale start, correct offset)
    and JSON-LD whose startDate is the LOCAL time mislabelled as UTC
    ("20:15:00+00:00" for a 20:15 show), so its clock time is read as local.
"""
from __future__ import annotations

import html
import re
from datetime import datetime

from .. import http
from .common import (VenueEvent, check_listing, fetch_cached, is_candidate, jsonld_events,
                     local_naive_to_utc, names_from_title, parse_lineup, status_from_label)

SOURCE = "doornroosje"
LISTING = "https://www.doornroosje.nl/programma/"
REQUEST_DELAY_S = 1.0
COORDS = (51.8434, 5.8524)  # Stationsplein 11, Nijmegen

MONTHS = {m: i for i, m in enumerate(
    ["januari", "februari", "maart", "april", "mei", "juni", "juli", "augustus",
     "september", "oktober", "november", "december"], 1)}
SHORT = {"jan": 1, "feb": 2, "mrt": 3, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6, "jul": 7,
         "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12}

# Tolerant of attribute order, extra attributes and whitespace: the page has been seen
# to parse to zero items on some runs, so don't depend on exact markup.
_TOKEN_RE = re.compile(
    r'<h2\b[^>]*class="[^"]*c-program__month[^"]*"[^>]*>\s*([^<]+?)\s*</h2>'
    r'|<a\b([^>]*\bclass="[^"]*c-program__item\b[^"]*"[^>]*)>(.*?)</a>', re.S)
# The site is sometimes served as doornroosje.nl without "www." (links change with it):
# on 12/13 Dec 2026 that made all 250 items unrecognisable.
_HREF_RE = re.compile(r'href="(https://(?:www\.)?doornroosje\.nl/event/[^"]+?)/?"')
_DATE_RE = re.compile(r'c-program__date"[^>]*>\s*<span[^>]*>[^<]*</span>\s*<span[^>]*>\s*(\d{1,2})\s*</span>'
                      r'\s*<span[^>]*>\s*([A-Za-z]+)\.?\s*</span>')
_MAIN_RE = re.compile(r'c-program__title--main">(.*?)</span>', re.S)
_SMALL_RE = re.compile(r'c-program__title--small">(.*?)</span>', re.S)
_STATUS_RE = re.compile(r'class="c-program__status">(.*?)</div>', re.S)
_INSALE_RE = re.compile(r'data-insale="([^"]+)"')


def _text(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def listing_items(page: str, today=None) -> list[dict]:
    from datetime import date
    today = today or date.today()
    items, year, month = [], None, None
    for head, attrs, body in _TOKEN_RE.findall(page):
        if head:
            parts = head.casefold().split()
            if len(parts) == 2 and parts[0] in MONTHS and parts[1].isdigit():
                month, year = MONTHS[parts[0]], int(parts[1])
            continue
        href = _HREF_RE.search(attrs)
        d, main = _DATE_RE.search(body), _MAIN_RE.search(body)
        if not (href and d and main):
            continue
        url = href.group(1)
        m = SHORT.get(d.group(2).casefold()[:3])
        if m is None:
            continue
        if year is None or month is None:
            # no month header seen: take the first occurrence of that day on/after today
            y = today.year + (1 if (m, int(d.group(1))) < (today.month, today.day) else 0)
        else:
            y = year + 1 if m < month else year  # safety for items crossing a year boundary
        title = _text(main.group(1))
        small = _SMALL_RE.search(body)
        support = parse_lineup(_text(small.group(1)).lstrip("+ ").strip()) if small else []
        status = _STATUS_RE.search(body)
        items.append({"id": url.rstrip("/").rsplit("/", 1)[-1], "url": url + "/", "title": title,
                      "date": f"{y}-{m:02d}-{int(d.group(1)):02d}",
                      "performers": names_from_title(title) + [s for s in support if s],
                      "status": status_from_label(_text(status.group(1)) if status else "")})
    return items


def parse_event(page: str, item: dict) -> VenueEvent:
    events = jsonld_events(page)
    ev = events[0] if events else {}
    # local clock time mislabelled "+00:00" -> drop the offset, read as Amsterdam time
    start = local_naive_to_utc((ev.get("startDate") or "")[:16] or None) \
        or local_naive_to_utc(item["date"] + "T20:00")
    insale = _INSALE_RE.search(page)
    status = item["status"]
    ev_status = str(ev.get("eventStatus", ""))
    if status == "scheduled" and "Cancelled" in ev_status:
        status = "cancelled"
    elif status == "scheduled" and ("Postponed" in ev_status or "Rescheduled" in ev_status):
        status = "postponed"
    room = html.unescape((ev.get("location") or {}).get("name") or "Doornroosje").strip()
    return VenueEvent(
        source=SOURCE, event_id=item["id"], url=item["url"], title=item["title"],
        performers=item["performers"], start_utc=start, venue=room, city="Nijmegen", country="NL",
        lat=COORDS[0], lon=COORDS[1], status=status,
        sale_start=_utc(insale.group(1)) if insale else None)


def _utc(s: str) -> str | None:
    from datetime import timezone
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d.astimezone(timezone.utc).isoformat() if d.tzinfo else local_naive_to_utc(s)


def fetch_upcoming(db, now: datetime, matcher=None, **_) -> list[VenueEvent]:
    page = http.request_text(LISTING)
    items = listing_items(page, now.date())
    check_listing(SOURCE, page, len(items))
    cands = {it["id"]: it for it in items if is_candidate(matcher, it["performers"])}
    print(f"{SOURCE}: {len(items)} listed, {len(cands)} match your artists")
    events = fetch_cached(db, SOURCE, [(i, it["url"], it["date"]) for i, it in cands.items()],
                          lambda p, i, u: parse_event(p, cands[i]), now, delay_s=REQUEST_DELAY_S,
                          matcher=matcher)
    for ev in events:  # listing status is current every run
        if cands.get(ev.event_id, {}).get("status", "scheduled") != "scheduled":
            ev.status = cands[ev.event_id]["status"]
    return events

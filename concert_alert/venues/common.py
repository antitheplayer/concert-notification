"""Shared bits for venue scrapers: the event record, JSON-LD extraction, name parsing."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field


@dataclass
class VenueEvent:
    source: str
    event_id: str
    url: str
    title: str
    performers: list[str]          # in billing order; first = headliner
    start_utc: str | None          # ISO, UTC
    venue: str
    city: str
    country: str
    lat: float | None = None
    lon: float | None = None
    status: str = "scheduled"      # scheduled | soldout | cancelled | postponed
    sale_start: str | None = None  # ISO, UTC
    extra: dict = field(default_factory=dict)

    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, s: str) -> "VenueEvent":
        return cls(**json.loads(s))


_LD_RE = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)


def jsonld_events(html: str) -> list[dict]:
    """All schema.org Event objects in a page (handles lists and @graph)."""
    out = []
    for raw in _LD_RE.findall(html):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            obj = stack.pop()
            if not isinstance(obj, dict):
                continue
            if "@graph" in obj:
                stack.extend(obj["@graph"])
            t = obj.get("@type")
            types = t if isinstance(t, list) else [t]
            if any(isinstance(x, str) and x.endswith("Event") for x in types):
                out.append(obj)
    return out


_TIME_SUFFIX = re.compile(r"\s+-\s+\d{1,2}[:.]\d{2}\s*$")  # "Lelo - 19:30"
_STATUS_TAG = re.compile(r"\s*\[[^\]]*\]|\s*\((?=[^)]*(?:uitverkocht|sold out|extra show|geannuleerd|"
                         r"cancel|verplaatst|postpon|afgelast|new date|nieuwe datum))[^)]*\)", re.I)


def names_from_title(title: str) -> list[str]:
    """Best-effort performer names when a page has no performer list.
    'Bente + Brittneysgat' -> ['Bente', 'Brittneysgat'];
    'Cloudy June - Berlin Melancholia Tour' -> ['Cloudy June'];
    'Charlotte Sands: Satellite Tour' -> ['Charlotte Sands'].
    '&' is NOT split on: too many band names contain it (Angus & Julia Stone)."""
    t = _STATUS_TAG.sub("", title.strip())       # "John Illsley [GEANNULEERD]"
    t = _TIME_SUFFIX.sub("", t)
    t = re.split(r"\s+[-–—|]\s+|:\s+", t, maxsplit=1)[0]  # also "De Niemanders | Theatertour"
    parts = [p.strip() for p in re.split(r"\s+\+\s+", t) if p.strip()]
    return parts or [title.strip()]


# ---------------------------------------------------------------- shared helpers

import html as _html
import sys as _sys
import time as _time
from datetime import datetime as _dt, timedelta as _td, timezone as _tz
from ..tz import get_tz as _get_tz

AMSTERDAM = _get_tz("Europe/Amsterdam")  # venue sites are all in the Netherlands
_LINEUP_PREFIX = re.compile(r"^\s*(supports?|support acts?|a-z|line-?up|met|with|dj'?s)\s*:\s*", re.I)
_LINEUP_SPLIT = re.compile(r"\s*/\s*|\s*,\s*|\s+\+\s+|\s+b2b\s+|\s*\n\s*", re.I)
_PLACEHOLDERS = {"tba", "tbc", "tba.", "t.b.a.", "more tba", "nog niet bekend", "volgt", "special guest",
                 "special guests", "+ more", "more"}


def text_of(fragment: str) -> str:
    """HTML -> plain text with paragraph/line breaks kept as newlines."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>|</div>|</section>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = _html.unescape(s).replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", s)


def parse_lineup(s: str | None) -> list[str]:
    """'Support: A / B', 'Supports: A, B', 'A-Z: X b2b Y / Host: Z' -> ['A', 'B', ...]."""
    if not s:
        return []
    s = _LINEUP_PREFIX.sub("", _html.unescape(s).strip())
    out = []
    for part in _LINEUP_SPLIT.split(s):
        part = re.sub(r"(?i)^(host|mc|support)\s*:\s*", "", part.strip()).strip(" .-")
        if part and part.casefold() not in _PLACEHOLDERS and not part.lower().startswith("introductie"):
            out.append(part)
    return out


def local_naive_to_utc(s: str | None, max_year: int | None = None) -> str | None:
    """'2027-04-15T19:00' (Amsterdam wall clock) -> UTC ISO. Rejects junk years."""
    if not s:
        return None
    try:
        d = _dt.fromisoformat(s)
    except ValueError:
        return None
    if max_year and not (2000 <= d.year <= max_year):
        return None  # e.g. Paard's listing has validFrom years like 8390
    if d.tzinfo is None:
        d = d.replace(tzinfo=AMSTERDAM)
    return d.astimezone(_tz.utc).isoformat()


REFRESH_DAYS = 3        # re-check shows by YOUR artists this often (sale dates, sold out, ...)
IDLE_REFRESH_DAYS = 30  # other shows: rarely (catches e.g. a support act added later)
IDLE_REFRESH_BUDGET = 25  # ...and at most this many per run, so refreshes never come in bursts


def needs_refresh(cached, now: _dt, matcher, budget: list[int]) -> bool:
    """Decide whether a cached page is due for re-fetching. budget is a 1-element list
    (mutable counter) of idle refreshes still allowed this run."""
    age = now - _dt.fromisoformat(cached["fetched_at"])
    if age < _td(days=REFRESH_DAYS):
        return False
    ev = VenueEvent.from_json(cached["data"]) if cached["data"] else None
    if matcher is None or (ev and is_candidate(matcher, ev.performers)):
        return True
    if age >= _td(days=IDLE_REFRESH_DAYS) and budget[0] > 0:
        budget[0] -= 1
        return True
    return False


def fetch_cached(db, source: str, items, parse, now: _dt, *, delay_s: float = 1.0,
                 matcher=None, max_fetches: int = 700) -> list["VenueEvent"]:
    """Generic cached page walk for venues whose listing already gives URL + date.

    items: iterable of (event_id, url, date_hint 'YYYY-MM-DD' or None)
    parse(html, event_id, url) -> VenueEvent | None   (None = not a concert / unusable)
    Past items are skipped without fetching; fresh cache entries are reused.
    """
    from .. import http  # local import keeps common.py free of package cycles
    today = now.astimezone(AMSTERDAM).date().isoformat()
    budget = [IDLE_REFRESH_BUDGET]
    out, fetches = [], 0
    for event_id, url, date_hint in items:
        if date_hint and date_hint < today:
            continue
        cached = db.get_venue_event(source, event_id)
        if cached and not needs_refresh(cached, now, matcher, budget):
            if cached["data"]:
                ev = VenueEvent.from_json(cached["data"])
                if ev.start_utc and _dt.fromisoformat(ev.start_utc) >= now:
                    out.append(ev)
            continue
        if fetches >= max_fetches:
            print(f"{source}: hit fetch cap ({max_fetches}); continuing next run", file=_sys.stderr)
            break
        if fetches and delay_s:
            _time.sleep(delay_s)
        fetches += 1
        if fetches % 50 == 0:
            print(f"  {source}: fetched {fetches} event pages...")
        try:
            ev = parse(http.request_text(url), event_id, url)
        except Exception as e:  # one odd page must not stop the walk
            print(f"warning: {source} {event_id}: {e}", file=_sys.stderr)
            continue
        start = ev.start_utc if ev else (date_hint and f"{date_hint}T12:00:00+00:00")
        db.put_venue_event(source, event_id, ev.to_json() if ev else None, start, now.isoformat())
        if ev and ev.start_utc and _dt.fromisoformat(ev.start_utc) >= now:
            out.append(ev)
    print(f"{source}: {len(out)} upcoming events ({fetches} pages fetched)")
    return out


def status_from_label(text: str | None) -> str:
    """Dutch/English status labels shown on programme pages -> our status."""
    t = (text or "").casefold()
    if any(w in t for w in ("geannuleerd", "afgelast", "cancel")):
        return "cancelled"
    if any(w in t for w in ("verplaatst", "postpon", "nieuwe datum")):
        return "postponed"
    if any(w in t for w in ("uitverkocht", "sold out", "soldout")):
        return "soldout"
    return "scheduled"


def is_candidate(matcher, names) -> bool:
    """True if any name matches one of your artists (or no matcher was given)."""
    return matcher is None or any(matcher.match(n)[0] is not None for n in names)


DEBUG_DIR = "debug"
DEBUG_KEEP = 5


def check_listing(source: str, page: str, count: int) -> None:
    """A listing that parses to zero events is almost always a changed or odd page,
    not an empty programme. Say so loudly and keep a copy to diagnose it."""
    if count:
        return
    from pathlib import Path
    d = Path(DEBUG_DIR)
    try:
        d.mkdir(exist_ok=True)
        stamp = _dt.now(_tz.utc).strftime("%Y%m%dT%H%M%SZ")
        path = d / f"{source}-{stamp}.html"
        path.write_text(page, encoding="utf-8")
        for old in sorted(d.glob(f"{source}-*.html"))[:-DEBUG_KEEP]:
            old.unlink(missing_ok=True)
        saved = f"saved to {path}"
    except OSError as e:
        saved = f"could not save a copy: {e}"
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    print(f"warning: {source}: listing parsed to 0 events ({len(page)} bytes, title "
          f"{_html.unescape(title.group(1)).strip()[:60]!r} - {saved})" if title else
          f"warning: {source}: listing parsed to 0 events ({len(page)} bytes - {saved})", file=_sys.stderr)

"""Ticketmaster Discovery API: resolve artists to attractions, fetch their events."""
from __future__ import annotations

import math
import re
import time
import unicodedata
from dataclasses import dataclass, field

from . import http
from .config import Config

API = "https://app.ticketmaster.com/discovery/v2"
MIN_INTERVAL_S = 0.22  # Ticketmaster's default limit is 5 requests/second
_last_call = 0.0


def _get(cfg: Config, path: str, params: dict) -> dict:
    global _last_call
    wait = MIN_INTERVAL_S - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()
    return http.request_json("GET", API + path, params={**params, "apikey": cfg.ticketmaster_api_key}) or {}


# ---------------------------------------------------------------- matching

def normalize(name: str) -> str:
    """'The Black Keys' / 'Black Keys' / 'BLACK KEYS!' -> 'blackkeys'; 'Sigur Rós' -> 'sigurros'."""
    s = unicodedata.normalize("NFKD", name)
    s = "".join(c for c in s if not unicodedata.combining(c)).casefold()  # strip accents only,
    s = s.replace("&", " and ")                                           # keep e.g. Japanese
    s = re.sub(r"^the\s+", "", s.strip())
    return re.sub(r"[\W_]+", "", s)


def _is_music(obj: dict) -> bool:
    cls = obj.get("classifications") or []
    if not cls:
        return True  # unknown -> don't throw it away
    return any((c.get("segment") or {}).get("name") == "Music" for c in cls)


def pick_attraction(attractions: list[dict], spotify_id: str, name: str) -> tuple[str | None, str | None]:
    """Return (attraction_id, how_matched). Prefers an explicit Spotify link on the
    Ticketmaster attraction; falls back to an exact normalized-name match."""
    for a in attractions:
        for link in (a.get("externalLinks") or {}).get("spotify", []):
            if spotify_id in link.get("url", ""):
                return a["id"], "spotify-link"

    target = normalize(name)
    if not target:
        return None, None
    exact = [a for a in attractions if normalize(a.get("name", "")) == target]
    cands = [a for a in exact if _is_music(a)] or exact
    if not cands:
        return None, None
    if len(cands) == 1:
        return cands[0]["id"], "name"
    # Several same-named attractions: take the one with the most upcoming events.
    best = max(cands, key=lambda a: (a.get("upcomingEvents") or {}).get("_total", 0))
    return best["id"], "name-ambiguous"


def resolve_attraction(cfg: Config, spotify_id: str, name: str) -> tuple[str | None, str | None]:
    data = _get(cfg, "/attractions.json", {"keyword": name, "classificationName": "music", "size": 20})
    return pick_attraction((data.get("_embedded") or {}).get("attractions", []), spotify_id, name)


# ---------------------------------------------------------------- events

@dataclass
class Show:
    show_key: str
    tm_event_id: str
    title: str
    local_date: str
    local_time: str | None
    venue: str
    city: str
    country: str
    lat: float | None
    lon: float | None
    url: str
    status: str
    headliner: bool
    public_sale: str | None          # ISO UTC, None if TBA
    presales: list[dict] = field(default_factory=list)  # [{"name","start","end"}]

    def merge(self, other: "Show") -> None:
        """Fold a duplicate listing of the same gig into this one, so no sale
        window is lost (e.g. a VIP listing that lacks the fan presale)."""
        seen = {(p["name"], p["start"]) for p in self.presales}
        self.presales += [p for p in other.presales if (p["name"], p["start"]) not in seen]
        starts = [s for s in (self.public_sale, other.public_sale) if s]
        self.public_sale = min(starts) if starts else None
        self.headliner = self.headliner or other.headliner
        if self.status != "onsale" and other.status == "onsale":
            self.status = "onsale"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def parse_show(ev: dict, attraction_id: str) -> Show | None:
    if not _is_music(ev):
        return None  # parking passes, merch "events", etc.
    emb = ev.get("_embedded") or {}
    venue = (emb.get("venues") or [{}])[0]
    attractions = emb.get("attractions") or []
    dates = ev.get("dates") or {}
    start = dates.get("start") or {}
    local_date = start.get("localDate")
    if not local_date:
        return None
    status = (dates.get("status") or {}).get("code", "unknown")

    loc = venue.get("location") or {}
    try:
        lat, lon = float(loc["latitude"]), float(loc["longitude"])
    except (KeyError, TypeError, ValueError):
        lat = lon = None

    sales = ev.get("sales") or {}
    public = sales.get("public") or {}
    public_sale = None if public.get("startTBD") or public.get("startTBA") else public.get("startDateTime")
    presales = [{"name": p.get("name"), "start": p.get("startDateTime"), "end": p.get("endDateTime")}
                for p in sales.get("presales") or [] if p.get("startDateTime")]

    venue_id = venue.get("id") or venue.get("name") or "?"
    return Show(
        # Ticketmaster often lists one gig several times (VIP packages, resale);
        # artist + venue + date collapses those into one show.
        show_key=f"{attraction_id}|{venue_id}|{local_date}",
        tm_event_id=ev["id"],
        title=ev.get("name", ""),
        local_date=local_date,
        local_time=start.get("localTime"),
        venue=venue.get("name", "?"),
        city=(venue.get("city") or {}).get("name", "?"),
        country=(venue.get("country") or {}).get("countryCode", "?"),
        lat=lat, lon=lon,
        url=ev.get("url", ""),
        status=status,
        headliner=bool(attractions) and attractions[0].get("id") == attraction_id,
        public_sale=public_sale,
        presales=presales,
    )


def events_for_attraction(cfg: Config, attraction_id: str) -> list[dict]:
    """All upcoming events worldwide for one artist; distance filtering happens locally
    because the allowed radius depends on how much you like the artist."""
    out, page = [], 0
    while True:
        data = _get(cfg, "/events.json", {"attractionId": attraction_id, "size": 200,
                                          "page": page, "sort": "date,asc"})
        out.extend((data.get("_embedded") or {}).get("events", []))
        info = data.get("page") or {}
        page += 1
        # Discovery API caps deep paging at size*page < 1000.
        if page >= info.get("totalPages", 0) or page * 200 >= 1000:
            return out

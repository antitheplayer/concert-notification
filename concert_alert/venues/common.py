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


def names_from_title(title: str) -> list[str]:
    """Best-effort performer names when a page has no performer list.
    'Bente + Brittneysgat' -> ['Bente', 'Brittneysgat'];
    'Cloudy June - Berlin Melancholia Tour' -> ['Cloudy June'];
    'Charlotte Sands: Satellite Tour' -> ['Charlotte Sands'].
    '&' is NOT split on: too many band names contain it (Angus & Julia Stone)."""
    t = _TIME_SUFFIX.sub("", title.strip())
    t = re.split(r"\s+[-–—]\s+|:\s+", t, maxsplit=1)[0]
    parts = [p.strip() for p in re.split(r"\s+\+\s+", t) if p.strip()]
    return parts or [title.strip()]

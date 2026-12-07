"""Match a venue's performer string to one of your Spotify artists.

1. alias from config.toml [aliases]           "Venue Spelling" = "Spotify Name"
2. exact normalized name                       "The Chats" == "chats"
3. prefix + separator                          "STEVE VAI & RESIDENTIE ORKEST" -> Steve Vai
   The artist name must be followed by a real separator (&, +, and, with, met, feat., x,
   '(', '-', ':', ','), so "Pond Lake" does NOT match "Pond". The longest matching
   prefix wins ("Tim Akkerman & The Ivy League" prefers that full name if you have it).
"""
from __future__ import annotations

import re

from .ticketmaster import normalize

_SEP = re.compile(r"\s*(?:&|\+|\band\b|\ben\b|\bwith\b|\bmet\b|\bfeat\.?|\bft\.?|\bx\b|\(|[-–—:,/])\s*", re.I)
MIN_PREFIX_KEY = 3  # normalized length; avoids matching one- or two-letter names


class Matcher:
    def __init__(self, artists, aliases: dict[str, str] | None = None):
        """artists: rows with 'name' (and anything else), weight-descending."""
        self.by_name: dict[str, object] = {}
        for a in artists:
            key = normalize(a["name"])
            if key:
                self.by_name.setdefault(key, a)
        self.aliases = {normalize(k): normalize(v) for k, v in (aliases or {}).items()}

    def match(self, performer: str):
        """-> (artist_row, how) with how in {'alias', 'exact', 'prefix'}, or (None, None)."""
        key = normalize(performer)
        if not key:
            return None, None
        if key in self.aliases and self.aliases[key] in self.by_name:
            return self.by_name[self.aliases[key]], "alias"
        if key in self.by_name:
            return self.by_name[key], "exact"
        best = None
        for m in _SEP.finditer(performer):
            prefix_key = normalize(performer[:m.start()])
            if len(prefix_key) >= MIN_PREFIX_KEY and prefix_key in self.by_name:
                best = self.by_name[prefix_key]  # later separators = longer prefixes
        return (best, "prefix") if best is not None else (None, None)

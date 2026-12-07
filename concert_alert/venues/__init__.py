"""Venue scrapers for places that don't (only) sell through Ticketmaster.

Each module exposes SOURCE and fetch_upcoming(db, now) -> list[VenueEvent].
"""
from . import melkweg, paard, paradiso

SOURCES = {m.SOURCE: m for m in (paradiso, paard, melkweg)}

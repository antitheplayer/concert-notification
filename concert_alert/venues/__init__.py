"""Venue scrapers for places that don't (only) sell through Ticketmaster.

Each module exposes SOURCE and fetch_upcoming(db, now, matcher=None) -> list[VenueEvent].
"""
from . import doornroosje, melkweg, mojo, paard, paradiso, rotown, tivoli, zero13

SOURCES = {m.SOURCE: m for m in (paradiso, paard, melkweg, tivoli, zero13, rotown, doornroosje, mojo)}

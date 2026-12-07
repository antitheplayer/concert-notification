"""Venue scrapers for places that don't sell through Ticketmaster.

Each module exposes SOURCE and fetch_upcoming(db, now) -> list[VenueEvent].
"""
from . import paradiso

SOURCES = {paradiso.SOURCE: paradiso}

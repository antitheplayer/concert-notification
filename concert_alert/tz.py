"""Timezones without depending on the OS timezone database.

Windows Python has no IANA tz database unless the `tzdata` package is installed, so
ZoneInfo("Europe/Amsterdam") raises there. For Central European zones we fall back
to a built-in implementation of the EU rule: CET (UTC+1), CEST (UTC+2) from the last
Sunday of March 01:00 UTC to the last Sunday of October 01:00 UTC.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone, tzinfo

STD, DST = timedelta(hours=1), timedelta(hours=2)
EU_CENTRAL = {"Europe/Amsterdam", "Europe/Berlin", "Europe/Brussels", "Europe/Paris",
              "Europe/Warsaw", "Europe/Vienna", "Europe/Madrid", "Europe/Rome", "Europe/Copenhagen",
              "Europe/Oslo", "Europe/Stockholm", "Europe/Prague", "Europe/Zurich", "Europe/Luxembourg"}


def _last_sunday(year: int, month: int) -> datetime:
    first_next = datetime(year + (month == 12), month % 12 + 1, 1)
    last = first_next - timedelta(days=1)
    return last - timedelta(days=(last.weekday() + 1) % 7)  # weekday(): Mon=0 .. Sun=6


class EUCentral(tzinfo):
    def __init__(self, name: str = "Europe/Amsterdam"):
        self.name = name

    @staticmethod
    def _bounds(year: int) -> tuple[datetime, datetime]:
        """DST start/end as naive UTC datetimes."""
        return _last_sunday(year, 3).replace(hour=1), _last_sunday(year, 10).replace(hour=1)

    def utcoffset(self, dt):
        if dt is None:
            return STD
        start, end = self._bounds(dt.year)
        local = dt.replace(tzinfo=None, fold=0)
        if start + STD <= local < end + STD:
            return DST
        if end + STD <= local < end + DST:  # repeated hour in October
            return STD if dt.fold else DST
        return STD

    def dst(self, dt):
        return self.utcoffset(dt) - STD

    def tzname(self, dt):
        return "CEST" if self.dst(dt) else "CET"

    def fromutc(self, dt):
        utc = dt.replace(tzinfo=None)
        start, end = self._bounds(utc.year)
        if start <= utc < end:
            return (utc + DST).replace(tzinfo=self)
        local = (utc + STD).replace(tzinfo=self)
        return local.replace(fold=1) if end <= utc < end + STD else local

    def __repr__(self):
        return f"EUCentral({self.name!r})"


def get_tz(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        if name in EU_CENTRAL:
            return EUCentral(name)
        print(f"warning: timezone {name!r} unavailable (try: pip install tzdata); using UTC",
              file=sys.stderr)
        return timezone.utc

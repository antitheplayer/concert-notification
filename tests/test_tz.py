"""The built-in CET/CEST fallback must agree with the real tz database."""
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concert_alert.tz import EUCentral  # noqa: E402


class TzTest(unittest.TestCase):
    def test_matches_zoneinfo_hourly_2025_2029(self):
        real, ours = ZoneInfo("Europe/Amsterdam"), EUCentral()
        t = datetime(2025, 1, 1, tzinfo=timezone.utc)
        while t.year < 2030:
            a, b = t.astimezone(real), t.astimezone(ours)
            self.assertEqual((a.replace(tzinfo=None), a.fold, a.utcoffset()),
                             (b.replace(tzinfo=None), b.fold, b.utcoffset()), t)
            t += timedelta(minutes=30)

    def test_local_to_utc(self):
        real, ours = ZoneInfo("Europe/Amsterdam"), EUCentral()
        for s in ["2026-12-07T20:00", "2027-04-15T19:00", "2027-03-28T01:59", "2027-10-31T12:00",
                  "2026-07-01T00:30"]:
            naive = datetime.fromisoformat(s)
            self.assertEqual(naive.replace(tzinfo=real).astimezone(timezone.utc),
                             naive.replace(tzinfo=ours).astimezone(timezone.utc), s)


if __name__ == "__main__":
    unittest.main()

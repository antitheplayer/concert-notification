"""The actual logic: sync taste -> match artists -> find shows -> announce -> remind."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone, tzinfo

from . import http, spotify
from . import ticketmaster as tm
from .config import Config
from .db import DB
from .notify import Notifier

SUPPORT_FACTOR = 0.6       # a support slot is worth less than a headline show
HIGH_SCORE = 0.6           # above this, notifications get higher priority
REMATCH_AFTER_DAYS = 30    # retry unmatched artists (they may get a TM page later)
CANCELLED = {"cancelled", "canceled"}


# ---------------------------------------------------------------- time helpers

def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_iso(s: str) -> datetime:
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def local_tz(cfg: Config) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(cfg.timezone)
    except Exception:  # Windows without the 'tzdata' package
        print(f"warning: timezone {cfg.timezone!r} unavailable, using UTC", file=sys.stderr)
        return timezone.utc


def fmt_dt(s: str, tz: tzinfo) -> str:
    return parse_iso(s).astimezone(tz).strftime("%a %d %b %H:%M")


def fmt_show_date(local_date: str, local_time: str | None) -> str:
    d = datetime.strptime(local_date, "%Y-%m-%d").strftime("%a %d %b %Y")
    return f"{d} {local_time[:5]}" if local_time else d


# ---------------------------------------------------------------- artists

def sync_artists(cfg: Config, db: DB, now: datetime) -> int:
    taste = spotify.fetch_taste(cfg)
    db.replace_taste(taste)
    db.set_meta("artists_synced_at", iso(now))
    print(f"Spotify: {len(taste)} artists "
          f"({sum(a['followed'] for a in taste.values())} followed)")
    resolve_matches(cfg, db, now)
    return len(taste)


def resolve_matches(cfg: Config, db: DB, now: datetime) -> None:
    for sid, aid in cfg.overrides.items():  # manual fixes always win
        db.set_match(sid, aid or None, "override", iso(now))
    stale = iso(now - timedelta(days=REMATCH_AFTER_DAYS))
    todo = [a for a in db.artists_needing_match(stale) if a["spotify_id"] not in cfg.overrides]
    for i, a in enumerate(todo, 1):
        try:
            aid, how = tm.resolve_attraction(cfg, a["spotify_id"], a["name"])
        except http.HttpError as e:
            print(f"warning: lookup failed for {a['name']}: {e}", file=sys.stderr)
            continue
        db.set_match(a["spotify_id"], aid, how, iso(now))
        print(f"  [{i}/{len(todo)}] {a['name']}: {how or 'no match'}")


# ---------------------------------------------------------------- shows

def _sale_starts(row) -> list[tuple[str, str]]:
    """Group sale windows by start time: [(labels, iso_start)] sorted."""
    by_start: dict[str, list[str]] = {}
    for p in json.loads(row["presales"] or "[]"):
        if p.get("start"):
            by_start.setdefault(p["start"], []).append(p.get("name") or "Presale")
    if row["public_sale"]:
        by_start.setdefault(row["public_sale"], []).append("Public sale")
    return sorted(((" / ".join(v), k) for k, v in by_start.items()), key=lambda x: parse_iso(x[1]))


def _sale_summary(row, now: datetime, tz: tzinfo) -> str:
    starts = _sale_starts(row)
    upcoming = [(lbl, s) for lbl, s in starts if parse_iso(s) > now]
    if upcoming:
        return "\n".join(f"🎟 {lbl}: {fmt_dt(s, tz)}" for lbl, s in upcoming)
    if starts or row["status"] == "onsale":
        return "🎟 On sale now"
    return "🎟 Sale date not announced yet (you'll get a reminder once it is)"


def collect_shows(cfg: Config, db: DB, now: datetime, tz: tzinfo) -> int:
    today = now.astimezone(tz).date().isoformat()
    kept = 0
    for a in db.matched_artists():
        try:
            events = tm.events_for_attraction(cfg, a["tm_attraction_id"])
        except http.HttpError as e:
            print(f"warning: events failed for {a['name']}: {e}", file=sys.stderr)
            continue
        merged: dict[str, tm.Show] = {}
        for ev in events:
            show = tm.parse_show(ev, a["tm_attraction_id"])
            if show is None or show.local_date < today or show.status in CANCELLED:
                continue
            if show.show_key in merged:
                merged[show.show_key].merge(show)
            else:
                merged[show.show_key] = show
        for show in merged.values():
            score = a["weight"] * (1.0 if show.headliner else SUPPORT_FACTOR)
            if score < cfg.min_weight:
                continue
            if show.lat is None:
                # No coordinates: only trust it if it's in your own country.
                if show.country != cfg.home_country:
                    continue
                dist = None
            else:
                dist = tm.haversine_km(cfg.home_lat, cfg.home_lon, show.lat, show.lon)
                if dist > cfg.allowed_radius_km(score):
                    continue
            db.upsert_show(show, a["spotify_id"], dist, score, iso(now))
            kept += 1
    db.commit()
    return kept


def announce(cfg: Config, db: DB, notifier: Notifier, now: datetime, tz: tzinfo, first_run: bool) -> int:
    pending = db.unannounced()
    if not pending:
        return 0
    if first_run and len(pending) > 3:
        # Don't fire 40 notifications on day one; send a single digest instead.
        lines = [f"• {r['artist']} — {r['city']}, {fmt_show_date(r['local_date'], None)}" for r in pending[:12]]
        if len(pending) > 12:
            lines.append(f"…and {len(pending) - 12} more (python -m concert_alert list)")
        notifier.send(f"Concert alert is live: {len(pending)} shows near you", "\n".join(lines),
                      tags=("tada",))
        db.mark_announced([r["show_key"] for r in pending])
        return len(pending)

    for r in pending:
        where = r["venue"] + (f" · {r['distance_km']:.0f} km" if r["distance_km"] is not None else "")
        body = [fmt_show_date(r["local_date"], r["local_time"]), where]
        if not r["headliner"]:
            body.append(f"(support slot: {r['title']})")
        body.append(_sale_summary(r, now, tz))
        notifier.send(f"{r['artist']} — {r['city']}", "\n".join(body), click=r["url"],
                      priority=4 if r["score"] >= HIGH_SCORE else 3, tags=("guitar",))
        db.mark_announced([r["show_key"]])  # per show, so a crash mid-loop doesn't resend
    return len(pending)


def remind(cfg: Config, db: DB, notifier: Notifier, now: datetime, tz: tzinfo) -> int:
    horizon = now + timedelta(hours=cfg.reminder_hours)
    sent = 0
    for r in db.upcoming(now.astimezone(tz).date().isoformat()):
        done = db.reminded(r["show_key"])
        due = [(lbl, s) for lbl, s in _sale_starts(r)
               if now < parse_iso(s) <= horizon and s not in done]
        if not due:
            continue
        hours = (parse_iso(due[0][1]) - now).total_seconds() / 3600
        body = [f"{lbl}: {fmt_dt(s, tz)}" for lbl, s in due]
        body.append(f"{r['venue']}, {r['city']} · {fmt_show_date(r['local_date'], r['local_time'])}")
        notifier.send(f"⏰ {r['artist']}: tickets in {hours:.0f}h", "\n".join(body), click=r["url"],
                      priority=5 if r["score"] >= HIGH_SCORE else 4, tags=("alarm_clock",))
        db.add_reminders(r["show_key"], [s for _, s in due], iso(now))
        sent += 1
    return sent


# ---------------------------------------------------------------- entry points

def run(cfg: Config, db: DB, notifier: Notifier, now: datetime | None = None,
        force_sync: bool = False) -> dict:
    now = now or datetime.now(timezone.utc)
    tz = local_tz(cfg)
    synced = db.get_meta("artists_synced_at")
    if force_sync or not synced or now - parse_iso(synced) > timedelta(days=cfg.artist_refresh_days):
        sync_artists(cfg, db, now)
    else:
        resolve_matches(cfg, db, now)

    first_run = db.get_meta("events_checked_at") is None
    kept = collect_shows(cfg, db, now, tz)
    announced = announce(cfg, db, notifier, now, tz, first_run)
    reminded = remind(cfg, db, notifier, now, tz)
    db.set_meta("events_checked_at", iso(now))
    stats = {"shows_in_range": kept, "announced": announced, "reminders": reminded}
    print(f"Done: {stats}")
    return stats

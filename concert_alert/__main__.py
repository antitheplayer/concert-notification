"""CLI:  python -m concert_alert [-c config.toml] [--dry-run] <command>

  auth         one-time Spotify login (needs a browser)
  sync         re-read your Spotify taste and match artists on Ticketmaster
  run          the cron job: sync if stale, find shows, announce, remind
  list         show tracked artists (with match status) and upcoming shows
  test-notify  send a test push to check your ntfy setup
  matches      diagnose: every name match in the cached venue programmes, incl. filtered ones
  telegram-chat-id   find your chat id after messaging your bot (Telegram setup)
  install-schedule   Windows: run every 6 h in the background (output -> run.log)
  schedule-status    Windows: last/next run and result
  uninstall-schedule Windows: remove the scheduled task
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import config, pipeline, spotify
from .db import DB
from .notify import Notifier, telegram_bot_username, telegram_chat_ids


def cmd_list(cfg, db: DB) -> None:
    print(f"{'weight':>6}  {'F':1}  {'match':14}  artist")
    for a in db.all_artists():
        match = a["tm_match"] or ("-" if a["tm_attraction_id"] is None else "no match")
        print(f"{a['weight']:6.2f}  {'*' if a['followed'] else ' '}  {match:14}  {a['name']}  "
              f"[{a['spotify_id']}]")
    today = datetime.now(timezone.utc).date().isoformat()
    shows = db.upcoming(today)
    print(f"\n{len(shows)} upcoming shows in range:")
    for s in shows:
        dist = f"{s['distance_km']:.0f} km" if s["distance_km"] is not None else "? km"
        sale = s["public_sale"][:10] if s["public_sale"] else "TBA"
        print(f"  {s['local_date']}  {s['artist'][:28]:28}  {s['city'][:16]:16} {dist:>7}  "
              f"score {s['score']:.2f}  sale {sale}{'' if s['headliner'] else '  (support)'}")


def cmd_matches(cfg, db: DB) -> None:
    """Offline diagnosis from the cache: is matching working, and why are shows dropped?"""
    from .matching import Matcher
    from .pipeline import SUPPORT_FACTOR
    from .ticketmaster import normalize
    from .venues.common import VenueEvent

    artists = db.conn.execute("SELECT * FROM artists ORDER BY weight DESC").fetchall()
    active = [a for a in artists if a["active"]]
    matcher = Matcher(active, cfg.aliases)
    by_name = matcher.by_name
    print(f"{len(active)} active Spotify artists. Top 10 by weight:")
    for a in active[:10]:
        print(f"  {a['weight']:.2f}  {a['name']}")
    if not active:
        print("  (none - did the Spotify sync work? try: py -m concert_alert sync)")

    now = datetime.now(timezone.utc)
    per_source, hits, near = {}, [], []
    for row in db.conn.execute("SELECT source, data FROM venue_events WHERE data IS NOT NULL"):
        ev = VenueEvent.from_json(row["data"])
        if not ev.start_utc or datetime.fromisoformat(ev.start_utc) < now:
            continue
        per_source[ev.source] = per_source.get(ev.source, 0) + 1
        for i, perf in enumerate(ev.performers):
            key = normalize(perf)
            a, how = matcher.match(perf)
            if a:
                score = a["weight"] * (1 if i == 0 else SUPPORT_FACTOR)
                why = "kept" if score >= cfg.min_weight else f"DROPPED: score {score:.2f} < min_weight {cfg.min_weight}"
                if ev.status == "cancelled":
                    why = "DROPPED: cancelled"
                role = ("headliner" if i == 0 else "support") + ("" if how == "exact" else f", {how}: {a['name']}")
                hits.append((ev.start_utc[:10], ev.source, perf, a["weight"], role, why))
            elif len(key) >= 5:
                for name_key, a in by_name.items():
                    if len(name_key) >= 5 and (name_key in key or key in name_key):
                        near.append((ev.start_utc[:10], ev.source, perf, a["name"]))
    print("\nUpcoming events in cache: " + (", ".join(f"{k} {v}" for k, v in sorted(per_source.items())) or "none"))
    print(f"\nExact name matches ({len(hits)}):")
    for h in sorted(hits):
        print(f"  {h[0]}  {h[1]:9} {h[2][:30]:30} weight {h[3]:.2f} ({h[4]})  -> {h[5]}")
    print(f"\nNear-misses (partial name overlap, not matched) ({len(near)}):")
    for n in sorted(set(near))[:40]:
        print(f"  {n[0]}  {n[1]:9} {n[2][:40]:40} ~ {n[3]}")


def _log_to_file_if_windowless(config_path: Path) -> None:
    """Under pythonw.exe (scheduled runs) there is no console: sys.stdout is None and
    every print/warning would vanish. Send it all to run.log next to the config instead."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = config_path.resolve().parent / "run.log"
    if log.exists() and log.stat().st_size > 1_000_000:  # keep it from growing forever
        log.replace(log.with_suffix(".log.old"))
    f = open(log, "a", encoding="utf-8", buffering=1)
    f.write(f"\n=== {datetime.now().isoformat(timespec='seconds')} {' '.join(sys.argv[1:])} ===\n")
    sys.stdout = sys.stderr = f


def main() -> None:
    p = argparse.ArgumentParser(prog="concert_alert", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-c", "--config", default="config.toml")
    p.add_argument("--dry-run", action="store_true", help="print notifications instead of sending")
    p.add_argument("command", choices=["auth", "sync", "run", "list", "test-notify", "matches",
                                              "telegram-chat-id", "install-schedule", "schedule-status",
                                              "uninstall-schedule"])
    args = p.parse_args()
    _log_to_file_if_windowless(Path(args.config))

    if args.command in ("install-schedule", "schedule-status", "uninstall-schedule"):
        from . import schedule
        if args.command == "install-schedule":
            schedule.install(Path(args.config))
        elif args.command == "schedule-status":
            schedule.status()
        else:
            schedule.uninstall()
        return

    cfg = config.load(args.config)
    if args.command == "auth":
        spotify.authorize(cfg)
        return

    if args.command == "telegram-chat-id":
        chats = telegram_chat_ids(cfg)
        print(f"The token in config.toml belongs to bot @{telegram_bot_username(cfg)}")
        if not chats:
            print("No messages found for THAT bot. Check it's the bot you messaged; if not, copy the "
                  "token again from @BotFather (/mybots -> your bot -> API Token).\n"
                  "Otherwise send it a new message and run this again.")
        for chat_id, who in chats:
            print(f'{who}:  chat_id = "{chat_id}"   <- put this under [telegram] in config.toml')
        return

    notifier = Notifier(cfg, dry_run=args.dry_run)
    if args.command == "test-notify":
        notifier.send("Concert alert test", "If you can read this on your phone, notifications work.",
                      tags=("white_check_mark",))
        return

    db = DB(cfg.db_path)
    try:
        if args.command == "sync":
            pipeline.sync_artists(cfg, db, datetime.now(timezone.utc))
        elif args.command == "run":
            pipeline.run(cfg, db, notifier)
        elif args.command == "list":
            cmd_list(cfg, db)
        elif args.command == "matches":
            cmd_matches(cfg, db)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except BaseException:
        if sys.stderr is not None and not sys.stderr.isatty():
            import traceback
            traceback.print_exc()  # lands in run.log for scheduled runs
        raise

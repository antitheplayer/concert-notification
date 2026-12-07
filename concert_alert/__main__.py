"""CLI:  python -m concert_alert [-c config.toml] [--dry-run] <command>

  auth         one-time Spotify login (needs a browser)
  sync         re-read your Spotify taste and match artists on Ticketmaster
  run          the cron job: sync if stale, find shows, announce, remind
  list         show tracked artists (with match status) and upcoming shows
  test-notify  send a test push to check your ntfy setup
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone

from . import config, pipeline, spotify
from .db import DB
from .notify import Notifier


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


def main() -> None:
    p = argparse.ArgumentParser(prog="concert_alert", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-c", "--config", default="config.toml")
    p.add_argument("--dry-run", action="store_true", help="print notifications instead of sending")
    p.add_argument("command", choices=["auth", "sync", "run", "list", "test-notify"])
    args = p.parse_args()

    cfg = config.load(args.config)
    if args.command == "auth":
        spotify.authorize(cfg)
        return

    notifier = Notifier(cfg, dry_run=args.dry_run)
    if args.command == "test-notify":
        notifier.send("Concert alert test", "If you can read this on your phone, ntfy works.",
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
    finally:
        db.close()


if __name__ == "__main__":
    main()

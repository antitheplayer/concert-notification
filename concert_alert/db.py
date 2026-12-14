"""SQLite state: artists, shows already seen/announced, reminders already sent."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS artists (
    spotify_id       TEXT PRIMARY KEY,
    name             TEXT NOT NULL,
    weight           REAL NOT NULL,
    followed         INTEGER NOT NULL,
    active           INTEGER NOT NULL DEFAULT 1,
    tm_attraction_id TEXT,            -- NULL = not looked up, '' = looked up, no match
    tm_match         TEXT,
    tm_checked_at    TEXT
);
CREATE TABLE IF NOT EXISTS shows (
    show_key     TEXT PRIMARY KEY,
    spotify_id   TEXT NOT NULL,
    tm_event_id  TEXT NOT NULL,
    title        TEXT, local_date TEXT, local_time TEXT,
    venue        TEXT, city TEXT, country TEXT,
    distance_km  REAL, url TEXT, status TEXT, headliner INTEGER,
    score        REAL,
    public_sale  TEXT, presales TEXT,
    first_seen   TEXT, last_seen TEXT,
    announced    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS venue_events (   -- page cache for venue scrapers
    source     TEXT NOT NULL,
    event_id   TEXT NOT NULL,
    data       TEXT,                        -- VenueEvent JSON; NULL = page had no usable data
    start_utc  TEXT,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (source, event_id)
);
CREATE TABLE IF NOT EXISTS reminders (
    show_key   TEXT NOT NULL,
    sale_start TEXT NOT NULL,
    sent_at    TEXT NOT NULL,
    PRIMARY KEY (show_key, sale_start)
);
"""


class DB:
    def __init__(self, path: Path | str):
        self.conn = sqlite3.connect(str(path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.commit()
        self.conn.close()

    # -- meta
    def get_meta(self, key: str) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None

    def set_meta(self, key: str, value: str):
        self.conn.execute("INSERT INTO meta VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                          (key, value))
        self.conn.commit()

    # -- artists
    def replace_taste(self, taste: dict[str, dict]):
        """Upsert current taste; artists no longer in it become inactive (their
        Ticketmaster match is kept so re-activation is free)."""
        with self.conn:
            self.conn.execute("UPDATE artists SET active=0")
            for sid, a in taste.items():
                self.conn.execute(
                    """INSERT INTO artists(spotify_id,name,weight,followed,active) VALUES(?,?,?,?,1)
                       ON CONFLICT(spotify_id) DO UPDATE SET name=excluded.name, weight=excluded.weight,
                       followed=excluded.followed, active=1""",
                    (sid, a["name"], a["weight"], int(a["followed"])))

    def artists_needing_match(self, stale_before: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT * FROM artists WHERE active=1 AND
               (tm_attraction_id IS NULL OR (tm_attraction_id='' AND tm_checked_at < ?))
               ORDER BY weight DESC""", (stale_before,)).fetchall()

    def set_match(self, spotify_id: str, attraction_id: str | None, how: str | None, now: str):
        self.conn.execute("UPDATE artists SET tm_attraction_id=?, tm_match=?, tm_checked_at=? WHERE spotify_id=?",
                          (attraction_id or "", how, now, spotify_id))
        self.conn.commit()

    def matched_artists(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT * FROM artists WHERE active=1 AND tm_attraction_id IS NOT NULL
               AND tm_attraction_id != '' ORDER BY weight DESC""").fetchall()

    def all_artists(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM artists WHERE active=1 ORDER BY weight DESC").fetchall()

    # -- shows
    def count_shows(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM shows").fetchone()[0]

    def upsert_show(self, show, spotify_id: str, distance_km: float | None, score: float, now: str):
        self.conn.execute(
            """INSERT INTO shows(show_key,spotify_id,tm_event_id,title,local_date,local_time,venue,city,
                   country,distance_km,url,status,headliner,score,public_sale,presales,first_seen,last_seen)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(show_key) DO UPDATE SET status=excluded.status, url=excluded.url,
                   score=excluded.score, public_sale=excluded.public_sale,
                   presales=excluded.presales, last_seen=excluded.last_seen""",
            (show.show_key, spotify_id, show.tm_event_id, show.title, show.local_date, show.local_time,
             show.venue, show.city, show.country, distance_km, show.url, show.status, int(show.headliner),
             score, show.public_sale, json.dumps(show.presales), now, now))

    def commit(self):
        self.conn.commit()

    def has_show_on(self, spotify_id: str, local_date: str, city: str, exclude_key: str) -> bool:
        """Same artist, same day, same city already known from another source?"""
        return self.conn.execute(
            """SELECT 1 FROM shows WHERE spotify_id=? AND local_date=? AND lower(city)=lower(?)
               AND show_key != ? LIMIT 1""", (spotify_id, local_date, city, exclude_key)).fetchone() is not None

    def take_over(self, spotify_id: str, local_date: str, city: str, weaker_prefix: str) -> tuple[bool, bool]:
        """Remove a less detailed duplicate (e.g. from the Mojo agenda) of the same show so a
        venue source with times and sale dates can replace it.
        Returns (found, was_announced) so the replacement doesn't alert twice."""
        rows = self.conn.execute(
            """SELECT show_key, announced FROM shows WHERE spotify_id=? AND local_date=?
               AND lower(city)=lower(?) AND show_key LIKE ?""",
            (spotify_id, local_date, city, weaker_prefix + "%")).fetchall()
        if not rows:
            return False, False
        self.conn.executemany("DELETE FROM shows WHERE show_key=?", [(r["show_key"],) for r in rows])
        self.conn.execute("DELETE FROM reminders WHERE show_key IN (%s)" % ",".join("?" * len(rows)),
                          [r["show_key"] for r in rows])
        self.conn.commit()
        return True, any(r["announced"] for r in rows)

    # -- venue page cache
    def get_venue_event(self, source: str, event_id: str):
        return self.conn.execute("SELECT * FROM venue_events WHERE source=? AND event_id=?",
                                 (source, event_id)).fetchone()

    def put_venue_event(self, source: str, event_id: str, data: str | None, start_utc: str | None, now: str):
        self.conn.execute(
            """INSERT INTO venue_events VALUES(?,?,?,?,?) ON CONFLICT(source,event_id) DO UPDATE SET
               data=excluded.data, start_utc=excluded.start_utc, fetched_at=excluded.fetched_at""",
            (source, event_id, data, start_utc, now))
        self.conn.commit()

    def unannounced(self) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT s.*, a.name AS artist FROM shows s JOIN artists a USING(spotify_id)
               WHERE s.announced=0 ORDER BY s.score DESC""").fetchall()

    def mark_announced(self, keys: list[str]):
        self.conn.executemany("UPDATE shows SET announced=1 WHERE show_key=?", [(k,) for k in keys])
        self.conn.commit()

    def upcoming(self, today: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            """SELECT s.*, a.name AS artist FROM shows s JOIN artists a USING(spotify_id)
               WHERE s.local_date >= ? AND s.status NOT IN ('cancelled','canceled')
               ORDER BY s.local_date""", (today,)).fetchall()

    def reminded(self, show_key: str) -> set[str]:
        return {r["sale_start"] for r in
                self.conn.execute("SELECT sale_start FROM reminders WHERE show_key=?", (show_key,))}

    def add_reminders(self, show_key: str, starts: list[str], now: str):
        self.conn.executemany("INSERT OR IGNORE INTO reminders VALUES(?,?,?)",
                              [(show_key, s, now) for s in starts])
        self.conn.commit()

# concert-notification

Pushes a notification to your phone when an artist you actually listen to on
Spotify announces a show near you, and again shortly before tickets go on sale.

Pure Python 3.11+ standard library: no `pip install` needed.

**Event sources**
- **Ticketmaster** Discovery API (optional; needs a free key): big venues and arenas, NL + abroad.
- **Venue scrapers** (no key): **Paradiso** (+ Bitterzoet, Tolhuistuin, Zonnehuis, ...),
  **Paard** (Den Haag), **Melkweg** (Amsterdam), **TivoliVredenburg** (Utrecht), **013** (Tilburg),
  **Rotown** (Rotterdam, + Maassilo etc.) and **Doornroosje** (Nijmegen).
- **MOJO agenda** (no key): Live Nation NL's nationwide agenda, which covers the big halls
  (Ziggo Dome, AFAS Live, Ahoy, GelreDome, ...) and many other venues across NL. Date and
  venue only: no times, no sale dates. Listed last, so a venue's own listing wins duplicates.

```
Spotify (/me/top/artists x3 ranges, /me/following)
   -> weight per artist in [0,1]
   -> Ticketmaster attraction match (Spotify link on TM page > exact name)
   -> all upcoming TM events per artist
   -> keep if  weight*(1 or 0.6 for support)  >= min_weight
          and  distance <= home_radius + score*(extended_radius - home_radius)
   -> SQLite: new show? -> announce.   (pre)sale starts within 26h? -> remind.
   -> ntfy push
```

## Setup (~15 min)

1. **Spotify app**: go to <https://developer.spotify.com/dashboard>, then *Create app*.
   - Redirect URI: `http://127.0.0.1:8888/callback` (exactly; `localhost` is rejected)
   - API: Web API. Copy the Client ID and Client Secret.
   - Development Mode apps need the owner to have **Spotify Premium**.
2. **Ticketmaster key** (optional, the tool runs on venue scrapers alone without it): sign up at
   <https://developer.ticketmaster.com>, open *My Apps* and copy the *Consumer Key*.
3. **ntfy**: install the ntfy app (iOS/Android) and subscribe to a long random topic,
   e.g. `concerts-7f3k9q2mzx`. Anyone who guesses the topic can read it.
4. Configure:
   ```bash
   cp config.example.toml config.toml   # fill in the keys + topic
   ```
5. First run:
   ```bash
   python3 -m concert_alert auth          # opens browser, saves spotify_token.json
   python3 -m concert_alert test-notify   # should buzz your phone
   python3 -m concert_alert --dry-run run # first sync: ~1 TM call per artist, prints instead of pushing
   python3 -m concert_alert list          # check matches; fix bad ones under [overrides]
   ```
   Note that `--dry-run run` still records what it found. Delete `concerts.db` before the
   first real `run` if you want the "is live" digest to actually reach your phone.

## Scheduling

Run it every ~6 hours. With `reminder_hours = 26`, a reminder lands 20 to 26 h before
a sale opens, and a missed run or two (e.g. a sleeping laptop) still gets caught.

**Linux/macOS** (`crontab -e`):
```
0 */6 * * * cd /path/to/concert-alert && /usr/bin/python3 -m concert_alert run >> run.log 2>&1
```
**Windows**: Task Scheduler, action `python -m concert_alert run`, "Start in" = this folder.

An always-on box (Raspberry Pi, a cheap VPS) is ideal. GitHub Actions works too, but you'd
need to persist `concerts.db` and `spotify_token.json` between runs (Spotify may rotate the
refresh token), so it isn't the zero-effort option it looks like.

## Tuning

| knob | effect |
|---|---|
| `min_weight` | lower = more artists tracked (more noise) |
| `home_radius_km` / `extended_radius_km` | how far you'd travel for a mid vs. top artist |
| `RANGE_WEIGHTS` in `spotify.py` | short/medium/long-term listening mix (0.3/0.4/0.3) |
| `SUPPORT_FACTOR` in `pipeline.py` | how much a support slot counts (0.6) |

## Tests

```bash
python3 -m unittest discover -s tests -v
```
These run fully offline with faked Spotify and Ticketmaster responses: three runs
covering the first-run digest, a new announcement, and a reminder after a sale date appears.

## Venue scrapers

`concert_alert/venues/` has one module per venue; enable them under `[venues]` in the config.

**Paradiso** reads `paradiso.nl/sitemap.xml`. Its event files are sorted newest event first,
so the scraper walks from the top and stops at the first run of past events. It then reads
each event page's schema.org JSON-LD (performers, date, room, sold-out state, ticket sale
start), one page per second. Pages are cached in the DB:
- First run: ~1 fetch per upcoming event, so a few hundred pages and several minutes.
- After that: only new events, plus a re-check of each upcoming one every 3 days.

Two quirks are handled. Their JSON-LD start time is the UTC clock time with a local
offset attached. And `performer[]` is sometimes missing or skips the support act, so
names are also parsed from the title ("Osees + DMBQ").

**Paard** reads the programme page, which embeds JSON-LD for every upcoming event. Its times
are an hour off and its sale dates are junk, so each event page is fetched once (and cached)
for the real start, sale start and support act ("SUPPORT: ..." in the text). Sold-out and
cancelled status comes from the programme page, because the event pages lag behind.

**Melkweg** reads `server-sitemap-index.xml` (the current agenda, with the date in every
URL), then the `__NEXT_DATA__` JSON embedded in each event page: headliner, support line,
profile (concerts and club nights only), start, presale start, sold-out status.
Melkweg sells through Ticketmaster, so with a TM key the same show is deduplicated
(same artist + day + city).

**TivoliVredenburg, 013, Rotown, Doornroosje** have complete programme listings, so they work
"listing first": read the listing, match titles against your artists, and fetch event pages only
for matches (Tivoli/Doornroosje, for exact times and sale dates). 013 and Rotown need no event
pages at all; they publish no sale dates, so those two give announcements but no sale reminders.
Trade-off: at Tivoli, 013 and Rotown a support act that isn't in the title is not seen
(Doornroosje lists supports, so it is).

| venue | requests per run | sale reminders |
|---|---|---|
| Paradiso | sitemap + new pages | yes |
| Paard | 1 + new pages | yes |
| Melkweg | 1 + new pages | yes |
| TivoliVredenburg | ~37 listing pages + matches | yes |
| 013 | 1 | no |
| Rotown | 1 (robots.txt asks 10 s between requests) | no |
| Doornroosje | 1 + matches | yes |
| MOJO agenda | ~100 pages, at most every 12 h | no |

First run with Paradiso, Paard and Melkweg: roughly 400 + 130 + 250 pages at 1/s, so about 13 minutes.

Matching is by exact normalized name ("The Chats" = "chats", "Sigur Rós" = "sigurros").
Run `tests/` after any change; `tests/fixtures/` holds a real snapshot of the site's data.

## Known gaps / v2 ideas

- **More venues**: Bird, Maassilo, De Effenaar, Patronaat, Gebouw-T. Same pattern:
  look for JSON-LD or a sitemap before scraping HTML.
- **Rarity bonus** ("first NL show in 3 years") needs past-event history; TM doesn't give it cheaply.
- No alert when a show you were told about is **cancelled or moved**. The DB already
  tracks `status`, so it's a small addition.
- The name fallback can mis-match generic names ("Low", "Air"). `list` shows how
  each artist was matched; use `[overrides]`.

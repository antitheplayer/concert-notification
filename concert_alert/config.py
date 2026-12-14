"""Load config.toml; secrets can come from environment variables instead."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Config:
    spotify_client_id: str
    spotify_client_secret: str
    spotify_redirect_uri: str
    ticketmaster_api_key: str
    home_lat: float
    home_lon: float
    home_country: str
    home_radius_km: float
    extended_radius_km: float
    timezone: str
    min_weight: float
    reminder_hours: float
    artist_refresh_days: float
    ntfy_server: str
    ntfy_topic: str
    db_path: Path
    token_path: Path
    # spotify artist id -> ticketmaster attraction id ("" = never match this artist)
    overrides: dict[str, str] = field(default_factory=dict)
    venues: list[str] = field(default_factory=lambda: ["paradiso", "paard", "melkweg", "tivoli", "013", "rotown", "doornroosje", "mojo"])
    pause_months: list[int] = field(default_factory=list)  # 1-12; runs do nothing then
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    aliases: dict[str, str] = field(default_factory=dict)  # venue spelling -> Spotify name
    include_saved_tracks: bool = True
    max_saved_tracks: int = 5000

    def allowed_radius_km(self, score: float) -> float:
        """Radius grows linearly with how much you care: score 0 -> home, 1 -> extended."""
        s = max(0.0, min(1.0, score))
        return self.home_radius_km + s * (self.extended_radius_km - self.home_radius_km)


def load(path: str | Path) -> Config:
    path = Path(path).resolve()
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    base = path.parent

    def get(section: str, key: str, default=None):
        return raw.get(section, {}).get(key, default)

    def secret(section: str, key: str, env: str) -> str:
        return os.environ.get(env) or get(section, key, "") or ""

    return Config(
        spotify_client_id=secret("spotify", "client_id", "SPOTIFY_CLIENT_ID"),
        spotify_client_secret=secret("spotify", "client_secret", "SPOTIFY_CLIENT_SECRET"),
        spotify_redirect_uri=get("spotify", "redirect_uri", "http://127.0.0.1:8888/callback"),
        ticketmaster_api_key=secret("ticketmaster", "api_key", "TICKETMASTER_API_KEY"),
        home_lat=float(get("location", "lat")),
        home_lon=float(get("location", "lon")),
        home_country=get("location", "country", "NL"),
        home_radius_km=float(get("location", "home_radius_km", 90)),
        extended_radius_km=float(get("location", "extended_radius_km", 300)),
        timezone=get("location", "timezone", "Europe/Amsterdam"),
        min_weight=float(get("alerts", "min_weight", 0.15)),
        reminder_hours=float(get("alerts", "reminder_hours", 26)),
        artist_refresh_days=float(get("alerts", "artist_refresh_days", 7)),
        ntfy_server=get("ntfy", "server", "https://ntfy.sh").rstrip("/"),
        ntfy_topic=secret("ntfy", "topic", "NTFY_TOPIC"),
        db_path=base / get("storage", "db_path", "concerts.db"),
        token_path=base / get("storage", "token_path", "spotify_token.json"),
        overrides={str(k): str(v) for k, v in raw.get("overrides", {}).items()},
        venues=list(get("venues", "enabled", ["paradiso", "paard", "melkweg", "tivoli", "013", "rotown", "doornroosje", "mojo"])),
        pause_months=[int(m) for m in get("alerts", "pause_months", [])],
        telegram_bot_token=secret("telegram", "bot_token", "TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=str(secret("telegram", "chat_id", "TELEGRAM_CHAT_ID")),
        aliases={str(k): str(v) for k, v in raw.get("aliases", {}).items()},
        include_saved_tracks=bool(get("spotify", "include_saved_tracks", True)),
        max_saved_tracks=int(get("spotify", "max_saved_tracks", 5000)),
    )

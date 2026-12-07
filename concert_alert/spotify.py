"""Spotify: one-time OAuth login, token refresh, and 'taste' extraction.

Uses only endpoints still available to Development Mode apps after the
Feb 2026 changes: GET /me/top/artists and GET /me/following.
"""
from __future__ import annotations

import base64
import json
import math
import secrets
import sys
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import http
from .config import Config

AUTH_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API = "https://api.spotify.com/v1"
SCOPES = "user-top-read user-follow-read user-library-read"

# How much each listening window counts. Medium (~6 months) is the most
# representative; long-term catches old favourites that rarely tour.
RANGE_WEIGHTS = {"short_term": 0.30, "medium_term": 0.40, "long_term": 0.30}
TOP_LIMIT = 50
FOLLOWED_ONLY_WEIGHT = 0.20  # followed but not in any top list
FOLLOWED_BONUS = 0.10        # followed AND in a top list
# Artists from your saved songs ("Liked Songs"): 1 song -> 0.20, 2 -> 0.25, 4 -> 0.30,
# 8 -> 0.35, 16+ -> 0.40. Featured credits count half. Top/followed weights win if higher.
SAVED_BASE, SAVED_PER_DOUBLING, SAVED_MAX = 0.20, 0.05, 0.40


# ---------------------------------------------------------------- auth

def _basic_auth(cfg: Config) -> dict:
    raw = f"{cfg.spotify_client_id}:{cfg.spotify_client_secret}".encode()
    return {"Authorization": "Basic " + base64.b64encode(raw).decode()}


def _save_token(cfg: Config, tok: dict, old_refresh: str | None = None) -> dict:
    data = {
        "access_token": tok["access_token"],
        # Spotify may or may not rotate the refresh token; keep the old one if not.
        "refresh_token": tok.get("refresh_token") or old_refresh,
        "expires_at": time.time() + int(tok.get("expires_in", 3600)),
    }
    cfg.token_path.write_text(json.dumps(data, indent=2))
    return data


def authorize(cfg: Config, open_browser: bool = True, timeout_s: int = 300) -> None:
    """Interactive one-time login. Run this on a machine with a browser."""
    if not cfg.spotify_client_id or not cfg.spotify_client_secret:
        raise SystemExit("Set spotify.client_id and client_secret in config.toml first.")
    redirect = urllib.parse.urlparse(cfg.spotify_redirect_uri)
    state = secrets.token_urlsafe(16)
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != redirect.path:
                self.send_response(404)
                self.end_headers()
                return
            result.update({k: v[0] for k, v in urllib.parse.parse_qs(parsed.query).items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Spotify login received - you can close this tab.")

        def log_message(self, *args):
            pass

    server = HTTPServer((redirect.hostname, redirect.port or 80), Handler)
    server.timeout = 5
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": cfg.spotify_client_id,
        "response_type": "code",
        "redirect_uri": cfg.spotify_redirect_uri,
        "scope": SCOPES,
        "state": state,
    })
    print("Open this URL to log in to Spotify:\n" + url)
    if open_browser:
        webbrowser.open(url)

    deadline = time.time() + timeout_s
    while "code" not in result and "error" not in result:
        if time.time() > deadline:
            raise SystemExit("Timed out waiting for the Spotify redirect.")
        server.handle_request()
    server.server_close()

    if "error" in result:
        raise SystemExit(f"Spotify refused: {result['error']}")
    if result.get("state") != state:
        raise SystemExit("State mismatch in OAuth redirect - aborting.")

    tok = http.request_json("POST", TOKEN_URL, headers=_basic_auth(cfg), form={
        "grant_type": "authorization_code",
        "code": result["code"],
        "redirect_uri": cfg.spotify_redirect_uri,
    })
    _save_token(cfg, tok)
    print(f"Saved token to {cfg.token_path}")


def access_token(cfg: Config) -> str:
    if not cfg.token_path.exists():
        raise SystemExit("No Spotify token yet - run:  python -m concert_alert auth")
    data = json.loads(cfg.token_path.read_text())
    if data.get("expires_at", 0) - 60 > time.time():
        return data["access_token"]
    tok = http.request_json("POST", TOKEN_URL, headers=_basic_auth(cfg), form={
        "grant_type": "refresh_token",
        "refresh_token": data["refresh_token"],
    })
    return _save_token(cfg, tok, old_refresh=data["refresh_token"])["access_token"]


# ---------------------------------------------------------------- taste

def _get(token: str, path: str, params: dict | None = None):
    return http.request_json("GET", API + path, params=params,
                             headers={"Authorization": f"Bearer {token}"})


def fetch_taste(cfg: Config) -> dict[str, dict]:
    """Return {spotify_artist_id: {"name", "weight" in [0,1], "followed"}}.

    weight = sum over time ranges of RANGE_WEIGHTS[r] * (1 - rank/TOP_LIMIT),
    so an artist ranked #1 in all three windows gets exactly 1.0.
    """
    token = access_token(cfg)
    artists: dict[str, dict] = {}

    for time_range, w in RANGE_WEIGHTS.items():
        page = _get(token, "/me/top/artists", {"time_range": time_range, "limit": TOP_LIMIT})
        for rank, a in enumerate(page.get("items", [])):
            entry = artists.setdefault(a["id"], {"name": a["name"], "weight": 0.0, "followed": False})
            entry["weight"] += w * (1 - rank / TOP_LIMIT)

    after = None
    while True:
        params = {"type": "artist", "limit": 50}
        if after:
            params["after"] = after
        page = _get(token, "/me/following", params)["artists"]
        for a in page.get("items", []):
            entry = artists.get(a["id"])
            if entry is None:
                artists[a["id"]] = {"name": a["name"], "weight": FOLLOWED_ONLY_WEIGHT, "followed": True}
            else:
                entry["followed"] = True
                entry["weight"] = min(1.0, entry["weight"] + FOLLOWED_BONUS)
        after = (page.get("cursors") or {}).get("after")
        if not page.get("next") or not after:
            break

    if cfg.include_saved_tracks:
        _add_saved_tracks(cfg, token, artists)

    for entry in artists.values():
        entry["weight"] = round(min(1.0, entry["weight"]), 4)
    return artists


def saved_weight(count: float) -> float:
    if count <= 0:
        return 0.0
    return min(SAVED_MAX, SAVED_BASE + SAVED_PER_DOUBLING * math.log2(max(count, 1)))


def _add_saved_tracks(cfg: Config, token: str, artists: dict[str, dict]) -> None:
    counts: dict[str, float] = {}
    names: dict[str, str] = {}
    offset, seen = 0, 0
    while seen < cfg.max_saved_tracks:
        try:
            page = _get(token, "/me/tracks", {"limit": 50, "offset": offset})
        except http.HttpError as e:
            if e.status in (401, 403):
                print("warning: no access to your saved songs - run `py -m concert_alert auth` "
                      "again to grant it (new permission). Continuing without them.", file=sys.stderr)
                return
            raise
        items = page.get("items") or []
        for item in items:
            for i, a in enumerate(((item or {}).get("track") or {}).get("artists") or []):
                if not a.get("id"):
                    continue
                counts[a["id"]] = counts.get(a["id"], 0) + (1.0 if i == 0 else 0.5)
                names[a["id"]] = a.get("name", "?")
        seen += len(items)
        offset += 50
        if not page.get("next") or not items:
            break

    added = 0
    for aid, n in counts.items():
        w = saved_weight(n)
        entry = artists.get(aid)
        if entry is None:
            artists[aid] = {"name": names[aid], "weight": w, "followed": False}
            added += 1
        else:
            entry["weight"] = max(entry["weight"], w)
    print(f"Spotify: {seen} saved songs -> {added} extra artists")

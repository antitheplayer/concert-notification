"""Tiny JSON-over-HTTP helper on top of urllib (no third-party deps).

Every module calls `http.request_json(...)` through the module object, so tests
can monkeypatch this single function to fake both Spotify and Ticketmaster.
"""
from __future__ import annotations

import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request


USER_AGENT = "concert-notification/0.2 (+https://github.com/antitheplayer/concert-notification)"


# Network hiccups worth retrying. A read timeout is a TimeoutError, NOT a URLError,
# so catching URLError alone let "The read operation timed out" kill a venue's run.
TRANSIENT = (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException)


def request_text(url: str, *, timeout: float = 30.0, retries: int = 2) -> str:
    """GET a page as text with an honest User-Agent (used by venue scrapers)."""
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode(resp.headers.get_content_charset() or "utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if (e.code == 429 or 500 <= e.code < 600) and attempt < retries:
                time.sleep(5 * (attempt + 1))
                continue
            raise HttpError(e.code, e.read().decode(errors="replace"), url) from None
        except TRANSIENT:
            if attempt < retries:
                time.sleep(3 * (attempt + 1))
                continue
            raise


class HttpError(Exception):
    def __init__(self, status: int, body: str, url: str):
        super().__init__(f"HTTP {status} for {url}: {body[:300]}")
        self.status = status
        self.body = body
        self.url = url


def request_json(method: str, url: str, *, params: dict | None = None,
                 headers: dict | None = None, form: dict | None = None,
                 json_body: dict | None = None, retries: int = 3,
                 timeout: float = 20.0):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, doseq=True)
    hdrs = dict(headers or {})
    body = None
    if form is not None:
        body = urllib.parse.urlencode(form).encode()
        hdrs["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_body is not None:
        body = json.dumps(json_body).encode()
        hdrs["Content-Type"] = "application/json"

    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            retryable = e.code == 429 or 500 <= e.code < 600
            if retryable and attempt < retries:
                wait = e.headers.get("Retry-After")
                time.sleep(min(float(wait) if wait else 2 ** attempt, 60))
                continue
            raise HttpError(e.code, e.read().decode(errors="replace"), url) from None
        except TRANSIENT:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise

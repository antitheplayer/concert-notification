"""Tiny JSON-over-HTTP helper on top of urllib (no third-party deps).

Every module calls `http.request_json(...)` through the module object, so tests
can monkeypatch this single function to fake both Spotify and Ticketmaster.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request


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
        except urllib.error.URLError:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise

"""Push notifications via ntfy (https://ntfy.sh): free, no account, phone app on iOS/Android.

Publishes as JSON so titles can contain emoji/non-Latin-1 text (HTTP headers can't).
"""
from __future__ import annotations

import sys

from . import http
from .config import Config


class Notifier:
    def __init__(self, cfg: Config, dry_run: bool = False):
        self.cfg = cfg
        self.dry_run = dry_run or not cfg.ntfy_topic
        if not dry_run and not cfg.ntfy_topic:
            print("WARNING: [ntfy] topic is empty in config.toml - printing notifications "
                  "here instead of sending them to your phone.", file=sys.stderr)
        self.sent: list[dict] = []  # handy for tests and --dry-run

    def send(self, title: str, message: str, *, click: str | None = None,
             priority: int = 3, tags: tuple[str, ...] = ()):
        payload = {"topic": self.cfg.ntfy_topic, "title": title, "message": message,
                   "priority": priority, "tags": list(tags)}
        if click:
            payload["click"] = click
        self.sent.append(payload)
        if self.dry_run:
            print(f"\n[p{priority}] {title}\n{message}" + (f"\n{click}" if click else ""))
            return
        http.request_json("POST", self.cfg.ntfy_server, json_body=payload)
        print(f"sent to {self.cfg.ntfy_server}/{self.cfg.ntfy_topic}: {title}")

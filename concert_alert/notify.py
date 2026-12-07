"""Push notifications. Channels (any that are configured get every message):

  * Telegram bot - works fine behind VPNs; full message + a button to the event page.
  * ntfy (https://ntfy.sh) - no account needed, but its iOS app must reach ntfy.sh
    to fetch each message, which some VPNs block.

ntfy is published as JSON so titles can contain emoji (HTTP headers can't).
"""
from __future__ import annotations

import html
import sys

from . import http
from .config import Config

TELEGRAM_API = "https://api.telegram.org"


class Notifier:
    def __init__(self, cfg: Config, dry_run: bool = False):
        self.cfg = cfg
        self.channels = [c for c, on in (("telegram", cfg.telegram_bot_token and cfg.telegram_chat_id),
                                          ("ntfy", cfg.ntfy_topic)) if on]
        self.dry_run = dry_run or not self.channels
        self.sent: list[dict] = []  # handy for tests and --dry-run
        if not dry_run and not self.channels:
            print("WARNING: no notification channel configured ([telegram] or [ntfy] in config.toml) - "
                  "printing notifications here instead of sending them.", file=sys.stderr)

    def send(self, title: str, message: str, *, click: str | None = None,
             priority: int = 3, tags: tuple[str, ...] = ()):
        payload = {"title": title, "message": message, "priority": priority, "tags": list(tags)}
        if click:
            payload["click"] = click
        self.sent.append(payload)
        if self.dry_run:
            print(f"\n[p{priority}] {title}\n{message}" + (f"\n{click}" if click else ""))
            return
        errors = []
        for channel in self.channels:
            try:
                getattr(self, f"_send_{channel}")(title, message, click, priority, tags)
                print(f"sent via {channel}: {title}")
            except Exception as e:  # one dead channel must not stop the others
                errors.append(f"{channel}: {e}")
                print(f"warning: {channel} failed: {e}", file=sys.stderr)
        if len(errors) == len(self.channels):
            raise RuntimeError("all notification channels failed: " + "; ".join(errors))

    # -- channels
    def _send_ntfy(self, title, message, click, priority, tags):
        body = {"topic": self.cfg.ntfy_topic, "title": title, "message": message,
                "priority": priority, "tags": list(tags)}
        if click:
            body["click"] = click
        http.request_json("POST", self.cfg.ntfy_server, json_body=body)

    def _send_telegram(self, title, message, click, priority, tags):
        body = {
            "chat_id": self.cfg.telegram_chat_id,
            "text": f"<b>{html.escape(title)}</b>\n{html.escape(message)}",
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
            "disable_notification": priority <= 2,  # silent for low priority
        }
        if click:
            body["reply_markup"] = {"inline_keyboard": [[{"text": "Open event page", "url": click}]]}
        http.request_json("POST", f"{TELEGRAM_API}/bot{self.cfg.telegram_bot_token}/sendMessage",
                          json_body=body)


def telegram_bot_username(cfg: Config) -> str:
    me = http.request_json("GET", f"{TELEGRAM_API}/bot{cfg.telegram_bot_token}/getMe") or {}
    return (me.get("result") or {}).get("username", "?")


def telegram_chat_ids(cfg: Config) -> list[tuple[int, str]]:
    """Chats that recently messaged the bot: [(chat_id, who)]. Used once during setup."""
    if not cfg.telegram_bot_token:
        raise SystemExit("Set [telegram] bot_token in config.toml first (from @BotFather).")
    data = http.request_json("GET", f"{TELEGRAM_API}/bot{cfg.telegram_bot_token}/getUpdates") or {}
    out = {}
    for upd in data.get("result", []):
        chat = (upd.get("message") or upd.get("my_chat_member") or {}).get("chat") or {}
        if chat.get("id") is not None:
            who = chat.get("username") or chat.get("first_name") or chat.get("title") or "?"
            out[chat["id"]] = who
    return list(out.items())

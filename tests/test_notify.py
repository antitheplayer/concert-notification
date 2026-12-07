import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from concert_alert import config, http, notify  # noqa: E402


class NotifyTest(unittest.TestCase):
    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "config.toml").write_text((Path(__file__).resolve().parents[1] / "config.example.toml").read_text())
        self.cfg = config.load(tmp / "config.toml")
        self.calls = []
        self._orig = http.request_json
        http.request_json = lambda m, url, **kw: self.calls.append((m, url, kw)) or {"ok": True}

    def tearDown(self):
        http.request_json = self._orig

    def test_telegram_message(self):
        self.cfg.telegram_bot_token, self.cfg.telegram_chat_id = "123:ABC", "42"
        notify.Notifier(self.cfg).send("Steve Vai — Den Haag", "Paard <Grolsch Zaal> & more",
                                       click="https://www.paard.nl/event/x/", priority=4)
        (m, url, kw), = self.calls
        self.assertEqual(url, "https://api.telegram.org/bot123:ABC/sendMessage")
        body = kw["json_body"]
        self.assertEqual(body["chat_id"], "42")
        self.assertEqual(body["text"], "<b>Steve Vai — Den Haag</b>\nPaard &lt;Grolsch Zaal&gt; &amp; more")
        self.assertEqual(body["reply_markup"]["inline_keyboard"][0][0]["url"], "https://www.paard.nl/event/x/")
        self.assertFalse(body["disable_notification"])

    def test_both_channels_and_one_failing(self):
        self.cfg.telegram_bot_token, self.cfg.telegram_chat_id, self.cfg.ntfy_topic = "t", "1", "topic"
        def flaky(m, url, **kw):
            self.calls.append(url)
            if "ntfy" in url:
                raise OSError("VPN says no")
            return {"ok": True}
        http.request_json = flaky
        notify.Notifier(self.cfg).send("t", "m")          # telegram ok, ntfy fails -> no exception
        self.assertEqual(len(self.calls), 2)

    def test_no_channel_prints(self):
        n = notify.Notifier(self.cfg)
        self.assertTrue(n.dry_run)
        n.send("t", "m")
        self.assertEqual(self.calls, [])

    def test_chat_id_lookup(self):
        http.request_json = lambda m, url, **kw: {"result": {"username": "x_bot"}} if url.endswith("getMe") else {"result": [
            {"message": {"chat": {"id": 777, "first_name": "Antoni"}, "text": "hi"}}]}
        self.cfg.telegram_bot_token = "t"
        self.assertEqual(notify.telegram_chat_ids(self.cfg), [(777, "Antoni")])
        self.assertEqual(notify.telegram_bot_username(self.cfg), "x_bot")


if __name__ == "__main__":
    unittest.main()

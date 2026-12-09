"""Version 2 overview/link evaluations and delivery failure cases; no network/model calls."""

import copy
import datetime as dt
from email.message import Message
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
import urllib.error
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/morning_briefing.py"
spec = importlib.util.spec_from_file_location("morning_briefing", SCRIPT)
brief = importlib.util.module_from_spec(spec)
spec.loader.exec_module(brief)
NOW = dt.datetime(2026, 11, 29, 7, tzinfo=brief.JST)
URL = "https://github.blog/news/test-release/"
RECIPIENT = "U" + "a" * 32
RESEARCH_V1 = {"version": 1, "failed_sources": [], "articles": [
    {"url": URL, "published_at": "2026-11-28T00:00:00Z", "title": "Test release",
     "text": "Evaluation fixture, not real news. " * 10}]}
BRIEFING_V2 = {"stories": [{"source_url": URL, "parts": [
    "開発ツールに新しい変更確認機能が追加されました。", "同じ開発ツールに、設定不要のコンテナ作成機能も実験追加されました。"]}]}


class BriefingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "state.json"
        self.config = {"enabled": True, "hour": 7, "state_path": str(self.path)}
        self.env = patch.dict(os.environ, {"LINE_BRIEFING_RECIPIENT": RECIPIENT, "LINE_BRIEFING_TOKEN": "token"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.generated = []
        self.sent = []

    def editor(self, *args):
        self.generated.append(True)
        return copy.deepcopy(BRIEFING_V2)

    def run_briefing(self, now=NOW, sender=None, collector=None, dry_run=False):
        return brief.run(self.config, now=now, dry_run=dry_run,
                         collector=collector or (lambda *args: copy.deepcopy(RESEARCH_V1)),
                         editor=self.editor, sender=sender or (lambda cfg, pending: self.sent.append(copy.deepcopy(pending))))

    def test_v2_same_theme_updates_are_split_and_every_overview_has_source_link(self):
        messages = brief.render(BRIEFING_V2, RESEARCH_V1["articles"])
        self.assertEqual(len(messages), 2)
        self.assertIn("11/28 · " + URL, messages[0]["text"])
        self.assertIn("11/28 · " + URL, messages[1]["text"])

    def test_v2_rejects_greetings_long_posts_explanations_and_reply_requests(self):
        for text in ["おはよう。ニュースです。", "あ" * 91, "詳しくは返信してください。", "概要。詳しい説明。", ""]:
            value = copy.deepcopy(BRIEFING_V2)
            value["stories"][0]["parts"] = [text]
            with self.subTest(text=text[:20]), self.assertRaises(brief.BriefingError):
                brief.render(value, RESEARCH_V1["articles"])

    def test_v1_rejects_unfetched_source_and_duplicate_story(self):
        value = copy.deepcopy(BRIEFING_V2)
        value["stories"][0]["source_url"] = "https://github.blog/not-fetched/"
        with self.assertRaises(brief.BriefingError):
            brief.render(value, RESEARCH_V1["articles"])
        value["stories"] = BRIEFING_V2["stories"] * 2
        with self.assertRaises(brief.BriefingError):
            brief.render(value, RESEARCH_V1["articles"])

    def test_dry_run_never_creates_state_or_sends(self):
        self.assertEqual(self.run_briefing(dry_run=True)["status"], "preview")
        self.assertFalse(self.path.exists())
        self.assertEqual(self.sent, [])

    def test_disabled_and_outside_window_do_not_generate_or_send(self):
        self.config["enabled"] = False
        self.assertEqual(self.run_briefing()["status"], "disabled")
        self.config["enabled"] = True
        for hour in (6, 9, 22):
            self.assertEqual(self.run_briefing(now=NOW.replace(hour=hour))["status"], "outside_delivery_window")
        self.assertEqual(self.generated, [])

    def test_delivery_is_once_per_day(self):
        self.assertEqual(self.run_briefing()["status"], "sent")
        self.assertEqual(self.run_briefing()["status"], "sent")
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.generated), 1)

    def test_failed_delivery_reuses_saved_messages_and_retry_key(self):
        attempts = []
        def fail(config, pending):
            attempts.append(pending["retry_key"])
            raise brief.BriefingError("line_unavailable")
        with self.assertRaises(brief.BriefingError):
            self.run_briefing(sender=fail)
        state = json.loads(self.path.read_text())
        self.assertEqual(state["status"], "failed")
        self.assertEqual(self.run_briefing()["status"], "sent")
        self.assertEqual(self.sent[0]["retry_key"], attempts[0])
        self.assertEqual(len(self.generated), 1)

    def test_retries_stop_after_four_attempts(self):
        def fail(*args):
            raise brief.BriefingError("research_unavailable")
        for _ in range(4):
            with self.assertRaises(brief.BriefingError):
                self.run_briefing(collector=fail)
        self.assertEqual(self.run_briefing(collector=fail)["status"], "failed")
        self.assertEqual(json.loads(self.path.read_text())["attempts"], 4)

    def test_previously_delivered_urls_reach_collector(self):
        self.run_briefing()
        seen = []
        def collect(now, sent):
            seen.extend(sent)
            return {"version": 1, "articles": [], "failed_sources": []}
        self.assertEqual(self.run_briefing(now=NOW + dt.timedelta(days=1), collector=collect)["status"], "no_new_stories")
        self.assertEqual(seen, [URL])

    def test_quota_hold_never_pushes(self):
        calls = []
        def request(token, path, *args, **kwargs):
            calls.append(path)
            return {"type": "limited", "value": 200} if path == "message/quota" else {"totalUsage": 190}
        import hashlib
        pending = {"recipient_hash": hashlib.sha256(RECIPIENT.encode()).hexdigest(), "messages": [], "retry_key": "fixed"}
        with self.assertRaises(brief.BriefingError):
            brief.send(self.config, pending, request=request)
        self.assertNotIn("message/push", calls)

    def test_split_bubbles_use_one_push_with_the_persisted_retry_key(self):
        import hashlib
        pending = {"recipient_hash": hashlib.sha256(RECIPIENT.encode()).hexdigest(),
                   "messages": brief.render(BRIEFING_V2, RESEARCH_V1["articles"]), "retry_key": "fixed"}
        calls = []
        def request(token, path, payload=None, retry_key=None):
            calls.append((path, payload, retry_key))
            return {"type": "limited", "value": 200} if path == "message/quota" else {"totalUsage": 5}
        brief.send(self.config, pending, request=request)
        pushes = [item for item in calls if item[0] == "message/push"]
        self.assertEqual(len(pushes), 1)
        self.assertEqual(len(pushes[0][1]["messages"]), 2)
        self.assertEqual(pushes[0][2], "fixed")

    def test_accepted_line_retry_is_success_but_other_409_is_failure(self):
        headers = Message()
        headers["X-Line-Accepted-Request-Id"] = "accepted"
        class Client:
            def open(self, *args, **kwargs):
                raise urllib.error.HTTPError("https://api.line.me", 409, "Conflict", headers, None)
        with patch.object(brief, "opener", lambda: Client()):
            self.assertTrue(brief.line_request("token", "message/push", {}, "fixed")["already_accepted"])
            del headers["X-Line-Accepted-Request-Id"]
            with self.assertRaisesRegex(brief.BriefingError, "line_request_failed"):
                brief.line_request("token", "message/push", {}, "fixed")

    def test_changed_recipient_does_not_send_saved_messages(self):
        import hashlib
        pending = {"recipient_hash": hashlib.sha256(b"someone-else").hexdigest()}
        with self.assertRaisesRegex(brief.BriefingError, "recipient_changed"):
            brief.send(self.config, pending, request=lambda *args: self.fail("must not send"))

    def test_feed_filters_old_future_and_previously_delivered_articles(self):
        feed = b'''<rss><channel>
          <item><title>Old</title><link>https://github.blog/old/</link><pubDate>Sat, 01 Nov 2026 00:00:00 GMT</pubDate></item>
          <item><title>Future</title><link>https://github.blog/future/</link><pubDate>Sat, 30 Nov 2026 00:00:00 GMT</pubDate></item>
          <item><title>Fresh</title><link>https://github.blog/fresh/</link><pubDate>Fri, 28 Nov 2026 00:00:00 GMT</pubDate></item>
          </channel></rss>'''
        def fetch(url):
            return feed if url in brief.FEEDS else b"<article>" + b"source facts " * 40 + b"</article>"
        result = brief.collect(NOW, fetcher=fetch)
        self.assertEqual([item["url"] for item in result["articles"]], ["https://github.blog/fresh/"])
        self.assertEqual(brief.collect(NOW, ["https://github.blog/fresh/"], fetcher=fetch)["articles"], [])

    def test_total_source_failure_is_not_reported_as_no_news(self):
        def fail(url):
            raise brief.BriefingError("source_unavailable")
        with self.assertRaisesRegex(brief.BriefingError, "research_unavailable"):
            brief.collect(NOW, fetcher=fail)

    def test_official_feed_summary_is_kept_when_article_cannot_be_read(self):
        feed = ("<rss><channel><item><title>Release</title>"
                "<link>https://github.blog/fresh/</link>"
                "<pubDate>Fri, 28 Nov 2026 00:00:00 GMT</pubDate>"
                "<description>" + "Verified official summary. " * 10 + "</description>"
                "</item></channel></rss>").encode()
        def fetch(url):
            if url in brief.FEEDS:
                return feed
            raise brief.BriefingError("source_unavailable")
        result = brief.collect(NOW, fetcher=fetch)
        self.assertEqual(result["articles"][0]["text_level"], "official_feed_summary")
        self.assertEqual(result["failed_sources"], ["https://github.blog/fresh/"])

    def test_publisher_date_is_preserved_for_evening_utc_publications(self):
        articles = copy.deepcopy(RESEARCH_V1["articles"])
        articles[0]["published_at"] = "2026-11-28T20:00:00+00:00"
        self.assertIn("11/28 · ", brief.render(BRIEFING_V2, articles)[-1]["text"])

    def test_six_bubbles_cannot_accidentally_be_sent_as_two_charged_pushes(self):
        value, articles = {"stories": []}, []
        for number in range(3):
            url = "https://github.blog/test-%s/" % number
            articles.append(dict(RESEARCH_V1["articles"][0], url=url))
            value["stories"].append({"source_url": url, "parts": ["一つ目。", "二つ目。"]})
        with self.assertRaisesRegex(brief.BriefingError, "briefing_too_long"):
            brief.render(value, articles)

    def test_group_delivery_is_not_allowed(self):
        with patch.dict(os.environ, {"LINE_BRIEFING_RECIPIENT": "C" + "a" * 32}):
            with self.assertRaisesRegex(brief.BriefingError, "private_line_recipient_required"):
                brief.credential(self.config, "recipient")

    def test_untrusted_urls_are_rejected(self):
        for url in ["http://github.blog/a", "https://127.0.0.1/a", "https://github.blog.evil/a", "https://user@github.blog/a"]:
            with self.assertRaises(brief.BriefingError):
                brief.canonical_url(url)

    def test_editor_cannot_access_sender_secrets_or_tools(self):
        captured = {}
        def execute(command, **kwargs):
            if command[1:] == ["login", "status"]:
                return subprocess.CompletedProcess(command, 0, stdout="Logged in using ChatGPT", stderr="")
            captured.update(command=command, **kwargs)
            Path(command[command.index("--output-last-message") + 1]).write_text(json.dumps(BRIEFING_V2))
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        with patch.object(brief.subprocess, "run", execute):
            brief.summarize(RESEARCH_V1, {}, NOW)
        self.assertNotIn("LINE_BRIEFING_TOKEN", captured["env"])
        self.assertNotIn("ANTHROPIC_API_KEY", captured["env"])
        self.assertIn("--ignore-user-config", captured["command"])
        self.assertIn("shell_tool", captured["command"])
        self.assertIn("hooks", captured["command"])
        self.assertIn('forced_login_method="chatgpt"', captured["command"])
        self.assertIn("投稿は何が起きたかの短い概要だけ", captured["input"])
        self.assertIn("詳しい説明はリンク先の公式記事に任せる", captured["input"])
        self.assertNotIn("役立ち方や面白い点があれば短く添える", captured["input"])

    def test_api_key_login_cannot_start_a_paid_model_call(self):
        calls = []
        def execute(command, **kwargs):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, stdout="Logged in using an API key", stderr="")
        with patch.object(brief.subprocess, "run", execute):
            with self.assertRaisesRegex(brief.BriefingError, "subscription_login_required"):
                brief.summarize(RESEARCH_V1, {}, NOW)
        self.assertEqual(len(calls), 1)

    def test_launchagent_starts_at_selected_time_as_well_as_polling_for_retries(self):
        config_path = Path(self.temporary.name) / "config.json"
        config_path.write_text(json.dumps({"hour": 7, "minute": 30}))
        value = plistlib.loads(brief.launchagent(config_path))
        self.assertEqual(value["StartCalendarInterval"], {"Hour": 7, "Minute": 30})
        self.assertEqual(value["StartInterval"], 900)

    def test_launchagent_only_prints_configuration_and_uses_current_python(self):
        value = plistlib.loads(brief.launchagent(Path("/tmp/not-installed.json")))
        self.assertEqual(value["StartInterval"], 900)
        self.assertNotIn("EnvironmentVariables", value)
        self.assertIn("/tmp/not-installed.json", value["ProgramArguments"])


if __name__ == "__main__":
    unittest.main()

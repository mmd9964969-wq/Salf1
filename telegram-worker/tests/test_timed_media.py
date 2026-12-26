import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from timed_media import (
    build_caption,
    claim_due_timed_media_jobs,
    default_timed_media_settings,
    detect_timed_media,
    enqueue_timed_media_job,
    log_event,
    mark_timed_media_retry,
    parse_command,
    scope_allows,
    sender_html,
    status_text,
)


# Class names mirror Telethon's TL types; detection is duck-typed.
class MessageMediaPhoto:
    def __init__(self, ttl_seconds=None):
        self.photo = object()
        self.ttl_seconds = ttl_seconds


class DocumentAttributeAudio:
    def __init__(self, voice=False):
        self.voice = voice


class DocumentAttributeVideo:
    def __init__(self, round_message=False):
        self.round_message = round_message


class MessageMediaDocument:
    def __init__(self, ttl_seconds=None, mime_type="video/mp4", attributes=None):
        self.document = SimpleNamespace(
            mime_type=mime_type, attributes=attributes or [])
        self.ttl_seconds = ttl_seconds


def msg(media):
    return SimpleNamespace(media=media)


class DetectTests(unittest.TestCase):
    def test_timed_photo_video_voice_video_note_document(self):
        self.assertEqual(detect_timed_media(msg(MessageMediaPhoto(10))),
                         {"kind": "photo", "ttl_seconds": 10})
        self.assertEqual(
            detect_timed_media(msg(MessageMediaDocument(30)))["kind"], "video")
        self.assertEqual(detect_timed_media(msg(MessageMediaDocument(
            5, "audio/ogg", [DocumentAttributeAudio(voice=True)])))["kind"], "voice")
        self.assertEqual(detect_timed_media(msg(MessageMediaDocument(
            5, "video/mp4", [DocumentAttributeVideo(round_message=True)])))["kind"],
            "video_note")
        self.assertEqual(detect_timed_media(msg(MessageMediaDocument(
            60, "application/pdf")))["kind"], "document")

    def test_normal_media_and_text_are_ignored(self):
        self.assertIsNone(detect_timed_media(msg(MessageMediaPhoto(None))))
        self.assertIsNone(detect_timed_media(msg(MessageMediaPhoto(0))))
        self.assertIsNone(detect_timed_media(msg(MessageMediaDocument(None))))
        self.assertIsNone(detect_timed_media(msg(None)))
        self.assertIsNone(detect_timed_media(None))


class CommandTests(unittest.TestCase):
    def test_official_commands_exact(self):
        self.assertEqual(parse_command("ذخیره رسانه تایم‌دار"), "status")
        self.assertEqual(parse_command("تنظیمات ذخیره رسانه تایم‌دار"), "settings")
        self.assertEqual(parse_command("وضعیت ذخیره رسانه تایم‌دار"), "status")
        self.assertEqual(parse_command("فعال کردن ذخیره رسانه تایم‌دار"), "enable")
        self.assertEqual(parse_command("غیرفعال کردن ذخیره رسانه تایم‌دار"), "disable")
        self.assertEqual(
            parse_command("دامنه ذخیره رسانه تایم‌دار فقط گفتگوهای خصوصی"),
            "scope_private")

    def test_non_commands_do_not_match(self):
        self.assertIsNone(parse_command("ذخیره رسانه"))
        self.assertIsNone(parse_command("سلام فعال کردن ذخیره رسانه تایم‌دار"))
        self.assertIsNone(parse_command(""))


class ScopeAndCaptionTests(unittest.TestCase):
    def test_scope(self):
        self.assertTrue(scope_allows("all", "private"))
        self.assertTrue(scope_allows("all", "group"))
        self.assertTrue(scope_allows("all", "channel"))
        self.assertFalse(scope_allows("all", "saved"))
        self.assertTrue(scope_allows("private", "private"))
        self.assertFalse(scope_allows("private", "group"))

    def test_username_sender_keeps_username_only(self):
        rendered = sender_html(SimpleNamespace(
            id=111, username="javad_test", first_name="Javad", last_name=""))
        self.assertEqual(rendered, "@javad_test")

    def test_no_username_sender_name_is_profile_linked(self):
        rendered = sender_html(SimpleNamespace(
            id=222, username=None, first_name="جواد", last_name="جوادی"))
        self.assertEqual(rendered, '<a href="tg://user?id=222">جواد جوادی</a>')

    def test_caption_metadata_latin_digits_and_original(self):
        caption = build_caption({
            "sender_id": 222, "sender_username": None, "sender_name": "جواد",
            "chat_title": "گروه تست", "ttl_seconds": 10,
            "original_caption": "سلام <b>دنیا</b>",
        }, "14:20")
        self.assertIn("رسانه تایم‌دار ذخیره شد.", caption)
        self.assertIn("زمان دریافت | 14:20", caption)
        self.assertIn("زمان رسانه | 10 ثانیه", caption)
        self.assertIn("سلام &lt;b&gt;دنیا&lt;/b&gt;", caption)
        self.assertNotIn("۱۴", caption)

    def test_defaults_off_and_status_text(self):
        settings = default_timed_media_settings()
        self.assertFalse(settings["enabled"])
        self.assertEqual(settings["scope"], "all")
        self.assertIn("وضعیت | خاموش", status_text(settings))
        settings["enabled"] = True
        self.assertIn("ذخیره موفق امروز | 3",
                      status_text(settings, {"sent_today": 3, "in_progress": 0}))


class FakePool:
    def __init__(self):
        self.rows = {}

    async def fetchval(self, query, *args):
        key = (args[0], args[1], args[2])
        if key in self.rows:
            return None
        self.rows[key] = {
            "customer_id": args[0], "chat_id": args[1], "message_id": args[2],
            "media_kind": args[9], "status": "pending", "attempts": 0,
        }
        return True

    async def fetch(self, query, limit):
        due = [r for r in self.rows.values() if r["status"] == "pending"][:limit]
        for row in due:
            row["status"] = "processing"
            row["attempts"] += 1
        return due


def job(message_id):
    return {
        "customer_id": 1, "chat_id": -100, "message_id": message_id,
        "sender_id": 2, "chat_title": "گروه", "chat_type": "group",
        "media_kind": "photo", "ttl_seconds": 10,
    }


class QueueBurstTests(unittest.IsolatedAsyncioTestCase):
    async def test_bursts_1_5_10_and_dedup(self):
        for count in (1, 5, 10):
            pool = FakePool()
            results = await asyncio.gather(*(
                enqueue_timed_media_job(pool, job(1000 + i))
                for i in range(count)))
            self.assertEqual(results, [True] * count)
            # Same event again: no second copy. New message: accepted.
            self.assertFalse(await enqueue_timed_media_job(pool, job(1000)))
            self.assertTrue(await enqueue_timed_media_job(pool, job(9999)))
            claimed = await claim_due_timed_media_jobs(pool, 50)
            self.assertEqual(len(claimed), count + 1)
            self.assertTrue(all(r["attempts"] == 1 for r in claimed))


class ExactlyOnceTests(unittest.IsolatedAsyncioTestCase):
    def test_log_event_accepts_media_kind(self):
        # Regression: _tm_log(kind, ..., kind="voice") raised TypeError
        # after delivery, retrying the job and saving the voice 4 times.
        record = log_event("sent", "cust", 123, 456, kind="voice",
                           sent_message_id=789)
        self.assertEqual(record["type"], "timed_media.sent")
        self.assertEqual(record["kind"], "voice")
        record = log_event("received", "cust", 123, 456, kind="voice", ttl=10)
        self.assertEqual(record["type"], "timed_media.received")

    async def test_retry_never_overwrites_sent_job(self):
        queries = []

        class Pool:
            async def execute(self, query, *args):
                queries.append(query)
                return "UPDATE 0"

        status = await mark_timed_media_retry(
            Pool(),
            {"customer_id": 1, "chat_id": 2, "message_id": 3, "attempts": 1},
            "TypeError: boom", 5, "/tmp/media.ogg")
        self.assertEqual(status, "pending")
        self.assertIn("status <> 'sent'", queries[0])


if __name__ == "__main__":
    unittest.main()

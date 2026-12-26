import asyncio
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from private_auto_reply import (
    claim_reply,
    classify_owner_status,
    decide_reply,
    default_settings,
    exception_key,
    log_event,
    parse_command,
    render_reply_text,
    status_text,
    validate_reply_text,
)


# Class names mirror Telethon's TL types; classification is duck-typed.
class UserStatusOnline:
    def __init__(self, expires=None):
        self.expires = expires


class UserStatusOffline:
    def __init__(self, was_online=None):
        self.was_online = was_online


class UserStatusRecently:
    pass


class UserStatusEmpty:
    pass


class SomethingElse:
    pass


def decision(**overrides):
    base = dict(
        enabled=True,
        reply_text="سلام. پیام شما رسید.",
        owner_state="offline",
        is_private=True,
        is_outgoing=False,
        sender_is_bot=False,
        sender_is_self=False,
        sender_deleted=False,
        is_exception=False,
        message_age_seconds=1,
    )
    base.update(overrides)
    return decide_reply(**base)


class OwnerStateTests(unittest.TestCase):
    def test_online_never_sends(self):
        now = datetime.now(timezone.utc)
        self.assertEqual(
            classify_owner_status(UserStatusOnline(now + timedelta(minutes=5)), now),
            "online")
        self.assertEqual(decision(owner_state="online"),
                         (False, "owner_online"))

    def test_expired_online_is_offline(self):
        now = datetime.now(timezone.utc)
        self.assertEqual(
            classify_owner_status(UserStatusOnline(now - timedelta(seconds=1)), now),
            "offline")

    def test_offline_states_send(self):
        for status in (UserStatusOffline(), UserStatusRecently(),
                       UserStatusEmpty()):
            self.assertEqual(classify_owner_status(status), "offline")
        self.assertEqual(decision(owner_state="offline"), (True, "offline"))

    def test_unknown_never_sends(self):
        self.assertEqual(classify_owner_status(None), "unknown")
        self.assertEqual(classify_owner_status(SomethingElse()), "unknown")
        self.assertEqual(decision(owner_state="unknown"),
                         (False, "owner_state_unknown"))


class DecisionTests(unittest.TestCase):
    def test_rejections(self):
        self.assertEqual(decision(enabled=False)[1], "disabled")
        self.assertEqual(decision(reply_text="")[1], "no_text")
        self.assertEqual(decision(is_private=False)[1], "not_private_incoming")
        self.assertEqual(decision(is_outgoing=True)[1], "not_private_incoming")
        self.assertEqual(decision(sender_is_bot=True)[1], "bot")
        self.assertEqual(decision(sender_is_self=True)[1], "self")
        self.assertEqual(decision(sender_deleted=True)[1], "deleted")
        self.assertEqual(decision(is_exception=True)[1], "exception")
        self.assertEqual(decision(message_age_seconds=301)[1], "stale")
        self.assertTrue(decision(message_age_seconds=300)[0])


class CommandTests(unittest.TestCase):
    def test_official_commands_exact(self):
        self.assertEqual(parse_command("پاسخ خودکار پیوی"), ("status", None))
        self.assertEqual(parse_command("تنظیمات پاسخ خودکار پیوی"),
                         ("settings", None))
        self.assertEqual(parse_command("تنظیم متن پاسخ خودکار"),
                         ("set_text", None))
        self.assertEqual(parse_command("فعال کردن پاسخ خودکار پیوی"),
                         ("enable", None))
        self.assertEqual(parse_command("غیرفعال کردن پاسخ خودکار پیوی"),
                         ("disable", None))
        self.assertEqual(parse_command("فاصله پاسخ خودکار پیوی 15 دقیقه"),
                         ("cooldown", 900))
        self.assertEqual(parse_command("فاصله پاسخ خودکار پیوی ۳ ساعت"),
                         ("cooldown", 10800))
        self.assertEqual(
            parse_command("استثنای پاسخ خودکار پیوی @Javad_Test"),
            ("exception_add", "javad_test"))
        self.assertEqual(
            parse_command("حذف استثنای پاسخ خودکار پیوی 123456"),
            ("exception_remove", "123456"))

    def test_non_commands_do_not_match(self):
        self.assertIsNone(parse_command("پاسخ خودکار"))
        self.assertIsNone(parse_command("سلام فعال کردن پاسخ خودکار پیوی"))
        self.assertIsNone(parse_command("فاصله پاسخ خودکار پیوی 7 دقیقه"))
        self.assertIsNone(parse_command(""))

    def test_exception_key(self):
        self.assertEqual(exception_key("@User_Name"), "user_name")
        self.assertEqual(exception_key("123456"), "123456")
        self.assertIsNone(exception_key("bad name!"))
        self.assertIsNone(exception_key(""))


class TextTests(unittest.TestCase):
    def test_validate_and_render(self):
        self.assertEqual(validate_reply_text("  سلام  "), "سلام")
        with self.assertRaises(ValueError):
            validate_reply_text("   ")
        with self.assertRaises(ValueError):
            validate_reply_text("x" * 1001)
        self.assertEqual(
            render_reply_text("سلام {first_name}. پیام رسید.", "جواد"),
            "سلام جواد. پیام رسید.")
        self.assertEqual(
            render_reply_text("سلام {first_name}. پیام رسید.", None),
            "سلام . پیام رسید.")

    def test_defaults_off_and_status_says_online_never_sends(self):
        settings = default_settings()
        self.assertFalse(settings["enabled"])
        rendered = status_text(settings, {}, "online")
        self.assertIn("وقتی آنلاین باشید هیچ پاسخی ارسال نمی‌شود.", rendered)
        self.assertIn("وضعیت | خاموش", rendered)
        self.assertIn("فاصله پاسخ دوباره | 60 دقیقه", rendered)

    def test_log_has_no_text(self):
        record = log_event("sent", "cust", 123, 456, sent_message_id=789)
        self.assertEqual(record["type"], "private_auto_reply.sent")
        self.assertNotIn("text", record)


class FakeConn:
    """In-memory stand-in for the claim transaction."""

    def __init__(self, pool):
        self.pool = pool

    async def execute(self, query, *args):
        if "insert into salf1_private_auto_reply_activity" in query:
            customer, peer, message = args[0], args[1], args[2]
            kind = "auto"
            status = "skipped" if "'skipped'" in query else "claimed"
            self.pool.rows.setdefault(
                (customer, peer, message, kind),
                {"kind": kind, "status": status, "recent": True})
        return "OK"

    async def fetchval(self, query, *args):
        customer, peer = args[0], args[1]
        if "message_id=$3" in query:
            row = self.pool.rows.get((customer, peer, args[2], "auto"))
            return row["status"] if row else None
        for (c, p, _m, _k), row in self.pool.rows.items():
            if c == customer and p == peer and row.get("recent") and (
                    row["kind"] == "manual"
                    or row["status"] in ("claimed", "sent")):
                return row["kind"]
        return None

    def transaction(self):
        pool = self.pool

        class Tx:
            async def __aenter__(self):
                await pool.lock.acquire()
                return self

            async def __aexit__(self, *exc):
                pool.lock.release()
                return False

        return Tx()


class FakePool:
    def __init__(self):
        self.rows = {}
        self.lock = asyncio.Lock()

    def acquire(self):
        pool = self

        class Acquire:
            async def __aenter__(self):
                return FakeConn(pool)

            async def __aexit__(self, *exc):
                return False

        return Acquire()


class ClaimTests(unittest.IsolatedAsyncioTestCase):
    async def test_burst_same_person_one_claim(self):
        pool = FakePool()
        results = await asyncio.gather(*(
            claim_reply(pool, 1, 2, 100 + i, 3600) for i in range(10)))
        self.assertEqual(sum(1 for ok, _ in results if ok), 1)
        self.assertTrue(all(
            reason in ("claimed", "cooldown") for _, reason in results))

    async def test_duplicate_message_and_other_person(self):
        pool = FakePool()
        self.assertEqual(await claim_reply(pool, 1, 2, 100, 3600),
                         (True, "claimed"))
        self.assertEqual(await claim_reply(pool, 1, 2, 100, 3600),
                         (False, "duplicate"))
        self.assertEqual(await claim_reply(pool, 1, 3, 100, 3600),
                         (True, "claimed"))

    async def test_manual_recent_stands_down(self):
        pool = FakePool()
        pool.rows[(1, 2, 50, "manual")] = {
            "kind": "manual", "status": "sent", "recent": True}
        self.assertEqual(await claim_reply(pool, 1, 2, 100, 3600),
                         (False, "manual_recent"))


if __name__ == "__main__":
    unittest.main()

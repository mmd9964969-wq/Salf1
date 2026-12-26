import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from member_automation import (
    DEFAULT_PIN_TEXT,
    DEFAULT_WELCOME_TEXT,
    MAX_TEMPLATE_LENGTH,
    default_member_automation_settings,
    render_member_automation_message,
    validate_member_template,
)


class MemberAutomationDefaultsTests(unittest.TestCase):
    def test_default_settings_are_safe_and_disabled(self):
        settings = default_member_automation_settings()
        self.assertFalse(settings["enabled"])
        self.assertTrue(settings["welcome_enabled"])
        self.assertFalse(settings["pin_enabled"])
        self.assertEqual(settings["welcome_text"], DEFAULT_WELCOME_TEXT)
        self.assertEqual(settings["pin_text"], DEFAULT_PIN_TEXT)


class MemberAutomationTemplateTests(unittest.TestCase):
    def setUp(self):
        self.user = SimpleNamespace(
            id=123456789,
            username="javad_test",
            first_name="Javad",
            last_name="Builder",
        )

    def test_username_user_name_is_profile_link_and_variables_expand(self):
        rendered = render_member_automation_message(
            "سلام {first_name} · {group_name} · {mention} · {username} · {user_id}",
            self.user,
            "گروه آزمایشی",
        )
        self.assertIn("@javad_test", rendered)
        self.assertIn('<a href="tg://user?id=123456789">Javad</a>', rendered)
        self.assertIn("گروه آزمایشی", rendered)
        self.assertIn("123456789", rendered)

    def test_decorative_first_name_with_username_is_tagged(self):
        user = SimpleNamespace(
            id=777, username="donya_user",
            first_name="▁ ▂ ▄ ▅ ▆ ▇ █ Donya █ ▇ ▆ ▅ ▄ ▂ ▁",
            last_name="",
        )
        rendered = render_member_automation_message(
            "سلام خوش اومدی رفیق - {first_name}", user, "گروه")
        self.assertEqual(
            rendered,
            'سلام خوش اومدی رفیق - <a href="tg://user?id=777">'
            "▁ ▂ ▄ ▅ ▆ ▇ █ Donya █ ▇ ▆ ▅ ▄ ▂ ▁</a>",
        )

    def test_missing_username_uses_user_id_mention(self):
        user = SimpleNamespace(
            id=987654321, username=None, first_name="جواد", last_name="جوادی"
        )
        rendered = render_member_automation_message("خوش آمدی {username}", user, "گروه")
        self.assertIn('<a href="tg://user?id=987654321">جواد جوادی</a>', rendered)
        self.assertTrue(rendered.endswith("</a>"))
        self.assertNotIn("\n", rendered)

    def test_user_supplied_html_is_escaped(self):
        rendered = render_member_automation_message(
            "<b>متن</b> {group_name} {mention}",
            self.user,
            "<گروه>",
        )
        self.assertIn("&lt;b&gt;متن&lt;/b&gt;", rendered)
        self.assertIn("&lt;گروه&gt;", rendered)
        self.assertNotIn("<b>", rendered)

    def test_empty_and_oversized_templates_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_member_template("   ")
        with self.assertRaises(ValueError):
            validate_member_template("x" * (MAX_TEMPLATE_LENGTH + 1))

    def test_invalid_user_id_is_rejected(self):
        with self.assertRaises(ValueError):
            render_member_automation_message(
                "سلام {mention}",
                SimpleNamespace(id=0, username=None, first_name="کاربر"),
                "گروه",
            )


if __name__ == "__main__":
    unittest.main()


class FakePool:
    def __init__(self): self.rows={}
    async def fetchval(self, q, *a):
        key=a[:5]
        if key in self.rows: return None
        self.rows[key]={"customer_id":a[0],"chat_id":a[1],"action_message_id":a[2],"user_id":a[3],"delivery_type":a[4],"rendered_text":a[5],"status":"pending","attempts":0}
        return True
    async def fetch(self, q, limit):
        due=[r for r in self.rows.values() if r["status"]=="pending"][:limit]
        for r in due: r["status"]="processing"; r["attempts"]+=1
        return due
    async def execute(self, q, *a):
        key=a[:5]; r=self.rows[key]
        if "status='sent'" in q: r["status"]="sent"; r["sent_message_id"]=a[5]
        else: r["status"]=a[5]
        return "UPDATE 1"

class OutboxBurstTests(unittest.IsolatedAsyncioTestCase):
    async def test_bursts_1_5_10_and_dedup(self):
        from member_automation import (enqueue_member_automation_delivery,
            claim_due_member_automation_deliveries, mark_member_automation_sent,
            mark_member_automation_retry)
        for count in (1,5,10):
            pool=FakePool()
            # distinct action ids = consecutive joins; no cooldown
            results=[]
            import asyncio
            results=await asyncio.gather(*(
                enqueue_member_automation_delivery(pool,1,-100,1000+i,2000+i,"welcome",f"hi {i}")
                for i in range(count)))
            self.assertEqual(results,[True]*count)
            # duplicate same event rejected, different event same user accepted
            self.assertFalse(await enqueue_member_automation_delivery(pool,1,-100,1000,2000,"welcome","dup"))
            self.assertTrue(await enqueue_member_automation_delivery(pool,1,-100,9999,2000,"welcome","again"))
            rows=await claim_due_member_automation_deliveries(pool,50)
            self.assertEqual(len(rows),count+1)
            for r in rows: await mark_member_automation_sent(pool,r,42)
            self.assertTrue(all(r["status"]=="sent" for r in pool.rows.values()))
    async def test_retry_keeps_event(self):
        from member_automation import (enqueue_member_automation_delivery,
            claim_due_member_automation_deliveries, mark_member_automation_retry)
        pool=FakePool()
        await enqueue_member_automation_delivery(pool,1,-100,7,8,"welcome","hi")
        row=(await claim_due_member_automation_deliveries(pool,1))[0]
        status=await mark_member_automation_retry(pool,row,"FloodWait 30s",30)
        self.assertEqual(status,"pending")
        self.assertEqual(list(pool.rows.values())[0]["status"],"pending")

class MentionRefTests(unittest.TestCase):
    def test_ref_link_and_first_name_template_tag(self):
        user = SimpleNamespace(id=555, username=None, first_name="سارا",
                               last_name="", ref="u.555.Abc123")
        rendered = render_member_automation_message(
            "سلام خوش اومدی رفیق - {first_name}", user, "گروه")
        self.assertIn('<a href="tg://user?ref=u.555.Abc123">سارا</a>', rendered)
        self.assertNotIn("کاربر", rendered)

    def test_no_username_no_name_still_linked(self):
        user = SimpleNamespace(id=556, username="", first_name="", last_name="")
        rendered = render_member_automation_message(
            "سلام خوش اومدی رفیق - {username}", user, "گروه")
        self.assertIn('<a href="tg://user?id=556">کاربر</a>', rendered)


class AcceptedJoinRecoveryTests(unittest.TestCase):
    def test_extract_join_user_ids_all_paths(self):
        from member_automation import extract_join_user_ids
        self.assertEqual(
            extract_join_user_ids("MessageActionChatAddUser", [11, 12], 99),
            [11, 12])
        self.assertEqual(
            extract_join_user_ids("MessageActionChatJoinedByLink", None, 21),
            [21])
        # Approved join request: the joining member is the sender.
        self.assertEqual(
            extract_join_user_ids("MessageActionChatJoinedByRequest", None, 31),
            [31])
        self.assertEqual(
            extract_join_user_ids("MessageActionChatJoinedByRequest", None, 0),
            [])
        self.assertEqual(
            extract_join_user_ids("MessageActionChatDeleteUser", [41], 41), [])

    def test_participant_update_join_detection(self):
        from member_automation import participant_update_is_join
        # Approved request / invite: absent -> member.
        self.assertTrue(participant_update_is_join("", "ChannelParticipant"))
        self.assertTrue(participant_update_is_join(
            "ChannelParticipantLeft", "ChannelParticipant"))
        self.assertTrue(participant_update_is_join(
            "ChannelParticipantBanned", "ChannelParticipantAdmin"))
        # Promotion of an existing member is not a join.
        self.assertFalse(participant_update_is_join(
            "ChannelParticipant", "ChannelParticipantAdmin"))
        # Leaving / being banned is not a join.
        self.assertFalse(participant_update_is_join(
            "ChannelParticipant", "ChannelParticipantLeft"))
        self.assertFalse(participant_update_is_join("", ""))

    def test_join_message_recency_window(self):
        from datetime import datetime, timedelta, timezone
        from member_automation import join_message_is_recent
        now = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(join_message_is_recent(
            now - timedelta(minutes=5), now, 3 * 3600))
        self.assertTrue(join_message_is_recent(
            now - timedelta(hours=2, minutes=59), now, 3 * 3600))
        self.assertFalse(join_message_is_recent(
            now - timedelta(hours=4), now, 3 * 3600))
        self.assertFalse(join_message_is_recent(None, now, 3 * 3600))


class ReconcileQueryTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_deliveries_and_enabled_settings(self):
        from member_automation import (
            existing_member_automation_deliveries,
            list_enabled_member_automation_settings)

        class Pool:
            async def fetch(self, q, *a):
                if "salf1_member_automation_settings" in q:
                    return [{"customer_id": 1, "chat_id": -100,
                             "welcome_enabled": True, "pin_enabled": False}]
                return [{"action_message_id": 10, "user_id": 20,
                         "delivery_type": "welcome"}]

        pool = Pool()
        rows = await list_enabled_member_automation_settings(pool)
        self.assertEqual(rows[0]["chat_id"], -100)
        existing = await existing_member_automation_deliveries(
            pool, 1, -100, [10, 11])
        self.assertEqual(existing, {(10, 20, "welcome")})
        self.assertEqual(
            await existing_member_automation_deliveries(pool, 1, -100, []),
            set())


class AdminLogRecoveryTests(unittest.TestCase):
    def test_admin_log_join_user_ids(self):
        from member_automation import admin_log_join_user_id
        # Approved join request: event user is the joined member.
        self.assertEqual(admin_log_join_user_id(
            "ChannelAdminLogEventActionParticipantJoinByRequest", 31, 99), 31)
        self.assertEqual(admin_log_join_user_id(
            "ChannelAdminLogEventActionParticipantJoin", 32), 32)
        self.assertEqual(admin_log_join_user_id(
            "ChannelAdminLogEventActionParticipantJoinByInvite", 33), 33)
        # Invite: event user invited, participant joined.
        self.assertEqual(admin_log_join_user_id(
            "ChannelAdminLogEventActionParticipantInvite", 99, 34), 34)
        self.assertEqual(admin_log_join_user_id(
            "ChannelAdminLogEventActionParticipantLeave", 35), 0)

    def test_synthetic_action_keys_do_not_collide_with_message_ids(self):
        from member_automation import (
            ADMIN_LOG_ACTION_OFFSET, PARTICIPANT_ACTION_OFFSET)
        self.assertGreater(ADMIN_LOG_ACTION_OFFSET + 123, 10**12)
        self.assertNotEqual(ADMIN_LOG_ACTION_OFFSET, PARTICIPANT_ACTION_OFFSET)


class RecentDeliveryDedupTests(unittest.IsolatedAsyncioTestCase):
    async def test_recent_delivery_blocks_second_path_only(self):
        from member_automation import recent_member_automation_delivery

        class Pool:
            def __init__(self, found): self.found = found
            async def fetchval(self, q, *a):
                assert "status in ('pending','processing','sent')" in q
                return True if self.found else None

        self.assertTrue(await recent_member_automation_delivery(
            Pool(True), 1, -100, 20, "welcome"))
        self.assertFalse(await recent_member_automation_delivery(
            Pool(False), 1, -100, 20, "welcome"))
        self.assertFalse(await recent_member_automation_delivery(
            None, 1, -100, 20, "welcome"))


class NoOldWelcomeTests(unittest.TestCase):
    def test_recovery_window_only_recent_joins(self):
        from datetime import datetime, timedelta, timezone
        from member_automation import (
            MEMBER_RECONCILE_WINDOW_SECONDS, join_message_is_recent)
        self.assertEqual(MEMBER_RECONCILE_WINDOW_SECONDS, 300)
        now = datetime(2026, 12, 26, 13, 30, tzinfo=timezone.utc)
        self.assertTrue(join_message_is_recent(
            now - timedelta(minutes=4), now, MEMBER_RECONCILE_WINDOW_SECONDS))
        # Old joins never get a late welcome.
        self.assertFalse(join_message_is_recent(
            now - timedelta(minutes=6), now, MEMBER_RECONCILE_WINDOW_SECONDS))
        self.assertFalse(join_message_is_recent(
            now - timedelta(hours=3), now, MEMBER_RECONCILE_WINDOW_SECONDS))

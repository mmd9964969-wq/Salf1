import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import tag_members as tm


class ChannelParticipantAdmin:
    pass


class ChannelParticipantCreator:
    pass


class ChannelParticipant:
    pass


class User:
    def __init__(self, uid, username="", first_name="", last_name="",
                 bot=False, deleted=False, participant=None):
        self.id = uid
        self.username = username
        self.first_name = first_name
        self.last_name = last_name
        self.bot = bot
        self.deleted = deleted
        self.participant = participant


class Chat:
    pass


class Channel:
    def __init__(self, megagroup=True):
        self.megagroup = megagroup


class FloodWaitError(Exception):
    def __init__(self, seconds):
        self.seconds = seconds


class FakeClient:
    def __init__(self, users, flood_once=False):
        self.users = users
        self.sent = []
        self.flood_once = flood_once

    async def get_participants(self, entity, filter=None):
        if filter is not None:
            return [u for u in self.users
                    if isinstance(u.participant,
                                  (ChannelParticipantAdmin,
                                   ChannelParticipantCreator))]
        return list(self.users)

    async def send_message(self, entity, body, parse_mode=None,
                           reply_to=None):
        if self.flood_once:
            self.flood_once = False
            raise FloodWaitError(3)
        self.sent.append((body, parse_mode, reply_to))


async def no_sleep(_seconds):
    return None


class ParseTests(unittest.TestCase):
    def test_commands(self):
        self.assertEqual(tm.parse_command("تگ همه"), (tm.ALL, ""))
        self.assertEqual(tm.parse_command("تگ مدیران"), (tm.ADMINS, ""))
        self.assertEqual(tm.parse_command("توقف تگ"), (tm.STOP, ""))

    def test_custom_text_kept_as_typed(self):
        mode, text = tm.parse_command("تگ همه سلام بچه‌ها\nبیاید گروه")
        self.assertEqual(mode, tm.ALL)
        self.assertEqual(text, "سلام بچه‌ها\nبیاید گروه")
        mode, text = tm.parse_command("تگ مدیران: لطفا بررسی کنید")
        self.assertEqual((mode, text), (tm.ADMINS, "لطفا بررسی کنید"))

    def test_sentence_untouched(self):
        for text in ["سلام تگ همه", "تگ", "تگ کن", "", "همه رو تگ کن"]:
            self.assertIsNone(tm.parse_command(text), text)


class SelectTests(unittest.TestCase):
    def setUp(self):
        self.users = [
            User(1, "owner"),
            User(2, "admin1", participant=ChannelParticipantAdmin()),
            User(3, "", "Donya", participant=ChannelParticipant()),
            User(4, "somebot", bot=True),
            User(5, "gone", deleted=True),
            User(6, "", "Creator", participant=ChannelParticipantCreator()),
            User(3, "", "Donya"),
        ]

    def test_all_admins_first_no_bots_no_owner_no_dupes(self):
        chosen = tm.select_members(self.users, mode=tm.ALL, owner_id=1)
        self.assertEqual([u.id for u in chosen], [2, 6, 3])

    def test_admins_only(self):
        chosen = tm.select_members(self.users, mode=tm.ADMINS, owner_id=1)
        self.assertEqual([u.id for u in chosen], [2, 6])

    def test_prefiltered_admin_list_trusted(self):
        plain = [User(2, "a"), User(6, "c")]
        chosen = tm.select_members(plain, mode=tm.ADMINS, owner_id=1)
        self.assertEqual([u.id for u in chosen], [2, 6])

    def test_group_entity(self):
        self.assertTrue(tm.is_group_entity(Chat()))
        self.assertTrue(tm.is_group_entity(Channel(megagroup=True)))
        self.assertFalse(tm.is_group_entity(Channel(megagroup=False)))
        self.assertFalse(tm.is_group_entity(User(9)))


class MentionTests(unittest.TestCase):
    def test_username_exact(self):
        self.assertEqual(tm.mention(User(2, "admin1")), "@admin1")

    def test_no_username_linked_real_name(self):
        self.assertEqual(
            tm.mention(User(3, "", "Donya")),
            '<a href="tg://user?id=3">Donya</a>')

    def test_batches_and_custom_text_first_only(self):
        users = [User(100 + i, f"u{i}") for i in range(45)]
        batches = tm.build_batches(users, "سلام <b>همه</b>")
        self.assertEqual(len(batches), 3)
        self.assertTrue(batches[0].startswith("سلام &lt;b&gt;همه&lt;/b&gt;"))
        self.assertNotIn("سلام", batches[1])
        self.assertEqual(batches[2].count("@"), 5)


class ExecuteTests(unittest.TestCase):
    def run_execute(self, client, mode=tm.ALL, **kwargs):
        return asyncio.run(tm.execute(
            client, entity=Chat(), mode=mode, owner_id=1,
            sleep=no_sleep, **kwargs))

    def test_tag_all_sends_batches(self):
        users = [User(1, "owner")] + [
            User(100 + i, f"u{i}") for i in range(25)]
        client = FakeClient(users)
        result = self.run_execute(client)
        self.assertEqual(result["tagged"], 25)
        self.assertEqual(result["messages"], 2)
        self.assertTrue(all(p == "html" for _, p, _ in client.sent))

    def test_tag_admins_and_reply(self):
        users = [
            User(2, "a", participant=ChannelParticipantAdmin()),
            User(3, "m", participant=ChannelParticipant()),
        ]
        client = FakeClient(users)
        result = self.run_execute(client, mode=tm.ADMINS, reply_to_id=77)
        self.assertEqual(result["tagged"], 1)
        self.assertEqual(client.sent[0][2], 77)
        self.assertIn("@a", client.sent[0][0])
        self.assertNotIn("@m", client.sent[0][0])

    def test_stop_event(self):
        users = [User(100 + i, f"u{i}") for i in range(60)]
        client = FakeClient(users)
        stop = asyncio.Event()
        stop.set()
        result = self.run_execute(client, stop_event=stop)
        self.assertTrue(result["stopped"])
        self.assertEqual(client.sent, [])

    def test_flood_wait_honoured_then_sent(self):
        client = FakeClient([User(2, "a")], flood_once=True)
        result = self.run_execute(client)
        self.assertEqual(result["tagged"], 1)
        self.assertEqual(len(client.sent), 1)


if __name__ == "__main__":
    unittest.main()

import asyncio
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import delete_reply as dr


class FakeClient:
    def __init__(self, fail_revoke_true=False):
        self.calls = []
        self.fail_revoke_true = fail_revoke_true

    async def delete_messages(self, entity, message_ids, revoke=True):
        self.calls.append((entity, list(message_ids), revoke))
        if self.fail_revoke_true and revoke:
            raise RuntimeError("forbidden")


class Channel:
    pass


class Chat:
    pass


class User:
    pass


class ParseTests(unittest.TestCase):
    def test_exact_commands(self):
        self.assertEqual(dr.parse_command("حذف"), dr.SELF)
        self.assertEqual(dr.parse_command("حذف دوطرفه"), dr.BOTH)
        self.assertEqual(dr.parse_command("حذف دو طرفه"), dr.BOTH)
        self.assertEqual(dr.parse_command(" حذف  دو‌طرفه "), dr.BOTH)

    def test_non_commands_untouched(self):
        for text in ["حذف کن", "اینو حذف", "حذف پیام", "سلام", "",
                     "حذف دوطرفه لطفا"]:
            self.assertIsNone(dr.parse_command(text), text)

    def test_chat_kind(self):
        self.assertEqual(dr.chat_kind(Channel()), "channel")
        self.assertEqual(dr.chat_kind(Chat()), "basic")
        self.assertEqual(dr.chat_kind(User()), "private")
        self.assertEqual(dr.chat_kind(None, -1001234567890), "channel")
        self.assertEqual(dr.chat_kind(None, -12345), "basic")
        self.assertEqual(dr.chat_kind(None, 12345), "private")


class ExecuteTests(unittest.TestCase):
    def run_execute(self, client, mode, entity, chat_id=None):
        return asyncio.run(dr.execute(
            client, command_entity=entity, command_id=20,
            target_entity=entity, target_id=10, mode=mode,
            target_chat_id=chat_id))

    def test_self_private(self):
        client = FakeClient()
        result = self.run_execute(client, dr.SELF, User(), 555)
        # Command deleted for everyone, target only for the owner.
        self.assertEqual(client.calls,
                         [(client.calls[0][0], [20], True),
                          (client.calls[1][0], [10], False)])
        self.assertTrue(result["command_deleted"])
        self.assertTrue(result["target_deleted"])

    def test_both_private(self):
        client = FakeClient()
        self.run_execute(client, dr.BOTH, User(), 555)
        self.assertEqual([c[1:] for c in client.calls],
                         [([20], True), ([10], True)])

    def test_self_supergroup_never_deletes_for_everyone(self):
        client = FakeClient()
        result = self.run_execute(client, dr.SELF, Channel(),
                                  -1001234567890)
        # Only the command is removed; the target stays for everyone.
        self.assertEqual([c[1:] for c in client.calls], [([20], True)])
        self.assertTrue(result["target_skipped"])
        self.assertFalse(result["target_deleted"])

    def test_both_supergroup(self):
        client = FakeClient()
        self.run_execute(client, dr.BOTH, Channel(), -1001234567890)
        self.assertEqual([c[1:] for c in client.calls],
                         [([20], True), ([10], True)])

    def test_self_basic_group(self):
        client = FakeClient()
        self.run_execute(client, dr.SELF, Chat(), -12345)
        self.assertEqual([c[1:] for c in client.calls],
                         [([20], True), ([10], False)])

    def test_command_fallback_and_silent_failure(self):
        client = FakeClient(fail_revoke_true=True)
        result = self.run_execute(client, dr.BOTH, User(), 555)
        self.assertIn(([20], False),
                      [c[1:] for c in client.calls])
        self.assertFalse(result["target_deleted"])


if __name__ == "__main__":
    unittest.main()

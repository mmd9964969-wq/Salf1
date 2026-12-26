"""Silent delete-reply commands for the self account.

The owner replies to a message and writes exactly one of:

- «حذف»        delete the replied message only for the owner.
- «حذف دوطرفه» delete the replied message for everyone.

The command message itself is always deleted for everyone, and no
text reply is ever sent. Nothing here logs message content.

Telegram only supports delete-only-for-me (revoke=False) in private
chats and basic groups. In supergroups and channels every deletion
is for everyone, so «حذف» there must NOT touch the target message:
deleting it would break the owner's rule that it stays for others.
Only the command message is removed in that case.
"""

from __future__ import annotations

SELF = "self"
BOTH = "both"

_COMMANDS = {
    "حذف": SELF,
    "حذف دوطرفه": BOTH,
    "حذف دو طرفه": BOTH,
}


def normalize_command(text: str) -> str:
    value = str(text or "").strip()
    value = value.replace("\u200c", "").replace("\u0640", "")
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.split())


def parse_command(text: str) -> str | None:
    """Return SELF, BOTH, or None for an exact command match only."""
    return _COMMANDS.get(normalize_command(text))


def chat_kind(entity=None, chat_id: int | None = None) -> str:
    """Classify a chat as 'channel' (supergroup/broadcast), 'basic'
    group, or 'private'. Only private and basic chats support
    delete-only-for-me."""
    name = type(entity).__name__ if entity is not None else ""
    if name == "Channel":
        return "channel"
    if name == "Chat":
        return "basic"
    if name in {"User", "InputPeerUser", "InputUser"}:
        return "private"
    if name in {"InputPeerChannel", "InputChannel", "PeerChannel"}:
        return "channel"
    if name in {"InputPeerChat", "PeerChat"}:
        return "basic"
    # Fall back to the marked chat id: -100xxxxxxxxxx is a
    # supergroup/channel, a small negative id is a basic group,
    # a positive id is a private chat.
    try:
        marked = int(chat_id or 0)
    except (TypeError, ValueError):
        marked = 0
    if marked <= -1000000000000:
        return "channel"
    if marked < 0:
        return "basic"
    return "private"


async def _delete(client, entity, message_id: int, revoke: bool) -> bool:
    try:
        await client.delete_messages(entity, [int(message_id)],
                                     revoke=revoke)
        return True
    except Exception:
        return False


async def execute(client, *, command_entity, command_id: int,
                  target_entity, target_id: int, mode: str,
                  target_chat_id: int | None = None) -> dict:
    """Delete the command message and, per mode, the replied message.

    The command goes first so it never lingers; the target follows
    with revoke=False for «حذف» (private/basic only) and revoke=True
    for «حذف دوطرفه». Failures are silent by design.
    """
    result = {"command_deleted": False, "target_deleted": False,
              "target_skipped": False}
    if command_id:
        result["command_deleted"] = await _delete(
            client, command_entity, command_id, revoke=True)
        if not result["command_deleted"]:
            # At least remove it from the owner's own view.
            result["command_deleted"] = await _delete(
                client, command_entity, command_id, revoke=False)
    if not target_id:
        return result
    if mode == SELF and chat_kind(target_entity, target_chat_id) == "channel":
        # No delete-only-for-me in supergroups/channels; touching the
        # target would delete it for everyone, which «حذف» forbids.
        result["target_skipped"] = True
        return result
    result["target_deleted"] = await _delete(
        client, target_entity, target_id, revoke=(mode == BOTH))
    return result

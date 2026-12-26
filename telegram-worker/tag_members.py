"""Tag-all / tag-admins commands for the self account.

The owner writes in a group:

- «تگ همه»            mention every member.
- «تگ مدیران»         mention only the group admins (creator included).
- Either may carry a text: «تگ همه سلام بچه‌ها» puts the text on the
  first tag message. Replying to a message with the command makes the
  tag messages replies to that message.
- «توقف تگ»           stop a tag run that is still sending.

Mentions go out in small batches with a pause between messages so a
large group does not flood the account into a restriction, and a
FloodWait from Telegram is honoured instead of retried blindly.
Username holders are mentioned as exactly @username; members without
a username are mentioned by their real account name linked to their
profile. Bots, deleted accounts and the owner are never tagged.
Nothing here logs message content or member names.
"""

from __future__ import annotations

import asyncio
import html
import re

ALL = "all"
ADMINS = "admins"
STOP = "stop"

# 20 mentions per message keeps every batch well inside Telegram's
# entity limits and readable; the pause keeps big groups safe.
BATCH_SIZE = 20
BATCH_DELAY_SECONDS = 1.2
MAX_MEMBERS = 10000
MAX_TEXT_LENGTH = 1000

_COMMANDS = (
    ("تگ همه اعضا", ALL),
    ("تگ همه", ALL),
    ("تگ مدیران گروه", ADMINS),
    ("تگ مدیران", ADMINS),
    ("تگ مدیرها", ADMINS),
    ("تگ ادمین ها", ADMINS),
    ("تگ ادمین‌ها", ADMINS),
)
_STOP_COMMANDS = {"توقف تگ", "لغو تگ"}


def _normalize(text: str) -> str:
    value = str(text or "")
    value = value.replace("ي", "ی").replace("ك", "ک").replace("\u0640", "")
    return value


def parse_command(text: str):
    """Return (mode, custom_text) or None.

    The command must start the message; «تگ همه» inside a sentence is
    normal conversation and stays untouched. The custom text keeps the
    owner's original wording and line breaks.
    """
    raw = _normalize(text).strip()
    if not raw:
        return None
    flat = " ".join(raw.replace("\u200c", " ").split())
    if flat in _STOP_COMMANDS:
        return (STOP, "")
    for phrase, mode in _COMMANDS:
        phrase_flat = " ".join(phrase.replace("\u200c", " ").split())
        if flat == phrase_flat:
            return (mode, "")
        if flat.startswith(phrase_flat) and \
                flat[len(phrase_flat):len(phrase_flat) + 1] in \
                (" ", ":", "：", "-", "–", "—"):
            # Recover the custom text from the original message: drop
            # the command words, keep everything after them as typed.
            words = phrase_flat.split()
            pattern = r"^\s*" + r"[\s\u200c]+".join(
                re.escape(word) for word in words) + r"[\s\u200c:：\-–—]*"
            custom = re.sub(pattern, "", raw, count=1).strip()
            return (mode, custom[:MAX_TEXT_LENGTH])
    return None


def is_group_entity(entity) -> bool:
    """True for basic groups and supergroups, False for private chats
    and broadcast channels (tagging members makes no sense there)."""
    name = type(entity).__name__
    if name == "Chat":
        return True
    if name == "Channel":
        return bool(getattr(entity, "megagroup", False))
    return False


def _is_admin_participant(user) -> bool:
    participant = getattr(user, "participant", None)
    name = type(participant).__name__ if participant is not None else ""
    return name in {
        "ChannelParticipantAdmin", "ChannelParticipantCreator",
        "ChatParticipantAdmin", "ChatParticipantCreator",
    }


def select_members(users, *, mode: str, owner_id: int) -> list:
    """Filter a participant list down to who actually gets tagged.

    Admins come first in a tag-all so they are reached even if the
    run is stopped early. When the participant objects carry admin
    info (basic groups, or a full list), tag-admins filters locally;
    a list fetched with the admins filter simply passes through.
    """
    seen = set()
    admins, members = [], []
    for user in users or []:
        uid = int(getattr(user, "id", 0) or 0)
        if not uid or uid in seen or uid == int(owner_id or 0):
            continue
        if getattr(user, "bot", False) or getattr(user, "deleted", False):
            continue
        seen.add(uid)
        if _is_admin_participant(user):
            admins.append(user)
        else:
            members.append(user)
    if mode == ADMINS:
        # A pre-filtered admins list has no local admin markers on
        # some Telethon versions; if nobody is marked, trust the list.
        chosen = admins if admins else members
    else:
        chosen = admins + members
    return chosen[:MAX_MEMBERS]


def mention(user) -> str:
    username = str(getattr(user, "username", "") or "").strip().lstrip("@")
    if username:
        return "@" + html.escape(username)
    name = " ".join(part for part in (
        str(getattr(user, "first_name", "") or "").strip(),
        str(getattr(user, "last_name", "") or "").strip(),
    ) if part) or "عضو"
    if len(name) > 32:
        name = name[:32].rstrip() + "…"
    return (f'<a href="tg://user?id={int(user.id)}">'
            f'{html.escape(name)}</a>')


def build_batches(users, custom_text: str = "") -> list:
    """HTML message bodies, BATCH_SIZE mentions each. The custom text
    rides on the first message only."""
    mentions = [mention(user) for user in users]
    batches = []
    for start in range(0, len(mentions), BATCH_SIZE):
        body = " ".join(mentions[start:start + BATCH_SIZE])
        if start == 0 and custom_text:
            body = html.escape(custom_text) + "\n\n" + body
        batches.append(body)
    return batches


async def fetch_members(client, entity, mode: str) -> list:
    """Participant list for the mode. Supergroups use Telegram's own
    admins filter; basic groups return everyone and select_members
    filters by the participant role."""
    if mode == ADMINS and type(entity).__name__ == "Channel":
        try:
            from telethon.tl.types import ChannelParticipantsAdmins
            return list(await client.get_participants(
                entity, filter=ChannelParticipantsAdmins))
        except Exception:
            pass  # fall through to the full list and filter locally
    return list(await client.get_participants(entity))


async def execute(client, *, entity, mode: str, owner_id: int,
                  custom_text: str = "", reply_to_id: int = 0,
                  stop_event: asyncio.Event | None = None,
                  users: list | None = None,
                  sleep=asyncio.sleep) -> dict:
    """Send the tag messages. Returns counts; never raises for a
    single failed batch, and stops cleanly on «توقف تگ». Pass
    pre-selected `users` when the caller already fetched them."""
    if users is None:
        users = select_members(
            await fetch_members(client, entity, mode),
            mode=mode, owner_id=owner_id)
    result = {"members": len(users), "messages": 0, "tagged": 0,
              "stopped": False, "failed": 0}
    batches = build_batches(users, custom_text)
    for index, body in enumerate(batches):
        if stop_event is not None and stop_event.is_set():
            result["stopped"] = True
            break
        sent = False
        for _attempt in range(2):
            try:
                await client.send_message(
                    entity, body, parse_mode="html",
                    reply_to=int(reply_to_id) or None)
                sent = True
                break
            except Exception as exc:
                wait = int(getattr(exc, "seconds", 0) or 0)
                if wait and _attempt == 0:
                    # FloodWait: honour Telegram's own cooldown once.
                    await sleep(min(wait, 300) + 1)
                    continue
                break
        if sent:
            result["messages"] += 1
            result["tagged"] += min(
                BATCH_SIZE, len(users) - index * BATCH_SIZE)
        else:
            result["failed"] += 1
        if index + 1 < len(batches):
            await sleep(BATCH_DELAY_SECONDS)
    return result

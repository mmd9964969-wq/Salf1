"""Silent confirm command («تأیید»).

Replying «تأیید» to a message marks that exact item as confirmed:
the self copies it to Saved Messages through the existing copy path
(protected/rich media included), deletes the command message for
everyone, and sends nothing back into the chat. Without a reply the
word is ordinary conversation and is left untouched.
"""
from __future__ import annotations

COMMANDS = frozenset({"تأیید", "تایید", "تائید"})


def is_confirm_command(text: str) -> bool:
    return (text or "").strip() in COMMANDS

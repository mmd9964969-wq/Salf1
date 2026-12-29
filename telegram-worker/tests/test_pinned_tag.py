import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pinned_tag import (
    MIN_INTERVAL_SECONDS,
    default_pinned_tag_settings,
    estimated_duration_seconds,
    is_configured,
    is_online,
    link_matches_group,
    next_due_at,
    parse_interval_seconds,
    parse_pinned_link,
    parse_target_count,
    recent_active_sender_ids,
    render_pinned_tag,
    select_online_candidate,
)


class UserStatusOnline:
    def __init__(self, expires=None):
        self.expires = expires


class UserStatusRecently:
    pass


class UserStatusOffline:
    def __init__(self, was_online=None):
        self.was_online = was_online


def user(uid, status, **kw):
    base = {"id": uid, "username": "", "first_name": f"User{uid}",
            "last_name": "", "bot": False, "deleted": False,
            "status": status}
    base.update(kw)
    return SimpleNamespace(**base)


def test_interval_minimum_two_minutes():
    assert parse_interval_seconds("2") == 120
    assert parse_interval_seconds("2 دقیقه") == 120
    assert parse_interval_seconds("120 ثانیه") == 120
    assert parse_interval_seconds("۲") == 120
    assert parse_interval_seconds("2:30") == 150
    for bad in ("1", "90 ثانیه", "0", "abc", ""):
        try:
            parse_interval_seconds(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"interval {bad!r} must be rejected")


def test_target_count_default_and_bounds():
    assert default_pinned_tag_settings()["target_count"] == 50
    assert parse_target_count("50") == 50
    assert parse_target_count("۵۰") == 50
    for bad in ("0", "-1", "501", "x"):
        try:
            parse_target_count(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)


def test_no_default_text_and_unconfigured():
    settings = default_pinned_tag_settings()
    assert settings["tag_text"] == ""
    assert settings["link"] == ""
    assert not is_configured(settings)
    settings.update({"link": "https://t.me/group/1",
                     "target_message_id": 1, "tag_text": "سلام"})
    assert is_configured(settings)


def test_link_parsing_and_group_match():
    parsed = parse_pinned_link("https://t.me/MyGroup/123?single")
    assert parsed["message_id"] == 123
    assert link_matches_group(parsed, -100999, "mygroup")
    assert not link_matches_group(parsed, -100999, "othergroup")
    private = parse_pinned_link("https://t.me/c/1234567890/42")
    assert private["internal_chat_id"] == -1001234567890
    assert link_matches_group(private, -1001234567890, "")
    assert not link_matches_group(private, -100999, "")
    for bad in ("", "https://example.com/group/1", "https://t.me/group",
                "https://t.me/c/123", "سلام"):
        try:
            parse_pinned_link(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(bad)


def test_online_only_selection():
    now = datetime.now(timezone.utc)
    online = user(1, UserStatusOnline(now + timedelta(minutes=5)))
    assert is_online(online, now=now)
    assert not is_online(user(2, UserStatusRecently()), now=now)
    assert not is_online(user(3, UserStatusOffline(now)), now=now)
    assert not is_online(user(4, None), now=now)
    assert not is_online(
        user(5, UserStatusOnline(now - timedelta(minutes=1))), now=now)


def test_select_skips_offline_sleeping_bots_deleted_self_duplicates():
    now = datetime.now(timezone.utc)
    users = [
        user(10, UserStatusOnline()),                       # self
        user(11, UserStatusRecently()),                     # sleeping
        user(12, UserStatusOffline()),                      # offline
        user(13, None),                                     # hidden
        user(14, UserStatusOnline(), bot=True),
        user(15, UserStatusOnline(), deleted=True),
        user(16, UserStatusOnline()),                       # already tagged
        user(17, UserStatusOnline(), username="online_user"),
    ]
    chosen = select_online_candidate(
        users, owner_id=10, excluded_ids={16}, now=now)
    assert chosen is not None and chosen.id == 17
    # Nobody new online: wait, never fall back to offline members.
    assert select_online_candidate(
        users[:7], owner_id=10, excluded_ids={16}, now=now) is None


def test_recent_group_activity_counts_as_online_when_status_hidden():
    now = datetime.now(timezone.utc)
    def message(sender_id, minutes_ago):
        return SimpleNamespace(
            sender_id=sender_id,
            date=now - timedelta(minutes=minutes_ago))
    messages = [
        message(10, 0),       # owner
        message(-100123, 0),  # anonymous/channel sender
        message(31, 1),       # active now, status may be hidden
        message(31, 2),       # duplicate sender
        message(32, 4),       # already tagged
        message(33, 6),       # too old: not proven active now
        message(34, 3),
    ]
    assert recent_active_sender_ids(
        messages, owner_id=10, excluded_ids={32}, now=now) == [31, 34]
    assert recent_active_sender_ids(
        [message(35, 30)], owner_id=10, now=now) == []


def test_render_exact_text_and_mention():
    member = user(21, UserStatusOnline(), username="member_one")
    rendered = render_pinned_tag("پیام پین‌شده را ببینید.", member)
    assert rendered == "@member_one\nپیام پین‌شده را ببینید."
    rendered = render_pinned_tag("سلام {mention} ببین", member)
    assert rendered == "سلام @member_one ببین"
    no_username = user(22, UserStatusOnline(), first_name="علی",
                       last_name="رضایی")
    rendered = render_pinned_tag("ببین", no_username)
    assert 'href="tg://user?id=22"' in rendered
    assert "علی رضایی" in rendered
    assert "کاربر" not in rendered
    # Owner text is escaped, never interpreted as HTML.
    rendered = render_pinned_tag("<b>سلام</b>", member)
    assert "&lt;b&gt;" in rendered
    try:
        render_pinned_tag("", member)
    except ValueError:
        pass
    else:
        raise AssertionError("empty text must not render")


def test_no_burst_after_restart():
    now = datetime.now(timezone.utc)
    last = now - timedelta(seconds=30)
    due = next_due_at(last, 120, now=now)
    assert due == last + timedelta(seconds=120)
    assert next_due_at(None, 120, now=now) == now
    # Interval below the floor is clamped in scheduling too.
    due = next_due_at(last, 10, now=now)
    assert due == last + timedelta(seconds=MIN_INTERVAL_SECONDS)


def test_estimated_duration():
    assert estimated_duration_seconds(50, 120) == 49 * 120
    assert estimated_duration_seconds(1, 120) == 0


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print(name, "ok")
    print("pinned tag tests passed")

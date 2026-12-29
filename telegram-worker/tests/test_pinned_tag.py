import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pinned_tag import (
    MIN_INTERVAL_SECONDS,
    cancel_superseded_pending_tags,
    default_pinned_tag_settings,
    enqueue_pinned_tag,
    estimated_duration_seconds,
    init_pinned_tag_tables,
    is_configured,
    is_online,
    link_matches_group,
    next_due_at,
    parse_interval_seconds,
    parse_pinned_link,
    parse_target_count,
    pinned_tag_excluded_user_ids,
    pinned_tag_pending_counts,
    recent_active_sender_ids,
    recent_pinned_tag_delivery,
    render_pinned_tag,
    save_pinned_tag_settings,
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


class FakePool:
    """Small in-memory stand-in for the target-scoped delivery queries."""

    def __init__(self, deliveries=None, settings_target=100):
        self.deliveries = list(deliveries or [])
        self.settings_target = settings_target
        self.executed = []
        self.next_id = 1000

    async def execute(self, sql, *args):
        self.executed.append((sql, args))
        return "OK"

    async def fetch(self, sql, *args):
        self.executed.append((sql, args))
        if "select distinct user_id" in sql:
            customer, chat, target = args
            return [{"user_id": uid} for uid in sorted({
                d["user_id"] for d in self.deliveries
                if d["customer_id"] == customer and d["chat_id"] == chat
                and d["target_message_id"] == target
                and d["status"] in {"pending", "processing", "sent"}})]
        if "select source, count" in sql:
            customer, chat, target = args
            counts = {}
            for d in self.deliveries:
                if d["customer_id"] == customer and d["chat_id"] == chat \
                        and (target == 0
                             or d["target_message_id"] == target) \
                        and d["status"] in {"pending", "processing"}:
                    counts[d["source"]] = counts.get(d["source"], 0) + 1
            return [{"source": k, "n": v} for k, v in counts.items()]
        if "set status='cancelled'" in sql \
                and "target_message_id <> $3" in sql:
            customer, chat, current = args
            changed = []
            for d in self.deliveries:
                if d["customer_id"] == customer and d["chat_id"] == chat \
                        and d["target_message_id"] != current \
                        and d["status"] == "pending":
                    d["status"] = "cancelled"
                    d["last_error"] = "pinned_target_changed"
                    changed.append({"id": d["id"]})
            return changed
        raise AssertionError(sql)

    async def fetchval(self, sql, *args):
        self.executed.append((sql, args))
        if "select target_message_id from salf1_pinned_tag_settings" in sql:
            return self.settings_target
        if "insert into salf1_pinned_tag_deliveries" in sql:
            (customer, chat, uid, source, campaign_id, join_key,
             target, link, rendered) = args
            for d in self.deliveries:
                if join_key is not None and d.get("join_key") == join_key \
                        and d["customer_id"] == customer \
                        and d["chat_id"] == chat and d["user_id"] == uid \
                        and d["target_message_id"] == target:
                    return None
                if source == "campaign" and d["source"] == "campaign" \
                        and d["customer_id"] == customer \
                        and d["chat_id"] == chat and d["user_id"] == uid \
                        and d["target_message_id"] == target \
                        and d["status"] in {"pending", "processing", "sent"}:
                    return None
            self.next_id += 1
            self.deliveries.append({
                "id": self.next_id, "customer_id": customer,
                "chat_id": chat, "user_id": uid, "source": source,
                "campaign_id": campaign_id, "join_key": join_key,
                "target_message_id": target, "target_link": link,
                "status": "pending", "rendered_text": rendered})
            return self.next_id
        if "select true from salf1_pinned_tag_deliveries" in sql:
            customer, chat, uid = args[:3]
            target = args[-1]
            return any(
                d["customer_id"] == customer and d["chat_id"] == chat
                and d["user_id"] == uid
                and d["target_message_id"] == target
                and d["source"] == "new_joiner"
                and d["status"] in {"pending", "processing", "sent"}
                for d in self.deliveries) or None
        raise AssertionError(sql)


def delivery(uid, target, status="sent", source="campaign", join_key=None):
    return {"id": uid * 10 + target, "customer_id": 1, "chat_id": -100,
            "user_id": uid, "source": source, "campaign_id": 1,
            "join_key": join_key, "target_message_id": target,
            "target_link": f"https://t.me/group/{target}",
            "status": status, "rendered_text": "متن"}


def test_same_pin_renewal_excludes_prior_tagged_and_queued():
    pool = FakePool([
        delivery(21, 100, "sent"),
        delivery(22, 100, "pending"),
        delivery(23, 100, "cancelled"),
        delivery(24, 100, "sent", source="new_joiner"),
    ])
    excluded = asyncio.run(
        pinned_tag_excluded_user_ids(pool, 1, -100, 100))
    assert excluded == {21, 22, 24}
    now = datetime.now(timezone.utc)
    users = [user(21, UserStatusOnline()), user(22, UserStatusOnline()),
             user(23, UserStatusOnline())]
    chosen = select_online_candidate(
        users, owner_id=10, excluded_ids=excluded, now=now)
    assert chosen is not None and chosen.id == 23
    # The campaign unique scope also rejects a same-pin duplicate insert.
    assert not asyncio.run(enqueue_pinned_tag(
        pool, 1, -100, 21, "campaign", "متن", campaign_id=2,
        target_message_id=100, target_link="https://t.me/group/100"))


def test_new_pin_makes_prior_members_eligible_and_back_switch_excludes():
    pool = FakePool([
        delivery(21, 100, "sent"),
        delivery(22, 100, "pending"),
        delivery(21, 200, "sent"),
    ])
    assert asyncio.run(
        pinned_tag_excluded_user_ids(pool, 1, -100, 200)) == {21}
    assert asyncio.run(
        pinned_tag_excluded_user_ids(pool, 1, -100, 300)) == set()
    # Previously tagged on pin 100 can be queued for genuinely new pin 300.
    assert asyncio.run(enqueue_pinned_tag(
        pool, 1, -100, 21, "campaign", "متن", campaign_id=2,
        target_message_id=300, target_link="https://t.me/group/300"))
    # Switching back to pin 100 restores its old exclusion history.
    assert asyncio.run(
        pinned_tag_excluded_user_ids(pool, 1, -100, 100)) == {21, 22}


def test_pending_old_target_cancelled_sent_history_preserved():
    pool = FakePool([
        delivery(21, 100, "sent"),
        delivery(22, 100, "pending"),
        delivery(23, 100, "pending", source="new_joiner"),
        delivery(24, 200, "pending"),
    ])
    cancelled = asyncio.run(
        cancel_superseded_pending_tags(pool, 1, -100, 200))
    assert cancelled == 2
    by_user = {d["user_id"]: d for d in pool.deliveries}
    assert by_user[21]["status"] == "sent"
    assert by_user[22]["status"] == "cancelled"
    assert by_user[23]["status"] == "cancelled"
    assert by_user[24]["status"] == "pending"
    assert asyncio.run(pinned_tag_pending_counts(
        pool, 1, -100, 200)) == {"campaign": 1, "new_joiner": 0}


def test_save_new_link_cancels_old_pending_but_keeps_campaign_state():
    pool = FakePool([
        delivery(21, 100, "sent"),
        delivery(22, 100, "pending"),
    ], settings_target=100)
    settings = default_pinned_tag_settings()
    settings.update({
        "link": "https://t.me/group/200", "target_message_id": 200,
        "tag_text": "متن دقیق", "target_count": 50,
        "interval_seconds": 120, "campaign_status": "running",
        "tagged_count": 17, "new_joiner_enabled": True})
    saved = asyncio.run(save_pinned_tag_settings(
        pool, 1, -100, "گروه", settings))
    assert saved["target_message_id"] == 200
    assert saved["tagged_count"] == 17
    assert saved["campaign_status"] == "running"
    assert saved["superseded_pending_count"] == 1
    assert pool.deliveries[0]["status"] == "sent"
    assert pool.deliveries[1]["status"] == "cancelled"


def test_migration_backfills_existing_deliveries_to_current_target():
    pool = FakePool()
    asyncio.run(init_pinned_tag_tables(pool))
    sql = "\n".join(item[0] for item in pool.executed)
    assert "add column if not exists target_message_id" in sql
    assert "set target_message_id = s.target_message_id" in sql
    assert "d.target_message_id = 0" in sql
    assert "idx_salf1_pinned_tag_join_once_target" in sql
    assert "idx_salf1_pinned_tag_campaign_once_target" in sql
    # Backfill must run before target-scoped unique indexes are created.
    assert sql.index("set target_message_id = s.target_message_id") < \
        sql.index("idx_salf1_pinned_tag_campaign_once_target")


def test_new_joiner_dedupe_is_per_join_and_current_pin():
    pool = FakePool([
        delivery(21, 100, "sent", source="new_joiner", join_key="900"),
    ])
    assert asyncio.run(recent_pinned_tag_delivery(
        pool, 1, -100, 21, target_message_id=100))
    assert not asyncio.run(recent_pinned_tag_delivery(
        pool, 1, -100, 21, target_message_id=200))
    # Same join can be queued once for the new current pin, not twice.
    assert asyncio.run(enqueue_pinned_tag(
        pool, 1, -100, 21, "new_joiner", "متن", join_key="900",
        target_message_id=200, target_link="https://t.me/group/200"))
    assert not asyncio.run(enqueue_pinned_tag(
        pool, 1, -100, 21, "new_joiner", "متن", join_key="900",
        target_message_id=200, target_link="https://t.me/group/200"))


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print(name, "ok")
    print("pinned tag tests passed")

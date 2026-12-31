"""Persistent multi-destination, muted Telegram group-call presence for SALF1.

Each (Telegram account, destination chat) is an independent presence target.
One PyTgCalls engine is shared by the account and can manage multiple chat IDs;
each target has its own durable state, retry schedule, lock and statistics.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any


def format_duration(seconds: int) -> str:
    value = max(0, int(seconds or 0))
    days, value = divmod(value, 86400)
    hours, value = divmod(value, 3600)
    minutes, value = divmod(value, 60)
    parts = []
    if days:
        parts.append(f"{days} روز")
    if hours:
        parts.append(f"{hours} ساعت")
    if minutes:
        parts.append(f"{minutes} دقیقه")
    if value and not days and not hours:
        parts.append(f"{value} ثانیه")
    if not parts:
        parts.append("کمتر از یک دقیقه")
    return " و ".join(parts).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


class CallPresenceController:
    POLL_SECONDS = 4.0
    NO_CALL_RETRY_SECONDS = 3.0
    MAX_BACKOFF_SECONDS = 60.0
    MAX_CONCURRENT_TARGETS = 6

    STATUS_LABELS = {
        "unconfigured": "مقصدی انتخاب نشده",
        "selected": "مقصد انتخاب شده؛ آماده شروع",
        "starting": "در حال راه‌اندازی",
        "waiting": "در انتظار شروع تماس صوتی",
        "joining": "در حال ورود به تماس صوتی",
        "in_call": "داخل تماس صوتی و میکروفون خاموش",
        "reconnecting": "در حال بازیابی اتصال",
        "self_disabled": "سلف خاموش است",
        "access_lost": "دسترسی حساب به مقصد وجود ندارد",
        "rate_limited": "محدودیت موقت تلگرام",
        "error": "خطای موقت در اتصال به تماس صوتی",
        "stopped": "فعالیت متوقف است",
    }
    ACCESS_ERROR_NAMES = {
        "ChannelPrivateError", "ChatForbiddenError", "UserBannedInChannelError",
        "UserNotParticipantError", "ChatAdminRequiredError", "GroupcallForbiddenError",
    }

    def __init__(self, pool: Any, clients: dict[str, Any]):
        self.pool = pool
        self.clients = clients
        self.engines: dict[str, Any] = {}
        self.engine_clients: dict[str, Any] = {}
        self.joined: set[tuple[str, int]] = set()
        self.reconnect_pending: set[tuple[str, int]] = set()
        self.locks: dict[tuple[str, int], asyncio.Lock] = {}
        self.retry_at: dict[tuple[str, int], float] = {}
        self.backoff_attempts: dict[tuple[str, int], int] = {}
        self.last_written: dict[tuple[str, int], tuple[str, str | None]] = {}
        self._semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_TARGETS)

    @classmethod
    def status_label(cls, status: str | None) -> str:
        return cls.STATUS_LABELS.get(str(status or "unconfigured"), "در حال بررسی")

    @staticmethod
    def next_backoff(attempt: int) -> float:
        return min(2.0 ** (max(0, min(int(attempt), 6)) + 1), 60.0)

    @staticmethod
    def _key(user_id: int, chat_id: int) -> tuple[str, int]:
        return str(int(user_id)), int(chat_id)

    async def init_schema(self) -> None:
        if self.pool is None:
            raise RuntimeError("DATABASE_URL در دسترس نیست.")
        await self.pool.execute("""
            CREATE TABLE IF NOT EXISTS salf1_call_presence_targets (
                telegram_user_id BIGINT NOT NULL,
                chat_id BIGINT NOT NULL,
                chat_title TEXT NOT NULL DEFAULT '',
                enabled BOOLEAN NOT NULL DEFAULT FALSE,
                status TEXT NOT NULL DEFAULT 'selected',
                last_error TEXT,
                total_seconds BIGINT NOT NULL DEFAULT 0,
                call_started_at TIMESTAMPTZ,
                last_seen_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (telegram_user_id, chat_id)
            )
        """)
        # Migrate the former single-target row without deleting its history.
        await self.pool.execute("""
            INSERT INTO salf1_call_presence_targets
                (telegram_user_id, chat_id, chat_title, enabled, status, last_error,
                 total_seconds, call_started_at, last_seen_at, created_at, updated_at)
            SELECT telegram_user_id, chat_id, chat_title, enabled, status, last_error,
                   total_seconds, call_started_at, last_seen_at, created_at, updated_at
            FROM salf1_call_presence
            WHERE chat_id IS NOT NULL
            ON CONFLICT (telegram_user_id, chat_id) DO NOTHING
        """)
        await self.pool.execute("""
            INSERT INTO salf1_call_presence_stats
                (telegram_user_id, chat_id, total_seconds, call_started_at, last_seen_at, updated_at)
            SELECT telegram_user_id, chat_id, total_seconds, call_started_at, last_seen_at, updated_at
            FROM salf1_call_presence_targets
            ON CONFLICT (telegram_user_id, chat_id) DO NOTHING
        """)
        # Restart recovery: count only up to the last confirmed heartbeat.
        await self.pool.execute("""
            UPDATE salf1_call_presence_targets
            SET total_seconds = total_seconds + CASE WHEN call_started_at IS NOT NULL
                THEN GREATEST(0, EXTRACT(EPOCH FROM
                    (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                ELSE 0 END,
                call_started_at=NULL, last_seen_at=NULL,
                status=CASE WHEN enabled THEN 'reconnecting' ELSE 'stopped' END,
                last_error=CASE WHEN enabled THEN 'runtime_restarted' ELSE last_error END,
                updated_at=now()
            WHERE call_started_at IS NOT NULL
        """)
        await self.pool.execute("""
            UPDATE salf1_call_presence_stats s
            SET total_seconds = s.total_seconds + CASE WHEN s.call_started_at IS NOT NULL
                THEN GREATEST(0, EXTRACT(EPOCH FROM
                    (COALESCE(s.last_seen_at, s.call_started_at) - s.call_started_at))::BIGINT)
                ELSE 0 END,
                call_started_at=NULL, last_seen_at=NULL, updated_at=now()
            WHERE s.call_started_at IS NOT NULL
        """)

    async def get_records(self, user_id: int) -> list[dict[str, Any]]:
        rows = await self.pool.fetch("""
            SELECT telegram_user_id, chat_id, chat_title, enabled, status, last_error,
                   total_seconds, call_started_at, last_seen_at, updated_at
            FROM salf1_call_presence_targets
            WHERE telegram_user_id=$1
            ORDER BY enabled DESC, created_at ASC
        """, int(user_id))
        return [dict(row) for row in rows]

    async def get_record(self, user_id: int, chat_id: int | None = None) -> dict[str, Any] | None:
        if chat_id is not None:
            row = await self.pool.fetchrow("""
                SELECT telegram_user_id, chat_id, chat_title, enabled, status, last_error,
                       total_seconds, call_started_at, updated_at
                FROM salf1_call_presence_targets
                WHERE telegram_user_id=$1 AND chat_id=$2
            """, int(user_id), int(chat_id))
        else:
            row = await self.pool.fetchrow("""
                SELECT telegram_user_id, chat_id, chat_title, enabled, status, last_error,
                       total_seconds, call_started_at, updated_at
                FROM salf1_call_presence_targets
                WHERE telegram_user_id=$1
                ORDER BY enabled DESC, created_at ASC LIMIT 1
            """, int(user_id))
        return dict(row) if row else None

    async def get_stats(self, user_id: int, chat_id: int) -> dict[str, Any]:
        row = await self.pool.fetchrow("""
            SELECT total_seconds,
                   CASE WHEN call_started_at IS NOT NULL
                     THEN GREATEST(0, EXTRACT(EPOCH FROM
                       (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                     ELSE 0 END AS current_seconds,
                   call_started_at
            FROM salf1_call_presence_stats
            WHERE telegram_user_id=$1 AND chat_id=$2
        """, int(user_id), int(chat_id))
        if row is None:
            return {"total_seconds": 0, "current_seconds": 0, "call_started_at": None}
        return {"total_seconds": int(row["total_seconds"] or 0),
                "current_seconds": int(row["current_seconds"] or 0),
                "call_started_at": row["call_started_at"]}

    async def set_target(self, user_id: int, chat_id: int, title: str) -> None:
        # Adding a destination never edits or disconnects an existing destination.
        existing = await self.pool.fetchrow("""
            SELECT BOOL_OR(enabled) AS any_enabled
            FROM salf1_call_presence_targets WHERE telegram_user_id=$1
        """, int(user_id))
        auto_enable = bool(existing and existing["any_enabled"])
        await self.pool.execute("""
            INSERT INTO salf1_call_presence_targets
                (telegram_user_id, chat_id, chat_title, enabled, status)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (telegram_user_id, chat_id) DO UPDATE SET
                chat_title=EXCLUDED.chat_title, updated_at=now()
        """, int(user_id), int(chat_id), str(title).strip()[:100],
             auto_enable, "starting" if auto_enable else "selected")
        await self.pool.execute("""
            INSERT INTO salf1_call_presence_stats (telegram_user_id, chat_id)
            VALUES ($1, $2) ON CONFLICT (telegram_user_id, chat_id) DO NOTHING
        """, int(user_id), int(chat_id))
        key = self._key(user_id, chat_id)
        self.retry_at.pop(key, None)
        self.backoff_attempts.pop(key, None)

    async def activate(self, user_id: int, chat_id: int | None = None) -> None:
        account = await self.pool.fetchrow("""
            SELECT account_connected, salf_enabled FROM salf1_bot_users
            WHERE telegram_user_id=$1
        """, int(user_id))
        if not account or not bool(account["account_connected"]):
            raise RuntimeError("ابتدا حساب تلگرام را متصل کنید.")
        if not bool(account["salf_enabled"]):
            raise RuntimeError("برای شروع فعالیت، ابتدا سرویس سلف را روشن کنید.")
        if chat_id is None:
            result = await self.pool.execute("""
                UPDATE salf1_call_presence_targets
                SET enabled=TRUE, status='starting', last_error=NULL, updated_at=now()
                WHERE telegram_user_id=$1
            """, int(user_id))
        else:
            result = await self.pool.execute("""
                UPDATE salf1_call_presence_targets
                SET enabled=TRUE, status='starting', last_error=NULL, updated_at=now()
                WHERE telegram_user_id=$1 AND chat_id=$2
            """, int(user_id), int(chat_id))
        if str(result).endswith(" 0"):
            raise RuntimeError("ابتدا مقصد موردنظر را انتخاب کنید.")

    async def deactivate(self, user_id: int, chat_id: int | None = None) -> None:
        rows = await self.get_records(user_id)
        targets = [r for r in rows if chat_id is None or int(r["chat_id"]) == int(chat_id)]
        for row in targets:
            cid = int(row["chat_id"])
            key = self._key(user_id, cid)
            lock = self.locks.setdefault(key, asyncio.Lock())
            async with lock:
                await self._finalize_stats(user_id, cid)
                engine = self.engines.get(str(user_id))
                if engine is not None and key in self.joined:
                    try:
                        await engine.leave_call(cid)
                    except Exception:
                        await self._leave_stale_local_call(engine, cid)
                self.joined.discard(key)
                self.reconnect_pending.discard(key)
                self.retry_at.pop(key, None)
                self.backoff_attempts.pop(key, None)
                await self.pool.execute("""
                    UPDATE salf1_call_presence_targets
                    SET enabled=FALSE, status='stopped', last_error=NULL, updated_at=now()
                    WHERE telegram_user_id=$1 AND chat_id=$2
                """, int(user_id), cid)
                self.last_written[key] = ("stopped", None)

    async def _finalize_stats(self, user_id: int, chat_id: int) -> None:
        await self.pool.execute("""
            UPDATE salf1_call_presence_stats
            SET total_seconds=total_seconds + CASE WHEN call_started_at IS NOT NULL
                THEN GREATEST(0, EXTRACT(EPOCH FROM
                    (COALESCE(last_seen_at, call_started_at)-call_started_at))::BIGINT)
                ELSE 0 END,
                call_started_at=NULL, last_seen_at=NULL, updated_at=now()
            WHERE telegram_user_id=$1 AND chat_id=$2
        """, int(user_id), int(chat_id))

    async def _write_state(self, user_id: int, chat_id: int, status: str,
                           error: str | None = None) -> None:
        key = self._key(user_id, chat_id)
        normalized = str(error)[:180] if error else None
        value = (status, normalized)
        if self.last_written.get(key) == value:
            return
        await self.pool.execute("""
            UPDATE salf1_call_presence_stats
            SET total_seconds=total_seconds + CASE
                    WHEN call_started_at IS NOT NULL AND $3 <> 'in_call'
                    THEN GREATEST(0, EXTRACT(EPOCH FROM
                        (COALESCE(last_seen_at, call_started_at)-call_started_at))::BIGINT)
                    ELSE 0 END,
                call_started_at=CASE WHEN $3='in_call' THEN COALESCE(call_started_at, now()) ELSE NULL END,
                last_seen_at=CASE WHEN $3='in_call' THEN now() ELSE NULL END,
                updated_at=now()
            WHERE telegram_user_id=$1 AND chat_id=$2
        """, int(user_id), int(chat_id), status)
        await self.pool.execute("""
            UPDATE salf1_call_presence_targets
            SET status=$3, last_error=$4, updated_at=now()
            WHERE telegram_user_id=$1 AND chat_id=$2
        """, int(user_id), int(chat_id), status, normalized)
        self.last_written[key] = value

    async def _touch_presence(self, user_id: int, chat_id: int) -> None:
        await self.pool.execute("""
            UPDATE salf1_call_presence_stats SET last_seen_at=now(), updated_at=now()
            WHERE telegram_user_id=$1 AND chat_id=$2 AND call_started_at IS NOT NULL
        """, int(user_id), int(chat_id))
        await self.pool.execute("""
            UPDATE salf1_call_presence_targets SET last_seen_at=now(), updated_at=now()
            WHERE telegram_user_id=$1 AND chat_id=$2 AND call_started_at IS NOT NULL
        """, int(user_id), int(chat_id))

    async def _engine_for(self, user_id: int, client: Any) -> Any:
        key = str(user_id)
        engine = self.engines.get(key)
        if engine is not None and self.engine_clients.get(key) is client:
            return engine
        from pytgcalls import PyTgCalls
        engine = PyTgCalls(client, workers=2)

        async def on_update(_engine: Any, update: Any) -> None:
            await self._on_update(user_id, update)
        engine.on_update()(on_update)
        await engine.start()
        self.engines[key] = engine
        self.engine_clients[key] = client
        return engine

    async def _on_update(self, user_id: int, update: Any) -> None:
        if update.__class__.__name__ != "ChatUpdate":
            return
        chat_id = int(getattr(update, "chat_id", 0))
        key = self._key(user_id, chat_id)
        row = await self.get_record(user_id, chat_id)
        if not row or not row.get("enabled"):
            return
        try:
            from pytgcalls.types import ChatUpdate
            status = update.status
            if status & ChatUpdate.Status.CLOSED_VOICE_CHAT:
                self.joined.discard(key)
                self.retry_at[key] = time.monotonic() + 1.0
                await self._write_state(user_id, chat_id, "waiting")
            elif status & (ChatUpdate.Status.KICKED | ChatUpdate.Status.LEFT_GROUP):
                self.joined.discard(key)
                await self._finalize_stats(user_id, chat_id)
                await self.pool.execute("""
                    UPDATE salf1_call_presence_targets
                    SET enabled=FALSE, status='access_lost',
                        last_error='group_access_lost', updated_at=now()
                    WHERE telegram_user_id=$1 AND chat_id=$2
                """, int(user_id), chat_id)
                self.last_written[key] = ("access_lost", "group_access_lost")
        except Exception as exc:
            print(f"Call presence update handler failed for {user_id}/{chat_id}: {type(exc).__name__}")

    async def _leave_stale_local_call(self, engine: Any, chat_id: int) -> None:
        try:
            await engine.leave_call(chat_id)
            return
        except Exception:
            pass
        try:
            await engine._binding.stop(chat_id)
        except Exception:
            pass
        try:
            engine._clear_cache(chat_id)
        except Exception:
            pass

    async def _tick(self, row: Any) -> None:
        user_id, chat_id = int(row["telegram_user_id"]), int(row["chat_id"])
        account_key = str(user_id)
        key = self._key(user_id, chat_id)
        if not bool(row["enabled"]):
            return
        async with self._semaphore:
            lock = self.locks.setdefault(key, asyncio.Lock())
            async with lock:
                current = await self.pool.fetchrow("""
                    SELECT t.enabled, bu.account_connected, bu.salf_enabled
                    FROM salf1_call_presence_targets t
                    LEFT JOIN salf1_bot_users bu ON bu.telegram_user_id=t.telegram_user_id
                    WHERE t.telegram_user_id=$1 AND t.chat_id=$2
                """, user_id, chat_id)
                if current is None or not bool(current["enabled"]):
                    return
                client = self.clients.get(account_key)
                if client is None or not client.is_connected() or not bool(current["account_connected"]):
                    self.joined.discard(key)
                    self.reconnect_pending.add(key)
                    await self._write_state(user_id, chat_id, "reconnecting")
                    return
                if not bool(current["salf_enabled"]):
                    engine = self.engines.get(account_key)
                    if engine is not None and key in self.joined:
                        await self._leave_stale_local_call(engine, chat_id)
                    self.joined.discard(key)
                    await self._write_state(user_id, chat_id, "self_disabled")
                    return
                if time.monotonic() < self.retry_at.get(key, 0.0):
                    return
                try:
                    engine = await self._engine_for(user_id, client)
                except Exception as exc:
                    attempt = self.backoff_attempts.get(key, 0) + 1
                    self.backoff_attempts[key] = attempt
                    self.retry_at[key] = time.monotonic() + self.next_backoff(attempt - 1)
                    await self._write_state(user_id, chat_id, "error", type(exc).__name__)
                    return
                if key in self.joined:
                    try:
                        active_calls = await engine._binding.calls()
                    except Exception:
                        active_calls = []
                    if chat_id in active_calls:
                        await self._touch_presence(user_id, chat_id)
                        return
                    self.joined.discard(key)
                    self.reconnect_pending.add(key)
                    await self._write_state(user_id, chat_id, "reconnecting")
                if key in self.reconnect_pending:
                    await self._leave_stale_local_call(engine, chat_id)
                    self.reconnect_pending.discard(key)
                await self._write_state(user_id, chat_id, "joining")
                try:
                    from pytgcalls.types import GroupCallConfig
                    await engine.play(chat_id, None, GroupCallConfig(auto_start=False))
                    await engine.mute(chat_id)
                    self.joined.add(key)
                    self.retry_at.pop(key, None)
                    self.backoff_attempts.pop(key, None)
                    await self._write_state(user_id, chat_id, "in_call")
                except Exception as exc:
                    name = type(exc).__name__
                    if name in {"NoActiveGroupCall", "GroupcallInvalidError"}:
                        self.joined.discard(key)
                        self.retry_at[key] = time.monotonic() + self.NO_CALL_RETRY_SECONDS
                        await self._write_state(user_id, chat_id, "waiting")
                    elif name == "FloodWaitError":
                        wait = max(1, int(getattr(exc, "seconds", 30)))
                        self.retry_at[key] = time.monotonic() + wait
                        await self._write_state(user_id, chat_id, "rate_limited", f"flood_wait:{wait}")
                    elif name in self.ACCESS_ERROR_NAMES:
                        self.joined.discard(key)
                        await self._finalize_stats(user_id, chat_id)
                        await self.pool.execute("""
                            UPDATE salf1_call_presence_targets
                            SET enabled=FALSE, status='access_lost', last_error=$3, updated_at=now()
                            WHERE telegram_user_id=$1 AND chat_id=$2
                        """, user_id, chat_id, name)
                        self.last_written[key] = ("access_lost", name)
                    else:
                        attempt = self.backoff_attempts.get(key, 0) + 1
                        self.backoff_attempts[key] = attempt
                        self.retry_at[key] = time.monotonic() + self.next_backoff(attempt - 1)
                        await self._write_state(user_id, chat_id, "error", name)
                        print(f"Call presence join failed for {user_id}/{chat_id}: {name}: {exc}")

    async def try_now(self, user_id: int) -> None:
        rows = await self.pool.fetch("""
            SELECT telegram_user_id, chat_id, enabled
            FROM salf1_call_presence_targets
            WHERE telegram_user_id=$1 AND enabled=TRUE
        """, int(user_id))
        if rows:
            await asyncio.gather(*(self._tick(row) for row in rows), return_exceptions=True)

    async def run_forever(self) -> None:
        while True:
            try:
                rows = await self.pool.fetch("""
                    SELECT telegram_user_id, chat_id, enabled
                    FROM salf1_call_presence_targets WHERE enabled=TRUE
                """)
                if rows:
                    await asyncio.gather(*(self._tick(row) for row in rows), return_exceptions=True)
            except Exception as exc:
                print(f"Call presence supervisor error: {type(exc).__name__}: {exc}")
            await asyncio.sleep(self.POLL_SECONDS)

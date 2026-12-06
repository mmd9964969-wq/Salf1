"""Persistent, muted Telegram group-call presence for SALF1.

The controller reuses the already-authenticated Telethon client. It never
creates a Telegram session and never starts a voice chat: PyTgCalls is always
invoked with GroupCallConfig(auto_start=False).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any


def format_duration(seconds: int) -> str:
    """Format accumulated call presence as a readable Persian duration."""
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
    MAX_CONCURRENT_USERS = 3

    STATUS_LABELS = {
        "unconfigured": "گروهی انتخاب نشده است",
        "selected": "گروه انتخاب شده؛ آماده شروع",
        "starting": "در حال راه‌اندازی",
        "waiting": "در انتظار شروع کال",
        "joining": "در حال ورود به کال",
        "in_call": "داخل کال؛ میکروفون خاموش",
        "reconnecting": "در حال بازیابی اتصال",
        "self_disabled": "سلف خاموش است",
        "access_lost": "دسترسی اکانت به گروه وجود ندارد",
        "rate_limited": "محدودیت موقت تلگرام؛ تلاش بعدی زمان‌بندی شد",
        "error": "خطای موقت در اتصال به کال",
        "stopped": "فعالیت متوقف است",
    }

    ACCESS_ERROR_NAMES = {
        "ChannelPrivateError",
        "ChatForbiddenError",
        "UserBannedInChannelError",
        "UserNotParticipantError",
        "ChatAdminRequiredError",
        "GroupcallForbiddenError",
    }

    def __init__(self, pool: Any, clients: dict[str, Any]):
        self.pool = pool
        self.clients = clients
        self.engines: dict[str, Any] = {}
        self.engine_clients: dict[str, Any] = {}
        self.joined: dict[str, int] = {}
        self.reconnect_pending: set[str] = set()
        self.locks: dict[str, asyncio.Lock] = {}
        self.retry_at: dict[str, float] = {}
        self.backoff_attempts: dict[str, int] = {}
        self.last_written: dict[str, tuple[str, str | None]] = {}
        self._semaphore = asyncio.Semaphore(self.MAX_CONCURRENT_USERS)

    @classmethod
    def status_label(cls, status: str | None) -> str:
        return cls.STATUS_LABELS.get(str(status or "unconfigured"), "در حال بررسی")

    @staticmethod
    def next_backoff(attempt: int) -> float:
        safe_attempt = max(0, min(int(attempt), 6))
        return min(2.0 ** (safe_attempt + 1), CallPresenceController.MAX_BACKOFF_SECONDS)

    async def init_schema(self) -> None:
        if self.pool is None:
            raise RuntimeError("DATABASE_URL در دسترس نیست.")
        await self.pool.execute(
            """
            CREATE TABLE IF NOT EXISTS salf1_call_presence (
                telegram_user_id BIGINT PRIMARY KEY,
                chat_id BIGINT,
                chat_title TEXT NOT NULL DEFAULT '',
                enabled BOOLEAN NOT NULL DEFAULT FALSE,
                status TEXT NOT NULL DEFAULT 'unconfigured',
                last_error TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                total_seconds BIGINT NOT NULL DEFAULT 0,
                call_started_at TIMESTAMPTZ,
                last_seen_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        await self.pool.execute("ALTER TABLE salf1_call_presence ADD COLUMN IF NOT EXISTS total_seconds BIGINT NOT NULL DEFAULT 0")
        await self.pool.execute("ALTER TABLE salf1_call_presence ADD COLUMN IF NOT EXISTS call_started_at TIMESTAMPTZ")
        await self.pool.execute("ALTER TABLE salf1_call_presence ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")
        await self.pool.execute(
            """
            CREATE TABLE IF NOT EXISTS salf1_call_presence_stats (
                telegram_user_id BIGINT NOT NULL,
                chat_id BIGINT NOT NULL,
                total_seconds BIGINT NOT NULL DEFAULT 0,
                call_started_at TIMESTAMPTZ,
                last_seen_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
                PRIMARY KEY (telegram_user_id, chat_id)
            )
            """
        )
        await self.pool.execute(
            """
            INSERT INTO salf1_call_presence_stats
                (telegram_user_id, chat_id, total_seconds, call_started_at, updated_at)
            SELECT telegram_user_id, chat_id, total_seconds, call_started_at, updated_at
            FROM salf1_call_presence
            WHERE chat_id IS NOT NULL
            ON CONFLICT (telegram_user_id, chat_id) DO NOTHING
            """
        )
        await self.pool.execute("ALTER TABLE salf1_call_presence_stats ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ")
        # On restart, only credit time up to the last heartbeat that confirmed the call.
        await self.pool.execute(
            """
            UPDATE salf1_call_presence_stats
            SET total_seconds = total_seconds + CASE
                    WHEN call_started_at IS NOT NULL
                    THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                    ELSE 0 END,
                call_started_at=NULL,
                last_seen_at=NULL,
                updated_at=now()
            WHERE call_started_at IS NOT NULL
            """
        )
        await self.pool.execute(
            """
            UPDATE salf1_call_presence
            SET total_seconds = total_seconds + CASE
                    WHEN call_started_at IS NOT NULL
                    THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                    ELSE 0 END,
                call_started_at=NULL,
                last_seen_at=NULL,
                status=CASE WHEN enabled THEN 'reconnecting' ELSE 'stopped' END,
                last_error=CASE WHEN enabled THEN 'runtime_restarted' ELSE last_error END,
                updated_at=now()
            WHERE call_started_at IS NOT NULL
            """
        )

    async def get_record(self, user_id: int) -> dict[str, Any] | None:
        if self.pool is None:
            return None
        row = await self.pool.fetchrow(
            """
            SELECT telegram_user_id, chat_id, chat_title, enabled, status,
                   last_error, total_seconds, call_started_at, updated_at
            FROM salf1_call_presence
            WHERE telegram_user_id=$1
            """,
            int(user_id),
        )
        return dict(row) if row else None

    async def get_stats(self, user_id: int, chat_id: int) -> dict[str, Any]:
        row = await self.pool.fetchrow(
            """
            SELECT total_seconds,
                   CASE WHEN call_started_at IS NOT NULL
                        THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                        ELSE 0 END AS current_seconds,
                   call_started_at
            FROM salf1_call_presence_stats
            WHERE telegram_user_id=$1 AND chat_id=$2
            """,
            int(user_id),
            int(chat_id),
        )
        if row is None:
            return {"total_seconds": 0, "current_seconds": 0, "call_started_at": None}
        return {
            "total_seconds": int(row["total_seconds"] or 0),
            "current_seconds": int(row["current_seconds"] or 0),
            "call_started_at": row["call_started_at"],
        }

    async def set_target(self, user_id: int, chat_id: int, title: str) -> None:
        """Switch the configured destination without requiring manual deactivation."""
        key = str(user_id)
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            current = await self.get_record(user_id)
            old_chat_id = (
                int(current["chat_id"])
                if current and current.get("chat_id") is not None
                else None
            )
            was_enabled = bool(current and current.get("enabled"))

            if old_chat_id == int(chat_id):
                await self.pool.execute(
                    """
                    UPDATE salf1_call_presence
                    SET chat_title=$2, updated_at=now()
                    WHERE telegram_user_id=$1
                    """,
                    int(user_id),
                    str(title).strip()[:100],
                )
                return

            # Close and account for the old destination before changing the
            # configured chat. Per-user lock prevents the supervisor joining
            # the old and new destinations at the same time.
            engine = self.engines.get(key)
            if engine is not None and old_chat_id is not None:
                if self.joined.get(key) == old_chat_id:
                    try:
                        await engine.leave_call(old_chat_id)
                    except Exception as exc:
                        print(
                            f"Call presence destination switch leave for {key}: "
                            f"{type(exc).__name__}"
                        )
                        await self._leave_stale_local_call(engine, old_chat_id)

            if old_chat_id is not None:
                await self.pool.execute(
                    """
                    UPDATE salf1_call_presence_stats
                    SET total_seconds = total_seconds + CASE
                            WHEN call_started_at IS NOT NULL
                            THEN GREATEST(0, EXTRACT(EPOCH FROM
                                (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                            ELSE 0 END,
                        call_started_at=NULL,
                        last_seen_at=NULL,
                        updated_at=now()
                    WHERE telegram_user_id=$1 AND chat_id=$2
                    """,
                    int(user_id),
                    old_chat_id,
                )

            await self.pool.execute(
                """
                INSERT INTO salf1_call_presence
                    (telegram_user_id, chat_id, chat_title, enabled, status, last_error)
                VALUES ($1, $2, $3, FALSE, 'selected', NULL)
                ON CONFLICT (telegram_user_id) DO UPDATE SET
                    chat_id=EXCLUDED.chat_id,
                    chat_title=EXCLUDED.chat_title,
                    total_seconds=0,
                    call_started_at=NULL,
                    last_seen_at=NULL,
                    enabled=$4,
                    status=CASE WHEN $4 THEN 'starting' ELSE 'selected' END,
                    last_error=NULL,
                    updated_at=now()
                """,
                int(user_id),
                int(chat_id),
                str(title).strip()[:100],
                was_enabled,
            )
            await self.pool.execute(
                """
                INSERT INTO salf1_call_presence_stats (telegram_user_id, chat_id)
                VALUES ($1, $2)
                ON CONFLICT (telegram_user_id, chat_id) DO NOTHING
                """,
                int(user_id),
                int(chat_id),
            )

            self.joined.pop(key, None)
            self.reconnect_pending.discard(key)
            self.retry_at.pop(key, None)
            self.backoff_attempts.pop(key, None)
            self.last_written.pop(key, None)

    async def activate(self, user_id: int) -> None:
        row = await self.pool.fetchrow(
            """
            SELECT cp.chat_id, bu.account_connected, bu.salf_enabled
            FROM salf1_call_presence cp
            LEFT JOIN salf1_bot_users bu
              ON bu.telegram_user_id=cp.telegram_user_id
            WHERE cp.telegram_user_id=$1
            """,
            int(user_id),
        )
        if row is None or row["chat_id"] is None:
            raise RuntimeError("ابتدا گروه موردنظر را انتخاب کنید.")
        if not bool(row["account_connected"]):
            raise RuntimeError("ابتدا اکانت تلگرام را متصل کنید.")
        if not bool(row["salf_enabled"]):
            raise RuntimeError("برای شروع فعالیت، ابتدا سرویس سلف را روشن کنید.")
        await self.pool.execute(
            """
            UPDATE salf1_call_presence
            SET enabled=TRUE, status='starting', last_error=NULL, updated_at=now()
            WHERE telegram_user_id=$1
            """,
            int(user_id),
        )
        key = str(user_id)
        self.retry_at.pop(key, None)
        self.backoff_attempts.pop(key, None)

    async def deactivate(self, user_id: int) -> None:
        key = str(user_id)
        lock = self.locks.setdefault(key, asyncio.Lock())
        async with lock:
            row = await self.get_record(user_id)
            await self.pool.execute(
                """
                UPDATE salf1_call_presence_stats AS stats
                SET total_seconds = stats.total_seconds + CASE
                        WHEN stats.call_started_at IS NOT NULL
                        THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(stats.last_seen_at, stats.call_started_at) - stats.call_started_at))::BIGINT)
                        ELSE 0 END,
                    call_started_at=NULL,
                    last_seen_at=NULL,
                    updated_at=now()
                FROM salf1_call_presence AS presence
                WHERE presence.telegram_user_id=$1
                  AND stats.telegram_user_id=$1
                  AND stats.chat_id=presence.chat_id
                """,
                int(user_id),
            )
            await self.pool.execute(
                """
                UPDATE salf1_call_presence
                SET total_seconds = total_seconds + CASE
                        WHEN call_started_at IS NOT NULL
                        THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                        ELSE 0 END,
                    call_started_at=NULL,
                    last_seen_at=NULL,
                    enabled=FALSE, status='stopped', last_error=NULL, updated_at=now()
                WHERE telegram_user_id=$1
                """,
                int(user_id),
            )
            chat_id = int(row["chat_id"]) if row and row.get("chat_id") is not None else None
            engine = self.engines.get(key)
            if engine is not None and chat_id is not None:
                try:
                    await engine.leave_call(chat_id)
                except Exception as exc:
                    print(
                        f"Call presence leave fallback for {key}: "
                        f"{type(exc).__name__}"
                    )
                    await self._leave_stale_local_call(engine, chat_id)
            self.joined.pop(key, None)
            self.reconnect_pending.discard(key)
            self.retry_at.pop(key, None)
            self.backoff_attempts.pop(key, None)
            self.last_written[key] = ("stopped", None)

    async def _write_state(
        self,
        user_id: int,
        status: str,
        error: str | None = None,
    ) -> None:
        key = str(user_id)
        normalized_error = str(error)[:180] if error else None
        value = (status, normalized_error)
        if self.last_written.get(key) == value:
            return
        await self.pool.execute(
            """
            UPDATE salf1_call_presence_stats AS stats
            SET total_seconds = stats.total_seconds + CASE
                    WHEN stats.call_started_at IS NOT NULL AND $2 <> 'in_call'
                    THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(stats.last_seen_at, stats.call_started_at) - stats.call_started_at))::BIGINT)
                    ELSE 0 END,
                call_started_at = CASE
                    WHEN $2 = 'in_call' THEN COALESCE(stats.call_started_at, now())
                    ELSE NULL END,
                last_seen_at = CASE WHEN $2 = 'in_call' THEN now() ELSE NULL END,
                updated_at=now()
            FROM salf1_call_presence AS presence
            WHERE presence.telegram_user_id=$1
              AND stats.telegram_user_id=$1
              AND stats.chat_id=presence.chat_id
            """,
            int(user_id),
            status,
        )
        await self.pool.execute(
            """
            UPDATE salf1_call_presence
            SET total_seconds = total_seconds + CASE
                    WHEN call_started_at IS NOT NULL AND $2 <> 'in_call'
                    THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                    ELSE 0 END,
                call_started_at = CASE
                    WHEN $2 = 'in_call' THEN COALESCE(call_started_at, now())
                    ELSE NULL END,
                last_seen_at = CASE WHEN $2 = 'in_call' THEN now() ELSE NULL END,
                status=$2, last_error=$3, updated_at=now()
            WHERE telegram_user_id=$1
            """,
            int(user_id),
            status,
            normalized_error,
        )
        self.last_written[key] = value

    async def _touch_presence(self, user_id: int) -> None:
        """Refresh the durable heartbeat only while the call is verified active."""
        await self.pool.execute(
            """
            UPDATE salf1_call_presence_stats AS stats
            SET last_seen_at=now(), updated_at=now()
            FROM salf1_call_presence AS presence
            WHERE presence.telegram_user_id=$1
              AND stats.telegram_user_id=$1
              AND stats.chat_id=presence.chat_id
              AND stats.call_started_at IS NOT NULL
            """,
            int(user_id),
        )
        await self.pool.execute(
            """
            UPDATE salf1_call_presence
            SET last_seen_at=now(), updated_at=now()
            WHERE telegram_user_id=$1 AND call_started_at IS NOT NULL
            """,
            int(user_id),
        )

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
        row = await self.get_record(user_id)
        if not row or not row.get("enabled") or row.get("chat_id") is None:
            return
        if int(row["chat_id"]) != int(getattr(update, "chat_id", 0)):
            return

        try:
            from pytgcalls.types import ChatUpdate

            status = update.status
            if status & ChatUpdate.Status.CLOSED_VOICE_CHAT:
                self.joined.pop(str(user_id), None)
                self.retry_at[str(user_id)] = time.monotonic() + 1.0
                await self._write_state(user_id, "waiting")
                return

            if status & (ChatUpdate.Status.KICKED | ChatUpdate.Status.LEFT_GROUP):
                key = str(user_id)
                self.joined.pop(key, None)
                await self.pool.execute(
                    """
                    UPDATE salf1_call_presence_stats AS stats
                    SET total_seconds = stats.total_seconds + CASE
                            WHEN stats.call_started_at IS NOT NULL
                            THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(stats.last_seen_at, stats.call_started_at) - stats.call_started_at))::BIGINT)
                            ELSE 0 END,
                        call_started_at=NULL,
                        last_seen_at=NULL,
                        updated_at=now()
                    FROM salf1_call_presence AS presence
                    WHERE presence.telegram_user_id=$1
                      AND stats.telegram_user_id=$1
                      AND stats.chat_id=presence.chat_id
                    """,
                    int(user_id),
                )
                await self.pool.execute(
                    """
                    UPDATE salf1_call_presence
                    SET total_seconds = total_seconds + CASE
                            WHEN call_started_at IS NOT NULL
                            THEN GREATEST(0, EXTRACT(EPOCH FROM (COALESCE(last_seen_at, call_started_at) - call_started_at))::BIGINT)
                            ELSE 0 END,
                        call_started_at=NULL,
                        last_seen_at=NULL,
                        enabled=FALSE, status='access_lost',
                        last_error='group_access_lost', updated_at=now()
                    WHERE telegram_user_id=$1
                    """,
                    int(user_id),
                )
                self.last_written[key] = ("access_lost", "group_access_lost")
        except Exception as exc:
            print(f"Call presence update handler failed for {user_id}: {type(exc).__name__}")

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
        user_id = int(row["telegram_user_id"])
        key = str(user_id)
        if not bool(row["enabled"]) or row["chat_id"] is None:
            return
        chat_id = int(row["chat_id"])

        async with self._semaphore:
            lock = self.locks.setdefault(key, asyncio.Lock())
            async with lock:
                current = await self.pool.fetchrow(
                    """
                    SELECT cp.chat_id, cp.enabled, bu.account_connected, bu.salf_enabled
                    FROM salf1_call_presence cp
                    LEFT JOIN salf1_bot_users bu
                      ON bu.telegram_user_id=cp.telegram_user_id
                    WHERE cp.telegram_user_id=$1
                    """,
                    user_id,
                )
                if current is None or not bool(current["enabled"]):
                    return
                if current["chat_id"] is None or int(current["chat_id"]) != chat_id:
                    return

                client = self.clients.get(key)
                if client is None or not client.is_connected() or not bool(current["account_connected"]):
                    self.joined.pop(key, None)
                    self.reconnect_pending.add(key)
                    await self._write_state(user_id, "reconnecting")
                    return

                if not bool(current["salf_enabled"]):
                    engine = self.engines.get(key)
                    if engine is not None and self.joined.get(key) == chat_id:
                        await self._leave_stale_local_call(engine, chat_id)
                    self.joined.pop(key, None)
                    await self._write_state(user_id, "self_disabled")
                    return

                if time.monotonic() < self.retry_at.get(key, 0.0):
                    return

                try:
                    engine = await self._engine_for(user_id, client)
                except Exception as exc:
                    self.backoff_attempts[key] = self.backoff_attempts.get(key, 0) + 1
                    delay = self.next_backoff(self.backoff_attempts[key] - 1)
                    self.retry_at[key] = time.monotonic() + delay
                    await self._write_state(user_id, "error", type(exc).__name__)
                    print(f"Call presence engine init failed for {key}: {type(exc).__name__}: {exc}")
                    return

                if self.joined.get(key) == chat_id:
                    try:
                        active_calls = await engine._binding.calls()
                    except Exception:
                        active_calls = []
                    if chat_id in active_calls:
                        await self._touch_presence(user_id)
                        return
                    self.joined.pop(key, None)
                    self.reconnect_pending.add(key)
                    await self._write_state(user_id, "reconnecting")

                if key in self.reconnect_pending:
                    await self._leave_stale_local_call(engine, chat_id)
                    self.reconnect_pending.discard(key)

                await self._write_state(user_id, "joining")
                try:
                    from pytgcalls.types import GroupCallConfig

                    await engine.play(
                        chat_id,
                        None,
                        GroupCallConfig(auto_start=False),
                    )
                    await engine.mute(chat_id)
                    self.joined[key] = chat_id
                    self.retry_at.pop(key, None)
                    self.backoff_attempts.pop(key, None)
                    await self._write_state(user_id, "in_call")
                except Exception as exc:
                    error_name = type(exc).__name__
                    if error_name in {"NoActiveGroupCall", "GroupcallInvalidError"}:
                        self.joined.pop(key, None)
                        self.retry_at[key] = time.monotonic() + self.NO_CALL_RETRY_SECONDS
                        await self._write_state(user_id, "waiting")
                        return

                    if error_name == "FloodWaitError":
                        wait_seconds = max(1, int(getattr(exc, "seconds", 30)))
                        self.retry_at[key] = time.monotonic() + wait_seconds
                        await self._write_state(user_id, "rate_limited", f"flood_wait:{wait_seconds}")
                        return

                    if error_name in self.ACCESS_ERROR_NAMES:
                        self.joined.pop(key, None)
                        await self.pool.execute(
                            """
                            UPDATE salf1_call_presence
                            SET enabled=FALSE, status='access_lost',
                                last_error=$2, updated_at=now()
                            WHERE telegram_user_id=$1
                            """,
                            user_id,
                            error_name,
                        )
                        self.last_written[key] = ("access_lost", error_name)
                        return

                    self.backoff_attempts[key] = self.backoff_attempts.get(key, 0) + 1
                    delay = self.next_backoff(self.backoff_attempts[key] - 1)
                    self.retry_at[key] = time.monotonic() + delay
                    await self._write_state(user_id, "error", error_name)
                    print(f"Call presence join failed for {key}/{chat_id}: {error_name}: {exc}")

    async def try_now(self, user_id: int) -> None:
        row = await self.pool.fetchrow(
            """
            SELECT telegram_user_id, chat_id, enabled
            FROM salf1_call_presence
            WHERE telegram_user_id=$1
            """,
            int(user_id),
        )
        if row is not None:
            await self._tick(row)

    async def run_forever(self) -> None:
        while True:
            try:
                rows = await self.pool.fetch(
                    """
                    SELECT cp.telegram_user_id, cp.chat_id, cp.enabled
                    FROM salf1_call_presence cp
                    WHERE cp.enabled=TRUE AND cp.chat_id IS NOT NULL
                    """
                )
                if rows:
                    await asyncio.gather(
                        *(self._tick(row) for row in rows),
                        return_exceptions=True,
                    )
            except Exception as exc:
                print(f"Call presence supervisor error: {type(exc).__name__}: {exc}")
            await asyncio.sleep(self.POLL_SECONDS)

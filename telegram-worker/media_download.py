"""«دانلود» command for FarvahrSelf.

Owner writes «دانلود <Instagram/YouTube/TikTok/X-link>» in any chat. The
command message is deleted for everyone and the media is downloaded in
the various qualities available at the source (highest first), together
with its caption/description and, for video, its audio as a separate
music file. Everything is sent only to the owner's Saved Messages.
Nothing is sent to the source chat.
"""
from __future__ import annotations

import asyncio
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

COMMAND = "دانلود"
# Telegram upload ceiling for a non-Premium account is 2 GB. Stay below
# it so the highest *sendable* quality is chosen instead of failing.
MAX_SEND_BYTES = 1950 * 1024 * 1024
_INSTAGRAM_HOSTS = {"instagram.com", "www.instagram.com", "m.instagram.com"}
_YOUTUBE_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com",
}
_YOUTUBE_SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
_TIKTOK_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
_TIKTOK_SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}
_X_HOSTS = {"x.com", "www.x.com", "mobile.x.com", "twitter.com",
            "www.twitter.com", "mobile.twitter.com"}
_X_SHORT_HOSTS = {"t.co", "www.t.co"}
_SOURCE_LABELS = {
    "instagram": "اینستاگرام", "youtube": "یوتیوب",
    "tiktok": "تیک‌تاک", "x": "ایکس (توییتر)",
}
_MEDIA_EXTS = {
    ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".jpg", ".jpeg", ".png",
    ".webp", ".gif", ".mp3", ".m4a", ".ogg", ".opus", ".wav",
}
_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
# Quality ladder sent after the highest quality, when the source
# really offers a distinct height at or below each step.
QUALITY_CAPS = (1080, 720, 480, 360)
# Telegram media caption ceiling is 1024 characters; stay below it.
_CAPTION_LIMIT = 1000
_PERMANENT_MARKERS = (
    "private", "login required", "sign in", "age-restricted",
    "age restricted", "not available", "unavailable", "removed",
    "does not exist", "404", "unsupported url", "no video formats",
    "requested content is not available", "rate-limit reached",
    "checkpoint", "challenge_required", "unable to extract user id",
    "log in to access", "login to access", "you need to log in",
    "protected", "suspended", "not authorized", "geo-restricted",
    "georestricted", "region", "copyright", "sensitive content",
    "age verification", "this account is private", "no media",
    "unsupported url", "tweet not found", "post not found",
)


def _normalize(text: str) -> str:
    value = str(text or "").strip().replace("‌", "").replace("ـ", "")
    value = value.replace("ي", "ی").replace("ك", "ک")
    return " ".join(value.split())


def parse_download_command(text: str) -> dict[str, str] | None:
    """Parse «دانلود <link>» to {source, url} or None.

    Only official Instagram / YouTube hosts and single-media paths are
    accepted. Anything else is an ordinary message and is left alone.
    """
    parts = str(text or "").strip().split()
    if len(parts) != 2 or _normalize(parts[0]) != COMMAND:
        return None
    raw = parts[1].strip().strip("<>").rstrip(".,;:!?؟،؛)")
    if not raw.lower().startswith(("http://", "https://")):
        return None
    try:
        parsed = urlparse(raw)
    except Exception:
        return None
    host = (parsed.hostname or "").lower()
    segments = [s for s in parsed.path.split("/") if s]
    if host in _INSTAGRAM_HOSTS:
        query = parse_qs(parsed.query)
        # Story forms: /stories/<username>[/<story-id>] and
        # /stories/highlights/<highlight-id>. Public stories are
        # attempted without cookies; login-required ones error clearly
        # in Saved Messages instead of being silently ignored.
        if segments and segments[0].lower() == "stories":
            if len(segments) == 3 and segments[1].lower() == "highlights" \
                    and segments[2].isdigit():
                return {"source": "instagram", "url":
                        f"https://www.instagram.com/stories/highlights/"
                        f"{segments[2]}/"}
            if len(segments) in (2, 3) \
                    and re.fullmatch(r"[A-Za-z0-9._]{1,30}", segments[1]) \
                    and segments[1].lower() != "highlights" \
                    and (len(segments) == 2 or segments[2].isdigit()):
                path = "/stories/" + "/".join(segments[1:]) + "/"
                return {"source": "instagram",
                        "url": f"https://www.instagram.com{path}"}
            return None
        # Shared story/highlight links: /s/<token>?story_media_id=<id>
        # and /share/<token>. The redirect is resolved and revalidated
        # at download time; only Instagram destinations are accepted.
        if len(segments) == 2 and segments[0].lower() in {"s", "share"} \
                and re.fullmatch(r"[A-Za-z0-9._~%=-]{4,300}", segments[1]):
            media_id = (query.get("story_media_id") or [""])[0]
            suffix = (f"?story_media_id={media_id}"
                      if media_id.isdigit() else "")
            return {"source": "instagram", "url":
                    f"https://www.instagram.com/{segments[0].lower()}/"
                    f"{segments[1]}/{suffix}"}
        # /p/<id>, /reel/<id>, /reels/<id>, /tv/<id>, optionally with a
        # username segment before them.
        kinds = {"p", "reel", "reels", "tv"}
        if not any(seg.lower() in kinds for seg in segments):
            return None
        url = urlunparse(("https", "www.instagram.com", parsed.path, "", "", ""))
        return {"source": "instagram", "url": url}
    if host in _YOUTUBE_SHORT_HOSTS:
        if not segments or not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", segments[0]):
            return None
        return {"source": "youtube",
                "url": f"https://www.youtube.com/watch?v={segments[0]}"}
    if host in _YOUTUBE_HOSTS:
        query = parse_qs(parsed.query)
        video_id = (query.get("v") or [""])[0]
        if segments and segments[0].lower() in {"shorts", "live", "embed", "v"}:
            if len(segments) < 2:
                return None
            video_id = segments[1]
        if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", video_id or ""):
            return None
        # A playlist link downloads only the named video, never the list.
        return {"source": "youtube",
                "url": f"https://www.youtube.com/watch?v={video_id}"}
    if host in _TIKTOK_SHORT_HOSTS:
        if len(segments) != 1 or not re.fullmatch(
                r"[A-Za-z0-9_-]{4,64}", segments[0]):
            return None
        return {"source": "tiktok",
                "url": f"https://{host}/{segments[0]}/"}
    if host in _TIKTOK_HOSTS:
        # Short share form: tiktok.com/t/<code>
        if len(segments) == 2 and segments[0].lower() == "t" \
                and re.fullmatch(r"[A-Za-z0-9_-]{4,64}", segments[1]):
            return {"source": "tiktok",
                    "url": f"https://www.tiktok.com/t/{segments[1]}/"}
        # Canonical video/photo post: /@user/video/<id>, /@user/photo/<id>
        if len(segments) == 3 and segments[0].startswith("@") \
                and re.fullmatch(r"@[A-Za-z0-9._]{1,30}", segments[0]) \
                and segments[1].lower() in {"video", "photo"} \
                and segments[2].isdigit():
            return {"source": "tiktok", "url":
                    f"https://www.tiktok.com/{segments[0].lower()}/"
                    f"{segments[1].lower()}/{segments[2]}"}
        # Embed and bare video id forms.
        if len(segments) == 3 and segments[0].lower() == "embed" \
                and segments[1].lower() in {"v2", "video"} \
                and segments[2].isdigit():
            return {"source": "tiktok", "url":
                    f"https://www.tiktok.com/embed/v2/{segments[2]}"}
        if len(segments) == 2 and segments[0].lower() == "video" \
                and segments[1].isdigit():
            return {"source": "tiktok",
                    "url": f"https://www.tiktok.com/video/{segments[1]}"}
        return None
    if host in _X_SHORT_HOSTS:
        if len(segments) != 1 or not re.fullmatch(
                r"[A-Za-z0-9_-]{4,64}", segments[0]):
            return None
        return {"source": "x", "url": f"https://t.co/{segments[0]}"}
    if host in _X_HOSTS:
        # /<user>/status/<id>[/photo/<n>|/video/<n>] and /i/status/<id>
        if len(segments) >= 3 and segments[1].lower() in {"status", "statuses"} \
                and re.fullmatch(r"[A-Za-z0-9_]{1,30}", segments[0]) \
                and segments[2].isdigit():
            return {"source": "x", "url":
                    f"https://x.com/{segments[0]}/status/{segments[2]}"}
        if len(segments) >= 3 and segments[0].lower() == "i" \
                and segments[1].lower() in {"status", "statuses"} \
                and segments[2].isdigit():
            return {"source": "x",
                    "url": f"https://x.com/i/status/{segments[2]}"}
        return None
    return None


def parse_download_link_from_text(text: str) -> dict[str, str] | None:
    """First supported download link inside arbitrary message text.

    Used for the reply form: owner replies «دانلود» on a message that
    carries an Instagram/YouTube/TikTok/X link.
    """
    for token in re.findall(r"https?://[^\s<>\"']+", str(text or "")):
        parsed = parse_download_command(f"{COMMAND} {token}")
        if parsed:
            return parsed
    return None


def parse_download_commands(text: str) -> dict[str, Any] | None:
    """Parse «دانلود <link> [<link> ...]» with any number of links.

    Links may be separated by spaces or new lines and may mix
    Instagram/YouTube/TikTok/X. Returns {items, duplicates, invalid}
    or None when the message is not a download command at all.
    """
    value = str(text or "").strip()
    if not value:
        return None
    first, _, rest = value.partition(" ")
    first_line, _, _ = value.partition("\n")
    if _normalize(first) == COMMAND:
        body = rest
    elif _normalize(first_line) == COMMAND:
        body = value[len(first_line):]
    else:
        return None
    tokens = [token.strip().strip("<>").rstrip(".,;:!?؟،؛)")
              for token in re.split(r"\s+", body.strip()) if token.strip()]
    if not tokens:
        return None
    items: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    duplicates = 0
    invalid: list[str] = []
    for token in tokens:
        parsed = parse_download_command(f"{COMMAND} {token}")
        if not parsed:
            invalid.append(token)
            continue
        key = (parsed["source"], parsed["url"])
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        items.append(parsed)
    if not items and not invalid:
        return None
    return {"items": items, "duplicates": duplicates, "invalid": invalid}


def parse_download_links_from_text(text: str) -> dict[str, Any] | None:
    """Every supported link inside a replied-to message, in order."""
    tokens = re.findall(r"https?://[^\s<>\"']+", str(text or ""))
    if not tokens:
        return None
    return parse_download_commands(COMMAND + " " + " ".join(tokens))


def source_label(source: str) -> str:
    return _SOURCE_LABELS.get(str(source or ""), str(source or ""))


def is_instagram_story_url(url: str) -> bool:
    try:
        parsed = urlparse(str(url or ""))
    except Exception:
        return False
    segments = [s for s in parsed.path.split("/") if s]
    return (parsed.hostname or "").lower() in _INSTAGRAM_HOSTS and bool(
        segments) and segments[0].lower() in {"stories", "s"}


def story_id_from_url(url: str) -> str:
    parsed = urlparse(str(url or ""))
    segments = [s for s in parsed.path.split("/") if s]
    if len(segments) == 3 and segments[0].lower() == "stories" \
            and segments[2].isdigit():
        return segments[2]
    media_id = (parse_qs(parsed.query).get("story_media_id") or [""])[0]
    return media_id if media_id.isdigit() else ""


def error_text(source: str, url: str) -> str:
    if source == "instagram" and is_instagram_story_url(url):
        detail = ("این استوری با مسیرهای عمومی بدون ورود در دسترس نیست. "
                  "ممکن است منقضی شده باشد یا دیدن آن به ورود به حساب "
                  "اینستاگرام نیاز داشته باشد. رمز و کوکی اینستاگرام "
                  "گرفته نمی‌شود و نسخه‌ای ساخته نشد.")
    elif source in {"tiktok", "x"}:
        detail = ("این محتوای عمومی در دسترس نیست. ممکن است خصوصی، "
                  "حذف‌شده، محدود به منطقه یا نیازمند ورود به حساب "
                  "باشد. رمز و کوکی گرفته نمی‌شود و نسخه‌ای ساخته نشد.")
    else:
        detail = ("رسانه در دسترس نیست یا برای دیدن آن ورود به حساب لازم "
                  "است. نسخه‌ای ساخته نشد.")
    return (
        "<b>دانلود انجام نشد.</b>\n\n"
        f"{detail}\n\n"
        f"مبدأ | {source_label(source)}\n"
        f"لینک | {html.escape(url)}"
    )


def choose_quality_heights(heights) -> list[int]:
    """Distinct quality heights to download, highest first.

    The highest available height always comes first, then the best
    available height at or below 1080/720/480/360. Heights the source
    does not offer are never invented, and no height repeats.
    """
    available = sorted({int(h) for h in (heights or []) if h and int(h) > 0},
                       reverse=True)
    if not available:
        return []
    chosen = [available[0]]
    for cap in QUALITY_CAPS:
        candidate = next((h for h in available if h <= cap), None)
        if candidate and candidate not in chosen:
            chosen.append(candidate)
    return chosen


def format_size(total_bytes: int, approx: bool = False) -> str:
    """Human size for a quality button, e.g. 24.5 MB / حدود 24.5 MB."""
    value = float(total_bytes or 0)
    if value <= 0:
        return "حجم نامشخص"
    if value >= 1024 ** 3:
        shown = f"{value / 1024 ** 3:.2f} GB"
    elif value >= 1024 ** 2:
        shown = f"{value / 1024 ** 2:.1f} MB"
    elif value >= 1024:
        shown = f"{value / 1024:.0f} KB"
    else:
        shown = f"{int(value)} B"
    return f"حدود {shown}" if approx else shown


def quality_option_label(option: dict) -> str:
    size = format_size(int(option.get("bytes") or 0),
                       bool(option.get("approx")))
    return f"{int(option.get('height') or 0)}p · {size}"


def _format_bytes_estimate(fmt: dict, duration: float) -> tuple[int, bool]:
    if fmt.get("filesize"):
        return int(fmt["filesize"]), False
    if fmt.get("filesize_approx"):
        return int(fmt["filesize_approx"]), True
    tbr = float(fmt.get("tbr") or 0)
    if tbr and duration:
        return int(tbr * 1000 / 8 * duration), True
    return 0, True


def quality_options_from_entries(entries: list[dict]) -> list[dict]:
    """Real quality ladder with per-quality size, highest first.

    Sizes come from the source format itself; a missing size is
    estimated from bitrate x duration and marked approximate.
    """
    video_entries = [e for e in entries if _entry_heights(e)]
    if not video_entries:
        return []
    all_heights = [h for e in video_entries for h in _entry_heights(e)]
    options = []
    for target in choose_quality_heights(all_heights):
        total = 0
        approx = False
        for entry in video_entries:
            duration = float(entry.get("duration") or 0)
            formats = [f for f in (entry.get("formats") or [])
                       if f.get("vcodec") not in (None, "none")
                       and str(f.get("format_id") or "") != "download"
                       and "watermark" not in str(
                           f.get("format_note") or "").lower()
                       and f.get("height")]
            at_or_below = [f for f in formats
                           if int(f["height"]) <= target]
            pool = at_or_below or formats
            if not pool:
                continue
            best_height = max(int(f["height"]) for f in pool) \
                if at_or_below else min(int(f["height"]) for f in pool)
            candidates = [f for f in pool
                          if int(f["height"]) == best_height]
            # Prefer a format that already carries audio; otherwise
            # add the best audio track size to the estimate.
            combined = [f for f in candidates
                        if f.get("acodec") not in (None, "none")]
            chosen = max(combined or candidates,
                         key=lambda f: float(f.get("tbr") or 0))
            size, estimated = _format_bytes_estimate(chosen, duration)
            total += size
            approx = approx or estimated or not size
            if not combined:
                audio_formats = [
                    f for f in (entry.get("formats") or [])
                    if f.get("vcodec") in (None, "none")
                    and f.get("acodec") not in (None, "none")]
                if audio_formats:
                    audio = max(audio_formats,
                                key=lambda f: float(f.get("abr")
                                                    or f.get("tbr") or 0))
                    audio_size, audio_est = _format_bytes_estimate(
                        audio, duration)
                    total += audio_size
                    approx = approx or audio_est or not audio_size
        options.append({"height": int(target), "bytes": int(total),
                        "approx": bool(approx)})
    return options


def split_long_text(text: str, limit: int = 3500) -> list[str]:
    """Split text into Telegram-sized chunks without dropping content."""
    value = str(text or "").strip()
    if not value:
        return []
    chunks: list[str] = []
    while len(value) > limit:
        cut = value.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = value.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(value[:cut].strip())
        value = value[cut:].strip()
    if value:
        chunks.append(value)
    return [c for c in chunks if c]


def caption_with_description(meta: str, description: str) -> tuple[str, list[str]]:
    """Media caption carrying the post caption, plus overflow chunks.

    The original caption/description rides with the video. Whatever
    does not fit under Telegram's caption ceiling follows in separate
    «ادامه کپشن» messages, so nothing of it is cut off.
    """
    text = str(description or "").strip()
    if not text:
        return meta, []
    header = "\n\nکپشن |\n"
    room = _CAPTION_LIMIT - len(meta) - len(header)
    escaped = html.escape(text)
    if len(escaped) <= room:
        return meta + header + escaped, []
    if room < 80:
        overflow = [f"کپشن |\n{html.escape(c)}"
                    for c in split_long_text(text)]
        return meta, overflow
    # Fill the caption with the first part, on a word boundary when
    # possible, then continue with the remainder unescaped-then-escaped
    # per chunk so no HTML entity is ever cut in half.
    first_raw = text[:room]
    cut = max(first_raw.rfind("\n"), first_raw.rfind(" "))
    if cut >= room // 2:
        first_raw = first_raw[:cut]
    while len(html.escape(first_raw)) > room and first_raw:
        first_raw = first_raw[:-20]
    rest = text[len(first_raw):].strip()
    overflow = [f"ادامه کپشن |\n{html.escape(c)}"
                for c in split_long_text(rest)]
    return meta + header + html.escape(first_raw.strip()), overflow


def build_caption(*, source: str, url: str, title: str = "",
                  uploader: str = "", quality: str = "",
                  total_bytes: int = 0, count: int = 1,
                  capped: bool = False, description: str = "",
                  media_type: str = "", duration: float = 0) -> str:
    lines = ["دانلود ذخیره شد.", f"مبدأ | {source_label(source)}"]
    if media_type:
        lines.append(f"نوع | {html.escape(media_type)}")
    clean_title = " ".join(str(title or "").split())[:300]
    # Instagram titles repeat the caption; the full caption follows
    # below, so the duplicated title line is dropped there.
    if clean_title and clean_title not in " ".join(
            str(description or "").split()):
        lines.append(f"عنوان | {html.escape(clean_title)}")
    clean_uploader = " ".join(str(uploader or "").split())[:120]
    if clean_uploader:
        label = {"instagram": "صفحه", "tiktok": "صفحه",
                 "x": "حساب"}.get(source, "کانال")
        lines.append(f"{label} | {html.escape(clean_uploader)}")
    if quality:
        lines.append(f"کیفیت | {html.escape(quality)}")
    if duration and float(duration) > 0:
        total_seconds = int(round(float(duration)))
        minutes, seconds = divmod(total_seconds, 60)
        hours, minutes = divmod(minutes, 60)
        shown = (f"{hours}:{minutes:02d}:{seconds:02d}" if hours
                 else f"{minutes}:{seconds:02d}")
        lines.append(f"مدت | {shown}")
    if count > 1:
        lines.append(f"تعداد رسانه | {count}")
    if total_bytes > 0:
        lines.append(f"حجم | {max(1, round(total_bytes / 1048576))} مگابایت")
    if capped:
        lines.append("توجه | بالاترین کیفیت از سقف ارسال تلگرام بزرگ‌تر بود و "
                     "بزرگ‌ترین کیفیت قابل ارسال ذخیره شد.")
    lines.append(f"لینک | {html.escape(url)}")
    return "\n".join(lines)


def is_permanent_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _PERMANENT_MARKERS)


# --- persistent queue ----------------------------------------------------

async def init_download_tables(pool) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_download_jobs (
            customer_id bigint not null,
            command_chat_id bigint not null,
            command_id bigint not null,
            source text not null check (source in ('instagram','youtube','tiktok','x')),
            url text not null,
            status text not null default 'pending'
                check (status in ('pending','processing','awaiting_quality','sent','failed','cancelled')),
            attempts integer not null default 0,
            next_attempt_at timestamptz not null default now(),
            sent_message_id bigint,
            last_error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            link_index integer not null default 0,
            batch_total integer not null default 1,
            primary key (customer_id, command_chat_id, command_id, link_index)
        );
        create index if not exists idx_salf1_download_due
            on salf1_download_jobs (status, next_attempt_at);
    """)
    # Existing installs carry the old two-source check constraint.
    await pool.execute("""
        do $$
        declare
            definition text;
        begin
            select pg_get_constraintdef(oid) into definition
            from pg_constraint
            where conrelid = 'salf1_download_jobs'::regclass
              and conname = 'salf1_download_jobs_source_check';
            if definition is not null
               and position('tiktok' in definition) = 0 then
                alter table salf1_download_jobs
                    drop constraint salf1_download_jobs_source_check;
                alter table salf1_download_jobs
                    add constraint salf1_download_jobs_source_check
                    check (source in
                        ('instagram','youtube','tiktok','x'));
            end if;
            select pg_get_constraintdef(oid) into definition
            from pg_constraint
            where conrelid = 'salf1_download_jobs'::regclass
              and conname = 'salf1_download_jobs_status_check';
            if definition is not null
               and position('awaiting_quality' in definition) = 0 then
                alter table salf1_download_jobs
                    drop constraint salf1_download_jobs_status_check;
                alter table salf1_download_jobs
                    add constraint salf1_download_jobs_status_check
                    check (status in ('pending','processing',
                        'awaiting_quality','sent','failed','cancelled'));
            end if;
        end $$;
    """)
    await pool.execute("""
        alter table salf1_download_jobs
            add column if not exists link_index integer not null default 0,
            add column if not exists batch_total integer not null default 1,
            add column if not exists selected_height integer,
            add column if not exists probe jsonb,
            add column if not exists selection_token text,
            add column if not exists selection_note text;
        create unique index if not exists idx_salf1_download_token
            on salf1_download_jobs (selection_token)
            where selection_token is not null;
    """)
    await pool.execute("""
        do $$
        declare
            definition text;
        begin
            select pg_get_constraintdef(oid) into definition
            from pg_constraint
            where conrelid = 'salf1_download_jobs'::regclass
              and contype = 'p';
            if definition is not null
               and position('link_index' in definition) = 0 then
                alter table salf1_download_jobs
                    drop constraint salf1_download_jobs_pkey;
                alter table salf1_download_jobs
                    add primary key (customer_id, command_chat_id,
                                     command_id, link_index);
            end if;
        end $$;
    """)
    await pool.execute(
        "delete from salf1_download_jobs where status in ('sent','failed') "
        "and updated_at < now() - interval '30 days'")


async def enqueue_download_job(pool, job: dict) -> bool:
    if pool is None:
        return True
    row = await pool.fetchval("""
        insert into salf1_download_jobs
            (customer_id, command_chat_id, command_id, source, url,
             link_index, batch_total)
        values ($1,$2,$3,$4,$5,$6,$7)
        on conflict do nothing returning true
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), job["source"], job["url"],
        int(job.get("link_index") or 0),
        int(job.get("batch_total") or 1))
    return bool(row)


async def claim_download_job(pool, job: dict):
    if pool is None:
        return dict(job, attempts=1)
    row = await pool.fetchrow("""
        update salf1_download_jobs
        set status='processing', attempts=attempts+1, updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and link_index=$4
          and (status='pending'
               or (status='processing'
                   and updated_at < now() - interval '30 minutes'))
        returning *
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), int(job.get("link_index") or 0))
    return dict(row) if row else None


async def claim_due_download_jobs(pool, limit: int = 3) -> list[dict]:
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_download_jobs j
        set status='processing', attempts=j.attempts+1, updated_at=now()
        where (j.customer_id, j.command_chat_id, j.command_id,
               j.link_index) in (
            select customer_id, command_chat_id, command_id, link_index
            from salf1_download_jobs
            where (status='pending' and next_attempt_at <= now())
               or (status='processing'
                   and updated_at < now() - interval '30 minutes')
            order by next_attempt_at, created_at limit $1
            for update skip locked)
        returning j.*
    """, int(limit))
    return [dict(r) for r in rows]


async def mark_download_sent(pool, job: dict, sent_id: int) -> None:
    if pool is None:
        return
    await pool.execute("""
        update salf1_download_jobs
        set status='sent', sent_message_id=$4, last_error=null,
            updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and link_index=$5
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), int(sent_id or 0) or None,
        int(job.get("link_index") or 0))


async def mark_download_retry(pool, job: dict, error: str, delay: int,
                              max_attempts: int = 3) -> str:
    if pool is None:
        return "failed"
    status = ("failed" if int(job.get("attempts") or 0) >= max_attempts
              else "pending")
    await pool.execute("""
        update salf1_download_jobs
        set status=$4, last_error=$5,
            next_attempt_at=now() + ($6 * interval '1 second'),
            updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and link_index=$7 and status <> 'sent'
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), status, str(error)[:500],
        max(1, int(delay)), int(job.get("link_index") or 0))
    return status


async def mark_download_awaiting(pool, job: dict, probe: dict,
                                 token: str) -> None:
    if pool is None:
        return
    await pool.execute("""
        update salf1_download_jobs
        set status='awaiting_quality', probe=$4::jsonb,
            selection_token=$5, selection_note=null, updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and link_index=$6 and status in ('pending','processing')
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), json.dumps(probe, ensure_ascii=False),
        token, int(job.get("link_index") or 0))


async def get_download_by_token(pool, token: str) -> dict | None:
    if pool is None or not token:
        return None
    row = await pool.fetchrow(
        "select * from salf1_download_jobs where selection_token=$1", token)
    if not row:
        return None
    job = dict(row)
    if isinstance(job.get("probe"), str):
        try:
            job["probe"] = json.loads(job["probe"])
        except Exception:
            job["probe"] = {}
    return job


async def select_download_quality(pool, token: str, customer_id: int,
                                  height: int) -> dict | None:
    """Atomically accept one quality choice; repeats return None."""
    if pool is None:
        return None
    row = await pool.fetchrow("""
        update salf1_download_jobs
        set status='pending', selected_height=$3, attempts=0,
            next_attempt_at=now(), selection_note=null, updated_at=now()
        where selection_token=$1 and customer_id=$2
          and status='awaiting_quality'
        returning *
    """, token, int(customer_id), int(height))
    return dict(row) if row else None


async def cancel_download_selection(pool, token: str,
                                    customer_id: int) -> dict | None:
    if pool is None:
        return None
    row = await pool.fetchrow("""
        update salf1_download_jobs
        set status='cancelled', selection_note='cancelled', updated_at=now()
        where selection_token=$1 and customer_id=$2
          and status='awaiting_quality'
        returning *
    """, token, int(customer_id))
    return dict(row) if row else None


async def download_stats(pool, customer_id: int) -> dict[str, int]:
    stats = {"sent": 0, "failed": 0, "pending": 0}
    if pool is None:
        return stats
    try:
        rows = await pool.fetch(
            "select status, count(*) as n from salf1_download_jobs "
            "where customer_id=$1 group by status", int(customer_id))
        for row in rows:
            key = str(row["status"])
            if key in ("pending", "processing", "awaiting_quality"):
                stats["pending"] += int(row["n"])
            elif key in stats:
                stats[key] = int(row["n"])
    except Exception:
        pass
    return stats


# --- downloading -----------------------------------------------------------

def _format_selector(height_cap: int | None = None) -> str:
    cap = MAX_SEND_BYTES // 1048576
    height = f"[height<={int(height_cap)}]" if height_cap else ""
    # TikTok's watermarked rendition is format_id "download" with a
    # "watermarked" note; the unwatermarked renditions are preferred
    # whenever the source offers them, never fabricated.
    clean = "[format_id!=download][format_note!*=watermark]"
    # Best video + best audio first; size-filtered fallbacks keep the
    # result sendable on Telegram instead of failing after a huge grab.
    return (
        f"bv*{height}{clean}[filesize<{cap}M]+ba/"
        f"bv*{height}{clean}[filesize_approx<{cap}M]+ba/"
        f"b{height}{clean}[filesize<{cap}M]/"
        f"b{height}{clean}[filesize_approx<{cap}M]/"
        f"bv*{height}{clean}+ba/b{height}{clean}/"
        f"bv*{height}+ba/b{height}"
    )


def _ydl_options(workdir: str, height_cap: int | None = None,
                 *, story: bool = False) -> dict:
    return {
        "format": _format_selector(height_cap),
        "outtmpl": os.path.join(
            workdir, "%(playlist_index|0)03d-%(id)s.%(ext)s"),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "restrictfilenames": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
        "socket_timeout": 30,
        "max_filesize": MAX_SEND_BYTES,
        "writethumbnail": False,
        "ignoreerrors": False,
        # A photo story / TikTok slideshow / X photo post has no video
        # formats. Let the probe return metadata/thumbnails so the
        # highest image can be saved instead of erroring out.
        "ignore_no_formats_error": True,
    }


def _media_files(workdir: str) -> list[Path]:
    return sorted(
        (p for p in Path(workdir).rglob("*")
         if p.is_file() and p.suffix.lower() in _MEDIA_EXTS
         and p.stat().st_size > 0),
        key=lambda p: str(p))


def _probe_height(path: Path) -> int:
    """Real video height via ffprobe, 0 when it cannot be read."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return 0
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=height", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=30)
        return int((out.stdout or "0").strip().splitlines()[0])
    except Exception:
        return 0


def _extract_audio(video: Path, outdir: Path, *, title: str,
                   performer: str, index: int) -> Path | None:
    """Extract a video's audio as an MP3 music file, or None.

    A video without an audio stream, or a host without ffmpeg, simply
    yields no music file; the video itself is never put at risk.
    """
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or video.suffix.lower() not in _VIDEO_EXTS:
        return None
    safe = re.sub(r"[^\w\- ]+", "", title or "", flags=re.UNICODE).strip()
    name = (safe[:80] or f"audio-{index + 1}") + ".mp3"
    target = outdir / name
    if target.exists():
        target = outdir / f"{target.stem}-{index + 1}.mp3"
    command = [ffmpeg, "-y", "-v", "error", "-i", str(video),
               "-vn", "-codec:a", "libmp3lame", "-q:a", "2"]
    if title:
        command += ["-metadata", f"title={title[:200]}"]
    if performer:
        command += ["-metadata", f"artist={performer[:120]}"]
    command.append(str(target))
    try:
        done = subprocess.run(command, capture_output=True, timeout=900)
    except Exception:
        return None
    if done.returncode != 0 or not target.is_file() \
            or target.stat().st_size == 0:
        target.unlink(missing_ok=True)
        return None
    return target


def _entry_heights(entry: dict) -> list[int]:
    heights = []
    for fmt in entry.get("formats") or []:
        if fmt.get("vcodec") in (None, "none"):
            continue
        if str(fmt.get("format_id") or "") == "download" or "watermark" in str(
                fmt.get("format_note") or "").lower():
            continue
        if fmt.get("height"):
            heights.append(int(fmt["height"]))
    if not heights and entry.get("height"):
        heights.append(int(entry["height"]))
    return heights


def _resolve_instagram_share(url: str) -> str:
    """Resolve /share/ and /s/ links, accepting Instagram only.

    No cookies are sent. A redirect leaving Instagram, or landing on
    an unsupported Instagram path, is a permanent unsupported error.
    """
    parsed = urlparse(url)
    segments = [s for s in parsed.path.split("/") if s]
    if not segments or segments[0].lower() not in {"s", "share"}:
        return url
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(request, timeout=30) as response:
            final = response.geturl()
    except Exception:
        return url  # let the extractor produce the real error
    final_parsed = urlparse(final)
    if (final_parsed.hostname or "").lower() not in _INSTAGRAM_HOSTS:
        raise LookupError("unsupported url")
    checked = parse_download_command(f"{COMMAND} {final}")
    if not checked or checked["source"] != "instagram":
        # Instagram often redirects logged-out story shares to login.
        raise LookupError("login required")
    resolved = checked["url"]
    media_id = story_id_from_url(url)
    if media_id and not story_id_from_url(resolved) \
            and is_instagram_story_url(resolved):
        resolved += f"?story_media_id={media_id}"
    return resolved


def _fetch_image_file(image_url: str, target: Path) -> Path:
    request = Request(image_url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(request, timeout=60) as response:
        content_type = (response.headers.get_content_type()
                        if response.headers else "")
        data = response.read(MAX_SEND_BYTES + 1)
    if not data or len(data) > MAX_SEND_BYTES:
        raise LookupError("download_unavailable")
    ext = {".jpg", ".jpeg", ".png", ".webp"}
    suffix = Path(urlparse(image_url).path).suffix.lower()
    if suffix not in ext:
        suffix = {"image/png": ".png", "image/webp": ".webp"}.get(
            content_type, ".jpg")
    target = target.with_suffix(suffix)
    target.write_bytes(data)
    return target


def _story_photo_files(entries: list[dict], workdir: str) -> list[Path]:
    """Save highest-resolution image for each photo entry.

    Used for photo stories, TikTok photo slideshows and X photo posts:
    every entry once, in original order, largest image offered.
    """
    files: list[Path] = []
    for index, entry in enumerate(entries):
        candidates = []
        for thumb in entry.get("thumbnails") or []:
            if thumb.get("url"):
                area = int(thumb.get("width") or 0) * int(
                    thumb.get("height") or 0)
                candidates.append((area, str(thumb["url"])))
        direct = str(entry.get("url") or "")
        if Path(urlparse(direct).path).suffix.lower() in {
                ".jpg", ".jpeg", ".png", ".webp"}:
            candidates.append((0, direct))
        if entry.get("thumbnail"):
            candidates.append((0, str(entry["thumbnail"])))
        if not candidates:
            continue
        best_url = max(candidates)[1]
        files.append(_fetch_image_file(
            best_url, Path(workdir) / f"{index:03d}-photo.jpg"))
    return files


# --- anonymous Instagram story fallbacks ---------------------------------
# yt-dlp is the first route. When its story page parse hits Instagram's
# logged-out wall, these bounded anonymous routes are tried in order:
# username -> user id -> reels_media, media info by story id, the
# public story page's embedded media, and finally SocialTap's public
# story API (keyless trial, or SOCIALTAP_API_KEY when configured).
# Only the public story link/id is sent to SocialTap. No cookies,
# password, shared or leaked account is ever used; private/login-only
# stories still fail.

_IG_ANON_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "application/json,text/html,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-IG-App-ID": "936619743392459",
    "X-ASBD-ID": "198387",
    "X-IG-WWW-Claim": "0",
    "Origin": "https://www.instagram.com",
    "Referer": "https://www.instagram.com/",
}
_IG_CDN_SUFFIXES = (".cdninstagram.com", ".fbcdn.net")


def _ig_login_error(status: int = 0, body: str = "") -> LookupError:
    text = str(body or "").lower()
    if status in (401, 403) or any(marker in text for marker in (
            "login_required", "login required", "checkpoint",
            "challenge_required", "private", "/accounts/login")):
        return LookupError("login required")
    return LookupError("download_unavailable")


def _http_get_bytes(url: str, *, limit: int = 8 * 1024 * 1024) -> bytes:
    request = Request(url, headers=_IG_ANON_HEADERS)
    try:
        with urlopen(request, timeout=30) as response:
            final_host = (urlparse(response.geturl()).hostname or "").lower()
            if final_host not in _INSTAGRAM_HOSTS | {"i.instagram.com"}:
                raise _ig_login_error(0, response.geturl())
            data = response.read(limit + 1)
    except HTTPError as exc:
        try:
            body = exc.read(65536).decode("utf-8", "ignore")
        except Exception:
            body = ""
        raise _ig_login_error(exc.code, body) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LookupError("download_unavailable") from exc
    if not data or len(data) > limit:
        raise LookupError("download_unavailable")
    return data


def _http_get_json(url: str) -> dict:
    data = _http_get_bytes(url)
    try:
        payload = json.loads(data.decode("utf-8", "ignore"))
    except Exception as exc:
        raise _ig_login_error(0, data[:4096].decode("utf-8", "ignore")) from exc
    if not isinstance(payload, dict):
        raise LookupError("download_unavailable")
    if str(payload.get("status") or "").lower() == "fail":
        raise _ig_login_error(0, str(payload.get("message") or ""))
    return payload


def _story_username(url: str) -> str:
    segments = [s for s in urlparse(url).path.split("/") if s]
    if len(segments) >= 2 and segments[0].lower() == "stories" \
            and segments[1].lower() != "highlights":
        return segments[1]
    return ""


def _resolve_instagram_user_id(username: str) -> str:
    payload = _http_get_json(
        "https://www.instagram.com/api/v1/users/web_profile_info/"
        f"?username={quote(username)}")
    user = ((payload.get("data") or {}).get("user") or {})
    if user.get("is_private"):
        raise LookupError("login required")
    user_id = str(user.get("id") or user.get("pk") or "")
    if not user_id.isdigit():
        raise LookupError("login required")
    return user_id


def _story_item_id(item: dict) -> str:
    for key in ("pk", "id", "media_id"):
        value = str(item.get(key) or "")
        if value:
            return value.split("_")[0]
    return ""


def _collect_story_items(payload: Any, wanted: str = "") -> list[dict]:
    """Story media dicts anywhere in a reels/media/page payload."""
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def visit(node: Any) -> None:
        if isinstance(node, dict):
            has_media = bool(node.get("video_versions")
                             or (node.get("image_versions2") or {})
                             .get("candidates"))
            item_id = _story_item_id(node)
            if has_media and item_id:
                media_url = ""
                versions = node.get("video_versions") or []
                if versions and isinstance(versions[0], dict):
                    media_url = str(versions[0].get("url") or "")
                key = (item_id, media_url)
                if key not in seen:
                    seen.add(key)
                    found.append(node)
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(payload)
    if wanted:
        return [item for item in found if _story_item_id(item) == wanted]
    return found


def _cdn_url_allowed(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (
        host in _INSTAGRAM_HOSTS or host.endswith(_IG_CDN_SUFFIXES))


def _download_binary_file(url: str, target: Path) -> Path:
    if not _cdn_url_allowed(url):
        raise LookupError("download_unavailable")
    request = Request(url, headers={"User-Agent": _IG_ANON_HEADERS["User-Agent"]})
    total = 0
    try:
        with urlopen(request, timeout=120) as response, \
                target.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SEND_BYTES:
                    raise LookupError("download_unavailable")
                out.write(chunk)
    except HTTPError as exc:
        target.unlink(missing_ok=True)
        raise _ig_login_error(exc.code) from exc
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if total == 0:
        target.unlink(missing_ok=True)
        raise LookupError("download_unavailable")
    return target


def _story_item_result(items: list[dict], url: str, workdir: str,
                       uploader_hint: str = "",
                       selected_height: int | None = None) -> dict[str, Any]:
    if not items:
        raise LookupError("login required")
    files: list[Path] = []
    variants: list[dict[str, Any]] = []
    uploader = uploader_hint
    description = ""
    for index, item in enumerate(items):
        user = item.get("user") or {}
        if not uploader and isinstance(user, dict):
            uploader = str(user.get("username") or "")
        caption = item.get("caption") or {}
        if not description and isinstance(caption, dict):
            description = str(caption.get("text") or "").strip()
        versions = [v for v in (item.get("video_versions") or [])
                    if isinstance(v, dict) and _cdn_url_allowed(
                        str(v.get("url") or ""))]
        if versions:
            versions.sort(
                key=lambda v: int(v.get("width") or 0)
                * int(v.get("height") or 0), reverse=True)
            available = [int(v.get("height") or 0) for v in versions]
            if selected_height:
                at_or_below = [h for h in available
                               if h <= int(selected_height)]
                heights = [max(at_or_below) if at_or_below
                           else min(available)]
            else:
                heights = [max(available)] if available else []
            chosen = []
            for height in heights:
                version = next(
                    (v for v in versions
                     if int(v.get("height") or 0) == height), None)
                if version:
                    chosen.append(version)
            if not chosen:
                chosen = versions[:1]
            # Various qualities only for one requested story; a tray or
            # highlight keeps every item once at its highest quality.
            if len(items) > 1:
                chosen = chosen[:1]
            for version in chosen:
                height = int(version.get("height") or 0)
                target = Path(workdir) / (
                    f"{index:03d}-story-{height or 'best'}.mp4")
                _download_binary_file(str(version["url"]), target)
                actual = _probe_height(target) or height
                if len(items) == 1:
                    variants.append({
                        "path": str(target), "height": actual,
                        "quality": f"{actual}p" if actual else "کیفیت اصلی",
                        "bytes": target.stat().st_size})
                if not files or len(items) > 1:
                    files.append(target)
            continue
        candidates = [c for c in ((item.get("image_versions2") or {})
                                  .get("candidates") or [])
                      if isinstance(c, dict) and _cdn_url_allowed(
                          str(c.get("url") or ""))]
        if not candidates:
            continue
        candidates.sort(
            key=lambda c: int(c.get("width") or 0)
            * int(c.get("height") or 0), reverse=True)
        best = candidates[0]
        suffix = Path(urlparse(str(best["url"])).path).suffix.lower()
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            suffix = ".jpg"
        target = Path(workdir) / f"{index:03d}-story{suffix}"
        _download_binary_file(str(best["url"]), target)
        files.append(target)
    if not files:
        raise LookupError("login required")
    variants.sort(key=lambda v: v["height"], reverse=True)
    audios: list[dict[str, Any]] = []
    audio_dir = Path(workdir) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    for index, video in enumerate(
            files if len(items) > 1 else files[:1]):
        audio = _extract_audio(video, audio_dir, title="",
                               performer=uploader, index=index)
        if audio:
            audios.append({"path": str(audio),
                           "bytes": audio.stat().st_size})
    quality = (" · ".join(v["quality"] for v in variants)
               if variants else "کیفیت اصلی")
    total = (sum(v["bytes"] for v in variants) if variants
             else sum(p.stat().st_size for p in files))
    return {
        "files": [str(p) for p in files],
        "variants": variants,
        "audios": audios,
        "title": "",
        "uploader": uploader,
        "description": description,
        "quality": quality,
        "total_bytes": total,
        "count": len(files),
        "capped": any(p.stat().st_size > MAX_SEND_BYTES * 0.92
                      for p in files),
        "media_type": ("استوری ویدیو" if any(
            p.suffix.lower() in _VIDEO_EXTS for p in files)
            else "استوری عکس"),
    }


def _story_page_fallback(url: str, workdir: str,
                         uploader_hint: str = "") -> dict[str, Any]:
    page = _http_get_bytes(url).decode("utf-8", "ignore")
    if "/accounts/login" in page and "video_versions" not in page:
        raise LookupError("login required")
    wanted = story_id_from_url(url)
    # Embedded JSON in script tags carries the same item shape as the
    # reels API on pages Instagram serves logged-out.
    for script in re.findall(r"<script[^>]*>(.*?)</script>", page,
                             flags=re.S | re.I):
        text = html.unescape(script.strip())
        if "video_versions" not in text and "image_versions2" not in text:
            continue
        for candidate in (text,):
            try:
                payload = json.loads(candidate)
            except Exception:
                continue
            items = _collect_story_items(payload, wanted)
            if items:
                return _story_item_result(items, url, workdir, uploader_hint)
    og_video = re.search(
        r'<meta[^>]+property=["\']og:video(?::url)?["\'][^>]+'
        r'content=["\']([^"\']+)["\']', page, flags=re.I)
    if og_video and _cdn_url_allowed(html.unescape(og_video.group(1))):
        target = Path(workdir) / "000-story-best.mp4"
        _download_binary_file(html.unescape(og_video.group(1)), target)
        height = _probe_height(target)
        audio_dir = Path(workdir) / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)
        audio = _extract_audio(target, audio_dir, title="",
                               performer=uploader_hint, index=0)
        return {
            "files": [str(target)],
            "variants": [{"path": str(target), "height": height,
                          "quality": f"{height}p" if height else "کیفیت اصلی",
                          "bytes": target.stat().st_size}],
            "audios": ([{"path": str(audio),
                         "bytes": audio.stat().st_size}] if audio else []),
            "title": "", "uploader": uploader_hint, "description": "",
            "quality": f"{height}p" if height else "کیفیت اصلی",
            "total_bytes": target.stat().st_size, "count": 1,
            "capped": target.stat().st_size > MAX_SEND_BYTES * 0.92,
            "media_type": "استوری ویدیو",
        }
    raise LookupError("login required")


def _socialtap_story_download(url: str, workdir: str,
                              uploader_hint: str = "",
                              selected_height: int | None = None) -> dict[str, Any]:
    """Exact public story via SocialTap's story API.

    Instagram's own anonymous endpoints now return a login/error shell
    for tray stories even on public accounts. SocialTap resolves a
    public story link server-side; we send only that public link (and
    an optional configured API key), then strictly verify the returned
    story id, author and Instagram CDN media before saving anything.
    """
    wanted = story_id_from_url(url)
    if not wanted:
        raise LookupError("login required")
    endpoint = ("https://socialtap.dev/v1/instagram/story?"
                + urlencode({"url": url}))
    headers = {"User-Agent": "FarvahrSelf/1.0",
               "Accept": "application/json"}
    api_key = os.environ.get("SOCIALTAP_API_KEY", "").strip()
    if api_key:
        headers["x-api-key"] = api_key
    request = Request(endpoint, headers=headers)
    try:
        with urlopen(request, timeout=45) as response:
            if (urlparse(response.geturl()).hostname or "").lower() \
                    != "socialtap.dev":
                raise LookupError("login required")
            raw = response.read(2 * 1024 * 1024 + 1)
    except HTTPError as exc:
        try:
            body = exc.read(65536).decode("utf-8", "ignore")
        except Exception:
            body = ""
        raise _ig_login_error(exc.code, body) from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LookupError("download_unavailable") from exc
    if not raw or len(raw) > 2 * 1024 * 1024:
        raise LookupError("download_unavailable")
    try:
        payload = json.loads(raw.decode("utf-8", "ignore"))
    except Exception as exc:
        raise LookupError("download_unavailable") from exc
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) \
            or str(data.get("platform") or "") != "instagram" \
            or str(data.get("platform_type") or "") != "story" \
            or str(data.get("id") or "").split("_")[0] != wanted:
        raise LookupError("login required")
    author = data.get("author") or {}
    author_name = (str(author.get("username") or "")
                   if isinstance(author, dict) else "")
    if uploader_hint and author_name \
            and author_name.lower() != uploader_hint.lower():
        raise LookupError("login required")
    media = [item for item in (data.get("media") or [])
             if isinstance(item, dict)
             and _cdn_url_allowed(str(item.get("url") or ""))]
    if not media:
        raise LookupError("login required")
    # Best real quality first; never invent a quality ladder the API
    # did not return.
    media.sort(key=lambda item: int(item.get("width") or 0)
               * int(item.get("height") or 0), reverse=True)
    files: list[Path] = []
    variants: list[dict[str, Any]] = []
    for index, item in enumerate(media[:1]):
        media_url = str(item["url"])
        is_video = str(item.get("type") or "").lower() == "video" \
            or Path(urlparse(media_url).path).suffix.lower() in _VIDEO_EXTS
        suffix = Path(urlparse(media_url).path).suffix.lower()
        if suffix not in _MEDIA_EXTS:
            suffix = ".mp4" if is_video else ".jpg"
        height = int(item.get("height") or 0)
        target = Path(workdir) / (
            f"{index:03d}-story-{height or 'best'}{suffix}")
        _download_binary_file(media_url, target)
        files.append(target)
        if is_video:
            actual = _probe_height(target) or height
            variants.append({
                "path": str(target), "height": actual,
                "quality": f"{actual}p" if actual else "کیفیت اصلی",
                "bytes": target.stat().st_size})
    audios: list[dict[str, Any]] = []
    audio_dir = Path(workdir) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    for index, video in enumerate(
            [p for p in files if p.suffix.lower() in _VIDEO_EXTS]):
        audio = _extract_audio(
            video, audio_dir, title="",
            performer=author_name or uploader_hint, index=index)
        if audio:
            audios.append({"path": str(audio),
                           "bytes": audio.stat().st_size})
    quality = (variants[0]["quality"] if variants else "کیفیت اصلی")
    return {
        "files": [str(p) for p in files],
        "variants": variants,
        "audios": audios,
        "title": "",
        "uploader": author_name or uploader_hint,
        "description": str(data.get("text") or "").strip(),
        "quality": quality,
        "total_bytes": sum(p.stat().st_size for p in files),
        "count": len(files),
        "capped": any(p.stat().st_size > MAX_SEND_BYTES * 0.92
                      for p in files),
        "media_type": ("استوری ویدیو" if variants else "استوری عکس"),
    }


def _story_fallback_download(url: str, workdir: str,
                             selected_height: int | None = None) -> dict[str, Any]:
    """Anonymous story routes after yt-dlp; raises login-required."""
    wanted = story_id_from_url(url)
    username = _story_username(url)
    segments = [s for s in urlparse(url).path.split("/") if s]
    highlight_id = (segments[2] if len(segments) == 3
                    and segments[1].lower() == "highlights" else "")
    errors: list[BaseException] = []

    def attempt(route) -> dict[str, Any] | None:
        try:
            return route()
        except BaseException as exc:  # try the next anonymous route
            errors.append(exc)
            return None

    def reels_route() -> dict[str, Any]:
        reel_id = (f"highlight:{highlight_id}" if highlight_id
                   else _resolve_instagram_user_id(username))
        payload = _http_get_json(
            "https://i.instagram.com/api/v1/feed/reels_media/"
            f"?reel_ids={quote(reel_id, safe=':')}")
        items = _collect_story_items(payload, wanted)
        return _story_item_result(items, url, workdir, username,
                                  selected_height)

    if highlight_id or username:
        result = attempt(reels_route)
        if result:
            return result
    if wanted:
        def media_route() -> dict[str, Any]:
            payload = _http_get_json(
                f"https://i.instagram.com/api/v1/media/{wanted}/info/")
            items = _collect_story_items(payload, wanted)
            return _story_item_result(items, url, workdir, username,
                                  selected_height)

        result = attempt(media_route)
        if result:
            return result
    result = attempt(lambda: _story_page_fallback(url, workdir, username))
    if result:
        return result
    result = attempt(
        lambda: _socialtap_story_download(
            url, workdir, username, selected_height))
    if result:
        return result
    if any(is_permanent_error(exc) for exc in errors):
        raise LookupError("login required")
    raise LookupError("download_unavailable")


def _source_of_url(url: str) -> str:
    parsed = parse_download_command(f"{COMMAND} {url}")
    return parsed["source"] if parsed else ""


def _resolve_short_download_link(url: str, source: str) -> str:
    """Resolve TikTok vm/vt/t and X t.co share links safely.

    Only a redirect landing on the same platform is accepted; a t.co
    link to an outside site is unsupported, never downloaded.
    """
    host = (urlparse(url).hostname or "").lower()
    if host not in _TIKTOK_SHORT_HOSTS | _X_SHORT_HOSTS \
            and not (host in _TIKTOK_HOSTS
                     and [x for x in urlparse(url).path.split("/") if x][:1]
                     == ["t"]):
        return url
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urlopen(request, timeout=30) as response:
            final = response.geturl()
    except Exception:
        return url  # let the extractor produce the real error
    checked = parse_download_command(f"{COMMAND} {final}")
    if not checked or checked["source"] != source:
        raise LookupError("unsupported url")
    return checked["url"]


_X_CDN_SUFFIXES = (".twimg.com",)


def _x_media_url_allowed(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and host.endswith(_X_CDN_SUFFIXES)


def _download_x_binary(url: str, target: Path) -> Path:
    if not _x_media_url_allowed(url):
        raise LookupError("download_unavailable")
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    total = 0
    try:
        with urlopen(request, timeout=180) as response, \
                target.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_SEND_BYTES:
                    raise LookupError("download_unavailable")
                out.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    if total == 0:
        target.unlink(missing_ok=True)
        raise LookupError("download_unavailable")
    return target


def _x_status_id(url: str) -> str:
    segments = [x for x in urlparse(url).path.split("/") if x]
    for index, segment in enumerate(segments[:-1]):
        if segment.lower() in {"status", "statuses"} \
                and segments[index + 1].isdigit():
            return segments[index + 1]
    return ""


def _x_fallback_download(url: str, workdir: str,
                         selected_height: int | None = None) -> dict[str, Any]:
    """Public X post media via FxTwitter's public embed API.

    yt-dlp covers X video, but photo and mixed-media posts return no
    downloadable formats there and it can wander off to a linked site.
    FxTwitter returns every public medium in original order; only the
    public status id is sent, media is accepted only from X's own CDN,
    and the returned post id must match the link exactly.
    """
    status_id = _x_status_id(url)
    if not status_id:
        raise LookupError("unsupported url")
    segments = [x for x in urlparse(url).path.split("/") if x]
    username = segments[0] if segments and segments[0].lower() != "i" else ""
    endpoint = "https://api.fxtwitter.com/" + (
        f"{quote(username)}/status/{status_id}" if username
        else f"status/{status_id}")
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36"),
        "Accept": "application/json",
    }
    request = Request(endpoint, headers=headers)
    try:
        with urlopen(request, timeout=45) as response:
            if (urlparse(response.geturl()).hostname or "").lower() \
                    != "api.fxtwitter.com":
                raise LookupError("download_unavailable")
            raw = response.read(2 * 1024 * 1024 + 1)
    except HTTPError as exc:
        raise LookupError(
            "login required" if exc.code in (401, 403, 404)
            else "download_unavailable") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LookupError("download_unavailable") from exc
    if not raw or len(raw) > 2 * 1024 * 1024:
        raise LookupError("download_unavailable")
    try:
        payload = json.loads(raw.decode("utf-8", "ignore"))
    except Exception as exc:
        raise LookupError("download_unavailable") from exc
    tweet = payload.get("tweet") if isinstance(payload, dict) else None
    if not isinstance(tweet, dict) \
            or str(tweet.get("id") or "") != status_id:
        raise LookupError("login required")
    author = tweet.get("author") or {}
    uploader = (str(author.get("screen_name") or "")
                if isinstance(author, dict) else "") or username
    if isinstance(author, dict) and author.get("protected"):
        raise LookupError("login required")
    media = ((tweet.get("media") or {}).get("all") or [])
    media = [item for item in media if isinstance(item, dict)
             and _x_media_url_allowed(str(item.get("url") or ""))]
    if not media:
        raise LookupError("no media")
    files: list[Path] = []
    variants: list[dict[str, Any]] = []
    kinds: list[str] = []
    duration = 0.0
    for index, item in enumerate(media):
        kind = str(item.get("type") or "").lower()
        kinds.append(kind)
        duration = max(duration, float(item.get("duration") or 0))
        if kind in {"video", "gif"}:
            # Real renditions only: parse each format's dimensions from
            # its CDN path, keep the best bitrate per height, then the
            # usual highest-first quality ladder for a single video.
            renditions: dict[int, tuple[int, str]] = {}
            for fmt in item.get("formats") or []:
                if not isinstance(fmt, dict):
                    continue
                fmt_url = str(fmt.get("url") or "")
                if not _x_media_url_allowed(fmt_url):
                    continue
                match = re.search(r"/(\d+)x(\d+)/", fmt_url)
                height = int(match.group(2)) if match else int(
                    item.get("height") or 0)
                bitrate = int(fmt.get("bitrate") or 0)
                if height and (height not in renditions
                               or bitrate > renditions[height][0]):
                    renditions[height] = (bitrate, fmt_url)
            if not renditions:
                renditions = {int(item.get("height") or 0):
                              (0, str(item["url"]))}
            if selected_height:
                at_or_below = [h for h in renditions
                               if h <= int(selected_height)]
                heights = [max(at_or_below) if at_or_below
                           else min(renditions)]
            elif len(media) == 1:
                heights = [max(renditions)]
            else:
                heights = [max(renditions)]
            for height in heights:
                target = Path(workdir) / (
                    f"{index:03d}-x-{height or 'best'}.mp4")
                _download_x_binary(renditions[height][1], target)
                actual = _probe_height(target) or height
                if len(media) == 1:
                    variants.append({
                        "path": str(target), "height": actual,
                        "quality": f"{actual}p" if actual else "کیفیت اصلی",
                        "bytes": target.stat().st_size})
                if len(files) == index:
                    files.append(target)
        else:
            suffix = Path(urlparse(str(item["url"])).path).suffix.lower()
            if suffix not in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                suffix = ".jpg"
            target = Path(workdir) / f"{index:03d}-x{suffix}"
            _download_x_binary(str(item["url"]), target)
            files.append(target)
    if not files:
        raise LookupError("no media")
    variants.sort(key=lambda v: v["height"], reverse=True)
    audios: list[dict[str, Any]] = []
    audio_dir = Path(workdir) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    for index, video in enumerate(
            [p for p in files if p.suffix.lower() in _VIDEO_EXTS]):
        audio = _extract_audio(video, audio_dir, title="",
                               performer=uploader, index=index)
        if audio:
            audios.append({"path": str(audio),
                           "bytes": audio.stat().st_size})
    if len(files) > 1:
        media_type = "چندرسانه‌ای"
    elif kinds and kinds[0] == "gif":
        media_type = "گیف"
    elif files[0].suffix.lower() in _VIDEO_EXTS:
        media_type = "ویدیو"
    else:
        media_type = "عکس"
    return {
        "files": [str(p) for p in files],
        "variants": variants,
        "audios": audios,
        "title": "",
        "uploader": uploader,
        "description": str(tweet.get("text") or "").strip(),
        "quality": (" · ".join(v["quality"] for v in variants)
                    if variants else "کیفیت اصلی"),
        "total_bytes": (sum(v["bytes"] for v in variants) if variants
                        else sum(p.stat().st_size for p in files)),
        "count": len(files),
        "capped": any(p.stat().st_size > MAX_SEND_BYTES * 0.92
                      for p in files),
        "media_type": media_type,
        "duration": duration,
    }


def _download_sync_ytdlp(url: str, workdir: str,
                         selected_height: int | None = None) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    url = _resolve_instagram_share(url)
    source = _source_of_url(url)
    story = is_instagram_story_url(url)
    # Probe first: caption, uploader and the real quality ladder all
    # come from the source itself, never from a guess.
    with YoutubeDL(_ydl_options(workdir, story=story)) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise LookupError("download_unavailable")
    entries = [e for e in (info.get("entries") or []) if e] or [info]
    wanted_story = story_id_from_url(url)
    if wanted_story:
        matched = [e for e in entries
                   if str(e.get("id") or "").split("_")[0] == wanted_story]
        if matched:
            entries = matched
        elif any(str(e.get("id") or "") for e in entries):
            # Never save a different story than the link named.
            raise LookupError("login required")
    first = entries[0]
    title = str(first.get("title") or info.get("title") or "")
    uploader = str(first.get("uploader") or first.get("channel")
                   or info.get("uploader") or info.get("channel") or "")
    if story and not uploader:
        segments = [s for s in urlparse(url).path.split("/") if s]
        if len(segments) >= 2 and segments[1].lower() != "highlights":
            uploader = segments[1]
    description = str(first.get("description")
                      or info.get("description") or "").strip()
    if not description and source in {"tiktok", "x"}:
        description = title.strip()
    duration = max((float(e.get("duration") or 0) for e in entries),
                   default=0.0)

    variants: list[dict[str, Any]] = []
    files: list[Path] = []
    photo_post = source in {"instagram", "tiktok", "x"} and not any(
        _entry_heights(e) for e in entries)
    if photo_post:
        files = _story_photo_files(entries, workdir)
    # Various qualities apply to a single video. An Instagram album
    # keeps its original order at the highest quality instead of
    # exploding into a copy of every item at every quality.
    available_heights = _entry_heights(first)
    if len(entries) == 1 and available_heights:
        if selected_height:
            at_or_below = [h for h in available_heights
                           if h <= int(selected_height)]
            targets = [max(at_or_below) if at_or_below
                       else min(available_heights)]
        else:
            targets = [max(available_heights)]
    else:
        targets = []
    if targets:
        seen_heights: set[int] = set()
        for target in targets:
            subdir = Path(workdir) / f"q{target}"
            subdir.mkdir(parents=True, exist_ok=True)
            try:
                with YoutubeDL(_ydl_options(str(subdir), target, story=story)) as ydl:
                    ydl.extract_info(url, download=True)
            except Exception:
                if not variants:
                    raise
                continue  # a lower quality failing loses nothing else
            grabbed = [p for p in _media_files(str(subdir))
                       if p.suffix.lower() in _VIDEO_EXTS]
            if not grabbed:
                continue
            video = grabbed[0]
            actual = _probe_height(video) or target
            if actual in seen_heights:
                continue
            seen_heights.add(actual)
            variants.append({"path": str(video), "height": actual,
                             "quality": f"{actual}p",
                             "bytes": video.stat().st_size})
        variants.sort(key=lambda v: v["height"], reverse=True)
        if variants:
            files = [Path(variants[0]["path"])]
    if not files:
        with YoutubeDL(_ydl_options(
                workdir, selected_height if len(entries) > 1 else None,
                story=story)) as ydl:
            ydl.extract_info(url, download=True)
        files = sorted(
            (p for p in Path(workdir).iterdir()
             if p.is_file() and p.suffix.lower() in _MEDIA_EXTS
             and p.stat().st_size > 0),
            key=lambda p: p.name)
        if not files:
            raise LookupError("download_unavailable")
        height = max((int(e.get("height") or 0) for e in entries),
                     default=0)
        if len(files) == 1 and files[0].suffix.lower() in _VIDEO_EXTS:
            actual = _probe_height(files[0]) or height
            variants = [{"path": str(files[0]), "height": actual,
                         "quality": f"{actual}p" if actual else "کیفیت اصلی",
                         "bytes": files[0].stat().st_size}]

    # Audio as a separate music file: once from the highest quality
    # of a single video, and once per video inside an album, in order.
    audios: list[dict[str, Any]] = []
    audio_dir = Path(workdir) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_sources = files if len(entries) > 1 else files[:1]
    for index, video in enumerate(audio_sources):
        audio = _extract_audio(video, audio_dir, title=title,
                               performer=uploader, index=index)
        if audio:
            audios.append({"path": str(audio),
                           "bytes": audio.stat().st_size})

    if photo_post and not audios:
        # TikTok photo slideshows carry a separate music track.
        has_audio = any(
            str(fmt.get("acodec") or "") not in ("", "none")
            for entry in entries for fmt in (entry.get("formats") or []))
        if has_audio:
            audio_workdir = Path(workdir) / "source-audio"
            audio_workdir.mkdir(parents=True, exist_ok=True)
            options = _ydl_options(str(audio_workdir), story=story)
            options["format"] = "ba/b"
            try:
                with YoutubeDL(options) as ydl:
                    ydl.extract_info(url, download=True)
            except Exception:
                pass
            for grabbed in _media_files(str(audio_workdir)):
                if grabbed.suffix.lower() in {".mp3", ".m4a", ".ogg",
                                              ".opus", ".wav"}:
                    audios.append({"path": str(grabbed),
                                   "bytes": grabbed.stat().st_size})
                    break
    if variants:
        quality = " · ".join(v["quality"] for v in variants)
    else:
        quality = "کیفیت اصلی"
    total = (sum(v["bytes"] for v in variants)
             if variants else sum(p.stat().st_size for p in files))
    return {
        "files": [str(p) for p in files],
        "variants": variants,
        "audios": audios,
        "title": title,
        "uploader": uploader,
        "description": description,
        "quality": quality,
        "total_bytes": total,
        "count": len(files),
        "capped": any(p.stat().st_size > MAX_SEND_BYTES * 0.92
                      for p in files),
        "media_type": _media_type_label(source, story, files, entries),
        "duration": duration,
    }


def _media_type_label(source: str, story: bool, files: list[Path],
                      entries: list[dict]) -> str:
    has_video = any(p.suffix.lower() in _VIDEO_EXTS for p in files)
    if story:
        return "استوری ویدیو" if has_video else "استوری عکس"
    if source == "tiktok":
        if has_video:
            return "ویدیو"
        return "اسلایدشوی عکس" if len(files) > 1 else "عکس"
    if source == "x":
        kinds = {str(e.get("media_type") or e.get("type") or "").lower()
                 for e in entries}
        if len(files) > 1:
            return "چندرسانه‌ای"
        if "gif" in kinds or "animated_gif" in kinds:
            return "گیف"
        return "ویدیو" if has_video else "عکس"
    return ""



# --- quality probe (before any download) ----------------------------------
# «دانلود + لینک» first probes the source and offers the real quality
# ladder with sizes; only the chosen quality is downloaded afterwards.

def _probe_result(*, title="", uploader="", description="", duration=0,
                  media_type="", options=None, count=1) -> dict[str, Any]:
    options = options or []
    return {
        "title": str(title or "")[:300],
        "uploader": str(uploader or "")[:120],
        "description": str(description or "")[:1000],
        "duration": float(duration or 0),
        "media_type": media_type,
        "options": options,
        "has_video": bool(options),
        "count": int(count or 1),
    }


def _probe_ytdlp(url: str) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    source = _source_of_url(url)
    story = is_instagram_story_url(url)
    with tempfile.TemporaryDirectory(prefix="salf1-probe-") as workdir:
        with YoutubeDL(_ydl_options(workdir, story=story)) as ydl:
            info = ydl.extract_info(url, download=False)
    if not info:
        raise LookupError("download_unavailable")
    entries = [e for e in (info.get("entries") or []) if e] or [info]
    wanted_story = story_id_from_url(url)
    if wanted_story:
        matched = [e for e in entries
                   if str(e.get("id") or "").split("_")[0] == wanted_story]
        if matched:
            entries = matched
        elif any(str(e.get("id") or "") for e in entries):
            raise LookupError("login required")
    first = entries[0]
    title = str(first.get("title") or info.get("title") or "")
    uploader = str(first.get("uploader") or first.get("channel")
                   or info.get("uploader") or info.get("channel") or "")
    if story and not uploader:
        uploader = _story_username(url)
    description = str(first.get("description")
                      or info.get("description") or "").strip()
    if not description and source in {"tiktok", "x"}:
        description = title.strip()
    duration = max((float(e.get("duration") or 0) for e in entries),
                   default=0.0)
    options = quality_options_from_entries(entries)
    files_hint = [Path("video.mp4")] if options else [Path("photo.jpg")]
    return _probe_result(
        title=title, uploader=uploader, description=description,
        duration=duration,
        media_type=_media_type_label(source, story, files_hint, entries)
        if options else (
            "اسلایدشوی عکس" if source == "tiktok" and len(entries) > 1
            else "عکس" if source in {"tiktok", "x"}
            else "استوری عکس" if story else "آلبوم عکس"
            if len(entries) > 1 else "عکس"),
        options=options, count=len(entries))


def _probe_x(url: str) -> dict[str, Any]:
    """X quality ladder from FxTwitter media renditions."""
    status_id = _x_status_id(url)
    if not status_id:
        raise LookupError("unsupported url")
    segments = [x for x in urlparse(url).path.split("/") if x]
    username = segments[0] if segments and segments[0].lower() != "i" else ""
    endpoint = "https://api.fxtwitter.com/" + (
        f"{quote(username)}/status/{status_id}" if username
        else f"status/{status_id}")
    headers = {
        "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/131.0.0.0 Safari/537.36"),
        "Accept": "application/json",
    }
    request = Request(endpoint, headers=headers)
    try:
        with urlopen(request, timeout=45) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
    except HTTPError as exc:
        raise LookupError(
            "login required" if exc.code in (401, 403, 404)
            else "download_unavailable") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise LookupError("download_unavailable") from exc
    try:
        payload = json.loads(raw.decode("utf-8", "ignore"))
    except Exception as exc:
        raise LookupError("download_unavailable") from exc
    tweet = payload.get("tweet") if isinstance(payload, dict) else None
    if not isinstance(tweet, dict) or str(tweet.get("id") or "") != status_id:
        raise LookupError("login required")
    author = tweet.get("author") or {}
    if isinstance(author, dict) and author.get("protected"):
        raise LookupError("login required")
    uploader = (str(author.get("screen_name") or "")
                if isinstance(author, dict) else "") or username
    media = [item for item in ((tweet.get("media") or {}).get("all") or [])
             if isinstance(item, dict)
             and _x_media_url_allowed(str(item.get("url") or ""))]
    if not media:
        raise LookupError("no media")
    duration = max((float(item.get("duration") or 0) for item in media),
                   default=0.0)
    # Sum the best rendition at or below each ladder height across
    # every video in the post; photos ride along at original size.
    per_video: list[dict[int, int]] = []
    kinds = []
    for item in media:
        kind = str(item.get("type") or "").lower()
        kinds.append(kind)
        if kind not in {"video", "gif"}:
            continue
        renditions: dict[int, int] = {}
        item_duration = float(item.get("duration") or duration or 0)
        for fmt in item.get("formats") or []:
            if not isinstance(fmt, dict):
                continue
            fmt_url = str(fmt.get("url") or "")
            match = re.search(r"/(\d+)x(\d+)/", fmt_url)
            height = int(match.group(2)) if match else int(
                item.get("height") or 0)
            bitrate = int(fmt.get("bitrate") or 0)
            if height and bitrate and item_duration:
                size = int(bitrate / 8 * item_duration)
                if height not in renditions or size > renditions[height]:
                    renditions[height] = size
        if not renditions and item.get("height"):
            renditions = {int(item["height"]): 0}
        per_video.append(renditions)
    options = []
    if per_video:
        all_heights = [h for renditions in per_video for h in renditions]
        for target in choose_quality_heights(all_heights):
            total = 0
            approx = False
            for renditions in per_video:
                at_or_below = [h for h in renditions if h <= target]
                chosen = max(at_or_below) if at_or_below else min(renditions)
                total += renditions[chosen]
                approx = approx or not renditions[chosen]
            options.append({"height": int(target), "bytes": int(total),
                            "approx": True if total else approx})
    if len(media) > 1:
        media_type = "چندرسانه‌ای"
    elif kinds and kinds[0] == "gif":
        media_type = "گیف"
    elif options:
        media_type = "ویدیو"
    else:
        media_type = "عکس"
    return _probe_result(
        uploader=uploader,
        description=str(tweet.get("text") or "").strip(),
        duration=duration, media_type=media_type, options=options,
        count=len(media))


def _probe_story_fallback(url: str) -> dict[str, Any]:
    """Story quality ladder from the anonymous fallback routes."""
    wanted = story_id_from_url(url)
    username = _story_username(url)
    segments = [x for x in urlparse(url).path.split("/") if x]
    highlight_id = (segments[2] if len(segments) == 3
                    and segments[1].lower() == "highlights" else "")
    item_groups: list[list[dict]] = []
    if highlight_id or username:
        try:
            reel_id = (f"highlight:{highlight_id}" if highlight_id
                       else _resolve_instagram_user_id(username))
            payload = _http_get_json(
                "https://i.instagram.com/api/v1/feed/reels_media/"
                f"?reel_ids={quote(reel_id, safe=':')}")
            items = _collect_story_items(payload, wanted)
            if items:
                item_groups.append(items)
        except BaseException:
            pass
    if not item_groups and wanted:
        try:
            payload = _http_get_json(
                f"https://i.instagram.com/api/v1/media/{wanted}/info/")
            items = _collect_story_items(payload, wanted)
            if items:
                item_groups.append(items)
        except BaseException:
            pass
    if item_groups:
        items = item_groups[0]
        entries = []
        for item in items:
            versions = item.get("video_versions") or []
            entries.append({
                "duration": float(item.get("video_duration") or 0),
                "formats": [{
                    "height": int(v.get("height") or 0),
                    "width": int(v.get("width") or 0),
                    "vcodec": "avc1", "acodec": "aac",
                    "tbr": float(v.get("bandwidth") or 0) / 1000 or None,
                } for v in versions if isinstance(v, dict)],
            })
        options = quality_options_from_entries(entries)
        user = items[0].get("user") or {}
        caption = items[0].get("caption") or {}
        return _probe_result(
            uploader=str(user.get("username") or username)
            if isinstance(user, dict) else username,
            description=str(caption.get("text") or "")
            if isinstance(caption, dict) else "",
            duration=max((float(i.get("video_duration") or 0)
                          for i in items), default=0.0),
            media_type="استوری ویدیو" if options else "استوری عکس",
            options=options, count=len(items))
    # Last route: SocialTap resolves the exact story; its single
    # returned rendition is the only honest quality option.
    with tempfile.TemporaryDirectory(prefix="salf1-probe-story-") as workdir:
        result = _socialtap_story_download(url, workdir, username)
        variants = result.get("variants") or []
        options = [{"height": int(v.get("height") or 0),
                    "bytes": int(v.get("bytes") or 0), "approx": False}
                   for v in variants if v.get("height")]
        return _probe_result(
            uploader=result.get("uploader", ""),
            description=result.get("description", ""),
            media_type=result.get("media_type", ""),
            options=options, count=int(result.get("count") or 1))


def probe_download_sync(url: str) -> dict[str, Any]:
    """Metadata + real quality ladder, without downloading media."""
    source = _source_of_url(url)
    resolved = _resolve_short_download_link(
        _resolve_instagram_share(url), source)
    if source == "x":
        try:
            return _probe_x(resolved)
        except BaseException:
            return _probe_ytdlp(resolved)
    try:
        return _probe_ytdlp(resolved)
    except BaseException:
        if is_instagram_story_url(resolved):
            return _probe_story_fallback(resolved)
        raise


def _download_sync(url: str, workdir: str,
                   selected_height: int | None = None) -> dict[str, Any]:
    source = _source_of_url(url)
    resolved = _resolve_short_download_link(
        _resolve_instagram_share(url), source)
    if source == "x":
        # FxTwitter first for complete photo/mixed media in order;
        # yt-dlp remains the fallback for video renditions.
        try:
            return _x_fallback_download(resolved, workdir, selected_height)
        except BaseException:
            fallback_dir = Path(workdir) / "x-ytdlp"
            fallback_dir.mkdir(parents=True, exist_ok=True)
            return _download_sync_ytdlp(resolved, str(fallback_dir),
                                        selected_height)
    try:
        return _download_sync_ytdlp(resolved, workdir, selected_height)
    except BaseException:
        if not is_instagram_story_url(resolved):
            raise
        fallback_dir = Path(workdir) / "story-fallback"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        return _story_fallback_download(resolved, str(fallback_dir),
                                        selected_height)


async def _send_media(client, files: list[str], caption: str):
    try:
        return await client.send_file(
            "me", files if len(files) > 1 else files[0],
            caption=caption, parse_mode="html", supports_streaming=True)
    except Exception:
        # Album/streaming form rejected: send each file plainly so
        # the media itself is never lost.
        sent = None
        for index, path in enumerate(files):
            sent = await client.send_file(
                "me", path, caption=caption if index == 0 else None,
                parse_mode="html", force_document=False)
        return sent


async def download_and_send(client, *, source: str, url: str,
                            selected_height: int | None = None) -> int:
    """Download in various qualities and send to Saved Messages only.

    Order in Saved Messages: highest quality with the post caption,
    any caption overflow, the remaining qualities, then the audio as
    a music file.
    """
    workdir = tempfile.mkdtemp(prefix="salf1-download-")
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(_download_sync, url, workdir,
                              selected_height),
            timeout=1800)
        files = result["files"]
        meta = build_caption(
            source=source, url=url, title=result["title"],
            uploader=result["uploader"], quality=result["quality"],
            total_bytes=result["total_bytes"], count=result["count"],
            capped=result["capped"], description=result["description"],
            media_type=result.get("media_type", ""),
            duration=result.get("duration", 0))
        caption, overflow = caption_with_description(
            meta, result["description"])
        sent = await _send_media(client, files, caption)
        if isinstance(sent, (list, tuple)):
            sent = sent[0] if sent else None
        first_sent_id = int(getattr(sent, "id", 0) or 0)

        for chunk in overflow:
            await client.send_message("me", chunk, parse_mode="html")

        for variant in result["variants"][1:]:
            variant_caption = build_caption(
                source=source, url=url, title=result["title"],
                uploader=result["uploader"], quality=variant["quality"],
                total_bytes=variant["bytes"], count=1,
                description=result["description"],
                media_type=result.get("media_type", ""),
                duration=result.get("duration", 0))
            await _send_media(client, [variant["path"]], variant_caption)

        for audio in result["audios"]:
            audio_caption = "صدای ویدیو"
            if result["title"]:
                audio_caption += f" | {html.escape(result['title'][:200])}"
            try:
                await client.send_file(
                    "me", audio["path"], caption=audio_caption,
                    parse_mode="html", force_document=False)
            except Exception:
                await client.send_file(
                    "me", audio["path"], caption=audio_caption,
                    parse_mode="html", force_document=True)
        return first_sent_id
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

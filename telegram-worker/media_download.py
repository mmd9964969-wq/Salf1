"""«دانلود» command for FarvahrSelf.

Owner writes «دانلود <Instagram-or-YouTube-link>» in any chat. The
command message is deleted for everyone and the media is downloaded in
the various qualities available at the source (highest first), together
with its caption/description and, for video, its audio as a separate
music file. Everything is sent only to the owner's Saved Messages.
Nothing is sent to the source chat.
"""
from __future__ import annotations

import asyncio
import html
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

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
    "checkpoint", "challenge_required",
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
        # /p/<id>, /reel/<id>, /reels/<id>, /tv/<id>, optionally with a
        # username segment before them. Stories need a login: excluded.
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
    return None


def source_label(source: str) -> str:
    return "اینستاگرام" if source == "instagram" else "یوتیوب"


def error_text(source: str, url: str) -> str:
    return (
        "<b>دانلود انجام نشد.</b>\n\n"
        "رسانه در دسترس نیست یا برای دیدن آن ورود به حساب لازم است. "
        "نسخه‌ای ساخته نشد.\n\n"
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
                  capped: bool = False, description: str = "") -> str:
    lines = ["دانلود ذخیره شد.", f"مبدأ | {source_label(source)}"]
    clean_title = " ".join(str(title or "").split())[:300]
    # Instagram titles repeat the caption; the full caption follows
    # below, so the duplicated title line is dropped there.
    if clean_title and clean_title not in " ".join(
            str(description or "").split()):
        lines.append(f"عنوان | {html.escape(clean_title)}")
    clean_uploader = " ".join(str(uploader or "").split())[:120]
    if clean_uploader:
        label = "صفحه" if source == "instagram" else "کانال"
        lines.append(f"{label} | {html.escape(clean_uploader)}")
    if quality:
        lines.append(f"کیفیت | {html.escape(quality)}")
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
            source text not null check (source in ('instagram','youtube')),
            url text not null,
            status text not null default 'pending'
                check (status in ('pending','processing','sent','failed')),
            attempts integer not null default 0,
            next_attempt_at timestamptz not null default now(),
            sent_message_id bigint,
            last_error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            primary key (customer_id, command_chat_id, command_id)
        );
        create index if not exists idx_salf1_download_due
            on salf1_download_jobs (status, next_attempt_at);
    """)
    await pool.execute(
        "delete from salf1_download_jobs where status in ('sent','failed') "
        "and updated_at < now() - interval '30 days'")


async def enqueue_download_job(pool, job: dict) -> bool:
    if pool is None:
        return True
    row = await pool.fetchval("""
        insert into salf1_download_jobs
            (customer_id, command_chat_id, command_id, source, url)
        values ($1,$2,$3,$4,$5)
        on conflict do nothing returning true
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), job["source"], job["url"])
    return bool(row)


async def claim_download_job(pool, job: dict):
    if pool is None:
        return dict(job, attempts=1)
    row = await pool.fetchrow("""
        update salf1_download_jobs
        set status='processing', attempts=attempts+1, updated_at=now()
        where customer_id=$1 and command_chat_id=$2 and command_id=$3
          and (status='pending'
               or (status='processing'
                   and updated_at < now() - interval '30 minutes'))
        returning *
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]))
    return dict(row) if row else None


async def claim_due_download_jobs(pool, limit: int = 3) -> list[dict]:
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_download_jobs j
        set status='processing', attempts=j.attempts+1, updated_at=now()
        where (j.customer_id, j.command_chat_id, j.command_id) in (
            select customer_id, command_chat_id, command_id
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
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), int(sent_id or 0) or None)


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
          and status <> 'sent'
    """, int(job["customer_id"]), int(job["command_chat_id"]),
        int(job["command_id"]), status, str(error)[:500],
        max(1, int(delay)))
    return status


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
            if key in ("pending", "processing"):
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
    # Best video + best audio first; size-filtered fallbacks keep the
    # result sendable on Telegram instead of failing after a huge grab.
    return (
        f"bv*{height}[filesize<{cap}M]+ba/"
        f"bv*{height}[filesize_approx<{cap}M]+ba/"
        f"b{height}[filesize<{cap}M]/b{height}[filesize_approx<{cap}M]/"
        f"bv*{height}+ba/b{height}"
    )


def _ydl_options(workdir: str, height_cap: int | None = None) -> dict:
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
        if fmt.get("height"):
            heights.append(int(fmt["height"]))
    if not heights and entry.get("height"):
        heights.append(int(entry["height"]))
    return heights


def _download_sync(url: str, workdir: str) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    # Probe first: caption, uploader and the real quality ladder all
    # come from the source itself, never from a guess.
    with YoutubeDL(_ydl_options(workdir)) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise LookupError("download_unavailable")
    entries = [e for e in (info.get("entries") or []) if e] or [info]
    first = entries[0]
    title = str(first.get("title") or info.get("title") or "")
    uploader = str(first.get("uploader") or first.get("channel")
                   or info.get("uploader") or info.get("channel") or "")
    description = str(first.get("description")
                      or info.get("description") or "").strip()

    variants: list[dict[str, Any]] = []
    files: list[Path] = []
    # Various qualities apply to a single video. An Instagram album
    # keeps its original order at the highest quality instead of
    # exploding into a copy of every item at every quality.
    targets = (choose_quality_heights(_entry_heights(first))
               if len(entries) == 1 else [])
    if len(targets) > 1:
        seen_heights: set[int] = set()
        for target in targets:
            subdir = Path(workdir) / f"q{target}"
            subdir.mkdir(parents=True, exist_ok=True)
            try:
                with YoutubeDL(_ydl_options(str(subdir), target)) as ydl:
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
        with YoutubeDL(_ydl_options(workdir)) as ydl:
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
    }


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


async def download_and_send(client, *, source: str, url: str) -> int:
    """Download in various qualities and send to Saved Messages only.

    Order in Saved Messages: highest quality with the post caption,
    any caption overflow, the remaining qualities, then the audio as
    a music file.
    """
    workdir = tempfile.mkdtemp(prefix="salf1-download-")
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(_download_sync, url, workdir),
            timeout=1800)
        files = result["files"]
        meta = build_caption(
            source=source, url=url, title=result["title"],
            uploader=result["uploader"], quality=result["quality"],
            total_bytes=result["total_bytes"], count=result["count"],
            capped=result["capped"], description=result["description"])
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
                description=result["description"])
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

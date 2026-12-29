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
    return None


def source_label(source: str) -> str:
    return "اینستاگرام" if source == "instagram" else "یوتیوب"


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
                  media_type: str = "") -> str:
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
        # A photo story has no video formats. Let the probe return its
        # metadata/thumbnails so the highest image can be saved.
        "ignore_no_formats_error": bool(story),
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
    """Save highest-resolution image for each photo-story entry."""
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
            best_url, Path(workdir) / f"{index:03d}-story.jpg"))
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
                       uploader_hint: str = "") -> dict[str, Any]:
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
            heights = choose_quality_heights(
                [int(v.get("height") or 0) for v in versions])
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
                              uploader_hint: str = "") -> dict[str, Any]:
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


def _story_fallback_download(url: str, workdir: str) -> dict[str, Any]:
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
        return _story_item_result(items, url, workdir, username)

    if highlight_id or username:
        result = attempt(reels_route)
        if result:
            return result
    if wanted:
        def media_route() -> dict[str, Any]:
            payload = _http_get_json(
                f"https://i.instagram.com/api/v1/media/{wanted}/info/")
            items = _collect_story_items(payload, wanted)
            return _story_item_result(items, url, workdir, username)

        result = attempt(media_route)
        if result:
            return result
    result = attempt(lambda: _story_page_fallback(url, workdir, username))
    if result:
        return result
    result = attempt(
        lambda: _socialtap_story_download(url, workdir, username))
    if result:
        return result
    if any(is_permanent_error(exc) for exc in errors):
        raise LookupError("login required")
    raise LookupError("download_unavailable")


def _download_sync_ytdlp(url: str, workdir: str) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    url = _resolve_instagram_share(url)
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

    variants: list[dict[str, Any]] = []
    files: list[Path] = []
    if story and not any(_entry_heights(e) for e in entries):
        files = _story_photo_files(entries, workdir)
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
        with YoutubeDL(_ydl_options(workdir, story=story)) as ydl:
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
        "media_type": (
            "استوری ویدیو" if story and any(
                p.suffix.lower() in _VIDEO_EXTS for p in files)
            else "استوری عکس" if story else ""),
    }


def _download_sync(url: str, workdir: str) -> dict[str, Any]:
    resolved = _resolve_instagram_share(url)
    try:
        return _download_sync_ytdlp(resolved, workdir)
    except BaseException:
        if not is_instagram_story_url(resolved):
            raise
        fallback_dir = Path(workdir) / "story-fallback"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        return _story_fallback_download(resolved, str(fallback_dir))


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
            capped=result["capped"], description=result["description"],
            media_type=result.get("media_type", ""))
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
                media_type=result.get("media_type", ""))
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

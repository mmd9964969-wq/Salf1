"""Video note (ویدیو گرد): reply «ویدیو گرد» on a video and the self
re-sends it in the same chat as a round video note.

The replied video is downloaded, centre-cropped to a square, scaled to
480x480 and trimmed to Telegram's 60 second video-note limit with
ffmpeg when available. Without ffmpeg the original file is sent with
``video_note=True`` and Telegram decides; a failure is reported by the
caller, never silently.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import tempfile

COMMANDS = frozenset({"ویدیو گرد", "ویدیوی گرد"})
MAX_SECONDS = 60
SIZE = 480


def is_video_note_command(text: str) -> bool:
    return (text or "").strip() in COMMANDS


def message_is_video(message) -> bool:
    if message is None:
        return False
    if getattr(message, "video", None) is not None:
        return True
    if getattr(message, "video_note", None) is not None:
        return True
    document = getattr(message, "document", None)
    mime = str(getattr(document, "mime_type", "") or "")
    return mime.startswith("video/")


def _convert(src: str, out: str) -> bool:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return False
    try:
        result = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", src,
             "-vf", f"crop=min(iw\\,ih):min(iw\\,ih),scale={SIZE}:{SIZE}",
             "-t", str(MAX_SECONDS),
             "-c:v", "libx264", "-preset", "veryfast",
             "-pix_fmt", "yuv420p", "-c:a", "aac", out],
            capture_output=True, timeout=120)
    except Exception:
        return False
    return result.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0


async def send_video_note(client, entity, message, *, reply_to=None) -> int:
    """Download ``message``'s video and send it as a round video note.

    Returns the sent message id. Raises on failure so the caller can
    report it in Saved Messages.
    """
    tmpdir = tempfile.mkdtemp(prefix="farvahr-video-note-")
    src = os.path.join(tmpdir, "in.mp4")
    out = os.path.join(tmpdir, "round.mp4")
    try:
        got = await asyncio.wait_for(
            client.download_media(message, file=src), timeout=180)
        if not got or not os.path.exists(src) or os.path.getsize(src) == 0:
            raise LookupError("video_note_download_failed")
        converted = await asyncio.to_thread(_convert, src, out)
        path = out if converted else src
        kwargs = {"video_note": True}
        if reply_to:
            kwargs["reply_to"] = int(reply_to)
        sent = await asyncio.wait_for(
            client.send_file(entity, path, **kwargs), timeout=180)
        return int(getattr(sent, "id", 0) or 0)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

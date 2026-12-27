import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from media_download import (
    build_caption, caption_with_description, choose_quality_heights,
    error_text, is_permanent_error, parse_download_command, split_long_text,
)


def test_instagram_links():
    post = parse_download_command(
        "دانلود https://www.instagram.com/p/ABC123_-x/?igsh=zzz")
    assert post == {"source": "instagram",
                    "url": "https://www.instagram.com/p/ABC123_-x/"}
    reel = parse_download_command(
        "دانلود https://instagram.com/reel/XYZ789/")
    assert reel["source"] == "instagram"
    named = parse_download_command(
        "دانلود https://www.instagram.com/some.page/reel/XYZ789/")
    assert named["source"] == "instagram"


def test_youtube_links():
    watch = parse_download_command(
        "دانلود https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123")
    assert watch == {"source": "youtube",
                     "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
    short = parse_download_command("دانلود https://youtu.be/dQw4w9WgXcQ?t=9")
    assert short["url"].endswith("v=dQw4w9WgXcQ")
    shorts = parse_download_command(
        "دانلود https://www.youtube.com/shorts/dQw4w9WgXcQ")
    assert shorts["source"] == "youtube"


def test_rejected():
    assert parse_download_command("دانلود") is None
    assert parse_download_command("دانلود سلام") is None
    assert parse_download_command(
        "دانلود https://example.com/watch?v=dQw4w9WgXcQ") is None
    assert parse_download_command(
        "دانلود https://www.instagram.com/stories/page/123/") is None
    assert parse_download_command(
        "دانلود https://www.youtube.com/playlist?list=PL123") is None
    assert parse_download_command(
        "کپی https://www.youtube.com/watch?v=dQw4w9WgXcQ") is None
    assert parse_download_command(
        "دانلود http://127.0.0.1/video") is None


def test_caption_and_error():
    caption = build_caption(
        source="youtube", url="https://www.youtube.com/watch?v=x",
        title="عنوان <b>تست</b>", uploader="کانال", quality="2160p",
        total_bytes=248 * 1048576, count=1)
    assert "دانلود ذخیره شد." in caption
    assert "2160p" in caption and "248 مگابایت" in caption
    assert "<b>تست</b>" not in caption
    album = build_caption(
        source="instagram", url="https://www.instagram.com/p/x/",
        uploader="page", quality="کیفیت اصلی", count=4)
    assert "تعداد رسانه | 4" in album
    assert "دانلود انجام نشد." in error_text("instagram", "https://x")


def test_quality_ladder():
    # Highest first, then 1080/720/480/360 steps that really exist.
    assert choose_quality_heights(
        [144, 360, 480, 720, 1080, 1440, 2160]) == [2160, 1080, 720, 480, 360]
    assert choose_quality_heights([720, 480, 360]) == [720, 480, 360]
    assert choose_quality_heights([1080]) == [1080]
    assert choose_quality_heights([]) == []
    # Non-standard heights: best at or below each step, no repeats.
    assert choose_quality_heights([1920, 854, 640, 426]) == [1920, 854, 640, 426]


def test_caption_with_description():
    meta = build_caption(
        source="instagram", url="https://www.instagram.com/reel/x/",
        title="کپشن پست", uploader="page", quality="1080p · 720p",
        description="کپشن پست\nخط دوم #تگ")
    # Title duplicating the caption is not repeated in the meta block.
    assert "عنوان |" not in meta
    caption, overflow = caption_with_description(
        meta, "کپشن پست\nخط دوم #تگ")
    assert "کپشن |" in caption and "خط دوم" in caption
    assert overflow == []
    # Long caption: nothing is cut, the rest follows as overflow.
    long_text = ("جمله آزمایشی برای کپشن بلند. " * 200).strip()
    caption, overflow = caption_with_description(meta, long_text)
    assert len(caption) <= 1000
    assert overflow and all("ادامه کپشن" in c for c in overflow)
    joined = caption + " " + " ".join(overflow)
    assert joined.count("جمله آزمایشی") == 200
    # HTML in the caption is escaped, never interpreted.
    caption, _ = caption_with_description(meta, "<b>سلام</b>")
    assert "<b>سلام</b>" not in caption and "&lt;b&gt;" in caption
    assert caption_with_description(meta, "") == (meta, [])


def test_split_long_text():
    assert split_long_text("") == []
    chunks = split_long_text("الف " * 3000, limit=1000)
    assert all(len(c) <= 1000 for c in chunks)
    assert " ".join(chunks).count("الف") == 3000


def test_permanent_errors():
    assert is_permanent_error(Exception("This video is private"))
    assert is_permanent_error(Exception("Sign in to confirm your age"))
    assert not is_permanent_error(Exception("Connection timed out"))


def test_send_order_qualities_caption_audio():
    import asyncio
    import tempfile
    import media_download as md

    workdir = tempfile.mkdtemp()
    paths = {}
    for name in ("v1080.mp4", "v720.mp4", "song.mp3"):
        path = os.path.join(workdir, name)
        with open(path, "wb") as fh:
            fh.write(b"x" * 10)
        paths[name] = path
    fake_result = {
        "files": [paths["v1080.mp4"]],
        "variants": [
            {"path": paths["v1080.mp4"], "height": 1080,
             "quality": "1080p", "bytes": 10},
            {"path": paths["v720.mp4"], "height": 720,
             "quality": "720p", "bytes": 10},
        ],
        "audios": [{"path": paths["song.mp3"], "bytes": 10}],
        "title": "عنوان ویدیو", "uploader": "کانال",
        "description": "کپشن اصلی پست", "quality": "1080p · 720p",
        "total_bytes": 20, "count": 1, "capped": False,
    }
    original = md._download_sync
    md._download_sync = lambda url, wd: fake_result
    sent = []

    class FakeMessage:
        id = 42

    class FakeClient:
        async def send_file(self, chat, file, caption=None, **kw):
            sent.append(("file", os.path.basename(file), caption))
            return FakeMessage()

        async def send_message(self, chat, text, **kw):
            sent.append(("message", text, None))
            return FakeMessage()

    try:
        sent_id = asyncio.run(md.download_and_send(
            FakeClient(), source="youtube",
            url="https://www.youtube.com/watch?v=x"))
    finally:
        md._download_sync = original
    assert sent_id == 42
    assert [s[1] for s in sent] == ["v1080.mp4", "v720.mp4", "song.mp3"]
    assert "کپشن اصلی پست" in sent[0][2]
    assert "720p" in sent[1][2]
    assert "صدای ویدیو" in sent[2][2]


if __name__ == "__main__":
    test_instagram_links()
    test_youtube_links()
    test_rejected()
    test_caption_and_error()
    test_quality_ladder()
    test_caption_with_description()
    test_split_long_text()
    test_send_order_qualities_caption_audio()
    test_permanent_errors()
    print("media_download tests passed")

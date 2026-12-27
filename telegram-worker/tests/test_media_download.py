import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from media_download import (
    build_caption, error_text, is_permanent_error, parse_download_command,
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


def test_permanent_errors():
    assert is_permanent_error(Exception("This video is private"))
    assert is_permanent_error(Exception("Sign in to confirm your age"))
    assert not is_permanent_error(Exception("Connection timed out"))


if __name__ == "__main__":
    test_instagram_links()
    test_youtube_links()
    test_rejected()
    test_caption_and_error()
    test_permanent_errors()
    print("media_download tests passed")

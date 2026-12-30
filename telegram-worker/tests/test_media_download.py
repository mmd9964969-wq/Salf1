import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from media_download import (
    build_caption, caption_with_description, choose_quality_heights,
    error_text, format_size, is_instagram_story_url, is_permanent_error,
    parse_download_command, parse_download_commands,
    parse_download_links_from_text, quality_option_label,
    quality_options_from_entries, split_long_text,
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
    story = parse_download_command(
        "دانلود https://www.instagram.com/stories/some.page/123456789/?igsh=x")
    assert story == {"source": "instagram", "url":
        "https://www.instagram.com/stories/some.page/123456789/"}
    assert is_instagram_story_url(story["url"])
    current = parse_download_command(
        "دانلود https://instagram.com/stories/some.page/")
    assert current["url"].endswith("/stories/some.page/")
    highlight = parse_download_command(
        "دانلود https://www.instagram.com/stories/highlights/987654321/")
    assert highlight["url"].endswith("/stories/highlights/987654321/")
    shared = parse_download_command(
        "دانلود https://www.instagram.com/s/abcDEF123?story_media_id=123456789")
    assert shared["url"].endswith("?story_media_id=123456789")
    share = parse_download_command(
        "دانلود https://www.instagram.com/share/abcDEF123/")
    assert share["source"] == "instagram"
    exact = parse_download_command(
        "دانلود https://www.instagram.com/stories/parvizam_org/"
        "4062674652187708204/")
    assert exact == {"source": "instagram", "url":
        "https://www.instagram.com/stories/parvizam_org/"
        "4062674652187708204/"}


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
        "دانلود https://www.instagram.com/stories/page/not-a-number/") is None
    assert parse_download_command(
        "دانلود https://www.instagram.com/stories/highlights/") is None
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
    story_caption = build_caption(
        source="instagram",
        url="https://www.instagram.com/stories/page/123/",
        uploader="page", quality="1920p", total_bytes=1048576,
        media_type="استوری ویدیو")
    assert "نوع | استوری ویدیو" in story_caption
    assert "صفحه | page" in story_caption
    story_error = error_text(
        "instagram", "https://www.instagram.com/stories/page/123/")
    assert "منقضی" in story_error and "کوکی" in story_error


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
    assert is_permanent_error(Exception("You need to log in to access this content"))
    assert is_permanent_error(Exception("Unable to extract user id"))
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
        ],
        "audios": [{"path": paths["song.mp3"], "bytes": 10}],
        "title": "عنوان ویدیو", "uploader": "کانال",
        "description": "کپشن اصلی پست", "quality": "1080p",
        "total_bytes": 20, "count": 1, "capped": False,
    }
    original = md._download_sync
    md._download_sync = lambda url, wd, selected_height=None: fake_result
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
    assert [s[1] for s in sent] == ["v1080.mp4", "song.mp3"]
    assert "کپشن اصلی پست" in sent[0][2]
    assert "صدای ویدیو" in sent[1][2]


def test_story_photo_and_video_mocked():
    import tempfile
    import types
    import media_download as md

    class FakeYDL:
        info = {}
        def __init__(self, options):
            self.options = options
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def extract_info(self, url, download=False):
            if download:
                outdir = os.path.dirname(self.options["outtmpl"])
                path = os.path.join(outdir, "000-123.mp4")
                with open(path, "wb") as fh:
                    fh.write(b"video")
            return dict(self.info)

    fake_module = types.SimpleNamespace(YoutubeDL=FakeYDL)
    original_module = sys.modules.get("yt_dlp")
    original_fetch = md._fetch_image_file
    original_audio = md._extract_audio
    sys.modules["yt_dlp"] = fake_module
    try:
        # Photo story: no video formats, largest thumbnail is saved.
        FakeYDL.info = {"entries": [{
            "id": "123", "uploader": "page", "description": "متن استوری",
            "formats": [], "thumbnails": [
                {"url": "https://cdn.example/small.jpg",
                 "width": 320, "height": 568},
                {"url": "https://cdn.example/large.jpg",
                 "width": 1080, "height": 1920}]}]}
        fetched = []
        def fake_fetch(url, target):
            fetched.append(url)
            target.write_bytes(b"photo")
            return target
        md._fetch_image_file = fake_fetch
        with tempfile.TemporaryDirectory() as workdir:
            result = md._download_sync(
                "https://www.instagram.com/stories/page/123/", workdir)
            assert fetched == ["https://cdn.example/large.jpg"]
            assert result["media_type"] == "استوری عکس"
            assert result["uploader"] == "page"
            assert result["description"] == "متن استوری"
            assert result["count"] == 1

        # Video story: highest quality first, audio extracted separately.
        FakeYDL.info = {"entries": [{
            "id": "123", "uploader": "page", "description": "",
            "formats": [
                {"height": 1920, "vcodec": "avc1"},
                {"height": 720, "vcodec": "avc1"}]}]}
        def fake_audio(video, outdir, *, title, performer, index):
            path = outdir / "story.mp3"
            path.write_bytes(b"audio")
            return path
        md._extract_audio = fake_audio
        with tempfile.TemporaryDirectory() as workdir:
            result = md._download_sync(
                "https://www.instagram.com/stories/page/123/", workdir)
            assert result["media_type"] == "استوری ویدیو"
            assert result["variants"][0]["quality"] == "1920p"
            assert len(result["audios"]) == 1
    finally:
        md._fetch_image_file = original_fetch
        md._extract_audio = original_audio
        if original_module is None:
            sys.modules.pop("yt_dlp", None)
        else:
            sys.modules["yt_dlp"] = original_module


def test_story_send_saved_messages_only():
    import asyncio
    import tempfile
    import media_download as md
    workdir = tempfile.mkdtemp()
    photo = os.path.join(workdir, "story.jpg")
    with open(photo, "wb") as fh:
        fh.write(b"photo")
    fake_result = {
        "files": [photo], "variants": [], "audios": [],
        "title": "", "uploader": "page", "description": "",
        "quality": "کیفیت اصلی", "total_bytes": 5, "count": 1,
        "capped": False, "media_type": "استوری عکس",
    }
    original = md._download_sync
    md._download_sync = lambda url, wd, selected_height=None: fake_result
    sent = []
    class FakeMessage:
        id = 7
    class FakeClient:
        async def send_file(self, chat, file, caption=None, **kw):
            sent.append((chat, os.path.basename(file), caption))
            return FakeMessage()
        async def send_message(self, chat, text, **kw):
            sent.append((chat, text, None))
            return FakeMessage()
    try:
        sent_id = asyncio.run(md.download_and_send(
            FakeClient(), source="instagram",
            url="https://www.instagram.com/stories/page/123/"))
    finally:
        md._download_sync = original
    assert sent_id == 7
    assert sent[0][0] == "me"
    assert "نوع | استوری عکس" in sent[0][2]


def test_story_anonymous_fallback_exact_link():
    import tempfile
    import types
    import media_download as md

    exact_url = ("https://www.instagram.com/stories/parvizam_org/"
                 "4062674652187708204/")

    class FailingYDL:
        def __init__(self, options):
            self.options = options
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def extract_info(self, url, download=False):
            raise Exception("You need to log in to access this content")

    original_module = sys.modules.get("yt_dlp")
    original_json = md._http_get_json
    original_binary = md._download_binary_file
    original_audio = md._extract_audio
    original_probe = md._probe_height
    sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=FailingYDL)
    calls = []

    def fake_json(url):
        calls.append(url)
        if "web_profile_info" in url:
            assert "username=parvizam_org" in url
            return {"data": {"user": {"id": "12345",
                                      "is_private": False}}}
        assert "feed/reels_media" in url and "reel_ids=12345" in url
        return {"reels": {"12345": {"items": [
            {"pk": "999", "user": {"username": "parvizam_org"},
             "video_versions": [{
                 "url": "https://scontent.cdninstagram.com/other.mp4",
                 "width": 720, "height": 1280}]},
            {"pk": 4062674652187708204,
             "user": {"username": "parvizam_org"},
             "caption": {"text": "متن استوری"},
             "video_versions": [
                 {"url": "https://scontent.cdninstagram.com/low.mp4",
                  "width": 405, "height": 720},
                 {"url": "https://scontent.cdninstagram.com/high.mp4",
                  "width": 1080, "height": 1920}]}]}}}

    downloaded = []
    def fake_binary(url, target):
        downloaded.append(url)
        target.write_bytes(b"video")
        return target

    def fake_audio(video, outdir, *, title, performer, index):
        path = outdir / "story.mp3"
        path.write_bytes(b"audio")
        return path

    md._http_get_json = fake_json
    md._download_binary_file = fake_binary
    md._extract_audio = fake_audio
    md._probe_height = lambda path: 1920 if "1920" in path.name else 720
    try:
        with tempfile.TemporaryDirectory() as workdir:
            result = md._download_sync(exact_url, workdir)
            assert result["uploader"] == "parvizam_org"
            assert result["description"] == "متن استوری"
            assert result["media_type"] == "استوری ویدیو"
            assert [v["quality"] for v in result["variants"]] == ["1920p"]
            assert len(result["audios"]) == 1
            assert downloaded == [
                "https://scontent.cdninstagram.com/high.mp4"]
            assert len(calls) == 2
    finally:
        md._http_get_json = original_json
        md._download_binary_file = original_binary
        md._extract_audio = original_audio
        md._probe_height = original_probe
        if original_module is None:
            sys.modules.pop("yt_dlp", None)
        else:
            sys.modules["yt_dlp"] = original_module


def test_story_socialtap_exact_link():
    import io
    import json as json_module
    import tempfile
    import media_download as md

    exact_url = ("https://www.instagram.com/stories/parvizam_org/"
                 "4062674652187708204/")
    payload = {"data": {
        "platform": "instagram", "platform_type": "story",
        "id": "4062674652187708204", "type": "video", "text": None,
        "author": {"username": "parvizam_org"},
        "media": [{
            "type": "video",
            "url": "https://scontent.cdninstagram.com/story.mp4",
            "width": 640, "height": 1136}]}}

    class Response(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def geturl(self):
            return "https://socialtap.dev/v1/instagram/story"

    original_urlopen = md.urlopen
    original_binary = md._download_binary_file
    original_audio = md._extract_audio
    original_probe = md._probe_height
    seen = {}

    def fake_urlopen(request, timeout=0):
        seen["url"] = request.full_url
        seen["key"] = request.get_header("X-api-key")
        return Response(json_module.dumps(payload).encode())

    def fake_binary(url, target):
        seen["media"] = url
        target.write_bytes(b"video")
        return target

    def fake_audio(video, outdir, *, title, performer, index):
        path = outdir / "story.mp3"
        path.write_bytes(b"audio")
        return path

    md.urlopen = fake_urlopen
    md._download_binary_file = fake_binary
    md._extract_audio = fake_audio
    md._probe_height = lambda path: 1136
    try:
        with tempfile.TemporaryDirectory() as workdir:
            result = md._socialtap_story_download(
                exact_url, workdir, "parvizam_org")
            assert result["uploader"] == "parvizam_org"
            assert result["media_type"] == "استوری ویدیو"
            assert result["quality"] == "1136p"
            assert len(result["audios"]) == 1
            assert seen["media"].endswith("/story.mp4")
            assert "4062674652187708204" in seen["url"]
        # A different story id or author must never be saved.
        payload["data"]["id"] = "999"
        with tempfile.TemporaryDirectory() as workdir:
            try:
                md._socialtap_story_download(
                    exact_url, workdir, "parvizam_org")
                raise AssertionError("wrong story id must fail")
            except LookupError:
                pass
    finally:
        md.urlopen = original_urlopen
        md._download_binary_file = original_binary
        md._extract_audio = original_audio
        md._probe_height = original_probe


def test_story_fallback_login_classification():
    import tempfile
    import media_download as md
    original_json = md._http_get_json
    original_bytes = md._http_get_bytes
    original_socialtap = md._socialtap_story_download
    md._http_get_json = lambda url: (_ for _ in ()).throw(
        LookupError("login required"))
    md._http_get_bytes = lambda url: (
        b'<html><a href="/accounts/login">Log in</a></html>')
    md._socialtap_story_download = lambda url, workdir, username="": (
        (_ for _ in ()).throw(LookupError("login required")))
    try:
        with tempfile.TemporaryDirectory() as workdir:
            try:
                md._story_fallback_download(
                    "https://www.instagram.com/stories/page/123/", workdir)
                raise AssertionError("login wall must fail")
            except LookupError as exc:
                assert "login required" in str(exc)
                assert is_permanent_error(exc)
    finally:
        md._http_get_json = original_json
        md._http_get_bytes = original_bytes
        md._socialtap_story_download = original_socialtap



def test_tiktok_links():
    video = parse_download_command(
        "دانلود https://www.tiktok.com/@Some.User/video/123456789?is_from_webapp=1")
    assert video == {"source": "tiktok",
                     "url": "https://www.tiktok.com/@some.user/video/123456789"}
    photo = parse_download_command(
        "دانلود https://m.tiktok.com/@user/photo/987654321")
    assert photo["url"].endswith("/@user/photo/987654321")
    for short in ("https://vm.tiktok.com/ZMabc123/",
                  "https://vt.tiktok.com/ZSxyz789/",
                  "https://www.tiktok.com/t/ZMabc123/"):
        parsed = parse_download_command(f"دانلود {short}")
        assert parsed and parsed["source"] == "tiktok", short
    assert parse_download_command(
        "دانلود https://www.tiktok.com/@user") is None
    assert parse_download_command(
        "دانلود https://www.tiktok.com/discover/test") is None


def test_x_links():
    status = parse_download_command(
        "دانلود https://x.com/NASA/status/123456789/photo/1?s=20")
    assert status == {"source": "x",
                      "url": "https://x.com/NASA/status/123456789"}
    twitter = parse_download_command(
        "دانلود https://mobile.twitter.com/user_name/status/987654321/video/1")
    assert twitter["url"] == "https://x.com/user_name/status/987654321"
    bare = parse_download_command("دانلود https://x.com/i/status/555444333")
    assert bare["source"] == "x"
    short = parse_download_command("دانلود https://t.co/AbC123xYz")
    assert short == {"source": "x", "url": "https://t.co/AbC123xYz"}
    assert parse_download_command("دانلود https://x.com/NASA") is None
    assert parse_download_command(
        "دانلود https://x.com/NASA/status/not-a-number") is None


def test_multi_link_batch():
    batch = parse_download_commands(
        "دانلود https://www.instagram.com/reel/ABC123/ "
        "https://www.tiktok.com/@user/video/111222333\n"
        "https://x.com/NASA/status/444555666 "
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ "
        "https://x.com/NASA/status/444555666 https://example.com/nope")
    assert [item["source"] for item in batch["items"]] == [
        "instagram", "tiktok", "x", "youtube"]
    assert batch["duplicates"] == 1
    assert batch["invalid"] == ["https://example.com/nope"]
    reply = parse_download_links_from_text(
        "ببین https://vm.tiktok.com/ZMabc123/ و "
        "https://twitter.com/user/status/123456789")
    assert [item["source"] for item in reply["items"]] == ["tiktok", "x"]
    assert parse_download_commands("سلام https://x.com/a/status/123") is None


def test_quality_options_with_sizes():
    entries = [{
        "duration": 60,
        "formats": [
            {"height": 1080, "vcodec": "avc1", "acodec": "mp4a",
             "filesize": 24_500_000, "tbr": 3200},
            {"height": 720, "vcodec": "avc1", "acodec": "none",
             "filesize_approx": 12_000_000, "tbr": 1600},
            {"height": 720, "vcodec": "none", "acodec": "mp4a",
             "filesize": 1_000_000, "abr": 128},
            {"height": 360, "vcodec": "avc1", "acodec": "mp4a",
             "tbr": 500},
            {"format_id": "download", "format_note": "watermarked",
             "height": 1920, "vcodec": "avc1", "acodec": "aac",
             "filesize": 99_000_000},
        ]}]
    options = quality_options_from_entries(entries)
    assert [o["height"] for o in options] == [1080, 720, 360]
    assert options[0] == {"height": 1080, "bytes": 24_500_000,
                          "approx": False}
    assert options[1]["bytes"] == 13_000_000 and options[1]["approx"]
    assert quality_option_label(options[0]) == "1080p · 23.4 MB"
    assert format_size(12_000_000, True).startswith("حدود ")
    assert format_size(0) == "حجم نامشخص"


def test_tiktok_photo_slideshow_mocked():
    import tempfile
    import types
    import media_download as md

    class FakeYDL:
        def __init__(self, options):
            self.options = options
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def extract_info(self, url, download=False):
            if download:
                outdir = os.path.dirname(self.options["outtmpl"])
                path = os.path.join(outdir, "000-music.mp3")
                with open(path, "wb") as fh:
                    fh.write(b"music")
            return {"entries": [
                {"id": "1", "uploader": "page", "description": "اسلاید",
                 "formats": [{"vcodec": "none", "acodec": "mp3"}],
                 "thumbnails": [{"url": "https://cdn.example/1.jpg",
                                 "width": 1080, "height": 1350}]},
                {"id": "2", "uploader": "page",
                 "formats": [{"vcodec": "none", "acodec": "mp3"}],
                 "thumbnails": [{"url": "https://cdn.example/2.jpg",
                                 "width": 1080, "height": 1350}]}]}

    original_module = sys.modules.get("yt_dlp")
    original_fetch = md._fetch_image_file
    sys.modules["yt_dlp"] = types.SimpleNamespace(YoutubeDL=FakeYDL)
    fetched = []
    def fake_fetch(url, target):
        fetched.append(url)
        target.write_bytes(b"photo")
        return target
    md._fetch_image_file = fake_fetch
    try:
        with tempfile.TemporaryDirectory() as workdir:
            result = md._download_sync(
                "https://www.tiktok.com/@page/photo/123456789", workdir)
            assert fetched == ["https://cdn.example/1.jpg",
                               "https://cdn.example/2.jpg"]
            assert result["media_type"] == "اسلایدشوی عکس"
            assert result["count"] == 2
            assert len(result["audios"]) == 1
    finally:
        md._fetch_image_file = original_fetch
        if original_module is None:
            sys.modules.pop("yt_dlp", None)
        else:
            sys.modules["yt_dlp"] = original_module


def test_x_fallback_multi_media_and_selected_quality():
    import io
    import json as json_module
    import tempfile
    import media_download as md

    payload = {"tweet": {
        "id": "444555666", "text": "متن پست",
        "author": {"screen_name": "NASA", "protected": False},
        "media": {"all": [
            {"type": "photo",
             "url": "https://pbs.twimg.com/media/a.jpg?name=orig",
             "width": 1600, "height": 900},
            {"type": "video", "duration": 10, "width": 1280,
             "height": 720,
             "url": "https://video.twimg.com/vid/1280x720/v.mp4",
             "formats": [
                 {"bitrate": 2000000,
                  "url": "https://video.twimg.com/vid/1280x720/v.mp4"},
                 {"bitrate": 800000,
                  "url": "https://video.twimg.com/vid/640x360/v.mp4"}]},
            {"type": "gif", "duration": 3, "width": 480, "height": 270,
             "url": "https://video.twimg.com/tweet_video/g.mp4",
             "formats": []}]}}}

    class Response(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def geturl(self):
            return "https://api.fxtwitter.com/NASA/status/444555666"

    original_urlopen = md.urlopen
    original_binary = md._download_x_binary
    original_audio = md._extract_audio
    original_probe = md._probe_height
    downloaded = []
    md.urlopen = lambda request, timeout=0: Response(
        json_module.dumps(payload).encode())
    def fake_binary(url, target):
        downloaded.append(url)
        target.write_bytes(b"media")
        return target
    def fake_audio(video, outdir, *, title, performer, index):
        path = outdir / f"audio-{index}.mp3"
        path.write_bytes(b"audio")
        return path
    md._download_x_binary = fake_binary
    md._extract_audio = fake_audio
    md._probe_height = lambda path: 360
    try:
        with tempfile.TemporaryDirectory() as workdir:
            probe = md._probe_x("https://x.com/NASA/status/444555666")
            assert probe["has_video"] and probe["count"] == 3
            assert [o["height"] for o in probe["options"]] == [720, 360]
            result = md._x_fallback_download(
                "https://x.com/NASA/status/444555666", workdir,
                selected_height=360)
            assert result["media_type"] == "چندرسانه‌ای"
            assert result["count"] == 3
            assert result["description"] == "متن پست"
            assert "640x360" in downloaded[1]
            assert len(result["audios"]) == 2
    finally:
        md.urlopen = original_urlopen
        md._download_x_binary = original_binary
        md._extract_audio = original_audio
        md._probe_height = original_probe


def test_tiktok_x_error_and_caption():
    caption = build_caption(
        source="tiktok", url="https://www.tiktok.com/@page/video/123",
        uploader="page", quality="1280p", total_bytes=5 * 1048576,
        media_type="ویدیو", duration=75)
    assert "تیک‌تاک" in caption and "صفحه | page" in caption
    assert "مدت | 1:15" in caption
    x_caption = build_caption(
        source="x", url="https://x.com/NASA/status/123",
        uploader="NASA", quality="720p", media_type="ویدیو")
    assert "ایکس (توییتر)" in x_caption and "حساب | NASA" in x_caption
    assert "خصوصی" in error_text("x", "https://x.com/a/status/123")
    assert is_permanent_error(Exception("This account is protected"))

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
    test_story_photo_and_video_mocked()
    test_story_send_saved_messages_only()
    test_story_anonymous_fallback_exact_link()
    test_story_socialtap_exact_link()
    test_story_fallback_login_classification()
    test_tiktok_links()
    test_x_links()
    test_multi_link_batch()
    test_quality_options_with_sizes()
    test_tiktok_photo_slideshow_mocked()
    test_x_fallback_multi_media_and_selected_quality()
    test_tiktok_x_error_and_caption()
    print("media_download tests passed")

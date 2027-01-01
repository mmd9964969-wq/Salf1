import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from music_search import (
    format_duration, identification_confidence, identification_queries,
    is_full_song_command, normalize_text, parse_music_search_command,
    playlist_lines, rank_results, result_label,
)


def entry(video_id, title, channel, duration=220, views=500000):
    return {"id": video_id, "title": title, "channel": channel,
            "duration": duration, "view_count": views}


def test_parse_persian_english_mixed_queries():
    assert parse_music_search_command("سرچ آهنگ جواد عباسی") == "جواد عباسی"
    assert parse_music_search_command("سرچ آهنگ Adele Hello") == "Adele Hello"
    assert parse_music_search_command(
        "جستجوی آهنگ محسن چاوشی سنگ صبور") == "محسن چاوشی سنگ صبور"
    assert parse_music_search_command("سرچ آهنگ") == ""
    assert parse_music_search_command("سلام سرچ آهنگ جواد") is None
    assert is_full_song_command("ادامه آهنگ")
    assert is_full_song_command("نسخه کامل موزیک")
    assert not is_full_song_command("ادامه بده")


def test_normalization_arabic_persian():
    assert normalize_text("جواد عباسي") == normalize_text("جواد عباسی")
    assert normalize_text("آهنگِ من") == "آهنگ من"


def test_ranking_exact_official_beats_cover_remix_live_shorts():
    results = rank_results("Adele Hello", [
        entry("cover", "Hello - Adele (Cover)", "Some Singer"),
        entry("remix", "Adele - Hello (Remix)", "DJ Mix"),
        entry("live", "Adele - Hello (Live)", "Concert Channel"),
        entry("short", "Adele Hello #shorts", "Clips", duration=35),
        entry("official", "Adele - Hello (Official Audio)",
              "Adele - Topic", duration=295, views=2000000),
    ])
    assert results[0]["id"] == "official"
    assert results[0]["artist"] == "Adele"
    assert results[0]["title"] == "Hello"
    assert results[-1]["id"] == "short"


def test_ranking_persian_artist_any_artist_not_hardcoded():
    results = rank_results("محسن چاوشی سنگ صبور", [
        entry("cover", "سنگ صبور - کاور", "خواننده دیگر"),
        entry("exact", "محسن چاوشی - سنگ صبور", "Mohsen Chavoshi - Topic"),
        entry("other", "محسن چاوشی - آهنگ دیگر", "Mohsen Chavoshi"),
    ])
    assert results[0]["id"] == "exact"
    results_en = rank_results("Ed Sheeran Perfect", [
        entry("karaoke", "Ed Sheeran - Perfect (Karaoke)", "Karaoke"),
        entry("exact2", "Ed Sheeran - Perfect (Official Audio)",
              "Ed Sheeran - Topic", duration=263),
    ])
    assert results_en[0]["id"] == "exact2"


def test_wanted_remix_not_penalised():
    results = rank_results("Adele Hello remix", [
        entry("official", "Adele - Hello (Official Audio)", "Adele - Topic"),
        entry("remix", "Adele - Hello (Remix)", "DJ Channel"),
    ])
    assert results[0]["id"] == "remix"


def test_dedupe_same_recording():
    results = rank_results("Adele Hello", [
        entry("one", "Adele - Hello", "Adele - Topic", duration=295),
        entry("two", "Adele - Hello", "Adele - Topic", duration=296),
    ])
    assert len(results) == 1


def test_identification_queries_and_confidence():
    hints = {"artist": "Adele", "title": "Hello", "filename": "",
             "caption": "", "duration": 40}
    assert identification_queries(hints)[0] == "Adele Hello"
    results = rank_results("Adele Hello", [
        entry("official", "Adele - Hello (Official Audio)",
              "Adele - Topic", duration=295, views=2000000),
        entry("cover", "Hello Cover", "Other"),
    ], source_duration=40)
    assert identification_confidence(hints, results) == "high"
    assert identification_queries(
        {"artist": "", "title": "", "filename": "", "caption": ""}) == []
    assert identification_confidence({}, []) == "none"


def test_playlist_labels_and_duration():
    session = {"results": [
        {"artist": "Adele", "title": "Hello", "channel": "Adele - Topic",
         "duration": 295},
        {"artist": "جواد عباسی", "title": "آهنگ نمونه",
         "channel": "Javad Abbasi", "duration": 245},
    ]}
    lines = playlist_lines(session, 0)
    assert "Hello" in lines[0] and "4:55" in lines[0]
    assert "جواد عباسی" in lines[1]
    assert result_label(0, session["results"][0]).startswith("1. Adele")
    assert format_duration(3661) == "1:01:01"
    assert format_duration(0) == "نامشخص"


def test_playlist_text_is_readable_without_crowded_labels():
    session = {"results": [
        {"artist": "Adele", "title": "Hello", "channel": "Adele - Topic",
         "duration": 295},
    ]}
    lines = playlist_lines(session, 0)
    assert lines == ["1. <b>Hello</b>\nAdele . 4:55 . یوتیوب"]
    assert "خواننده :" not in lines[0]
    assert "مدت :" not in lines[0]
    assert "منبع :" not in lines[0]


def test_music_buttons_live_inside_text_not_external_keyboard():
    main_path = os.path.join(os.path.dirname(__file__), "..", "main.py")
    with open(main_path, encoding="utf-8") as handle:
        source = handle.read()
    playlist = source[source.index("def _music_playlist_text("):
                      source.index("async def _send_music_playlist")]
    assert "rich_button_row(rich_button(" in playlist
    assert "انتخاب آهنگ" in playlist
    assert "صفحه بعد" in playlist
    assert "بستن پلی‌لیست" in playlist
    assert '"reply_markup"' not in playlist
    assert "extract_rich_buttons" not in playlist
    # Every music edit path disables the external inline keyboard.
    assert source.count("external_buttons=False") >= 5


def test_parse_lyrics_command_persian_english():
    from music_search import parse_lyrics_command
    assert parse_lyrics_command(
        "متن آهنگ hello from the other side") == "hello from the other side"
    assert parse_lyrics_command("متن ترانه دلم گرفته") == "دلم گرفته"
    assert parse_lyrics_command("متن آهنگ") == ""
    assert parse_lyrics_command("سلام متن آهنگ") is None


def test_lyrics_overlap_exact_phrase_beats_partial():
    from music_search import _lyrics_overlap
    exact = _lyrics_overlap(
        "hello from the other side",
        "Hello from the other side I must have called")
    partial = _lyrics_overlap(
        "hello from the other side", "hello darkness my old friend")
    assert exact == 100
    assert exact > partial


def test_ydl_options_enable_node_runtime():
    import music_search
    options = music_search._ydl_options()
    if music_search.shutil.which("node"):
        assert options["js_runtimes"]["node"]["path"].endswith("node")


def test_download_falls_back_to_alternative_source(monkeypatch, tmp_path):
    import music_search
    calls = []

    def fake_download(result, workdir):
        calls.append(result["url"])
        if "youtube" in result["url"]:
            raise RuntimeError("Sign in to confirm you are not a bot")
        return {"path": str(tmp_path / "song.mp3"), "title": "Hello",
                "artist": "Adele", "duration": 295,
                "url": result["url"], "source": "soundcloud"}

    monkeypatch.setattr(music_search, "_download_one_sync", fake_download)
    monkeypatch.setattr(
        music_search, "search_sources_sync",
        lambda query, **kw: [{
            "url": "https://soundcloud.com/example/hello",
            "title": "Hello", "artist": "Adele", "duration": 295,
            "source": "soundcloud"}])
    audio = music_search.download_audio_sync(
        {"url": "https://www.youtube.com/watch?v=x", "title": "Hello",
         "artist": "Adele", "duration": 295, "source": "youtube"},
        str(tmp_path))
    assert audio["source"] == "soundcloud"
    assert len(calls) == 2


def test_music_panel_lyrics_guide_and_button_sides():
    main_path = os.path.join(os.path.dirname(__file__), "..", "main.py")
    with open(main_path, encoding="utf-8") as handle:
        source = handle.read()
    page = source[source.index("async def music_search_page"):
                  source.index("def _music_playlist_text")]
    assert "متن آهنگ hello from the other side" in page
    assert "یوتیوب و ساندکلاود و آدیوس" in page
    assert page.index("‹ بازگشت") < page.index("› بستن پنل")
    assert "؛" not in page and "،" not in page


def test_download_skips_youtube_after_bot_check_and_rejects_wrong_song(monkeypatch, tmp_path):
    import music_search
    calls = []
    def fake_download(result, workdir):
        calls.append(result["url"])
        if result.get("source") == "youtube":
            raise RuntimeError("Sign in to confirm you’re not a bot")
        return {"path": str(tmp_path / "song.mp3"), "title": "Hello",
                "artist": "Adele", "duration": 295,
                "url": result["url"], "source": result["source"]}
    monkeypatch.setattr(music_search, "_download_one_sync", fake_download)
    monkeypatch.setattr(music_search, "search_sources_sync", lambda query, **kw: [
        {"url": "https://youtube.com/watch?v=other", "title": "Hello",
         "artist": "Adele", "duration": 295, "source": "youtube", "score": 99},
        {"url": "https://soundcloud.com/x/sledgehammer", "title": "Sledgehammer",
         "artist": "Fifth Harmony", "duration": 200, "source": "soundcloud", "score": 98},
        {"url": "https://audius.co/x/adele-hello", "title": "Adele Hello",
         "artist": "Uploader", "duration": 296, "source": "audius", "score": 90},
    ])
    audio = music_search.download_audio_sync(
        {"url": "https://youtube.com/watch?v=x", "title": "Adele Hello {32Bit 192Khz Wav} Hires Audio",
         "artist": "Guillermo Uploader", "duration": 298, "source": "youtube",
         "canonical_artist": "Adele", "canonical_title": "Hello",
         "canonical_duration": 295}, str(tmp_path))
    assert audio["source"] == "audius"
    assert calls == ["https://youtube.com/watch?v=x", "https://audius.co/x/adele-hello"]


def test_music_error_uses_rich_bot_send_not_raw_divider():
    main_path = os.path.join(os.path.dirname(__file__), "..", "main.py")
    source = open(main_path, encoding="utf-8").read()
    block = source[source.index("error_text = capability_page("):source.index("async def music_loop")]
    assert "await bot_send(" in block
    assert "plain_panel_html(error_text)" in block
    assert "RICH_DIVIDER" not in block

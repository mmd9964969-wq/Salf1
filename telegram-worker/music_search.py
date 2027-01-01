"""«سرچ آهنگ» and reply «ادامه آهنگ» for FarvahrSelf.

Search uses yt-dlp's public YouTube search. Results are ranked for the
exact recording: artist/title token match, official/topic channels and
a normal song duration are rewarded; cover, remix, live, sped/slowed,
nightcore, karaoke, instrumental and Shorts versions are penalised
unless the owner asked for that version. Nothing is invented: when a
replied audio carries no usable metadata, caption or filename, the
caller shows an honest note instead of guessing a song.

Sessions and send jobs persist in Postgres so playlist buttons keep
working after a restart and a selected song is queued, retried and
sent exactly once. Callback data carries only a random session token;
the helper bot binds every button to the session owner.
"""
from __future__ import annotations

import html
import json
import os
import re
import secrets
import shutil
import subprocess
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SEARCH_COMMANDS = ("سرچ آهنگ", "جستجوی آهنگ", "سرچ موزیک", "جستجوی موزیک", "آهنگ")
LYRICS_COMMANDS = ("متن آهنگ", "متن ترانه", "متن موزیک")
FULL_SONG_COMMANDS = {
    "ادامه آهنگ", "نسخه کامل آهنگ", "ادامه موزیک", "نسخه کامل موزیک",
    "کامل آهنگ", "آهنگ کامل",
}
PAGE_SIZE = 5
MAX_RESULTS = 20
SESSION_TTL_HOURS = 24
MAX_AUDIO_BYTES = 1950 * 1024 * 1024

_VERSION_MARKERS = {
    "cover": ("cover", "کاور", "بازخوانی"),
    "remix": ("remix", "ریمیکس", "dj mix", "میکس"),
    "live": ("live", "concert", "اجرای زنده", "کنسرت"),
    "sped": ("sped up", "speed up", "تند شده"),
    "slowed": ("slowed", "slow version", "کند شده"),
    "nightcore": ("nightcore",),
    "karaoke": ("karaoke", "کارائوکه", "بی کلام", "بیکلام"),
    "instrumental": ("instrumental", "piano version", "guitar version"),
    "shorts": ("shorts", "#short"),
    "lyrics_video": ("lyrics video", "lyric video", "متن آهنگ"),
}
_STOPWORDS = {
    "آهنگ", "موزیک", "ترانه", "song", "music", "official", "audio",
    "video", "lyrics", "lyric", "ft", "feat", "featuring", "the", "a",
    "از", "با", "و", "در", "به", "رو", "را", "می", "mp3", "دانلود",
}
_FA_TRANSLIT = {
    "ا": "a", "آ": "a", "ب": "b", "پ": "p", "ت": "t", "ث": "s",
    "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d", "ذ": "z",
    "ر": "r", "ز": "z", "ژ": "zh", "س": "s", "ش": "sh", "ص": "s",
    "ض": "z", "ط": "t", "ظ": "z", "ع": "", "غ": "gh", "ف": "f",
    "ق": "gh", "ک": "k", "گ": "g", "ل": "l", "م": "m", "ن": "n",
    "و": "v", "ه": "h", "ی": "y", "ي": "y", "ك": "k", "ة": "h",
    "ؤ": "o", "ئ": "y", "ء": "",
}


def normalize_text(text: str) -> str:
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = value.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    value = value.replace("‌", " ").replace("ـ", "")
    value = re.sub(r"[\u064b-\u065f\u0670]", "", value)
    value = value.casefold()
    value = re.sub(r"[^\w\s\u0600-\u06ff-]", " ", value, flags=re.UNICODE)
    return " ".join(value.split())


def transliterate(text: str) -> str:
    return "".join(_FA_TRANSLIT.get(ch, ch) for ch in normalize_text(text))


def tokens(text: str) -> list[str]:
    out = []
    for token in normalize_text(text).split():
        if token in _STOPWORDS or len(token) < 2:
            continue
        out.append(token)
        latin = transliterate(token)
        if latin and latin != token and len(latin) >= 2:
            out.append(latin)
    return list(dict.fromkeys(out))


def parse_music_search_command(text: str) -> str | None:
    raw = " ".join(str(text or "").strip().split())
    normalized = normalize_text(raw)
    for command in SEARCH_COMMANDS:
        prefix = normalize_text(command)
        if normalized == prefix:
            return ""
        if normalized.startswith(prefix + " "):
            # Query is the owner's exact words after the command.
            words = raw.split()
            return " ".join(words[len(command.split()):]).strip()[:200]
    return None


def parse_lyrics_command(text: str) -> str | None:
    raw = " ".join(str(text or "").strip().split())
    normalized = normalize_text(raw)
    for command in LYRICS_COMMANDS:
        prefix = normalize_text(command)
        if normalized == prefix:
            return ""
        if normalized.startswith(prefix + " "):
            words = raw.split()
            return " ".join(words[len(command.split()):]).strip()[:500]
    return None


def is_full_song_command(text: str) -> bool:
    return normalize_text(text) in {
        normalize_text(command) for command in FULL_SONG_COMMANDS
    }


def format_duration(seconds: Any) -> str:
    try:
        total = int(float(seconds or 0))
    except (TypeError, ValueError):
        total = 0
    if total <= 0:
        return "نامشخص"
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def clean_title(title: str) -> str:
    value = " ".join(str(title or "").replace("_", " ").split())
    value = re.sub(r"[🎵🎶♪♫]", " ", value)
    value = re.sub(
        r"\s*[\[({](official\s*(music\s*)?(video|audio)|lyrics?|audio|"
        r"video|hd|4k|mp3|[^\])}]{0,40}(?:bit|khz|flac|wav|hires|hi-res)"
        r"[^\])}]{0,40})[\])}]\s*",
        " ", value, flags=re.I)
    value = re.sub(
        r"\b(?:32\s*bit|24\s*bit|16\s*bit|192\s*khz|96\s*khz|"
        r"48\s*khz|44\.1\s*khz|hires|hi-res|flac|wav)\b",
        " ", value, flags=re.I)
    return " ".join(value.split()).strip(" -|_")[:180]


def split_artist_title(title: str, channel: str = "") -> tuple[str, str]:
    clean = clean_title(title)
    for separator in (" - ", " – ", " — ", " | ", ": "):
        if separator in clean:
            left, right = clean.split(separator, 1)
            if left.strip() and right.strip():
                return left.strip()[:100], right.strip()[:140]
    artist = re.sub(r"\s*-\s*topic\s*$", "", str(channel or ""),
                    flags=re.I).strip()
    return artist[:100], clean


def _wanted_versions(query: str) -> set[str]:
    normalized = normalize_text(query)
    return {
        name for name, markers in _VERSION_MARKERS.items()
        if any(normalize_text(marker) in normalized for marker in markers)
    }


def score_result(query: str, entry: dict, *, source_duration: int = 0,
                 preference: float = 0.0) -> float:
    title = str(entry.get("title") or "")
    channel = str(entry.get("channel") or entry.get("uploader") or "")
    haystack = normalize_text(f"{title} {channel}")
    haystack_latin = transliterate(haystack)
    query_norm = normalize_text(query)
    score = float(preference or 0.0)
    if query_norm and query_norm in haystack:
        score += 45
    query_tokens = tokens(query)
    if query_tokens:
        matched = sum(
            1 for token in query_tokens
            if token in haystack or token in haystack_latin)
        score += 55 * matched / len(query_tokens)
        # Every meaningful query word present is the exact-match signal.
        if matched == len(query_tokens):
            score += 20
    channel_norm = normalize_text(channel)
    if channel_norm.endswith("topic") or "official" in haystack:
        score += 18
    if "vevo" in channel_norm:
        score += 14
    if "official audio" in haystack or "audio" in haystack:
        score += 6
    try:
        duration = int(float(entry.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    if 90 <= duration <= 600:
        score += 10
    elif 45 <= duration < 90 or 600 < duration <= 900:
        score += 2
    elif duration and duration < 45:
        score -= 35
    elif duration > 900:
        score -= 25
    if source_duration and duration:
        # A reply snippet is shorter than the full song; a candidate
        # at least as long and in a normal song range fits best.
        if duration >= source_duration:
            score += 8
        if abs(duration - source_duration) <= 20:
            score += 6
    if any(marker in haystack for marker in (
            "32bit", "32 bit", "192khz", "192 khz", "hires", "hi res",
            "flac", "wav", "studio quality")):
        score -= 28
    wanted = _wanted_versions(query)
    for name, markers in _VERSION_MARKERS.items():
        if name in wanted:
            continue
        if any(normalize_text(marker) in haystack for marker in markers):
            score -= 16 if name != "lyrics_video" else 24
    views = entry.get("view_count") or 0
    try:
        views = int(views)
    except (TypeError, ValueError):
        views = 0
    if views >= 1_000_000:
        score += 5
    elif views >= 100_000:
        score += 3
    return score


def rank_results(query: str, entries: list[dict], *,
                 source_duration: int = 0,
                 preferences: dict[str, float] | None = None,
                 limit: int = MAX_RESULTS) -> list[dict]:
    preferences = preferences or {}
    ranked = []
    seen: set[tuple[str, int]] = set()
    for entry in entries or []:
        video_id = str(entry.get("id") or "")
        title = clean_title(str(entry.get("title") or ""))
        if not video_id or not title:
            continue
        try:
            duration = int(float(entry.get("duration") or 0))
        except (TypeError, ValueError):
            duration = 0
        dedupe_key = (normalize_text(title), duration // 15 if duration else 0)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        channel = str(entry.get("channel") or entry.get("uploader") or "")
        artist, song_title = split_artist_title(title, channel)
        item = {
            "id": video_id,
            "title": song_title or title,
            "artist": artist,
            "channel": channel,
            "duration": duration,
            "url": str(entry.get("url") or
                       f"https://www.youtube.com/watch?v={video_id}"),
            "thumbnail": str(entry.get("thumbnail") or ""),
            "source": str(entry.get("source") or "youtube"),
            "canonical_artist": str(entry.get("canonical_artist") or ""),
            "canonical_title": str(entry.get("canonical_title") or ""),
            "canonical_duration": int(float(
                entry.get("canonical_duration") or 0)),
            "stream_url": str(entry.get("stream_url") or ""),
            "view_count": int(entry.get("view_count") or 0)
            if str(entry.get("view_count") or "").isdigit() else 0,
        }
        item["score"] = round((8 if item["source"] == "youtube" else 0) + score_result(
            query, entry, source_duration=source_duration,
            preference=preferences.get(normalize_text(channel), 0.0)), 2)
        ranked.append(item)
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[:limit]


def _ydl_options(**extra) -> dict:
    """yt-dlp options with the Node runtime already in the image.

    Plain ``pip install yt-dlp`` omits yt-dlp-ejs and yt-dlp enables
    only Deno by default. The image has Node 22 but no Deno, so
    YouTube JS challenges were unsolved and formats could vanish on
    the server even though flat search still returned a playlist.
    """
    options = {
        "quiet": True, "no_warnings": True, "noprogress": True,
        "socket_timeout": 30, "retries": 3,
    }
    node = shutil.which("node")
    if node:
        options["js_runtimes"] = {"node": {"path": node}}
    options.update(extra)
    return options


def _search_entries(search: str, source: str, limit: int) -> list[dict]:
    from yt_dlp import YoutubeDL
    options = _ydl_options(
        extract_flat="in_playlist", skip_download=True, ignoreerrors=True)
    entries = []
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(search, download=False)
    for entry in (info or {}).get("entries") or []:
        if not entry:
            continue
        item = dict(entry)
        item["source"] = source
        if source == "soundcloud":
            item["url"] = str(item.get("url") or item.get("webpage_url") or "")
            item["channel"] = str(item.get("uploader") or item.get("channel") or "")
        entries.append(item)
    return entries


def _search_audius_sync(query: str, limit: int = 20) -> list[dict]:
    """Audius public search. Its stream endpoint is a third source
    when YouTube bot-checks the server IP and SoundCloud only has a
    preview. No account or key is used."""
    url = "https://discoveryprovider.audius.co/v1/tracks/search?" + \
        urllib.parse.urlencode({"query": query, "app_name": "FarvahrSelf"})
    request = urllib.request.Request(
        url, headers={"User-Agent": "FarvahrSelf/1.0 music search"})
    with urllib.request.urlopen(request, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8", "replace"))
    entries = []
    for item in (payload.get("data") or [])[:limit]:
        track_id = str(item.get("id") or "")
        title = clean_title(str(item.get("title") or ""))
        user = item.get("user") or {}
        handle = str(user.get("handle") or "")
        slug = str(item.get("slug") or "")
        if not track_id or not title:
            continue
        entries.append({
            "id": track_id, "title": title,
            "channel": str(user.get("name") or handle),
            "uploader": handle,
            "duration": int(float(item.get("duration") or 0)),
            "url": f"https://audius.co/{handle}/{slug}" if handle and slug else "",
            "stream_url": (
                "https://discoveryprovider.audius.co/v1/tracks/"
                f"{urllib.parse.quote(track_id)}/stream?app_name=FarvahrSelf"),
            "thumbnail": "", "source": "audius",
            "view_count": int(item.get("play_count") or 0),
        })
    return entries


def search_sources_sync(query: str, *, source_duration: int = 0,
                        preferences: dict[str, float] | None = None,
                        limit: int = MAX_RESULTS) -> list[dict]:
    """YouTube first, SoundCloud as a real second source.

    One source failing (for example YouTube rejecting the datacenter
    IP) must not empty the playlist or make every download fail.
    """
    clean_query = " ".join(str(query or "").split())[:200]
    if not clean_query:
        return []
    wanted = _wanted_versions(clean_query)
    searches = [(f"ytsearch{max(limit, 20)}:{clean_query}", "youtube")]
    if not wanted:
        searches.append(
            (f"ytsearch{max(limit, 20)}:{clean_query} official audio",
             "youtube"))
    searches.append((f"scsearch{max(limit, 20)}:{clean_query}",
                     "soundcloud"))
    entries: list[dict] = []
    seen: set[tuple[str, str]] = set()
    errors = []
    for search, source in searches:
        try:
            found = _search_entries(search, source, limit)
        except Exception as exc:  # keep the other source alive
            errors.append(exc)
            continue
        for entry in found:
            key = (source, str(entry.get("id") or entry.get("url") or ""))
            if key[1] and key not in seen:
                seen.add(key)
                entries.append(entry)
    try:
        entries.extend(_search_audius_sync(clean_query, max(limit, 20)))
    except Exception as exc:
        errors.append(exc)
    if not entries and errors:
        raise errors[-1]
    return rank_results(
        clean_query, entries, source_duration=source_duration,
        preferences=preferences, limit=limit)


def search_youtube_sync(query: str, **kwargs) -> list[dict]:
    """Backward-compatible name; now searches every music source."""
    return search_sources_sync(query, **kwargs)


def _lyrics_overlap(query: str, lyrics: str) -> float:
    query_norm = normalize_text(query)
    lyrics_norm = normalize_text(lyrics)
    if not query_norm or not lyrics_norm:
        return 0.0
    if query_norm in lyrics_norm:
        return 100.0
    query_tokens = tokens(query)
    if not query_tokens:
        return 0.0
    matched = sum(1 for token in query_tokens if token in lyrics_norm)
    score = 70 * matched / len(query_tokens)
    words = query_norm.split()
    for size in (6, 5, 4, 3):
        for index in range(max(0, len(words) - size + 1)):
            if " ".join(words[index:index + size]) in lyrics_norm:
                return score + 30
    return score


def _alternative_matches(wanted: dict, item: dict) -> bool:
    """Same recording check for fallback downloads.

    Prevents a same-channel upload of a different song becoming the
    fallback merely because the selected upload title was messy.
    """
    artist = str(wanted.get("canonical_artist") or wanted.get("artist") or "")
    title = str(wanted.get("canonical_title") or wanted.get("title") or "")
    wanted_tokens = set(tokens(f"{artist} {title}"))
    if not wanted_tokens:
        return False
    haystack = normalize_text(
        f"{item.get('artist') or ''} {item.get('title') or ''} "
        f"{item.get('channel') or ''}")
    haystack_latin = transliterate(haystack)
    matched = sum(1 for token in wanted_tokens
                  if token in haystack or token in haystack_latin)
    if matched / len(wanted_tokens) < 0.6:
        return False
    wanted_duration = int(float(
        wanted.get("canonical_duration") or wanted.get("duration") or 0))
    duration = int(float(item.get("duration") or 0))
    if wanted_duration >= 90 and duration:
        if abs(duration - wanted_duration) > max(60, wanted_duration * 0.3):
            return False
    return True


def lyrics_candidates_sync(lyrics: str) -> list[dict]:
    """Exact lyric matches from LRCLIB, best first, never guessed."""
    clean = " ".join(str(lyrics or "").split())[:500]
    if len(tokens(clean)) < 3:
        return []
    url = "https://lrclib.net/api/search?" + urllib.parse.urlencode(
        {"q": clean})
    request = urllib.request.Request(
        url, headers={"User-Agent": "FarvahrSelf/1.0 music search"})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8", "replace"))
    except Exception:
        payload = []
    candidates = []
    seen = set()
    for item in payload if isinstance(payload, list) else []:
        artist = str(item.get("artistName") or "").strip()
        title = str(item.get("trackName") or item.get("name") or "").strip()
        plain = str(item.get("plainLyrics") or "")
        if not artist or not title or not plain:
            continue
        score = _lyrics_overlap(clean, plain)
        key = (normalize_text(artist), normalize_text(title))
        if score < 45 or key in seen:
            continue
        seen.add(key)
        candidates.append({
            "artist": artist, "title": title, "score": round(score, 2),
            "duration": int(float(item.get("duration") or 0)),
        })
    # Deezer suggest (through lyrics.ovh) knows the famous recording
    # behind a lyric fragment even when LRCLIB only has a cover.
    try:
        suggest_url = "https://api.lyrics.ovh/suggest/" + urllib.parse.quote(clean)
        suggest_request = urllib.request.Request(
            suggest_url, headers={"User-Agent": "FarvahrSelf/1.0 music search"})
        with urllib.request.urlopen(suggest_request, timeout=25) as response:
            suggest = json.loads(response.read().decode("utf-8", "replace"))
        for rank, item in enumerate((suggest.get("data") or [])[:5]):
            artist = str((item.get("artist") or {}).get("name") or "").strip()
            title = str(item.get("title") or "").strip()
            if not artist or not title:
                continue
            title_tokens = tokens(title)
            lyric_norm = normalize_text(clean)
            if title_tokens and not any(
                    token in lyric_norm for token in title_tokens):
                continue
            score = 108 - rank * 8
            key = (normalize_text(artist), normalize_text(title))
            existing = next((c for c in candidates
                             if (normalize_text(c["artist"]),
                                 normalize_text(c["title"])) == key), None)
            if existing:
                existing["score"] = max(existing["score"], score)
            else:
                candidates.append({
                    "artist": artist, "title": title, "score": score,
                    "duration": int(float(item.get("duration") or 0))})
    except Exception:
        pass
    candidates.sort(key=lambda item: item["score"], reverse=True)
    return candidates[:5]


def search_lyrics_sync(lyrics: str, *,
                       preferences: dict[str, float] | None = None,
                       limit: int = MAX_RESULTS) -> tuple[list[dict], str, str]:
    """Playlist for a lyric fragment with an honest confidence label."""
    clean = " ".join(str(lyrics or "").split())[:500]
    candidates = []
    try:
        candidates = lyrics_candidates_sync(clean)
    except Exception:
        candidates = []
    results: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(found, boost=0.0):
        for item in found:
            key = (str(item.get("source") or ""), str(item.get("id") or ""))
            if key in seen:
                continue
            seen.add(key)
            item = dict(item)
            item["score"] = round(float(item.get("score") or 0) + boost, 2)
            results.append(item)

    for index, candidate in enumerate(candidates[:3]):
        try:
            found = search_sources_sync(
                f"{candidate['artist']} {candidate['title']}",
                source_duration=int(candidate.get("duration") or 0),
                preferences=preferences, limit=limit)
            for item in found:
                item["canonical_artist"] = candidate["artist"]
                item["canonical_title"] = candidate["title"]
                item["canonical_duration"] = int(
                    candidate.get("duration") or 0)
                # Display the identified recording, not an uploader
                # channel or a quality-junk upload title.
                if _alternative_matches(candidate, item):
                    item["artist"] = candidate["artist"]
                    item["title"] = candidate["title"]
            add(found, boost=max(0.0, candidate["score"] - index * 12))
        except Exception:
            continue
    if not candidates:
        # Quoted lyric search on the audio sources themselves.
        try:
            add(search_sources_sync(
                f'"{clean}" lyrics', preferences=preferences, limit=limit))
        except Exception:
            pass
    results.sort(key=lambda item: float(item.get("score") or 0), reverse=True)
    results = results[:limit]
    if candidates and candidates[0]["score"] >= 85 and (
            len(candidates) == 1
            or candidates[0]["score"] - candidates[1]["score"] >= 15):
        confidence = "high"
    elif candidates:
        confidence = "medium"
    else:
        confidence = "low"
    label = ""
    if candidates:
        label = f"{candidates[0]['artist']} . {candidates[0]['title']}"
    return results, confidence, label


def identification_queries(hints: dict) -> list[str]:
    """Search phrases from replied-media metadata, best first."""
    title = clean_title(str(hints.get("title") or ""))
    artist = " ".join(str(hints.get("artist") or "").split())
    filename = clean_title(
        Path(str(hints.get("filename") or "")).stem.replace("_", " ")
        .replace("-", " - "))
    caption = " ".join(str(hints.get("caption") or "").split())[:160]
    queries = []
    if artist and title:
        queries.append(f"{artist} {title}")
    if title:
        queries.append(title)
    if filename and normalize_text(filename) not in {
            normalize_text(q) for q in queries}:
        queries.append(filename)
    if caption and len(tokens(caption)) >= 3:
        queries.append(caption)
    return [q for q in queries if len(tokens(q)) >= 1][:3]


def identification_confidence(hints: dict, results: list[dict]) -> str:
    """high only with real metadata and a clear exact-match winner."""
    if not results:
        return "none"
    has_artist_title = bool(hints.get("artist") and hints.get("title"))
    top = float(results[0].get("score") or 0)
    second = float(results[1].get("score") or 0) if len(results) > 1 else 0
    if has_artist_title and top >= 95 and top - second >= 12:
        return "high"
    if top >= 80:
        return "medium"
    return "low"


def extract_audio_tags_sync(path: str) -> dict:
    """Title/artist/duration embedded in a replied audio file."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe or not path or not os.path.isfile(path):
        return {}
    try:
        done = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-show_format", str(path)],
            capture_output=True, text=True, timeout=60)
        payload = json.loads(done.stdout or "{}")
    except Exception:
        return {}
    fmt = payload.get("format") or {}
    tags = {str(k).casefold(): str(v) for k, v in (fmt.get("tags") or {}).items()}
    try:
        duration = int(float(fmt.get("duration") or 0))
    except (TypeError, ValueError):
        duration = 0
    return {
        "title": tags.get("title", ""),
        "artist": tags.get("artist") or tags.get("album_artist", ""),
        "duration": duration,
    }


def _download_audius_sync(result: dict, workdir: str) -> dict:
    os.makedirs(workdir, exist_ok=True)
    raw = Path(workdir) / "audius-source.mp3"
    request = urllib.request.Request(
        str(result["stream_url"]),
        headers={"User-Agent": "FarvahrSelf/1.0 music search"})
    total = 0
    with urllib.request.urlopen(request, timeout=120) as response, \
            raw.open("wb") as handle:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_AUDIO_BYTES:
                raise LookupError("music_audio_too_large")
            handle.write(chunk)
    if total <= 0:
        raise LookupError("music_audio_unavailable")
    tags = extract_audio_tags_sync(str(raw))
    actual_duration = int(tags.get("duration") or 0)
    expected = int(float(result.get("canonical_duration") or
                         result.get("duration") or 0))
    if expected >= 90 and actual_duration and actual_duration < expected * 0.6:
        raise LookupError("music_preview_only")
    return {
        "path": str(raw), "bytes": total, "thumb": "",
        "title": str(result.get("canonical_title") or result.get("title") or ""),
        "artist": str(result.get("canonical_artist") or result.get("artist") or ""),
        "duration": actual_duration or expected,
        "url": str(result.get("url") or ""),
        "channel": str(result.get("channel") or ""), "source": "audius",
    }


def _download_one_sync(result: dict, workdir: str) -> dict:
    from yt_dlp import YoutubeDL

    url = str(result.get("url") or "")
    if not url and not result.get("stream_url"):
        raise LookupError("music_url_missing")
    if result.get("source") == "audius" and result.get("stream_url"):
        return _download_audius_sync(result, workdir)
    options = _ydl_options(
        format="bestaudio[filesize<1900M]/bestaudio/best",
        outtmpl=os.path.join(workdir, "%(id)s.%(ext)s"),
        noplaylist=True, restrictfilenames=True,
        retries=5, fragment_retries=5,
        max_filesize=MAX_AUDIO_BYTES,
        writethumbnail=True,
        postprocessors=[
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3",
             "preferredquality": "320"},
            {"key": "FFmpegMetadata"},
        ],
    )
    with YoutubeDL(options) as ydl:
        info = ydl.extract_info(url, download=True) or {}
    if "preview" in str(info.get("format_id") or "").casefold():
        raise LookupError("music_preview_only")
    mp3s = sorted(
        (p for p in Path(workdir).rglob("*.mp3")
         if p.is_file() and p.stat().st_size > 0),
        key=lambda p: p.stat().st_size, reverse=True)
    if not mp3s:
        raise LookupError("music_audio_unavailable")
    audio = mp3s[0]
    tags = extract_audio_tags_sync(str(audio))
    actual_duration = int(tags.get("duration") or 0)
    expected = int(float(result.get("duration") or 0))
    if expected >= 90 and actual_duration and actual_duration < expected * 0.6:
        raise LookupError("music_preview_only")
    thumb = None
    for candidate in sorted(Path(workdir).rglob("*")):
        if candidate.is_file() and candidate.suffix.lower() in {
                ".jpg", ".jpeg", ".png", ".webp"}:
            thumb = candidate
            break
    if thumb is not None and thumb.suffix.lower() != ".jpg":
        converted = Path(workdir) / "cover.jpg"
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            done = subprocess.run(
                [ffmpeg, "-y", "-v", "error", "-i", str(thumb),
                 "-vf", "scale='min(640,iw)':-2", str(converted)],
                capture_output=True, timeout=120)
            if done.returncode == 0 and converted.is_file():
                thumb = converted
    title = clean_title(str(result.get("canonical_title") or
                            info.get("track") or result.get("title") or
                            info.get("title") or ""))
    artist = str(result.get("canonical_artist") or info.get("artist") or
                 result.get("artist") or result.get("channel") or
                 info.get("uploader") or "")
    artist, title = split_artist_title(title, artist) \
        if not result.get("artist") else (artist, title)
    duration = actual_duration or int(float(
        info.get("duration") or result.get("duration") or 0))
    return {
        "path": str(audio), "bytes": audio.stat().st_size,
        "thumb": str(thumb) if thumb else "",
        "title": title, "artist": artist, "duration": duration,
        "url": url, "channel": str(info.get("channel") or
                                   result.get("channel") or ""),
        "source": str(result.get("source") or "youtube"),
    }


def download_audio_sync(result: dict, workdir: str) -> dict:
    """Selected song, then the same recording from another source.

    YouTube bot-checks datacenter IPs. Once that happens every other
    YouTube upload will fail the same way, so fallback goes straight
    to SoundCloud and Audius and only exact artist/title/duration
    matches are tried. A same-channel different song is rejected.
    """
    attempts = [result]
    seen_urls = {str(result.get("url") or "")}
    last_error: Exception | None = None
    youtube_blocked = False
    alternatives_loaded = False
    index = 0
    while index < len(attempts):
        candidate = attempts[index]
        if youtube_blocked and candidate.get("source") == "youtube":
            index += 1
            continue
        attempt_dir = os.path.join(workdir, f"attempt-{index}")
        os.makedirs(attempt_dir, exist_ok=True)
        try:
            return _download_one_sync(candidate, attempt_dir)
        except Exception as exc:
            last_error = exc
            detail = str(exc).casefold()
            if candidate.get("source") == "youtube" and any(marker in detail for marker in (
                    "sign in to confirm", "not a bot", "bot-check",
                    "confirm you’re not a bot", "confirm you're not a bot")):
                youtube_blocked = True
        if not alternatives_loaded:
            alternatives_loaded = True
            artist = str(result.get("canonical_artist") or
                         result.get("artist") or "")
            title = clean_title(str(result.get("canonical_title") or
                                    result.get("title") or ""))
            # If artist is really an uploader channel and the title
            # already carries artist + song, search the clean title.
            query = title if normalize_text(artist) in normalize_text(title) \
                else " ".join(part for part in (artist, title) if part).strip()
            if query:
                try:
                    found = search_sources_sync(
                        query,
                        source_duration=int(float(
                            result.get("canonical_duration") or
                            result.get("duration") or 0)),
                        limit=20)
                except Exception as exc:
                    last_error = exc
                    found = []
                exact = [item for item in found
                         if _alternative_matches(result, item)]
                # Non-YouTube first: it is the useful fallback when
                # the selected source is blocked or preview-only.
                exact.sort(key=lambda item: (
                    0 if item.get("source") == "soundcloud" else
                    1 if item.get("source") == "audius" else 2,
                    -float(item.get("score") or 0)))
                for alternative in exact:
                    url = str(alternative.get("url") or "")
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        alternative = dict(alternative)
                        for key in ("canonical_artist", "canonical_title",
                                    "canonical_duration"):
                            if result.get(key):
                                alternative[key] = result[key]
                        attempts.append(alternative)
                    if len(attempts) >= 10:
                        break
        index += 1
    raise LookupError(
        f"music_download_failed:{type(last_error).__name__}:"
        f"{str(last_error)[:300]}") from last_error

def result_label(index: int, item: dict) -> str:
    artist = str(item.get("artist") or "").strip()
    title = str(item.get("title") or "").strip()
    name = f"{artist} - {title}" if artist and artist != title else title
    return f"{index + 1}. {name[:70]} . {format_duration(item.get('duration'))}"


def playlist_lines(session: dict, page: int) -> list[str]:
    """Readable result blocks: bold title, then one clean detail line.

    No ``label : value`` rows here: the rich-message renderer turns those
    into a crowded table. Artist, duration and source stay on a single
    secondary line under the prominent numbered title.
    """
    results = session.get("results") or []
    start = page * PAGE_SIZE
    lines = []
    for offset, item in enumerate(results[start:start + PAGE_SIZE]):
        index = start + offset
        artist = str(item.get("artist") or "خواننده نامشخص").strip()
        title = str(item.get("title") or "بدون عنوان").strip()
        channel = str(item.get("channel") or "").strip()
        source = {"youtube": "یوتیوب", "soundcloud": "ساندکلاود", "audius": "آدیوس"}.get(
            str(item.get("source") or "youtube"), "")
        details = [artist, format_duration(item.get("duration"))]
        # Source only when it adds information beyond the artist name.
        channel_key = normalize_text(channel).replace("-", " ")
        channel_key = " ".join(channel_key.split())
        artist_key = normalize_text(artist).replace("-", " ")
        artist_key = " ".join(artist_key.split())
        if channel and channel_key not in {artist_key, artist_key + " topic"}:
            details.append(channel)
        if source:
            details.append(source)
        lines.append(
            f"{index + 1}. <b>{html.escape(title)}</b>\n"
            + " . ".join(html.escape(part) for part in details if part))
    return lines


# --- persistent sessions, jobs and learned channel preference ------------

async def init_music_tables(pool) -> None:
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_music_sessions (
            token text primary key,
            customer_id bigint not null,
            kind text not null default 'search',
            query text not null default '',
            results jsonb not null default '[]'::jsonb,
            destination_chat_id bigint not null,
            destination_type text not null default 'private',
            page integer not null default 0,
            status text not null default 'open',
            note text not null default '',
            inline_message_id text,
            source_duration integer not null default 0,
            confidence text not null default '',
            created_at timestamptz not null default now(),
            expires_at timestamptz not null
                default now() + interval '24 hours'
        );
        create index if not exists idx_salf1_music_sessions_owner
            on salf1_music_sessions (customer_id, created_at desc);
        create table if not exists salf1_music_jobs (
            id bigserial primary key,
            session_token text not null,
            customer_id bigint not null,
            result_index integer not null,
            result jsonb not null,
            destination_chat_id bigint not null,
            destination_type text not null default 'private',
            status text not null default 'pending'
                check (status in ('pending','processing','sent','failed')),
            attempts integer not null default 0,
            next_attempt_at timestamptz not null default now(),
            sent_chat_id bigint,
            sent_message_id bigint,
            last_error text,
            created_at timestamptz not null default now(),
            updated_at timestamptz not null default now(),
            unique (session_token, result_index)
        );
        create index if not exists idx_salf1_music_jobs_due
            on salf1_music_jobs (status, next_attempt_at);
        create table if not exists salf1_music_preferences (
            customer_id bigint not null,
            channel_key text not null,
            picks integer not null default 0,
            updated_at timestamptz not null default now(),
            primary key (customer_id, channel_key)
        );
    """)
    await pool.execute(
        "delete from salf1_music_sessions where expires_at < now() "
        "- interval '7 days'")
    await pool.execute(
        "delete from salf1_music_jobs where status in ('sent','failed') "
        "and updated_at < now() - interval '30 days'")


def _session_dict(row) -> dict | None:
    if row is None:
        return None
    session = dict(row)
    results = session.get("results")
    if isinstance(results, str):
        try:
            results = json.loads(results)
        except Exception:
            results = []
    session["results"] = results or []
    return session


async def create_music_session(pool, *, customer_id: int, kind: str,
                               query: str, results: list[dict],
                               destination_chat_id: int,
                               destination_type: str,
                               note: str = "", source_duration: int = 0,
                               confidence: str = "") -> dict:
    token = secrets.token_hex(8)
    session = {
        "token": token, "customer_id": int(customer_id), "kind": kind,
        "query": query, "results": results,
        "destination_chat_id": int(destination_chat_id),
        "destination_type": destination_type, "page": 0,
        "status": "open", "note": note, "inline_message_id": None,
        "source_duration": int(source_duration or 0),
        "confidence": confidence,
    }
    if pool is not None:
        await pool.execute("""
            insert into salf1_music_sessions
                (token, customer_id, kind, query, results,
                 destination_chat_id, destination_type, note,
                 source_duration, confidence)
            values ($1,$2,$3,$4,$5::jsonb,$6,$7,$8,$9,$10)
        """, token, int(customer_id), kind, query,
            json.dumps(results, ensure_ascii=False),
            int(destination_chat_id), destination_type, note,
            int(source_duration or 0), confidence)
    return session


async def get_music_session(pool, token: str) -> dict | None:
    if pool is None or not re.fullmatch(r"[0-9a-f]{16}", str(token or "")):
        return None
    row = await pool.fetchrow("""
        select * from salf1_music_sessions
        where token=$1 and expires_at > now()
    """, token)
    return _session_dict(row)


async def update_music_session(pool, token: str, **fields) -> None:
    if pool is None or not fields:
        return
    allowed = {"page", "status", "note", "inline_message_id"}
    items = [(k, v) for k, v in fields.items() if k in allowed]
    if not items:
        return
    assignments = ", ".join(
        f"{key}=${index + 2}" for index, (key, _v) in enumerate(items))
    await pool.execute(
        f"update salf1_music_sessions set {assignments} where token=$1",
        token, *[value for _key, value in items])


async def enqueue_music_job(pool, session: dict, result_index: int):
    results = session.get("results") or []
    if result_index < 0 or result_index >= len(results):
        return None
    result = results[result_index]
    if pool is None:
        return {
            "id": 0, "session_token": session["token"],
            "customer_id": int(session["customer_id"]),
            "result_index": result_index, "result": result,
            "destination_chat_id": int(session["destination_chat_id"]),
            "destination_type": session["destination_type"],
            "attempts": 1,
        }
    row = await pool.fetchrow("""
        insert into salf1_music_jobs
            (session_token, customer_id, result_index, result,
             destination_chat_id, destination_type)
        values ($1,$2,$3,$4::jsonb,$5,$6)
        on conflict (session_token, result_index) do update
            set status='pending', next_attempt_at=now(), updated_at=now()
            where salf1_music_jobs.status='failed'
        returning *
    """, session["token"], int(session["customer_id"]), int(result_index),
        json.dumps(result, ensure_ascii=False),
        int(session["destination_chat_id"]), session["destination_type"])
    if row is None:
        row = await pool.fetchrow("""
            select * from salf1_music_jobs
            where session_token=$1 and result_index=$2
        """, session["token"], int(result_index))
    job = dict(row) if row else None
    if job and isinstance(job.get("result"), str):
        job["result"] = json.loads(job["result"])
    return job


async def claim_music_job(pool, job_id: int):
    if pool is None:
        return None
    row = await pool.fetchrow("""
        update salf1_music_jobs
        set status='processing', attempts=attempts+1, updated_at=now()
        where id=$1 and (status='pending'
            or (status='processing'
                and updated_at < now() - interval '30 minutes'))
        returning *
    """, int(job_id))
    job = dict(row) if row else None
    if job and isinstance(job.get("result"), str):
        job["result"] = json.loads(job["result"])
    return job


async def claim_due_music_jobs(pool, limit: int = 2) -> list[dict]:
    if pool is None:
        return []
    rows = await pool.fetch("""
        update salf1_music_jobs j
        set status='processing', attempts=j.attempts+1, updated_at=now()
        where j.id in (
            select id from salf1_music_jobs
            where (status='pending' and next_attempt_at <= now())
               or (status='processing'
                   and updated_at < now() - interval '30 minutes')
            order by next_attempt_at, created_at limit $1
            for update skip locked)
        returning j.*
    """, int(limit))
    jobs = []
    for row in rows:
        job = dict(row)
        if isinstance(job.get("result"), str):
            job["result"] = json.loads(job["result"])
        jobs.append(job)
    return jobs


async def mark_music_job_sent(pool, job: dict, sent_chat_id: int,
                              sent_message_id: int) -> None:
    if pool is None:
        return
    await pool.execute("""
        update salf1_music_jobs
        set status='sent', sent_chat_id=$2, sent_message_id=$3,
            last_error=null, updated_at=now()
        where id=$1
    """, int(job["id"]), int(sent_chat_id or 0) or None,
        int(sent_message_id or 0) or None)


async def mark_music_job_retry(pool, job: dict, error: str, delay: int,
                               max_attempts: int = 3) -> str:
    if pool is None:
        return "failed"
    status = ("failed" if int(job.get("attempts") or 0) >= max_attempts
              else "pending")
    await pool.execute("""
        update salf1_music_jobs
        set status=$2, last_error=$3,
            next_attempt_at=now() + ($4 * interval '1 second'),
            updated_at=now()
        where id=$1 and status <> 'sent'
    """, int(job["id"]), status, str(error)[:500], max(1, int(delay)))
    return status


async def music_preferences(pool, customer_id: int) -> dict[str, float]:
    if pool is None:
        return {}
    try:
        rows = await pool.fetch("""
            select channel_key, picks from salf1_music_preferences
            where customer_id=$1 order by picks desc limit 50
        """, int(customer_id))
    except Exception:
        return {}
    return {str(r["channel_key"]): min(12.0, int(r["picks"]) * 3.0)
            for r in rows}


async def record_music_pick(pool, customer_id: int, channel: str) -> None:
    if pool is None or not str(channel or "").strip():
        return
    await pool.execute("""
        insert into salf1_music_preferences (customer_id, channel_key, picks)
        values ($1,$2,1)
        on conflict (customer_id, channel_key) do update
            set picks=salf1_music_preferences.picks + 1, updated_at=now()
    """, int(customer_id), normalize_text(channel))


async def music_stats(pool, customer_id: int) -> dict[str, int]:
    stats = {"sent": 0, "failed": 0, "pending": 0}
    if pool is None:
        return stats
    try:
        rows = await pool.fetch("""
            select status, count(*) as n from salf1_music_jobs
            where customer_id=$1 group by status
        """, int(customer_id))
        for row in rows:
            key = str(row["status"])
            if key in ("pending", "processing"):
                stats["pending"] += int(row["n"])
            elif key in stats:
                stats[key] = int(row["n"])
    except Exception:
        pass
    return stats

"""Text translation for SALF1 in 7 languages.

Persian, English, Arabic, Russian, Chinese, Spanish and French.
The owner writes «ترجمه به انگلیسی سلام» or replies to a message with
«ترجمه»; the result replaces the owner's own command message. Nothing
is ever sent automatically and private text is never logged.
Duck-typed / Telethon-free so parsing and chunking are unit-testable.
"""
from __future__ import annotations

import asyncio
import hashlib
import html as _html
import re
import time

MAX_TEXT_LENGTH = 2000
CHUNK_LENGTH = 450
CACHE_TTL_SECONDS = 600
CACHE_MAX = 200

# code -> (Persian name, native name)
LANGUAGES = {
    "fa": ("فارسی", "فارسی"),
    "en": ("انگلیسی", "English"),
    "ar": ("عربی", "العربية"),
    "ru": ("روسی", "Русский"),
    "zh": ("چینی", "中文"),
    "es": ("اسپانیایی", "Español"),
    "fr": ("فرانسوی", "Français"),
}
LANGUAGE_ORDER = ("fa", "en", "ar", "ru", "zh", "es", "fr")

_ALIASES = {
    "فارسی": "fa", "persian": "fa", "farsi": "fa", "fa": "fa",
    "انگلیسی": "en", "english": "en", "en": "en",
    "عربی": "ar", "arabic": "ar", "ar": "ar", "العربية": "ar",
    "روسی": "ru", "russian": "ru", "ru": "ru", "русский": "ru",
    "چینی": "zh", "chinese": "zh", "zh": "zh", "中文": "zh",
    "اسپانیایی": "es", "spanish": "es", "es": "es", "español": "es",
    "فرانسوی": "fr", "french": "fr", "fr": "fr", "français": "fr",
}


def normalize_command(value: str) -> str:
    text = str(value or "").strip().replace("ي", "ی").replace("ك", "ک")
    text = text.replace("‌", " ")
    for fa, en in zip("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"):
        text = text.replace(fa, en)
    return re.sub(r"\s+", " ", text).casefold()


def language_code(value: str) -> str | None:
    return _ALIASES.get(normalize_command(value))


def language_name(code: str) -> str:
    return LANGUAGES.get(code, (code, code))[0]


def parse_command(value: str):
    """Return (action, payload) or None when the text is not ours.

    Actions: translate {target|None, text}, settings, set_default code,
    toggle_original, delete_ask, delete_confirm, help.
    """
    raw = str(value or "").strip()
    text = normalize_command(raw)
    if not text:
        return None
    fixed = {
        "ترجمه": ("translate", {"target": None, "text": ""}),
        "تنظیمات ترجمه": ("settings", None),
        "وضعیت ترجمه": ("settings", None),
        "نمایش متن اصلی در ترجمه": ("toggle_original", None),
        "حذف داده ترجمه": ("delete_ask", None),
        "تأیید حذف داده ترجمه": ("delete_confirm", None),
        "راهنمای ترجمه": ("help", None),
    }
    if text in fixed:
        return fixed[text]
    m = re.match(r"^زبان پیش فرض ترجمه\s+(.+)$", text)
    if m:
        code = language_code(m.group(1))
        if not code:
            raise ValueError("زبان معتبر نیست. یکی از 7 زبان را بنویسید.")
        return ("set_default", code)
    if not (text == "ترجمه" or text.startswith("ترجمه ")):
        return None
    rest_raw = raw[len("ترجمه"):].strip()
    rest = normalize_command(rest_raw)
    # ترجمه به <زبان> [متن]
    m = re.match(r"^به\s+(\S+)(?:\s+(.*))?$", rest, re.S)
    if m:
        code = language_code(m.group(1))
        if not code:
            raise ValueError(
                "زبان مقصد معتبر نیست. فارسی و انگلیسی و عربی و روسی "
                "و چینی و اسپانیایی و فرانسوی پشتیبانی می‌شود.")
        body = ""
        if m.group(2):
            # Recover the original-cased body after «به <lang>».
            parts = rest_raw.split(maxsplit=2)
            body = parts[2].strip() if len(parts) > 2 else ""
        return ("translate", {"target": code, "text": body})
    # ترجمه <زبان> <متن>
    first, _, tail = rest.partition(" ")
    code = language_code(first)
    if code and tail.strip():
        parts = rest_raw.split(maxsplit=1)
        body = parts[1].strip() if len(parts) > 1 else ""
        return ("translate", {"target": code, "text": body})
    if code and not tail.strip():
        return ("translate", {"target": code, "text": ""})
    # ترجمه <متن> with the default target language.
    return ("translate", {"target": None, "text": rest_raw})


def validate_text(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("متن ترجمه خالی است.")
    if len(text) > MAX_TEXT_LENGTH:
        raise ValueError(f"متن ترجمه حداکثر {MAX_TEXT_LENGTH} نویسه باشد.")
    if not re.search(r"[^\W\d_]", text, re.UNICODE):
        raise ValueError("در متن حرفی برای ترجمه پیدا نشد.")
    return text


def detect_language(text: str) -> str | None:
    """Rough script-based guess, only for choosing a sensible target."""
    sample = str(text or "")
    counts = {
        "zh": len(re.findall(r"[一-鿿]", sample)),
        "ru": len(re.findall(r"[Ѐ-ӿ]", sample)),
        "ar": len(re.findall(r"[؀-ۿ]", sample)),
        "en": len(re.findall(r"[A-Za-zÀ-ÿ]", sample)),
    }
    best = max(counts, key=counts.get)
    if counts[best] == 0:
        return None
    if best == "ar" and re.search(r"[پچگژ]", sample):
        return "fa"
    return best


def chunk_text(text: str, limit: int = CHUNK_LENGTH) -> list[str]:
    chunks: list[str] = []
    current = ""
    for line in str(text).split("\n"):
        pieces = [line]
        while len(pieces[-1]) > limit:
            cut = pieces[-1].rfind(" ", 0, limit)
            if cut < limit // 2:
                cut = limit
            pieces[-1], tail = pieces[-1][:cut], pieces[-1][cut:].lstrip()
            pieces.append(tail)
        for piece in pieces:
            candidate = piece if not current else current + "\n" + piece
            if len(candidate) <= limit:
                current = candidate
            else:
                if current:
                    chunks.append(current)
                current = piece
    if current or not chunks:
        chunks.append(current)
    return chunks


_PROTECT = re.compile(r"(https?://\S+|t\.me/\S+|@\w+|\{[^}]+\})")


def protect(text: str):
    saved: list[str] = []

    def repl(match):
        saved.append(match.group(0))
        return f"[[{len(saved) - 1}]]"

    return _PROTECT.sub(repl, text), saved


def restore(text: str, saved: list[str]) -> str:
    def repl(match):
        index = int(match.group(1))
        return saved[index] if index < len(saved) else match.group(0)

    return re.sub(r"\[\[\s*(\d+)\s*\]\]", repl, text)


class TranslationError(Exception):
    pass


_cache: dict[str, tuple[float, dict]] = {}


def _cache_key(text: str, target: str) -> str:
    return hashlib.sha256(f"{target}\0{text}".encode()).hexdigest()


async def _fetch_google(session, chunk: str, target: str):
    url = "https://translate.googleapis.com/translate_a/single"
    params = {"client": "gtx", "sl": "auto", "tl": target,
              "dt": "t", "q": chunk}
    async with session.get(url, params=params) as response:
        if response.status != 200:
            raise TranslationError("google_status")
        data = await response.json(content_type=None)
    segments = data[0] or []
    translated = "".join(seg[0] for seg in segments if seg and seg[0])
    source = data[2] if len(data) > 2 else None
    if not translated.strip():
        raise TranslationError("google_empty")
    return translated, source


async def _fetch_microsoft(session, chunk: str, target: str):
    # Microsoft Edge browser translation endpoint. No key is needed and
    # it is not exhausted by shared datacenter IPs the way the Google
    # and MyMemory free endpoints are. The old Argos public instance
    # no longer resolves, so it was removed from the chain.
    import html as _html

    url = "https://edge.microsoft.com/translate/translatetext"
    async with session.post(url, params={"to": target},
                            json=[chunk]) as response:
        if response.status != 200:
            raise TranslationError("microsoft_status")
        data = await response.json(content_type=None)
    first = data[0] if isinstance(data, list) and data else {}
    translations = first.get("translations") or []
    translated = str(translations[0].get("text") or "") if translations else ""
    translated = _html.unescape(translated)
    if not translated.strip():
        raise TranslationError("microsoft_empty")
    source = (first.get("detectedLanguage") or {}).get("language")
    return translated, source


async def _fetch_mymemory(session, chunk: str, target: str):
    url = "https://api.mymemory.translated.net/get"
    params = {"q": chunk, "langpair": f"autodetect|{target}"}
    async with session.get(url, params=params) as response:
        if response.status != 200:
            raise TranslationError("mymemory_status")
        data = await response.json(content_type=None)
    translated = str((data.get("responseData") or {}).get("translatedText") or "")
    if not translated.strip() or "MYMEMORY WARNING" in translated.upper():
        raise TranslationError("mymemory_empty")
    return translated, None


async def translate_text(text: str, target: str, fetcher=None) -> dict:
    """Translate to one of the 7 languages. Returns text/source/target."""
    if target not in LANGUAGES:
        raise ValueError("زبان مقصد معتبر نیست.")
    clean = validate_text(text)
    key = _cache_key(clean, target)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_TTL_SECONDS:
        return dict(cached[1])
    protected, saved = protect(clean)
    chunks = chunk_text(protected)
    results: list[str] = []
    source = None
    if fetcher is not None:
        for chunk in chunks:
            if not chunk.strip():
                results.append(chunk)
                continue
            translated, found = await fetcher(chunk, target)
            results.append(translated)
            source = source or found
    else:
        from aiohttp import ClientSession, ClientTimeout

        timeout = ClientTimeout(total=12)
        headers = {"User-Agent": "Mozilla/5.0 (compatible; Salf1/1.0)"}
        async with ClientSession(timeout=timeout, headers=headers) as session:
            for chunk in chunks:
                if not chunk.strip():
                    results.append(chunk)
                    continue
                last_error = None
                for fetch in (_fetch_microsoft, _fetch_google,
                              _fetch_mymemory):
                    try:
                        translated, found = await fetch(session, chunk, target)
                        break
                    except Exception as exc:  # limited retry, next service
                        last_error = exc
                        translated, found = None, None
                if translated is None:
                    raise TranslationError(
                        "سرویس ترجمه پاسخ نداد. کمی بعد دوباره تلاش کنید."
                    ) from last_error
                results.append(translated)
                source = source or found
    result = {
        "text": restore("\n".join(results), saved).strip(),
        "source": source if source in LANGUAGES else detect_language(clean),
        "target": target,
    }
    if not result["text"]:
        raise TranslationError("ترجمه خالی برگشت. دوباره تلاش کنید.")
    if len(_cache) >= CACHE_MAX:
        _cache.clear()
    _cache[key] = (time.monotonic(), dict(result))
    return result


def default_settings() -> dict:
    return {"default_target": "fa", "show_original": True,
            "total_count": 0, "today_count": 0}


async def init_translation_tables(pool):
    if pool is None:
        return
    await pool.execute("""
        create table if not exists salf1_translation_settings (
            customer_id bigint primary key,
            default_target text not null default 'fa'
                check (default_target in ('fa','en','ar','ru','zh','es','fr')),
            show_original boolean not null default true,
            total_count integer not null default 0,
            today_count integer not null default 0,
            today_date date,
            updated_at timestamptz not null default now());
    """)


async def get_settings(pool, customer_id):
    settings = default_settings()
    if pool is None:
        return settings
    row = await pool.fetchrow(
        "select default_target, show_original, total_count, today_count, "
        "today_date, current_date as today from salf1_translation_settings "
        "where customer_id=$1", int(customer_id))
    if row:
        settings.update({k: row[k] for k in
                         ("default_target", "show_original", "total_count",
                          "today_count")})
        if row["today_date"] != row["today"]:
            settings["today_count"] = 0
    if settings["default_target"] not in LANGUAGES:
        settings["default_target"] = "fa"
    return settings


async def save_settings(pool, customer_id, settings):
    clean = default_settings()
    clean.update(settings or {})
    if clean["default_target"] not in LANGUAGES:
        clean["default_target"] = "fa"
    if pool is not None:
        await pool.execute("""
            insert into salf1_translation_settings
              (customer_id, default_target, show_original, updated_at)
            values ($1,$2,$3,now())
            on conflict (customer_id) do update set
              default_target=excluded.default_target,
              show_original=excluded.show_original, updated_at=now()
        """, int(customer_id), clean["default_target"],
            bool(clean["show_original"]))
    return clean


async def record_translation(pool, customer_id):
    if pool is None:
        return
    await pool.execute("""
        insert into salf1_translation_settings
          (customer_id, total_count, today_count, today_date, updated_at)
        values ($1,1,1,current_date,now())
        on conflict (customer_id) do update set
          total_count=salf1_translation_settings.total_count+1,
          today_count=case
            when salf1_translation_settings.today_date=current_date
            then salf1_translation_settings.today_count+1 else 1 end,
          today_date=current_date, updated_at=now()
    """, int(customer_id))


async def delete_data(pool, customer_id):
    if pool is None:
        return
    await pool.execute(
        "delete from salf1_translation_settings where customer_id=$1",
        int(customer_id))


def result_lines(original: str, result: dict, show_original: bool,
                 note: str = "", divider: str = "[[RICH_DIVIDER]]") -> list[str]:
    """Rich Message layout, same template family as «مرکز تاریخ».

    Heading, subtitle, مشخصات/مقدار table rows, native divider, then
    the translated text and the original in their own quoted
    sections. Quoting keeps user text verbatim: a line containing
    « : » or « - » inside the translation must never become a table
    row, and raw tags must never reach the user.
    """
    lines = ["<b>« مرکز ترجمه »</b>", "",
             "ترجمه متن به زبان مقصد", ""]
    source = result.get("source")
    if source in LANGUAGES:
        lines.append(f"زبان مبدا : {language_name(source)}")
    lines.append(f"زبان مقصد : {language_name(result['target'])}")
    lines.extend(["", divider, "", "<b>ترجمه</b>", "",
                  f"<blockquote>{_html.escape(result['text'])}</blockquote>"])
    if show_original:
        lines.extend(["", divider, "", "<b>متن اصلی</b>", "",
                      f"<blockquote>{_html.escape(original)}</blockquote>"])
    if note:
        lines.extend(["", _html.escape(note)])
    return lines

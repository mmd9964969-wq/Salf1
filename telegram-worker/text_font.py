"""Instant Telegram text formatting for FarvahrSelf.

The owner writes e.g. «بولد سلام» and the same message is edited in
place with native Telegram entities. Pure parsing/entity building so
tests need no Telethon: entities are returned as (kind, offset, length)
with UTF-16 offsets, and main maps kinds to Telethon classes.
"""
from __future__ import annotations

# command word -> style kind
COMMANDS = {
    "بولد": "bold", "پررنگ": "bold", "bold": "bold",
    "ایتالیک": "italic", "کج": "italic", "italic": "italic",
    "زیرخط": "underline", "زیر خط": "underline", "underline": "underline",
    "خط خورده": "strike", "خط‌خورده": "strike", "strike": "strike",
    "اسپویلر": "spoiler", "پنهان": "spoiler", "spoiler": "spoiler",
    "مونو": "code", "تک فاصله": "code", "تک‌فاصله": "code",
    "کد": "code", "code": "code", "mono": "code",
    "پیش": "pre", "pre": "pre",
    "نقل قول": "quote", "نقل‌قول": "quote", "quote": "quote",
    "نقل قول تاشو": "quote_expandable",
    "نقل‌قول تاشو": "quote_expandable",
    "تدریجی": "gradient", "گرادیان": "gradient", "gradient": "gradient",
    "همه سبک": "all", "همه‌سبک": "all", "all": "all",
    "فونت": "showcase",
}

STYLES = [
    ("bold", "بولد"), ("italic", "ایتالیک"),
    ("underline", "زیرخط"), ("strike", "خط خورده"),
    ("spoiler", "اسپویلر"), ("code", "مونو"),
    ("quote", "نقل قول"), ("quote_expandable", "نقل قول تاشو"),
    ("gradient", "تدریجی"), ("all", "همه سبک"),
]
STYLE_NAMES = dict(STYLES)

GUIDE = (
    "سبک را از همین پنل فعال کنید تا هر متن شما همان ثانیه خودکار با همان سبک ویرایش شود.\n"
    "برای خاموش کردن دکمه خاموش را بزنید.\n"
    "دستور دستی هم هست. متن را با نام سبک بفرستید تا همان پیام فوری ویرایش شود.\n"
    "بولد متن\n"
    "ایتالیک متن\n"
    "زیرخط متن\n"
    "خط خورده متن\n"
    "اسپویلر متن\n"
    "مونو متن\n"
    "نقل قول متن\n"
    "نقل قول تاشو متن\n"
    "تدریجی متن\n"
    "همه سبک متن\n"
    "فونت متن\n"
    "روی یک پیام ریپلای کنید و فقط نام سبک را بنویسید تا متن همان پیام با آن سبک شود."
)


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def parse_command(text: str):
    """(kind, body) or None. Body may be empty for reply form."""
    raw = str(text or "").strip()
    if not raw:
        return None
    lowered = raw.casefold()
    # Longest command first so «نقل قول تاشو» beats «نقل قول».
    for command in sorted(COMMANDS, key=len, reverse=True):
        if lowered == command:
            return COMMANDS[command], ""
        if lowered.startswith(command + " ") or \
                lowered.startswith(command + "\n"):
            body = raw[len(command):].strip()
            return COMMANDS[command], body
    return None


def build_entities(kind: str, text: str):
    """[(kind, utf16_offset, utf16_length)] for the whole text."""
    total = _utf16_len(text)
    if not total:
        return []
    if kind == "showcase":
        return showcase_entities(text)[1]
    if kind == "all":
        return [(k, 0, total) for k in
                ("bold", "italic", "underline", "strike", "spoiler")]
    if kind == "gradient":
        # Telegram has no gradient entity; simulate a gradual build-up
        # in three segments: italic, then bold, then bold+underline.
        # Split on character boundaries, offsets stay UTF-16 exact.
        n = len(text)
        cuts = [0, max(1, n // 3), max(2, (2 * n) // 3), n]
        styles = [("italic",), ("bold",), ("bold", "underline")]
        entities = []
        for i, kinds in enumerate(styles):
            start, end = cuts[i], cuts[i + 1]
            if end <= start:
                continue
            offset = _utf16_len(text[:start])
            length = _utf16_len(text[start:end])
            entities.extend((k, offset, length) for k in kinds)
        return entities
    return [(kind, 0, total)]


def showcase_entities(text: str):
    """All styles, one labelled line each. Returns (message, entities)."""
    styles = [
        ("بولد", "bold"), ("ایتالیک", "italic"),
        ("زیرخط", "underline"), ("خط خورده", "strike"),
        ("اسپویلر", "spoiler"), ("مونو", "code"),
        ("نقل قول", "quote"), ("تدریجی", "gradient"),
        ("همه سبک", "all"),
    ]
    lines, entities, offset = [], [], 0
    for label, kind in styles:
        line = f"{label} : {text}"
        body_start = offset + _utf16_len(f"{label} : ")
        for k, o, length in build_entities(kind, text):
            entities.append((k, body_start + o, length))
        lines.append(line)
        offset += _utf16_len(line) + 1
    return "\n".join(lines), entities


async def init_text_font_tables(pool):
    if pool is None:
        return
    await pool.execute(
        "create table if not exists salf1_text_font_settings("
        "customer_id bigint primary key, style text not null, "
        "updated_at timestamptz not null default now())")


async def get_auto_style(pool, customer_id):
    if pool is None:
        return None
    row = await pool.fetchrow(
        "select style from salf1_text_font_settings where customer_id=$1",
        int(customer_id))
    style = str(row["style"]) if row else ""
    return style if style in STYLE_NAMES else None


async def save_auto_style(pool, customer_id, style):
    if pool is None:
        return
    if style not in STYLE_NAMES:
        await pool.execute(
            "delete from salf1_text_font_settings where customer_id=$1",
            int(customer_id))
        return
    await pool.execute(
        "insert into salf1_text_font_settings(customer_id,style) "
        "values($1,$2) on conflict(customer_id) do update "
        "set style=excluded.style, updated_at=now()",
        int(customer_id), style)

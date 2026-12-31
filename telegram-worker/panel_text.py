"""FarvahrSelf panel text standard.

Menu and panel texts use one punctuation mark only. The full stop.
This module normalizes user facing panel text at render time while
protecting technical content that must stay exact.
"""

from __future__ import annotations

import re

_PERSIAN_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_PROTECTED_RE = re.compile(
    r"(<code>.*?</code>"
    r"|<pre>.*?</pre>"
    r"|<tg-button\b[^>]*>"
    r"|</tg-button>"
    r"|<tg-button-row\b[^>]*>"
    r"|</tg-button-row>"
    r"|<tg-emoji\b[^>]*>.*?</tg-emoji>"
    r"|<a\b[^>]*>"
    r"|</a>"
    r"|https?://[^\s<]+"
    r"|t\.me/[^\s<]+"
    r"|@[A-Za-z0-9_]{3,}"
    r"|\{[A-Za-z_]+\}"
    r"|\[\[[A-Z_]+\]\]"
    r"|\d{1,2}:\d{2}(?::\d{2})?"
    r"|\d+\.\d+"
    r"|-\d{6,}"
    r")",
    re.DOTALL,
)

_TAG_RE = re.compile(r"(<[^>]+>)")


def _clean_segment(segment):
    text = segment.translate(_PERSIAN_DIGITS)
    text = text.replace("ـ", "")
    text = re.sub(r"\s*[،؛؟!]+\s*", ". ", text)
    text = re.sub(r"\s*…\s*", ". ", text)
    text = re.sub(r"\.{2,}", ".", text)
    text = re.sub(r"[«»\"“”„‚]", "", text)
    text = re.sub(r"[\(\)\[\]{}『』「」【】]", "", text)
    text = re.sub(r"\s*[·•|]\s*", " ", text)
    text = re.sub(r"[◈⛂★☆●○■□◆◇]", "", text)
    text = re.sub(r"\s+[-–—]\s+", " ", text)
    text = re.sub(r"(?m)^\s*[-–—]\s+", "", text)
    text = re.sub(r"(?<=[\u0600-\u06FF])\s*/\s*(?=[\u0600-\u06FF])", " یا ", text)
    text = re.sub(r"(?<! ):[ ]+", ". ", text)
    text = re.sub(r"[ ]+:(?! )", ".", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+\.", ".", text)
    text = re.sub(r"\.\s*\.", ".", text)
    return text


def clean_panel_text(text):
    """Normalize one panel page. HTML structure is preserved."""
    source = str(text or "")
    if not source:
        return source
    parts = _PROTECTED_RE.split(source)
    cleaned = []
    for index, part in enumerate(parts):
        if index % 2 == 1:
            cleaned.append(part)
            continue
        nodes = _TAG_RE.split(part)
        cleaned.append(
            "".join(
                node if node.startswith("<") else _clean_segment(node)
                for node in nodes
            )
        )
    return "".join(cleaned)


def clean_button_label(label):
    """Button words fit and carry no punctuation beyond the arrow."""
    text = str(label or "").strip().translate(_PERSIAN_DIGITS)
    arrow = ""
    if text[:1] in {"›", "‹"}:
        arrow = text[0] + " "
        text = text[1:].strip()
    text = _clean_segment(text)
    text = text.replace(". ", " ").rstrip(".").strip()
    text = re.sub(r"\s+", " ", text)
    return (arrow + text).strip()


FORMAL_NAMES = {
    "شاپ جم": "خرید جم",
    "الماس رایگان": "دعوت دوستان",
    "سرچ آهنگ": "جستجوی آهنگ",
    "پاسخ‌گوی خودکار": "پاسخ خودکار گروه",
    "پاسخ خودکار پیوی": "پاسخ خودکار پیام خصوصی",
    "خوشامدگویی و تعامل اعضا": "خوشامدگویی گروه",
    "تگ اعضا": "منشن اعضا",
    "ویدیو گرد": "ویدیوی گرد",
    "حضور پایدار در کال": "حضور در تماس صوتی",
    "آمار کال": "آمار تماس صوتی",
    "اتصال اکانت": "اتصال حساب",
    "وضعیت اکانت": "وضعیت حساب",
    "خروج اکانت": "قطع اتصال حساب",
    "موجودی من": "موجودی",
    "متن هوشمند": "قالب متن ساعت",
    "مرکز ساعت": "ساعت پروفایل",
    "سیستم ساعت": "ساعت پروفایل",
    "مرکز وضعیت حضور": "وضعیت حضور",
    "کانال رسمی": "کانال فروهر سلف",
}

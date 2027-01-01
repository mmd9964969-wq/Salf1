"""Customer guide for FarvahrSelf.

The guide follows the rich-message sample chosen by the owner: a wide
short horizontal banner inside the text, short explanation, then a table whose
cells contain the actual glass buttons.  It covers the customer-facing
capabilities only.  Owner-only features are intentionally absent.
"""
from __future__ import annotations

import html
import os

DEFAULT_POSTER_BASE = "https://farvahrsoroush.go.altare.global/guide-posters"

# callback, title, poster, intro, rows, note
# row = capability, easy command, button label, existing callback
SECTIONS = [
    (
        "guide_start", "شروع و پنل", "start",
        "از اینجا سلف را روشن کنید و به همه بخش‌ها برسید.",
        [
            ("باز کردن پنل", "پنل", "پنل سلف", "panel"),
            ("باز کردن راهنما", "راهنما", "راهنما", "guide"),
            ("روشن کردن سلف", "سلف روشن", "مدیریت سلف", "manage"),
            ("خاموش کردن سلف", "سلف خاموش", "مدیریت سلف", "manage"),
            ("دیدن وضعیت و موجودی", "وضعیت سلف", "حساب من", "panel_account"),
            ("اتصال یا اتصال دوباره حساب", "اتصال حساب", "اتصال حساب", "manage"),
        ],
        "پنل و راهنما در گفتگوی خصوصی و گروه و پیام‌های ذخیره‌شده باز می‌شوند. اگر اتصال قطع شد تنظیمات و موجودی شما حفظ می‌شود و فقط باید دوباره متصل شوید.",
    ),
    (
        "guide_music", "آهنگ", "music",
        "نام آهنگ یا بخشی از متن آن را بنویسید تا نسخه کامل را پیدا کنید.",
        [
            ("جستجوی آهنگ با نام", "آهنگ نام آهنگ", "جستجوی آهنگ", "music_search"),
            ("جستجوی آهنگ با متن", "متن آهنگ بخشی از متن", "جستجوی آهنگ", "music_search"),
            ("ادامه آهنگ روی پیام صوتی", "ادامه آهنگ", "جستجوی آهنگ", "music_search"),
            ("نام رسمی جستجو", "جستجوی آهنگ نام آهنگ", "جستجوی آهنگ", "music_search"),
        ],
        "برای ادامه آهنگ روی ویس یا فایل صوتی ریپلای کنید و بنویسید ادامه آهنگ. از میان نتیجه‌ها نسخه موردنظر را انتخاب کنید تا فایل کامل ارسال شود.",
    ),
    (
        "guide_download", "دانلود و کپی", "download",
        "رسانه و پیام‌های مهم را سریع ذخیره کنید.",
        [
            ("دانلود از لینک", "دانلود لینک", "دانلود رسانه", "download_media"),
            ("کپی پیام با ریپلای", "کپی", "دانلود رسانه", "download_media"),
            ("ذخیره بی‌صدا با ریپلای", "تأیید", "دانلود رسانه", "download_media"),
            ("ساخت ویدیوی گرد با ریپلای", "ویدیوی گرد", "ویدیوی گرد", "video_note"),
            ("حذف پیام با ریپلای", "حذف", "حذف پیام", "delete_reply"),
            ("حذف دوطرفه با ریپلای", "حذف دوطرفه", "حذف پیام", "delete_reply"),
            ("رسانه زمان‌دار", "رسانه زمان‌دار روشن", "رسانه زمان‌دار", "timed_media"),
            ("خاموش کردن رسانه زمان‌دار", "رسانه زمان‌دار خاموش", "رسانه زمان‌دار", "timed_media"),
        ],
        "دانلود برای اینستاگرام و یوتیوب و تیک‌تاک و ایکس است و کیفیت را خودتان انتخاب می‌کنید. چند لینک را هم می‌توانید با هم بفرستید. محتوای خصوصی یا نیازمند ورود دانلود نمی‌شود.",
    ),
    (
        "guide_group", "گروه", "group",
        "خوشامدگویی و پاسخ‌ها و منشن اعضا از اینجا مدیریت می‌شود.",
        [
            ("خوشامدگویی و پیام سنجاق‌شده", "خوشامدگویی", "خوشامدگویی گروه", "member_automation"),
            ("پاسخ خودکار گروه", "پاسخ گروه", "پاسخ خودکار گروه", "auto_reply"),
            ("پاسخ خودکار پیام خصوصی", "پاسخ خصوصی", "پاسخ خودکار خصوصی", "par_main"),
            ("منشن اعضا", "منشن", "منشن اعضا", "tag_members"),
            ("منشن همه اعضا", "تگ همه", "منشن اعضا", "tag_members"),
            ("منشن مدیران", "تگ مدیران", "منشن اعضا", "tag_members"),
            ("توقف منشن", "توقف تگ", "منشن اعضا", "tag_members"),
        ],
        "هر گروه تنظیم جدا دارد. خوشامدگویی فقط برای ورود تازه ارسال می‌شود. منشن با فاصله امن انجام می‌شود تا حساب شما محدود نشود.",
    ),
    (
        "guide_profile", "پروفایل و حضور", "profile",
        "ساعت پروفایل و ساعت کانال و وضعیت حضور را تنظیم کنید.",
        [
            ("ساعت کنار نام پروفایل", "ساعت پروفایل", "ساعت پروفایل", "clock"),
            ("روشن کردن ساعت کانال", "ساعت کانال روشن", "ساعت کانال", "clock_channel"),
            ("فقط ساعت در نام کانال", "ساعت کانال فقط ساعت", "ساعت کانال", "clock_channel"),
            ("خاموش کردن ساعت کانال", "ساعت کانال خاموش", "ساعت کانال", "clock_channel"),
            ("وضعیت حضور", "وضعیت حضور", "وضعیت حضور", "presence"),
            ("تنظیم حضور", "حضور", "وضعیت حضور", "presence"),
        ],
        "برای ساعت کانال باید مدیر کانال باشید و اجازه تغییر اطلاعات کانال را داشته باشید. قالب و فونت و منطقه زمانی از داخل تنظیمات انتخاب می‌شود.",
    ),
    (
        "guide_text", "متن و انیمیشن", "text",
        "فونت متن و ترجمه و انیمیشن و استیکر در این بخش است.",
        [
            ("فونت خودکار متن", "فونت", "فونت متن", "text_font"),
            ("ترجمه متن", "ترجمه متن شما", "ترجمه", "tr_main"),
            ("انیمیشن آماده", "انیمیشن عشق", "انیمیشن", "anim"),
            ("همه انیمیشن‌ها", "انیمیشن", "انیمیشن", "anim"),
            ("ساخت استیکر با ریپلای", "ساخت استیکر", "ساخت استیکر", "sticker"),
        ],
        "در فونت متن یک سبک را فعال کنید تا متن‌های ساده شما خودکار با همان سبک ویرایش شوند. ترجمه فقط متن ترجمه‌شده را نشان می‌دهد.",
    ),
    (
        "guide_games", "بازی و تماس", "games",
        "بازی‌های تلگرام و حضور در تماس صوتی اینجاست.",
        [
            ("فوتبال", "گل", "بازی‌های تلگرام", "telegram_games"),
            ("بسکتبال", "بسکتبال", "بازی‌های تلگرام", "telegram_games"),
            ("تاس و دارت و بولینگ و اسلات", "تاس", "بازی‌های تلگرام", "telegram_games"),
            ("حضور در تماس صوتی", "تماس صوتی", "حضور در تماس", "call_presence"),
            ("آمار تماس صوتی", "آمار تماس", "آمار تماس", "call_stats"),
        ],
        "نتیجه بازی‌های تلگرام تصادفی است و از قبل تعیین نمی‌شود. در تماس صوتی میکروفون و دوربین خاموش می‌ماند.",
    ),
    (
        "guide_gems", "جم و پشتیبانی", "gems",
        "موجودی و خرید جم و دعوت دوستان و پشتیبانی را اینجا ببینید.",
        [
            ("دیدن موجودی", "موجودی", "حساب من", "panel_account"),
            ("خرید جم", "خرید جم", "خرید جم", "shop"),
            ("دعوت دوستان", "دعوت دوستان", "دعوت دوستان", "referral"),
            ("پشتیبانی", "پشتیبانی", "پشتیبانی", "support"),
            ("کانال فروهر سلف", "کانال فروهر سلف", "کانال فروهر سلف", "channel"),
            ("اتصال دوباره", "اتصال حساب", "مدیریت سلف", "manage"),
        ],
        "وقتی سلف روشن است از موجودی شما کم می‌شود. اگر اتصال حساب قطع شد موجودی و تنظیمات حفظ می‌شود و بعد از اتصال دوباره برمی‌گردد.",
    ),
]

SECTION_BY_CALLBACK = {section[0]: section for section in SECTIONS}
GUIDE_CALLBACKS = {"guide", "guide_close", *SECTION_BY_CALLBACK}
GUIDE_SECTIONS = [(section[0], section[1]) for section in SECTIONS]


def _poster_base() -> str:
    base = (
        os.environ.get("SALF1_GUIDE_POSTER_BASE")
        or os.environ.get("SALF1_LOGIN_BASE_URL")
        or DEFAULT_POSTER_BASE
    ).rstrip("/")
    if base.endswith("/guide-posters"):
        return base
    return base + "/guide-posters"


def _button(label: str, callback: str, owner_id: int, style: str = "primary") -> str:
    # Owner is embedded because these buttons live inside the rich table,
    # not in reply_markup where the panel binder normally adds it.
    data = f"gbtn:{int(owner_id)}:{callback}"
    return (
        f'<tg-button type="callback_data" data="{html.escape(data, quote=True)}" '
        f'style="{style}">{html.escape(label)}</tg-button>'
    )


def _poster(name: str, title: str) -> str:
    src = f"{_poster_base()}/{name}.jpg?v=horizontal2"
    return (
        f'<figure><img src="{html.escape(src, quote=True)}"/>'
        f"<figcaption>{html.escape(title)}</figcaption></figure>"
    )


def _table(rows: list[tuple[str, str, str]]) -> str:
    body = []
    for capability, command, button in rows:
        body.append(
            "<tr>"
            f'<td align="right" valign="middle">{html.escape(capability)}</td>'
            f'<td align="center" valign="middle"><code>{html.escape(command)}</code></td>'
            f'<td align="center" valign="middle">{button}</td>'
            "</tr>"
        )
    return (
        '<table bordered striped>'
        '<tr><th align="right">قابلیت</th><th align="center">دستور ساده</th>'
        '<th align="center">ورود</th></tr>'
        + "".join(body)
        + "</table>"
    )


def _nav(owner_id: int, back_callback: str = "") -> str:
    cells = [
        f'<td align="center" valign="middle">{_button("› بستن راهنما", "guide_close", owner_id)}</td>'
    ]
    if back_callback:
        cells.append(
            f'<td align="center" valign="middle">{_button("‹ بازگشت", back_callback, owner_id)}</td>'
        )
    return '<table bordered><tr>' + "".join(cells) + "</tr></table>"


def customer_guide_text(owner_id: int = 0) -> str:
    rows = []
    for callback, title, _poster_name, intro, _items, _note in SECTIONS:
        rows.append((title, "راهنما", _button("› " + title, callback, owner_id)))
    return "\n".join([
        "<b>Sᴀʟғ1 · راهنمای فروهر سلف</b>",
        "همه قابلیت‌ها اینجاست. روی هر بخش بزنید یا دستور ساده آن را بنویسید.",
        "[[RICH_DIVIDER]]",
        _poster("start", "راهنمای فروهر سلف"),
        _table(rows),
        "[[RICH_DIVIDER]]",
        "<blockquote>دستورها را می‌توانید با لمس کردن کپی کنید. برای شروع بنویسید پنل و برای اتصال حساب وارد مدیریت سلف شوید.</blockquote>",
        _nav(owner_id),
    ])


def customer_guide_section_text(callback: str, owner_id: int = 0) -> str:
    section = SECTION_BY_CALLBACK.get(str(callback or ""))
    if section is None:
        return customer_guide_text(owner_id)
    _callback, title, poster, intro, items, note = section
    rows = [
        (capability, command, _button("› " + label, target, owner_id))
        for capability, command, label, target in items
    ]
    return "\n".join([
        f"<b>Sᴀʟғ1 · {html.escape(title)}</b>",
        html.escape(intro),
        "[[RICH_DIVIDER]]",
        _poster(poster, title),
        _table(rows),
        "[[RICH_DIVIDER]]",
        f"<blockquote>{html.escape(note)}</blockquote>",
        _nav(owner_id, "guide"),
    ])

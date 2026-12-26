"""Frame-by-frame text/emoji animations for SALF1.

The owner writes a command such as «انیمیشن عشق»; that same message is
edited frame by frame, slightly slowly by default (800 ms) so each frame
is felt, and rests on the final frame. Duck-typed / Telethon-free so the
catalog, builders and command parsing are unit-testable.
"""
from __future__ import annotations
import json, re, unicodedata
from typing import Any

SPEED_CHOICES = (1000, 800, 550)  # آرام، معمولی کمی آهسته، سریع
DEFAULT_SPEED_MS = 800
MAX_REPEAT = 3
MAX_CUSTOM_FRAMES = 30
MAX_FRAME_LENGTH = 500
MAX_TEXT_LENGTH = 100
RESERVED_NAMES = {"عشق","محبوب","اخیر","متن","نام","ایموجی","رشد","چرخش","باران","قلب","آتش","ستاره","شمارش","تایمر","درصد","امضا"}

def normalize_command(value: str) -> str:
    text = str(value or "").strip().replace("ي","ی").replace("ك","ک").replace("\u200c"," ")
    for fa,en in zip("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩","01234567890123456789"):
        text = text.replace(fa,en)
    return re.sub(r"\s+"," ",text).casefold()

# (category, ((name, command, builder_kind, frames), ...))
CATALOG = (('احساسات و چهره',
  (('خنده', 'انیمیشن خنده', '', ('🙂', '😀', '😄', '😂', '🤣')),
   ('گریه', 'انیمیشن گریه', '', ('🙂', '😐', '🥺', '😢', '😭')),
   ('خشم', 'انیمیشن خشم', '', ('🙂', '😐', '😠', '😡', '🤬')),
   ('تعجب', 'انیمیشن تعجب', '', ('😐', '😮', '😲', '😱')),
   ('خواب\u200cآلودگی', 'انیمیشن خواب آلودگی', '', ('🙂', '🥱', '😴', '💤')),
   ('خجالت', 'انیمیشن خجالت', '', ('🙂', '😊', '☺️', '🫣')),
   ('فکر کردن', 'انیمیشن فکر کردن', '', ('😐', '🤔', '💭', '💡')),
   ('گیجی', 'انیمیشن گیجی', '', ('🙂', '😵\u200d💫', '🌀', '😵')),
   ('ترس', 'انیمیشن ترس', '', ('😐', '😨', '😱', '👻')),
   ('شادی', 'انیمیشن شادی', '', ('🙂', '😊', '😄', '🥳', '🎉')))),
 ('عشق و رابطه',
  (('عشق', 'انیمیشن عشق', '', ('🤍', '🩷', '❤️', '💖', '💗', '💓', '❤️ LOVE ❤️')),
   ('قلب تپنده', 'انیمیشن قلب تپنده', '', ('❤️', '💓', '❤️', '💓', '❤️')),
   ('قلب شکسته', 'انیمیشن قلب شکسته', '', ('❤️', '💔', '🩹', '❤️')),
   ('دوستت دارم', 'انیمیشن دوستت دارم', '', ('دوست', 'دوستت', 'دوستت دارم', '❤️ دوستت دارم ❤️')),
   ('بوسه', 'انیمیشن بوسه', '', ('😘', '💋', '❤️')),
   ('آغوش', 'انیمیشن آغوش', '', ('🤗', '🫂', '❤️')),
   ('گل عشق', 'انیمیشن گل عشق', '', ('🌱', '🌷', '🌹', '💐')),
   ('نامه عاشقانه', 'انیمیشن نامه عاشقانه', '', ('✉️', '💌', '❤️')),
   ('حلقه', 'انیمیشن حلقه', '', ('💍', '✨💍✨', '❤️💍❤️')),
   ('دو قلب', 'انیمیشن دو قلب', '', ('❤️\u3000🤍', '❤️\u3000🩷', '❤️❤️', '💞')),
   ('عاشق شدن', 'انیمیشن عاشق شدن', '', ('🙂', '😍', '🥰', '❤️')))),
 ('حیوانات',
  (('حیوانات', 'انیمیشن حیوانات', '', ('🐱', '🐶', '🦁', '🐰', '🦊', '🐼')),
   ('گربه', 'انیمیشن گربه', '', ('🐱', '😺', '😸', '😻')),
   ('سگ', 'انیمیشن سگ', '', ('🐶', '🐕', '🦮', '🐾')),
   ('شیر', 'انیمیشن شیر', '', ('🦁', '👑🦁👑')),
   ('خرگوش', 'انیمیشن خرگوش', '', ('🐰\u3000🥕', '🐇\u3000🥕', '🐰🥕')),
   ('پرنده', 'انیمیشن پرنده', '', ('🐦', '🕊️', '🦅', '☁️🦅☁️')),
   ('ماهی', 'انیمیشن ماهی', '', ('🐟', '🐠', '🐡', '🌊🐠🌊')),
   ('پروانه', 'انیمیشن پروانه', '', ('🐛', '🦋', '🌸🦋🌸')),
   ('اسب', 'انیمیشن اسب', '', ('🐴', '🐎', '💨🐎')),
   ('پاندا', 'انیمیشن پاندا', '', ('🐼', '🎋🐼🎋')),
   ('اژدها', 'انیمیشن اژدها', '', ('🐲', '🔥🐲🔥', '🐉')),
   ('دایناسور', 'انیمیشن دایناسور', '', ('🥚', '🦕', '🦖')))),
 ('طبیعت و آب\u200cوهوا',
  (('باران', 'انیمیشن باران', '', ('☁️', '🌧️', '⛈️', '🌦️', '🌈')),
   ('برف', 'انیمیشن برف', '', ('☁️', '🌨️', '❄️', '⛄')),
   ('خورشید', 'انیمیشن خورشید', '', ('🌅', '☀️', '🌞')),
   ('ماه', 'انیمیشن ماه', '', ('🌑', '🌒', '🌓', '🌔', '🌕')),
   ('رنگین\u200cکمان', 'انیمیشن رنگین کمان', '', ('🌧️', '🌦️', '🌈')),
   ('دریا', 'انیمیشن دریا', '', ('🌊', '🏖️', '🌅')),
   ('آتشفشان', 'انیمیشن آتشفشان', '', ('⛰️', '🌋', '🔥🌋🔥')),
   ('گل شکوفا', 'انیمیشن گل شکوفا', '', ('🌱', '🌿', '🌷', '🌸')),
   ('درخت', 'انیمیشن درخت', '', ('🌱', '🌿', '🌳', '🍎🌳🍎')),
   ('برگ پاییزی', 'انیمیشن برگ پاییزی', '', ('🍃', '🍂', '🍁')))),
 ('آسمان و فضا',
  (('ستاره', 'انیمیشن ستاره', '', ('·', '✦', '⭐', '🌟', '✨⭐✨')),
   ('شهاب', 'انیمیشن شهاب', '', ('⭐', '☄️', '💫')),
   ('موشک', 'انیمیشن موشک', '', ('🚀', '🔥🚀', '🌍\u3000🚀', '🌕')),
   ('سیاره', 'انیمیشن سیاره', '', ('🌍', '🪐', '✨🪐✨')),
   ('فضانورد', 'انیمیشن فضانورد', '', ('👨\u200d🚀', '🚀', '🌕👨\u200d🚀')),
   ('کهکشان', 'انیمیشن کهکشان', '', ('✨', '🌌', '💫🌌💫')),
   ('خورشیدگرفتگی', 'انیمیشن خورشیدگرفتگی', '', ('☀️', '🌗', '🌑', '☀️')),
   ('ماه کامل', 'انیمیشن ماه کامل', '', ('🌙', '🌕', '✨🌕✨')))),
 ('آتش و انفجار و اکشن',
  (('آتش', 'انیمیشن آتش', '', ('🔥', '🔥🔥', '🔥🔥🔥')),
   ('انفجار', 'انیمیشن انفجار', '', ('💣', '💥', '🔥💥🔥', '💨')),
   ('شلیک', 'انیمیشن شلیک', '', ('🔫', '💥', '🎯')),
   ('شمشیر', 'انیمیشن شمشیر', '', ('🗡️', '⚔️', '✨⚔️✨')),
   ('بمب', 'انیمیشن بمب', '', ('💣', '⏳💣', '💥')),
   ('رعد', 'انیمیشن رعد', '', ('☁️', '⚡', '⛈️', '⚡⚡⚡')),
   ('مشت', 'انیمیشن مشت', '', ('✊', '👊', '💥')),
   ('سپر', 'انیمیشن سپر', '', ('🛡️', '✨🛡️✨')),
   ('تیر و کمان', 'انیمیشن تیر و کمان', '', ('🏹', '➹', '🎯')),
   ('نبرد', 'انیمیشن نبرد', '', ('⚔️', '💥⚔️💥', '🏆')))),
 ('ورزش و بازی',
  (('فوتبال', 'انیمیشن فوتبال', '', ('⚽', '🥅⚽', '⚽🥅', '🎉')),
   ('بسکتبال', 'انیمیشن بسکتبال', '', ('🏀', '⛹️', '🏀🗑️')),
   ('تاس', 'انیمیشن تاس', '', ('🎲', '⚀', '⚂', '⚅')),
   ('بازی ویدیویی', 'انیمیشن بازی ویدیویی', '', ('🎮', '🕹️', '👾', '🏆')),
   ('شطرنج', 'انیمیشن شطرنج', '', ('♟️', '♞', '♜', '♛')),
   ('مسابقه', 'انیمیشن مسابقه', '', ('🏁', '🚗💨', '🏆')),
   ('مدال', 'انیمیشن مدال', '', ('🥉', '🥈', '🥇')),
   ('جام', 'انیمیشن جام', '', ('🏆', '✨🏆✨', '🎉🏆🎉')),
   ('بوکس', 'انیمیشن بوکس', '', ('🥊', '👊💥', '🏆')),
   ('پینگ\u200cپنگ', 'انیمیشن پینگ پنگ', '', ('🏓', '⚪🏓', '🏓⚪')))),
 ('وسایل نقلیه و سفر',
  (('ماشین', 'انیمیشن ماشین', '', ('🚗', '🚗💨', '🏁')),
   ('قطار', 'انیمیشن قطار', '', ('🚂', '🚂💨', '🚉')),
   ('هواپیما', 'انیمیشن هواپیما', '', ('🛫', '✈️', '🛬')),
   ('کشتی', 'انیمیشن کشتی', '', ('⛵', '🚢', '🌊🚢🌊')),
   ('دوچرخه', 'انیمیشن دوچرخه', '', ('🚲', '🚴', '💨🚴')),
   ('موتور', 'انیمیشن موتور', '', ('🏍️', '💨🏍️', '🏁')),
   ('هلیکوپتر', 'انیمیشن هلیکوپتر', '', ('🚁', '☁️🚁☁️')),
   ('سفر', 'انیمیشن سفر', '', ('🧳', '✈️', '🗺️', '📸')),
   ('بالن', 'انیمیشن بالن', '', ('🎈', '🎈🧺', '☁️🎈☁️')),
   ('زیردریایی', 'انیمیشن زیردریایی', '', ('🌊', '🛟', '🌊🚤🌊')))),
 ('غذا و نوشیدنی',
  (('چای', 'انیمیشن چای', '', ('🫖', '🍵', '♨️🍵')),
   ('قهوه', 'انیمیشن قهوه', '', ('☕', '♨️☕', '😌☕')),
   ('کیک', 'انیمیشن کیک', '', ('🎂', '🕯️🎂🕯️', '🎉')),
   ('پیتزا', 'انیمیشن پیتزا', '', ('🍕', '🧀🍕', '😋')),
   ('میوه', 'انیمیشن میوه', '', ('🍎', '🍊', '🍇', '🍉')),
   ('بستنی', 'انیمیشن بستنی', '', ('🍦', '🍨', '😋')),
   ('آشپزی', 'انیمیشن آشپزی', '', ('🥕', '🍳', '🍽️')),
   ('نوشیدنی', 'انیمیشن نوشیدنی', '', ('🥤', '🧋', '😋')),
   ('صبحانه', 'انیمیشن صبحانه', '', ('🍳', '🥐', '☕', '😋')),
   ('شیرینی', 'انیمیشن شیرینی', '', ('🧁', '🍩', '🍪', '😋')))),
 ('جشن و مناسبت',
  (('تولد', 'انیمیشن تولد', '', ('🎂', '🎈🎂🎈', '🎉')),
   ('جشن', 'انیمیشن جشن', '', ('🎉', '🎊', '🥳', '✨🎉✨')),
   ('آتش\u200cبازی', 'انیمیشن آتش بازی', '', ('🎆', '🎇', '✨🎆✨')),
   ('هدیه', 'انیمیشن هدیه', '', ('🎁', '🎀🎁🎀', '✨🎁✨')),
   ('بادکنک', 'انیمیشن بادکنک', '', ('🎈', '🎈🎈', '☁️🎈☁️')),
   ('کریسمس', 'انیمیشن کریسمس', '', ('🎄', '✨🎄✨', '🎅🎄')),
   ('هالووین', 'انیمیشن هالووین', '', ('🎃', '👻🎃👻')),
   ('عید', 'انیمیشن عید', '', ('🌙', '✨🌙✨', '🎉')),
   ('سال نو', 'انیمیشن سال نو', '', ('🎆', '🥳', '✨🎉✨')),
   ('جشن عروسی', 'انیمیشن جشن عروسی', '', ('💍', '👰🤵', '🎉')))),
 ('متن و نام',
  (('Love', 'انیمیشن Love', '', ('L', 'LO', 'LOV', 'LOVE', 'LOVE ❤️', '❤️ LOVE ❤️')),
   ('سلام', 'انیمیشن سلام', '', ('س', 'سل', 'سلا', 'سلام', '👋 سلام')),
   ('خداحافظ', 'انیمیشن خداحافظ', '', ('خ', 'خدا', 'خداحا', 'خداحافظ', '👋 خداحافظ')),
   ('متن دلخواه', 'انیمیشن متن متن دلخواه', 'text', ()),
   ('نام دلخواه', 'انیمیشن نام نام دلخواه', 'name', ()),
   ('تایپ کردن', 'انیمیشن تایپ کردن', '', ('.', '..', '...', 'متن کامل')),
   ('متن چشمک\u200cزن', 'انیمیشن متن چشمک زن متن دلخواه', 'blink_text', ()),
   ('متن قلبی', 'انیمیشن متن قلبی متن دلخواه', 'heart_text', ()),
   ('متن آتشی', 'انیمیشن متن آتشی متن دلخواه', 'fire_text', ()),
   ('تبریک', 'انیمیشن تبریک', '', ('ت', 'تب', 'تبری', 'تبریک', '🎉 تبریک 🎉')),
   ('موفق باشی', 'انیمیشن موفق باشی', '', ('موفق', 'موفق باشی', '✨ موفق باشی ✨')))),
 ('ساعت و زمان و شمارش',
  (('ساعت', 'انیمیشن ساعت', '', ('🕐', '🕑', '🕒', '🕓', '🕔', '🕕')),
   ('شمارش معکوس', 'انیمیشن شمارش معکوس 10', 'countdown', ()),
   ('شمارش رو به بالا', 'انیمیشن شمارش 10', 'countup', ()),
   ('تایمر', 'انیمیشن تایمر 1 دقیقه', 'timer', ()),
   ('ساعت شنی', 'انیمیشن ساعت شنی', '', ('⏳', '⌛', '⏳')),
   ('روز و شب', 'انیمیشن روز و شب', '', ('🌅', '☀️', '🌇', '🌙')),
   ('تقویم', 'انیمیشن تقویم', '', ('📅', '🗓️', '✨📅✨')),
   ('زنگ', 'انیمیشن زنگ', '', ('⏰', '🔔⏰🔔', '⏰')),
   ('صبح بخیر', 'انیمیشن صبح بخیر', '', ('🌅', '☀️', 'صبح بخیر')),
   ('شب بخیر', 'انیمیشن شب بخیر', '', ('🌇', '🌙', 'شب بخیر')))),
 ('بارگذاری و وضعیت',
  (('بارگذاری', 'انیمیشن بارگذاری', '', ('▱▱▱▱▱', '▰▱▱▱▱', '▰▰▱▱▱ تا ▰▰▰▰▰')),
   ('درصد', 'انیمیشن درصد 100', 'percent', ()),
   ('چرخش', 'انیمیشن چرخش', '', ('◐', '◓', '◑', '◒')),
   ('نقطه\u200cها', 'انیمیشن نقطه ها', '', ('.', '..', '...')),
   ('موفقیت', 'انیمیشن موفقیت', '', ('⏳', '✅', '🎉')),
   ('خطا', 'انیمیشن خطا', '', ('⚠️', '❌')),
   ('بررسی', 'انیمیشن بررسی', '', ('🔍', '👀', '✅')),
   ('دانلود', 'انیمیشن دانلود', '', ('⬇️', '📥', '✅')),
   ('آپلود', 'انیمیشن آپلود', '', ('⬆️', '📤', '✅')),
   ('باتری', 'انیمیشن باتری', '', ('🪫', '🔋', '⚡🔋⚡')))),
 ('پول و موفقیت و قدرت',
  (('پول', 'انیمیشن پول', '', ('💵', '💸', '🤑')),
   ('سکه', 'انیمیشن سکه', '', ('🪙', '✨🪙✨', '💰')),
   ('الماس', 'انیمیشن الماس', '', ('💎', '✨💎✨')),
   ('تاج', 'انیمیشن تاج', '', ('👑', '✨👑✨')),
   ('قدرت', 'انیمیشن قدرت', '', ('💪', '🔥💪🔥')),
   ('موفقیت کاری', 'انیمیشن موفقیت کاری', '', ('📈', '🚀', '🏆')),
   ('ستاره موفقیت', 'انیمیشن ستاره موفقیت', '', ('⭐', '🌟', '✨🌟✨')),
   ('قفل و کلید', 'انیمیشن قفل و کلید', '', ('🔒', '🔑', '🔓')))),
 ('موسیقی و هنر',
  (('موسیقی', 'انیمیشن موسیقی', '', ('🎵', '🎶', '🎧🎶')),
   ('گیتار', 'انیمیشن گیتار', '', ('🎸', '🎶🎸🎶')),
   ('پیانو', 'انیمیشن پیانو', '', ('🎹', '🎵🎹🎵')),
   ('خوانندگی', 'انیمیشن خوانندگی', '', ('🎤', '🎶🎤🎶')),
   ('رقص', 'انیمیشن رقص', '', ('💃', '🕺', '💃🕺')),
   ('نقاشی', 'انیمیشن نقاشی', '', ('🎨', '🖌️', '🖼️')),
   ('فیلم', 'انیمیشن فیلم', '', ('🎬', '🍿', '🎥')),
   ('عکاسی', 'انیمیشن عکاسی', '', ('📷', '📸', '🖼️')),
   ('تئاتر', 'انیمیشن تئاتر', '', ('🎭', '🎬', '👏')))),
 ('انسان و حرکت',
  (('دویدن', 'انیمیشن دویدن', '', ('🚶', '🏃', '💨🏃')),
   ('راه رفتن', 'انیمیشن راه رفتن', '', ('🚶', '🚶\u200d♂️', '🚶')),
   ('دست تکان دادن', 'انیمیشن دست تکان دادن', '', ('👋', '🖐️', '👋')),
   ('تشویق', 'انیمیشن تشویق', '', ('👏', '👏👏', '🎉')),
   ('لایک', 'انیمیشن لایک', '', ('👍', '✨👍✨')),
   ('دیسلایک', 'انیمیشن دیسلایک', '', ('👎', '💔')),
   ('شنا', 'انیمیشن شنا', '', ('🏊', '🌊🏊🌊')),
   ('پرواز انسان', 'انیمیشن پرواز انسان', '', ('🧍', '🪽', '☁️🧍☁️')))),
 ('اشیا و زندگی روزمره',
  (('تلفن', 'انیمیشن تلفن', '', ('📱', '📲', '🔔📱')),
   ('کامپیوتر', 'انیمیشن کامپیوتر', '', ('💻', '⌨️💻', '✨💻✨')),
   ('کتاب', 'انیمیشن کتاب', '', ('📕', '📖', '📚')),
   ('چراغ', 'انیمیشن چراغ', '', ('💡', '✨💡✨')),
   ('خانه', 'انیمیشن خانه', '', ('🏠', '✨🏠✨', '❤️🏠❤️')),
   ('مدرسه', 'انیمیشن مدرسه', '', ('🎒', '🏫', '📚')),
   ('کار', 'انیمیشن کار', '', ('💼', '💻', '📈')),
   ('خرید', 'انیمیشن خرید', '', ('🛒', '🛍️', '🎁')))),
 ('شکل و رنگ و نماد',
  (('قلب\u200cهای رنگی', 'انیمیشن قلب های رنگی', '', ('❤️', '🧡', '💛', '💚', '💙', '💜')),
   ('دایره رنگی', 'انیمیشن دایره رنگی', '', ('🔴', '🟠', '🟡', '🟢', '🔵', '🟣')),
   ('مربع رنگی', 'انیمیشن مربع رنگی', '', ('🟥', '🟧', '🟨', '🟩', '🟦', '🟪')),
   ('موج', 'انیمیشن موج', '', ('〜', '∿', '〜∿〜')),
   ('فلش', 'انیمیشن فلش', '', ('⬅️',)),
   ('برق نماد', 'انیمیشن برق نماد', '', ('⚡', '✨⚡✨')),
   ('بی\u200cنهایت', 'انیمیشن بی نهایت', '', ('∞', '✨∞✨')),
   ('صلح', 'انیمیشن صلح', '', ('☮️', '🕊️', '✨☮️✨')))),
 ('ایران و فرهنگ',
  (('نوروز', 'انیمیشن نوروز', '', ('🌱', '🌷', '🪻', '🎉')),
   ('سفره هفت\u200cسین', 'انیمیشن هفت سین', '', ('🍎', '🌿', '🕯️', '✨')),
   ('یلدا', 'انیمیشن یلدا', '', ('🍉', '🌙🍉🌙', '❤️')),
   ('چای ایرانی', 'انیمیشن چای ایرانی', '', ('🫖', '🍵', '❤️🍵❤️')),
   ('فرش ایرانی', 'انیمیشن فرش ایرانی', '', ('🟥', '🟦🟥🟦', '✨')),
   ('شعر', 'انیمیشن شعر', '', ('📜', '✍️', '🌹')),
   ('ساز ایرانی', 'انیمیشن ساز ایرانی', '', ('🎵', '🪕', '🎶')),
   ('فروهر', 'انیمیشن فروهر', '', ('✨', '🔥', '✨🔥✨', 'Farvahr')))),
 ('سازنده انیمیشن دلخواه',
  (('ایموجی دلخواه', 'انیمیشن ایموجی ایموجی دلخواه', 'emoji', ()),
   ('رشد ایموجی', 'انیمیشن رشد ایموجی دلخواه', 'emoji_grow', ()),
   ('چرخش ایموجی', 'انیمیشن چرخش ایموجی دلخواه', 'emoji_spin', ()),
   ('باران ایموجی', 'انیمیشن باران ایموجی دلخواه', 'emoji_rain', ()),
   ('قلب با متن', 'انیمیشن قلب متن دلخواه', 'heart_text', ()),
   ('آتش با متن', 'انیمیشن آتش متن دلخواه', 'fire_text', ()),
   ('ستاره با متن', 'انیمیشن ستاره متن دلخواه', 'star_text', ()),
   ('قاب دلخواه', 'ساخت انیمیشن', 'custom_create', ()),
   ('انیمیشن ذخیره\u200cشده', 'انیمیشن نام دلخواه', 'custom_saved', ()),
   ('پیش\u200cنمایش', 'پیش نمایش انیمیشن نام دلخواه', 'custom_preview', ()))))

CATEGORIES = [c[0] for c in CATALOG]
ITEMS = []
_by_command = {}
_by_name = {}
for _ci, (_cat, _items) in enumerate(CATALOG):
    for _name, _cmd, _kind, _frames in _items:
        _item = {"id": f"a{len(ITEMS)+1:03d}", "category_index": _ci,
                 "category": _cat, "name": _name, "command": _cmd,
                 "kind": _kind, "frames": list(_frames)}
        ITEMS.append(_item)
        _by_command[normalize_command(_cmd)] = _item
        _by_name.setdefault(normalize_command(_name), _item)
BY_ID = {i["id"]: i for i in ITEMS}

def _graphemes(text: str) -> list[str]:
    out=[]
    for ch in text:
        if out and (unicodedata.combining(ch) or ch in "\ufe0f\u200d" or out[-1].endswith("\u200d")):
            out[-1]+=ch
        else:
            out.append(ch)
    return out

def _typed(text: str, final: str) -> list[str]:
    parts=_graphemes(text); frames=[]
    for i in range(1,len(parts)+1):
        frames.append("".join(parts[:i]))
    if final and (not frames or frames[-1]!=final):
        frames.append(final)
    return frames

def build_frames(kind: str, arg: str) -> list[str]:
    """Build frames for a dynamic builder; ValueError with Persian reason."""
    arg=str(arg or "").strip()
    if kind in {"text","name","signature","blink_text","heart_text","fire_text","star_text"}:
        if not arg: raise ValueError("متن انیمیشن را بنویسید.")
        if len(arg)>MAX_TEXT_LENGTH: raise ValueError(f"متن انیمیشن بلندتر از {MAX_TEXT_LENGTH} نویسه است.")
    if kind=="text": return _typed(arg,arg)
    if kind=="name": return _typed(arg,f"✨ {arg} ✨")
    if kind=="signature": return _typed(arg,f"✍️ {arg}")
    if kind=="blink_text": return [arg,f"✨{arg}✨",arg,f"✨{arg}✨"]
    if kind=="heart_text": return [f"🤍 {arg}",f"🩷 {arg}",f"❤️ {arg} ❤️"]
    if kind=="fire_text": return [arg,f"🔥{arg}🔥",f"🔥🔥{arg}🔥🔥"]
    if kind=="star_text": return [arg,f"⭐{arg}⭐",f"✨{arg}✨"]
    if kind in {"emoji","emoji_grow","emoji_spin","emoji_rain"}:
        emoji=arg.split()[0] if arg.split() else ""
        if not emoji or len(emoji)>16: raise ValueError("یک ایموجی بنویسید.")
        if kind=="emoji": return [emoji,emoji*2,emoji*3]
        if kind=="emoji_grow": return [emoji*n for n in (1,2,3,4)]
        if kind=="emoji_spin": return [emoji,f"　{emoji}",f"\n　{emoji}",f"\n{emoji}",emoji]
        return [" ".join([emoji]*3),"\n".join([" ".join([emoji]*3)]*2),"\n".join([" ".join([emoji]*3)]*3)]
    if kind in {"countdown","countup","percent","timer"}:
        m=re.match(r"^(\d{1,4})\s*(دقیقه|ثانیه)?$",normalize_command(arg))
        if not m: raise ValueError("عدد انیمیشن را درست بنویسید.")
        n=int(m.group(1))
        if kind=="countdown":
            if not 1<=n<=30: raise ValueError("شمارش معکوس از 1 تا 30 است.")
            return [str(i) for i in range(n,0,-1)]+["🎉"]
        if kind=="countup":
            if not 1<=n<=30: raise ValueError("شمارش از 1 تا 30 است.")
            return [str(i) for i in range(1,n+1)]
        if kind=="percent":
            if not 1<=n<=100: raise ValueError("درصد از 1 تا 100 است.")
            steps=sorted({0,25,50,75,n} if n>=75 else {0,n//2,n})
            return [f"{s}%" for s in steps if s<=n]
        total=n*60 if m.group(2)=="دقیقه" else n
        if not 1<=total<=300: raise ValueError("تایمر از 1 ثانیه تا 5 دقیقه است.")
        step=max(1,(total+59)//60)
        vals=list(range(total,0,-step))+[0]
        return [f"⏳ {v//60}:{v%60:02d}" if v else "⏰ پایان" for v in vals]
    raise ValueError("این انیمیشن ورودی می‌خواهد.")

BUILDER_PATTERNS = [
    (r"^متن چشمک زن\s+(.+)$","blink_text"),(r"^متن قلبی\s+(.+)$","heart_text"),
    (r"^متن آتشی\s+(.+)$","fire_text"),(r"^متن\s+(.+)$","text"),
    (r"^نام\s+(.+)$","name"),(r"^امضا\s+(.+)$","signature"),
    (r"^شمارش معکوس\s+(.+)$","countdown"),(r"^شمارش\s+(.+)$","countup"),
    (r"^تایمر\s+(.+)$","timer"),(r"^درصد\s+(.+)$","percent"),
    (r"^ایموجی\s+(.+)$","emoji"),(r"^رشد\s+(.+)$","emoji_grow"),
    (r"^چرخش\s+(.+)$","emoji_spin"),(r"^باران\s+(.+)$","emoji_rain"),
    (r"^قلب\s+(.+)$","heart_text"),(r"^آتش\s+(.+)$","fire_text"),
    (r"^ستاره\s+(.+)$","star_text"),
]
# Bare builder words that are also catalog names keep catalog meaning:
# انیمیشن باران / آتش / چرخش alone are ready animations.

def parse_command(value: str):
    """Return (action, payload) or None. Actions: list, stop, settings,
    mine, create, create_finish, create_cancel, favorites, recent,
    preview, run {name,frames,kind}, unknown {name}."""
    text=normalize_command(value)
    fixed={"انیمیشن":"list","فهرست انیمیشن":"list","توقف انیمیشن":"stop",
      "تنظیمات انیمیشن":"settings","انیمیشن های من":"mine","ساخت انیمیشن":"create",
      "پایان ساخت انیمیشن":"create_finish","لغو ساخت انیمیشن":"create_cancel",
      "انیمیشن محبوب":"favorites","انیمیشن اخیر":"recent",
      "حذف داده انیمیشن":"delete_ask","تأیید حذف داده انیمیشن":"delete_confirm"}
    if text in fixed: return (fixed[text],None)
    m=re.match(r"^پیش نمایش انیمیشن\s+(.+)$",text)
    if m: return ("preview",m.group(1).strip())
    m=re.match(r"^سرعت انیمیشن\s+(آرام|معمولی|سریع)$",text)
    if m: return ("speed",{"آرام":1000,"معمولی":800,"سریع":550}[m.group(1)])
    m=re.match(r"^تکرار انیمیشن\s+([123])$",text)
    if m: return ("repeat",int(m.group(1)))
    if not text.startswith("انیمیشن "): return None
    rest=text[len("انیمیشن "):].strip()
    item=_by_command.get(text) or _by_name.get(rest)
    if item and not item["kind"]:
        return ("run",{"name":item["name"],"frames":list(item["frames"]),"kind":"","id":item["id"]})
    for pattern,kind in BUILDER_PATTERNS:
        m=re.match(pattern,rest)
        if m:
            return ("run",{"name":rest,"frames":build_frames(kind,m.group(1)),"kind":kind,"id":""})
    if item and item["kind"] in {"custom_create","custom_saved","custom_preview"}:
        return ({"custom_create":"create","custom_saved":"mine","custom_preview":"mine"}[item["kind"]],None)
    return ("unknown",rest)

def validate_custom(name: str, frames: list[str]):
    name=str(name or "").strip()
    if not name or len(name)>40: raise ValueError("نام انیمیشن از 1 تا 40 نویسه باشد.")
    if normalize_command(name) in RESERVED_NAMES or _by_name.get(normalize_command(name)):
        raise ValueError("این نام برای انیمیشن آماده یا دستور اصلی است. نام دیگری بنویسید.")
    clean=[str(f).strip() for f in frames if str(f).strip()]
    if not 2<=len(clean)<=MAX_CUSTOM_FRAMES:
        raise ValueError(f"انیمیشن دلخواه از 2 تا {MAX_CUSTOM_FRAMES} قاب داشته باشد.")
    if any(len(f)>MAX_FRAME_LENGTH for f in clean):
        raise ValueError(f"هر قاب حداکثر {MAX_FRAME_LENGTH} نویسه باشد.")
    return name,clean

def default_settings():
    return {"speed_ms":DEFAULT_SPEED_MS,"repeat_count":1,"keep_final":True,"delete_after":False}

async def init_animation_tables(pool):
    if pool is None: return
    await pool.execute("""
        create table if not exists salf1_animation_settings (
            customer_id bigint primary key,
            speed_ms integer not null default 800 check (speed_ms in (1000,800,550)),
            repeat_count integer not null default 1 check (repeat_count between 1 and 3),
            keep_final boolean not null default true,
            delete_after boolean not null default false,
            updated_at timestamptz not null default now());
        create table if not exists salf1_animation_favorites (
            customer_id bigint not null, animation_id text not null,
            created_at timestamptz not null default now(),
            primary key (customer_id, animation_id));
        create table if not exists salf1_animation_recent (
            customer_id bigint not null, animation_name text not null,
            used_at timestamptz not null default now(),
            primary key (customer_id, animation_name));
        create table if not exists salf1_animation_custom (
            id bigserial primary key, customer_id bigint not null,
            name text not null, normalized_name text not null,
            frames jsonb not null,
            created_at timestamptz not null default now(),
            unique (customer_id, normalized_name));
    """)

async def get_settings(pool,customer_id):
    s=default_settings()
    if pool is None: return s
    row=await pool.fetchrow("select speed_ms,repeat_count,keep_final,delete_after from salf1_animation_settings where customer_id=$1",int(customer_id))
    if row: s.update(dict(row))
    if s["speed_ms"] not in SPEED_CHOICES: s["speed_ms"]=DEFAULT_SPEED_MS
    s["repeat_count"]=min(MAX_REPEAT,max(1,int(s["repeat_count"] or 1)))
    return s

async def save_settings(pool,customer_id,settings):
    s=default_settings(); s.update(settings or {})
    if s["speed_ms"] not in SPEED_CHOICES: s["speed_ms"]=DEFAULT_SPEED_MS
    s["repeat_count"]=min(MAX_REPEAT,max(1,int(s["repeat_count"] or 1)))
    if pool is not None:
        await pool.execute("""insert into salf1_animation_settings
          (customer_id,speed_ms,repeat_count,keep_final,delete_after,updated_at)
          values ($1,$2,$3,$4,$5,now()) on conflict (customer_id) do update set
          speed_ms=excluded.speed_ms,repeat_count=excluded.repeat_count,
          keep_final=excluded.keep_final,delete_after=excluded.delete_after,updated_at=now()""",
          int(customer_id),int(s["speed_ms"]),int(s["repeat_count"]),bool(s["keep_final"]),bool(s["delete_after"]))
    return s

async def list_favorites(pool,customer_id):
    if pool is None: return []
    rows=await pool.fetch("select animation_id from salf1_animation_favorites where customer_id=$1 order by created_at desc",int(customer_id))
    return [BY_ID[r["animation_id"]] for r in rows if r["animation_id"] in BY_ID]

async def toggle_favorite(pool,customer_id,animation_id):
    if pool is None or animation_id not in BY_ID: return False
    row=await pool.fetchval("delete from salf1_animation_favorites where customer_id=$1 and animation_id=$2 returning true",int(customer_id),animation_id)
    if row: return False
    await pool.execute("insert into salf1_animation_favorites (customer_id,animation_id) values ($1,$2) on conflict do nothing",int(customer_id),animation_id)
    return True

async def record_recent(pool,customer_id,name):
    if pool is None or not name: return
    await pool.execute("""insert into salf1_animation_recent (customer_id,animation_name,used_at)
      values ($1,$2,now()) on conflict (customer_id,animation_name) do update set used_at=now()""",int(customer_id),str(name)[:80])
    await pool.execute("""delete from salf1_animation_recent where customer_id=$1 and animation_name not in
      (select animation_name from salf1_animation_recent where customer_id=$1 order by used_at desc limit 20)""",int(customer_id))

async def list_recent(pool,customer_id):
    if pool is None: return []
    rows=await pool.fetch("select animation_name from salf1_animation_recent where customer_id=$1 order by used_at desc limit 20",int(customer_id))
    return [r["animation_name"] for r in rows]

async def list_custom(pool,customer_id):
    if pool is None: return []
    rows=await pool.fetch("select id,name,frames from salf1_animation_custom where customer_id=$1 order by created_at desc",int(customer_id))
    return [{"id":r["id"],"name":r["name"],"frames":json.loads(r["frames"]) if isinstance(r["frames"],str) else list(r["frames"])} for r in rows]

async def get_custom(pool,customer_id,name_or_id):
    for item in await list_custom(pool,customer_id):
        if str(item["id"])==str(name_or_id) or normalize_command(item["name"])==normalize_command(str(name_or_id)):
            return item
    return None

async def save_custom(pool,customer_id,name,frames):
    name,clean=validate_custom(name,frames)
    if pool is None: raise RuntimeError("پایگاه داده در دسترس نیست.")
    row=await pool.fetchrow("""insert into salf1_animation_custom (customer_id,name,normalized_name,frames)
      values ($1,$2,$3,$4::jsonb) on conflict (customer_id,normalized_name)
      do update set name=excluded.name,frames=excluded.frames returning id,name""",
      int(customer_id),name,normalize_command(name),json.dumps(clean,ensure_ascii=False))
    return {"id":row["id"],"name":row["name"],"frames":clean}

async def delete_custom(pool,customer_id,custom_id):
    if pool is None: return False
    result=await pool.execute("delete from salf1_animation_custom where customer_id=$1 and id=$2",int(customer_id),int(custom_id))
    return str(result).endswith(" 1")

async def delete_data(pool,customer_id):
    if pool is None: return
    for table in ("salf1_animation_settings","salf1_animation_favorites","salf1_animation_recent","salf1_animation_custom"):
        await pool.execute(f"delete from {table} where customer_id=$1",int(customer_id))

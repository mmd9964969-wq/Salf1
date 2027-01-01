"""Phone normalization for the FarvahrSelf secure login panel.

The panel collects the country code first and the national number second,
for example country code ``+880`` and number ``1234567890`` (Bangladesh).
This module combines and validates them into one E.164-style number.
"""
from __future__ import annotations

_DIGIT_TABLE = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _digits(value: str) -> str:
    return "".join(ch for ch in str(value or "").translate(_DIGIT_TABLE) if ch.isdigit())


def normalize_country_code(value: str) -> str:
    """Return a country code like ``+880`` or raise ``ValueError``."""
    raw = str(value or "").strip().translate(_DIGIT_TABLE)
    digits = _digits(raw)
    if digits.startswith("00"):
        digits = digits[2:]
    if not digits:
        raise ValueError("کد کشور را وارد کنید. مثال بنگلادش +880 است.")
    if len(digits) > 3 or digits.startswith("0"):
        raise ValueError("کد کشور معتبر نیست. مثال بنگلادش +880 و ایران +98 است.")
    return "+" + digits


def normalize_login_phone(country_code: str = "", phone: str = "") -> str:
    """Combine country code + national number into ``+<country><number>``.

    Accepts tolerant input: Persian/Arabic digits, spaces, dashes, a trunk
    ``0`` before the national number (``01234567890``), or a full
    international number pasted into the number field (``+8801234567890``)
    without duplicating the country code. With no country code, a full
    international number starting with ``+``/``00`` is still accepted for
    backward compatibility.
    """
    raw_phone = str(phone or "").strip().translate(_DIGIT_TABLE)
    if not raw_phone:
        raise ValueError("شماره تلفن را وارد کنید.")
    international = raw_phone.startswith("+") or raw_phone.startswith("00")
    national = _digits(raw_phone)
    if national.startswith("00"):
        national = national[2:]

    if str(country_code or "").strip():
        country = normalize_country_code(country_code)
        country_digits = country[1:]
        if national.startswith(country_digits) and len(national) > len(country_digits) + 6:
            # Full international number pasted into the number field.
            national = national[len(country_digits):]
    elif international:
        # Legacy single-field form: split nothing, validate as a whole.
        if not (7 <= len(national) <= 15) or national.startswith("0"):
            raise ValueError("شماره تلفن معتبر نیست. کد کشور و شماره را جدا وارد کنید.")
        return "+" + national
    else:
        raise ValueError("اول کد کشور را وارد کنید. مثال بنگلادش +880 است.")

    # Drop the domestic trunk zero: 0141... (BD) / 0912... (IR).
    national = national.lstrip("0")
    if len(national) < 5:
        raise ValueError("شماره تلفن کوتاه است. شماره کامل را بدون کد کشور وارد کنید.")
    combined = country_digits + national
    if len(combined) > 15:
        raise ValueError("شماره تلفن طولانی است. کد کشور را دوباره در شماره ننویسید.")
    # Bangladesh mobile numbers are 10 digits starting with 1.
    if country_digits == "880" and not (len(national) == 10 and national.startswith("1")):
        raise ValueError("شماره بنگلادش باید 10 رقم و با 1 شروع شود. مثال 1234567890 است.")
    return "+" + combined

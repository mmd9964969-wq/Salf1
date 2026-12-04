"""SALF1 message-to-sticker renderer: transparent WEBP and VP9 WEBM."""
from __future__ import annotations
import hashlib, io, math, os, shutil, subprocess, tempfile, time, unicodedata
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, features

SIZE = 512
MAX_STATIC_BYTES = 512 * 1024
MAX_VIDEO_BYTES = 256 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_TEXT_CHARS = 650
FONT_LATIN = "/usr/share/fonts/opentype/inter/InterDisplay-Regular.otf"
FONT_LATIN_BOLD = "/usr/share/fonts/opentype/inter/InterDisplay-SemiBold.otf"
FONT_LATIN_ITALIC = "/usr/share/fonts/opentype/inter/InterDisplay-SemiBoldItalic.otf"
FONT_TIME = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"
FONT_ARABIC = "/usr/share/fonts/truetype/noto/NotoSansArabicUI-Regular.ttf"
FONT_ARABIC_BOLD = "/usr/share/fonts/truetype/noto/NotoSansArabicUI-Bold.ttf"
FONT_EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"

class StickerRenderError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

def _rtl(text: str) -> bool:
    return any("\u0590" <= char <= "\u08ff" for char in str(text or ""))

def _font(size: int, bold: bool = False, rtl: bool = False, italic: bool = False):
    if rtl:
        candidates = (FONT_ARABIC_BOLD, FONT_ARABIC) if bold else (FONT_ARABIC, FONT_LATIN)
    elif italic and os.path.isfile(FONT_LATIN_ITALIC):
        candidates = (FONT_LATIN_ITALIC, FONT_LATIN_BOLD, FONT_LATIN)
    else:
        candidates = (FONT_LATIN_BOLD,) if bold else (FONT_LATIN,)
    layout = ImageFont.Layout.RAQM if features.check("raqm") else ImageFont.Layout.BASIC
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size, layout_engine=layout)
            except OSError:
                pass
    return ImageFont.load_default(size=size)

def _width(draw, text: str, font, rtl: bool) -> float:
    try:
        kwargs = {"direction": "rtl" if rtl else "ltr"}
        if rtl:
            kwargs["language"] = "fa"
        return draw.textlength(text, font=font, **kwargs)
    except (TypeError, ValueError, KeyError):
        return draw.textlength(text, font=font)

def _wrap(draw, text: str, font, width: int, rtl: bool) -> list[str]:
    result = []
    for paragraph in str(text).replace("\r", "").split("\n"):
        line = ""
        for word in paragraph.split():
            if _width(draw, word, font, rtl) > width:
                if line:
                    result.append(line)
                    line = ""
                piece = ""
                for char in word:
                    trial = piece + char
                    if piece and _width(draw, trial, font, rtl) > width:
                        result.append(piece)
                        piece = char
                    else:
                        piece = trial
                line = piece
                continue
            trial = f"{line} {word}".strip()
            if line and _width(draw, trial, font, rtl) > width:
                result.append(line)
                line = word
            else:
                line = trial
        if line:
            result.append(line)
        elif not paragraph:
            result.append("")
    return result or [""]

def _emoji_only(text: str) -> bool:
    value = "".join(ch for ch in str(text or "") if not ch.isspace())
    if not value:
        return False
    for ch in value:
        cp = ord(ch)
        if ch in {"\u200d", "\ufe0e", "\ufe0f", "\u20e3"}:
            continue
        if 0x1F1E6 <= cp <= 0x1F1FF or 0xE0020 <= cp <= 0xE007F:
            continue
        if unicodedata.category(ch) in {"So", "Sk", "Mn", "Me"}:
            continue
        if ch.isdigit() and "\u20e3" in value:
            continue
        return False
    return True

def _avatar(
    canvas: Image.Image,
    data: bytes | None,
    name: str,
    seed: str,
    x: int,
    y: int,
    size: int = 78,
) -> None:
    """Circular native avatar crop without a white outline."""
    scale = canvas.width / SIZE
    px, py, diameter = round(x*scale), round(y*scale), round(size*scale)
    face = None
    if data:
        try:
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height <= MAX_IMAGE_PIXELS:
                    face = ImageOps.fit(
                        source.convert("RGB"), (diameter, diameter),
                        method=Image.Resampling.LANCZOS, centering=(0.5, 0.42)
                    )
        except Exception:
            face = None
    if face is None:
        digest = hashlib.sha256(str(seed or name).encode("utf-8", "ignore")).digest()
        face = Image.new(
            "RGB", (diameter, diameter),
            (54 + digest[0] % 90, 48 + digest[1] % 80, 68 + digest[2] % 90)
        )
        draw = ImageDraw.Draw(face)
        initial = next((ch for ch in str(name) if ch.isalnum()), "?")
        font = _font(max(18, diameter // 2), bold=True, rtl=_rtl(initial))
        bounds = draw.textbbox((0, 0), initial, font=font)
        draw.text(
            ((diameter-(bounds[2]-bounds[0]))/2, (diameter-(bounds[3]-bounds[1]))/2-bounds[1]),
            initial, font=font, fill="white"
        )

    # Small local glow; no expensive full-canvas blur and no white rim.
    margin = round(9*scale)
    halo = Image.new("RGBA", (diameter+margin*2, diameter+margin*2), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse(
        (margin, margin, margin+diameter, margin+diameter),
        fill=(184, 155, 235, 28)
    )
    halo = halo.filter(ImageFilter.GaussianBlur(7*scale))
    canvas.alpha_composite(halo, (px-margin, py-margin))

    mask = Image.new("L", (diameter, diameter), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, diameter-1, diameter-1), fill=255)
    canvas.paste(face.convert("RGBA"), (px, py), mask)

def _glass_panel(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    radius: int = 22,
) -> None:
    """High-definition iOS-inspired layered glass: plum tint, specular rim and depth."""
    scale = canvas.width / SIZE
    left, top, right, bottom = (round(value*scale) for value in box)
    radius = round(radius*scale)
    width, height = right-left+1, bottom-top+1
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gradient = ImageDraw.Draw(layer)

    stops = (
        (0.00, (80, 65, 103), 242),
        (0.20, (68, 55, 91), 238),
        (0.58, (53, 43, 73), 236),
        (1.00, (43, 35, 60), 244),
    )
    for y in range(height):
        point = y / max(1, height-1)
        for index in range(len(stops)-1):
            if stops[index][0] <= point <= stops[index+1][0]:
                a, b = stops[index], stops[index+1]
                ratio = (point-a[0]) / max(1e-6, b[0]-a[0])
                rgb = tuple(round(a[1][k] + (b[1][k]-a[1][k])*ratio) for k in range(3))
                alpha = round(a[2] + (b[2]-a[2])*ratio)
                break
        gradient.line((0, y, width, y), fill=(*rgb, alpha))

    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width-1, height-1), radius=radius, fill=255
    )
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
    canvas.alpha_composite(layer, (left, top))

    # Wide, diffused top reflection and a narrow specular line.
    reflection = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rd = ImageDraw.Draw(reflection)
    rd.ellipse(
        (round(width*.05), -round(height*.45), round(width*.80), round(height*.42)),
        fill=(226, 211, 255, 34)
    )
    rd.ellipse(
        (round(width*.36), -round(height*.55), round(width*.98), round(height*.30)),
        fill=(176, 157, 229, 18)
    )
    reflection_alpha = ImageChops.multiply(reflection.getchannel("A"), mask)
    reflection.putalpha(reflection_alpha)
    canvas.alpha_composite(reflection.filter(ImageFilter.GaussianBlur(11*scale)), (left, top))

    draw = ImageDraw.Draw(canvas)
    # Outer cool rim and inner hairline produce the glass edge.
    draw.rounded_rectangle(
        (left, top, right, bottom), radius=radius,
        outline=(185, 168, 216, 224), width=max(2, round(1.25*scale))
    )
    inset = max(3, round(2.2*scale))
    draw.rounded_rectangle(
        (left+inset, top+inset, right-inset, bottom-inset),
        radius=max(2, radius-inset),
        outline=(245, 239, 255, 42), width=max(1, round(.7*scale))
    )
    draw.line(
        (left+round(28*scale), top+round(2*scale),
         right-round(28*scale), top+round(2*scale)),
        fill=(255, 250, 255, 118), width=max(1, round(1.0*scale))
    )
    # Subtle lower inner shade; keeps white text crisp against the glass.
    draw.line(
        (left+round(24*scale), bottom-round(2*scale),
         right-round(24*scale), bottom-round(2*scale)),
        fill=(14, 9, 25, 54), width=max(1, round(1.0*scale))
    )

def _draw_tracked(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    value: str,
    font: ImageFont.FreeTypeFont,
    fill,
    tracking: float = 1.15,
) -> float:
    x, y = xy
    start = x
    for char in value:
        draw.text((round(x), y), char, font=font, fill=fill)
        x += draw.textlength(char, font=font) + tracking
    return max(0.0, x-start-tracking)


def _centered_text_origin(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    center: tuple[float, float],
    spacing: int,
    direction_kwargs: dict | None = None,
) -> tuple[float, float]:
    kwargs = dict(direction_kwargs or {})
    bounds = draw.multiline_textbbox(
        (0, 0), text, font=font, spacing=spacing, align="center", **kwargs
    )
    width, height = bounds[2]-bounds[0], bounds[3]-bounds[1]
    return (
        center[0]-width/2-bounds[0],
        center[1]-height/2-bounds[1],
    )


def _draw_embossed_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    center: tuple[float, float],
    spacing: int,
    rtl: bool,
    scale: float,
) -> tuple[float, float, tuple[int, int, int, int]]:
    """Center the text block and add restrained iOS-style bevel/shadow."""
    direction = {"direction": "rtl", "language": "fa"} if rtl and features.check("raqm") else {}
    x, y = _centered_text_origin(draw, text, font, center, spacing, direction)
    width = max(1, round(0.35*scale))
    draw.multiline_text(
        (round(x+1.2*scale), round(y+2.0*scale)), text,
        font=font, fill=(13, 9, 24, 132), spacing=spacing,
        align="center", stroke_width=max(1, round(0.55*scale)),
        stroke_fill=(12, 8, 22, 104), **direction
    )
    draw.multiline_text(
        (round(x), round(y-0.55*scale)), text,
        font=font, fill=(255, 255, 255, 82), spacing=spacing,
        align="center", **direction
    )
    draw.multiline_text(
        (round(x), round(y)), text,
        font=font, fill=(255, 253, 255, 255), spacing=spacing,
        align="center", stroke_width=width,
        stroke_fill=(255, 250, 255, 82), **direction
    )
    bounds = draw.multiline_textbbox(
        (round(x), round(y)), text, font=font, spacing=spacing,
        align="center", **direction
    )
    return x, y, bounds


def _draw_header_ornament(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    scale: float = 1.0,
) -> None:
    color = (226, 222, 243, 246)
    p = lambda value: round(value*scale)
    draw.line(
        (x, y+p(5), x+p(4), y, x+p(8), y+p(3)),
        fill=color, width=max(1, p(1))
    )
    draw.line(
        (x+p(3), y+p(6), x+p(7), y+p(2), x+p(11), y+p(4)),
        fill=color, width=max(1, p(1))
    )
    draw.line(
        (x+p(5), y+p(7), x+p(8), y+p(5), x+p(11), y+p(6)),
        fill=color, width=max(1, p(1))
    )


def _header(
    canvas: Image.Image,
    name: str,
    clock: str,
    top: int,
    left: int,
    right: int,
) -> None:
    scale = canvas.width / SIZE
    draw = ImageDraw.Draw(canvas)
    safe_name = " ".join(str(name or "کاربر").split())[:34] or "کاربر"
    clock = str(clock or "")
    rtl = _rtl(safe_name)
    name_font = _font(round(20*scale), bold=True, rtl=rtl, italic=True)
    time_font = (
        ImageFont.truetype(FONT_TIME, round(17*scale))
        if os.path.isfile(FONT_TIME) else _font(round(17*scale))
    )
    y = round((top+14)*scale)
    left_px, right_px = round(left*scale), round(right*scale)
    margin = round(20*scale)
    if rtl:
        time_width = draw.textlength(clock, font=time_font)
        name_width = _width(draw, safe_name, name_font, True)
        name_x = right_px-margin-name_width
        if features.check("raqm"):
            draw.text(
                (name_x, y), safe_name, font=name_font,
                fill=(166, 198, 250, 255), direction="rtl", language="fa"
            )
        else:
            draw.text((name_x, y), safe_name, font=name_font, fill=(166, 198, 250, 255))
        clock_x = name_x-round(11*scale)-time_width
        draw.text((clock_x, y+round(1*scale)), clock,
                  font=time_font, fill=(225, 219, 239, 255))
        _draw_header_ornament(
            draw, round(clock_x-round(19*scale)), y+round(3*scale), scale
        )
        return

    x = left_px+margin
    draw.text((x, y), "–", font=name_font, fill=(166, 198, 250, 255))
    x += draw.textlength("–", font=name_font)+round(6*scale)
    name_width = _draw_tracked(
        draw, (x, y), safe_name, name_font,
        (166, 198, 250, 255), tracking=2.0*scale
    )
    x += name_width+round(10*scale)
    draw.text((x, y+round(1*scale)), clock,
              font=time_font, fill=(225, 219, 239, 255))
    x += draw.textlength(clock, font=time_font)+round(9*scale)
    _draw_header_ornament(draw, round(x), y+round(3*scale))

def _rounded(image: Image.Image) -> Image.Image:
    image = image.convert("RGBA")
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0,0,image.width-1,image.height-1), radius=18, fill=255)
    image.putalpha(mask)
    return image

def static_sticker_dimensions(data: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(data)) as image:
        return image.size

def _to_webp(image: Image.Image) -> bytes:
    # Preserve all glyph edges and transparency whenever Telegram's limit allows it.
    result = io.BytesIO()
    image.save(result, "WEBP", lossless=True, quality=100, method=4, exact=True)
    payload = result.getvalue()
    if len(payload) <= MAX_STATIC_BYTES:
        return payload

    for quality in (98, 96, 94, 92, 90, 88):
        result = io.BytesIO()
        image.save(result, "WEBP", quality=quality, method=6, exact=True)
        payload = result.getvalue()
        if len(payload) <= MAX_STATIC_BYTES:
            return payload
    raise StickerRenderError("output_too_large")

def render_static_sticker(
    name: str,
    clock: str,
    text: str = "",
    avatar_bytes: bytes | None = None,
    media_bytes: bytes | None = None,
    sender_seed: str = "",
) -> bytes:
    """Render a compact, centered iOS-glass chat card with embossed text."""
    text = str(text or "").strip()
    if len(text) > MAX_TEXT_CHARS:
        raise StickerRenderError("text_too_long")
    if not text and not media_bytes:
        raise StickerRenderError("unsupported_content")

    scale = 3
    rtl = _rtl(text)
    media = None
    media_base_size = (0, 0)
    if media_bytes:
        try:
            with Image.open(io.BytesIO(media_bytes)) as source:
                if source.width*source.height > MAX_IMAGE_PIXELS:
                    raise StickerRenderError("invalid_image")
                media = ImageOps.exif_transpose(source).convert("RGBA")
                ratio = min(360/media.width, 190/media.height, 1.0)
                media_base_size = (
                    max(1, round(media.width*ratio)),
                    max(1, round(media.height*ratio))
                )
                media = media.resize(
                    (media_base_size[0]*scale, media_base_size[1]*scale),
                    Image.Resampling.LANCZOS
                )
        except StickerRenderError:
            raise
        except Exception as exc:
            raise StickerRenderError("invalid_image") from exc

    probe = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe)
    is_emoji = bool(text and _emoji_only(text))
    selected_font = None
    emoji_bounds = None
    lines: list[str] = []
    body_size = 32
    line_height = 40
    content_limit = 410

    if is_emoji and os.path.isfile(FONT_EMOJI):
        for size in (116, 108, 100, 92, 84):
            try:
                candidate = ImageFont.truetype(FONT_EMOJI, size)
                bounds = probe_draw.textbbox(
                    (0, 0), text, font=candidate, embedded_color=True
                )
            except (OSError, TypeError, ValueError):
                break
            if bounds[2]-bounds[0] <= content_limit and bounds[3]-bounds[1] <= 160:
                selected_font, emoji_bounds, body_size = candidate, bounds, size
                line_height = bounds[3]-bounds[1]+6
                break
        if selected_font is None:
            is_emoji = False

    if text and not is_emoji:
        # Use a semibold face so Persian joins/dots stay distinct at Telegram display size.
        for size in (33, 32, 31, 30, 29):
            candidate = _font(size, bold=True, rtl=rtl)
            candidate_lines = _wrap(probe_draw, text, candidate, content_limit, rtl)
            candidate_line_height = size+8
            max_lines = 4 if media is not None else 5
            if (len(candidate_lines) <= max_lines
                    and candidate_line_height*len(candidate_lines) <= 220):
                selected_font = candidate
                lines = candidate_lines
                body_size = size
                line_height = candidate_line_height
                break
        if selected_font is None:
            raise StickerRenderError("text_too_long")

    line_width = max(
        (_width(probe_draw, line, selected_font, rtl) for line in lines),
        default=0.0
    )

    header_font = _font(20, bold=True, rtl=_rtl(name), italic=True)
    header_name_width = _width(
        probe_draw, str(name or "کاربر")[:34], header_font, _rtl(name)
    )
    header_time_font = (
        ImageFont.truetype(FONT_TIME, 17)
        if os.path.isfile(FONT_TIME) else _font(17)
    )
    header_width = (
        header_name_width + probe_draw.textlength(str(clock or ""), font=header_time_font) + 72
    )
    media_width = media_base_size[0] if media else 0
    content_width = max(line_width, media_width, header_width)

    avatar_size = 78
    avatar_gap = 12
    bubble_width = max(270, min(410, int(math.ceil(content_width+82))))
    inner_width = bubble_width-54

    if text and not is_emoji and selected_font:
        lines = _wrap(probe_draw, text, selected_font, inner_width, rtl)
        if len(lines) > (4 if media is not None else 5):
            raise StickerRenderError("text_too_long")
        line_width = max(
            _width(probe_draw, line, selected_font, rtl) for line in lines
        )
    elif is_emoji and selected_font and emoji_bounds:
        line_width = emoji_bounds[2]-emoji_bounds[0]

    text_height = (
        line_height*len(lines) if lines
        else (line_height if is_emoji and selected_font else 0)
    )
    media_height = media_base_size[1] if media else 0
    media_gap = 9 if media is not None and text else 0

    # Compact vertical metrics: the text block is centered in the body region.
    top_padding = 11
    header_height = 26
    header_body_gap = 4
    bottom_padding = 11
    body_content_height = media_height + media_gap + text_height
    if body_content_height == 0:
        body_content_height = 34
    bubble_height = top_padding + header_height + header_body_gap + body_content_height + bottom_padding
    bubble_height = max(92, bubble_height)

    group_width = avatar_size+avatar_gap+bubble_width
    canvas_height = max(166, bubble_height+46)
    group_left = (SIZE-group_width)//2
    bubble_left = group_left+avatar_size+avatar_gap
    bubble_top = (canvas_height-bubble_height)//2
    bubble_right = bubble_left+bubble_width
    bubble_bottom = bubble_top+bubble_height

    canvas = Image.new("RGBA", (SIZE*scale, canvas_height*scale), (0, 0, 0, 0))

    # Crop shadows to the bubble bounds; keeps the 3x renderer fast.
    shadow_margin = round(16*scale)
    shadow_width = (bubble_right-bubble_left)*scale + shadow_margin*2
    shadow_height = bubble_height*scale + shadow_margin*2
    glow = Image.new("RGBA", (shadow_width, shadow_height), (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle(
        (shadow_margin, shadow_margin, shadow_margin+(bubble_right-bubble_left)*scale,
         shadow_margin+bubble_height*scale),
        radius=round(27*scale), fill=(163, 128, 226, 58)
    )
    glow = glow.filter(ImageFilter.GaussianBlur(13*scale))
    canvas.alpha_composite(
        glow, (bubble_left*scale-shadow_margin, bubble_top*scale-shadow_margin)
    )

    shadow = Image.new("RGBA", (shadow_width, shadow_height), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (shadow_margin, shadow_margin+round(5*scale),
         shadow_margin+(bubble_right-bubble_left)*scale,
         shadow_margin+(bubble_height+5)*scale),
        radius=round(25*scale), fill=(2, 1, 10, 112)
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(8*scale))
    canvas.alpha_composite(
        shadow, (bubble_left*scale-shadow_margin, bubble_top*scale-shadow_margin)
    )

    _glass_panel(canvas, (bubble_left, bubble_top, bubble_right, bubble_bottom), radius=24)
    _header(canvas, name, clock, bubble_top, bubble_left, bubble_right)

    body_top = bubble_top+top_padding+header_height+header_body_gap
    body_bottom = bubble_bottom-bottom_padding
    body_center_y = (body_top+body_bottom)/2
    body_group_height = media_height+media_gap+text_height
    body_group_top = body_center_y-body_group_height/2

    current_y = body_group_top
    if media is not None:
        media_mask = Image.new("L", media.size, 0)
        ImageDraw.Draw(media_mask).rounded_rectangle(
            (0, 0, media.width-1, media.height-1), radius=round(16*scale), fill=255
        )
        media.putalpha(media_mask)
        media_x = bubble_left+(bubble_width-media_base_size[0])//2
        canvas.alpha_composite(
            media, (round(media_x*scale), round(current_y*scale))
        )
        current_y += media_height+media_gap

    draw = ImageDraw.Draw(canvas)
    center_x = ((bubble_left+bubble_right)/2)*scale
    if is_emoji and selected_font and emoji_bounds:
        emoji_font = ImageFont.truetype(FONT_EMOJI, round(body_size*scale))
        scaled_bounds = draw.textbbox((0, 0), text, font=emoji_font, embedded_color=True)
        emoji_width = scaled_bounds[2]-scaled_bounds[0]
        x = center_x-emoji_width/2-scaled_bounds[0]
        y = current_y*scale + (text_height*scale-(scaled_bounds[3]-scaled_bounds[1]))/2-scaled_bounds[1]
        draw.text((round(x), round(y)), text, font=emoji_font, embedded_color=True)
    elif lines and selected_font:
        body_font = _font(body_size*scale, bold=True, rtl=rtl)
        text_value = "\n".join(lines)
        spacing = round(4*scale)
        center_y = (current_y+text_height/2)*scale
        _draw_embossed_text(
            draw, text_value, body_font, (center_x, center_y),
            spacing, rtl, scale
        )

    avatar_top = bubble_top+(bubble_height-avatar_size)//2
    _avatar(canvas, avatar_bytes, name, sender_seed, group_left, avatar_top, size=avatar_size)

    final = canvas.resize((SIZE, canvas_height), Image.Resampling.LANCZOS)
    return _to_webp(final)

def _png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()

def _overlay(
    name: str,
    clock: str,
    avatar: bytes | None,
    seed: str,
    caption: str,
    video_height: int,
) -> bytes:
    canvas = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    _glass_panel(canvas, (8, 8, 504, 504), radius=30)
    _avatar(canvas, avatar, name, seed, 24, 22, size=46)
    _header(canvas, name, clock, 8, 82, 488)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        (24, 126, 488, 126+video_height), radius=20,
        fill=(24, 21, 29, 248), outline=(125, 112, 145, 150), width=1
    )
    if caption:
        rtl = _rtl(caption)
        font = _font(18, rtl=rtl)
        lines = _wrap(draw, caption[:120], font, 420, rtl)[:2]
        caption_x = 488-42 if rtl else 42
        draw.multiline_text(
            (caption_x, 138+video_height), "\n".join(lines), font=font,
            fill=(245, 242, 250, 255), spacing=4,
            align="right" if rtl else "left",
            anchor="ra" if rtl else "la",
            direction="rtl" if rtl and features.check("raqm") else None,
            language="fa" if rtl and features.check("raqm") else None
        )
    return _png(canvas)

def _extension(data: bytes) -> str:
    if data.startswith((b"GIF87a",b"GIF89a")): return ".gif"
    if data.startswith(b"\x1aE\xdf\xa3"): return ".webm"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP": return ".webp"
    return ".mp4"

def render_video_sticker(media_bytes: bytes, name: str, clock: str,
                         avatar_bytes: bytes | None = None,
                         message_text: str = "", sender_seed: str = "") -> bytes:
    if not media_bytes: raise StickerRenderError("unsupported_content")
    if len(media_bytes) > 16*1024*1024: raise StickerRenderError("media_too_large")
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg: raise StickerRenderError("video_encoder_unavailable")
    caption = " ".join(str(message_text or "").split())[:120]
    video_height = 300 if caption else 340
    overlay = _overlay(name,clock,avatar_bytes,sender_seed,caption,video_height)
    with tempfile.TemporaryDirectory(prefix="salf1-sticker-") as directory:
        root = Path(directory)
        source, overlay_file, output = root/("source"+_extension(media_bytes)), root/"overlay.png", root/"sticker.webm"
        source.write_bytes(media_bytes); overlay_file.write_bytes(overlay)
        filters = (f"[0:v]trim=duration=3,setpts=PTS-STARTPTS,fps=20,scale=464:{video_height}:force_original_aspect_ratio=decrease,"
            f"pad=464:{video_height}:(ow-iw)/2:(oh-ih)/2:color=black@0,format=yuva420p[clip];"
            "[1:v]format=yuva420p[base];[base][clip]overlay=24:126:shortest=1:format=auto,format=yuva420p[out]")
        deadline = time.monotonic()+45
        for crf in (38,42,46,50,54):
            remaining = deadline-time.monotonic()
            if remaining <= 1: raise StickerRenderError("video_encode_timeout")
            try:
                result = subprocess.run([ffmpeg,"-hide_banner","-loglevel","error","-y",
                    "-stream_loop","-1","-i",str(source),"-loop","1","-i",str(overlay_file),
                    "-filter_complex",filters,"-map","[out]","-an","-t","3","-r","20",
                    "-c:v","libvpx-vp9","-b:v","0","-crf",str(crf),"-deadline","good",
                    "-cpu-used","5","-row-mt","1","-auto-alt-ref","0","-pix_fmt","yuva420p",str(output)],
                    capture_output=True,text=True,timeout=min(15,remaining),check=False)
            except subprocess.TimeoutExpired as exc:
                raise StickerRenderError("video_encode_timeout") from exc
            if result.returncode == 0 and output.exists():
                payload = output.read_bytes()
                if len(payload) <= MAX_VIDEO_BYTES: return payload
        raise StickerRenderError("video_output_too_large")

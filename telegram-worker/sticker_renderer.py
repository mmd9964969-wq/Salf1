"""SALF1 message-to-sticker renderer: transparent WEBP and VP9 WEBM."""
from __future__ import annotations
import hashlib, io, math, os, shutil, subprocess, tempfile, time, unicodedata
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features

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
    size: int = 44,
) -> None:
    face = None
    if data:
        try:
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height <= MAX_IMAGE_PIXELS:
                    face = ImageOps.fit(
                        source.convert("RGB"), (size, size),
                        method=Image.Resampling.LANCZOS, centering=(0.5, 0.42)
                    )
        except Exception:
            face = None
    if face is None:
        digest = hashlib.sha256(str(seed or name).encode("utf-8", "ignore")).digest()
        face = Image.new(
            "RGB", (size, size),
            (54 + digest[0] % 90, 48 + digest[1] % 80, 68 + digest[2] % 90)
        )
        draw = ImageDraw.Draw(face)
        initial = next((ch for ch in str(name) if ch.isalnum()), "?")
        font = _font(max(18, size // 2), bold=True, rtl=_rtl(initial))
        bounds = draw.textbbox((0, 0), initial, font=font)
        draw.text(
            ((size - (bounds[2]-bounds[0]))/2, (size-(bounds[3]-bounds[1]))/2-bounds[1]),
            initial, font=font, fill="white"
        )

    # Soft outer rim and a crisp white profile ring, matching the reference.
    halo = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((x-2, y-2, x+size+2, y+size+2), fill=(225, 214, 242, 35))
    canvas.alpha_composite(halo.filter(ImageFilter.GaussianBlur(5)))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size-1, size-1), fill=255)
    canvas.paste(face.convert("RGBA"), (x, y), mask)
    ImageDraw.Draw(canvas).ellipse(
        (x, y, x+size-1, y+size-1), outline=(250, 248, 253, 238), width=2
    )


def _glass_panel(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    radius: int = 20,
) -> None:
    """Render a translucent plum glass panel with a soft specular reflection."""
    left, top, right, bottom = box
    width, height = right-left+1, bottom-top+1
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    gradient = ImageDraw.Draw(layer)
    stops = ((66, 55, 83), (52, 43, 69), (43, 35, 57))
    for y in range(height):
        point = y / max(1, height-1)
        if point < 0.52:
            ratio = point / 0.52
            start, end = stops[0], stops[1]
        else:
            ratio = (point-0.52) / 0.48
            start, end = stops[1], stops[2]
        color = tuple(round(start[i] + (end[i]-start[i])*ratio) for i in range(3))
        gradient.line((0, y, width, y), fill=(*color, 232))

    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, width-1, height-1), radius=radius, fill=255
    )
    layer.putalpha(mask.point(lambda value: round(value * 232 / 255)))
    canvas.alpha_composite(layer, (left, top))

    # Blurred highlight trapped inside the glass surface.
    reflection = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    rd = ImageDraw.Draw(reflection)
    rd.ellipse((8, -8, int(width*0.72), 22), fill=(218, 198, 244, 24))
    rd.line((18, 2, width-18, 2), fill=(250, 244, 255, 58), width=1)
    reflection.putalpha(reflection.getchannel("A").point(lambda value: round(value * 0.9)))
    canvas.alpha_composite(reflection.filter(ImageFilter.GaussianBlur(5)), (left, top))

    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(
        box, radius=radius, outline=(160, 143, 187, 200), width=1
    )
    draw.line(
        (left+22, top+2, right-22, top+2),
        fill=(246, 239, 255, 52), width=1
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


def _draw_header_ornament(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    """Small hand-drawn wing mark; avoids platform-dependent missing glyphs."""
    color = (220, 213, 235, 235)
    draw.line((x, y+5, x+4, y, x+8, y+3), fill=color, width=1)
    draw.line((x+3, y+6, x+7, y+2, x+11, y+4), fill=color, width=1)
    draw.line((x+5, y+7, x+8, y+5, x+11, y+6), fill=color, width=1)


def _header(
    canvas: Image.Image,
    name: str,
    clock: str,
    top: int,
    left: int,
    right: int,
) -> None:
    draw = ImageDraw.Draw(canvas)
    safe_name = " ".join(str(name or "کاربر").split())[:34] or "کاربر"
    clock = str(clock or "")
    rtl = _rtl(safe_name)
    name_font = _font(14, bold=True, rtl=rtl, italic=True)
    time_font = ImageFont.truetype(FONT_TIME, 13) if os.path.isfile(FONT_TIME) else _font(13)
    y = top + 8

    if rtl:
        time_width = draw.textlength(clock, font=time_font)
        name_width = _width(draw, safe_name, name_font, True)
        if features.check("raqm"):
            draw.text(
                (right-14-name_width, y), safe_name, font=name_font,
                fill=(157, 188, 239, 255), direction="rtl", language="fa",
            )
        else:
            draw.text(
                (right-14-name_width, y), safe_name, font=name_font,
                fill=(157, 188, 239, 255),
            )
        draw.text(
            (right-14-name_width-7-time_width, y+1), clock,
            font=time_font, fill=(211, 203, 226, 255)
        )
        _draw_header_ornament(draw, right-14-name_width-7-time_width-16, y+2)
        return

    x = left + 14
    draw.text((x, y), "–", font=name_font, fill=(151, 183, 238, 255))
    x += draw.textlength("–", font=name_font) + 3
    name_width = _draw_tracked(
        draw, (x, y), safe_name, name_font,
        (151, 183, 238, 255), tracking=1.15
    )
    x += name_width + 6
    draw.text((x, y+1), clock, font=time_font, fill=(211, 203, 226, 255))
    x += draw.textlength(clock, font=time_font) + 5
    _draw_header_ornament(draw, int(x), y+2)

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
    for quality in (92, 86, 80, 74, 68):
        result = io.BytesIO()
        image.save(result, "WEBP", quality=quality, method=6)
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
    """Create a compact Telegram message sticker in the reference iOS-glass style."""
    text = str(text or "").strip()
    if len(text) > MAX_TEXT_CHARS:
        raise StickerRenderError("text_too_long")
    if not text and not media_bytes:
        raise StickerRenderError("unsupported_content")

    rtl = _rtl(text)
    media = None
    if media_bytes:
        try:
            with Image.open(io.BytesIO(media_bytes)) as source:
                if source.width * source.height > MAX_IMAGE_PIXELS:
                    raise StickerRenderError("invalid_image")
                media = ImageOps.exif_transpose(source).convert("RGBA")
                media.thumbnail((318, 178), Image.Resampling.LANCZOS)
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
    body_size = 22
    line_height = 26
    content_limit = 318

    if is_emoji and os.path.isfile(FONT_EMOJI):
        for size in (104, 96, 88, 80, 72):
            try:
                candidate = ImageFont.truetype(FONT_EMOJI, size)
                bounds = probe_draw.textbbox(
                    (0, 0), text, font=candidate, embedded_color=True
                )
            except (OSError, TypeError, ValueError):
                break
            if bounds[2]-bounds[0] <= content_limit and bounds[3]-bounds[1] <= 150:
                selected_font, emoji_bounds, body_size = candidate, bounds, size
                line_height = bounds[3]-bounds[1]+4
                break
        if selected_font is None:
            is_emoji = False

    if text and not is_emoji:
        for size in (22, 21, 20, 19, 18):
            candidate = _font(size, rtl=rtl)
            candidate_lines = _wrap(
                probe_draw, text, candidate, content_limit, rtl
            )
            candidate_line_height = size + 4
            max_lines = 4 if media is not None else 5
            if len(candidate_lines) <= max_lines and candidate_line_height*len(candidate_lines) <= 190:
                selected_font = candidate
                lines = candidate_lines
                body_size = size
                line_height = candidate_line_height
                break
        if selected_font is None:
            raise StickerRenderError("text_too_long")

    line_width = 0.0
    if lines and selected_font:
        line_width = max(
            _width(probe_draw, line, selected_font, rtl) for line in lines
        )

    # Calculate a content-sized bubble instead of stretching it across the canvas.
    header_font = _font(14, bold=True, rtl=_rtl(name), italic=True)
    time_font = ImageFont.truetype(FONT_TIME, 13) if os.path.isfile(FONT_TIME) else _font(13)
    header_name_width = _width(probe_draw, str(name or "کاربر")[:34], header_font, _rtl(name))
    header_width = header_name_width + probe_draw.textlength(str(clock or ""), font=time_font) + 42
    media_width = media.width if media else 0
    content_width = max(line_width, media_width, header_width)
    bubble_width = max(190, min(350, int(math.ceil(content_width + 30))))
    inner_width = bubble_width - 30

    # Re-wrap against the actual bubble width, then measure the final height.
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
        line_height * len(lines) if lines
        else (line_height if is_emoji and selected_font else 0)
    )
    media_height = media.height if media else 0
    media_gap = 7 if media is not None and text else 0
    content_gap = 4 if (text_height and (media_height or True)) else 0
    bubble_height = 11 + 16 + content_gap + media_height + media_gap + text_height + 11
    bubble_height = max(62, bubble_height)
    avatar_size = 44
    avatar_gap = 8
    group_width = avatar_size + avatar_gap + bubble_width
    canvas_height = max(126, bubble_height + 46)
    group_left = (SIZE-group_width)//2
    bubble_left = group_left + avatar_size + avatar_gap
    bubble_top = (canvas_height-bubble_height)//2
    bubble_right = bubble_left + bubble_width
    bubble_bottom = bubble_top + bubble_height

    canvas = Image.new("RGBA", (SIZE, canvas_height), (0, 0, 0, 0))

    # Low-opacity lavender bloom and a soft drop shadow create the glass depth.
    glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).rounded_rectangle(
        (bubble_left-5, bubble_top-5, bubble_right+5, bubble_bottom+5),
        radius=23, fill=(164, 125, 216, 32)
    )
    canvas.alpha_composite(glow.filter(ImageFilter.GaussianBlur(12)))
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (bubble_left+1, bubble_top+4, bubble_right+1, bubble_bottom+4),
        radius=20, fill=(4, 2, 12, 105)
    )
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(7)))

    _glass_panel(canvas, (bubble_left, bubble_top, bubble_right, bubble_bottom), radius=20)
    _header(canvas, name, clock, bubble_top, bubble_left, bubble_right)

    body_y = bubble_top + 11 + 16 + content_gap
    if media is not None:
        media = _rounded(media)
        media_x = bubble_left + (bubble_width-media.width)//2
        canvas.alpha_composite(media, (media_x, body_y))
        body_y += media.height + media_gap

    draw = ImageDraw.Draw(canvas)
    if is_emoji and selected_font and emoji_bounds:
        emoji_width = emoji_bounds[2]-emoji_bounds[0]
        x = bubble_left + (bubble_width-emoji_width)//2-emoji_bounds[0]
        draw.text(
            (x, body_y-emoji_bounds[1]), text, font=selected_font,
            embedded_color=True
        )
    elif lines and selected_font:
        body_x = bubble_right-15 if rtl else bubble_left+15
        draw.multiline_text(
            (body_x, body_y), "\n".join(lines), font=selected_font,
            fill=(247, 244, 251, 255), spacing=3,
            align="right" if rtl else "left",
            anchor="ra" if rtl else "la",
            direction="rtl" if rtl and features.check("raqm") else None,
            language="fa" if rtl and features.check("raqm") else None,
        )

    avatar_top = bubble_top + (bubble_height-avatar_size)//2
    _avatar(
        canvas, avatar_bytes, name, sender_seed,
        group_left, avatar_top, size=avatar_size
    )
    return _to_webp(canvas)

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

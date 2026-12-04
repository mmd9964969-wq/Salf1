"""SALF1 message-to-sticker renderer: transparent WEBP and VP9 WEBM."""
from __future__ import annotations
import hashlib, io, os, shutil, subprocess, tempfile, time, unicodedata
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, features

SIZE = 512
MAX_STATIC_BYTES = 512 * 1024
MAX_VIDEO_BYTES = 256 * 1024
MAX_IMAGE_PIXELS = 20_000_000
MAX_TEXT_CHARS = 650
FONT_LATIN = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_LATIN_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_ARABIC = "/usr/share/fonts/truetype/noto/NotoSansArabic-Regular.ttf"
FONT_ARABIC_BOLD = "/usr/share/fonts/truetype/noto/NotoSansArabic-Bold.ttf"
FONT_EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"

class StickerRenderError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

def _rtl(text: str) -> bool:
    return any("\u0590" <= char <= "\u08ff" for char in str(text or ""))

def _font(size: int, bold: bool = False, rtl: bool = False):
    if rtl:
        candidates = (FONT_ARABIC_BOLD, FONT_LATIN_BOLD) if bold else (FONT_ARABIC, FONT_LATIN)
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
    except (TypeError, ValueError):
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

def _avatar(canvas: Image.Image, data: bytes | None, name: str, seed: str, top: int) -> None:
    size, x, y = 72, 20, top + 15
    face = None
    if data:
        try:
            with Image.open(io.BytesIO(data)) as source:
                if source.width * source.height <= MAX_IMAGE_PIXELS:
                    face = ImageOps.fit(source.convert("RGB"), (size, size),
                        method=Image.Resampling.LANCZOS, centering=(0.5, 0.42))
        except Exception:
            face = None
    if face is None:
        digest = hashlib.sha256(str(seed or name).encode("utf-8", "ignore")).digest()
        face = Image.new("RGB", (size, size), (54 + digest[0] % 90, 48 + digest[1] % 80, 68 + digest[2] % 90))
        draw = ImageDraw.Draw(face)
        initial = next((ch for ch in str(name) if ch.isalnum()), "?")
        font = _font(34, bold=True, rtl=_rtl(initial))
        bounds = draw.textbbox((0, 0), initial, font=font)
        draw.text(((size - (bounds[2]-bounds[0]))/2, (size-(bounds[3]-bounds[1]))/2-bounds[1]),
                  initial, font=font, fill="white")
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size-1, size-1), fill=255)
    canvas.paste(face.convert("RGBA"), (x, y), mask)
    ImageDraw.Draw(canvas).ellipse((x, y, x+size-1, y+size-1), outline=(255,255,255,215), width=3)

def _glass_panel(canvas: Image.Image, box: tuple[int, int, int, int], radius: int = 28) -> None:
    """Paint a restrained iOS-style glass surface without adding an opaque canvas."""
    left, top, right, bottom = box
    width, height = right-left+1, bottom-top+1
    layer = Image.new("RGBA", (width, height))
    pixels = layer.load()
    top_color = (59, 49, 77)
    middle_color = (49, 41, 62)
    bottom_color = (42, 35, 54)
    split = max(1, (height-1)//2)
    for y in range(height):
        if y <= split:
            ratio = y / split
            start, end = top_color, middle_color
        else:
            ratio = (y-split) / max(1, height-1-split)
            start, end = middle_color, bottom_color
        color = tuple(round(start[i] + (end[i]-start[i])*ratio) for i in range(3))
        for x in range(width):
            pixels[x, y] = (*color, 255)
    mask = Image.new("L", (width, height), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, width-1, height-1), radius=radius, fill=255)
    layer.putalpha(mask)
    canvas.alpha_composite(layer, (left, top))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(box, radius=radius, outline=(145, 128, 169, 210), width=2)
    draw.line((left+24, top+2, right-24, top+2), fill=(246, 239, 255, 58), width=1)


def _header(canvas: Image.Image, name: str, clock: str, avatar: bytes | None, seed: str, top: int) -> None:
    _avatar(canvas, avatar, name, seed, top)
    draw = ImageDraw.Draw(canvas)
    safe_name = " ".join(str(name or "کاربر").split())[:34] or "کاربر"
    is_rtl = _rtl(safe_name)
    name_font = _font(19, bold=True, rtl=is_rtl)
    time_font = _font(16)
    clock = str(clock or "")
    tw = draw.textlength(clock, font=time_font)
    name_right = 474 - tw - 14
    max_name_width = max(72, name_right - 124)
    while safe_name and _width(draw, safe_name, name_font, is_rtl) > max_name_width:
        safe_name = safe_name[:-2].rstrip() + "…"
    name_width = _width(draw, safe_name, name_font, is_rtl)
    name_x = int(name_right-name_width) if is_rtl else 124
    try:
        draw.text((name_x, top+19), safe_name, font=name_font, fill=(225, 214, 242, 255),
                  direction="rtl" if is_rtl else "ltr", language="fa" if is_rtl else None)
    except (TypeError, ValueError):
        draw.text((name_x, top+19), safe_name, font=name_font, fill=(225, 214, 242, 255))
    draw.text((474-tw, top+22), clock, font=time_font, fill=(190, 178, 210, 255))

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

def render_static_sticker(name: str, clock: str, text: str = "",
                          avatar_bytes: bytes | None = None,
                          media_bytes: bytes | None = None, sender_seed: str = "") -> bytes:
    text = str(text or "").strip()
    if len(text) > MAX_TEXT_CHARS:
        raise StickerRenderError("text_too_long")
    if not text and not media_bytes:
        raise StickerRenderError("unsupported_content")
    left, right = 104, 494
    content_width = right-left-44
    rtl = _rtl(text)
    media = None
    if media_bytes:
        try:
            with Image.open(io.BytesIO(media_bytes)) as source:
                if source.width * source.height > MAX_IMAGE_PIXELS:
                    raise StickerRenderError("invalid_image")
                media = ImageOps.exif_transpose(source).convert("RGBA")
                media.thumbnail((content_width, 228), Image.Resampling.LANCZOS)
        except StickerRenderError:
            raise
        except Exception as exc:
            raise StickerRenderError("invalid_image") from exc

    lines, selected_font, body_size, line_height = [], None, 27, 0
    is_emoji, emoji_bounds = bool(text and _emoji_only(text)), None
    probe = Image.new("RGBA", (SIZE, SIZE), (0,0,0,0))
    probe_draw = ImageDraw.Draw(probe)
    if is_emoji and os.path.isfile(FONT_EMOJI):
        for size in (109, 96, 84, 72):
            try:
                candidate = ImageFont.truetype(FONT_EMOJI, size)
                bounds = probe_draw.textbbox((0,0), text, font=candidate, embedded_color=True)
            except (OSError, TypeError, ValueError):
                break
            if bounds[2]-bounds[0] <= content_width and bounds[3]-bounds[1] <= 150:
                selected_font, emoji_bounds, body_size = candidate, bounds, size
                line_height = bounds[3]-bounds[1]+8
                break
        if selected_font is None:
            is_emoji = False
    if text and not is_emoji:
        for size in (27,25,23,21,19,17):
            candidate = _font(size, rtl=rtl)
            candidate_lines = _wrap(probe_draw, text, candidate, content_width, rtl)
            candidate_height = size+10
            max_lines = 3 if media is not None else 9
            if len(candidate_lines) <= max_lines and candidate_height*len(candidate_lines) <= 240:
                selected_font, lines, body_size, line_height = candidate, candidate_lines, size, candidate_height
                break
        if selected_font is None:
            raise StickerRenderError("text_too_long")

    text_height = line_height if is_emoji else len(lines)*line_height
    media_height = media.height if media else 0
    gap = 14 if media and text else 0
    body_height = media_height+gap+text_height
    bubble_height = max(120, 20+27+14+body_height+22)
    canvas_height = max(220, min(SIZE, bubble_height+48))
    top = (canvas_height-bubble_height)//2
    canvas = Image.new("RGBA", (SIZE,canvas_height), (0,0,0,0))
    shadow = Image.new("RGBA", canvas.size, (0,0,0,0))
    ImageDraw.Draw(shadow).rounded_rectangle((left+2,top+6,right+2,top+bubble_height+6),
        radius=28, fill=(0,0,0,100))
    canvas.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(9)))
    _glass_panel(canvas, (left, top, right, top+bubble_height), radius=28)
    _header(canvas, name, clock, avatar_bytes, sender_seed, top)
    y = top+68
    if media is not None:
        media = _rounded(media)
        canvas.alpha_composite(media, (left+(right-left-media.width)//2, y))
        y += media.height+gap
    draw = ImageDraw.Draw(canvas)
    if is_emoji and selected_font and emoji_bounds:
        emoji_width = emoji_bounds[2]-emoji_bounds[0]
        x = left+(right-left-emoji_width)//2-emoji_bounds[0]
        draw.text((x,y-emoji_bounds[1]), text, font=selected_font, embedded_color=True)
    elif lines and selected_font:
        body_x = right-21 if rtl else left+21
        draw.multiline_text((body_x,y), "\n".join(lines), font=selected_font,
            fill=(250,248,253,255), spacing=max(2,body_size//4),
            align="right" if rtl else "left",
            anchor="ra" if rtl else "la",
            direction="rtl" if rtl and features.check("raqm") else None,
            language="fa" if rtl and features.check("raqm") else None)
    return _to_webp(canvas)

def _png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, "PNG", optimize=True)
    return output.getvalue()

def _overlay(name: str, clock: str, avatar: bytes | None, seed: str,
             caption: str, video_height: int) -> bytes:
    canvas = Image.new("RGBA", (SIZE,SIZE), (0,0,0,0))
    _glass_panel(canvas, (8, 8, 504, 504), radius=30)
    _header(canvas, name, clock, avatar, seed, 12)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((24,126,488,126+video_height), radius=20, fill=(24,21,29,255))
    if caption:
        rtl = _rtl(caption)
        font = _font(18, rtl=rtl)
        lines = _wrap(draw, caption[:120], font, 420, rtl)[:2]
        caption_x = 488-42 if rtl else 42
        draw.multiline_text((caption_x,138+video_height), "\n".join(lines), font=font,
            fill=(245,242,250,255), spacing=4, align="right" if rtl else "left",
            anchor="ra" if rtl else "la",
            direction="rtl" if rtl and features.check("raqm") else None,
            language="fa" if rtl and features.check("raqm") else None)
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

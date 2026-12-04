import io
import shutil
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image, features
from sticker_renderer import (StickerRenderError, _avatar, _centered_text_origin, _font, render_static_sticker, render_video_sticker, static_sticker_dimensions)

class StickerRendererTests(unittest.TestCase):
    def test_text_message_is_transparent_webp(self):
        data=render_static_sticker("Aizen","22:25","دختر با انرژی فقط الهام",sender_seed="123")
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.format,"WEBP")
            self.assertEqual(image.mode,"RGBA")
            self.assertEqual(image.width,512)
            self.assertLessEqual(image.height,512)
            self.assertEqual(image.getpixel((0,0))[3],0)
            self.assertLessEqual(len(data), 512*1024)
            self.assertEqual(data[12:16], b"VP8L", "text-only sticker must use lossless WebP")
    def test_photo_and_caption(self):
        source=io.BytesIO()
        Image.new("RGB",(320,180),(180,90,60)).save(source,"PNG")
        data=render_static_sticker("نسترن","12:34","توضیح عکس",media_bytes=source.getvalue())
        width,height=static_sticker_dimensions(data)
        self.assertEqual(width,512)
        self.assertGreater(height,220)
    def test_emoji_message(self):
        data=render_static_sticker("User","09:15","🔥😂",sender_seed="789")
        self.assertEqual(static_sticker_dimensions(data)[0],512)

    def test_persian_rtl_message_keeps_sticker_canvas_and_transparency(self):
        data=render_static_sticker(
            "Aizen", "22:25", "دختر با انرژی فقط الهام", sender_seed="123"
        )
        with Image.open(io.BytesIO(data)) as image:
            self.assertTrue(features.check("raqm"), "Pillow must support RAQM for shaped Persian text")
            self.assertEqual(image.format, "WEBP")
            self.assertEqual(image.mode, "RGBA")
            self.assertEqual(image.size[0], 512)
            self.assertLessEqual(image.size[1], 512)
            self.assertEqual(image.getpixel((0, 0))[3], 0)
            self.assertIsNotNone(image.getchannel("A").getbbox())

    def test_short_message_uses_larger_balanced_card_layout(self):
        data=render_static_sticker(
            "Aizen", "22:25", "دختر با انرژی فقط الهام", sender_seed="123"
        )
        with Image.open(io.BytesIO(data)) as image:
            bbox = image.getchannel("A").getbbox()
            self.assertIsNotNone(bbox)
            self.assertLessEqual(image.height, 190)
            self.assertGreaterEqual(image.height, 166)

    def test_avatar_is_circular_without_white_outline(self):
        canvas = Image.new("RGBA", (512, 220), (0, 0, 0, 0))
        source = io.BytesIO()
        Image.new("RGB", (64, 64), (35, 40, 45)).save(source, "PNG")
        _avatar(canvas, source.getvalue(), "A", "seed", 100, 70, size=78)
        # A boundary pixel should retain the source color, not be painted white.
        pixel = canvas.getpixel((100, 70+39))
        self.assertLess(pixel[0], 90)
        self.assertLess(pixel[1], 100)
        self.assertLess(pixel[2], 110)

    def test_persian_body_text_origin_is_centered(self):
        canvas = Image.new("RGBA", (1536, 480), (0, 0, 0, 0))
        draw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"]).Draw(canvas)
        font = _font(96, bold=True, rtl=True)
        kwargs = {"direction": "rtl", "language": "fa"}
        value = "سلاممم"
        x, y = _centered_text_origin(
            draw, value, font, (768, 240), spacing=12, direction_kwargs=kwargs
        )
        bounds = draw.multiline_textbbox(
            (round(x), round(y)), value, font=font, spacing=12,
            align="center", **kwargs
        )
        self.assertAlmostEqual((bounds[0]+bounds[2])/2, 768, delta=1)
        self.assertAlmostEqual((bounds[1]+bounds[3])/2, 240, delta=1)

    def test_glass_message_surface_has_a_soft_vertical_tone(self):
        data=render_static_sticker("Aizen", "22:25", "سلام", sender_seed="123")
        with Image.open(io.BytesIO(data)) as image:
            center_y = image.height // 2
            upper = image.getpixel((195, center_y - 18))[:3]
            lower = image.getpixel((195, center_y + 18))[:3]
            self.assertNotEqual(upper, lower)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg not installed")
    def test_animated_gif_becomes_webm_video_sticker(self):
        frames = [
            Image.new("RGBA", (96, 96), (220, 40, 50, 255)),
            Image.new("RGBA", (96, 96), (30, 120, 220, 255)),
        ]
        source = io.BytesIO()
        frames[0].save(
            source,
            format="GIF",
            save_all=True,
            append_images=frames[1:],
            duration=150,
            loop=0,
        )
        sticker = render_video_sticker(
            source.getvalue(), "Aizen", "22:25", sender_seed="123"
        )
        self.assertEqual(sticker[:4], bytes((0x1A, 0x45, 0xDF, 0xA3)))
        self.assertLessEqual(len(sticker), 256 * 1024)

    def test_empty_message_rejected(self):
        with self.assertRaises(StickerRenderError) as error:
            render_static_sticker("User","09:15")
        self.assertEqual(error.exception.code,"unsupported_content")
    def test_long_text_rejected_not_truncated(self):
        with self.assertRaises(StickerRenderError) as error:
            render_static_sticker("User","09:15","سلام "*140)
        self.assertEqual(error.exception.code,"text_too_long")

if __name__=="__main__":
    unittest.main()

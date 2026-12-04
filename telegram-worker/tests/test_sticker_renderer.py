import io
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PIL import Image
from sticker_renderer import StickerRenderError, render_static_sticker, static_sticker_dimensions

class StickerRendererTests(unittest.TestCase):
    def test_text_message_is_transparent_webp(self):
        data=render_static_sticker("Aizen","22:25","دختر با انرژی فقط الهام",sender_seed="123")
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.format,"WEBP")
            self.assertEqual(image.mode,"RGBA")
            self.assertEqual(image.width,512)
            self.assertLessEqual(image.height,512)
            self.assertEqual(image.getpixel((0,0))[3],0)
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

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sticker_transport import StickerTransportError, send_telegram_sticker


class DocumentAttributeSticker:
    pass


class DocumentAttributeImageSize:
    def __init__(self, w, h):
        self.w, self.h = w, h


class DocumentAttributeVideo:
    def __init__(self, duration, w, h, nosound):
        self.duration, self.w, self.h, self.nosound = duration, w, h, nosound


class FakeTelegramClient:
    def __init__(self):
        self.call = None

    async def send_file(self, entity, payload, **kwargs):
        self.call = (entity, payload, kwargs)
        return "sent-message"


def webp_payload():
    body = b"webp-test-data"
    return b"RIFF" + (len(body) + 4).to_bytes(4, "little") + b"WEBP" + body


def webm_payload():
    return bytes((0x1A, 0x45, 0xDF, 0xA3)) + b"webm-test-data"


class StickerTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_static_sticker_is_sent_as_sticker_document_not_force_file(self):
        client = FakeTelegramClient()
        attrs = [
            DocumentAttributeImageSize(512, 220),
            DocumentAttributeSticker(),
        ]
        result = await send_telegram_sticker(
            client, -100123, webp_payload(), "image/webp", attrs, reply_to=77
        )

        self.assertEqual(result, "sent-message")
        entity, payload, kwargs = client.call
        self.assertEqual(entity, -100123)
        self.assertEqual(payload, webp_payload())
        self.assertIs(kwargs["force_document"], False)
        self.assertEqual(kwargs["mime_type"], "image/webp")
        self.assertEqual(kwargs["reply_to"], 77)
        self.assertIsNone(kwargs["caption"])
        self.assertFalse(kwargs["allow_cache"])
        self.assertTrue(any(type(item).__name__ == "DocumentAttributeSticker"
                            for item in kwargs["attributes"]))

    async def test_video_sticker_is_silent_and_uses_video_webm(self):
        client = FakeTelegramClient()
        attrs = [
            DocumentAttributeVideo(3, 512, 512, nosound=True),
            DocumentAttributeSticker(),
        ]
        await send_telegram_sticker(
            client, 123, webm_payload(), "video/webm", attrs, reply_to=88
        )

        _, _, kwargs = client.call
        self.assertIs(kwargs["force_document"], False)
        self.assertEqual(kwargs["mime_type"], "video/webm")
        self.assertTrue(kwargs["nosound_video"])
        self.assertEqual(kwargs["reply_to"], 88)

    async def test_rejects_missing_sticker_attribute(self):
        client = FakeTelegramClient()
        with self.assertRaises(StickerTransportError) as error:
            await send_telegram_sticker(
                client, 123, webp_payload(), "image/webp",
                [DocumentAttributeImageSize(512, 220)]
            )
        self.assertEqual(str(error.exception), "missing_sticker_attribute")
        self.assertIsNone(client.call)

    async def test_rejects_wrong_webp_signature(self):
        client = FakeTelegramClient()
        with self.assertRaises(StickerTransportError) as error:
            await send_telegram_sticker(
                client, 123, b"not-webp", "image/webp",
                [DocumentAttributeImageSize(512, 220), DocumentAttributeSticker()]
            )
        self.assertEqual(str(error.exception), "invalid_webp_payload")
        self.assertIsNone(client.call)

    async def test_rejects_video_longer_than_telegram_sticker_limit(self):
        client = FakeTelegramClient()
        attrs = [
            DocumentAttributeVideo(3.1, 512, 512, nosound=True),
            DocumentAttributeSticker(),
        ]
        with self.assertRaises(StickerTransportError) as error:
            await send_telegram_sticker(
                client, 123, webm_payload(), "video/webm", attrs
            )
        self.assertEqual(
            str(error.exception), "invalid_video_sticker_dimensions_or_duration"
        )
        self.assertIsNone(client.call)


if __name__ == "__main__":
    unittest.main()

import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from video_note import is_video_note_command, message_is_video, send_video_note


def test_command_words():
    assert is_video_note_command("ویدیو گرد")
    assert is_video_note_command("  ویدیوی گرد ")
    assert not is_video_note_command("ویدیو")
    assert not is_video_note_command("ویدیو گرد کن")
    assert not is_video_note_command("")


def test_message_is_video():
    assert message_is_video(SimpleNamespace(video=object(), video_note=None, document=None))
    assert message_is_video(SimpleNamespace(video=None, video_note=object(), document=None))
    doc = SimpleNamespace(mime_type="video/mp4")
    assert message_is_video(SimpleNamespace(video=None, video_note=None, document=doc))
    assert not message_is_video(SimpleNamespace(video=None, video_note=None, document=None))
    assert not message_is_video(None)


class FakeClient:
    def __init__(self):
        self.sent = None

    async def download_media(self, message, file=None):
        with open(file, "wb") as fh:
            fh.write(b"fake-video")
        return file

    async def send_file(self, entity, path, **kwargs):
        self.sent = (entity, path, kwargs)
        return SimpleNamespace(id=99)


def test_send_video_note_sends_round():
    client = FakeClient()
    sent_id = asyncio.run(send_video_note(client, "chat", object(), reply_to=7))
    assert sent_id == 99
    entity, _path, kwargs = client.sent
    assert entity == "chat"
    assert kwargs["video_note"] is True
    assert kwargs["reply_to"] == 7


if __name__ == "__main__":
    test_command_words()
    test_message_is_video()
    test_send_video_note_sends_round()
    print("video_note tests passed")

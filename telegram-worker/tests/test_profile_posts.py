import asyncio
import io
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PIL import Image

import profile_posts
from profile_posts import DISPLAY_ORDER, UPLOAD_ORDER, classify_image, parse_command


def image_bytes(part):
    path = os.path.join(
        os.path.dirname(__file__),
        "..",
        "..",
        "..",
        "imagine_media",
        "story-dark-eye",
        f"story-part-{part}.jpg",
    )
    if os.path.exists(path):
        with open(path, "rb") as handle:
            return handle.read()
    # CI/repo checkout has no artwork; synthesize the exact average hash.
    target = profile_posts.TARGET_HASHES[part]
    pixels = []
    for shift in range(255, -1, -1):
        pixels.append(255 if (target >> shift) & 1 else 0)
    image = Image.new("L", (16, 16))
    image.putdata(pixels)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


class FakeStory:
    def __init__(self, story_id, part, pinned=True):
        self.id = story_id
        self.part = part
        self.pinned = pinned
        self.media = SimpleNamespace(photo=object())
        self.caption = None
        self.entities = None
        self.media_areas = None
        self.albums = None
        self.music = None
        self.noforwards = None
        self.privacy = []
        self.public = True
        self.contacts = False
        self.close_friends = False


class FakeClient:
    def __init__(self):
        # Current profile: eye (2) newest/left, left smoke (1) older/right.
        # Right smoke (3) was never posted; it arrives as a document message.
        self.pinned = [FakeStory(20, 2), FakeStory(10, 1)]
        self.archive = []
        self.pinned_to_top = []
        self.next_id = 100
        self.uploaded_parts = []
        self.archived_ids = []

    async def get_me(self):
        return SimpleNamespace(id=9286109307)

    async def get_input_entity(self, value):
        return value

    async def get_messages(self, entity, limit=None):
        if entity != "@FarvahrSelfBot":
            return []
        return [
            SimpleNamespace(
                media=object(),
                document=SimpleNamespace(mime_type="image/jpeg"),
                data=image_bytes(3),
            )
        ]

    async def download_media(self, media, file=None):
        if getattr(media, "data", None):
            return media.data
        for story in self.pinned + self.archive:
            if story.media is media:
                return image_bytes(story.part)
        return None

    async def upload_file(self, data, file_name=None):
        part = classify_image(data)
        self.uploaded_parts.append(part)
        return SimpleNamespace(part=part)

    async def __call__(self, request):
        name = type(request).__name__
        if name == "GetPinnedStoriesRequest":
            return SimpleNamespace(
                stories=list(self.pinned), pinned_to_top=list(self.pinned_to_top)
            )
        if name == "GetStoriesArchiveRequest":
            return SimpleNamespace(stories=list(self.archive), pinned_to_top=[])
        if name == "CanSendStoryRequest":
            return SimpleNamespace(count_remains=10)
        if name == "TogglePinnedRequest":
            if request.pinned:
                known = {story.id for story in self.pinned}
                for story_id in request.id:
                    if story_id not in known:
                        # Replacement stories are appended by SendStory below;
                        # old rollback stories come from the archive list.
                        for story in self.archive:
                            if story.id == story_id:
                                self.pinned.append(story)
            else:
                self.archived_ids.extend(request.id)
                removed = [s for s in self.pinned if s.id in request.id]
                self.pinned = [s for s in self.pinned if s.id not in request.id]
                self.archive.extend(removed)
            return request.id
        if name == "SendStoryRequest":
            self.next_id += 1
            story = FakeStory(self.next_id, request.media.file.part)
            self.pinned.insert(0, story)
            return SimpleNamespace(
                updates=[SimpleNamespace(id=story.id, story=story)]
            )
        if name == "TogglePinnedToTopRequest":
            self.pinned_to_top = list(request.id)
            by_id = {story.id: story for story in self.pinned}
            self.pinned = [by_id[story_id] for story_id in request.id] + [
                story for story in self.pinned if story.id not in request.id
            ]
            return True
        raise AssertionError(name)


class ProfilePostsTests(unittest.TestCase):
    def test_command_and_orders(self):
        self.assertTrue(parse_command("مرتب‌سازی پست پروفایل"))
        self.assertEqual(DISPLAY_ORDER, (1, 2, 3))
        self.assertEqual(UPLOAD_ORDER, (3, 2, 1))

    def test_classifies_each_part(self):
        for part in DISPLAY_ORDER:
            self.assertEqual(classify_image(image_bytes(part)), part)

    def test_archive_and_reupload_correct_order(self):
        client = FakeClient()
        result = asyncio.run(
            profile_posts.reorder_profile_posts(
                client, owner_id=9286109307, pool=None, force=True
            )
        )
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["status"], "restored_and_reuploaded")
        self.assertEqual(client.archived_ids, [20, 10])
        self.assertEqual(client.uploaded_parts, [3])
        self.assertEqual([story.part for story in client.pinned], [1, 2, 3])
        self.assertEqual(client.pinned_to_top, result["story_ids"])


if __name__ == "__main__":
    unittest.main()

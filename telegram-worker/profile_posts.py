"""Safe one-off reorder for Jawati's red/white profile-post triptych.

The profile grid is newest-first.  The connected artwork must therefore be
uploaded as part 3, then part 2, then part 1 so it is displayed as
part 1, part 2, part 3 from left to right.

Nothing is archived until all three source images have been found in the
current pinned posts or the story archive and downloaded successfully.  If an
unrelated post is pinned to the profile, the job stops before changing
anything instead of archiving somebody else's intended profile post.
"""

from __future__ import annotations

import asyncio
import io
import json
import secrets
from dataclasses import dataclass
from typing import Any, Iterable

from PIL import Image
from telethon import functions
from telethon.tl import types as tl_types


JOB_KEY = "red-spiral-eye-profile-triptych-v4"
COMMANDS = {
    "مرتب‌سازی پست پروفایل",
    "مرتب سازی پست پروفایل",
    "ترتیب پست پروفایل",
}
DISPLAY_ORDER = (1, 2, 3)
UPLOAD_ORDER = (3, 2, 1)

# 16x16 average hashes of story-dark-eye/story-part-{1,2,3}.jpg.
TARGET_HASHES = {
    1: int(
        "0001000303e70fff1ffe1ff807f007c06100fd801ff81ffe0fff0079000f00ff",
        16,
    ),
    2: int(
        "fffff7fff0078000000000004001e003f8073e1f00000000e007f01ffc3fff40",
        16,
    ),
    3: int(
        "f800fc00ff00ffc03fe00ffc01fc80f881f803f80ffc7ff0ffc0fa00f0000000",
        16,
    ),
}

_job_lock = asyncio.Lock()


def parse_command(text: str) -> bool:
    return " ".join(str(text or "").strip().split()) in COMMANDS


def average_hash(data: bytes) -> int:
    with Image.open(io.BytesIO(data)) as image:
        small = image.convert("L").resize((16, 16))
        pixels = list(small.tobytes())
    average = sum(pixels) / len(pixels)
    value = 0
    for pixel in pixels:
        value = (value << 1) | int(pixel > average)
    return value


def classify_image(data: bytes) -> int | None:
    """Return triptych part 1/2/3, or None when the match is not certain."""

    try:
        value = average_hash(data)
    except Exception:
        return None
    distances = sorted(
        ((value ^ target).bit_count(), part)
        for part, target in TARGET_HASHES.items()
    )
    best_distance, best_part = distances[0]
    second_distance = distances[1][0]
    # Telegram recompression/resizing changes only a few average-hash bits.
    # The three real parts are more than 100 bits apart, so this is strict.
    if best_distance <= 32 and second_distance - best_distance >= 48:
        return best_part
    return None


@dataclass
class SourceStory:
    part: int
    story: Any
    data: bytes
    pinned: bool
    story_id: int = 0


async def _fetch_stories(client: Any, peer: Any, *, archive: bool, limit: int):
    stories: list[Any] = []
    pinned_to_top: list[int] = []
    offset_id = 0
    while len(stories) < limit:
        request_type = (
            functions.stories.GetStoriesArchiveRequest
            if archive
            else functions.stories.GetPinnedStoriesRequest
        )
        result = await client(
            request_type(peer=peer, offset_id=offset_id, limit=min(100, limit - len(stories)))
        )
        page = list(getattr(result, "stories", None) or [])
        if not archive and offset_id == 0:
            pinned_to_top = [int(value) for value in (getattr(result, "pinned_to_top", None) or [])]
        if not page:
            break
        stories.extend(page)
        next_offset = int(getattr(page[-1], "id", 0) or 0)
        if not next_offset or next_offset == offset_id:
            break
        offset_id = next_offset
        if len(page) < 100:
            break
    return stories[:limit], pinned_to_top


async def _download_story_photo(client: Any, story: Any) -> bytes | None:
    media = getattr(story, "media", None)
    if media is None or getattr(media, "photo", None) is None:
        return None
    data = await client.download_media(media, file=bytes)
    if isinstance(data, (bytes, bytearray)) and data:
        return bytes(data)
    return None


async def _find_message_photo_sources(
    client: Any,
    *,
    missing: set[int],
    template_story: Any = None,
) -> dict[int, SourceStory]:
    """Find a missing part sent as a photo/document to Saved Messages/bot.

    This is only a fallback for a part that was never posted to the profile
    or archive.  The image still has to match the exact triptych hash.
    """

    found: dict[int, SourceStory] = {}
    if not missing:
        return found
    for entity_name in ("me", "@FarvahrSelfBot"):
        if not missing:
            break
        try:
            messages = await client.get_messages(entity_name, limit=50)
        except Exception:
            continue
        for message in messages or []:
            if not missing:
                break
            media = getattr(message, "media", None)
            document = getattr(message, "document", None)
            mime_type = str(getattr(document, "mime_type", "") or "")
            if media is None or (document is not None and not mime_type.startswith("image/")):
                continue
            try:
                data = await client.download_media(message, file=bytes)
            except Exception:
                continue
            if not isinstance(data, (bytes, bytearray)) or not data:
                continue
            part = classify_image(bytes(data))
            if part in missing and part not in found:
                story = template_story
                if story is None:
                    story = type(
                        "PublicStoryTemplate",
                        (),
                        {
                            "caption": None,
                            "entities": None,
                            "media_areas": None,
                            "albums": None,
                            "music": None,
                            "noforwards": None,
                            "privacy": [],
                            "public": True,
                            "contacts": False,
                            "close_friends": False,
                        },
                    )()
                found[part] = SourceStory(
                    part=part, story=story, data=bytes(data), pinned=False
                )
                missing.remove(part)
    return found


async def _input_users(client: Any, user_ids: Iterable[int]):
    result = []
    for user_id in user_ids or []:
        try:
            result.append(await client.get_input_entity(int(user_id)))
        except Exception:
            result.append(tl_types.InputUser(user_id=int(user_id), access_hash=0))
    return result


async def _privacy_rules(client: Any, story: Any):
    """Preserve the source story audience instead of widening it."""

    rules = list(getattr(story, "privacy", None) or [])
    converted = []
    for rule in rules:
        name = type(rule).__name__
        if name == "PrivacyValueAllowAll":
            converted.append(tl_types.InputPrivacyValueAllowAll())
        elif name == "PrivacyValueAllowContacts":
            converted.append(tl_types.InputPrivacyValueAllowContacts())
        elif name == "PrivacyValueAllowCloseFriends":
            converted.append(tl_types.InputPrivacyValueAllowCloseFriends())
        elif name == "PrivacyValueAllowPremium":
            converted.append(tl_types.InputPrivacyValueAllowPremium())
        elif name == "PrivacyValueAllowBots":
            converted.append(tl_types.InputPrivacyValueAllowBots())
        elif name == "PrivacyValueAllowUsers":
            converted.append(
                tl_types.InputPrivacyValueAllowUsers(
                    users=await _input_users(client, getattr(rule, "users", None) or [])
                )
            )
        elif name == "PrivacyValueAllowChatParticipants":
            converted.append(
                tl_types.InputPrivacyValueAllowChatParticipants(
                    chats=[int(value) for value in (getattr(rule, "chats", None) or [])]
                )
            )
        elif name == "PrivacyValueDisallowAll":
            converted.append(tl_types.InputPrivacyValueDisallowAll())
        elif name == "PrivacyValueDisallowContacts":
            converted.append(tl_types.InputPrivacyValueDisallowContacts())
        elif name == "PrivacyValueDisallowBots":
            converted.append(tl_types.InputPrivacyValueDisallowBots())
        elif name == "PrivacyValueDisallowUsers":
            converted.append(
                tl_types.InputPrivacyValueDisallowUsers(
                    users=await _input_users(client, getattr(rule, "users", None) or [])
                )
            )
        elif name == "PrivacyValueDisallowChatParticipants":
            converted.append(
                tl_types.InputPrivacyValueDisallowChatParticipants(
                    chats=[int(value) for value in (getattr(rule, "chats", None) or [])]
                )
            )
    if converted:
        return converted
    # StoryItem flags are the fallback when Telegram omits explicit rules.
    if getattr(story, "close_friends", None):
        return [tl_types.InputPrivacyValueAllowCloseFriends()]
    if getattr(story, "contacts", None):
        return [tl_types.InputPrivacyValueAllowContacts()]
    if getattr(story, "public", None):
        return [tl_types.InputPrivacyValueAllowAll()]
    # Fail closed: never turn a restricted story public by guessing.
    return [tl_types.InputPrivacyValueAllowContacts()]


def _story_id_from_updates(updates: Any) -> int:
    for update in getattr(updates, "updates", None) or []:
        if type(update).__name__ == "UpdateStoryID":
            return int(getattr(update, "id", 0) or 0)
        story = getattr(update, "story", None)
        if story is not None and getattr(story, "id", None):
            return int(story.id)
    story = getattr(updates, "story", None)
    return int(getattr(story, "id", 0) or 0)


async def _init_state(pool: Any) -> None:
    if pool is None:
        return
    await pool.execute(
        """
        create table if not exists salf1_profile_post_jobs (
            job_key text primary key,
            status text not null,
            detail jsonb not null default '{}'::jsonb,
            updated_at timestamptz not null default now()
        )
        """
    )


async def _claim(pool: Any, *, force: bool) -> bool:
    if pool is None:
        return True
    await _init_state(pool)
    row = await pool.fetchrow(
        "select status, updated_at from salf1_profile_post_jobs where job_key=$1",
        JOB_KEY,
    )
    if row is None:
        await pool.execute(
            "insert into salf1_profile_post_jobs(job_key,status) values($1,'running') "
            "on conflict(job_key) do nothing",
            JOB_KEY,
        )
        return True
    status = str(row["status"] or "")
    if status == "done":
        return False
    if status == "running" and not force:
        # A crashed process must not cause duplicate uploads on every restart.
        return False
    if status == "failed" and not force:
        return False
    await pool.execute(
        "update salf1_profile_post_jobs set status='running', updated_at=now() where job_key=$1",
        JOB_KEY,
    )
    return True


async def _finish(pool: Any, status: str, detail: dict[str, Any]) -> None:
    if pool is None:
        return
    await _init_state(pool)
    await pool.execute(
        """
        insert into salf1_profile_post_jobs(job_key,status,detail,updated_at)
        values($1,$2,$3::jsonb,now())
        on conflict(job_key) do update
        set status=excluded.status, detail=excluded.detail, updated_at=now()
        """,
        JOB_KEY,
        status,
        json.dumps(detail, ensure_ascii=False),
    )


async def reorder_profile_posts(
    client: Any,
    *,
    owner_id: int,
    pool: Any = None,
    force: bool = False,
) -> dict[str, Any]:
    """Archive the current triptych profile posts and re-upload them correctly."""

    async with _job_lock:
        if not await _claim(pool, force=force):
            return {"ok": True, "status": "already_done_or_running"}

        try:
            me = await client.get_me()
            if int(getattr(me, "id", 0) or 0) != int(owner_id):
                raise RuntimeError("owner_identity_mismatch")
            peer = await client.get_input_entity("me")

            pinned, pinned_to_top = await _fetch_stories(
                client, peer, archive=False, limit=100
            )
            archived, _ = await _fetch_stories(client, peer, archive=True, limit=300)

            pinned_parts: dict[int, SourceStory] = {}
            unrelated_pinned: list[int] = []
            sources: dict[int, SourceStory] = {}

            # Pinned sources first: they carry the current caption/privacy.
            for story in pinned:
                data = await _download_story_photo(client, story)
                part = classify_image(data) if data else None
                if part is None:
                    unrelated_pinned.append(int(getattr(story, "id", 0) or 0))
                    continue
                source = SourceStory(part=part, story=story, data=data, pinned=True, story_id=int(getattr(story, "id", 0) or 0))
                pinned_parts.setdefault(part, source)
                sources.setdefault(part, source)

            if unrelated_pinned:
                raise RuntimeError("unrelated_pinned_profile_posts")

            # The missing side may already be in the archive.  Search only
            # recent archived stories and stop as soon as all parts are found.
            for story in archived:
                if len(sources) == 3:
                    break
                data = await _download_story_photo(client, story)
                part = classify_image(data) if data else None
                if part is not None and part not in sources:
                    sources[part] = SourceStory(
                        part=part,
                        story=story,
                        data=data,
                        pinned=False,
                        story_id=int(getattr(story, "id", 0) or 0),
                    )

            missing_parts = {part for part in DISPLAY_ORDER if part not in sources}
            if missing_parts:
                template = next(iter(pinned_parts.values()), None)
                sources.update(
                    await _find_message_photo_sources(
                        client,
                        missing=set(missing_parts),
                        template_story=template.story if template else None,
                    )
                )

            missing = [part for part in DISPLAY_ORDER if part not in sources]
            if missing:
                raise RuntimeError(f"missing_triptych_parts:{','.join(map(str, missing))}")

            current_display = [
                part
                for part, _source in sorted(
                    pinned_parts.items(),
                    key=lambda item: int(getattr(item[1].story, "id", 0) or 0),
                    reverse=True,
                )
            ]
            current_ids = [
                int(getattr(pinned_parts[part].story, "id", 0) or 0)
                for part in current_display
            ]
            if current_display == list(DISPLAY_ORDER):
                if pinned_to_top[:3] != current_ids:
                    await client(
                        functions.stories.TogglePinnedToTopRequest(
                            peer=peer, id=current_ids
                        )
                    )
                result = {
                    "ok": True,
                    "status": "already_correct",
                    "display_order": current_display,
                    "story_ids": current_ids,
                }
                await _finish(pool, "done", result)
                return result

            print(
                {
                    "type": "profile_posts.diagnostic",
                    "pinned_count": len(pinned),
                    "archive_count": len(archived),
                    "source_parts": sorted(sources),
                    "existing_parts": sorted(
                        part for part, source in sources.items() if source.story_id
                    ),
                },
                flush=True,
            )
            existing_ids = {
                part: source.story_id
                for part, source in sources.items()
                if source.story_id
            }
            uploads_needed = [
                part for part in UPLOAD_ORDER if part not in existing_ids
            ]
            flood_error = None
            if uploads_needed:
                try:
                    can_send = await client(
                        functions.stories.CanSendStoryRequest(peer=peer)
                    )
                    count_remains = int(getattr(can_send, "count_remains", 0) or 0)
                    if count_remains < len(uploads_needed):
                        flood_error = f"story_limit:{count_remains}"
                except Exception as exc:
                    flood_error = str(exc)[:200]
                if flood_error and not existing_ids:
                    raise RuntimeError(flood_error)

            # Archive = remove from profile.  The stories themselves are not
            # deleted; expired copies remain in the story archive.
            if current_ids:
                await client(
                    functions.stories.TogglePinnedRequest(
                        peer=peer, id=current_ids, pinned=False
                    )
                )

            uploaded: dict[int, int] = {}
            restored: dict[int, int] = {}
            try:
                for part in UPLOAD_ORDER:
                    source = sources[part]
                    if source.story_id:
                        await client(
                            functions.stories.TogglePinnedRequest(
                                peer=peer, id=[source.story_id], pinned=True
                            )
                        )
                        restored[part] = source.story_id
                        continue
                    if flood_error:
                        continue
                    uploaded_file = await client.upload_file(
                        source.data,
                        file_name=f"red-spiral-eye-part-{part}.jpg",
                    )
                    music = getattr(source.story, "music", None)
                    input_music = None
                    if music is not None and getattr(music, "id", None):
                        input_music = tl_types.InputDocument(
                            id=int(music.id),
                            access_hash=int(getattr(music, "access_hash", 0) or 0),
                            file_reference=getattr(music, "file_reference", b"") or b"",
                        )
                    updates = await client(
                        functions.stories.SendStoryRequest(
                            peer=peer,
                            media=tl_types.InputMediaUploadedPhoto(file=uploaded_file),
                            privacy_rules=await _privacy_rules(client, source.story),
                            pinned=True,
                            noforwards=bool(getattr(source.story, "noforwards", None)) or None,
                            media_areas=getattr(source.story, "media_areas", None) or None,
                            caption=getattr(source.story, "caption", None) or None,
                            entities=getattr(source.story, "entities", None) or None,
                            random_id=secrets.randbits(63),
                            period=86400,
                            albums=getattr(source.story, "albums", None) or None,
                            music=input_music,
                        )
                    )
                    story_id = _story_id_from_updates(updates)
                    if not story_id:
                        raise RuntimeError(f"uploaded_story_id_missing:{part}")
                    uploaded[part] = story_id
                    # Make sure it is on the profile immediately as well as
                    # after the active-story period expires.
                    await client(
                        functions.stories.TogglePinnedRequest(
                            peer=peer, id=[story_id], pinned=True
                        )
                    )
            except Exception:
                # Roll the old profile posts back if the replacement set did
                # not complete.  Any already-uploaded replacement stays in
                # the archive/profile for manual inspection; do not delete it.
                if current_ids:
                    try:
                        await client(
                            functions.stories.TogglePinnedRequest(
                                peer=peer, id=current_ids, pinned=True
                            )
                        )
                    except Exception:
                        pass
                raise

            available = {**restored, **uploaded}
            display_parts = [part for part in DISPLAY_ORDER if part in available]
            display_ids = [available[part] for part in display_parts]
            if display_ids:
                await client(
                    functions.stories.TogglePinnedToTopRequest(
                        peer=peer, id=display_ids
                    )
                )

            verified, verified_top = await _fetch_stories(
                client, peer, archive=False, limit=10
            )
            verified_ids = [int(getattr(story, "id", 0) or 0) for story in verified]
            if (
                verified_ids[: len(display_ids)] != display_ids
                or verified_top[: len(display_ids)] != display_ids
            ):
                raise RuntimeError("profile_order_verification_failed")

            if flood_error and len(display_parts) < 3:
                status = "partial_flood"
            elif uploaded and restored:
                status = "restored_and_reuploaded"
            elif uploaded:
                status = "reuploaded"
            else:
                status = "restored"
            result = {
                "ok": status != "partial_flood",
                "status": status,
                "archived_story_ids": current_ids,
                "upload_order": [part for part in UPLOAD_ORDER if part in uploaded],
                "display_order": display_parts,
                "story_ids": display_ids,
                "error": flood_error,
            }
            await _finish(pool, "failed" if status == "partial_flood" else "done", result)
            return result
        except Exception as exc:
            detail = {"ok": False, "status": "failed", "error": str(exc)[:200]}
            await _finish(pool, "failed", detail)
            return detail

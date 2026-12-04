"""Strict Telegram sticker transport for the Telethon self-account runtime.

Sticker documents must be uploaded as documents (not photos), but must not set
InputMediaUploadedDocument.force_file. DocumentAttributeSticker is what makes
Telegram classify the uploaded document as a sticker.
"""
from __future__ import annotations

from typing import Any, Sequence

MAX_STATIC_STICKER_BYTES = 512 * 1024
MAX_VIDEO_STICKER_BYTES = 256 * 1024


class StickerTransportError(ValueError):
    """Raised when a payload is not a valid Telegram sticker upload."""


def _attribute(attributes: Sequence[Any], class_name: str) -> Any | None:
    return next((item for item in attributes if type(item).__name__ == class_name), None)


def _validate_payload(payload: bytes, mime_type: str, attributes: Sequence[Any]) -> None:
    if not isinstance(payload, bytes) or not payload:
        raise StickerTransportError("empty_payload")
    if _attribute(attributes, "DocumentAttributeSticker") is None:
        raise StickerTransportError("missing_sticker_attribute")

    if mime_type == "image/webp":
        if len(payload) > MAX_STATIC_STICKER_BYTES:
            raise StickerTransportError("static_sticker_too_large")
        if len(payload) < 12 or payload[:4] != b"RIFF" or payload[8:12] != b"WEBP":
            raise StickerTransportError("invalid_webp_payload")
        dimensions = _attribute(attributes, "DocumentAttributeImageSize")
        if dimensions is None or (int(dimensions.w) != 512 and int(dimensions.h) != 512):
            raise StickerTransportError("invalid_static_sticker_dimensions")
        return

    if mime_type == "video/webm":
        if len(payload) > MAX_VIDEO_STICKER_BYTES:
            raise StickerTransportError("video_sticker_too_large")
        if not payload.startswith(bytes((0x1A, 0x45, 0xDF, 0xA3))):
            raise StickerTransportError("invalid_webm_payload")
        video = _attribute(attributes, "DocumentAttributeVideo")
        if video is None:
            raise StickerTransportError("missing_video_attribute")
        if float(video.duration) > 3 or (int(video.w) != 512 and int(video.h) != 512):
            raise StickerTransportError("invalid_video_sticker_dimensions_or_duration")
        if not bool(getattr(video, "nosound", False)):
            raise StickerTransportError("video_sticker_must_be_silent")
        return

    raise StickerTransportError("unsupported_sticker_mime_type")


async def send_telegram_sticker(
    client: Any,
    entity: Any,
    payload: bytes,
    mime_type: str,
    attributes: Sequence[Any],
    reply_to: int | None = None,
) -> Any:
    """Send an actual sticker document, never a generic forced-file attachment.

    Telethon treats raw bytes as a document by default. With force_document=False
    its uploaded-document request leaves the force_file flag unset; the
    DocumentAttributeSticker attribute therefore identifies the media as a
    sticker in Telegram clients.
    """
    attrs = tuple(attributes or ())
    _validate_payload(payload, mime_type, attrs)
    kwargs: dict[str, Any] = {
        "force_document": False,
        "mime_type": mime_type,
        "attributes": attrs,
        "caption": None,
        "allow_cache": False,
        "silent": False,
        "parse_mode": None,
    }
    if reply_to is not None:
        kwargs["reply_to"] = int(reply_to)
    if mime_type == "video/webm":
        kwargs["nosound_video"] = True
    return await client.send_file(entity, payload, **kwargs)

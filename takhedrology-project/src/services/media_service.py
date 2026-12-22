"""Service for Media Library operations.

Handles file downloads from Telegram, storage, and all media management.
Designed as a reusable subsystem — not coupled to any single content type.

Storage layout:
    uploads/YYYY/MM/<uuid>.ext
"""

from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from telegram import Bot

from src.config.settings import settings
from src.repositories.media_repository import MediaRepository

logger = logging.getLogger(__name__)

# Media type detection from Telegram MIME types / file extensions
_IMAGE_MIMES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
_VIDEO_MIMES = {"video/mp4", "video/quicktime", "video/x-msvideo", "video/webm"}
_AUDIO_MIMES = {"audio/mpeg", "audio/ogg", "audio/wav", "audio/mp4"}
_PDF_MIMES = {"application/pdf"}

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
_VIDEO_EXTS = {".mp4", ".mov", ".avi", ".webm"}
_AUDIO_EXTS = {".mp3", ".ogg", ".wav", ".m4a"}
_PDF_EXTS = {".pdf"}

_MIME_TO_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/webm": ".webm",
    "audio/mpeg": ".mp3",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/mp4": ".m4a",
    "application/pdf": ".pdf",
}


def detect_media_type(mime_type: str | None, filename: str | None) -> str:
    """Detect media type from MIME type and filename extension."""
    if mime_type:
        mime_lower = mime_type.lower()
        if mime_lower in _IMAGE_MIMES:
            return "image"
        if mime_lower in _VIDEO_MIMES:
            return "video"
        if mime_lower in _AUDIO_MIMES:
            return "audio"
        if mime_lower in _PDF_MIMES:
            return "pdf"

    if filename:
        ext = Path(filename).suffix.lower()
        if ext in _IMAGE_EXTS:
            return "image"
        if ext in _VIDEO_EXTS:
            return "video"
        if ext in _AUDIO_EXTS:
            return "audio"
        if ext in _PDF_EXTS:
            return "pdf"

    return "image"


def _resolve_extension(
    original_filename: str | None,
    mime_type: str | None,
) -> str:
    """Determine file extension from filename or MIME type.

    Never trusts the user-supplied filename for storage.
    """
    # Try MIME type first (most reliable)
    if mime_type:
        ext = _MIME_TO_EXT.get(mime_type.lower())
        if ext:
            return ext

    # Fall back to original filename extension
    if original_filename:
        ext = Path(original_filename).suffix.lower()
        if ext:
            return ext

    return ""


def _make_storage_path(extension: str) -> str:
    """Generate a date-based storage path: YYYY/MM/<uuid>.ext"""
    now = datetime.now(timezone.utc)
    year = now.strftime("%Y")
    month = now.strftime("%m")
    stored_name = f"{uuid.uuid4().hex}{extension}"
    return f"{year}/{month}/{stored_name}"


def _storage_dir() -> Path:
    """Get or create the uploads directory."""
    d = Path(settings.media_upload_dir)
    d.mkdir(parents=True, exist_ok=True)
    return d


def resolve_image_input(media) -> tuple[str, object]:
    """Resolve how a Media image should be sent to Telegram.

    Telegram file_id is preferred when available (independent of the local
    uploads directory surviving deployments). Falls back to the local file
    path when file_id is absent but the stored file still exists.

    Returns a (kind, value) pair:
        ("file_id", str)  → pass media.file_id directly (client-cached).
        ("path", Path)    → open the local file and pass the handle.
        ("none", None)    → no usable source; caller falls back to text.
    """
    if getattr(media, "file_id", None):
        return ("file_id", media.file_id)

    storage_path = getattr(media, "storage_path", None)
    if not storage_path:
        return ("none", None)

    local_path = _storage_dir() / storage_path
    if local_path.exists():
        return ("path", local_path)
    return ("none", None)


class MediaService:
    """Service for Media Library operations."""

    def __init__(self, repository: MediaRepository) -> None:
        self.repository = repository

    async def download_from_telegram(
        self,
        bot: Bot,
        file_id: str,
        *,
        original_filename: str | None = None,
        mime_type: str | None = None,
        title: str | None = None,
        caption: str | None = None,
        alt_text: str | None = None,
        uploaded_by: int | None = None,
    ) -> int:
        """Download a file from Telegram and store it locally.

        Storage layout: uploads/YYYY/MM/<uuid>.ext
        Original filename is stored in DB only, never used on disk.

        Args:
            bot: The Telegram Bot instance for file downloads.
            file_id: Telegram file_id to download.
            original_filename: Original filename from the user (stored in DB only).
            mime_type: MIME type of the file.
            title: Display title (defaults to original_filename).
            caption: Short caption text.
            alt_text: Accessibility alt text.
            uploaded_by: Internal user ID of the uploader.

        Returns:
            The ID of the created Media record.
        """
        telegram_file = await bot.get_file(file_id)
        media_type = detect_media_type(mime_type, original_filename)

        # Generate UUID-based storage path: YYYY/MM/<uuid>.ext
        extension = _resolve_extension(original_filename, mime_type)
        storage_path = _make_storage_path(extension)

        # Download to local storage
        local_path = _storage_dir() / storage_path
        local_path.parent.mkdir(parents=True, exist_ok=True)
        await telegram_file.download_to_drive(local_path)

        # Get file size from downloaded file
        file_size = os.path.getsize(local_path) if local_path.exists() else None

        media = await self.repository.create_media(
            media_type=media_type,
            storage_path=storage_path,
            file_id=file_id,
            file_name=storage_path.split("/")[-1],  # uuid.ext
            original_filename=original_filename,
            mime_type=mime_type,
            file_size=file_size,
            title=title or original_filename or storage_path.split("/")[-1],
            caption=caption,
            alt_text=alt_text,
            uploaded_by=uploaded_by,
        )

        logger.info(
            "Downloaded media %d (%s, %s) → %s",
            media.id, media_type, original_filename or "?", storage_path,
        )
        return media.id

    async def attach_to_topic(
        self,
        topic_id: int,
        media_id: int,
        *,
        placement: str = "inline",
        display_order: int | None = None,
        is_cover: bool = False,
    ) -> None:
        """Attach a media item to a topic.

        If display_order is None, appends to the end.
        """
        if display_order is None:
            count = await self.repository.count_media_for_topic(topic_id)
            display_order = count

        await self.repository.link_to_topic(
            topic_id,
            media_id,
            placement=placement,
            display_order=display_order,
            is_cover=is_cover,
        )

    async def get_topic_media(self, topic_id: int) -> list[dict]:
        """Get all media for a topic with junction metadata."""
        return await self.repository.get_media_for_topic_with_links(topic_id)

    async def get_media_by_id(self, media_id: int):
        """Get a single media record by ID."""
        return await self.repository.get_media_by_id(media_id)

    async def get_cover_image(self, topic_id: int):
        """Get the cover image Media object for a topic, or None."""
        return await self.repository.get_cover_for_topic(topic_id)

    async def set_cover_image(self, topic_id: int, media_id: int) -> bool:
        """Set a media item as the cover image.

        Returns True if successful.
        """
        media = await self.repository.get_media_by_id(media_id)
        if not media or not media.is_image:
            return False
        await self.repository.set_cover(topic_id, media_id)
        return True

    async def unset_cover(self, topic_id: int) -> None:
        """Remove cover designation from all media for a topic."""
        await self.repository.unset_cover(topic_id)

    async def move_up(self, topic_id: int, media_id: int) -> bool:
        """Move a media item one position up in the order.

        Returns True if moved, False if already first.
        """
        links = await self.repository.get_media_for_topic_with_links(topic_id)
        if not links or links[0]["media"].id == media_id:
            return False

        for i, link in enumerate(links):
            if link["media"].id == media_id:
                prev_id = links[i - 1]["media"].id
                await self.repository.swap_display_order(topic_id, media_id, prev_id)
                return True
        return False

    async def move_down(self, topic_id: int, media_id: int) -> bool:
        """Move a media item one position down in the order.

        Returns True if moved, False if already last.
        """
        links = await self.repository.get_media_for_topic_with_links(topic_id)
        if not links or links[-1]["media"].id == media_id:
            return False

        for i, link in enumerate(links):
            if link["media"].id == media_id:
                next_id = links[i + 1]["media"].id
                await self.repository.swap_display_order(topic_id, media_id, next_id)
                return True
        return False

    async def swap(self, topic_id: int, media_id_a: int, media_id_b: int) -> bool:
        """Swap the display order of two media items within a topic.

        Returns True if both items belong to the topic and the swap happened.
        """
        links = await self.repository.get_media_for_topic_with_links(topic_id)
        ids = {link["media"].id for link in links}
        if media_id_a not in ids or media_id_b not in ids or media_id_a == media_id_b:
            return False
        await self.repository.swap_display_order(topic_id, media_id_a, media_id_b)
        return True

    async def remove_from_topic(self, topic_id: int, media_id: int) -> bool:
        """Remove a media item from a topic (junction table only).

        The media record itself is NOT deleted — it remains in the library.
        Returns True if removed.
        """
        link = await self.repository.get_media_link(topic_id, media_id)
        if not link:
            return False

        # If this was the cover, unset cover
        if link.get("is_cover"):
            await self.repository.unset_cover(topic_id)

        await self.repository.unlink_from_topic(topic_id, media_id)
        return True

    async def delete_media(self, media_id: int) -> bool:
        """Permanently soft-delete a media record.

        Sets is_active=False. The file on disk is NOT removed
        (future: garbage collection job).
        Returns True if deleted.
        """
        return await self.repository.soft_delete_media(media_id)

    def categorize_media(self, media_links: list[dict]) -> dict[str, list[dict]]:
        """Group media items by category for the viewer.

        Returns dict with keys: images, videos, documents.
        """
        images: list[dict] = []
        videos: list[dict] = []
        documents: list[dict] = []

        for item in media_links:
            media = item["media"]
            if media.is_image:
                images.append(item)
            elif media.is_video:
                videos.append(item)
            elif media.is_pdf or media.is_audio:
                documents.append(item)
            else:
                documents.append(item)

        return {
            "images": images,
            "videos": videos,
            "documents": documents,
        }

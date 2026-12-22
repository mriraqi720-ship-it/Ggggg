"""Repository for Media database operations.

Handles CRUD for Media records and the topic_media junction table.
Designed as a reusable subsystem — not coupled to any single content type.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, update, func, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.media import Media
from src.models.topic import Topic
from src.models.topic_media import topic_media


class MediaRepository:
    """Repository for Media and topic_media database operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_media(
        self,
        *,
        media_type: str,
        storage_path: str,
        file_id: str | None = None,
        file_name: str | None = None,
        original_filename: str | None = None,
        mime_type: str | None = None,
        file_size: int | None = None,
        title: str,
        description: str | None = None,
        caption: str | None = None,
        alt_text: str | None = None,
        duration: str | None = None,
        width: int | None = None,
        height: int | None = None,
        uploaded_by: int | None = None,
    ) -> Media:
        """Create and persist a new Media record."""
        media = Media(
            media_type=media_type,
            storage_path=storage_path,
            file_id=file_id,
            file_name=file_name,
            original_filename=original_filename,
            mime_type=mime_type,
            file_size=file_size,
            title=title,
            description=description,
            caption=caption,
            alt_text=alt_text,
            duration=duration,
            width=width,
            height=height,
            uploaded_by=uploaded_by,
        )
        self.session.add(media)
        await self.session.flush()
        return media

    async def link_to_topic(
        self,
        topic_id: int,
        media_id: int,
        *,
        placement: str = "inline",
        display_order: int = 0,
        is_cover: bool = False,
    ) -> None:
        """Link a media item to a topic via the junction table."""
        stmt = topic_media.insert().values(
            topic_id=topic_id,
            media_id=media_id,
            placement=placement,
            display_order=display_order,
            is_cover=is_cover,
        )
        await self.session.execute(stmt)

    async def get_media_for_topic(self, topic_id: int) -> list[Media]:
        """Get all media items for a topic, ordered by display_order."""
        stmt = (
            select(Media)
            .join(topic_media, Media.id == topic_media.c.media_id)
            .where(topic_media.c.topic_id == topic_id)
            .where(Media.is_active.is_(True))
            .order_by(topic_media.c.display_order)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_media_link(self, topic_id: int, media_id: int) -> dict | None:
        """Get the junction table record for a specific topic-media pair."""
        stmt = select(topic_media).where(
            topic_media.c.topic_id == topic_id,
            topic_media.c.media_id == media_id,
        )
        result = await self.session.execute(stmt)
        row = result.first()
        if row:
            return dict(row._mapping)
        return None

    async def get_cover_for_topic(self, topic_id: int) -> Media | None:
        """Get the cover image for a topic, if one exists."""
        stmt = (
            select(Media)
            .join(topic_media, Media.id == topic_media.c.media_id)
            .where(topic_media.c.topic_id == topic_id)
            .where(topic_media.c.is_cover.is_(True))
            .where(Media.is_active.is_(True))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def set_cover(self, topic_id: int, media_id: int) -> None:
        """Set a media item as the cover image for a topic.

        Unsets any existing cover for this topic first.
        """
        # Clear existing cover
        await self.session.execute(
            update(topic_media)
            .where(topic_media.c.topic_id == topic_id)
            .values(is_cover=False)
        )
        # Set new cover
        await self.session.execute(
            update(topic_media)
            .where(
                topic_media.c.topic_id == topic_id,
                topic_media.c.media_id == media_id,
            )
            .values(is_cover=True)
        )

    async def unset_cover(self, topic_id: int) -> None:
        """Remove cover designation from all media for a topic."""
        await self.session.execute(
            update(topic_media)
            .where(topic_media.c.topic_id == topic_id)
            .values(is_cover=False)
        )

    async def update_display_order(
        self, topic_id: int, media_id: int, new_order: int
    ) -> None:
        """Update the display order for a media item within a topic."""
        await self.session.execute(
            update(topic_media)
            .where(
                topic_media.c.topic_id == topic_id,
                topic_media.c.media_id == media_id,
            )
            .values(display_order=new_order)
        )

    async def swap_display_order(
        self, topic_id: int, media_id_a: int, media_id_b: int
    ) -> None:
        """Swap display_order between two media items in a topic."""
        link_a = await self.get_media_link(topic_id, media_id_a)
        link_b = await self.get_media_link(topic_id, media_id_b)
        if not link_a or not link_b:
            return
        order_a = link_a["display_order"]
        order_b = link_b["display_order"]
        await self.update_display_order(topic_id, media_id_a, order_b)
        await self.update_display_order(topic_id, media_id_b, order_a)

    async def unlink_from_topic(self, topic_id: int, media_id: int) -> None:
        """Remove the link between a media item and a topic.

        Does NOT delete the Media record itself — only removes the junction.
        """
        await self.session.execute(
            delete(topic_media).where(
                topic_media.c.topic_id == topic_id,
                topic_media.c.media_id == media_id,
            )
        )

    async def soft_delete_media(self, media_id: int) -> bool:
        """Soft-delete a media record (set is_active=False, deleted_at=now).

        Returns True if the record existed.
        """
        result = await self.session.execute(
            update(Media)
            .where(Media.id == media_id, Media.is_active.is_(True))
            .values(is_active=False, deleted_at=datetime.now(timezone.utc))
        )
        return result.rowcount > 0

    async def get_media_by_id(self, media_id: int) -> Media | None:
        """Get a single media record by ID."""
        stmt = select(Media).where(Media.id == media_id, Media.is_active.is_(True))
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_media_for_topic_with_links(self, topic_id: int) -> list[dict]:
        """Get media items for a topic with junction table metadata.

        Returns list of dicts with keys: media, placement, display_order, is_cover.
        """
        stmt = (
            select(
                Media,
                topic_media.c.placement,
                topic_media.c.display_order,
                topic_media.c.is_cover,
            )
            .join(topic_media, Media.id == topic_media.c.media_id)
            .where(topic_media.c.topic_id == topic_id)
            .where(Media.is_active.is_(True))
            .order_by(topic_media.c.display_order)
        )
        result = await self.session.execute(stmt)
        return [
            {
                "media": row[0],
                "placement": row[1],
                "display_order": row[2],
                "is_cover": row[3],
            }
            for row in result.all()
        ]

    async def count_media_for_topic(self, topic_id: int) -> int:
        """Count active media items linked to a topic."""
        stmt = (
            select(func.count())
            .select_from(topic_media)
            .join(Media, Media.id == topic_media.c.media_id)
            .where(topic_media.c.topic_id == topic_id)
            .where(Media.is_active.is_(True))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one() or 0

    async def get_topics_using_media(self, media_id: int) -> list[Topic]:
        """Get all topics that reference a given media item.

        Returns topics with module eagerly loaded for display.
        """
        stmt = (
            select(Topic)
            .join(topic_media, Topic.id == topic_media.c.topic_id)
            .where(topic_media.c.media_id == media_id)
            .options(selectinload(Topic.module))
            .order_by(Topic.title)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def count_topics_using_media(self, media_id: int) -> int:
        """Count how many topics reference a given media item."""
        stmt = (
            select(func.count())
            .select_from(topic_media)
            .where(topic_media.c.media_id == media_id)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one() or 0

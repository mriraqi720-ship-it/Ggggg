"""Repository for section-level image operations (native album images)."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from sqlalchemy import delete, select, update

from src.models.section_media import section_media

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from src.models.media import Media

logger = logging.getLogger(__name__)


class SectionMediaRepository:
    """Data-access layer for section ↔ media associations."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_images(self, section_id: int) -> list[Media]:
        """Return ordered Media objects attached to a section."""
        from src.models.media import Media

        result = await self._session.execute(
            select(Media)
            .join(section_media, Media.id == section_media.c.media_id)
            .where(
                section_media.c.section_id == section_id,
                Media.is_active.is_(True),
            )
            .order_by(section_media.c.display_order, Media.id)
        )
        return list(result.scalars().all())

    async def attach_image(self, section_id: int, media_id: int) -> None:
        """Attach a media item to a section at the next display order."""
        # Find the current max order
        result = await self._session.execute(
            select(section_media.c.display_order)
            .where(section_media.c.section_id == section_id)
            .order_by(section_media.c.display_order.desc())
            .limit(1)
        )
        row = result.first()
        next_order = (row[0] + 1) if row else 0

        await self._session.execute(
            section_media.insert().values(
                section_id=section_id,
                media_id=media_id,
                display_order=next_order,
            )
        )
        await self._session.flush()
        logger.info("Attached media %d to section %d at order %d", media_id, section_id, next_order)

    async def detach_image(self, section_id: int, media_id: int) -> None:
        """Remove a media item from a section (does NOT delete the Media record)."""
        await self._session.execute(
            delete(section_media).where(
                section_media.c.section_id == section_id,
                section_media.c.media_id == media_id,
            )
        )
        await self._session.flush()
        logger.info("Detached media %d from section %d", media_id, section_id)

    async def count_images(self, section_id: int) -> int:
        """Count images attached to a section."""
        from src.models.media import Media

        result = await self._session.execute(
            select(section_media.c.media_id)
            .join(Media, Media.id == section_media.c.media_id)
            .where(
                section_media.c.section_id == section_id,
                Media.is_active.is_(True),
            )
        )
        return len(result.all())

    async def reorder_image(self, section_id: int, media_id: int, new_order: int) -> None:
        """Set a specific display order for an image."""
        await self._session.execute(
            update(section_media)
            .where(
                section_media.c.section_id == section_id,
                section_media.c.media_id == media_id,
            )
            .values(display_order=new_order)
        )
        await self._session.flush()

    async def section_has_images(self, section_id: int) -> bool:
        """Check if a section has any images."""
        count = await self.count_images(section_id)
        return count > 0

    async def get_section_for_media(self, media_id: int) -> int | None:
        """Return the section_id that a media item is assigned to, or None."""
        result = await self._session.execute(
            select(section_media.c.section_id).where(
                section_media.c.media_id == media_id,
            )
        )
        row = result.first()
        return row[0] if row else None

    async def get_section_ids_for_media(self, media_id: int) -> list[int]:
        """Return all section_ids a media item is assigned to (normally 0 or 1)."""
        result = await self._session.execute(
            select(section_media.c.section_id).where(
                section_media.c.media_id == media_id,
            )
        )
        return [row[0] for row in result.all()]

    async def assign_to_section(self, section_id: int, media_id: int) -> None:
        """Assign a media item to a section.

        First removes the media from any current section, then attaches to the
        new one.  If section_id is None, the media is simply detached.
        """
        # Remove from any current section
        await self.detach_from_all(media_id)
        if section_id is not None:
            await self.attach_image(section_id, media_id)

    async def detach_from_all(self, media_id: int) -> None:
        """Remove a media item from all sections (does NOT delete the Media record)."""
        await self._session.execute(
            delete(section_media).where(
                section_media.c.media_id == media_id,
            )
        )
        await self._session.flush()

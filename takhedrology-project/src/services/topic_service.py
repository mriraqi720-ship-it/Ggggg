"""Service for Topic CRUD operations.

Handles creating new topics with auto-generated slugs and status resolution.
For section-level content editing, see TopicEditorService.
"""

from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.topic import Topic
from src.repositories.topic_repository import TopicRepository
from src.utils.slug import SlugService

logger = logging.getLogger(__name__)


class TopicService:
    """Service for Topic business logic."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = TopicRepository(session)
        self.slug_service = SlugService(session)

    async def create_topic(
        self,
        *,
        module_id: int,
        title: str,
        description: str | None,
        status_name: str,
        created_by: int,
    ) -> Topic:
        """Create a new topic with auto-generated slug and status resolution.

        Args:
            module_id: FK to modules table.
            title: Display title.
            description: Short summary (1-3 sentences).
            status_name: Status code ("draft" or "published").
            created_by: Internal user ID (not Telegram ID).

        Returns:
            The created Topic instance with id populated.

        Raises:
            ValueError: If status_name is invalid.
        """
        from datetime import datetime, timezone

        slug = await self.slug_service.generate_from_title(title)

        status = await self.repository.get_status_by_name(status_name)
        if not status:
            raise ValueError(f"Invalid status: {status_name}")

        published_at = datetime.now(timezone.utc) if status_name == "published" else None

        topic = await self.repository.create(
            module_id=module_id,
            slug=slug,
            title=title,
            description=description,
            status_id=status.id,
            created_by=created_by,
        )

        if published_at is not None:
            topic.published_at = published_at

        await self.session.commit()

        logger.info(
            "Created topic '%s' (id=%d, slug=%s, status=%s)",
            title,
            topic.id,
            slug,
            status_name,
        )
        return topic

    async def get_topic_with_relations(self, topic_id: int) -> Topic | None:
        """Get a topic with module and status eagerly loaded."""
        return await self.repository.get_topic_with_relations(topic_id)

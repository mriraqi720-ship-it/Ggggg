"""Repository for Topic CRUD operations.

Handles creating, updating, and deleting topics.
For section-level content editing, see TopicSectionRepository.
"""

from __future__ import annotations

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.content_status import ContentStatus
from src.models.topic import Topic


class TopicRepository:
    """Repository for Topic CRUD database operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        *,
        module_id: int,
        slug: str,
        title: str,
        description: str | None,
        status_id: int,
        created_by: int,
    ) -> Topic:
        """Create a new topic record.

        Args:
            module_id: FK to modules table.
            slug: URL-friendly identifier (unique).
            title: Display title.
            description: Short summary.
            status_id: FK to content_statuses table.
            created_by: FK to users table (internal user ID).

        Returns:
            The created Topic instance with id populated.
        """
        topic = Topic(
            module_id=module_id,
            slug=slug,
            title=title,
            description=description,
            status_id=status_id,
            created_by=created_by,
        )
        self.session.add(topic)
        await self.session.flush()
        return topic

    async def get_status_by_name(self, name: str) -> ContentStatus | None:
        """Look up a ContentStatus by its internal name.

        Args:
            name: The internal status name (e.g. "draft", "published").

        Returns:
            The ContentStatus record, or None if not found.
        """
        stmt = select(ContentStatus).where(ContentStatus.name == name)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def slug_exists(self, slug: str) -> bool:
        """Check if a slug already exists in the topics table."""
        stmt = select(func.count()).select_from(Topic).where(
            Topic.slug == slug
        )
        result = await self.session.execute(stmt)
        count = result.scalar_one() or 0
        return count > 0

    async def get_topic_with_relations(self, topic_id: int) -> Topic | None:
        """Get a topic with module and status eagerly loaded.

        Use this instead of raw topic access to avoid MissingGreenlet
        errors from lazy-loading relationships in async context.
        """
        stmt = (
            select(Topic)
            .where(Topic.id == topic_id)
            .options(selectinload(Topic.module), selectinload(Topic.status))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

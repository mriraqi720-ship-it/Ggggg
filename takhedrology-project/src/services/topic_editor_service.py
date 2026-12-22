"""Service for the Topic Editor."""

from __future__ import annotations

import logging
from telegram import MessageEntity
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from src.config.module_sections import (
    calculate_completion,
    all_required_sections_complete,
    get_sections_for_module,
)
from src.models.topic import Topic
from src.repositories.topic_section_repository import TopicSectionRepository

logger = logging.getLogger(__name__)


class TopicEditorService:
    """Service for Topic Editor business logic."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = TopicSectionRepository(session)

    async def get_topic(self, topic_id: int) -> Topic | None:
        return await self.repository.get_topic(topic_id)

    async def get_topic_with_status(self, topic_id: int) -> Topic | None:
        """Get topic with module and status eagerly loaded."""
        return await self.repository.get_topic_with_status(topic_id)

    async def get_all_topics(self) -> list[Topic]:
        return await self.repository.get_all_topics()

    async def get_section_content(self, topic_id: int, section_key: str) -> str | None:
        section = await self.repository.get_section(topic_id, section_key)
        return section.section_data if section else None

    async def save_section(self, topic_id: int, section_key: str, content: str, entities: list[MessageEntity] | None = None) -> None:
        """Persist a section's raw text and optional Telegram entities.
        The content is stored as plain text if ``entities`` is empty, otherwise a JSON
        container ``{"text": ..., "entities": ...}`` is stored. This maintains
        backward compatibility with existing plain‑string records.
        """
        from src.utils.entity_utils import encode_section_content
        stored = encode_section_content(content, entities)
        await self.repository.upsert_section(topic_id, section_key, stored)
        await self.session.commit()
        logger.info("Saved section '%s' for topic %d (entities=%s)", section_key, topic_id, bool(entities))

    async def save_description(self, topic_id: int, description: str | None) -> None:
        """Persist the topic short description. Empty/whitespace clears it."""
        topic = await self.repository.get_topic(topic_id)
        if not topic:
            raise ValueError(f"Topic {topic_id} not found")
        value = description.strip() if description else None
        topic.description = value or None
        await self.session.commit()
        logger.info("Saved short description for topic %d", topic_id)

    async def get_saved_keys(self, topic_id: int) -> set[str]:
        """Get all section keys that have real content for a topic.

        Mirrors the proto viewer's meaningful-content rule: placeholder ('.') and
        empty/whitespace content do not count as saved.
        """
        from src.utils.entity_utils import decode_section_content

        sections = await self.repository.get_sections(topic_id)
        keys = set()
        for s in sections:
            text, _ = decode_section_content(s.section_data)
            stripped = text.strip()
            if stripped and stripped != ".":
                keys.add(s.section_key)
        return keys

    def calculate_completion(self, saved_keys: set[str], module_slug: str) -> int:
        """Calculate weighted completion percentage (0-100)."""
        return calculate_completion(saved_keys, module_slug)

    def can_publish(self, saved_keys: set[str], module_slug: str) -> bool:
        """Check if all required sections are completed."""
        return all_required_sections_complete(saved_keys, module_slug)

    async def publish_topic(self, topic_id: int) -> bool:
        """Publish a topic by setting published_at timestamp and status to 'published'.

        Returns True if successful, False if topic not found or status not configured.
        """
        topic = await self.repository.get_topic_with_status(topic_id)
        if not topic:
            return False

        status = await self.repository.get_content_status_by_name("published")
        if not status:
            logger.error("Content status 'published' not found in database")
            return False

        topic.published_at = datetime.now(timezone.utc)
        topic.status_id = status.id
        await self.session.commit()
        logger.info("Published topic %d ('%s')", topic_id, topic.title)
        return True

    async def unpublish_topic(self, topic_id: int) -> bool:
        """Unpublish a topic by clearing published_at and setting status to 'draft'.

        Returns True if successful, False if topic not found or status not configured.
        """
        topic = await self.repository.get_topic_with_status(topic_id)
        if not topic:
            return False

        status = await self.repository.get_content_status_by_name("draft")
        if not status:
            logger.error("Content status 'draft' not found in database")
            return False

        topic.published_at = None
        topic.status_id = status.id
        await self.session.commit()
        logger.info("Unpublished topic %d ('%s')", topic_id, topic.title)
        return True

    async def delete_topic(self, topic_id: int) -> bool:
        """Delete a topic and all its sections.

        Returns True if successful, False if topic not found.
        """
        topic = await self.repository.get_topic(topic_id)
        if not topic:
            return False

        title = topic.title
        await self.repository.delete_topic(topic_id)
        await self.session.commit()
        logger.info("Deleted topic %d ('%s')", topic_id, title)
        return True

    def build_preview_text(self, topic: Topic, saved_keys: set[str], module_slug: str) -> str:
        """Build a read-only preview of the topic as a user would see it."""
        lines: list[str] = []

        lines.append(f"📖 **{topic.title}**")
        if topic.description:
            lines.append(f"\n{topic.description}")
        lines.append("")

        sections = get_sections_for_module(module_slug)
        for section in sections:
            key = section["key"]
            if key in saved_keys:
                from src.config.module_sections import get_section_title
                from src.i18n import t
                title = get_section_title(key, module_slug, "en")
                # Section content will be loaded by the handler
                lines.append(f"## {title}")

        return "\n".join(lines)

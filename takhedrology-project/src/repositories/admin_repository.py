"""Admin repository for database operations."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.calculator_config import CalculatorConfig
from src.models.media import Media
from src.models.mcq_question import MCQQuestion
from src.models.module import Module
from src.models.reference import Reference
from src.models.topic import Topic
from src.models.user import User


class AdminRepository:
    """Repository for Admin database operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_user_by_telegram_id(self, telegram_id: int) -> User | None:
        stmt = (
            select(User)
            .where(User.telegram_id == telegram_id)
            .options(selectinload(User.role))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_active_modules(self) -> list[Module]:
        stmt = (
            select(Module)
            .where(Module.is_active.is_(True))
            .order_by(Module.display_order)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_content_modules(self) -> list[Module]:
        """Return active modules that actually have content.

        A module is a real content section only if it has at least one topic in
        the ``topics`` table, or (for the ``calculators`` module) at least one
        enabled row in the dedicated ``calculator_configs`` content store.
        Placeholder/future modules that exist only as rows in the ``modules``
        table but have no real content are excluded.
        """
        modules = await self.get_active_modules()
        content: list[Module] = []
        for m in modules:
            topic_count = await self.session.execute(
                select(func.count()).select_from(Topic).where(Topic.module_id == m.id)
            )
            if topic_count.scalar() > 0:
                content.append(m)
                continue
            if m.slug == "calculators":
                cfg_count = await self.session.execute(
                    select(func.count()).select_from(CalculatorConfig).where(
                        CalculatorConfig.enabled.is_(True)
                    )
                )
                if cfg_count.scalar() > 0:
                    content.append(m)
        return content

    async def get_module_by_id(self, module_id: int) -> Module | None:
        stmt = select(Module).where(Module.id == module_id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_module_by_slug(self, slug: str) -> Module | None:
        stmt = select(Module).where(Module.slug == slug)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    # ── Dashboard statistics ──────────────────────────────────────────

    async def get_stats(self) -> dict[str, int]:
        """Get all dashboard statistics in a single dict."""
        modules_count = await self._count(Module)
        topics_count = await self._count(Topic)
        published_count = await self._count_published_topics()
        draft_count = await self._count_draft_topics()
        media_count = await self._count(Media)
        mcqs_count = await self._count(MCQQuestion)
        references_count = await self._count(Reference)
        users_count = await self._count(User)

        return {
            "modules": modules_count,
            "topics": topics_count,
            "published": published_count,
            "draft": draft_count,
            "media": media_count,
            "mcqs": mcqs_count,
            "references": references_count,
            "users": users_count,
        }

    async def _count(self, model: type) -> int:
        stmt = select(func.count()).select_from(model)
        result = await self.session.execute(stmt)
        return result.scalar_one() or 0

    async def _count_published_topics(self) -> int:
        stmt = select(func.count()).select_from(Topic).where(
            Topic.published_at.isnot(None)
        )
        result = await self.session.execute(stmt)
        return result.scalar_one() or 0

    async def _count_draft_topics(self) -> int:
        stmt = select(func.count()).select_from(Topic).where(
            Topic.published_at.is_(None),
            Topic.archived_at.is_(None),
        )
        result = await self.session.execute(stmt)
        return result.scalar_one() or 0

    # ── Recent activity ──────────────────────────────────────────────

    async def get_recent_edited_topics(self, limit: int = 10) -> list[Topic]:
        """Get the most recently updated topics with module loaded."""
        stmt = (
            select(Topic)
            .options(selectinload(Topic.module))
            .order_by(Topic.updated_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    # ── Paginated topic queries ──────────────────────────────────────

    async def get_all_topics_paginated(
        self,
        offset: int = 0,
        limit: int = 8,
    ) -> tuple[list[Topic], int]:
        """Get all topics with module and status, paginated."""
        count_stmt = select(func.count()).select_from(Topic)
        total = (await self.session.execute(count_stmt)).scalar_one() or 0

        stmt = (
            select(Topic)
            .options(selectinload(Topic.module), selectinload(Topic.status))
            .order_by(Topic.updated_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all()), total

    async def get_topics_by_module_paginated(
        self,
        module_id: int,
        offset: int = 0,
        limit: int = 8,
    ) -> tuple[list[Topic], int]:
        """Get topics for a specific module, paginated."""
        count_stmt = (
            select(func.count())
            .select_from(Topic)
            .where(Topic.module_id == module_id)
        )
        total = (await self.session.execute(count_stmt)).scalar_one() or 0

        stmt = (
            select(Topic)
            .where(Topic.module_id == module_id)
            .options(selectinload(Topic.module), selectinload(Topic.status))
            .order_by(Topic.updated_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all()), total

    async def get_published_topics_paginated(
        self,
        offset: int = 0,
        limit: int = 8,
    ) -> tuple[list[Topic], int]:
        """Get only published topics, paginated."""
        base = select(func.count()).select_from(Topic).where(
            Topic.published_at.isnot(None)
        )
        total = (await self.session.execute(base)).scalar_one() or 0

        stmt = (
            select(Topic)
            .where(Topic.published_at.isnot(None))
            .options(selectinload(Topic.module), selectinload(Topic.status))
            .order_by(Topic.updated_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all()), total

    async def get_draft_topics_paginated(
        self,
        offset: int = 0,
        limit: int = 8,
    ) -> tuple[list[Topic], int]:
        """Get only draft topics, paginated."""
        base = (
            select(func.count())
            .select_from(Topic)
            .where(Topic.published_at.is_(None), Topic.archived_at.is_(None))
        )
        total = (await self.session.execute(base)).scalar_one() or 0

        stmt = (
            select(Topic)
            .where(Topic.published_at.is_(None), Topic.archived_at.is_(None))
            .options(selectinload(Topic.module), selectinload(Topic.status))
            .order_by(Topic.updated_at.desc())
            .offset(offset)
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all()), total

    # ── Topic detail ─────────────────────────────────────────────────

    async def get_topic_detail(self, topic_id: int) -> Topic | None:
        """Get a single topic with module and status loaded."""
        stmt = (
            select(Topic)
            .where(Topic.id == topic_id)
            .options(selectinload(Topic.module), selectinload(Topic.status))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    # ── Legacy (kept for backward compatibility) ─────────────────────

    async def get_topics_by_module(self, module_id: int) -> list[Topic]:
        stmt = (
            select(Topic)
            .where(Topic.module_id == module_id)
            .order_by(Topic.title)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def search_topics(self, query: str) -> list[Topic]:
        stmt = (
            select(Topic)
            .where(Topic.title.ilike(f"%{query}%"))
            .options(selectinload(Topic.module), selectinload(Topic.status))
            .order_by(Topic.title)
            .limit(10)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

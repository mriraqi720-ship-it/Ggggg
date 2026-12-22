"""Admin service for business logic."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.module import Module
from src.models.topic import Topic
from src.models.user import User
from src.repositories.admin_repository import AdminRepository
from src.repositories.user_repository import UserRepository

logger = logging.getLogger(__name__)


@dataclass
class DashboardStats:
    """Container for dashboard statistics."""

    modules: int
    topics: int
    published: int
    draft: int
    media: int
    mcqs: int
    references: int
    users: int


@dataclass
class PaginatedTopics:
    """Container for a paginated list of topics."""

    topics: list[Topic]
    total: int
    offset: int
    limit: int

    @property
    def has_next(self) -> bool:
        return self.offset + self.limit < self.total

    @property
    def has_prev(self) -> bool:
        return self.offset > 0

    @property
    def page_start(self) -> int:
        return self.offset + 1 if self.total > 0 else 0

    @property
    def page_end(self) -> int:
        return min(self.offset + self.limit, self.total)


class AdminService:
    """Service for Admin business logic."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = AdminRepository(session)
        self.user_repository = UserRepository(session)

    async def check_admin_access(self, telegram_id: int) -> User | None:
        """Verify user has admin role. Returns User if admin, None otherwise."""
        user = await self.repository.get_user_by_telegram_id(telegram_id)
        if user and user.is_admin:
            return user
        return None

    # ── Dashboard ─────────────────────────────────────────────────────

    async def get_dashboard_stats(self) -> DashboardStats:
        raw = await self.repository.get_stats()
        return DashboardStats(**raw)

    async def get_recent_activity(self, limit: int = 10) -> list[Topic]:
        return await self.repository.get_recent_edited_topics(limit)

    # ── Module queries ────────────────────────────────────────────────

    async def get_active_modules(self) -> list[Module]:
        return await self.repository.get_active_modules()

    async def get_content_modules(self) -> list[Module]:
        return await self.repository.get_content_modules()

    async def get_module_by_id(self, module_id: int) -> Module | None:
        return await self.repository.get_module_by_id(module_id)

    async def get_module_by_slug(self, slug: str) -> Module | None:
        return await self.repository.get_module_by_slug(slug)

    async def get_topics_for_module(self, module_id: int) -> list[Topic]:
        return await self.repository.get_topics_by_module(module_id)

    # ── Paginated topic lists ─────────────────────────────────────────

    async def get_all_topics(self, offset: int = 0, limit: int = 8) -> PaginatedTopics:
        topics, total = await self.repository.get_all_topics_paginated(offset, limit)
        return PaginatedTopics(topics=topics, total=total, offset=offset, limit=limit)

    async def get_topics_by_module(
        self,
        module_id: int,
        offset: int = 0,
        limit: int = 8,
    ) -> PaginatedTopics:
        topics, total = await self.repository.get_topics_by_module_paginated(
            module_id, offset, limit
        )
        return PaginatedTopics(topics=topics, total=total, offset=offset, limit=limit)

    async def get_published_topics(
        self, offset: int = 0, limit: int = 8
    ) -> PaginatedTopics:
        topics, total = await self.repository.get_published_topics_paginated(offset, limit)
        return PaginatedTopics(topics=topics, total=total, offset=offset, limit=limit)

    async def get_draft_topics(
        self, offset: int = 0, limit: int = 8
    ) -> PaginatedTopics:
        topics, total = await self.repository.get_draft_topics_paginated(offset, limit)
        return PaginatedTopics(topics=topics, total=total, offset=offset, limit=limit)

    # ── Topic detail ──────────────────────────────────────────────────

    async def get_topic_detail(self, topic_id: int) -> Topic | None:
        return await self.repository.get_topic_detail(topic_id)

    # ── Legacy (backward compat) ─────────────────────────────────────

    async def search_topics(self, query: str) -> list[Topic]:
        return await self.repository.search_topics(query)

    # ── Users ─────────────────────────────────────────────────────────

    async def list_users(self, limit: int = 50, offset: int = 0) -> list[User]:
        return await self.user_repository.list_users(limit=limit, offset=offset)

    async def search_users(self, query: str, limit: int = 20) -> list[User]:
        return await self.user_repository.search_users(query, limit=limit)

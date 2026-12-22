"""Repository for UserQuizProgress database operations.

Tracks per-user, per-topic MCQ quiz progress.
"""

from __future__ import annotations

from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.user_quiz_progress import UserQuizProgress


class QuizProgressRepository:
    """Repository for UserQuizProgress CRUD operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_or_create(self, user_id: int, topic_id: int) -> UserQuizProgress:
        """Get existing progress or create a new record."""
        result = await self.session.execute(
            select(UserQuizProgress).where(
                UserQuizProgress.user_id == user_id,
                UserQuizProgress.topic_id == topic_id,
            )
        )
        progress = result.scalar_one_or_none()
        if progress:
            return progress

        progress = UserQuizProgress(
            user_id=user_id,
            topic_id=topic_id,
            attempts_count=0,
            best_score=0,
            last_score=0,
            total_correct=0,
            total_questions=0,
        )
        self.session.add(progress)
        await self.session.flush()
        return progress

    async def record_attempt(
        self,
        user_id: int,
        topic_id: int,
        score: int,
        total: int,
    ) -> UserQuizProgress:
        """Record a quiz attempt and update progress stats.

        Args:
            user_id: Internal user ID
            topic_id: Topic ID
            score: Number of correct answers
            total: Total number of questions

        Returns:
            Updated UserQuizProgress
        """
        progress = await self.get_or_create(user_id, topic_id)

        progress.attempts_count += 1
        progress.last_score = score
        progress.total_correct += score
        progress.total_questions += total

        if score > progress.best_score:
            progress.best_score = score

        await self.session.flush()
        return progress

    async def get_progress(self, user_id: int, topic_id: int) -> UserQuizProgress | None:
        """Get quiz progress for a user/topic pair."""
        result = await self.session.execute(
            select(UserQuizProgress).where(
                UserQuizProgress.user_id == user_id,
                UserQuizProgress.topic_id == topic_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_stats_for_user(self, user_id: int) -> list[UserQuizProgress]:
        """Get all quiz progress for a user (for future stats page)."""
        result = await self.session.execute(
            select(UserQuizProgress)
            .where(UserQuizProgress.user_id == user_id)
            .order_by(UserQuizProgress.topic_id)
        )
        return list(result.scalars().all())

    async def get_stats_for_topic(self, topic_id: int) -> list[UserQuizProgress]:
        """Get all quiz progress for a topic (for future analytics)."""
        result = await self.session.execute(
            select(UserQuizProgress)
            .where(UserQuizProgress.topic_id == topic_id)
            .order_by(UserQuizProgress.best_score.desc())
        )
        return list(result.scalars().all())

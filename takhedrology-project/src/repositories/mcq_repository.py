"""Repository for MCQ database operations.

Handles CRUD for MCQ questions and topic-MCQ associations.
"""

from __future__ import annotations

import random

from sqlalchemy import select, update, func, delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.mcq_question import MCQQuestion
from src.models.topic_mcq import topic_mcqs


class MCQRepository:
    """Repository for MCQ CRUD operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        module_id: int,
        question: str,
        option_a: str,
        option_b: str,
        option_c: str,
        option_d: str,
        correct_answer: str,
        explanation: str | None = None,
        difficulty_id: int | None = None,
        created_by: int | None = None,
    ) -> MCQQuestion:
        """Create a new MCQ question."""
        mcq = MCQQuestion(
            module_id=module_id,
            question=question,
            option_a=option_a,
            option_b=option_b,
            option_c=option_c,
            option_d=option_d,
            correct_answer=correct_answer,
            explanation=explanation,
            difficulty_id=difficulty_id,
            created_by=created_by,
        )
        self.session.add(mcq)
        await self.session.flush()
        return mcq

    async def get_by_id(self, mcq_id: int) -> MCQQuestion | None:
        """Get an MCQ by ID with relationships loaded."""
        result = await self.session.execute(
            select(MCQQuestion)
            .where(MCQQuestion.id == mcq_id)
            .options(
                selectinload(MCQQuestion.difficulty),
                selectinload(MCQQuestion.module),
            )
        )
        return result.scalar_one_or_none()

    async def get_for_topic(self, topic_id: int) -> list[MCQQuestion]:
        """Get all MCQ questions linked to a topic."""
        result = await self.session.execute(
            select(MCQQuestion)
            .join(topic_mcqs, MCQQuestion.id == topic_mcqs.c.question_id)
            .where(topic_mcqs.c.topic_id == topic_id)
            .options(selectinload(MCQQuestion.difficulty))
            .order_by(MCQQuestion.id)
        )
        return list(result.scalars().all())

    async def get_for_module(self, module_id: int) -> list[MCQQuestion]:
        """Get all MCQ questions for a module (not topic-specific)."""
        result = await self.session.execute(
            select(MCQQuestion)
            .where(MCQQuestion.module_id == module_id)
            .options(selectinload(MCQQuestion.difficulty))
            .order_by(MCQQuestion.id)
        )
        return list(result.scalars().all())

    async def count_for_topic(self, topic_id: int) -> int:
        """Count MCQs linked to a topic."""
        result = await self.session.execute(
            select(func.count())
            .select_from(topic_mcqs)
            .where(topic_mcqs.c.topic_id == topic_id)
        )
        return result.scalar_one() or 0

    async def count_for_module(self, module_id: int) -> int:
        """Count MCQs for a module."""
        result = await self.session.execute(
            select(func.count())
            .select_from(MCQQuestion)
            .where(MCQQuestion.module_id == module_id)
        )
        return result.scalar_one() or 0

    async def link_to_topic(self, topic_id: int, question_id: int, display_order: int = 0) -> None:
        """Link an MCQ to a topic (insert into junction table)."""
        stmt = topic_mcqs.insert().values(
            topic_id=topic_id,
            question_id=question_id,
            display_order=display_order,
        )
        await self.session.execute(stmt)

    async def unlink_from_topic(self, topic_id: int, question_id: int) -> bool:
        """Remove an MCQ from a topic. Returns True if removed."""
        result = await self.session.execute(
            delete(topic_mcqs).where(
                topic_mcqs.c.topic_id == topic_id,
                topic_mcqs.c.question_id == question_id,
            )
        )
        return result.rowcount > 0

    async def is_linked_to_topic(self, topic_id: int, question_id: int) -> bool:
        """Check if an MCQ is linked to a topic."""
        result = await self.session.execute(
            select(func.count())
            .select_from(topic_mcqs)
            .where(
                topic_mcqs.c.topic_id == topic_id,
                topic_mcqs.c.question_id == question_id,
            )
        )
        return (result.scalar_one() or 0) > 0

    async def update(self, mcq_id: int, **kwargs) -> bool:
        """Update MCQ fields. Returns True if updated."""
        result = await self.session.execute(
            update(MCQQuestion).where(MCQQuestion.id == mcq_id).values(**kwargs)
        )
        return result.rowcount > 0

    async def delete(self, mcq_id: int) -> bool:
        """Delete an MCQ question (cascades to junction table). Returns True if deleted."""
        mcq = await self.get_by_id(mcq_id)
        if not mcq:
            return False
        await self.session.delete(mcq)
        return True

    async def get_random_for_topic(self, topic_id: int, count: int = 1) -> list[MCQQuestion]:
        """Get random MCQs linked to a topic."""
        all_mcqs = await self.get_for_topic(topic_id)
        if not all_mcqs:
            return []
        shuffled = all_mcqs[:]
        random.shuffle(shuffled)
        return shuffled[:count]

    async def get_random_for_module(self, module_id: int, count: int = 1) -> list[MCQQuestion]:
        """Get random MCQs for a module."""
        all_mcqs = await self.get_for_module(module_id)
        if not all_mcqs:
            return []
        shuffled = all_mcqs[:]
        random.shuffle(shuffled)
        return shuffled[:count]

"""Service for MCQ operations.

Business logic for multiple choice questions.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.mcq_question import MCQQuestion
from src.repositories.mcq_repository import MCQRepository


class MCQService:
    """Service for MCQ operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = MCQRepository(session)

    async def add_mcq(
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
        topic_id: int | None = None,
    ) -> MCQQuestion:
        """Create an MCQ and optionally link it to a topic."""
        mcq = await self.repo.create(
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
        if topic_id is not None:
            await self.repo.link_to_topic(topic_id, mcq.id)
        await self.session.commit()
        return mcq

    async def get_mcqs_for_topic(self, topic_id: int) -> list[MCQQuestion]:
        """Get all MCQs linked to a topic."""
        return await self.repo.get_for_topic(topic_id)

    async def get_mcq(self, mcq_id: int) -> MCQQuestion | None:
        """Get a single MCQ by ID."""
        return await self.repo.get_by_id(mcq_id)

    async def link_to_topic(self, topic_id: int, question_id: int) -> None:
        """Link an existing MCQ to a topic."""
        await self.repo.link_to_topic(topic_id, question_id)
        await self.session.commit()

    async def unlink_from_topic(self, topic_id: int, question_id: int) -> bool:
        """Remove an MCQ from a topic."""
        result = await self.repo.unlink_from_topic(topic_id, question_id)
        if result:
            await self.session.commit()
        return result

    async def remove_mcq(self, mcq_id: int) -> bool:
        """Delete an MCQ question entirely."""
        result = await self.repo.delete(mcq_id)
        if result:
            await self.session.commit()
        return result

    async def get_random_for_topic(self, topic_id: int, count: int = 1) -> list[MCQQuestion]:
        """Get random MCQs for a quiz."""
        return await self.repo.get_random_for_topic(topic_id, count)

    def format_mcq_question(self, mcq: MCQQuestion, index: int) -> str:
        """Format an MCQ for display in Telegram.

        Output:
        **Q1.** Question text?

        A) Option A
        B) Option B
        C) Option C
        D) Option D
        """
        lines: list[str] = []
        lines.append(f"**Q{index}.** {mcq.question}")
        lines.append("")
        lines.append(f"A) {mcq.option_a}")
        lines.append(f"B) {mcq.option_b}")
        lines.append(f"C) {mcq.option_c}")
        lines.append(f"D) {mcq.option_d}")
        return "\n".join(lines)

    def format_mcq_result(self, mcq: MCQQuestion, user_answer: str, is_correct: bool) -> str:
        """Format the result after answering an MCQ.

        Shows whether correct, the right answer, and explanation.
        """
        icon = "✅" if is_correct else "❌"
        lines: list[str] = []
        lines.append(f"{icon} **{'Correct!' if is_correct else 'Incorrect.'}**")
        lines.append(f"**Answer:** {mcq.correct_answer}) {self._get_option_text(mcq, mcq.correct_answer)}")

        if mcq.explanation:
            lines.append(f"\n💡 {mcq.explanation}")

        return "\n".join(lines)

    def _get_option_text(self, mcq: MCQQuestion, letter: str) -> str:
        """Get the option text for a given letter."""
        mapping = {
            "A": mcq.option_a,
            "B": mcq.option_b,
            "C": mcq.option_c,
            "D": mcq.option_d,
        }
        return mapping.get(letter, "")

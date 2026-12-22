"""MCQQuestion model for Takhedrology bot.

This model stores multiple choice question bank.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.difficulty_level import DifficultyLevel
    from src.models.module import Module
    from src.models.topic import Topic
    from src.models.user import User


class MCQQuestion(BaseModel):
    """MCQQuestion model for multiple choice questions.

    Stores MCQ questions linked to modules.

    Attributes:
        id: Primary key (inherited from BaseModel)
        module_id: Foreign key to modules
        question: Question text
        option_a: Choice A
        option_b: Choice B
        option_c: Choice C
        option_d: Choice D
        correct_answer: A/B/C/D
        explanation: Why correct
        created_by: Foreign key to users
    """

    __tablename__ = "mcq_questions"

    module_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("modules.id", ondelete="CASCADE"),
        nullable=False,
        comment="Source module",
    )

    question: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Question text",
    )

    option_a: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Choice A",
    )

    option_b: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Choice B",
    )

    option_c: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Choice C",
    )

    option_d: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Choice D",
    )

    correct_answer: Mapped[str] = mapped_column(
        String(1),
        nullable=False,
        comment="A/B/C/D",
    )

    explanation: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Why correct",
    )

    difficulty_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("difficulty_levels.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        comment="Question difficulty",
    )

    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="Author",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    module: Mapped[Module] = relationship(
        "Module",
        backref="mcq_questions",
        lazy="select",
        doc="Source module",
    )

    difficulty: Mapped[DifficultyLevel] = relationship(
        "DifficultyLevel",
        backref="mcq_questions",
        lazy="select",
        doc="Question difficulty",
    )

    author: Mapped[User] = relationship(
        "User",
        backref="created_mcqs",
        lazy="select",
        doc="Question author",
    )

    topics: Mapped[list[Topic]] = relationship(
        "Topic",
        secondary="topic_mcqs",
        backref="mcq_questions",
        lazy="select",
        doc="Topics with this question",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        Index("idx_mcq_questions_module", "module_id"),
        Index("idx_mcq_questions_difficulty", "difficulty_id"),
        Index("idx_mcq_questions_created_by", "created_by"),
        {"comment": "Multiple choice question bank"},
    )

    def __repr__(self) -> str:
        return f"<MCQQuestion(id={self.id}, module_id={self.module_id})>"

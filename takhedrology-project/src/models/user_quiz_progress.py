"""UserQuizProgress model for Takhedrology bot.

Tracks per-user, per-topic MCQ quiz progress.
Stores attempts_count, best_score, last_score for future statistics.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic
    from src.models.user import User


class UserQuizProgress(BaseModel):
    """Tracks MCQ quiz progress per user per topic.

    Attributes:
        user_id: FK to users
        topic_id: FK to topics
        attempts_count: Total quiz attempts
        best_score: Best score (correct answers) across all attempts
        last_score: Most recent score
        total_correct: Sum of correct answers across all attempts
        total_questions: Sum of total questions across all attempts
    """

    __tablename__ = "user_quiz_progress"

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="Quiz taker",
    )

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="Topic with MCQs",
    )

    attempts_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Total quiz attempts",
    )

    best_score: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Best score (correct count)",
    )

    last_score: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Most recent score",
    )

    total_correct: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sum of correct answers",
    )

    total_questions: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sum of total questions attempted",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    user: Mapped[User] = relationship(
        "User",
        backref="quiz_progress",
        lazy="select",
        doc="Quiz taker",
    )

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="quiz_progress",
        lazy="select",
        doc="Topic with MCQs",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("user_id", "topic_id", name="uq_quiz_progress_user_topic"),
        Index("idx_quiz_progress_user", "user_id"),
        Index("idx_quiz_progress_topic", "topic_id"),
        {"comment": "MCQ quiz progress per user per topic"},
    )

    @property
    def average_score(self) -> float:
        """Average correct percentage across all attempts."""
        if self.total_questions == 0:
            return 0.0
        return round(self.total_correct / self.total_questions * 100, 1)

    def __repr__(self) -> str:
        return (
            f"<UserQuizProgress(user_id={self.user_id}, topic_id={self.topic_id}, "
            f"attempts={self.attempts_count}, best={self.best_score})>"
        )

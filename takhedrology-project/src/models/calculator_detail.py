"""CalculatorDetail model for Takhedrology bot.

This model stores medical calculator data.
1:1 relationship with Topic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class CalculatorDetail(BaseModel):
    """CalculatorDetail model for medical calculator data.

    Stores detailed calculator information linked to a topic.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics (PK, unique for 1:1)
        formula: Calculation formula
        variables: Input variables (JSON)
        unit_output: Result unit
        references: Source citations
    """

    __tablename__ = "calculator_details"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="1:1 with topic",
    )

    formula: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Calculation formula",
    )

    variables: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Input variables (JSON)",
    )

    unit_output: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="Result unit",
    )

    references: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Source citations",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="calculator_detail",
        lazy="select",
        doc="Associated topic",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("topic_id", name="uq_calculator_detail_topic"),
        Index("idx_calculator_details_topic", "topic_id", unique=True),
        {"comment": "Medical calculator data"},
    )

    def __repr__(self) -> str:
        return f"<CalculatorDetail(topic_id={self.topic_id})>"

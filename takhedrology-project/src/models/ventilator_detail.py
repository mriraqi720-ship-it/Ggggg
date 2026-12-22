"""VentilatorDetail model for Takhedrology bot.

This model stores ventilator mode data.
1:1 relationship with Topic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class VentilatorDetail(BaseModel):
    """VentilatorDetail model for ventilator mode data.

    Stores detailed ventilator information linked to a topic.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics (PK, unique for 1:1)
        mode_name: Ventilator mode
        parameters: Settings (JSON)
        indications: When to use
        alarms: Alarm management
        weaning_criteria: Discontinuation criteria
    """

    __tablename__ = "ventilator_details"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="1:1 with topic",
    )

    mode_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Ventilator mode",
    )

    parameters: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Settings (JSON)",
    )

    indications: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="When to use",
    )

    alarms: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Alarm management",
    )

    weaning_criteria: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Discontinuation criteria",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="ventilator_detail",
        lazy="select",
        doc="Associated topic",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("topic_id", name="uq_ventilator_detail_topic"),
        Index("idx_ventilator_details_topic", "topic_id", unique=True),
        {"comment": "Ventilator mode data"},
    )

    def __repr__(self) -> str:
        return f"<VentilatorDetail(topic_id={self.topic_id}, mode='{self.mode_name}')>"

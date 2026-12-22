"""Difficulty Level model for Takhedrology bot.

This model represents content difficulty classifications.
"""

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class DifficultyLevel(BaseModel):
    """Difficulty level model for content classification.

    Stores difficulty levels for educational content.
    Used as a reference table for topics.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: Human-readable label
        description: Level explanation
        icon: UI icon identifier
        color: UI color code
        display_order: Sort order
        is_active: Enable/disable flag
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "difficulty_levels"

    name: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        index=True,
        nullable=False,
        comment="Internal code name",
    )

    display_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Human-readable label",
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Level explanation",
    )

    icon: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="UI icon identifier",
    )

    color: Mapped[str | None] = mapped_column(
        String(7),
        nullable=True,
        default=None,
        comment="UI color code (#FF5733)",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order for display",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Enable/disable flag",
    )

    def __repr__(self) -> str:
        return f"<DifficultyLevel(id={self.id}, name='{self.name}')>"

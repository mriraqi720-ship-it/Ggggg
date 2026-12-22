"""Platform model for Takhedrology bot.

This model stores media source platforms.
"""

from sqlalchemy import Boolean, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class Platform(BaseModel):
    """Platform model for media source platforms.

    Stores platform metadata for video/audio sources.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: UI label
        base_url: Embed URL pattern
        icon: UI icon
        is_active: Enable/disable flag
    """

    __tablename__ = "platforms"

    name: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        comment="Internal code",
    )

    display_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="UI label",
    )

    base_url: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        comment="Embed URL pattern",
    )

    icon: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="UI icon",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Enable/disable flag",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        Index("idx_platforms_name", "name", unique=True),
        Index("idx_platforms_active", "is_active"),
        {"comment": "Media source platforms"},
    )

    def __repr__(self) -> str:
        return f"<Platform(id={self.id}, name='{self.name}')>"

"""MediaType model for Takhedrology bot.

This model stores file type classifications for media.
"""

from sqlalchemy import Boolean, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class MediaType(BaseModel):
    """MediaType model for file type classifications.

    Stores media type metadata for categorizing uploaded files.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: UI label
        icon: UI icon
        extensions: Allowed file extensions
        max_size_mb: Upload limit
        display_order: Sort order
        is_active: Enable/disable flag
    """

    __tablename__ = "media_types"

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

    icon: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="UI icon",
    )

    extensions: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        comment="Allowed file extensions",
    )

    max_size_mb: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=10,
        server_default="10",
        comment="Upload limit in MB",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order",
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
        Index("idx_media_types_name", "name", unique=True),
        Index("idx_media_types_active", "is_active"),
        {"comment": "File type classifications"},
    )

    def __repr__(self) -> str:
        return f"<MediaType(id={self.id}, name='{self.name}')>"

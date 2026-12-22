"""ImageType model for Takhedrology bot.

This model stores image classification types.
"""

from sqlalchemy import Boolean, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class ImageType(BaseModel):
    """ImageType model for image classification.

    Stores image type metadata for categorizing uploaded images.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: UI label
        description: Explanation
        display_order: Sort order
        is_active: Enable/disable flag
    """

    __tablename__ = "image_types"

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

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Explanation",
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
        Index("idx_image_types_name", "name", unique=True),
        Index("idx_image_types_active", "is_active"),
        {"comment": "Image classification types"},
    )

    def __repr__(self) -> str:
        return f"<ImageType(id={self.id}, name='{self.name}')>"

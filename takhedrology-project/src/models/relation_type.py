"""RelationType model for Takhedrology bot.

This model stores topic relationship type classifications.
"""

from sqlalchemy import Boolean, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class RelationType(BaseModel):
    """RelationType model for topic relationship classification.

    Stores relation type metadata for topic connections.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: UI label
        icon: UI icon
        is_bidirectional: A↔B symmetric flag
        display_order: Sort order
        is_active: Enable/disable flag
    """

    __tablename__ = "relation_types"

    name: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        index=True,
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

    is_bidirectional: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="A↔B symmetric flag",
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
        Index("idx_relation_types_name", "name", unique=True),
        Index("idx_relation_types_active", "is_active"),
        {"comment": "Topic relationship type classifications"},
    )

    def __repr__(self) -> str:
        return f"<RelationType(id={self.id}, name='{self.name}')>"

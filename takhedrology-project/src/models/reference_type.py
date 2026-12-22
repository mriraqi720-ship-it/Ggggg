"""ReferenceType model for Takhedrology bot.

This model stores citation type classifications.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.reference import Reference


class ReferenceType(BaseModel):
    """ReferenceType model for citation classification.

    Stores reference type metadata for academic citations.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: UI label
        citation_format: Citation template
        display_order: Sort order
        is_active: Enable/disable flag
    """

    __tablename__ = "reference_types"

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

    citation_format: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Citation template",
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
    # Relationships
    # =========================================================================

    references: Mapped[list[Reference]] = relationship(
        "Reference",
        back_populates="reference_type",
        lazy="select",
        doc="References of this type",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        Index("idx_reference_types_name", "name", unique=True),
        Index("idx_reference_types_active", "is_active"),
        {"comment": "Citation type classifications"},
    )

    def __repr__(self) -> str:
        return f"<ReferenceType(id={self.id}, name='{self.name}')>"

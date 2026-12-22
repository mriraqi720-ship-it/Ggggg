"""Content Status model for Takhedrology bot.

This model represents publishing workflow states.
"""

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class ContentStatus(BaseModel):
    """Content status model for publishing workflow.

    Stores publishing states for educational content.
    Controls visibility and editability in the workflow.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Internal code (unique)
        display_name: Human-readable label
        description: Status explanation
        is_visible_to_authors: Author visibility flag
        is_visible_to_reviewers: Reviewer visibility flag
        is_visible_to_public: Public visibility flag
        is_editable: Edit permission flag
        requires_review: Needs approval flag
        display_order: Sort order
        is_active: Enable/disable flag
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "content_statuses"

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
        comment="Status explanation",
    )

    is_visible_to_authors: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Author visibility flag",
    )

    is_visible_to_reviewers: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Reviewer visibility flag",
    )

    is_visible_to_public: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Public visibility flag",
    )

    is_editable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Edit permission flag",
    )

    requires_review: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Needs approval flag",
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
        return f"<ContentStatus(id={self.id}, name='{self.name}')>"

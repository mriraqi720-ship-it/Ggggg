"""Content Node Page model — internal pages (0..n) within a Topic.

Pages are NOT a Content Tree level: ``section → subsection → topic`` remains
the only hierarchy. A page is an internal subdivision of a Topic's content so
long educational topics can be broken into ``[Page 1]``, ``[Page 2]``, … that
users flip through with Previous / Next while the Topic stays a single leaf.

Media and references stay Topic-scoped: every page shares the Topic's single
gallery and reference list (``content_node_media`` / ``content_node_references``
are not page-aware).
"""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel


class ContentNodePage(BaseModel):
    """A page (0-based) inside a ContentNode topic.

    Attributes:
        id:              PK (inherited)
        content_node_id: FK to the parent topic (CASCADE)
        rich_text:       page body (stored via the global content pipeline)
        is_active:       enabled / disabled (hidden from viewers when False)
        display_order:   0-based page index within the topic
        created_at / updated_at (inherited)
    """

    __tablename__ = "content_node_pages"

    content_node_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("content_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Parent topic node",
    )

    rich_text: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Page body (topics only)",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Whether the page is enabled",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="0-based page index within the topic",
    )

    topic: Mapped["ContentNode"] = relationship(  # noqa: F821
        "ContentNode",
        back_populates="pages",
        lazy="select",
    )

    __table_args__ = (
        Index("idx_cn_pages_node_order", "content_node_id", "display_order"),
        {"comment": "Internal pages within ContentNode topics"},
    )

    def __repr__(self) -> str:
        return f"<ContentNodePage(id={self.id}, order={self.display_order})>"
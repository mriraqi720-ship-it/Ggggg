"""Content Node model — generic adjacency-list tree.

Replaces the Airway-specific sections/topics tables with a module-scoped
hierarchy: ``section`` (root) → ``subsection`` (arbitrary depth) → ``topic`` (leaf).
"""

from __future__ import annotations

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel


class ContentNode(BaseModel):
    """A node in a module-scoped content tree.

    Attributes:
        id:            PK (inherited)
        module_id:     FK to modules — every tree is scoped to one module
        parent_id:     self-FK, NULL for root nodes (node_type == 'section')
        node_type:     'section' | 'subsection' | 'topic'
        title:         display label (section/subsection name or topic title)
        rich_text:     rendered content body (topic leaves only; NULL elsewhere)
        is_active:     enabled / disabled flag (sections, subsections, topics)
        is_published:  topic visibility; containers shown to users when they
                       have at least one published+active descendant
        display_order: sort key within siblings
        created_at / updated_at (inherited)
    """

    __tablename__ = "content_nodes"

    module_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("modules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Module this tree belongs to",
    )

    parent_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("content_nodes.id", ondelete="CASCADE"),
        nullable=True,
        default=None,
        index=True,
        comment="Parent node (NULL for root sections)",
    )

    node_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        comment="'section' | 'subsection' | 'topic'",
    )

    title: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Display label",
    )

    rich_text: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Rendered content body (topics only)",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Whether the node is enabled",
    )

    is_published: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Topic published flag (containers: unused)",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order among siblings",
    )

    # -- Relationships -------------------------------------------------------

    parent: Mapped["ContentNode | None"] = relationship(
        "ContentNode",
        remote_side="ContentNode.id",
        back_populates="children",
        foreign_keys="ContentNode.parent_id",
        lazy="select",
    )

    children: Mapped[list["ContentNode"]] = relationship(
        "ContentNode",
        back_populates="parent",
        foreign_keys="ContentNode.parent_id",
        lazy="select",
        order_by="ContentNode.display_order",
    )

    references: Mapped[list["ContentNodeReference"]] = relationship(  # noqa: F821
        "ContentNodeReference",
        back_populates="topic",
        lazy="select",
        order_by="ContentNodeReference.display_order",
        doc="References (topics only)",
    )

    pages: Mapped[list["ContentNodePage"]] = relationship(  # noqa: F821
        "ContentNodePage",
        back_populates="topic",
        lazy="select",
        passive_deletes=True,
        order_by="ContentNodePage.display_order",
        doc="Internal pages (topics only)",
    )

    __table_args__ = (
        CheckConstraint("LENGTH(title) >= 1", name="ck_content_nodes_title_min_length"),
        Index("idx_content_nodes_module_parent_order", "module_id", "parent_id", "display_order"),
        Index("idx_content_nodes_module_type", "module_id", "node_type", "is_active", "is_published"),
        {"comment": "Generic module-scoped content tree"},
    )

    def __repr__(self) -> str:
        return f"<ContentNode(id={self.id}, type={self.node_type}, title='{self.title}')>"

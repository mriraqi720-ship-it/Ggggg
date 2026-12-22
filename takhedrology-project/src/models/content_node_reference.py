"""Content Node Reference model — references attached to tree topic nodes.

Mirrors the former AirwayReference schema but scoped to content_nodes.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel


class ContentNodeReference(BaseModel):
    """A scientific reference attached to a ContentNode (topic leaf).

    Attributes:
        id:              PK (inherited)
        content_node_id: FK to content_nodes (CASCADE)
        title:           source title
        authors:         author list
        journal:         journal name
        year:            publication year
        volume:          volume number
        pages:           page range
        doi:             DOI
        url:             access URL
        display_order:   sort key within the topic
    """

    __tablename__ = "content_node_references"

    content_node_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("content_nodes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Associated content node (topic)",
    )

    title: Mapped[str] = mapped_column(
        String(300),
        nullable=False,
        comment="Source title",
    )

    authors: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        default=None,
        comment="Author list",
    )

    journal: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        comment="Journal name",
    )

    year: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="Publication year",
    )

    volume: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default=None,
        comment="Volume number",
    )

    pages: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default=None,
        comment="Page range",
    )

    doi: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        default=None,
        comment="DOI",
    )

    url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        default=None,
        comment="Access URL",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order within the topic",
    )

    topic: Mapped["ContentNode"] = relationship(  # noqa: F821
        "ContentNode",
        back_populates="references",
        lazy="select",
    )

    __table_args__ = (
        CheckConstraint("LENGTH(title) >= 1", name="ck_cn_refs_title_min_length"),
        Index("idx_cn_refs_node_order", "content_node_id", "display_order"),
        Index("idx_cn_refs_doi", "doi"),
        {"comment": "Scientific references for content tree topics"},
    )

    def __repr__(self) -> str:
        return f"<ContentNodeReference(id={self.id}, title='{self.title[:30]}...')>"

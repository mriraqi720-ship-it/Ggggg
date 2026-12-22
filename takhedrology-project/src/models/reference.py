"""Reference model for Takhedrology bot.

This model stores scientific citations.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.reference_type import ReferenceType
    from src.models.topic import Topic


class Reference(BaseModel):
    """Reference model for scientific citations.

    Stores academic references linked to topics.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics
        reference_type_id: Foreign key to reference_types
        title: Source title
        authors: Author list
        journal: Journal name
        year: Publication year
        volume: Volume number
        pages: Page range
        pmid: PubMed ID
        doi: DOI
        url: Access URL
    """

    __tablename__ = "references"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="Associated topic",
    )

    reference_type_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("reference_types.id", ondelete="RESTRICT"),
        nullable=False,
        comment="Citation type",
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

    pmid: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default=None,
        comment="PubMed ID",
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

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        back_populates="references",
        lazy="select",
        doc="Associated topic",
    )

    reference_type: Mapped[ReferenceType] = relationship(
        "ReferenceType",
        back_populates="references",
        lazy="select",
        doc="Citation type",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        Index("idx_references_topic", "topic_id"),
        Index("idx_references_type", "reference_type_id"),
        Index("idx_references_pmid", "pmid"),
        Index("idx_references_doi", "doi"),
        {"comment": "Scientific citations"},
    )

    def __repr__(self) -> str:
        return f"<Reference(id={self.id}, title='{self.title[:30]}...')>"

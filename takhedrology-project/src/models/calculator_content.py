"""CalculatorContent model — editable per-locale result-page content."""

from __future__ import annotations

from sqlalchemy import Boolean, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class CalculatorContent(BaseModel):
    """One editable section of one calculator's result page, per locale.

    Standard ``section_key`` values mirror the renderer sections:
    ``case_data``, ``results``, ``assessment``, ``references``.

    Reserved meta keys:
        - ``title``  -> calculator display title stored in ``title``
        - ``label``  -> result label stored in ``title``

    For standard sections ``title`` holds the section heading and
    ``content`` holds optional body prose (e.g. reference notes).
    Rows are an additional content source: the renderer falls back to
    i18n/definitions whenever no visible row matches.
    """

    __tablename__ = "calculator_contents"

    calculator_slug: Mapped[str] = mapped_column(
        String(50), nullable=False,
        comment="References a developer-defined calculator implementation",
    )
    lang: Mapped[str] = mapped_column(
        String(8), nullable=False, default="en",
        comment="Locale code (en/ar)",
    )
    section_key: Mapped[str] = mapped_column(
        String(50), nullable=False,
        comment="Section identifier or reserved meta key (title/label)",
    )
    title: Mapped[str | None] = mapped_column(
        String(255), nullable=True, default=None,
        comment="Section heading / title / label text",
    )
    content: Mapped[str | None] = mapped_column(
        Text, nullable=True, default=None,
        comment="Optional body prose (e.g. reference notes)",
    )
    position: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        comment="Display order among sections",
    )
    visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True,
        comment="Whether this row participates in rendering",
    )

    __table_args__ = (
        UniqueConstraint(
            "calculator_slug", "lang", "section_key",
            name="uq_calculator_content",
        ),
        Index("idx_calculator_content_lookup", "calculator_slug", "lang"),
        {"comment": "Editable calculator result content per locale"},
    )

    def __repr__(self) -> str:
        return (
            f"<CalculatorContent(slug={self.calculator_slug!r}, "
            f"lang={self.lang!r}, section={self.section_key!r})>"
        )

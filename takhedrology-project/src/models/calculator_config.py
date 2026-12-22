"""CalculatorConfig model — admin-managed calculator definitions and settings."""

from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database.base import BaseModel


class CalculatorConfig(BaseModel):
    """Admin-managed calculator configuration.

    Each row defines one calculator. The ``calculator_slug`` references a
    developer-defined implementation in the registry.  The admin manages
    presentation (name, description, inputs, result label) and availability
    (enabled, display_order) but never writes or executes formulas.
    """

    __tablename__ = "calculator_configs"

    calculator_slug: Mapped[str] = mapped_column(
        String(50), nullable=False, unique=True,
        comment="References a developer-defined calculator implementation",
    )
    name: Mapped[str] = mapped_column(
        String(100), nullable=False, comment="Display name",
    )
    description: Mapped[str] = mapped_column(
        String(500), nullable=False, default="", comment="Short description",
    )
    inputs_json: Mapped[str] = mapped_column(
        Text, nullable=False, default="[]",
        comment="JSON array of input field definitions",
    )
    result_label: Mapped[str] = mapped_column(
        String(100), nullable=False, default="Result",
        comment="Label for the result value",
    )
    result_unit: Mapped[str] = mapped_column(
        String(50), nullable=False, default="",
        comment="Unit for the result value",
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True,
        comment="Whether visible to users",
    )
    display_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0,
        comment="Sort order in calculator list",
    )
    cover_media_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("media.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        comment="Optional cover image (media row) shown when the calculator opens",
    )

    __table_args__ = (
        Index("idx_calc_config_slug", "calculator_slug", unique=True),
        {"comment": "Admin-managed calculator definitions"},
    )

    def __repr__(self) -> str:
        return (
            f"<CalculatorConfig(slug={self.calculator_slug!r}, "
            f"name={self.name!r}, enabled={self.enabled})>"
        )

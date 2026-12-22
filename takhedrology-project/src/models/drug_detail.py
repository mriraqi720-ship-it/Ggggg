"""DrugDetail model for Takhedrology bot.

This model stores drug-specific pharmacological data.
1:1 relationship with Topic. Drugs-module only — never referenced by generic Topic code.

Trade Names:
    Stored as JSON array in a Text column. The `trade_names_list` property
    parses and returns a Python list. When a normalized TradeName table is
    added later, this field can be deprecated without breaking the API.

Side Effects:
    Stored as a single Text field. Sections are separated by `\n---\n`
    delimiters in this order: Common | Serious | Rare.
    When the UI needs to split them, parse by delimiter.
    Sections may be empty (consecutive delimiters).

Route / Pregnancy:
    Editor uses predefined selectable values (see DRUG_ROUTES, PREGNANCY_CATEGORIES).
    Stored as short strings. Lists are easily extendable without schema changes.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic

# ── Predefined route options ───────────────────────────────────────
# Extendable: add new entries without schema changes.
DRUG_ROUTES: list[dict[str, str]] = [
    {"key": "IV", "label": "IV (Intravenous)"},
    {"key": "IM", "label": "IM (Intramuscular)"},
    {"key": "PO", "label": "PO (Oral)"},
    {"key": "SC", "label": "SC (Subcutaneous)"},
    {"key": "INH", "label": "Inhalation"},
    {"key": "TOP", "label": "Topical"},
    {"key": "EPI", "label": "Epidural"},
    {"key": "ITH", "label": "Intrathecal"},
    {"key": "PR", "label": "Rectal"},
    {"key": "SL", "label": "Sublingual"},
    {"key": "IN", "label": "Intranasal"},
]

DRUG_ROUTES_MAP: dict[str, str] = {r["key"]: r["label"] for r in DRUG_ROUTES}

# ── Predefined pregnancy categories ────────────────────────────────
# Future classification systems (PLLR, etc.) can extend this list.
PREGNANCY_CATEGORIES: list[dict[str, str]] = [
    {"key": "A", "label": "A — No risk"},
    {"key": "B", "label": "B — No evidence of risk"},
    {"key": "C", "label": "C — Risk cannot be ruled out"},
    {"key": "D", "label": "D — Positive evidence of risk"},
    {"key": "X", "label": "X — Contraindicated"},
    {"key": "N", "label": "Not classified"},
]

PREGNANCY_MAP: dict[str, str] = {c["key"]: c["label"] for c in PREGNANCY_CATEGORIES}

# ── Controlled substance schedules ─────────────────────────────────
CONTROLLED_SCHEDULES: list[dict[str, str]] = [
    {"key": "I", "label": "Schedule I"},
    {"key": "II", "label": "Schedule II"},
    {"key": "III", "label": "Schedule III"},
    {"key": "IV", "label": "Schedule IV"},
    {"key": "V", "label": "Schedule V"},
]

CONTROLLED_MAP: dict[str, str] = {s["key"]: s["label"] for s in CONTROLLED_SCHEDULES}

# ── Side Effects delimiter ─────────────────────────────────────────
# Convention: sections separated by `\n---\n`
# Order: Common | Serious | Rare
# Empty sections allowed (consecutive delimiters).
SIDE_EFFECTS_DELIMITER = "\n---\n"
SIDE_EFFECTS_SECTIONS = ["Common", "Serious", "Rare"]


class DrugDetail(BaseModel):
    """DrugDetail model for drug-specific pharmacological data.

    Stores detailed drug information linked to a topic.
    This is a Drugs-module sidecar table — never used by the generic Topic editor/viewer.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics (PK, unique for 1:1)
        generic_name: Official drug name
        trade_names: JSON array of trade/brand names (Text column)
        drug_class: Pharmacological class
        route: Short route key (e.g. "IV", "PO") — see DRUG_ROUTES
        pregnancy_category: Category key (e.g. "A", "B") — see PREGNANCY_CATEGORIES
        controlled_drug: Schedule key (e.g. "II", "IV") — see CONTROLLED_SCHEDULES
        onset: Onset time
        duration: Duration of action
        metabolism: Metabolic pathway
        elimination: Elimination route
        half_life: Half-life
    """

    __tablename__ = "drug_details"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="1:1 with topic",
    )

    generic_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Official drug name",
    )

    trade_names: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="JSON array of trade/brand names",
    )

    drug_class: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        default=None,
        comment="Pharmacological class",
    )

    route: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default=None,
        comment="Route key from DRUG_ROUTES",
    )

    pregnancy_category: Mapped[str | None] = mapped_column(
        String(5),
        nullable=True,
        default=None,
        comment="Category key from PREGNANCY_CATEGORIES",
    )

    controlled_drug: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
        default=None,
        comment="Schedule key from CONTROLLED_SCHEDULES",
    )

    onset: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="Onset time",
    )

    duration: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="Duration of action",
    )

    metabolism: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        comment="Metabolic pathway",
    )

    elimination: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        comment="Elimination route",
    )

    half_life: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="Half-life",
    )

    # =========================================================================
    # Properties
    # =========================================================================

    @property
    def trade_names_list(self) -> list[str]:
        """Parse trade_names JSON string into a list.

        Returns empty list if None or invalid JSON.
        When a normalized TradeName table is added later,
        this property can be updated to query that table.
        """
        if not self.trade_names:
            return []
        try:
            parsed = json.loads(self.trade_names)
            if isinstance(parsed, list):
                return [str(tn) for tn in parsed if tn]
        except (json.JSONDecodeError, TypeError):
            pass
        # Fallback: treat as comma-separated string (backward compatibility)
        return [tn.strip() for tn in self.trade_names.split(",") if tn.strip()]

    @property
    def trade_names_display(self) -> str:
        """Return trade names as a human-readable string."""
        names = self.trade_names_list
        return ", ".join(names) if names else "—"

    @property
    def route_display(self) -> str:
        """Return the display label for the route key."""
        if self.route:
            return DRUG_ROUTES_MAP.get(self.route, self.route)
        return "—"

    @property
    def pregnancy_display(self) -> str:
        """Return the display label for the pregnancy category key."""
        if self.pregnancy_category:
            return PREGNANCY_MAP.get(self.pregnancy_category, self.pregnancy_category)
        return "—"

    @property
    def controlled_display(self) -> str:
        """Return the display label for the controlled drug schedule."""
        if self.controlled_drug:
            return CONTROLLED_MAP.get(self.controlled_drug, f"Schedule {self.controlled_drug}")
        return "—"

    @property
    def side_effects_common(self) -> str | None:
        """Get the Common side effects section."""
        return self._get_side_effects_section(0)

    @property
    def side_effects_serious(self) -> str | None:
        """Get the Serious side effects section."""
        return self._get_side_effects_section(1)

    @property
    def side_effects_rare(self) -> str | None:
        """Get the Rare side effects section."""
        return self._get_side_effects_section(2)

    def _get_side_effects_section(self, index: int) -> str | None:
        """Get a specific section from the side_effects field by index."""
        # Side effects are stored in the TopicSection with key "side_effects"
        # This is a helper for when the detail is loaded
        return None  # Actual data lives in topic_sections, not drug_details

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="drug_detail",
        lazy="select",
        doc="Associated topic",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("topic_id", name="uq_drug_detail_topic"),
        Index("idx_drug_details_topic", "topic_id", unique=True),
        {"comment": "Drug-specific pharmacological data"},
    )

    def __repr__(self) -> str:
        return f"<DrugDetail(topic_id={self.topic_id}, name='{self.generic_name}')>"

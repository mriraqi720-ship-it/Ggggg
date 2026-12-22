"""Excel import for the Drugs module (Dry Run + atomic write).

``analyze_workbook`` parses an ``.xlsx`` workbook (one row per drug) and
produces a validation report WITHOUT touching the database. The report
shows every detected column classified as one of:

    - Mapped             (header → application field/section)
    - Intentionally ignored (recognized app section that is not
                            imported from a free-text Excel column,
                            e.g. references / media / mcqs)
    - Invalid/unknown    (no mapping — the column will NOT be imported)

Columns that resemble a supported field but are not mapped are flagged so a
missing mapping is obvious BEFORE anything is written to the database.

``perform_import`` writes a previously analyzed result to the database
atomically: on the first failure everything is rolled back. Rows without a
Generic name are skipped, existing drugs are updated in place, in-file
duplicates are imported once, and blank cells never create empty sections.

The mapping between Excel columns and the application's supported drug
fields is centralized in ``FIELD_MAPPINGS`` (one authoritative registry).
Every supported DrugDetail column, Topic field, and free-text TopicSection
of the drugs module is declared there, together with its header aliases.

Import guarantees:
    - Read-only analysis; writes happen only after explicit confirmation.
    - Reuses the current drug/content architecture: values are mapped onto
      Topic, TopicSection, and DrugDetail fields.
    - The Drug Viewer is untouched; imported content simply appears through
      the existing viewer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession

from src.config.module_sections import get_section_title
from src.core.database.engine import async_session_factory
from src.i18n import Keys, t

# ── Centralized authoritative mapping ────────────────────────────────────────
# ONE registry between Excel headers and the application's supported drug
# fields/sections. Every entry declares:
#   key     → canonical field/section key (DrugDetail column, Topic column,
#              or TopicSection key for the drugs module)
#   target  → "detail" (DrugDetail column), "topic" (Topic column),
#             "section" (free-text TopicSection), or "ignored" (recognized
#             app section that is NOT imported from an Excel column)
#   aliases → normalized Excel header aliases that resolve to this field
# This is the single source of truth; all derived maps are built from it.

FIELD_MAPPINGS: list[dict[str, object]] = [
    # ── Topic / DrugDetail scalar fields ───────────────────────────
    {"key": "generic_name", "target": "detail", "aliases": ("generic name", "generic")},
    {"key": "trade_names", "target": "detail", "aliases": ("trade name", "trade names", "trade")},
    {"key": "drug_class", "target": "detail", "aliases": ("class", "drug class")},
    {"key": "description", "target": "topic", "aliases": ("short description", "short desc", "description")},
    # ── DrugDetail pharmacological scalars ─────────────────────────
    {"key": "route", "target": "detail", "aliases": ("route", "routes", "administration route")},
    {"key": "pregnancy_category", "target": "detail", "aliases": ("pregnancy", "pregnancy category")},
    {"key": "controlled_drug", "target": "detail", "aliases": ("controlled", "controlled drug", "controlled substance", "schedule")},
    {"key": "onset", "target": "detail", "aliases": ("onset", "onset time", "onset of action")},
    {"key": "duration", "target": "detail", "aliases": ("duration", "duration of action")},
    {"key": "metabolism", "target": "detail", "aliases": ("metabolism", "metabolic pathway")},
    {"key": "elimination", "target": "detail", "aliases": ("elimination", "elimination route")},
    {"key": "half_life", "target": "detail", "aliases": ("half life", "half-life", "halflife")},
    # ── Free-text TopicSections (drugs module) ─────────────────────
    {"key": "general_info", "target": "section", "aliases": ("general info", "general information", "general")},
    {"key": "indications", "target": "section", "aliases": ("indication", "indications")},
    {"key": "contraindications", "target": "section", "aliases": ("contraindication", "contraindications")},
    {"key": "mechanism", "target": "section", "aliases": ("mechanism", "mechanism of action")},
    {"key": "dosage", "target": "section", "aliases": ("dosage", "dose", "doses")},
    {"key": "pharmacokinetics", "target": "section", "aliases": ("kinetics", "pharmacokinetics")},
    {"key": "side_effects", "target": "section", "aliases": ("effects", "side effect", "side effects", "adverse effects")},
    {"key": "clinical_pearls", "target": "section", "aliases": ("notes", "clinical pearls", "pearls")},
    # ── Recognized app sections — NOT imported from Excel ──────────
    {"key": "references", "target": "ignored", "aliases": ("references", "reference")},
    {"key": "media", "target": "ignored", "aliases": ("media", "images")},
    {"key": "mcqs", "target": "ignored", "aliases": ("mcqs", "mcq", "questions")},
]

# Derived maps (built from FIELD_MAPPINGS — never hand-edited).
HEADER_ALIASES: dict[str, str] = {}
for _fm in FIELD_MAPPINGS:
    for _alias in _fm["aliases"]:  # type: ignore[union-attr]
        HEADER_ALIASES.setdefault(_alias, _fm["key"])

DETAIL_FIELDS: set[str] = {fm["key"] for fm in FIELD_MAPPINGS if fm["target"] == "detail"}
TOPIC_FIELDS: set[str] = {fm["key"] for fm in FIELD_MAPPINGS if fm["target"] == "topic"}
SECTION_FIELDS: set[str] = {fm["key"] for fm in FIELD_MAPPINGS if fm["target"] == "section"}
IGNORED_FIELDS: set[str] = {fm["key"] for fm in FIELD_MAPPINGS if fm["target"] == "ignored"}

# Canonical order used for the "missing fields" report (importable fields only).
ORDERED_FIELDS: list[str] = [fm["key"] for fm in FIELD_MAPPINGS if fm["target"] != "ignored"]

REQUIRED_FIELDS: set[str] = {"generic_name"}

# Expected workbook header (first row), in order. Matches the current team
# spreadsheet layout (e.g. "Takhderology 2 - corrected.xlsx").
EXPECTED_HEADERS: list[str] = [
    "Generic name",
    "Trade name",
    "Short description",
    "General info",
    "Indication",
    "Contraindication",
    "Dosage",
    "Side effect",
]

# Trade names are separated by dots, commas, semicolons, pipes, or newlines.
_TRADE_SEPARATORS = re.compile(r"[.,;|\n]+")


class WorkbookError(Exception):
    """Raised when the uploaded file is not a readable Excel workbook."""


@dataclass
class ImportedRow:
    """A single data row parsed from the workbook (nothing written to DB)."""

    row_number: int
    generic_name: str | None
    trade_names: list[str] = field(default_factory=list)
    drug_class: str | None = None
    description: str | None = None
    detail: dict[str, str] = field(default_factory=dict)
    sections: dict[str, str] = field(default_factory=dict)
    missing_fields: list[str] = field(default_factory=list)
    valid: bool = False


@dataclass
class ImportDryRun:
    """Result of a read-only Dry Run import analysis."""

    file_name: str
    columns: list[str]
    mapping: list[tuple[str, str]]
    unmapped_columns: list[str]
    ignored_columns: list[str] = field(default_factory=list)
    similar_columns: list[tuple[str, list[str]]] = field(default_factory=list)
    rows: list[ImportedRow] = field(default_factory=list)
    duplicate_groups: list[tuple[str, list[int]]] = field(default_factory=list)
    existing_conflicts: list[tuple[str, int]] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return len(self.rows)

    @property
    def valid_count(self) -> int:
        return sum(1 for r in self.rows if r.valid)

    @property
    def invalid_count(self) -> int:
        return self.total_rows - self.valid_count


@dataclass
class ImportResult:
    """Outcome of a confirmed (write) import."""

    total_rows: int = 0
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    @property
    def created_count(self) -> int:
        return len(self.created)

    @property
    def updated_count(self) -> int:
        return len(self.updated)

    @property
    def skipped_count(self) -> int:
        return len(self.skipped)

    @property
    def success(self) -> bool:
        return not self.failed


def _normalize(value: object) -> str:
    return " ".join(str(value).split()).strip().lower()


def _is_empty(value: object) -> bool:
    """Treat None, whitespace, and empty markers (incl. Arabic "[فارغ]") as empty."""
    if value is None:
        return True
    if isinstance(value, (int, float)):
        return False
    text = _normalize(value)
    if not text:
        return True
    bare = text.strip("[]()")
    return bare in {"فارغ", "empty", "-", "--", "—", "n/a", "na", "none", "null"}


def _split_trade_names(value: object) -> list[str]:
    if _is_empty(value):
        return []
    parts = _TRADE_SEPARATORS.split(str(value))
    return [part.strip() for part in parts if part.strip()]


def _find_header_row(worksheet) -> tuple[tuple, int] | None:
    """Return the first non-empty header row and its 1-based row index."""
    for index, row in enumerate(worksheet.iter_rows(values_only=True), start=1):
        non_empty = [cell for cell in row if not _is_empty(cell)]
        if len(non_empty) >= 2:
            return row, index
    return None


def _build_header_map(header_row: tuple) -> tuple[list[str], dict[str, int]]:
    """Return detected column labels and a normalized-header → column-index map."""
    columns: list[str] = []
    header_map: dict[str, int] = {}
    for index, cell in enumerate(header_row):
        if _is_empty(cell):
            continue
        label = str(cell).strip()
        columns.append(label)
        header_map.setdefault(_normalize(label), index)
    return columns, header_map


def _field_index_map(header_map: dict[str, int]) -> dict[str, int]:
    """Map canonical importable field keys to column indices.

    Ignored fields (references/media/mcqs) are never added here: their
    columns are reported as intentionally ignored and never parsed.
    """
    field_index: dict[str, int] = {}
    for header_key, index in header_map.items():
        field = HEADER_ALIASES.get(header_key)
        if field is None or field in IGNORED_FIELDS:
            continue
        field_index.setdefault(field, index)
    return field_index


def _target_label(field: str, lang: str) -> str:
    """Human-readable storage target for a canonical field key."""
    if field == "generic_name":
        return "DrugDetail.generic_name + Topic.title"
    if field == "trade_names":
        return "DrugDetail.trade_names"
    if field == "drug_class":
        return "DrugDetail.drug_class"
    if field == "route":
        return "DrugDetail.route"
    if field == "pregnancy_category":
        return "DrugDetail.pregnancy_category"
    if field == "controlled_drug":
        return "DrugDetail.controlled_drug"
    if field == "onset":
        return "DrugDetail.onset"
    if field == "duration":
        return "DrugDetail.duration"
    if field == "metabolism":
        return "DrugDetail.metabolism"
    if field == "elimination":
        return "DrugDetail.elimination"
    if field == "half_life":
        return "DrugDetail.half_life"
    if field == "description":
        return "Topic.description"
    return f"Section: {get_section_title(field, 'drugs', lang)}"


def _find_similar_fields(label: str) -> list[str]:
    """Return supported fields that a header could plausibly be a misspelling of.

    Used for pre-import validation: a column that looks like a supported
    field but has no mapping must be reported, never silently dropped.
    """
    norm = _normalize(label)
    if not norm:
        return []
    hits: list[str] = []
    for fm in FIELD_MAPPINGS:
        if fm["target"] == "ignored":
            continue
        aliases: tuple[str, ...] = fm["aliases"]  # type: ignore[assignment]
        for alias in aliases:
            if len(alias) >= 3 and (alias in norm or norm in alias):
                hits.append(fm["key"])
                break
    return hits


def _build_mapping(
    columns: list[str],
    lang: str,
) -> tuple[
    list[tuple[str, str]],
    list[str],
    list[str],
    list[tuple[str, list[str]]],
]:
    """Classify every detected column.

    Returns (mapping, unmapped, ignored, similar) where:
        mapping   → ordered (label, target) pairs for mapped columns
        unmapped  → labels with no known alias (Invalid/unknown)
        ignored   → labels of recognized-but-not-imported app sections
        similar   → (label, [suggested field keys]) for unmapped columns
                    that resemble a supported field
    """
    mapping: list[tuple[str, str]] = []
    unmapped: list[str] = []
    ignored: list[str] = []
    similar: list[tuple[str, list[str]]] = []
    for label in columns:
        field = HEADER_ALIASES.get(_normalize(label))
        if field is None:
            unmapped.append(label)
            hits = _find_similar_fields(label)
            if hits:
                similar.append((label, hits))
            continue
        if field in IGNORED_FIELDS:
            ignored.append(label)
            continue
        mapping.append((label, _target_label(field, lang)))
    return mapping, unmapped, ignored, similar


def _parse_row(
    row_number: int,
    values: tuple,
    field_index: dict[str, int],
) -> ImportedRow:
    """Parse one data row into an ImportedRow (no DB access)."""
    generic_name: str | None = None
    trade_names: list[str] = []
    drug_class: str | None = None
    description: str | None = None
    detail: dict[str, str] = {}
    sections: dict[str, str] = {}

    for field, index in field_index.items():
        if index >= len(values):
            continue
        value = values[index]
        if _is_empty(value):
            continue
        text = str(value).strip()
        if field == "generic_name":
            generic_name = text
        elif field == "trade_names":
            trade_names = _split_trade_names(value)
        elif field == "drug_class":
            drug_class = text
        elif field == "description":
            description = text
        elif field in SECTION_FIELDS:
            sections[field] = text
        elif field in DETAIL_FIELDS:
            detail[field] = text

    missing_fields = [
        field for field in ORDERED_FIELDS
        if field in field_index and (
            field_index[field] >= len(values) or _is_empty(values[field_index[field]])
        )
    ]
    valid = generic_name is not None

    return ImportedRow(
        row_number=row_number,
        generic_name=generic_name,
        trade_names=trade_names,
        drug_class=drug_class,
        description=description,
        detail=detail,
        sections=sections,
        missing_fields=missing_fields,
        valid=valid,
    )


def _find_in_file_duplicates(rows: list[ImportedRow]) -> list[tuple[str, list[int]]]:
    """Return (display name, row numbers) groups with more than one occurrence."""
    groups: dict[str, list[int]] = {}
    display: dict[str, str] = {}
    for row in rows:
        if not row.generic_name:
            continue
        key = _normalize(row.generic_name)
        groups.setdefault(key, []).append(row.row_number)
        display.setdefault(key, row.generic_name)
    return [
        (display[key], numbers)
        for key, numbers in groups.items()
        if len(numbers) > 1
    ]


async def _find_existing_conflicts(
    rows: list[ImportedRow],
) -> list[tuple[str, int]]:
    """Find topics whose title already matches a generic name (read-only)."""
    names = {row.generic_name for row in rows if row.generic_name}
    if not names:
        return []

    from sqlalchemy import func, select

    from src.models.topic import Topic

    conflicts: list[tuple[str, int]] = []
    async with async_session_factory() as session:
        for name in names:
            result = await session.execute(
                select(Topic.id).where(func.lower(Topic.title) == name.lower())
            )
            topic_id = result.scalar_one_or_none()
            if topic_id is not None:
                conflicts.append((name, topic_id))
    return conflicts


async def analyze_workbook(path: str, file_name: str = "", lang: str = "en") -> ImportDryRun:
    """Parse an ``.xlsx`` workbook and produce a Dry Run analysis.

    Read-only: never writes to the database.
    """
    try:
        workbook = load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        raise WorkbookError(str(exc)) from exc

    try:
        worksheet = workbook.active
        found = _find_header_row(worksheet)
        if found is None:
            return ImportDryRun(
                file_name=file_name,
                columns=[],
                mapping=[],
                unmapped_columns=[],
            )

        header_row, header_row_index = found
        columns, header_map = _build_header_map(header_row)
        field_index = _field_index_map(header_map)
        mapping, unmapped, ignored, similar = _build_mapping(columns, lang)

        rows: list[ImportedRow] = []
        for offset, values in enumerate(
            worksheet.iter_rows(min_row=header_row_index + 1, values_only=True),
            start=header_row_index + 1,
        ):
            if all(_is_empty(value) for value in values):
                continue
            rows.append(_parse_row(offset, values, field_index))

        duplicates = _find_in_file_duplicates(rows)
        conflicts = await _find_existing_conflicts(rows)

        return ImportDryRun(
            file_name=file_name,
            columns=columns,
            mapping=mapping,
            unmapped_columns=unmapped,
            ignored_columns=ignored,
            similar_columns=similar,
            rows=rows,
            duplicate_groups=duplicates,
            existing_conflicts=conflicts,
        )
    finally:
        workbook.close()


_MAX_REPORT_ROWS = 20
_MAX_MISSING_ROWS = 10


def _field_label(field: str, lang: str) -> str:
    if field in DETAIL_FIELDS or field in TOPIC_FIELDS:
        return _target_label(field, lang)
    return get_section_title(field, "drugs", lang)


def _row_numbers(numbers: list[int], lang: str) -> str:
    """Render a comma-separated row-number list (truncated at the cap)."""
    text = ", ".join(map(str, numbers[:_MAX_MISSING_ROWS]))
    if len(numbers) > _MAX_MISSING_ROWS:
        text += "…"
    return t(Keys.ADMIN_IMPORT_REPORT_ROWS_NUM, lang=lang, numbers=text)


def format_dry_run_report(result: ImportDryRun, lang: str) -> str:
    """Build the human-readable Dry Run report text."""
    lines: list[str] = [t(Keys.ADMIN_IMPORT_REPORT_TITLE, lang=lang), ""]

    if not result.columns and not result.rows:
        lines.append(t(Keys.ADMIN_IMPORT_REPORT_EMPTY, lang=lang, name=result.file_name))
        lines.append("")
        lines.append(t(Keys.ADMIN_IMPORT_REPORT_DRY_RUN, lang=lang))
        return "\n".join(lines)

    lines.append(t(Keys.ADMIN_IMPORT_REPORT_FILE, lang=lang, name=result.file_name))
    lines.append(
        t(
            Keys.ADMIN_IMPORT_REPORT_ROWS,
            lang=lang,
            total=result.total_rows,
            valid=result.valid_count,
            invalid=result.invalid_count,
        )
    )
    lines.append(t(Keys.ADMIN_IMPORT_REPORT_COLUMNS, lang=lang, count=len(result.columns)))
    lines.append("")

    lines.append(t(Keys.ADMIN_IMPORT_REPORT_MAPPING, lang=lang))
    for index, (label, target) in enumerate(result.mapping, start=1):
        lines.append(f"{index}. {label} → {target}")
    if result.ignored_columns:
        lines.append(
            t(
                Keys.ADMIN_IMPORT_REPORT_IGNORED,
                lang=lang,
                names=", ".join(result.ignored_columns),
            )
        )
    if result.unmapped_columns:
        lines.append(
            t(
                Keys.ADMIN_IMPORT_REPORT_UNMAPPED,
                lang=lang,
                names=", ".join(result.unmapped_columns),
            )
        )
        lines.append(t(Keys.ADMIN_IMPORT_REPORT_UNMAPPED_WILL_NOT, lang=lang))
        for label, hints in result.similar_columns:
            lines.append(
                t(
                    Keys.ADMIN_IMPORT_REPORT_UNMAPPED_SIMILAR,
                    lang=lang,
                    name=label,
                    hints=", ".join(_field_label(h, lang) for h in hints),
                )
            )
    lines.append("")

    lines.append(t(Keys.ADMIN_IMPORT_REPORT_ROWS_DETECTED, lang=lang))
    for row in result.rows[:_MAX_REPORT_ROWS]:
        if row.valid:
            name = row.generic_name or "—"
            drug_class = row.drug_class or "—"
            line = f"{row.row_number}. {name} — {drug_class} ✅"
            if row.missing_fields:
                labels = [
                    _field_label(f, lang)
                    for f in row.missing_fields[:_MAX_MISSING_ROWS]
                ]
                inline = t(
                    Keys.ADMIN_IMPORT_REPORT_MISSING_INLINE,
                    lang=lang,
                    fields=", ".join(labels),
                )
                line += f" ({inline})"
        else:
            line = f"{row.row_number}. — ⚠️ {t(Keys.ADMIN_IMPORT_REPORT_INVALID, lang=lang)}"
        lines.append(line)
    remaining = max(0, result.total_rows - _MAX_REPORT_ROWS)
    if remaining:
        lines.append(t(Keys.ADMIN_IMPORT_REPORT_MORE, lang=lang, count=remaining))
    lines.append("")

    missing_by_field: dict[str, list[int]] = {}
    for row in result.rows:
        for field in row.missing_fields:
            missing_by_field.setdefault(field, []).append(row.row_number)

    if missing_by_field:
        lines.append(t(Keys.ADMIN_IMPORT_REPORT_MISSING, lang=lang))
        for field, numbers in missing_by_field.items():
            lines.append(f"• {_field_label(field, lang)}: {_row_numbers(numbers, lang)}")
        lines.append("")

    lines.append(t(Keys.ADMIN_IMPORT_REPORT_DUPLICATES, lang=lang))
    if result.duplicate_groups:
        for name, numbers in result.duplicate_groups:
            lines.append(f'• "{name}": {_row_numbers(numbers, lang)}')
    else:
        lines.append(t(Keys.ADMIN_IMPORT_REPORT_NONE, lang=lang))
    for name, topic_id in result.existing_conflicts:
        lines.append(
            t(Keys.ADMIN_IMPORT_REPORT_EXISTS, lang=lang, name=name, topic_id=topic_id)
        )
    lines.append("")

    lines.append(t(Keys.ADMIN_IMPORT_REPORT_DRY_RUN, lang=lang))
    return "\n".join(lines)


# ── Confirmed import (write path) ─────────────────────────────────────


async def _write_row_content(
    session: AsyncSession,
    topic,
    row: ImportedRow,
) -> None:
    """Write DrugDetail + non-blank TopicSections for a topic (create or upsert).

    Blank cells are skipped: an empty trade name / class cell never clears
    the existing value, and empty section cells never create or overwrite
    a TopicSection.
    """
    import json

    from sqlalchemy import select

    from src.models.drug_detail import DrugDetail
    from src.models.topic_section import TopicSection

    detail = (
        await session.execute(
            select(DrugDetail).where(DrugDetail.topic_id == topic.id)
        )
    ).scalar_one_or_none()

    if detail is None:
        detail = DrugDetail(
            topic_id=topic.id,
            generic_name=row.generic_name,
            trade_names=None,
            drug_class=None,
        )
        session.add(detail)

    detail.generic_name = row.generic_name
    if row.trade_names:
        detail.trade_names = json.dumps(row.trade_names, ensure_ascii=False)
    if row.drug_class:
        detail.drug_class = row.drug_class
    for column, value in row.detail.items():
        if value:
            setattr(detail, column, value)
    await session.flush()

    for section_key, content in row.sections.items():
        existing = (
            await session.execute(
                select(TopicSection).where(
                    TopicSection.topic_id == topic.id,
                    TopicSection.section_key == section_key,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.section_data = content
        else:
            session.add(
                TopicSection(
                    topic_id=topic.id,
                    section_key=section_key,
                    section_data=content,
                )
            )


async def perform_import(
    result: ImportDryRun,
    *,
    session: AsyncSession,
    created_by: int,
) -> ImportResult:
    """Atomically import a previously analyzed Dry Run result.

    Writes happen inside a single transaction: on the first failure
    everything is rolled back and ``ImportResult.failed`` is populated.
    Rows without a Generic name are skipped; in-file duplicates are
    imported once (first occurrence wins); existing drugs (same generic
    name in the drugs module) are updated in place; blank sections are
    never created.
    """
    from sqlalchemy import func, select

    from src.models.content_status import ContentStatus
    from src.models.module import Module
    from src.models.topic import Topic

    from src.utils.slug import SlugService

    outcome = ImportResult(total_rows=result.total_rows)

    module = (
        await session.execute(select(Module).where(Module.slug == "drugs"))
    ).scalar_one_or_none()
    if module is None:
        outcome.failed.append("Drugs module not found")
        return outcome

    status = (
        await session.execute(
            select(ContentStatus).where(ContentStatus.name == "draft")
        )
    ).scalar_one_or_none()
    if status is None:
        outcome.failed.append("Draft status not found")
        return outcome

    slug_service = SlugService(session)
    seen: set[str] = set()

    try:
        for row in result.rows:
            if not row.valid or not row.generic_name:
                outcome.skipped.append(f"Row {row.row_number} (missing Generic name)")
                continue

            key = _normalize(row.generic_name)
            if key in seen:
                outcome.skipped.append(row.generic_name)
                continue
            seen.add(key)

            existing = (
                await session.execute(
                    select(Topic).where(
                        Topic.module_id == module.id,
                        func.lower(Topic.title) == key,
                    )
                )
            ).scalar_one_or_none()

            if existing is not None:
                if row.description:
                    existing.description = row.description
                await _write_row_content(session, existing, row)
                outcome.updated.append(row.generic_name)
            else:
                slug = await slug_service.generate_from_title(row.generic_name)
                topic = Topic(
                    module_id=module.id,
                    slug=slug,
                    title=row.generic_name,
                    description=row.description,
                    status_id=status.id,
                    created_by=created_by,
                )
                session.add(topic)
                await session.flush()
                await _write_row_content(session, topic, row)
                outcome.created.append(row.generic_name)

        await session.commit()
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        outcome.created.clear()
        outcome.updated.clear()
        outcome.skipped.clear()
        outcome.failed.append(str(exc))

    return outcome


_MAX_RESULT_ROWS = 20


def _result_list(names: list[str], lang: str) -> list[str]:
    """Render an import-result name list, capped at the report limit."""
    shown = names[:_MAX_RESULT_ROWS]
    lines = [f"• {name}" for name in shown]
    remaining = len(names) - len(shown)
    if remaining:
        lines.append(t(Keys.ADMIN_IMPORT_RESULT_MORE, lang=lang, count=remaining))
    return lines


def format_import_report(result: ImportResult, lang: str) -> str:
    """Build the human-readable report shown after a confirmed import."""
    lines: list[str] = [t(Keys.ADMIN_IMPORT_RESULT_TITLE, lang=lang), ""]

    if not result.success:
        lines.append(t(Keys.ADMIN_IMPORT_RESULT_FAILED, lang=lang))
        for error in result.failed:
            lines.append(f"• {error}")
        lines.append("")
        lines.append(t(Keys.ADMIN_IMPORT_RESULT_ROLLED_BACK, lang=lang))
        return "\n".join(lines)

    lines.append(
        t(
            Keys.ADMIN_IMPORT_RESULT_SUMMARY,
            lang=lang,
            total=result.total_rows,
            created=result.created_count,
            updated=result.updated_count,
            skipped=result.skipped_count,
        )
    )
    if result.created:
        lines.append("")
        lines.append(t(Keys.ADMIN_IMPORT_RESULT_CREATED, lang=lang))
        lines.extend(_result_list(result.created, lang))
    if result.updated:
        lines.append("")
        lines.append(t(Keys.ADMIN_IMPORT_RESULT_UPDATED, lang=lang))
        lines.extend(_result_list(result.updated, lang))
    if result.skipped:
        lines.append("")
        lines.append(t(Keys.ADMIN_IMPORT_RESULT_SKIPPED, lang=lang))
        lines.extend(_result_list(result.skipped, lang))

    return "\n".join(lines)

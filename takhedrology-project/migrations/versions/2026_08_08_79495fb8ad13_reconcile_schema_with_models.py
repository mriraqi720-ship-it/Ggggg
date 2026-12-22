"""reconcile schema with current models

Rebuilds any table whose live definition diverges from the SQLAlchemy models so
that ``alembic check`` reports zero drift after this revision — on freshly
migrated databases (whose tables are all empty) and on the existing model-built
database alike.

How it works
------------
Drift is detected with alembic's own ``compare_metadata`` comparator (the same
logic that backs ``alembic check``), so "no diffs detected" is equivalent to a
clean check.  Every table with a diff is rebuilt from the compiled DDL of its
SQLAlchemy model:

* empty tables are dropped and recreated (fresh installs — ``b00000000001``
  leaves every table empty);
* non-empty tables are rebuilt via create-new / copy / drop / rename so rows
  are preserved; if a model column that cannot be backfilled (NOT NULL, no
  default) is absent the revision aborts rather than risk data loss.

``create_all()`` is deliberately not used: tables are handled individually and
the final state is verified by re-running ``compare_metadata``.

For the existing database (``data/takhedrology.db``, built via ``create_all``)
the only divergence is three stale ``drug_details`` VARCHAR lengths, so this
revision rebuilds just that single (empty) table and leaves everything else
untouched.

Revision ID: 79495fb8ad13
Revises: a0334fca3cf2
Create Date: 2026-08-08 00:00:00.000000

"""
from collections.abc import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import sqlite
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata

from src.core.database.base import Base
import src.models  # noqa: F401  — registers every model on Base.metadata


# revision identifiers, used by Alembic.
revision: str = '79495fb8ad13'
down_revision: Union[str, None] = 'a0334fca3cf2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# ---------------------------------------------------------------------------
# Introspection helpers
# ---------------------------------------------------------------------------

def _bind():
    return inspect(op.get_bind())


def _table_exists(name: str) -> bool:
    return name in _bind().get_table_names()


def _columns_info(table: str) -> dict[str, sa.types.TypeEngine]:
    return {c["name"]: c["type"] for c in _bind().get_columns(table)}


def _index_names(table: str) -> set[str]:
    return {i["name"] for i in _bind().get_indexes(table)}


def _check_names(table: str) -> set[str]:
    return {c["name"] for c in _bind().get_check_constraints(table)}


def _row_count(name: str) -> int:
    return op.get_bind().execute(sa.text(f'SELECT COUNT(*) FROM "{name}"')).scalar()


# ---------------------------------------------------------------------------
# Drift detection (same comparator that backs ``alembic check``)
# ---------------------------------------------------------------------------

def _compare() -> list:
    opts = {"compare_type": True, "compare_server_default": True}
    return compare_metadata(
        MigrationContext.configure(op.get_bind(), opts=opts), Base.metadata
    )


def _iter_diffs(diffs):
    for item in diffs:
        if isinstance(item, list):
            yield from _iter_diffs(item)
        else:
            yield item


def _resolve_table(obj) -> str | None:
    table = getattr(obj, "table", None)
    if table is not None:
        return table.name
    name = getattr(obj, "name", None)
    if name:
        for tname, tbl in Base.metadata.tables.items():
            for c in list(tbl.constraints):
                if getattr(c, "name", None) == name:
                    return tname
            for ix in tbl.indexes:
                if ix.name == name:
                    return tname
    return None


def _diff_table(diff) -> str | None:
    typ = diff[0]
    if typ in ("add_table", "remove_table"):
        obj = diff[1]
        return obj if isinstance(obj, str) else obj.name
    if typ in (
        "add_column", "remove_column", "modify_type", "modify_nullable",
        "modify_default", "modify_comment", "modify_name",
        "modify_autoincrement", "add_server_default", "remove_server_default",
    ):
        return diff[2]
    if typ in (
        "add_fk", "remove_fk", "add_constraint", "remove_constraint",
        "add_check", "remove_check", "add_pk", "remove_pk",
    ):
        return _resolve_table(diff[1])
    if typ in ("add_index", "remove_index"):
        return diff[1].table.name
    return None


def _analyse() -> tuple[set[str], set[str]]:
    """Return (tables missing from the DB, tables whose schema diverges)."""
    missing: set[str] = set()
    drifted: set[str] = set()
    for diff in _iter_diffs(_compare()):
        typ = diff[0]
        if typ == "add_table":
            obj = diff[1]
            missing.add(obj if isinstance(obj, str) else obj.name)
            continue
        if typ == "remove_table":
            continue  # DB-only table — left untouched
        name = _diff_table(diff)
        if name and name in Base.metadata.tables:
            drifted.add(name)
    return missing, drifted


# ---------------------------------------------------------------------------
# Model-driven table rebuild
# ---------------------------------------------------------------------------

def _create_from_model(name: str) -> None:
    """Recreate a table (and its indexes) exactly as ``create_all`` would."""
    table = Base.metadata.tables[name]
    dialect = sqlite.dialect()
    op.execute(str(sa.schema.CreateTable(table).compile(dialect=dialect)))
    for ix in table.indexes:
        op.execute(str(sa.schema.CreateIndex(ix).compile(dialect=dialect)))


def _rebuild(name: str) -> None:
    """Bring ``name`` back in line with its model, preserving rows if any."""
    model = Base.metadata.tables[name]
    db_cols = _columns_info(name)
    count = _row_count(name)

    if count == 0:
        op.drop_table(name)
        _create_from_model(name)
        return

    # Non-empty table: rebuild via create-new / copy / drop / rename.
    # Refuse if a model column that cannot be backfilled is missing.
    for col in model.columns:
        if not col.nullable and col.server_default is None and not col.primary_key and col.name not in db_cols:
            raise RuntimeError(
                f"Refusing to rebuild non-empty table '{name}': new NOT NULL column "
                f"'{col.name}' has no server default and cannot be backfilled. "
                "Migration aborted to protect existing data."
            )
    common = [c.name for c in model.columns if c.name in db_cols]
    if not common:
        raise RuntimeError(
            f"Refusing to rebuild non-empty table '{name}': no shared columns to copy. "
            "Migration aborted to protect existing data."
        )

    tmp = "_recon_" + name
    if _table_exists(tmp):
        op.drop_table(tmp)
    dialect = sqlite.dialect()
    ddl = str(sa.schema.CreateTable(model).compile(dialect=dialect))
    ddl = ddl[: ddl.index("(")].replace(name, tmp) + ddl[ddl.index("("):]
    op.execute(ddl)
    names = ", ".join(f'"{c}"' for c in common)
    op.execute(f'INSERT INTO "{tmp}" ({names}) SELECT {names} FROM "{name}"')
    op.drop_table(name)
    op.rename_table(tmp, name)
    for ix in model.indexes:
        op.execute(str(sa.schema.CreateIndex(ix).compile(dialect=dialect)))


def _assert_clean() -> None:
    remaining = [(d[0], _diff_table(d)) for d in _iter_diffs(_compare())]
    if remaining:
        raise RuntimeError(
            "Schema still differs from the SQLAlchemy models after reconciliation: "
            f"{remaining!r}"
        )


def upgrade() -> None:
    missing, drifted = _analyse()
    for name in sorted(missing):
        _create_from_model(name)
    for name in sorted(drifted):
        _rebuild(name)
    _assert_clean()


# ---------------------------------------------------------------------------
# Downgrade — best-effort reversal to the pre-reconciliation (b00000000001-era)
# shapes.  Every operation is guarded by inspection so it is safe to run
# against a schema that already matches the models.
# ---------------------------------------------------------------------------

# Indexes the models define but b00000000001 never created.
_INDEXES: list[tuple[str, str, list[str], bool, str | None]] = [
    ("clinical_notes", "idx_clinical_notes_public", ["is_public"], False, None),
    ("clinical_notes", "idx_clinical_notes_topic", ["topic_id"], False, None),
    ("clinical_notes", "idx_clinical_notes_user", ["user_id"], False, None),
    ("clinical_notes", "ix_clinical_notes_topic_id", ["topic_id"], False, None),
    ("clinical_notes", "ix_clinical_notes_user_id", ["user_id"], False, None),
    ("content_statuses", "ix_content_statuses_name", ["name"], True, None),
    ("difficulty_levels", "ix_difficulty_levels_name", ["name"], True, None),
    ("image_types", "idx_image_types_active", ["is_active"], False, None),
    ("image_types", "idx_image_types_name", ["name"], True, None),
    ("mcq_questions", "idx_mcq_questions_created_by", ["created_by"], False, None),
    ("mcq_questions", "idx_mcq_questions_difficulty", ["difficulty_id"], False, None),
    ("mcq_questions", "idx_mcq_questions_module", ["module_id"], False, None),
    ("media", "ix_media_media_type", ["media_type"], False, None),
    ("media_types", "idx_media_types_active", ["is_active"], False, None),
    ("media_types", "idx_media_types_name", ["name"], True, None),
    ("modules", "idx_modules_active", ["is_active"], False, None),
    ("modules", "idx_modules_name", ["name"], True, None),
    ("modules", "idx_modules_order", ["parent_module_id", "display_order"], False, None),
    ("modules", "idx_modules_parent", ["parent_module_id"], False, None),
    ("modules", "idx_modules_slug", ["slug"], True, None),
    ("platforms", "idx_platforms_active", ["is_active"], False, None),
    ("platforms", "idx_platforms_name", ["name"], True, None),
    ("reference_types", "idx_reference_types_active", ["is_active"], False, None),
    ("reference_types", "idx_reference_types_name", ["name"], True, None),
    ("references", "idx_references_doi", ["doi"], False, None),
    ("references", "idx_references_pmid", ["pmid"], False, None),
    ("references", "idx_references_topic", ["topic_id"], False, None),
    ("references", "idx_references_type", ["reference_type_id"], False, None),
    ("relation_types", "idx_relation_types_active", ["is_active"], False, None),
    ("relation_types", "idx_relation_types_name", ["name"], True, None),
    ("relation_types", "ix_relation_types_name", ["name"], True, None),
    ("tags", "idx_tags_active", ["is_active"], False, None),
    ("tags", "idx_tags_name", ["name"], True, None),
    ("tags", "idx_tags_slug", ["slug"], True, None),
    ("topic_revisions", "idx_revisions_created_by", ["created_by"], False, None),
    ("topic_revisions", "idx_revisions_language", ["language"], False, None),
    ("topic_revisions", "idx_revisions_topic_current", ["topic_id", "is_current"], True, "is_current = 1"),
    ("topic_revisions", "idx_revisions_version", ["topic_id", "version_number"], False, None),
    ("topic_sections", "idx_topic_sections_key", ["section_key"], False, None),
    ("topic_sections", "idx_topic_sections_topic", ["topic_id"], False, None),
    ("topic_sections", "ix_topic_sections_topic_id", ["topic_id"], False, None),
    ("topics", "ix_topics_difficulty_id", ["difficulty_id"], False, None),
    ("topics", "ix_topics_module_id", ["module_id"], False, None),
    ("topics", "ix_topics_slug", ["slug"], True, None),
    ("topics", "ix_topics_status_id", ["status_id"], False, None),
    ("user_quiz_progress", "idx_quiz_progress_topic", ["topic_id"], False, None),
    ("user_quiz_progress", "idx_quiz_progress_user", ["user_id"], False, None),
    ("user_roles", "ix_user_roles_name", ["name"], True, None),
    ("users", "ix_users_role_id", ["role_id"], False, None),
]

# Unique constraints represented as separate indexes by the original migration.
_UNIQUES: list[tuple[str, str, list[str]]] = [
    ("topic_sections", "uq_topic_section", ["topic_id", "section_key"]),
    ("user_quiz_progress", "uq_quiz_progress_user_topic", ["user_id", "topic_id"]),
]

# 1:1 detail sidecars: model column lists (without the surrogate id/timestamps).
_DETAILS: dict[str, tuple[str, list[sa.Column]]] = {
    "drug_details": ("fk_drug_details_topic", [
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("generic_name", sa.String(length=100), nullable=False),
        sa.Column("trade_names", sa.Text(), nullable=True),
        sa.Column("drug_class", sa.String(length=100), nullable=True),
        sa.Column("route", sa.String(length=20), nullable=True),
        sa.Column("pregnancy_category", sa.String(length=5), nullable=True),
        sa.Column("controlled_drug", sa.String(length=10), nullable=True),
        sa.Column("onset", sa.String(length=50), nullable=True),
        sa.Column("duration", sa.String(length=50), nullable=True),
        sa.Column("metabolism", sa.String(length=200), nullable=True),
        sa.Column("elimination", sa.String(length=200), nullable=True),
        sa.Column("half_life", sa.String(length=50), nullable=True),
    ]),
    "airway_details": ("fk_airway_details_topic", [
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("technique_name", sa.String(length=100), nullable=False),
        sa.Column("equipment", sa.Text(), nullable=True),
        sa.Column("steps", sa.Text(), nullable=False),
        sa.Column("indications", sa.Text(), nullable=True),
        sa.Column("contraindications", sa.Text(), nullable=True),
        sa.Column("complications", sa.Text(), nullable=True),
        sa.Column("tips", sa.Text(), nullable=True),
    ]),
    "ventilator_details": ("fk_ventilator_details_topic", [
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("mode_name", sa.String(length=100), nullable=False),
        sa.Column("parameters", sa.Text(), nullable=True),
        sa.Column("indications", sa.Text(), nullable=True),
        sa.Column("alarms", sa.Text(), nullable=True),
        sa.Column("weaning_criteria", sa.Text(), nullable=True),
    ]),
    "protocol_details": ("fk_protocol_details_topic", [
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("protocol_name", sa.String(length=100), nullable=False),
        sa.Column("version", sa.String(length=20), nullable=True),
        sa.Column("steps", sa.Text(), nullable=False),
        sa.Column("decision_points", sa.Text(), nullable=True),
        sa.Column("evidence_level", sa.String(length=10), nullable=True),
        sa.Column("last_reviewed", sa.Date(), nullable=True),
    ]),
    "lecture_details": ("fk_lecture_details_topic", [
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("slides_url", sa.String(length=500), nullable=True),
        sa.Column("speaker", sa.String(length=100), nullable=True),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("level", sa.String(length=50), nullable=True),
        sa.Column("transcript", sa.Text(), nullable=True),
    ]),
    "calculator_details": ("fk_calculator_details_topic", [
        sa.Column("topic_id", sa.Integer(), nullable=False),
        sa.Column("formula", sa.Text(), nullable=False),
        sa.Column("variables", sa.Text(), nullable=False),
        sa.Column("unit_output", sa.String(length=50), nullable=True),
        sa.Column("references", sa.Text(), nullable=True),
    ]),
}


def _restore_detail(table: str, fk_name: str, columns: list[sa.Column]) -> None:
    """Reverse a sidecar rebuild: back to the old topic_id-PK shape."""
    if "id" not in _columns_info(table):
        return
    tmp = table + "__old"
    op.create_table(
        tmp,
        *columns,
        sa.PrimaryKeyConstraint("topic_id"),
        sa.ForeignKeyConstraint(["topic_id"], ["topics.id"], name=fk_name),
    )
    common = [c.name for c in columns if c.name in _columns_info(table)]
    if common:
        names = ", ".join(f'"{c}"' for c in common)
        op.execute(f'INSERT INTO "{tmp}" ({names}) SELECT {names} FROM "{table}"')
    op.drop_table(table)
    op.rename_table(tmp, table)


def _drop_column(table: str, name: str) -> None:
    if name in _columns_info(table):
        op.drop_column(table, name)


def _add_column(table: str, name: str, column: sa.Column) -> None:
    if name not in _columns_info(table):
        op.add_column(table, column)


def _drop_timestamps(table: str) -> None:
    _drop_column(table, "updated_at")
    _drop_column(table, "created_at")


def downgrade() -> None:
    """Reverse the reconciliation (best-effort, guarded by inspection)."""

    # ── Drop model indexes the original migration never created ──────────
    for table, name, _cols, _unique, _where in _INDEXES:
        if name in _index_names(table):
            op.drop_index(name, table_name=table)
    for table, name, _cols in _UNIQUES:
        if name in _index_names(table):
            op.drop_index(name, table_name=table)

    # ── modules: drop check constraints ──────────────────────────────────
    present_checks = [n for n in (
        "ck_modules_slug_min_length",
        "ck_modules_name_min_length",
        "ck_modules_display_name_min_length",
    ) if n in _check_names("modules")]
    if present_checks:
        with op.batch_alter_table("modules") as batch_op:
            for name in present_checks:
                batch_op.drop_constraint(name, type_="check")

    # ── topic_revisions: restore old versioning shape ────────────────────
    cols = _columns_info("topic_revisions")
    if "created_by" in cols:
        with op.batch_alter_table("topic_revisions") as batch_op:
            for column in (
                "subtitle", "summary", "learning_objectives", "key_points",
                "language", "revision_notes", "created_by", "created_at", "updated_at",
            ):
                if column in cols:
                    batch_op.drop_column(column)
            if "description" not in cols:
                batch_op.add_column(sa.Column("description", sa.Text(), nullable=True))
            if "difficulty_id" not in cols:
                batch_op.add_column(sa.Column("difficulty_id", sa.Integer(), nullable=True))
                batch_op.create_foreign_key("fk_revisions_difficulty", "difficulty_levels", ["difficulty_id"], ["id"])
            if "changed_by" not in cols:
                batch_op.add_column(sa.Column("changed_by", sa.Integer(), nullable=False))
                batch_op.create_foreign_key("fk_revisions_editor", "users", ["changed_by"], ["id"])
            if "changed_at" not in cols:
                batch_op.add_column(sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))

    # ── user_quiz_progress: restore score/percents ───────────────────────
    for column, server_default in (("score", "0"), ("total", "0"), ("percentage", "0")):
        _add_column("user_quiz_progress", column, sa.Column(column, sa.Integer(), server_default=server_default, nullable=False))
    if "attempted_at" not in _columns_info("user_quiz_progress"):
        with op.batch_alter_table("user_quiz_progress") as batch_op:
            batch_op.add_column(sa.Column("attempted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    _drop_timestamps("user_quiz_progress")
    for column in ("attempts_count", "best_score", "last_score", "total_correct", "total_questions"):
        _drop_column("user_quiz_progress", column)

    # ── 1:1 detail sidecar tables: restore topic_id-PK shape ─────────────
    for table, (fk_name, columns) in _DETAILS.items():
        _restore_detail(table, fk_name, columns)

    # ── topic_media: placement → section ─────────────────────────────────
    _drop_column("topic_media", "placement")
    _add_column("topic_media", "section", sa.Column("section", sa.String(length=50), nullable=True))

    # ── mcq_questions / tags / relation_types / reference tables ─────────
    _drop_column("mcq_questions", "updated_at")
    for column in ("description", "is_active", "created_at", "updated_at"):
        _drop_column("tags", column)
    _add_column("relation_types", "description", sa.Column("description", sa.Text(), nullable=True))
    for table in (
        "user_roles",
        "difficulty_levels",
        "content_statuses",
        "media_types",
        "image_types",
        "platforms",
        "reference_types",
        "references",
        "relation_types",
    ):
        _drop_timestamps(table)

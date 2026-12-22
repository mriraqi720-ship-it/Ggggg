"""generic content tree — replace Airway-specific tables with content_nodes

Revision ID: l00000000001
Revises: k00000000001
Create Date: 2026-09-06
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers
revision = "l00000000001"
down_revision = "k00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # ── 1. Create new tables ────────────────────────────────────────────────

    op.create_table(
        "content_nodes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "module_id",
            sa.Integer(),
            sa.ForeignKey("modules.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_id",
            sa.Integer(),
            sa.ForeignKey("content_nodes.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "node_type",
            sa.String(length=20),
            nullable=False,
            comment="'section' | 'subsection' | 'topic'",
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("rich_text", sa.Text(), nullable=True),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "is_published",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            onupdate=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("LENGTH(title) >= 1", name="ck_content_nodes_title_min_length"),
        sa.Index("idx_content_nodes_module_parent_order", "module_id", "parent_id", "display_order"),
        sa.Index("idx_content_nodes_module_type", "module_id", "node_type", "is_active", "is_published"),
        comment="Generic module-scoped content tree",
    )

    op.create_table(
        "content_node_references",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "content_node_id",
            sa.Integer(),
            sa.ForeignKey("content_nodes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("authors", sa.String(length=500), nullable=True),
        sa.Column("journal", sa.String(length=200), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("volume", sa.String(length=20), nullable=True),
        sa.Column("pages", sa.String(length=20), nullable=True),
        sa.Column("doi", sa.String(length=100), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            onupdate=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.CheckConstraint("LENGTH(title) >= 1", name="ck_cn_refs_title_min_length"),
        sa.Index("idx_cn_refs_node_order", "content_node_id", "display_order"),
        sa.Index("idx_cn_refs_doi", "doi"),
        comment="Scientific references for content tree topics",
    )

    op.create_table(
        "content_node_media",
        sa.Column(
            "content_node_id",
            sa.Integer(),
            sa.ForeignKey("content_nodes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "media_id",
            sa.Integer(),
            sa.ForeignKey("media.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "display_order",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "is_cover",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        comment="Junction table for content_nodes and media (reuses the media table)",
    )

    # ── 2. Migrate data from airway_* tables ────────────────────────────────

    # Map airway module id (lookup from modules table).
    conn = op.get_bind()
    result = conn.execute(sa.text("SELECT id FROM modules WHERE slug = 'airway'"))
    airway_module_id = result.scalar_one()
    if airway_module_id is None:
        return

    # 2a. Migrate airway_sections → content_nodes (node_type='section', parent_id=NULL)
    result = conn.execute(sa.text(
        "INSERT INTO content_nodes (module_id, parent_id, node_type, title, is_active, "
        "is_published, display_order, created_at, updated_at) "
        "SELECT :module_id, NULL, 'section', name, is_active, 1, display_order, created_at, updated_at "
        "FROM airway_sections"
    ), {"module_id": airway_module_id})

    # Build old_section_id → new_node_id map
    old_sections = conn.execute(sa.text(
        "SELECT as2.id FROM airway_sections as2 ORDER BY as2.display_order, as2.id"
    )).fetchall()
    section_id_map: dict[int, int] = {}
    new_section_nodes = conn.execute(sa.text(
        "SELECT id FROM content_nodes WHERE module_id = :mid AND node_type = 'section' "
        "ORDER BY display_order, id"
    ), {"mid": airway_module_id}).fetchall()
    for (old_id,), (new_id,) in zip(old_sections, new_section_nodes):
        section_id_map[old_id] = new_id

    # 2b. Migrate airway_topics → content_nodes (node_type='topic')
    topics = conn.execute(sa.text(
        "SELECT at2.id, at2.section_id, at2.title, at2.rich_text, at2.is_published, "
        "at2.is_active, at2.display_order, at2.created_at, at2.updated_at "
        "FROM airway_topics at2 ORDER BY at2.display_order, at2.id"
    )).fetchall()
    topic_id_map: dict[int, int] = {}
    for t in topics:
        old_topic_id = t[0]
        old_section_id = t[1]
        new_parent_id = section_id_map.get(old_section_id)
        result = conn.execute(sa.text(
            "INSERT INTO content_nodes (module_id, parent_id, node_type, title, rich_text, "
            "is_active, is_published, display_order, created_at, updated_at) "
            "VALUES (:mid, :pid, 'topic', :title, :rich, :active, :pub, :order, :cat, :uat)"
        ), {
            "mid": airway_module_id,
            "pid": new_parent_id,
            "title": t[2],
            "rich": t[3],
            "active": t[5],
            "pub": t[4],
            "order": t[6],
            "cat": t[7],
            "uat": t[8],
        })
        inserted_id = conn.execute(sa.text("SELECT last_insert_rowid()")).scalar()
        topic_id_map[old_topic_id] = inserted_id

    # 2c. Migrate airway_references → content_node_references
    refs = conn.execute(sa.text(
        "SELECT ar.id, ar.airway_topic_id, ar.title, ar.authors, ar.journal, ar.year, "
        "ar.volume, ar.pages, ar.doi, ar.url, ar.display_order, ar.created_at, ar.updated_at "
        "FROM airway_references ar ORDER BY ar.display_order, ar.id"
    )).fetchall()
    for r in refs:
        new_topic_id = topic_id_map.get(r[1])
        if new_topic_id is None:
            continue
        conn.execute(sa.text(
            "INSERT INTO content_node_references (content_node_id, title, authors, journal, "
            "year, volume, pages, doi, url, display_order, created_at, updated_at) "
            "VALUES (:nid, :title, :authors, :journal, :year, :volume, :pages, :doi, :url, "
            ":order, :cat, :uat)"
        ), {
            "nid": new_topic_id,
            "title": r[2],
            "authors": r[3],
            "journal": r[4],
            "year": r[5],
            "volume": r[6],
            "pages": r[7],
            "doi": r[8],
            "url": r[9],
            "order": r[10],
            "cat": r[11],
            "uat": r[12],
        })

    # 2d. Migrate airway_media → content_node_media
    media_rows = conn.execute(sa.text(
        "SELECT am.airway_topic_id, am.media_id, am.display_order, am.is_cover "
        "FROM airway_media am"
    )).fetchall()
    for m in media_rows:
        new_topic_id = topic_id_map.get(m[0])
        if new_topic_id is None:
            continue
        conn.execute(sa.text(
            "INSERT INTO content_node_media (content_node_id, media_id, display_order, is_cover) "
            "VALUES (:nid, :mid, :order, :cover)"
        ), {
            "nid": new_topic_id,
            "mid": m[1],
            "order": m[2],
            "cover": m[3],
        })

    # ── 3. Drop old airway_* tables (order matters: refs → media → topics → sections) ──

    op.drop_table("airway_references")
    op.drop_table("airway_media")
    op.drop_table("airway_topics")
    op.drop_table("airway_sections")


def downgrade() -> None:
    # ── Recreate old airway_* tables ────────────────────────────────────────

    op.create_table(
        "airway_sections",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), onupdate=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("LENGTH(name) >= 1", name="ck_airway_sections_name_min_length"),
        sa.Index("idx_airway_sections_order", "display_order"),
        sa.Index("idx_airway_sections_active", "is_active"),
        comment="Admin-managed Airway sections",
    )

    op.create_table(
        "airway_topics",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("section_id", sa.Integer(), sa.ForeignKey("airway_sections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("rich_text", sa.Text(), nullable=True),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), onupdate=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("LENGTH(title) >= 1", name="ck_airway_topics_title_min_length"),
        sa.Index("idx_airway_topics_section", "section_id"),
        sa.Index("idx_airway_topics_section_order", "section_id", "display_order"),
        sa.Index("idx_airway_topics_section_status", "section_id", "is_published", "is_active"),
        comment="Admin-managed Airway topics",
    )

    op.create_table(
        "airway_media",
        sa.Column("airway_topic_id", sa.Integer(), sa.ForeignKey("airway_topics.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("media_id", sa.Integer(), sa.ForeignKey("media.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("is_cover", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        comment="Junction table for airway_topics and media",
    )

    op.create_table(
        "airway_references",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("airway_topic_id", sa.Integer(), sa.ForeignKey("airway_topics.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("authors", sa.String(length=500), nullable=True),
        sa.Column("journal", sa.String(length=200), nullable=True),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("volume", sa.String(length=20), nullable=True),
        sa.Column("pages", sa.String(length=20), nullable=True),
        sa.Column("doi", sa.String(length=100), nullable=True),
        sa.Column("url", sa.String(length=500), nullable=True),
        sa.Column("display_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), onupdate=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("LENGTH(title) >= 1", name="ck_airway_references_title_min_length"),
        sa.Index("idx_airway_refs_topic_order", "airway_topic_id", "display_order"),
        sa.Index("idx_airway_refs_doi", "doi"),
        comment="Scientific references for airway topics",
    )

    # ── Migrate data back from content_nodes → airway_* ─────────────────────

    conn = op.get_bind()
    result = conn.execute(sa.text("SELECT id FROM modules WHERE slug = 'airway'"))
    airway_module_id = result.scalar_one()
    if airway_module_id is None:
        return

    # Migrate root sections (node_type='section', parent_id IS NULL)
    section_nodes = conn.execute(sa.text(
        "SELECT id, title, is_active, display_order, created_at, updated_at "
        "FROM content_nodes WHERE module_id = :mid AND node_type = 'section' AND parent_id IS NULL "
        "ORDER BY display_order, id"
    ), {"mid": airway_module_id}).fetchall()
    section_id_map: dict[int, int] = {}
    for sn in section_nodes:
        conn.execute(sa.text(
            "INSERT INTO airway_sections (name, is_active, display_order, created_at, updated_at) "
            "VALUES (:name, :active, :order, :cat, :uat)"
        ), {"name": sn[1], "active": sn[2], "order": sn[3], "cat": sn[4], "uat": sn[5]})
        inserted_id = conn.execute(sa.text("SELECT last_insert_rowid()")).scalar()
        section_id_map[sn[0]] = inserted_id

    # Migrate topic nodes (node_type='topic')
    topic_nodes = conn.execute(sa.text(
        "SELECT id, parent_id, title, rich_text, is_published, is_active, "
        "display_order, created_at, updated_at "
        "FROM content_nodes WHERE module_id = :mid AND node_type = 'topic' "
        "ORDER BY display_order, id"
    ), {"mid": airway_module_id}).fetchall()
    topic_id_map: dict[int, int] = {}
    for tn in topic_nodes:
        new_section_id = section_id_map.get(tn[1])
        if new_section_id is None:
            continue
        conn.execute(sa.text(
            "INSERT INTO airway_topics (section_id, title, rich_text, is_published, is_active, "
            "display_order, created_at, updated_at) "
            "VALUES (:sid, :title, :rich, :pub, :active, :order, :cat, :uat)"
        ), {
            "sid": new_section_id, "title": tn[2], "rich": tn[3], "pub": tn[4],
            "active": tn[5], "order": tn[6], "cat": tn[7], "uat": tn[8],
        })
        inserted_id = conn.execute(sa.text("SELECT last_insert_rowid()")).scalar()
        topic_id_map[tn[0]] = inserted_id

    # Migrate references
    refs = conn.execute(sa.text(
        "SELECT content_node_id, title, authors, journal, year, volume, pages, doi, url, "
        "display_order, created_at, updated_at "
        "FROM content_node_references ORDER BY display_order, id"
    )).fetchall()
    for r in refs:
        old_topic_id = topic_id_map.get(r[0])
        if old_topic_id is None:
            continue
        conn.execute(sa.text(
            "INSERT INTO airway_references (airway_topic_id, title, authors, journal, year, "
            "volume, pages, doi, url, display_order, created_at, updated_at) "
            "VALUES (:tid, :title, :authors, :journal, :year, :volume, :pages, :doi, :url, "
            ":order, :cat, :uat)"
        ), {
            "tid": old_topic_id, "title": r[1], "authors": r[2], "journal": r[3],
            "year": r[4], "volume": r[5], "pages": r[6], "doi": r[7], "url": r[8],
            "order": r[9], "cat": r[10], "uat": r[11],
        })

    # Migrate media
    media_rows = conn.execute(sa.text(
        "SELECT content_node_id, media_id, display_order, is_cover FROM content_node_media"
    )).fetchall()
    for m in media_rows:
        old_topic_id = topic_id_map.get(m[0])
        if old_topic_id is None:
            continue
        conn.execute(sa.text(
            "INSERT INTO airway_media (airway_topic_id, media_id, display_order, is_cover) "
            "VALUES (:tid, :mid, :order, :cover)"
        ), {"tid": old_topic_id, "mid": m[1], "order": m[2], "cover": m[3]})

    # ── Drop new tables ─────────────────────────────────────────────────────
    op.drop_table("content_node_media")
    op.drop_table("content_node_references")
    op.drop_table("content_nodes")

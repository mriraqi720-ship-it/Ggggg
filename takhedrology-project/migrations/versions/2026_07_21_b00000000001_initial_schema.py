"""initial_schema

Revision ID: b00000000001
Revises:
Create Date: 2026-07-21 00:00:00.000000

"""
from collections.abc import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b00000000001'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create all tables from the current schema."""

    # ── Reference Tables ──────────────────────────────────────────

    op.create_table(
        'modules',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('slug', sa.String(length=50), nullable=False, comment='URL-friendly identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('description', sa.Text(), nullable=True, comment='Module explanation'),
        sa.Column('parent_module_id', sa.Integer(), nullable=True, comment='Hierarchy (NULL = root)'),
        sa.Column('icon', sa.String(length=50), nullable=True, comment='UI icon (emoji)'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last modification timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['parent_module_id'], ['modules.id'], name='fk_modules_parent'),
        sa.UniqueConstraint('slug', name='uq_modules_slug'),
        sa.UniqueConstraint('name', name='uq_modules_name'),
    )

    op.create_table(
        'user_roles',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('description', sa.Text(), nullable=True, comment='Explanation'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_user_roles_name'),
    )

    op.create_table(
        'difficulty_levels',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('description', sa.Text(), nullable=True, comment='Explanation'),
        sa.Column('icon', sa.String(length=50), nullable=True, comment='UI icon (emoji)'),
        sa.Column('color', sa.String(length=7), nullable=True, comment='UI color (#4CAF50)'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_difficulty_levels_name'),
    )

    op.create_table(
        'content_statuses',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('description', sa.Text(), nullable=True, comment='Explanation'),
        sa.Column('is_visible_to_authors', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Author visibility'),
        sa.Column('is_visible_to_reviewers', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Reviewer visibility'),
        sa.Column('is_visible_to_public', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Public visibility'),
        sa.Column('is_editable', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Edit permission'),
        sa.Column('requires_review', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Needs approval'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_content_statuses_name'),
    )

    op.create_table(
        'relation_types',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('description', sa.Text(), nullable=True, comment='Explanation'),
        sa.Column('icon', sa.String(length=50), nullable=True, comment='UI icon (emoji)'),
        sa.Column('is_bidirectional', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='A<->B symmetric'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_relation_types_name'),
    )

    op.create_table(
        'media_types',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('icon', sa.String(length=50), nullable=True, comment='UI icon (emoji)'),
        sa.Column('extensions', sa.String(length=200), nullable=True, comment='Allowed file extensions'),
        sa.Column('max_size_mb', sa.Integer(), server_default=sa.text('10'), nullable=False, comment='Upload limit'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_media_types_name'),
    )

    op.create_table(
        'image_types',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('description', sa.Text(), nullable=True, comment='Explanation'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_image_types_name'),
    )

    op.create_table(
        'platforms',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('base_url', sa.String(length=200), nullable=True, comment='Embed URL pattern'),
        sa.Column('icon', sa.String(length=50), nullable=True, comment='UI icon (emoji)'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_platforms_name'),
    )

    op.create_table(
        'reference_types',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Internal code'),
        sa.Column('display_name', sa.String(length=100), nullable=False, comment='UI label'),
        sa.Column('citation_format', sa.Text(), nullable=True, comment='Citation template'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Enable/disable'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_reference_types_name'),
    )

    op.create_table(
        'tags',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('name', sa.String(length=50), nullable=False, comment='Tag name'),
        sa.Column('slug', sa.String(length=50), nullable=False, comment='URL-friendly identifier'),
        sa.Column('color', sa.String(length=7), nullable=True, comment='UI color (#FF9800)'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name', name='uq_tags_name'),
        sa.UniqueConstraint('slug', name='uq_tags_slug'),
    )

    # ── Core Tables ───────────────────────────────────────────────

    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('telegram_id', sa.Integer(), nullable=False, comment='Telegram user ID'),
        sa.Column('username', sa.String(length=32), nullable=True, comment='Telegram @username'),
        sa.Column('first_name', sa.String(length=64), nullable=True, comment='Display name'),
        sa.Column('last_name', sa.String(length=64), nullable=True, comment='Surname'),
        sa.Column('language_code', sa.String(length=5), server_default='en', nullable=False, comment='ISO 639-1 code'),
        sa.Column('role_id', sa.Integer(), nullable=False, comment='User role'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Soft-delete flag'),
        sa.Column('joined_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Registration timestamp'),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last activity timestamp'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last modification timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['role_id'], ['user_roles.id'], name='fk_users_role'),
        sa.UniqueConstraint('telegram_id', name='uq_users_telegram_id'),
        sa.UniqueConstraint('username', name='uq_users_username'),
    )
    op.create_index('idx_users_telegram_id', 'users', ['telegram_id'], unique=True)
    op.create_index('idx_users_username', 'users', ['username'], unique=True)
    op.create_index('idx_users_role', 'users', ['role_id'])
    op.create_index('idx_users_active', 'users', ['is_active'])
    op.create_index('idx_users_language', 'users', ['language_code'])

    op.create_table(
        'topics',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('module_id', sa.Integer(), nullable=False, comment='所属模块'),
        sa.Column('slug', sa.String(length=100), nullable=False, comment='URL-friendly identifier'),
        sa.Column('title', sa.String(length=200), nullable=False, comment='Display title'),
        sa.Column('description', sa.Text(), nullable=True, comment='Short summary'),
        sa.Column('content', sa.Text(), nullable=True, comment='Rich text/Markdown'),
        sa.Column('clinical_pearls', sa.Text(), nullable=True, comment='Expert tips'),
        sa.Column('difficulty_id', sa.Integer(), nullable=True, comment='Difficulty level'),
        sa.Column('estimated_time', sa.Integer(), nullable=True, comment='Minutes to complete'),
        sa.Column('status_id', sa.Integer(), nullable=False, comment='Publishing status'),
        sa.Column('is_featured', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Homepage highlight'),
        sa.Column('view_count', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Analytics'),
        sa.Column('like_count', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Engagement'),
        sa.Column('current_revision_id', sa.Integer(), nullable=True, comment='Latest version'),
        sa.Column('submitted_for_review_at', sa.DateTime(timezone=True), nullable=True, comment='Review submission'),
        sa.Column('reviewed_by', sa.Integer(), nullable=True, comment='Reviewer'),
        sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=True, comment='Review timestamp'),
        sa.Column('review_notes', sa.Text(), nullable=True, comment='Review feedback'),
        sa.Column('published_at', sa.DateTime(timezone=True), nullable=True, comment='Publication timestamp'),
        sa.Column('archived_at', sa.DateTime(timezone=True), nullable=True, comment='Archive timestamp'),
        sa.Column('created_by', sa.Integer(), nullable=False, comment='Author'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last modification timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['module_id'], ['modules.id'], name='fk_topics_module'),
        sa.ForeignKeyConstraint(['difficulty_id'], ['difficulty_levels.id'], name='fk_topics_difficulty'),
        sa.ForeignKeyConstraint(['status_id'], ['content_statuses.id'], name='fk_topics_status'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_topics_author'),
        sa.ForeignKeyConstraint(['reviewed_by'], ['users.id'], name='fk_topics_reviewer'),
        sa.ForeignKeyConstraint(['current_revision_id'], ['topic_revisions.id'], name='fk_topics_current_revision', use_alter=True),
        sa.UniqueConstraint('slug', name='uq_topics_slug'),
    )
    op.create_index('idx_topics_module_status', 'topics', ['module_id', 'status_id'])
    op.create_index('idx_topics_slug', 'topics', ['slug'], unique=True)
    op.create_index('idx_topics_difficulty', 'topics', ['difficulty_id'])
    op.create_index('idx_topics_status', 'topics', ['status_id'])
    op.create_index('idx_topics_featured', 'topics', ['is_featured', 'status_id'])
    op.create_index('idx_topics_created_by', 'topics', ['created_by'])

    op.create_table(
        'topic_revisions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='Parent topic'),
        sa.Column('version_number', sa.Integer(), nullable=False, comment='Sequential version'),
        sa.Column('title', sa.String(length=200), nullable=False, comment='Version title'),
        sa.Column('description', sa.Text(), nullable=True, comment='Version description'),
        sa.Column('content', sa.Text(), nullable=True, comment='Version content'),
        sa.Column('clinical_pearls', sa.Text(), nullable=True, comment='Version clinical pearls'),
        sa.Column('difficulty_id', sa.Integer(), nullable=True, comment='Version difficulty'),
        sa.Column('estimated_time', sa.Integer(), nullable=True, comment='Version time estimate'),
        sa.Column('change_summary', sa.Text(), nullable=True, comment='What changed'),
        sa.Column('changed_by', sa.Integer(), nullable=False, comment='Editor'),
        sa.Column('changed_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Edit timestamp'),
        sa.Column('is_published', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Was this published?'),
        sa.Column('is_current', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Is this the current version?'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_revisions_topic'),
        sa.ForeignKeyConstraint(['difficulty_id'], ['difficulty_levels.id'], name='fk_revisions_difficulty'),
        sa.ForeignKeyConstraint(['changed_by'], ['users.id'], name='fk_revisions_editor'),
    )
    op.create_index('idx_revisions_topic', 'topic_revisions', ['topic_id'])
    op.create_index('idx_revisions_current', 'topic_revisions', ['topic_id', 'is_current'])

    op.create_table(
        'media',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('media_type', sa.String(length=20), nullable=False, comment='Type (image, video, pdf, audio)'),
        sa.Column('storage_path', sa.String(length=500), nullable=False, comment='Storage location path'),
        sa.Column('file_name', sa.String(length=255), nullable=True, comment='Stored filename on disk'),
        sa.Column('original_filename', sa.String(length=255), nullable=True, comment='Original filename as uploaded'),
        sa.Column('mime_type', sa.String(length=100), nullable=True, comment='MIME type'),
        sa.Column('file_size', sa.Integer(), nullable=True, comment='Size in bytes'),
        sa.Column('title', sa.String(length=200), nullable=False, comment='Display title'),
        sa.Column('description', sa.Text(), nullable=True, comment='Detailed description'),
        sa.Column('caption', sa.String(length=255), nullable=True, comment='Short caption text'),
        sa.Column('alt_text', sa.String(length=255), nullable=True, comment='Alternative text'),
        sa.Column('duration', sa.String(length=20), nullable=True, comment='Video/audio length'),
        sa.Column('width', sa.Integer(), nullable=True, comment='Image/video width'),
        sa.Column('height', sa.Integer(), nullable=True, comment='Image/video height'),
        sa.Column('thumbnail_path', sa.String(length=500), nullable=True, comment='Thumbnail storage path'),
        sa.Column('source', sa.String(length=100), nullable=True, comment='Origin attribution'),
        sa.Column('language', sa.String(length=5), server_default='en', nullable=False, comment='Content language code'),
        sa.Column('uploaded_by', sa.Integer(), nullable=True, comment='Uploader'),
        sa.Column('is_active', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Soft-delete flag'),
        sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True, comment='Timestamp when soft-deleted (null if active)'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last modification timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['uploaded_by'], ['users.id'], name='fk_media_uploader'),
    )
    op.create_index('idx_media_type', 'media', ['media_type'])
    op.create_index('idx_media_language', 'media', ['language'])
    op.create_index('idx_media_uploaded_by', 'media', ['uploaded_by'])
    op.create_index('idx_media_active', 'media', ['is_active'])
    op.create_index('idx_media_order', 'media', ['display_order'])
    op.create_index('idx_media_type_active', 'media', ['media_type', 'is_active'])

    # ── Module-Specific Tables ────────────────────────────────────

    op.create_table(
        'drug_details',
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='1:1 with topic'),
        sa.Column('generic_name', sa.String(length=100), nullable=False, comment='Official name'),
        sa.Column('trade_names', sa.Text(), nullable=True, comment='Comma-separated trade/brand names'),
        sa.Column('drug_class', sa.String(length=100), nullable=True, comment='Pharmacological class'),
        sa.Column('route', sa.String(length=100), nullable=True, comment='Primary route of administration'),
        sa.Column('pregnancy_category', sa.String(length=1), nullable=True, comment='FDA category'),
        sa.Column('controlled_drug', sa.String(length=20), nullable=True, comment='Controlled substance schedule (I-V)'),
        sa.Column('onset', sa.String(length=50), nullable=True, comment='Onset time'),
        sa.Column('duration', sa.String(length=50), nullable=True, comment='Duration of action'),
        sa.Column('metabolism', sa.String(length=200), nullable=True, comment='Metabolic pathway'),
        sa.Column('elimination', sa.String(length=200), nullable=True, comment='Elimination route'),
        sa.Column('half_life', sa.String(length=50), nullable=True, comment='Half-life'),
        sa.PrimaryKeyConstraint('topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_drug_details_topic'),
    )

    op.create_table(
        'airway_details',
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='1:1 with topic'),
        sa.Column('technique_name', sa.String(length=100), nullable=False, comment='Technique identifier'),
        sa.Column('equipment', sa.Text(), nullable=True, comment='Required equipment'),
        sa.Column('steps', sa.Text(), nullable=False, comment='Procedure steps'),
        sa.Column('indications', sa.Text(), nullable=True, comment='When to use'),
        sa.Column('contraindications', sa.Text(), nullable=True, comment='When to avoid'),
        sa.Column('complications', sa.Text(), nullable=True, comment='Potential issues'),
        sa.Column('tips', sa.Text(), nullable=True, comment='Clinical pearls'),
        sa.PrimaryKeyConstraint('topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_airway_details_topic'),
    )

    op.create_table(
        'ventilator_details',
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='1:1 with topic'),
        sa.Column('mode_name', sa.String(length=100), nullable=False, comment='Ventilator mode'),
        sa.Column('parameters', sa.Text(), nullable=True, comment='Settings (JSON)'),
        sa.Column('indications', sa.Text(), nullable=True, comment='When to use'),
        sa.Column('alarms', sa.Text(), nullable=True, comment='Alarm management'),
        sa.Column('weaning_criteria', sa.Text(), nullable=True, comment='Discontinuation criteria'),
        sa.PrimaryKeyConstraint('topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_ventilator_details_topic'),
    )

    op.create_table(
        'protocol_details',
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='1:1 with topic'),
        sa.Column('protocol_name', sa.String(length=100), nullable=False, comment='Protocol identifier'),
        sa.Column('version', sa.String(length=20), nullable=True, comment='Version number'),
        sa.Column('steps', sa.Text(), nullable=False, comment='Protocol steps'),
        sa.Column('decision_points', sa.Text(), nullable=True, comment='Branching logic'),
        sa.Column('evidence_level', sa.String(length=10), nullable=True, comment='Evidence grade'),
        sa.Column('last_reviewed', sa.Date(), nullable=True, comment='Last review date'),
        sa.PrimaryKeyConstraint('topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_protocol_details_topic'),
    )

    op.create_table(
        'lecture_details',
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='1:1 with topic'),
        sa.Column('slides_url', sa.String(length=500), nullable=True, comment='Presentation link'),
        sa.Column('speaker', sa.String(length=100), nullable=True, comment='Presenter name'),
        sa.Column('duration_minutes', sa.Integer(), nullable=True, comment='Length'),
        sa.Column('level', sa.String(length=50), nullable=True, comment='Year level'),
        sa.Column('transcript', sa.Text(), nullable=True, comment='Full transcript'),
        sa.PrimaryKeyConstraint('topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_lecture_details_topic'),
    )

    op.create_table(
        'calculator_details',
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='1:1 with topic'),
        sa.Column('formula', sa.Text(), nullable=False, comment='Calculation formula'),
        sa.Column('variables', sa.Text(), nullable=False, comment='Input variables (JSON)'),
        sa.Column('unit_output', sa.String(length=50), nullable=True, comment='Result unit'),
        sa.Column('references', sa.Text(), nullable=True, comment='Source citations'),
        sa.PrimaryKeyConstraint('topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_calculator_details_topic'),
    )

    # ── Content Tables ────────────────────────────────────────────

    op.create_table(
        'topic_sections',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='Associated topic'),
        sa.Column('section_key', sa.String(length=50), nullable=False, comment='Section identifier'),
        sa.Column('section_data', sa.Text(), nullable=True, comment='Section content (Markdown)'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last modification timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_topic_sections_topic'),
    )

    op.create_table(
        'clinical_notes',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='Associated topic'),
        sa.Column('user_id', sa.Integer(), nullable=False, comment='Note author'),
        sa.Column('title', sa.String(length=200), nullable=True, comment='Note title'),
        sa.Column('content', sa.Text(), nullable=False, comment='Note body'),
        sa.Column('is_public', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Share with others'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Last modification timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_clinical_notes_topic'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_clinical_notes_user'),
    )

    op.create_table(
        'mcq_questions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('module_id', sa.Integer(), nullable=False, comment='Source module'),
        sa.Column('question', sa.Text(), nullable=False, comment='Question text'),
        sa.Column('option_a', sa.String(length=200), nullable=False, comment='Choice A'),
        sa.Column('option_b', sa.String(length=200), nullable=False, comment='Choice B'),
        sa.Column('option_c', sa.String(length=200), nullable=False, comment='Choice C'),
        sa.Column('option_d', sa.String(length=200), nullable=False, comment='Choice D'),
        sa.Column('correct_answer', sa.String(length=1), nullable=False, comment='A/B/C/D'),
        sa.Column('explanation', sa.Text(), nullable=True, comment='Why correct'),
        sa.Column('difficulty_id', sa.Integer(), nullable=True, comment='Question difficulty'),
        sa.Column('created_by', sa.Integer(), nullable=False, comment='Author'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Record creation timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['module_id'], ['modules.id'], name='fk_mcq_questions_module'),
        sa.ForeignKeyConstraint(['difficulty_id'], ['difficulty_levels.id'], name='fk_mcq_questions_difficulty'),
        sa.ForeignKeyConstraint(['created_by'], ['users.id'], name='fk_mcq_questions_author'),
    )

    op.create_table(
        'references',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='Associated topic'),
        sa.Column('reference_type_id', sa.Integer(), nullable=False, comment='Citation type'),
        sa.Column('title', sa.String(length=300), nullable=False, comment='Source title'),
        sa.Column('authors', sa.String(length=500), nullable=True, comment='Author list'),
        sa.Column('journal', sa.String(length=200), nullable=True, comment='Journal name'),
        sa.Column('year', sa.Integer(), nullable=True, comment='Publication year'),
        sa.Column('volume', sa.String(length=20), nullable=True, comment='Volume number'),
        sa.Column('pages', sa.String(length=20), nullable=True, comment='Page range'),
        sa.Column('pmid', sa.String(length=20), nullable=True, comment='PubMed ID'),
        sa.Column('doi', sa.String(length=100), nullable=True, comment='DOI'),
        sa.Column('url', sa.String(length=500), nullable=True, comment='Access URL'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_references_topic'),
        sa.ForeignKeyConstraint(['reference_type_id'], ['reference_types.id'], name='fk_references_type'),
    )

    op.create_table(
        'user_quiz_progress',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False, comment='Unique identifier'),
        sa.Column('user_id', sa.Integer(), nullable=False, comment='Quiz taker'),
        sa.Column('topic_id', sa.Integer(), nullable=False, comment='Associated topic'),
        sa.Column('score', sa.Integer(), nullable=False, comment='Correct answers'),
        sa.Column('total', sa.Integer(), nullable=False, comment='Total questions'),
        sa.Column('percentage', sa.Integer(), nullable=False, comment='Score percentage'),
        sa.Column('attempted_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False, comment='Attempt timestamp'),
        sa.PrimaryKeyConstraint('id'),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name='fk_quiz_progress_user'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_quiz_progress_topic'),
    )

    # ── Junction Tables ───────────────────────────────────────────

    op.create_table(
        'topic_tags',
        sa.Column('topic_id', sa.Integer(), nullable=False),
        sa.Column('tag_id', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('topic_id', 'tag_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_topic_tags_topic'),
        sa.ForeignKeyConstraint(['tag_id'], ['tags.id'], name='fk_topic_tags_tag'),
    )

    op.create_table(
        'topic_media',
        sa.Column('topic_id', sa.Integer(), nullable=False),
        sa.Column('media_id', sa.Integer(), nullable=False),
        sa.Column('is_cover', sa.Boolean(), server_default=sa.text('0'), nullable=False, comment='Cover image flag'),
        sa.Column('section', sa.String(length=50), nullable=True, comment='content/header/sidebar'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.PrimaryKeyConstraint('topic_id', 'media_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_topic_media_topic'),
        sa.ForeignKeyConstraint(['media_id'], ['media.id'], name='fk_topic_media_media'),
    )

    op.create_table(
        'topic_mcqs',
        sa.Column('topic_id', sa.Integer(), nullable=False),
        sa.Column('question_id', sa.Integer(), nullable=False),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.PrimaryKeyConstraint('topic_id', 'question_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_topic_mcqs_topic'),
        sa.ForeignKeyConstraint(['question_id'], ['mcq_questions.id'], name='fk_topic_mcqs_question'),
    )

    op.create_table(
        'topic_prerequisites',
        sa.Column('topic_id', sa.Integer(), nullable=False),
        sa.Column('prerequisite_id', sa.Integer(), nullable=False),
        sa.Column('is_mandatory', sa.Boolean(), server_default=sa.text('1'), nullable=False, comment='Required or recommended'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.PrimaryKeyConstraint('topic_id', 'prerequisite_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_topic_prereq_topic'),
        sa.ForeignKeyConstraint(['prerequisite_id'], ['topics.id'], name='fk_topic_prereq_prereq'),
    )

    op.create_table(
        'topic_relations',
        sa.Column('topic_id', sa.Integer(), nullable=False),
        sa.Column('related_topic_id', sa.Integer(), nullable=False),
        sa.Column('relation_type_id', sa.Integer(), nullable=False, comment='Relationship type'),
        sa.Column('display_order', sa.Integer(), server_default=sa.text('0'), nullable=False, comment='Sort order'),
        sa.PrimaryKeyConstraint('topic_id', 'related_topic_id'),
        sa.ForeignKeyConstraint(['topic_id'], ['topics.id'], name='fk_topic_relations_topic'),
        sa.ForeignKeyConstraint(['related_topic_id'], ['topics.id'], name='fk_topic_relations_related'),
        sa.ForeignKeyConstraint(['relation_type_id'], ['relation_types.id'], name='fk_topic_relations_type'),
    )

    op.create_table(
        'topic_revision_media',
        sa.Column('topic_revision_id', sa.Integer(), nullable=False),
        sa.Column('media_id', sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint('topic_revision_id', 'media_id'),
        sa.ForeignKeyConstraint(['topic_revision_id'], ['topic_revisions.id'], name='fk_revision_media_revision'),
        sa.ForeignKeyConstraint(['media_id'], ['media.id'], name='fk_revision_media_media'),
    )


def downgrade() -> None:
    """Drop all tables in reverse dependency order."""
    op.drop_table('topic_revision_media')
    op.drop_table('topic_relations')
    op.drop_table('topic_prerequisites')
    op.drop_table('topic_mcqs')
    op.drop_table('topic_media')
    op.drop_table('topic_tags')
    op.drop_table('user_quiz_progress')
    op.drop_table('references')
    op.drop_table('mcq_questions')
    op.drop_table('clinical_notes')
    op.drop_table('topic_sections')
    op.drop_table('calculator_details')
    op.drop_table('lecture_details')
    op.drop_table('protocol_details')
    op.drop_table('ventilator_details')
    op.drop_table('airway_details')
    op.drop_table('drug_details')
    op.drop_index('idx_media_type_active', table_name='media')
    op.drop_index('idx_media_order', table_name='media')
    op.drop_index('idx_media_active', table_name='media')
    op.drop_index('idx_media_uploaded_by', table_name='media')
    op.drop_index('idx_media_language', table_name='media')
    op.drop_index('idx_media_type', table_name='media')
    op.drop_table('media')
    op.drop_index('idx_revisions_current', table_name='topic_revisions')
    op.drop_index('idx_revisions_topic', table_name='topic_revisions')
    op.drop_table('topic_revisions')
    op.drop_index('idx_topics_created_by', table_name='topics')
    op.drop_index('idx_topics_featured', table_name='topics')
    op.drop_index('idx_topics_status', table_name='topics')
    op.drop_index('idx_topics_difficulty', table_name='topics')
    op.drop_index('idx_topics_slug', table_name='topics')
    op.drop_index('idx_topics_module_status', table_name='topics')
    op.drop_table('topics')
    op.drop_index('idx_users_language', table_name='users')
    op.drop_index('idx_users_active', table_name='users')
    op.drop_index('idx_users_role', table_name='users')
    op.drop_index('idx_users_username', table_name='users')
    op.drop_index('idx_users_telegram_id', table_name='users')
    op.drop_table('users')
    op.drop_table('tags')
    op.drop_table('reference_types')
    op.drop_table('platforms')
    op.drop_table('image_types')
    op.drop_table('media_types')
    op.drop_table('relation_types')
    op.drop_table('content_statuses')
    op.drop_table('difficulty_levels')
    op.drop_table('user_roles')
    op.drop_table('modules')

# Takhedrology - Architecture Specification

## Document Information

| Field | Value |
|-------|-------|
| Project | Takhedrology |
| Version | 1.1.0 |
| Status | Approved |
| Last Updated | 2026-07-20 |
| Author | Architecture Team |

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Design Principles](#2-design-principles)
3. [Application Architecture](#3-application-architecture)
4. [Database Overview](#4-database-overview)
5. [Reference Tables](#5-reference-tables)
6. [Core Tables](#6-core-tables)
7. [Module-Specific Tables](#7-module-specific-tables)
8. [Content Tables](#8-content-tables)
9. [Junction Tables](#9-junction-tables)
10. [Relationships](#10-relationships)
11. [Module Section Registry](#11-module-section-registry)
12. [Search Architecture](#12-search-architecture)
13. [Content Versioning](#13-content-versioning)
14. [Publishing Workflow](#14-publishing-workflow)
15. [Media Management](#15-media-management)
16. [Scalability Considerations](#16-scalability-considerations)
17. [Future Expansion](#17-future-expansion)

---

## 1. System Overview

### 1.1 Project Description

Takhedrology is an educational platform for anesthesia and intensive care students. The platform provides comprehensive learning resources including drug information, airway management techniques, ventilator settings, clinical protocols, lectures, medical calculators, MCQ examinations, and AI-assisted learning.

### 1.2 Technical Stack

| Component | Technology |
|-----------|------------|
| Language | Python 3.12 |
| Bot Framework | python-telegram-bot v22 |
| Database | SQLite |
| ORM | SQLAlchemy 2.0 (async) |
| Database Driver | aiosqlite |
| Migrations | Alembic |
| Configuration | pydantic-settings |
| Validation | Pydantic v2 |
| Linting | ruff |
| Type Checking | mypy (strict mode) |
| Testing | pytest + pytest-asyncio |

### 1.3 Module Overview

The database seeds **15 modules** (5 root + 10 child). The `MODULE_SECTIONS` registry defines editor sections for 6 module keys (`drugs`, `airway`, `ventilator`, `protocols`, `lectures`, `calculators`).

| Module | Slug | Parent | Description | Status |
|--------|------|--------|-------------|--------|
| Anesthesia | `anesthesia` | — | Root module | Seeded, no UI |
| Intensive Care | `intensive-care` | — | Root module | Seeded, no UI |
| Lectures | `lectures` | — | Root module | Seeded, no UI |
| Exams | `exams` | — | Root module | Seeded, no UI |
| Medical Calculators | `calculators` | — | Clinical calculators for anesthesia | Seeded, no UI |
| Drugs & Pharmacology | `drugs` | anesthesia | Drug database with pharmacology data | Schema ready, no content |
| Airway Management | `airway` | anesthesia | Airway techniques and equipment | Schema ready, no content |
| Ventilators | `ventilator` | anesthesia | Mechanical ventilation modes | Schema ready, no content |
| Protocols | `protocols` | anesthesia | Clinical protocols and guidelines | Schema ready, no content |
| Monitoring | `monitoring` | anesthesia | Patient monitoring techniques | Schema ready, no content |
| First Year | `first-year` | lectures | First year lectures | Schema ready, no content |
| Second Year | `second-year` | lectures | Second year lectures | Schema ready, no content |
| Third Year | `third-year` | lectures | Third year lectures | Schema ready, no content |
| MCQ Bank | `mcq-bank` | exams | Multiple choice questions | Schema ready, no content |
| Clinical Cases | `clinical-cases` | exams | Clinical case studies | Schema ready, no content |

---

## 2. Design Principles

### 2.1 Core Principles

| Principle | Description |
|-----------|-------------|
| **Minimal Core Tables** | Core tables contain only identity fields. Variable attributes live in dedicated tables. |
| **3NF Normalization** | No repeating groups, no partial dependencies, no transitive dependencies. |
| **Reference Tables over ENUMs** | All expandable values use reference tables for zero-migration extensibility. |
| **Polymorphic Media** | Single `media` table serves all modules via `media_type` field. |
| **Hierarchical Modules** | Self-referencing `parent_module_id` supports nested module structures. |
| **Content Versioning** | All content revisions preserved for audit and rollback. |
| **Publishing Workflow** | Controlled content release with review states. |
| **Section-Driven Editing** | Editor and Viewer load sections dynamically from `module_sections.py`. No handler hardcodes sections. |

### 2.2 Normalization Strategy

| Normal Form | Implementation |
|-------------|----------------|
| **1NF** | All columns contain atomic values. No arrays or repeating groups. |
| **2NF** | All non-key columns depend on the full primary key. |
| **3NF** | No transitive dependencies. Reference data lives in dedicated tables. |

---

## 3. Application Architecture

### 3.1 Layer Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                        main.py                                   │
│  Bot initialization, handler registration, startup/shutdown      │
└──────────┬──────────────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────────────┐
│                     src/handlers/                                 │
│  Telegram interaction layer (ConversationHandler flows)          │
│  start, module, viewer, search, admin, editor, settings          │
│  All handlers → services or direct DB via repositories           │
└──────────┬──────────────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────────────┐
│                     src/services/                                 │
│  Business logic layer                                            │
│  user, admin, search, topic, topic_editor, media, reference, mcq│
│  All business rules live here                                    │
└──────────┬──────────────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────────────┐
│                   src/repositories/                               │
│  Data access layer (CRUD)                                        │
│  user, admin, search, topic, topic_section, media, reference,   │
│  mcq, drug_detail, quiz_progress                                 │
│  All DB queries live here                                        │
└──────────┬──────────────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────────────┐
│                     src/models/                                   │
│  SQLAlchemy ORM models (31 models)                                │
│  25 ORM classes + 6 junction tables                               │
│  Reference, core, module-specific, content, junction tables      │
└──────────┬──────────────────────────────────────────────────────┘
           │
┌──────────▼──────────────────────────────────────────────────────┐
│                  src/core/database/                               │
│  Async engine, session factory, BaseModel, seed data             │
│  SQLite + aiosqlite                                              │
└─────────────────────────────────────────────────────────────────┘
```

### 3.2 Supporting Packages

| Package | Description |
|---------|-------------|
| `src/config/` | Settings (pydantic-settings), module section registry |
| `src/keyboards/` | InlineKeyboardBuilder factories (6 builders) |
| `src/states/` | ConversationHandler state enums (3 enums) |
| `src/i18n/` | Translation service, JSON loader, Keys enum (221 keys) |
| `src/schemas/` | Pydantic validation schemas (user, search) |
| `src/utils/` | Logging setup, slug generation |
| `src/modules/` | Feature modules (11 scaffolded, all empty) |
| `src/middlewares/` | Empty placeholder |

### 3.3 Handler → Callback Mapping

| Handler | Entry Point | Callbacks | Pattern |
|---------|-------------|-----------|---------|
| `start` | `/start` | — | CommandHandler |
| `module` | `module:<slug>` | module_callback | `^module:` |
| `viewer` | `topic:<id>` | topic_callback, gallery_callback, videos_callback, docs_callback, open_media_callback, references_callback, mcq_quiz_callback, mcq_answer_callback, mcq_next_callback, mcq_score_callback | `^topic:`, `^viewer\.` |
| `search` | `search` | search_entry, module_selected, receive_query, result_selected | ConversationHandler |
| `admin` | `/admin` | admin_entry, dashboard_callback, content_menu_callback, add_topic_*, browse_module_*, paginated_list_callback, topic_detail_callback, topic_section_* | ConversationHandler |
| `editor` | `editor` | editor_entry, topic_selected, section_selected, receive_content, publish_topic, delete_topic, preview_entry, media_*, refs_*, mcqs_*, drug_* | ConversationHandler |
| `settings` | `settings` | settings_callback, language_callback, set_language_callback, settings_back_callback | `^settings`, `^set_lang:` |
| `main.py` | `back_to_menu` | back_to_menu_callback | `^back_to_menu$` |

---

## 4. Database Overview

### 4.1 Entity Relationship Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                         TAKHEDROLOGY DATABASE SCHEMA                         │
├─────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  REFERENCE TABLES (10)                                                       │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │   modules    │  │ user_roles   │  │   tags       │  │  difficulty  │   │
│  │  (hierarchy) │  │              │  │              │  │   _levels    │   │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘   │
│         │                 │                 │                 │             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │content_status│  │ relation_    │  │ media_types  │  │ image_types  │   │
│  │              │  │   types      │  │              │  │              │   │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘   │
│                                                                              │
│  ┌──────────────┐  ┌──────────────┐                                        │
│  │  platforms   │  │ reference_   │                                        │
│  │              │  │   types      │                                        │
│  └──────────────┘  └──────────────┘                                        │
│                                                                              │
│  CORE TABLES (4)                                                             │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │    users     │  │   topics     │  │topic_revisions│  │    media     │   │
│  └──────────────┘  └──────┬───────┘  └──────────────┘  └──────────────┘   │
│                           │                                                 │
│  MODULE-SPECIFIC TABLES (6) — 1:1 with topics                              │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐                     │
│  │drug_details  │  │airway_details│  │ventilator_   │                     │
│  └──────────────┘  └──────────────┘  │   details    │                     │
│                                      └──────────────┘                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐                     │
│  │protocol_     │  │lecture_      │  │calculator_   │                     │
│  │  details     │  │  details     │  │  details     │                     │
│  └──────────────┘  └──────────────┘  └──────────────┘                     │
│                                                                              │
│  CONTENT TABLES (5)                                                          │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐   │
│  │topic_sections│  │clinical_notes│  │mcq_questions │  │  references  │   │
│  └──────────────┘  └──────────────┘  └──────────────┘  └──────────────┘   │
│                                                                              │
│  JUNCTION TABLES (6)                                                         │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐                     │
│  │ topic_tags   │  │ topic_media  │  │ topic_mcqs   │                     │
│  └──────────────┘  └──────────────┘  └──────────────┘                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────┐                 │
│  │topic_        │  │topic_relations│  │topic_revision_   │                 │
│  │prerequisites │  │              │  │    media         │                 │
│  └──────────────┘  └──────────────┘  └──────────────────┘                 │
│                                                                              │
└─────────────────────────────────────────────────────────────────────────────┘
```

### 4.2 Table Count Summary

| Category | Count |
|----------|-------|
| Reference Tables | 10 |
| Core Tables | 4 |
| Module-Specific Tables | 6 |
| Content Tables | 5 |
| Junction Tables | 6 |
| **Total Tables** | **31** |

---

## 5. Reference Tables

Reference tables replace ENUM types to enable zero-migration extensibility.

### 5.1 modules

Stores educational module definitions with self-referencing hierarchy.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `slug` | string(50) | NOT NULL, UNIQUE | URL-friendly identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `description` | text | NULLABLE | Module explanation |
| `parent_module_id` | integer | FK → modules, NULLABLE | Hierarchy (NULL = root) |
| `icon` | string(50) | NULLABLE | UI icon (emoji) |
| `is_active` | boolean | DEFAULT true | Enable/disable |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `created_at` | datetime | NOT NULL | Record creation |
| `updated_at` | datetime | NOT NULL | Last modification |

**Seed Data:**
```
Anesthesia (root)
├── Drugs
├── Airway
├── Ventilator
├── Protocols
└── Monitoring

Intensive Care (root)

Lectures (root)
├── First Year
├── Second Year
└── Third Year

Exams (root)
├── MCQ Bank
└── Clinical Cases
```

---

### 5.2 user_roles

Stores user role classifications.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `description` | text | NULLABLE | Explanation |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- student
- admin

---

### 5.3 difficulty_levels

Stores content difficulty classifications.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `description` | text | NULLABLE | Explanation |
| `icon` | string(50) | NULLABLE | UI icon (emoji) |
| `color` | string(7) | NULLABLE | UI color (#4CAF50) |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- Beginner (🌱, #4CAF50)
- Intermediate (📚, #2196F3)
- Advanced (🎯, #F44336)

---

### 5.4 content_statuses

Stores publishing workflow states.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `description` | text | NULLABLE | Explanation |
| `is_visible_to_authors` | boolean | DEFAULT false | Author visibility |
| `is_visible_to_reviewers` | boolean | DEFAULT false | Reviewer visibility |
| `is_visible_to_public` | boolean | DEFAULT false | Public visibility |
| `is_editable` | boolean | DEFAULT true | Edit permission |
| `requires_review` | boolean | DEFAULT false | Needs approval |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- Draft (author-visible, editable)
- Under Review (reviewer-visible, not editable)
- Published (public, not editable)
- Archived (hidden, not editable)

---

### 5.5 relation_types

Stores topic relationship types.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `description` | text | NULLABLE | Explanation |
| `icon` | string(50) | NULLABLE | UI icon (emoji) |
| `is_bidirectional` | boolean | DEFAULT true | A↔B symmetric |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- Related (🔗, bidirectional)
- Similar (≈, bidirectional)
- Prerequisite (➡️, unidirectional)
- Contrasts (⚖️, bidirectional)

---

### 5.6 media_types

Stores file type classifications.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `icon` | string(50) | NULLABLE | UI icon (emoji) |
| `extensions` | string(200) | NULLABLE | Allowed file extensions |
| `max_size_mb` | integer | DEFAULT 10 | Upload limit |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- Image (.jpg, .png, .gif, .webp) — 10MB
- Video (.mp4, .webm, .mov) — 100MB
- PDF (.pdf) — 50MB
- Audio (.mp3, .wav, .ogg) — 20MB
- Animation (.gif, .json) — 10MB

---

### 5.7 image_types

Stores image classification types.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `description` | text | NULLABLE | Explanation |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- Drug Photo, Chemical Structure, Mechanism Diagram, Flowchart, Anatomy, Other

---

### 5.8 platforms

Stores media source platforms.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `base_url` | string(200) | NULLABLE | Embed URL pattern |
| `icon` | string(50) | NULLABLE | UI icon (emoji) |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- YouTube (▶️), Telegram (✈️), Self-Hosted (🖥️)

---

### 5.9 reference_types

Stores citation type classifications.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Internal code |
| `display_name` | string(100) | NOT NULL | UI label |
| `citation_format` | text | NULLABLE | Citation template |
| `display_order` | integer | DEFAULT 0 | Sort order |
| `is_active` | boolean | DEFAULT true | Enable/disable |

**Seed Data:**
- Journal Article, Textbook, Clinical Guideline, Website

---

### 5.10 tags

Content categorization tags.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `name` | string(50) | NOT NULL, UNIQUE | Tag name |
| `slug` | string(50) | NOT NULL, UNIQUE | URL-friendly identifier |
| `color` | string(7) | NULLABLE | UI color (#FF9800) |

**Seed Data:**
- Pharmacology (#FF9800), Airway Management (#2196F3), Ventilation (#4CAF50), Critical Care (#F44336), Pain Management (#9C27B0), Regional Anesthesia (#00BCD4), General Anesthesia (#795548), Monitoring (#607D8B), Emergency (#E91E63)

---

## 6. Core Tables

### 6.1 users

Stores platform user accounts.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `telegram_id` | integer | NOT NULL, UNIQUE, INDEX | Telegram user ID |
| `username` | string(32) | NULLABLE, UNIQUE, INDEX | Telegram @username |
| `first_name` | string(64) | NULLABLE | Display name |
| `last_name` | string(64) | NULLABLE | Surname |
| `language_code` | string(5) | NOT NULL, DEFAULT 'en', INDEX | ISO 639-1 code |
| `role_id` | integer | FK → user_roles, NOT NULL, INDEX | User role |
| `is_active` | boolean | NOT NULL, DEFAULT true, INDEX | Soft-delete flag |
| `joined_at` | datetime | NOT NULL | Registration timestamp |
| `last_seen_at` | datetime | NOT NULL | Last activity timestamp |
| `created_at` | datetime | NOT NULL | Record creation (inherited) |
| `updated_at` | datetime | NOT NULL | Last modification (inherited) |

**Indexes:** `idx_users_telegram_id` (unique), `idx_users_username` (unique), `idx_users_role`, `idx_users_active`, `idx_users_language`

---

### 6.2 topics

Core content unit for all educational modules.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `module_id` | integer | FK → modules, NOT NULL, INDEX |所属模块 |
| `slug` | string(100) | NOT NULL, UNIQUE, INDEX | URL-friendly identifier |
| `title` | string(200) | NOT NULL | Display title |
| `description` | text | NULLABLE | Short summary |
| `content` | text | NULLABLE | Rich text/Markdown |
| `clinical_pearls` | text | NULLABLE | Expert tips |
| `difficulty_id` | integer | FK → difficulty_levels, INDEX | Difficulty level |
| `estimated_time` | integer | NULLABLE | Minutes to complete |
| `status_id` | integer | FK → content_statuses, NOT NULL, INDEX | Publishing status |
| `is_featured` | boolean | DEFAULT false | Homepage highlight |
| `view_count` | integer | DEFAULT 0 | Analytics |
| `like_count` | integer | DEFAULT 0 | Engagement |
| `current_revision_id` | integer | FK → topic_revisions, NULLABLE | Latest version |
| `submitted_for_review_at` | datetime | NULLABLE | Review submission |
| `reviewed_by` | integer | FK → users, NULLABLE | Reviewer |
| `reviewed_at` | datetime | NULLABLE | Review timestamp |
| `review_notes` | text | NULLABLE | Review feedback |
| `published_at` | datetime | NULLABLE | Publication timestamp |
| `archived_at` | datetime | NULLABLE | Archive timestamp |
| `created_by` | integer | FK → users, NOT NULL | Author |
| `created_at` | datetime | NOT NULL | Record creation (inherited) |
| `updated_at` | datetime | NOT NULL | Last modification (inherited) |

**Indexes:** `idx_topics_module_status` (module_id, status_id), `idx_topics_slug` (unique), `idx_topics_difficulty`, `idx_topics_status`, `idx_topics_featured` (is_featured, status_id), `idx_topics_created_by`

---

### 6.3 topic_revisions

Stores all content revisions for versioning.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `topic_id` | integer | FK → topics, NOT NULL | Parent topic |
| `version_number` | integer | NOT NULL | Sequential version |
| `title` | string(200) | NOT NULL | Version title |
| `description` | text | NULLABLE | Version description |
| `content` | text | NULLABLE | Version content |
| `clinical_pearls` | text | NULLABLE | Version clinical pearls |
| `difficulty_id` | integer | FK → difficulty_levels | Version difficulty |
| `estimated_time` | integer | NULLABLE | Version time estimate |
| `change_summary` | text | NULLABLE | What changed |
| `changed_by` | integer | FK → users, NOT NULL | Editor |
| `changed_at` | datetime | NOT NULL | Edit timestamp |
| `is_published` | boolean | DEFAULT false | Was this published? |
| `is_current` | boolean | DEFAULT false | Is this the current version? |

**Indexes:** `idx_revisions_topic` (topic_id), `idx_revisions_current` (topic_id, is_current)

---

### 6.4 media

Unified media storage for all modules.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `media_type` | string(20) | NOT NULL, INDEX | Type (image, video, pdf, audio) |
| `storage_path` | string(500) | NOT NULL | Storage location path |
| `file_name` | string(255) | NULLABLE | Stored filename on disk |
| `original_filename` | string(255) | NULLABLE | Original filename as uploaded |
| `mime_type` | string(100) | NULLABLE | MIME type |
| `file_size` | integer | NULLABLE | Size in bytes |
| `title` | string(200) | NOT NULL | Display title |
| `description` | text | NULLABLE | Detailed description |
| `caption` | string(255) | NULLABLE | Short caption text |
| `alt_text` | string(255) | NULLABLE | Alternative text |
| `duration` | string(20) | NULLABLE | Video/audio length |
| `width` | integer | NULLABLE | Image/video width |
| `height` | integer | NULLABLE | Image/video height |
| `thumbnail_path` | string(500) | NULLABLE | Thumbnail storage path |
| `source` | string(100) | NULLABLE | Origin attribution |
| `language` | string(5) | NOT NULL, DEFAULT 'en', INDEX | Content language code |
| `uploaded_by` | integer | FK → users, NULLABLE, INDEX | Uploader |
| `is_active` | boolean | DEFAULT true, INDEX | Soft-delete flag |
| `deleted_at` | datetime | NULLABLE | Soft-delete timestamp |
| `display_order` | integer | DEFAULT 0, INDEX | Sort order |
| `created_at` | datetime | NOT NULL | Record creation (inherited) |
| `updated_at` | datetime | NOT NULL | Last modification (inherited) |

**Indexes:** `idx_media_type`, `idx_media_language`, `idx_media_uploaded_by`, `idx_media_active`, `idx_media_order`, `idx_media_type_active`

---

## 7. Module-Specific Tables

All module-specific tables share 1:1 relationship with `topics` via `topic_id` primary key + foreign key.

### 7.1 drug_details

Drug-specific pharmacological data.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | PK, FK → topics | 1:1 with topic |
| `generic_name` | string(100) | NOT NULL | Official name |
| `trade_names` | text | NULLABLE | Comma-separated trade/brand names |
| `drug_class` | string(100) | NULLABLE | Pharmacological class |
| `route` | string(100) | NULLABLE | Primary route of administration |
| `pregnancy_category` | string(1) | NULLABLE | FDA category |
| `controlled_drug` | string(20) | NULLABLE | Controlled substance schedule (I-V) |
| `onset` | string(50) | NULLABLE | Onset time |
| `duration` | string(50) | NULLABLE | Duration of action |
| `metabolism` | string(200) | NULLABLE | Metabolic pathway |
| `elimination` | string(200) | NULLABLE | Elimination route |
| `half_life` | string(50) | NULLABLE | Half-life |

---

### 7.2 airway_details

Airway management technique data.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | PK, FK → topics | 1:1 with topic |
| `technique_name` | string(100) | NOT NULL | Technique identifier |
| `equipment` | text | NULLABLE | Required equipment |
| `steps` | text | NOT NULL | Procedure steps |
| `indications` | text | NULLABLE | When to use |
| `contraindications` | text | NULLABLE | When to avoid |
| `complications` | text | NULLABLE | Potential issues |
| `tips` | text | NULLABLE | Clinical pearls |

---

### 7.3 ventilator_details

Ventilator mode data.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | PK, FK → topics | 1:1 with topic |
| `mode_name` | string(100) | NOT NULL | Ventilator mode |
| `parameters` | text | NULLABLE | Settings (JSON) |
| `indications` | text | NULLABLE | When to use |
| `alarms` | text | NULLABLE | Alarm management |
| `weaning_criteria` | text | NULLABLE | Discontinuation criteria |

---

### 7.4 protocol_details

Clinical protocol data.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | PK, FK → topics | 1:1 with topic |
| `protocol_name` | string(100) | NOT NULL | Protocol identifier |
| `version` | string(20) | NULLABLE | Version number |
| `steps` | text | NOT NULL | Protocol steps |
| `decision_points` | text | NULLABLE | Branching logic |
| `evidence_level` | string(10) | NULLABLE | Evidence grade |
| `last_reviewed` | date | NULLABLE | Last review date |

---

### 7.5 lecture_details

Educational lecture data.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | PK, FK → topics | 1:1 with topic |
| `slides_url` | string(500) | NULLABLE | Presentation link |
| `speaker` | string(100) | NULLABLE | Presenter name |
| `duration_minutes` | integer | NULLABLE | Length |
| `level` | string(50) | NULLABLE | Year level |
| `transcript` | text | NULLABLE | Full transcript |

---

### 7.6 calculator_details

Medical calculator data.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | PK, FK → topics | 1:1 with topic |
| `formula` | text | NOT NULL | Calculation formula |
| `variables` | text | NOT NULL | Input variables (JSON) |
| `unit_output` | string(50) | NULLABLE | Result unit |
| `references` | text | NULLABLE | Source citations |

---

## 8. Content Tables

### 8.1 topic_sections

Stores section-based content for topics. Used by both the Topic Editor and Topic Viewer. Sections are defined dynamically per module in `module_sections.py`.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `topic_id` | integer | FK → topics, NOT NULL | Associated topic |
| `section_key` | string(50) | NOT NULL | Section identifier (e.g., "general_info", "mechanism") |
| `section_data` | text | NULLABLE | Section content (Markdown) |
| `created_at` | datetime | NOT NULL | Record creation |
| `updated_at` | datetime | NOT NULL | Last modification |

**Design Decision:** Content is stored in sections rather than a single `content` field, enabling the section-driven editor/viewer pattern.

---

### 8.2 clinical_notes

User-generated clinical notes.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `topic_id` | integer | FK → topics, NOT NULL | Associated topic |
| `user_id` | integer | FK → users, NOT NULL | Note author |
| `title` | string(200) | NULLABLE | Note title |
| `content` | text | NOT NULL | Note body |
| `is_public` | boolean | DEFAULT false | Share with others |
| `created_at` | datetime | NOT NULL | Record creation |
| `updated_at` | datetime | NOT NULL | Last modification |

---

### 8.3 mcq_questions

Multiple choice question bank.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `module_id` | integer | FK → modules, NOT NULL | Source module |
| `question` | text | NOT NULL | Question text |
| `option_a` | string(200) | NOT NULL | Choice A |
| `option_b` | string(200) | NOT NULL | Choice B |
| `option_c` | string(200) | NOT NULL | Choice C |
| `option_d` | string(200) | NOT NULL | Choice D |
| `correct_answer` | char(1) | NOT NULL | A/B/C/D |
| `explanation` | text | NULLABLE | Why correct |
| `difficulty_id` | integer | FK → difficulty_levels | Question difficulty |
| `created_by` | integer | FK → users, NOT NULL | Author |
| `created_at` | datetime | NOT NULL | Record creation |

---

### 8.4 references

Scientific citations.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `topic_id` | integer | FK → topics, NOT NULL | Associated topic |
| `reference_type_id` | integer | FK → reference_types, NOT NULL | Citation type |
| `title` | string(300) | NOT NULL | Source title |
| `authors` | string(500) | NULLABLE | Author list |
| `journal` | string(200) | NULLABLE | Journal name |
| `year` | integer | NULLABLE | Publication year |
| `volume` | string(20) | NULLABLE | Volume number |
| `pages` | string(20) | NULLABLE | Page range |
| `pmid` | string(20) | NULLABLE | PubMed ID |
| `doi` | string(100) | NULLABLE | DOI |
| `url` | string(500) | NULLABLE | Access URL |

---

### 8.5 user_quiz_progress

Tracks MCQ quiz attempts and scores.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `id` | integer | PK, AUTO | Unique identifier |
| `user_id` | integer | FK → users, NOT NULL | Quiz taker |
| `topic_id` | integer | FK → topics, NOT NULL | Associated topic |
| `score` | integer | NOT NULL | Correct answers |
| `total` | integer | NOT NULL | Total questions |
| `percentage` | integer | NOT NULL | Score percentage |
| `attempted_at` | datetime | NOT NULL | Attempt timestamp |

---

## 9. Junction Tables

### 9.1 topic_tags

Many-to-many: topics ↔ tags.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | FK → topics, PK | Composite PK |
| `tag_id` | integer | FK → tags, PK | Composite PK |

---

### 9.2 topic_media

Many-to-many: topics ↔ media.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | FK → topics, PK | Composite PK |
| `media_id` | integer | FK → media, PK | Composite PK |
| `is_cover` | boolean | DEFAULT false | Cover image flag |
| `section` | string(50) | NULLABLE | content/header/sidebar |
| `display_order` | integer | DEFAULT 0 | Sort order |

---

### 9.3 topic_mcqs

Many-to-many: topics ↔ mcq_questions.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | FK → topics, PK | Composite PK |
| `question_id` | integer | FK → mcq_questions, PK | Composite PK |
| `display_order` | integer | DEFAULT 0 | Sort order |

---

### 9.4 topic_prerequisites

Many-to-many: topics ↔ topics (self-referencing).

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | FK → topics, PK | Topic requiring prerequisite |
| `prerequisite_id` | integer | FK → topics, PK | Required topic |
| `is_mandatory` | boolean | DEFAULT true | Required or recommended |
| `display_order` | integer | DEFAULT 0 | Sort order |

---

### 9.5 topic_relations

Many-to-many: topics ↔ topics (self-referencing).

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_id` | integer | FK → topics, PK | Source topic |
| `related_topic_id` | integer | FK → topics, PK | Related topic |
| `relation_type_id` | integer | FK → relation_types, NOT NULL | Relationship type |
| `display_order` | integer | DEFAULT 0 | Sort order |

---

### 9.6 topic_revision_media

Many-to-many: topic_revisions ↔ media.

| Column | Type | Constraint | Description |
|--------|------|------------|-------------|
| `topic_revision_id` | integer | FK → topic_revisions, PK | Composite PK |
| `media_id` | integer | FK → media, PK | Composite PK |

---

## 10. Relationships

### 10.1 Relationship Summary

| Parent Table | Child Table | Cardinality | Join Table | Description |
|--------------|-------------|-------------|------------|-------------|
| modules | topics | 1:N | — | Many topics per module |
| modules | modules | 1:N | — | Module hierarchy (parent → child) |
| user_roles | users | 1:N | — | Role assignment |
| users | topics | 1:N | — | Author creates topics |
| users | clinical_notes | 1:N | — | User creates notes |
| users | media | 1:N | — | User uploads media |
| users | mcq_questions | 1:N | — | User creates questions |
| topics | topic_revisions | 1:N | — | Content versioning |
| topics | topic_sections | 1:N | — | Section-based content |
| topics | tags | M:N | topic_tags | Topic categorization |
| topics | media | M:N | topic_media | Topic media |
| topics | mcq_questions | M:N | topic_mcqs | Topic questions |
| topics | topics | M:N | topic_prerequisites | Learning path |
| topics | topics | M:N | topic_relations | Related content |
| topics | clinical_notes | 1:N | — | User notes |
| topics | references | 1:N | — | Citations |
| topics | drug_details | 1:1 | — | Drug-specific data |
| topics | airway_details | 1:1 | — | Airway-specific data |
| topics | ventilator_details | 1:1 | — | Ventilator-specific data |
| topics | protocol_details | 1:1 | — | Protocol-specific data |
| topics | lecture_details | 1:1 | — | Lecture-specific data |
| topics | calculator_details | 1:1 | — | Calculator-specific data |
| topic_revisions | media | M:N | topic_revision_media | Revision media |
| difficulty_levels | topics | 1:N | — | Topic difficulty |
| content_statuses | topics | 1:N | — | Topic status |
| reference_types | references | 1:N | — | Citation type |
| relation_types | topic_relations | 1:N | — | Relation type |

---

## 11. Module Section Registry

The `src/config/module_sections.py` file defines which sections each module has. Both the Topic Editor and Topic Viewer load sections dynamically from this registry.

### 11.1 Common Sections (all modules)

| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `general_info` | editor.section.general_info | 📋 | 20 | Yes |
| `references` | editor.section.references | 📖 | 5 | No |
| `media` | editor.section.media | 🖼 | 5 | No |
| `mcqs` | editor.section.mcqs | 📝 | 5 | No |

### 11.2 Module-Specific Sections

**drugs:**
| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `mechanism` | editor.section.mechanism | ⚙ | 0 | No |
| `indications` | editor.section.indications | ✅ | 15 | Yes |
| `contraindications` | editor.section.contraindications | ⛔ | 15 | Yes |
| `dosage` | editor.section.dosage | 💊 | 15 | Yes |
| `pharmacokinetics` | editor.section.pharmacokinetics | 📈 | 10 | No |
| `side_effects` | editor.section.side_effects | ⚠ | 10 | No |
| `clinical_pearls` | editor.section.clinical_pearls | 💎 | 10 | No |

**airway:**
| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `equipment` | editor.section.equipment | 🔧 | 10 | No |
| `steps` | editor.section.steps | 📋 | 10 | No |
| `indications` | editor.section.indications | ✅ | 15 | Yes |
| `contraindications` | editor.section.contraindications | ⛔ | 15 | Yes |
| `complications` | editor.section.complications | ⚠ | 10 | No |
| `tips` | editor.section.tips | 💡 | 10 | No |

**ventilator:**
| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `parameters` | editor.section.parameters | 🎚 | 15 | No |
| `indications` | editor.section.indications | ✅ | 15 | Yes |
| `alarms` | editor.section.alarms | 🔔 | 10 | No |
| `weaning_criteria` | editor.section.weaning | 📉 | 10 | No |

**protocols:**
| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `steps` | editor.section.steps | 📋 | 15 | No |
| `decision_points` | editor.section.decisions | 🔀 | 10 | No |
| `evidence_level` | editor.section.evidence | 📊 | 5 | No |

**lectures:**
| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `transcript` | editor.section.transcript | 📄 | 15 | No |
| `key_points` | editor.section.key_points | 🔑 | 10 | No |
| `learning_objectives` | editor.section.objectives | 🎯 | 5 | No |

**calculators:**
| Key | Title Key | Icon | Weight | Required |
|-----|-----------|------|--------|----------|
| `formula` | editor.section.formula | 🔢 | 15 | No |
| `variables` | editor.section.variables | 🔤 | 10 | No |
| `output_unit` | editor.section.output | 📤 | 5 | No |

### 11.3 Completion Calculation

Completion percentage is calculated as:

```
completion = (earned_weight / total_weight) * 100
```

Where `earned_weight` is the sum of weights for all sections that have saved content, and `total_weight` is the sum of all section weights for the module.

---

## 12. Search Architecture

### 12.1 Search Strategy

| Search Type | Implementation | Purpose |
|-------------|----------------|---------|
| Exact Match | B-tree indexes | ID lookups, filtering |
| Partial Match | LIKE queries | Simple searches |
| Fuzzy Match | SequenceMatcher | Typo-tolerant search |
| Mock Fallback | Hardcoded data | Demo when DB is empty |

### 12.2 Search Query Patterns

The `SearchService` performs multi-strategy search in priority order:

1. **Exact title match** — `WHERE title = :query`
2. **Prefix match** — `WHERE title LIKE :query%`
3. **Partial match** — `WHERE title LIKE %:query%`
4. **Fuzzy match** — Python `SequenceMatcher.ratio()` on all titles

### 12.3 Mock Data Fallback

When no results are found and the database has fewer than 5 topics, the service returns 40+ hardcoded mock results for demo purposes. This should be removed once real content is seeded.

---

## 13. Content Versioning

### 13.1 Versioning Workflow

```
User edits topic
    │
    ├── 1. Create new revision (version_number + 1)
    ├── 2. Copy current content to topic_revisions
    ├── 3. Update topics table with new content
    └── 4. Mark old revision as is_current = false
```

### 13.2 Version History Access

**Get All Versions:**
```sql
SELECT r.*, u.username
FROM topic_revisions r
JOIN users u ON u.id = r.changed_by
WHERE r.topic_id = 123
ORDER BY r.version_number DESC;
```

**Rollback to Version:**
```sql
-- 1. Get target revision content
-- 2. Create new revision with old content
-- 3. Update topics table
-- 4. Mark old revision as not current
```

---

## 14. Publishing Workflow

### 14.1 Workflow States

```
                    ┌─────────────┐
                    │    draft    │
                    └──────┬──────┘
                           │ Submit for Review
                           ▼
                    ┌─────────────┐
              ┌─────│  in_review  │─────┐
              │     └──────┬──────┘     │
              │            │            │
         Reject       Approve      Request
              │            │        Changes
              ▼            ▼            │
    ┌─────────────┐ ┌─────────────┐   │
    │    draft    │ │  published  │   │
    └─────────────┘ └──────┬──────┘   │
                           │          │
                      Archive         │
                           │          │
                           ▼          │
                    ┌─────────────┐   │
                    │  archived   │   │
                    └─────────────┘   │
                                      │
                    ┌─────────────┐   │
                    │    draft    │◄──┘
                    └─────────────┘
```

### 14.2 State Transitions

| From | To | Action | Permissions |
|------|-----|--------|-------------|
| draft | in_review | Submit | Author |
| draft | archived | Archive | Admin |
| in_review | draft | Reject | Reviewer |
| in_review | published | Approve | Reviewer |
| in_review | draft | Request Changes | Reviewer |
| published | archived | Archive | Admin |
| archived | draft | Restore | Admin |

### 14.3 Visibility Rules

| State | Authors | Reviewers | Public |
|-------|---------|-----------|--------|
| draft | ✓ | ✗ | ✗ |
| in_review | ✓ | ✓ | ✗ |
| published | ✓ | ✓ | ✓ |
| archived | ✗ | ✗ | ✗ |

---

## 15. Media Management

### 15.1 Upload Flow

1. Admin selects "Media" section in Topic Editor
2. Editor shows current media list with actions (set cover, reorder, delete)
3. Admin taps "Upload" → prompted to send a file
4. File is downloaded from Telegram, stored locally in `data/uploads/`
5. Media record created in `media` table
6. Junction record created in `topic_media` table

### 15.2 Media Categorization

The `MediaService` categorizes media by type for viewer display:

| Category | Media Types | Viewer Display |
|----------|-------------|----------------|
| images | image | 🖼 Gallery |
| videos | video | 🎥 Videos |
| documents | pdf, audio, animation | 📄 Documents |

### 15.3 Cover Image

Each topic can have one cover image (set via `topic_media.is_cover`). When a cover image exists, the Topic Viewer sends it as a photo with caption, followed by the full text content if needed.

---

## 16. Scalability Considerations

### 16.1 Adding New Modules

| Step | Action | Schema Change |
|------|--------|---------------|
| 1 | INSERT into modules | No |
| 2 | Add sections to `module_sections.py` | No |
| 3 | Add i18n keys in `Keys` class + locale JSON | No |
| 4 | Create `*_details` table (optional) | New table only |
| 5 | Add content | No |

**No changes required to:** handlers, services, keyboards, existing tables.

### 16.2 Adding New Features

| Feature | Approach | Impact |
|---------|----------|--------|
| New difficulty level | INSERT into difficulty_levels | None |
| New relation type | INSERT into relation_types | None |
| New media type | INSERT into media_types | None |
| New module metadata | ALTER TABLE modules | Rare |
| New topic metadata | ALTER TABLE topics | Rare |

### 16.3 Performance Optimization

| Strategy | Implementation |
|----------|----------------|
| Reference table caching | Cache in application layer |
| Pagination | LIMIT/OFFSET for large result sets |
| Selective loading | `selectinload` / `joinedload` for relationships |
| Connection pooling | SQLAlchemy pool configuration |

---

## 17. Future Expansion

### 17.1 Planned Modules

| Module | Detail Table | Unique Fields |
|--------|--------------|---------------|
| ICU | icu_details | unit_type, equipment, protocols |
| ECG | ecg_details | rhythm, interpretation, leads |
| Pharmacology | pharmacology_details | pharmacokinetics, dynamics |
| Procedures | procedure_details | steps, equipment, complications |

### 17.2 Future Features

| Feature | Architecture Support |
|---------|---------------------|
| Multi-language content | `language` field in media, topics |
| User progress tracking | New `user_progress` table |
| Certificates | New `certificates` table |
| Live sessions | New `live_sessions` table |
| Discussion forums | New `discussions` table |
| AI tutoring | Integration with existing modules |

### 17.3 Migration Strategy

| Change Type | Strategy |
|-------------|----------|
| New reference table | CREATE TABLE + seed data |
| New column | ALTER TABLE ADD COLUMN |
| New module type | INSERT into modules |
| Schema refactor | Alembic migration with downgrade |

---

## Appendix A: Complete Table List

| # | Table | Category |
|---|-------|----------|
| 1 | modules | Reference |
| 2 | user_roles | Reference |
| 3 | difficulty_levels | Reference |
| 4 | content_statuses | Reference |
| 5 | relation_types | Reference |
| 6 | media_types | Reference |
| 7 | image_types | Reference |
| 8 | platforms | Reference |
| 9 | reference_types | Reference |
| 10 | tags | Reference |
| 11 | users | Core |
| 12 | topics | Core |
| 13 | topic_revisions | Core |
| 14 | media | Core |
| 15 | drug_details | Module-Specific |
| 16 | airway_details | Module-Specific |
| 17 | ventilator_details | Module-Specific |
| 18 | protocol_details | Module-Specific |
| 19 | lecture_details | Module-Specific |
| 20 | calculator_details | Module-Specific |
| 21 | topic_sections | Content |
| 22 | clinical_notes | Content |
| 23 | mcq_questions | Content |
| 24 | references | Content |
| 25 | user_quiz_progress | Content |
| 26 | topic_tags | Junction |
| 27 | topic_media | Junction |
| 28 | topic_mcqs | Junction |
| 29 | topic_prerequisites | Junction |
| 30 | topic_relations | Junction |
| 31 | topic_revision_media | Junction |

---

## Appendix B: Index List

60 indexes across 22 tables (verified against model definitions in `src/models/`).

| # | Table | Index | Columns | Unique | Notes |
|---|-------|-------|---------|--------|-------|
| 1 | modules | idx_modules_slug | slug | Yes | |
| 2 | modules | idx_modules_name | name | Yes | |
| 3 | modules | idx_modules_parent | parent_module_id | No | |
| 4 | modules | idx_modules_order | parent_module_id, display_order | No | |
| 5 | modules | idx_modules_active | is_active | No | |
| 6 | tags | idx_tags_name | name | Yes | |
| 7 | tags | idx_tags_slug | slug | Yes | |
| 8 | tags | idx_tags_active | is_active | No | |
| 9 | reference_types | idx_reference_types_name | name | Yes | |
| 10 | reference_types | idx_reference_types_active | is_active | No | |
| 11 | relation_types | idx_relation_types_name | name | Yes | |
| 12 | relation_types | idx_relation_types_active | is_active | No | |
| 13 | media_types | idx_media_types_name | name | Yes | |
| 14 | media_types | idx_media_types_active | is_active | No | |
| 15 | image_types | idx_image_types_name | name | Yes | |
| 16 | image_types | idx_image_types_active | is_active | No | |
| 17 | platforms | idx_platforms_name | name | Yes | |
| 18 | platforms | idx_platforms_active | is_active | No | |
| 19 | users | idx_users_telegram_id | telegram_id | Yes | |
| 20 | users | idx_users_username | username | Yes | |
| 21 | users | idx_users_role | role_id | No | |
| 22 | users | idx_users_active | is_active | No | |
| 23 | users | idx_users_language | language_code | No | |
| 24 | topics | idx_topics_module_status | module_id, status_id | No | |
| 25 | topics | idx_topics_slug | slug | Yes | |
| 26 | topics | idx_topics_difficulty | difficulty_id | No | |
| 27 | topics | idx_topics_status | status_id | No | |
| 28 | topics | idx_topics_featured | is_featured, status_id | No | |
| 29 | topics | idx_topics_created_by | created_by | No | |
| 30 | topic_revisions | idx_revisions_topic_current | topic_id, is_current | Yes | Partial: WHERE is_current = 1 |
| 31 | topic_revisions | idx_revisions_topic | topic_id | No | |
| 32 | topic_revisions | idx_revisions_version | topic_id, version_number | No | |
| 33 | topic_revisions | idx_revisions_created_by | created_by | No | |
| 34 | topic_revisions | idx_revisions_language | language | No | |
| 35 | media | idx_media_type | media_type | No | |
| 36 | media | idx_media_language | language | No | |
| 37 | media | idx_media_uploaded_by | uploaded_by | No | |
| 38 | media | idx_media_active | is_active | No | |
| 39 | media | idx_media_order | display_order | No | |
| 40 | media | idx_media_type_active | media_type, is_active | No | |
| 41 | drug_details | idx_drug_details_topic | topic_id | Yes | |
| 42 | airway_details | idx_airway_details_topic | topic_id | Yes | |
| 43 | ventilator_details | idx_ventilator_details_topic | topic_id | Yes | |
| 44 | protocol_details | idx_protocol_details_topic | topic_id | Yes | |
| 45 | lecture_details | idx_lecture_details_topic | topic_id | Yes | |
| 46 | calculator_details | idx_calculator_details_topic | topic_id | Yes | |
| 47 | topic_sections | idx_topic_sections_topic | topic_id | No | |
| 48 | topic_sections | idx_topic_sections_key | section_key | No | |
| 49 | clinical_notes | idx_clinical_notes_topic | topic_id | No | |
| 50 | clinical_notes | idx_clinical_notes_user | user_id | No | |
| 51 | clinical_notes | idx_clinical_notes_public | is_public | No | |
| 52 | mcq_questions | idx_mcq_questions_module | module_id | No | |
| 53 | mcq_questions | idx_mcq_questions_difficulty | difficulty_id | No | |
| 54 | mcq_questions | idx_mcq_questions_created_by | created_by | No | |
| 55 | references | idx_references_topic | topic_id | No | |
| 56 | references | idx_references_type | reference_type_id | No | |
| 57 | references | idx_references_pmid | pmid | No | |
| 58 | references | idx_references_doi | doi | No | |
| 59 | user_quiz_progress | idx_quiz_progress_user | user_id | No | |
| 60 | user_quiz_progress | idx_quiz_progress_topic | topic_id | No | |

---

**End of Architecture Specification**

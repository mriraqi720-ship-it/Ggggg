# Drugs Module - Database Architecture (3NF)

## Design Principles

1. **Minimal Core Table** - `drugs` contains only identity fields
2. **3NF Compliance** - No repeating groups, no partial dependencies, no transitive dependencies
3. **Future-Proof** - Adding new attributes requires only new tables, never altering existing structure
4. **Scalability** - All relationships use proper junction tables with composite PKs

---

## Entity Relationship Diagram

```
                            ┌─────────────────┐
                            │  drug_classes    │
                            │─────────────────│
                            │ PK: id          │◄──────────────────┐
                            │    name         │                   │
                            │    description  │                   │
                            │    parent_id FK─┼──┐ (self-ref)    │
                            └─────────────────┘  │                │
                                                 └────────────────┘
                                                         │
                                                         │ 1:N
                                                         ▼
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│ drug_trade_names│    │     drugs       │    │drug_pharmacology│
│─────────────────│    │─────────────────│    │─────────────────│
│ PK: id          │◄───│ PK: id          │───►│ PK: id          │
│ FK: drug_id     │1:N │ FK: drug_class_id│1:1│ FK: drug_id     │
│    trade_name   │    │    generic_name  │   │    onset         │
│    manufacturer │    │    pregnancy_cat  │   │    duration      │
│    country      │    │    created_at    │   │    metabolism    │
│    is_primary   │    │    updated_at    │   │    elimination   │
└─────────────────┘    └────────┬─────────┘   │    half_life     │
                                │             └─────────────────┘
        ┌───────────────────────┼───────────────────────┐
        │ 1:N                  │ 1:N                  │ 1:N
        ▼                       ▼                       ▼
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│   drug_doses    │    │drug_mechanisms  │    │  drug_images    │
│─────────────────│    │─────────────────│    │─────────────────│
│ PK: id          │    │ PK: id          │    │ PK: id          │
│ FK: drug_id     │    │ FK: drug_id     │    │ FK: drug_id     │
│    route        │    │    description  │    │    url          │
│    population   │    │    receptor     │    │    caption      │
│    dose_amount  │    │    binding_type │    │    file_size    │
│    frequency    │    └─────────────────┘    │    order        │
│    max_dose     │                            └─────────────────┘
│    notes        │
└─────────────────┘

        ┌───────────────────────┬───────────────────────┐
        │ M:N                   │ M:N                   │ M:N
        ▼                       ▼                       ▼
┌─────────────────┐    ┌─────────────────┐    ┌─────────────────┐
│drug_indications │    │drug_contra      │    │drug_side_effects│
│ (junction)      │    │indications      │    │ (junction)      │
│─────────────────│    │ (junction)      │    │─────────────────│
│ FK: drug_id  PK │    │─────────────────│    │ FK: drug_id  PK │
│ FK: indication  │    │ FK: drug_id  PK │    │ FK: side_effect │
└────────┬────────┘    │ FK: contra_id   │    │    incidence    │
         │             └────────┬────────┘    │    notes        │
         │ 1:N                  │ 1:N         └────────┬────────┘
         ▼                       ▼                      │ 1:N
┌─────────────────┐    ┌─────────────────┐             ▼
│  indications    │    │contraindications│    ┌─────────────────┐
│─────────────────│    │─────────────────│    │  side_effects   │
│ PK: id          │    │ PK: id          │    │─────────────────│
│    name         │    │    name         │    │ PK: id          │
│    description  │    │    description  │    │    name         │
│    icd_code     │    │    severity     │    │    description  │
└─────────────────┘    └─────────────────┘    │    severity     │
                                              │    body_system  │
┌─────────────────┐    ┌─────────────────┐    └─────────────────┘
│drug_interactions│    │ drug_references │
│─────────────────│    │─────────────────│
│ PK: id          │    │ PK: id          │
│ FK: drug_id (A) │    │ FK: drug_id     │
│ FK: drug_id (B) │    │    ref_type     │
│    severity     │    │    title        │
│    description  │    │    authors      │
│    management   │    │    journal      │
└─────────────────┘    │    year, pmid   │
                       │    url          │
┌─────────────────┐    └─────────────────┘
│  drug_videos    │
│─────────────────│    ┌─────────────────┐
│ PK: id          │    │drug_mcq_questions│
│ FK: drug_id     │    │─────────────────│
│    url          │    │ FK: drug_id  PK │
│    caption      │    │ FK: question_id │
│    duration     │    └─────────────────┘
│    thumbnail    │
│    order        │
└─────────────────┘
```

---

## Table Definitions

### 1. `drugs` - Core Identity

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK, AUTO | Internal identifier |
| `generic_name` | string(100) | NOT NULL, UNIQUE | Official name |
| `drug_class_id` | integer | FK → drug_classes, NOT NULL | Primary classification |
| `pregnancy_category` | enum(1) | NOT NULL | FDA A/B/C/D/X |
| `created_at` | datetime | NOT NULL, DEFAULT NOW | Audit |
| `updated_at` | datetime | NOT NULL, DEFAULT NOW | Audit |

**Why minimal?** Core identity only. Follows 3NF: no transitive dependencies, no multi-valued attributes.

---

### 2. `drug_classes` - Classification Hierarchy

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `name` | string(100) | NOT NULL, UNIQUE | "Volatile Anesthetics" |
| `description` | text | NULLABLE | Explanation |
| `parent_id` | integer | FK → drug_classes, NULLABLE | Hierarchy |

**Why hierarchical?** Tree structure: `Anesthetics → Volatile → Halogenated`

---

### 3. `drug_trade_names` - Brand Names (1:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, NOT NULL | |
| `trade_name` | string(100) | NOT NULL | Brand name |
| `manufacturer` | string(100) | NULLABLE | Pharma company |
| `country` | string(50) | NULLABLE | Market |
| `is_primary` | boolean | DEFAULT false | Main brand |

**Why 1:N?** One drug → many brands. `is_primary` flags preferred name.

---

### 4. `drug_doses` - Dosage Regimens (1:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, NOT NULL | |
| `route` | enum | NOT NULL | IV, IM, oral |
| `population` | enum | NOT NULL | adult, pediatric |
| `dose_amount` | string(50) | NOT NULL | "2-4 mg/kg" |
| `dose_unit` | string(20) | NULLABLE | mg, mcg/kg/min |
| `frequency` | string(50) | NULLABLE | q4h, PRN |
| `max_daily_dose` | string(50) | NULLABLE | Safety limit |
| `notes` | text | NULLABLE | Warnings |

**Why 1:N?** Same drug → different routes → different doses. Separate table avoids nulls.

---

### 5. `drug_mechanisms` - Mechanism of Action (1:1)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, UNIQUE, NOT NULL | |
| `description` | text | NOT NULL | Full mechanism |
| `receptor_target` | string(100) | NULLABLE | Primary receptor |
| `binding_type` | string(50) | NULLABLE | agonist/antagonist |

**Why 1:1?** One mechanism per drug. UNIQUE constraint enforces.

---

### 6. `indications` - Medical Conditions

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `name` | string(100) | NOT NULL, UNIQUE | Condition name |
| `description` | text | NULLABLE | |
| `icd_code` | string(10) | NULLABLE | ICD-10 code |

---

### 7. `drug_indications` - Junction Table (M:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `drug_id` | integer | FK → drugs, PK | Composite PK |
| `indication_id` | integer | FK → indications, PK | Composite PK |

**Why junction?** M:N: Drug treats many conditions, condition treated by many drugs.

---

### 8. `contraindications` - Warning Conditions

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `name` | string(100) | NOT NULL, UNIQUE | |
| `description` | text | NULLABLE | |
| `severity` | enum | NOT NULL | absolute/relative |

---

### 9. `drug_contraindications` - Junction Table (M:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `drug_id` | integer | FK → drugs, PK | |
| `contraindication_id` | integer | FK → contraindications, PK | |

---

### 10. `side_effects` - Adverse Reactions

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `name` | string(100) | NOT NULL, UNIQUE | |
| `description` | text | NULLABLE | |
| `severity` | enum | NOT NULL | common/rare/serious |
| `body_system` | string(50) | NULLABLE | cardiovascular, CNS |

---

### 11. `drug_side_effects` - Junction Table (M:N + Attributes)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `drug_id` | integer | FK → drugs, PK | |
| `side_effect_id` | integer | FK → side_effects, PK | |
| `incidence` | string(30) | NULLABLE | "10-20%" |
| `notes` | text | NULLABLE | Management |

**Why junction with attributes?** Incidence varies per drug-effect pair. Not just M:N.

---

### 12. `drug_interactions` - Drug-Drug Interactions (M:N Self-Ref)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, NOT NULL | Drug A |
| `interacting_drug_id` | integer | FK → drugs, NOT NULL | Drug B |
| `severity` | enum | NOT NULL | mild/severe/contraindicated |
| `description` | text | NULLABLE | Clinical effect |
| `management` | text | NULLABLE | How to handle |

**Why self-referential?** A interacts with B. Separate from drug table to avoid circular references.

---

### 13. `drug_pharmacology` - ADME Data (1:1)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, UNIQUE, NOT NULL | |
| `onset` | string(50) | NULLABLE | "30 seconds" |
| `duration` | string(50) | NULLABLE | "5-10 minutes" |
| `metabolism` | string(200) | NULLABLE | "Hepatic CYP3A4" |
| `elimination` | string(200) | NULLABLE | "Renal 90%" |
| `half_life` | string(50) | NULLABLE | "2-4 hours" |
| `protein_binding` | string(50) | NULLABLE | "98%" |
| `volume_distribution` | string(50) | NULLABLE | "2.1 L/kg" |

**Why 1:1?** One pharmacokinetic profile per drug. UNIQUE enforces.

---

### 14. `drug_references` - Scientific Sources (1:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, NOT NULL | |
| `ref_type` | enum | NOT NULL | journal/textbook/guideline |
| `title` | string(300) | NOT NULL | |
| `authors` | string(500) | NULLABLE | |
| `journal` | string(200) | NULLABLE | |
| `year` | integer | NULLABLE | |
| `volume` | string(20) | NULLABLE | |
| `pages` | string(20) | NULLABLE | |
| `pmid` | string(20) | NULLABLE | PubMed ID |
| `doi` | string(100) | NULLABLE | DOI |
| `url` | string(500) | NULLABLE | |

**Why 1:N?** Multiple references per drug. Full citation data for academic use.

---

### 15. `drug_images` - Visual Content (1:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, NOT NULL | |
| `url` | string(500) | NOT NULL | File path |
| `caption` | string(200) | NULLABLE | Alt text |
| `file_size` | integer | NULLABLE | Bytes |
| `order` | integer | DEFAULT 0 | Display sequence |

---

### 16. `drug_videos` - Video Content (1:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `id` | integer | PK | |
| `drug_id` | integer | FK → drugs, NOT NULL | |
| `url` | string(500) | NOT NULL | |
| `caption` | string(200) | NULLABLE | |
| `duration` | string(20) | NULLABLE | "5:30" |
| `thumbnail_url` | string(500) | NULLABLE | Preview image |
| `order` | integer | DEFAULT 0 | |

---

### 17. `drug_mcq_questions` - Junction Table (M:N)

| Column | Type | Constraint | Purpose |
|--------|------|------------|---------|
| `drug_id` | integer | FK → drugs, PK | |
| `question_id` | integer | FK → questions, PK | |

**Why junction?** Questions reusable. Enables "Exam on Propofol" or "Exam on Volatile Agents".

---

## Relationship Summary

| Relationship | Type | Join Table | Why |
|--------------|------|------------|-----|
| drug → drug_class | N:1 | - | One primary class per drug |
| drug_class → drug_class | 1:N | - | Hierarchy (parent-child) |
| drug → trade_names | 1:N | - | Many brands per drug |
| drug → doses | 1:N | - | Many regimens per drug |
| drug → mechanisms | 1:1 | - | One mechanism description |
| drug → pharmacology | 1:1 | - | One ADME profile |
| drug → indications | M:N | drug_indications | Many conditions per drug |
| drug → contraindications | M:N | drug_contraindications | Many warnings per drug |
| drug → side_effects | M:N | drug_side_effects | With incidence attributes |
| drug ↔ drug | M:N | drug_interactions | Self-referential interactions |
| drug → references | 1:N | - | Many citations |
| drug → images | 1:N | - | Many images |
| drug → videos | 1:N | - | Many videos |
| drug → questions | M:N | drug_mcq_questions | Reusable question bank |

---

## Normalization Verification

| Form | Check | Status |
|------|-------|--------|
| **1NF** | Atomic values, no arrays | ✓ |
| **2NF** | No partial dependencies | ✓ |
| **3NF** | No transitive dependencies | ✓ |

---

## Scalability Features

| Feature | How Achieved |
|---------|--------------|
| New drug attribute | Add new table with FK to drugs |
| New severity level | Extend enum, no schema change |
| New media type | Add new table (drug_audio, etc.) |
| New reference type | Extend ref_type enum |
| New dose population | Extend population enum |

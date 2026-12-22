"""Module-specific section registry for the Topic Editor.

Each module defines its own editable sections here.
The editor loads sections dynamically based on the topic's module.

Each section carries its own weight and required flag.
Completion and publish rules are derived entirely from this registry.

To add a new module:
  1. Add the module to the database (modules table)
  2. Add its section definition below in MODULE_SECTIONS
  3. Add localization keys in Keys class + locale JSON files

No changes required in handlers, services, or keyboards.
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict


class SectionDef(TypedDict):
    """Definition of a single editable section in the Topic Editor."""

    key: str
    title_key: str
    icon: str
    weight: int
    required: bool
    validation: NotRequired[dict[str, Any]]


# ── Common sections — shared by ALL modules ──────────────────────

COMMON_SECTIONS: list[SectionDef] = [
    {"key": "general_info", "title_key": "editor.section.general_info", "icon": "📋", "weight": 20, "required": True},
    {"key": "references", "title_key": "editor.section.references", "icon": "📖", "weight": 5, "required": False},
    {"key": "media", "title_key": "editor.section.media", "icon": "🖼", "weight": 5, "required": False},
    {"key": "mcqs", "title_key": "editor.section.mcqs", "icon": "📝", "weight": 5, "required": False},
]

# ── Module-specific sections — keyed by module slug ─────────────
# Add new modules here. Editor, keyboards, and services remain untouched.
# Each section declares its own weight and required flag.

MODULE_SECTIONS: dict[str, list[SectionDef]] = {
    "drugs": [
        {"key": "mechanism", "title_key": "editor.section.mechanism", "icon": "⚙", "weight": 0, "required": False},
        {"key": "indications", "title_key": "editor.section.indications", "icon": "✅", "weight": 15, "required": True},
        {"key": "contraindications", "title_key": "editor.section.contraindications", "icon": "⛔", "weight": 15, "required": True},
        {"key": "dosage", "title_key": "editor.section.dosage", "icon": "💊", "weight": 15, "required": True},
        {"key": "pharmacokinetics", "title_key": "editor.section.pharmacokinetics", "icon": "📈", "weight": 10, "required": False},
        {"key": "side_effects", "title_key": "editor.section.side_effects", "icon": "⚠", "weight": 10, "required": False},
        {"key": "clinical_pearls", "title_key": "editor.section.clinical_pearls", "icon": "💎", "weight": 10, "required": False},
    ],
    "airway": [
        {"key": "equipment", "title_key": "editor.section.equipment", "icon": "🔧", "weight": 10, "required": False},
        {"key": "steps", "title_key": "editor.section.steps", "icon": "📋", "weight": 10, "required": False},
        {"key": "indications", "title_key": "editor.section.indications", "icon": "✅", "weight": 15, "required": True},
        {"key": "contraindications", "title_key": "editor.section.contraindications", "icon": "⛔", "weight": 15, "required": True},
        {"key": "complications", "title_key": "editor.section.complications", "icon": "⚠", "weight": 10, "required": False},
        {"key": "tips", "title_key": "editor.section.tips", "icon": "💡", "weight": 10, "required": False},
    ],
    "ventilator": [
        {"key": "parameters", "title_key": "editor.section.parameters", "icon": "🎚", "weight": 15, "required": False},
        {"key": "indications", "title_key": "editor.section.indications", "icon": "✅", "weight": 15, "required": True},
        {"key": "alarms", "title_key": "editor.section.alarms", "icon": "🔔", "weight": 10, "required": False},
        {"key": "weaning_criteria", "title_key": "editor.section.weaning", "icon": "📉", "weight": 10, "required": False},
    ],
    "protocols": [
        {"key": "steps", "title_key": "editor.section.steps", "icon": "📋", "weight": 15, "required": False},
        {"key": "decision_points", "title_key": "editor.section.decisions", "icon": "🔀", "weight": 10, "required": False},
        {"key": "evidence_level", "title_key": "editor.section.evidence", "icon": "📊", "weight": 5, "required": False},
    ],
    "lectures": [
        {"key": "transcript", "title_key": "editor.section.transcript", "icon": "📄", "weight": 15, "required": False},
        {"key": "key_points", "title_key": "editor.section.key_points", "icon": "🔑", "weight": 10, "required": False},
        {"key": "learning_objectives", "title_key": "editor.section.objectives", "icon": "🎯", "weight": 5, "required": False},
    ],
    "calculators": [
        {"key": "formula", "title_key": "editor.section.formula", "icon": "🔢", "weight": 15, "required": False},
        {"key": "variables", "title_key": "editor.section.variables", "icon": "🔤", "weight": 10, "required": False},
        {"key": "output_unit", "title_key": "editor.section.output", "icon": "📤", "weight": 5, "required": False},
    ],
}


# ── Gallery cover policy ────────────────────────────────────────────
#
# Determines whether the Gallery area exposes "cover" controls for a
# module's topic images, and how many covers a topic may have.
#   - "multi":   cover supported; multiple covers allowed (Drugs, Calculators)
#   - "single":  cover supported; a single cover per topic (default)
#   - "none":    cover unsupported; images are plain gallery images only (Airway)
GALLERY_COVER_POLICY: dict[str, str] = {
    "drugs": "multi",
    "calculators": "multi",
    "airway": "none",
}


def get_gallery_cover_policy(module_slug: str) -> str:
    """Return the gallery cover policy for a module slug."""
    return GALLERY_COVER_POLICY.get(module_slug, "single")


def get_sections_for_module(module_slug: str) -> list[SectionDef]:
    """Build the full section list for a given module.

    Returns: common_sections + module_specific_sections
    """
    specific = MODULE_SECTIONS.get(module_slug, [])
    return [*COMMON_SECTIONS, *specific]


def get_section_title(section_key: str, module_slug: str, lang: str) -> str:
    """Look up the translated title for any section key."""
    from src.i18n import t

    for s in get_sections_for_module(module_slug):
        if s["key"] == section_key:
            return t(s["title_key"], lang=lang)
    return section_key


def get_section_icon(section_key: str, module_slug: str) -> str:
    """Look up the icon for any section key."""
    for s in get_sections_for_module(module_slug):
        if s["key"] == section_key:
            return s["icon"]
    return "📄"


def calculate_completion(saved_keys: set[str], module_slug: str) -> int:
    """Calculate weighted completion percentage for a topic.

    Returns 0-100. Weights are read directly from each SectionDef.
    Only sections defined for the given module are considered.
    """
    sections = get_sections_for_module(module_slug)
    total_weight = 0
    earned_weight = 0

    for section in sections:
        weight = section["weight"]
        total_weight += weight
        if section["key"] in saved_keys:
            earned_weight += weight

    if total_weight == 0:
        return 0
    return round(earned_weight / total_weight * 100)


def build_progress_bar(percentage: int, width: int = 10) -> str:
    """Build a visual progress bar using Unicode block characters.

    Example: build_progress_bar(35) -> "███░░░░░░░"
    """
    filled = round(percentage / 100 * width)
    empty = width - filled
    return "█" * filled + "░" * empty


def all_required_sections_complete(saved_keys: set[str], module_slug: str) -> bool:
    """Check if all required sections for a module are completed.

    Required flags are read directly from each SectionDef.
    A section is only required if it exists in the module's section list
    AND has required=True.
    """
    sections = get_sections_for_module(module_slug)
    required_keys = {s["key"] for s in sections if s["required"]}
    return required_keys <= saved_keys

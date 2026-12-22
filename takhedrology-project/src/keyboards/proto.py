"""Keyboards for the prototype medical-card viewer (drugs module, Propofol only)."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t

# Ordered section keys — nav pairing follows the approved overview grid.
# general_info (Drug Information) is part of the main content rendered on the
# overview itself, so it is not a dedicated navigation section. Onset/duration
# and interactions have no dedicated DB sections yet and stay hidden.
_PROTO_SECTION_ORDER: list[str] = [
    "general_info",
    "dosage",
    "side_effects",
    "contraindications",
    "mechanism",
    "pharmacokinetics",
    "clinical_pearls",
    "indications",
]

_PROTO_NAV_SECTIONS: list[str] = [s for s in _PROTO_SECTION_ORDER if s != "general_info"]

_PROTO_SECTION_LABELS: dict[str, str] = {
    "general_info": Keys.PROTO_SECTION_GENERAL,
    "dosage": Keys.PROTO_SECTION_DOSAGE,
    "mechanism": Keys.PROTO_SECTION_MECHANISM,
    "side_effects": Keys.PROTO_SECTION_SIDE_EFFECTS,
    "indications": Keys.PROTO_SECTION_INDICATIONS,
    "contraindications": Keys.PROTO_SECTION_CONTRAINDICATIONS,
    "pharmacokinetics": Keys.PROTO_SECTION_KINETICS,
    "clinical_pearls": Keys.PROTO_SECTION_PEARLS,
}


def get_proto_section_label(section_key: str, lang: str | None = None) -> str:
    """Plain, emoji-free label for a prototype section (used for nav buttons).

    Navigation option names must NOT use brackets; brackets are reserved for the
    section content header rendered when a section is opened.
    """
    key = _PROTO_SECTION_LABELS.get(section_key)
    return t(key, lang=lang) if key else section_key


def get_proto_section_title(section_key: str, lang: str | None = None) -> str:
    """Bracketed, emoji-free title for an opened section (content header).

    Keeps the overview keyboard and the section content header in sync using the
    approved "[التعليق]" heading format.
    """
    return f"[{get_proto_section_label(section_key, lang)}]"


def get_proto_nav_sections(populated_sections: list[str]) -> list[str]:
    """Ordered navigation sections that are populated (excluding the summary)."""
    return [s for s in _PROTO_NAV_SECTIONS if s in populated_sections]


def get_proto_overview_keyboard(
    topic_id: int,
    module_slug: str,
    populated_sections: list[str],
    ref_count: int = 0,
    mcq_count: int = 0,
    share_url: str = "",
    lang: str | None = None,
    is_admin: bool = False,
) -> InlineKeyboardMarkup:
    """Build the medical-card overview keyboard.

    Only populated navigation sections are shown, two buttons per row.
    References / MCQs / favorites are grouped on a single row after the section
    grid; share and back form the footer row.

    Admins additionally get direct-edit controls for the Drug Details sidecar
    (drugs module only) and for the inline General Information section, so the
    reading view can edit them without routing through the admin panel.
    """
    rows: list[list[InlineKeyboardButton]] = []

    if is_admin:
        if module_slug == "drugs":
            rows.append([
                InlineKeyboardButton(
                    t(Keys.PROTO_EDIT_DRUG_DETAILS, lang=lang),
                    callback_data=f"proto.edit:{topic_id}:drug_detail",
                )
            ])
        if "general_info" in populated_sections:
            rows.append([
                InlineKeyboardButton(
                    t(Keys.PROTO_EDIT_GENERAL, lang=lang),
                    callback_data=f"proto.edit:{topic_id}:general_info",
                )
            ])

    grid = [
        InlineKeyboardButton(
            get_proto_section_label(key, lang),
            callback_data=f"proto.sec:{topic_id}:{key}",
        )
        for key in get_proto_nav_sections(populated_sections)
    ]
    rows.extend([grid[i:i + 2] for i in range(0, len(grid), 2)])

    secondary: list[InlineKeyboardButton] = []
    if ref_count > 0:
        secondary.append(InlineKeyboardButton(
            t(Keys.PROTO_REFERENCES, lang=lang),
            callback_data=f"viewer.refs:{topic_id}",
        ))
    if mcq_count > 0:
        secondary.append(InlineKeyboardButton(
            t(Keys.PROTO_MCQS, lang=lang),
            callback_data=f"viewer.mcq:{topic_id}",
        ))
    secondary.append(InlineKeyboardButton(
        t(Keys.PROTO_FAVORITES, lang=lang),
        callback_data="module:bookmarks",
    ))
    if secondary:
        rows.append(secondary)

    footer: list[InlineKeyboardButton] = []
    if share_url:
        footer.append(InlineKeyboardButton(t(Keys.PROTO_SHARE, lang=lang), url=share_url))
    footer.append(InlineKeyboardButton(
        t(Keys.PROTO_BACK, lang=lang),
        callback_data=f"module:{module_slug}",
    ))
    rows.append(footer)

    return InlineKeyboardMarkup(rows)


def get_proto_section_keyboard(
    topic_id: int,
    lang: str | None = None,
    is_admin: bool = False,
    section_key: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the back-to-overview keyboard for a prototype section view.

    When *is_admin* is True and *section_key* is provided, an "Edit" button
    is added so the admin can jump directly to the section editor.
    """
    rows: list[list[InlineKeyboardButton]] = []

    if is_admin and section_key:
        rows.append([
            InlineKeyboardButton(
                t(Keys.PROTO_EDIT, lang=lang),
                callback_data=f"proto.edit:{topic_id}:{section_key}",
            )
        ])

    rows.append([
        InlineKeyboardButton(
            t(Keys.PROTO_BACK, lang=lang),
            callback_data=f"proto.view:{topic_id}",
        )
    ])

    return InlineKeyboardMarkup(rows)

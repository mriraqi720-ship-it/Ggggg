"""Keyboards for the Topic Editor.

Fully data-driven: all section buttons are generated from module_sections.py.
The editor never hardcodes any module-specific section.
"""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.config.module_sections import SectionDef, build_progress_bar
from src.i18n import Keys, t
from src.models.topic import Topic


def get_topic_list_keyboard(
    topics: list[Topic],
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    keyboard: list[list[InlineKeyboardButton]] = []
    for topic in topics[:20]:
        keyboard.append([
            InlineKeyboardButton(
                f"📝 {topic.title}",
                callback_data=f"editor:{topic.id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.area:content")
    ])
    return InlineKeyboardMarkup(keyboard)


def build_editor_header(
    topic: Topic,
    completion: int,
    lang: str | None = None,
) -> str:
    """Build the topic header text displayed at the top of the editor.

    Shows: title, module, status, completion bar, last updated.
    """
    module_name = topic.module.display_name if topic.module else "—"
    status_label = topic.status.display_name if topic.status else "—"
    updated_str = topic.updated_at.strftime("%Y-%m-%d") if topic.updated_at else "—"
    progress_bar = build_progress_bar(completion)

    return "\n".join([
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
        f"**{topic.title}**",
        f"",
        t(Keys.EDITOR_HEADER_MODULE, lang=lang, value=module_name),
        t(Keys.EDITOR_HEADER_STATUS, lang=lang, value=status_label),
        t(Keys.EDITOR_HEADER_COMPLETION, lang=lang, bar=progress_bar, pct=completion),
        t(Keys.EDITOR_HEADER_UPDATED, lang=lang, value=updated_str),
        f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
    ])


def get_editor_section_menu_keyboard(
    topic_id: int,
    sections: list[SectionDef],
    saved_keys: set[str],
    completion: int,
    lang: str | None = None,
    published: bool = False,
) -> InlineKeyboardMarkup:
    """Build the full editor section menu with header and action buttons.

    Layout:
      Section buttons (with ✅/⬜)
      ── divider ──
      💾 Save Draft | 🚀 Publish  (if draft)
      💾 Save Changes | 📤 Unpublish  (if published)
      🗑 Delete Topic
      📄 Preview
      ⬅ Back | 🏠 Admin Home
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    # Section buttons
    for section in sections:
        icon = "✅" if section["key"] in saved_keys else "⬜"
        label = f"{icon} {t(section['title_key'], lang=lang)}"
        keyboard.append([
            InlineKeyboardButton(
                label,
                callback_data=f"editor.sec:{topic_id}:{section['key']}",
            )
        ])

    # Action row 1: Save + Publish/Unpublish (varies by status)
    if published:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.EDITOR_SAVE_DRAFT, lang=lang),
                callback_data=f"editor.save:{topic_id}",
            ),
            InlineKeyboardButton(
                t(Keys.EDITOR_UNPUBLISH, lang=lang),
                callback_data=f"editor.unpub:{topic_id}",
            ),
        ])
    else:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.EDITOR_SAVE_DRAFT, lang=lang),
                callback_data=f"editor.save:{topic_id}",
            ),
            InlineKeyboardButton(
                t(Keys.EDITOR_PUBLISH, lang=lang),
                callback_data=f"editor.pub:{topic_id}",
            ),
        ])

    # Action row 2: Delete Topic
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.EDITOR_DELETE, lang=lang),
            callback_data=f"editor.del:{topic_id}",
        ),
    ])

    # Action row 3: Preview
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.EDITOR_PREVIEW, lang=lang),
            callback_data=f"editor.preview:{topic_id}",
        ),
    ])

    # Action row 4: Back | Admin Home
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data="editor.list",
        ),
        InlineKeyboardButton(
            t(Keys.ADMIN_HOME, lang=lang),
            callback_data="admin",
        ),
    ])

    return InlineKeyboardMarkup(keyboard)


def get_media_list_keyboard(
    topic_id: int,
    media_links: list[dict],
    lang: str | None = None,
    section_names: dict[int, str] | None = None,
) -> InlineKeyboardMarkup:
    """Build the media list keyboard for a topic.

    Each media item gets a row with reorder, cover, delete, preview buttons.
    If section_names is provided, each image also gets a section assignment row.
    Bottom rows: Upload Media, Back.
    """
    keyboard: list[list[InlineKeyboardButton]] = []
    section_names = section_names or {}

    for i, item in enumerate(media_links):
        media = item["media"]
        is_cover = item["is_cover"]

        icon = {
            "image": "🖼",
            "video": "🎬",
            "pdf": "📄",
            "audio": "🔊",
        }.get(media.media_type, "📎")

        cover_badge = "⭐" if is_cover else ""
        name = (media.original_filename or media.file_name or media.title)[:20]

        # Row 1: item label
        keyboard.append([
            InlineKeyboardButton(
                f"{icon} {i + 1}. {name}{cover_badge}",
                callback_data=f"editor.med.preview:{topic_id}:{media.id}",
            )
        ])

        # Row 2: cover + delete only (SWAP reorder is a single button below)
        row: list[InlineKeyboardButton] = []
        if media.is_image:
            cover_label = "⭐" if is_cover else "☐ Cover"
            row.append(InlineKeyboardButton(
                cover_label,
                callback_data=f"editor.med.cover:{topic_id}:{media.id}",
            ))
        row.append(InlineKeyboardButton(
            "🗑",
            callback_data=f"editor.med.del:{topic_id}:{media.id}",
        ))
        keyboard.append(row)

        # Row 3: section assignment (images only)
        if media.is_image:
            sec_name = section_names.get(media.id)
            label = f"Section: {sec_name}" if sec_name else "Section: none"
            keyboard.append([
                InlineKeyboardButton(
                    label,
                    callback_data=f"editor.med.sec:{topic_id}:{media.id}",
                )
            ])

    # Reorder (SWAP) button
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.EDITOR_MEDIA_REORDER, lang=lang),
            callback_data=f"editor.med.reorder:{topic_id}",
        ),
        InlineKeyboardButton(
            t(Keys.EDITOR_MEDIA_UPLOAD, lang=lang),
            callback_data=f"editor.med.upload:{topic_id}",
        ),
    ])

    # Back to section menu
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"editor:{topic_id}",
        ),
    ])

    return InlineKeyboardMarkup(keyboard)


def get_media_delete_confirm_keyboard(
    topic_id: int,
    media_id: int,
    filename: str = "",
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the media delete confirmation keyboard with two modes.

    Mode 1: Remove from topic only (junction table delete, media stays in library)
    Mode 2: Delete permanently (soft-delete media record entirely)
    """
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.EDITOR_MEDIA_REMOVE_TOPIC, lang=lang),
                callback_data=f"editor.med.remove:{topic_id}:{media_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.EDITOR_MEDIA_DELETE_PERMANENT, lang=lang),
                callback_data=f"editor.med.purge:{topic_id}:{media_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_CANCEL, lang=lang),
                callback_data=f"editor.med.list:{topic_id}",
            ),
        ],
    ])


def get_media_preview_keyboard(
    topic_id: int,
    media_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the keyboard for media preview — back to media list."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"editor.med.list:{topic_id}",
            )
        ],
    ])


def get_preview_keyboard(
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the keyboard for the preview mode — single back button."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.EDITOR_PREVIEW_BACK, lang=lang),
                callback_data=f"editor:{topic_id}",
            )
        ],
    ])


def get_delete_confirm_keyboard(
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the delete confirmation keyboard."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.EDITOR_DELETE_CONFIRM_YES, lang=lang),
                callback_data=f"editor.del_ok:{topic_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_CANCEL, lang=lang),
                callback_data=f"editor:{topic_id}",
            ),
        ],
    ])


# ═══════════════════════════════════════════════════════════════════
# REFERENCES KEYBOARD
# ═══════════════════════════════════════════════════════════════════

def get_refs_list_keyboard(
    topic_id: int,
    references: list,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build keyboard for references list."""
    keyboard: list[list[InlineKeyboardButton]] = []

    for i, ref in enumerate(references, 1):
        title_short = ref.title[:40] + ("..." if len(ref.title) > 40 else "")
        keyboard.append([
            InlineKeyboardButton(
                f"📖 [{i}] {title_short}",
                callback_data=f"editor.ref.del:{topic_id}:{ref.id}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            t(Keys.EDITOR_REFS_ADD, lang=lang),
            callback_data=f"editor.ref.add:{topic_id}",
        )
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"editor:{topic_id}",
        )
    ])
    return InlineKeyboardMarkup(keyboard)


# ═══════════════════════════════════════════════════════════════════
# MCQ KEYBOARD
# ═══════════════════════════════════════════════════════════════════

def get_mcqs_list_keyboard(
    topic_id: int,
    mcqs: list,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build keyboard for MCQs list.

    Each question opens the MCQ detail view; delete is a separate explicit action.
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    for i, mcq in enumerate(mcqs, 1):
        q_short = mcq.question[:40] + ("..." if len(mcq.question) > 40 else "")
        keyboard.append([
            InlineKeyboardButton(
                f"📝 Q{i}. {q_short}",
                callback_data=f"editor.mcq.view:{topic_id}:{mcq.id}",
            ),
            InlineKeyboardButton(
                "🗑",
                callback_data=f"editor.mcq.del:{topic_id}:{mcq.id}",
            ),
        ])

    keyboard.append([
        InlineKeyboardButton(
            t(Keys.EDITOR_MCQS_ADD, lang=lang),
            callback_data=f"editor.mcq.add:{topic_id}",
        )
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"editor:{topic_id}",
        )
    ])
    return InlineKeyboardMarkup(keyboard)


def get_mcq_detail_keyboard(
    topic_id: int,
    mcq_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build keyboard for the MCQ detail view."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.EDITOR_MCQS_DELETE, lang=lang),
                callback_data=f"editor.mcq.del:{topic_id}:{mcq_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"editor.mcq.list:{topic_id}",
            ),
        ],
    ])


def get_mcq_confirm_keyboard(
    topic_id: int,
    mcq_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the MCQ delete confirmation keyboard."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.EDITOR_DELETE_CONFIRM_YES, lang=lang),
                callback_data=f"editor.mcq.del_ok:{topic_id}:{mcq_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_CANCEL, lang=lang),
                callback_data=f"editor.mcq.list:{topic_id}",
            ),
        ],
    ])


# ═══════════════════════════════════════════════════════════════════
# DRUG DETAIL KEYBOARD
# ═══════════════════════════════════════════════════════════════════

def get_drug_detail_keyboard(
    topic_id: int,
    has_detail: bool,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build keyboard for drug detail view."""
    keyboard: list[list[InlineKeyboardButton]] = []

    keyboard.append([
        InlineKeyboardButton(
            "✏ Edit Drug Details",
            callback_data=f"editor.drug.edit:{topic_id}",
        )
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"editor:{topic_id}",
        )
    ])
    return InlineKeyboardMarkup(keyboard)


def get_section_assignment_keyboard(
    topic_id: int,
    media_id: int,
    sections: list[dict],
    current_section_id: int | None,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build keyboard for assigning an image to a section.

    Shows the drug's existing sections as buttons plus a "No section" option.
    sections: list of dicts with keys 'id' (topic_section.id) and 'title' (display name).
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    for sec in sections:
        sec_id = sec["id"]
        label = sec["title"]
        marker = " *" if sec_id == current_section_id else ""
        keyboard.append([
            InlineKeyboardButton(
                f"{label}{marker}",
                callback_data=f"editor.med.sec_set:{topic_id}:{media_id}:{sec_id}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            "No section" if current_section_id is None else "- No section -",
            callback_data=f"editor.med.sec_set:{topic_id}:{media_id}:none",
        )
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"editor.med.list:{topic_id}",
        )
    ])
    return InlineKeyboardMarkup(keyboard)

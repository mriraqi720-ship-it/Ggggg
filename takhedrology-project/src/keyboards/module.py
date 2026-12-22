"""Keyboards for module topic listing and topic detail views."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t


def get_module_topics_keyboard(
    topics: list[dict],
    module_slug: str,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Create a keyboard listing topics for a module.

    Args:
        topics: List of dicts with keys: id, title, subtitle (optional).
        module_slug: Module slug for back navigation.
        lang: Language code.

    Returns:
        InlineKeyboardMarkup with topic buttons + back to menu.
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    for topic in topics:
        title = topic["title"]
        subtitle = topic.get("subtitle", "")
        label = f"📖 {title}"
        if subtitle:
            label += f" — {subtitle}"
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"topic:{topic['id']}")
        ])

    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")
    ])

    return InlineKeyboardMarkup(keyboard)


def get_topic_viewer_keyboard(
    topic_id: int,
    module_slug: str,
    media_counts: dict[str, int] | None = None,
    ref_count: int = 0,
    mcq_count: int = 0,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Create a keyboard for the read-only Topic Viewer.

    Navigation: media category buttons, references, quiz, bookmark, back to module, back to menu.

    Args:
        topic_id: Topic ID for callbacks.
        module_slug: Module slug for back navigation.
        media_counts: Dict with keys "images", "videos", "documents" and counts.
        ref_count: Number of references.
        mcq_count: Number of MCQs.
        lang: Language code.
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    # Media category buttons (only if media exists)
    if media_counts:
        images = media_counts.get("images", 0)
        videos = media_counts.get("videos", 0)
        documents = media_counts.get("documents", 0)

        if images > 0:
            keyboard.append([
                InlineKeyboardButton(
                    t(Keys.VIEWER_GALLERY, lang=lang, count=images),
                    callback_data=f"viewer.gallery:{topic_id}",
                )
            ])
        if videos > 0:
            keyboard.append([
                InlineKeyboardButton(
                    t(Keys.VIEWER_VIDEOS, lang=lang, count=videos),
                    callback_data=f"viewer.videos:{topic_id}",
                )
            ])
        if documents > 0:
            keyboard.append([
                InlineKeyboardButton(
                    t(Keys.VIEWER_DOCUMENTS, lang=lang, count=documents),
                    callback_data=f"viewer.docs:{topic_id}",
                )
            ])

    # References button
    if ref_count > 0:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.VIEWER_REFERENCES_COUNT, lang=lang, count=ref_count),
                callback_data=f"viewer.refs:{topic_id}",
            )
        ])

    # MCQ quiz button
    if mcq_count > 0:
        keyboard.append([
            InlineKeyboardButton(
                f"📝 Quiz ({mcq_count})",
                callback_data=f"viewer.mcq:{topic_id}",
            )
        ])

    # Navigation
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.TOPIC_BOOKMARK, lang=lang),
            callback_data=f"bookmark:{topic_id}",
        ),
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"module:{module_slug}",
        ),
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.VIEWER_BACK_HOME, lang=lang),
            callback_data="back_to_menu",
        ),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_viewer_media_keyboard(
    topic_id: int,
    media_links: list[dict],
    category: str,
    module_slug: str,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Create a keyboard listing media items in a category for the viewer.

    Args:
        topic_id: Topic ID.
        media_links: List of media link dicts for this category.
        category: Category name (gallery, videos, docs).
        module_slug: Module slug for back navigation.
        lang: Language code.
    """
    keyboard: list[list[InlineKeyboardButton]] = []

    for item in media_links:
        media = item["media"]
        name = (media.original_filename or media.file_name or media.title)[:35]
        size = media.file_size_display

        icon = {
            "image": "🖼", "video": "🎬", "pdf": "📄", "audio": "🔊",
        }.get(media.media_type, "📎")

        keyboard.append([
            InlineKeyboardButton(
                f"{icon} {name} ({size})",
                callback_data=f"viewer.open:{topic_id}:{media.id}",
            )
        ])

    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"topic:{topic_id}",
        ),
    ])

    return InlineKeyboardMarkup(keyboard)


def get_placeholder_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Create a back-to-menu keyboard for placeholder pages."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")]
    ])

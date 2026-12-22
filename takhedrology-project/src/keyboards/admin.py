"""Keyboards for Admin Panel navigation."""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t
from src.models.module import Module
from src.services.admin_service import DashboardStats, PaginatedTopics


# ── Main menu ──────────────────────────────────────────────────────────


def get_admin_main_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Build the top-level admin menu (six primary areas).

    Args:
        lang: ISO 639-1 language code for button labels.
    """
    keyboard = [
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_BTN_CONTENT_AREA, lang=lang),
                callback_data="admin.area:content",
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_BTN_CALCULATORS_AREA, lang=lang),
                callback_data="admin.area:calculators",
            )
        ],
        [InlineKeyboardButton(t(Keys.ADMIN_BTN_TESTS, lang=lang), callback_data="admin.area:tests")],
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_BTN_GALLERY, lang=lang), callback_data="admin.area:gallery"
            )
        ],
        [InlineKeyboardButton(t(Keys.ADMIN_BTN_USERS, lang=lang), callback_data="admin.area:users")],
        [
            InlineKeyboardButton(t(Keys.ADMIN_BTN_SEARCH, lang=lang), callback_data="admin.area:search")
        ],
        [
            InlineKeyboardButton(t(Keys.ADMIN_BTN_HOME, lang=lang), callback_data="back_to_menu"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


# ── Dashboard ──────────────────────────────────────────────────────────


def get_admin_dashboard_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_DASHBOARD_BTN_REFRESH, lang=lang),
                callback_data="admin.dash",
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_DASHBOARD_BTN_CONTENT, lang=lang),
                callback_data="admin.area:content",
            )
        ],
        [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ]
    return InlineKeyboardMarkup(keyboard)


def format_dashboard_text(stats: DashboardStats, lang: str | None = None) -> str:
    """Build the dashboard message text from stats."""
    stats_lines = "\n".join([
        t(Keys.ADMIN_DASHBOARD_MODULES, lang=lang, count=stats.modules),
        t(Keys.ADMIN_DASHBOARD_TOPICS, lang=lang, count=stats.topics),
        t(Keys.ADMIN_DASHBOARD_PUBLISHED, lang=lang, count=stats.published),
        t(Keys.ADMIN_DASHBOARD_DRAFT, lang=lang, count=stats.draft),
        t(Keys.ADMIN_DASHBOARD_MEDIA, lang=lang, count=stats.media),
        t(Keys.ADMIN_DASHBOARD_MCQS, lang=lang, count=stats.mcqs),
        t(Keys.ADMIN_DASHBOARD_REFERENCES, lang=lang, count=stats.references),
        t(Keys.ADMIN_DASHBOARD_USERS, lang=lang, count=stats.users),
    ])
    return t(Keys.ADMIN_DASHBOARD_TITLE, lang=lang, stats=stats_lines)


def format_recent_activity(
    topics: list,
    lang: str | None = None,
) -> str:
    """Build the recent activity section text."""
    if not topics:
        return t(Keys.ADMIN_DASHBOARD_NO_ACTIVITY, lang=lang)

    lines: list[str] = []
    for topic in topics:
        module_name = topic.module.display_name if topic.module else "—"
        date_str = topic.updated_at.strftime("%Y-%m-%d") if topic.updated_at else "—"
        lines.append(
            t(Keys.ADMIN_DASHBOARD_RECENT_ITEM, lang=lang, title=topic.title, module=module_name, date=date_str)
        )
    return "\n".join(lines)


# ── Content Management submenu ─────────────────────────────────────────


def get_admin_content_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    keyboard = [
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_ADD, lang=lang), callback_data="admin.content.add")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_EDIT, lang=lang), callback_data="editor.list")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_SEARCH, lang=lang), callback_data="admin.content.search")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_BROWSE_MODULE, lang=lang), callback_data="admin.content.browse")],
        [InlineKeyboardButton(t(Keys.ADMIN_IMPORT_BTN, lang=lang), callback_data="admin.import")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_DRAFT_TOPICS, lang=lang), callback_data="admin.list:0:draft:0")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_PUBLISHED_TOPICS, lang=lang), callback_data="admin.list:0:published:0")],
        [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ]
    return InlineKeyboardMarkup(keyboard)


# ── Module selector (for browse / add) ────────────────────────────────


def get_module_selector_keyboard(
    modules: list[Module],
    back_callback: str = "admin.back",
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    keyboard: list[list[InlineKeyboardButton]] = []
    for module in modules:
        icon = module.icon or "📖"
        keyboard.append([
            InlineKeyboardButton(
                f"{icon} {module.display_name}",
                callback_data=f"admin.mod:{module.id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data=back_callback)
    ])
    return InlineKeyboardMarkup(keyboard)


# ── Paginated topic list ──────────────────────────────────────────────


def get_topic_list_keyboard(
    paginated: PaginatedTopics,
    filter_type: str,
    filter_ref: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build a paginated topic list with rich info rows."""
    keyboard: list[list[InlineKeyboardButton]] = []

    for topic in paginated.topics:
        module_name = topic.module.display_name if topic.module else "—"
        status_label = _get_status_label(topic, lang)
        date_str = topic.updated_at.strftime("%Y-%m-%d") if topic.updated_at else "—"

        label = t(Keys.ADMIN_TOPIC_LIST_ITEM, lang=lang, title=topic.title, module=module_name, status=status_label, date=date_str)
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"admin.topic:{topic.id}")
        ])

    # Pagination row
    pagination_row = _build_pagination_row(
        paginated, filter_type, filter_ref, lang
    )
    if pagination_row:
        keyboard.append(pagination_row)

    # Navigation row
    keyboard.append([
        InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin"),
        InlineKeyboardButton(t(Keys.ADMIN_BACK_CONTENT, lang=lang), callback_data="admin.back"),
    ])

    return InlineKeyboardMarkup(keyboard)


def _get_status_label(topic: object, lang: str | None = None) -> str:
    """Get a short status label for a topic."""
    if hasattr(topic, "published_at") and topic.published_at is not None:
        return "✅"
    if hasattr(topic, "archived_at") and topic.archived_at is not None:
        return "🗄"
    return "📝"


def _build_pagination_row(
    paginated: PaginatedTopics,
    filter_type: str,
    filter_ref: int,
    lang: str | None = None,
) -> list[InlineKeyboardButton] | None:
    """Build pagination buttons. Returns None if only one page."""
    if paginated.total <= paginated.limit:
        return None

    row: list[InlineKeyboardButton] = []

    if paginated.has_prev:
        prev_offset = max(0, paginated.offset - paginated.limit)
        row.append(
            InlineKeyboardButton(
                t(Keys.ADMIN_PAGINATION_PREV, lang=lang),
                callback_data=f"admin.list:{prev_offset}:{filter_type}:{filter_ref}",
            )
        )

    # Page info (non-clickable spacer)
    info = t(
        Keys.ADMIN_PAGINATION_INFO,
        lang=lang,
        start=paginated.page_start,
        end=paginated.page_end,
        total=paginated.total,
    )
    row.append(InlineKeyboardButton(info, callback_data="noop"))

    if paginated.has_next:
        next_offset = paginated.offset + paginated.limit
        row.append(
            InlineKeyboardButton(
                t(Keys.ADMIN_PAGINATION_NEXT, lang=lang),
                callback_data=f"admin.list:{next_offset}:{filter_type}:{filter_ref}",
            )
        )

    return row


# ── Topic detail ──────────────────────────────────────────────────────


def get_topic_detail_keyboard(
    topic_id: int,
    filter_type: str,
    filter_ref: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Keyboard for the topic detail view."""
    keyboard = [
        [InlineKeyboardButton(t(Keys.ADMIN_TOPIC_DETAIL_BTN_EDIT, lang=lang), callback_data="editor.list")],
        [
            InlineKeyboardButton(t(Keys.ADMIN_TOPIC_DETAIL_BTN_BACK, lang=lang), callback_data="admin.back"),
            InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


# ── New Admin Panel area keyboards ────────────────────────────────────


def get_admin_content_sections_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """CONTENT area — list the project content sections (data-driven where possible)."""
    keyboard = [
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_DRUGS, lang=lang), callback_data="admin.section:drugs")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_AIRWAY, lang=lang), callback_data="admin.section:airway")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_EQUIPMENT, lang=lang), callback_data="admin.section:equipment")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_PROTOCOLS, lang=lang), callback_data="admin.section:protocols")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_LECTURES, lang=lang), callback_data="admin.section:lectures")],
        [InlineKeyboardButton(t(Keys.ADMIN_CONTENT_MCQS, lang=lang), callback_data="admin.section:mcqs")],
        [
            InlineKeyboardButton(t(Keys.ADMIN_CONTENT_OTHER, lang=lang), callback_data="admin.section:other"),
        ],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ]
    return InlineKeyboardMarkup(keyboard)


def get_admin_drugs_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """CONTENT → Drugs — add/manage topics."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t(Keys.ADMIN_DRUGS_ADD_TOPIC, lang=lang), callback_data="admin.drugs.add")],
        [InlineKeyboardButton(t(Keys.ADMIN_DRUGS_MANAGE_TOPICS, lang=lang), callback_data="admin.drugs.manage")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.area:content")],
    ])


def get_admin_tests_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """TESTS area — add/manage tests."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t(Keys.ADMIN_TESTS_ADD, lang=lang), callback_data="admin.tests.add")],
        [InlineKeyboardButton(t(Keys.ADMIN_TESTS_MANAGE, lang=lang), callback_data="admin.tests.manage")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ])


def get_admin_gallery_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """GALLERY area — add/manage images."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t(Keys.ADMIN_GALLERY_ADD, lang=lang), callback_data="admin.gallery.add")],
        [InlineKeyboardButton(t(Keys.ADMIN_GALLERY_MANAGE, lang=lang), callback_data="admin.gallery.manage")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ])


def get_admin_users_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """USERS area — all users / search."""
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(t(Keys.ADMIN_USERS_ALL, lang=lang), callback_data="admin.users.all")],
        [InlineKeyboardButton(t(Keys.ADMIN_USERS_SEARCH, lang=lang), callback_data="admin.users.search")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ])


def get_admin_reorder_keyboard(
    items: list[tuple[int, str]],
    entity: str,
    back_callback: str,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build a SWAP-reorder keyboard.

    Items are shown as buttons. The first selection stores item A in
    ``user_data``; the screen is re-rendered to show A selected, then the
    second selection triggers the swap via the entity-specific callback.

    Args:
        items: list of (entity_id, label) ordered by current display order.
        entity: one of "section" | "topic" | "calc" | "test" | "media".
        back_callback: callback_data for the back button.
        lang: ISO 639-1 language code.
    """
    keyboard: list[list[InlineKeyboardButton]] = []
    for entity_id, label in items:
        keyboard.append([
            InlineKeyboardButton(label, callback_data=f"admin.reorder.pick:{entity}:{entity_id}")
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data=back_callback)
    ])
    return InlineKeyboardMarkup(keyboard)

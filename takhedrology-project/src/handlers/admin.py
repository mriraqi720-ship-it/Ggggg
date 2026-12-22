"""Admin panel handlers for Takhedrology bot.

Provides navigation architecture for admin features.
Access restricted to users with admin role.
"""

from __future__ import annotations

import logging
import os
import tempfile

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from src.utils.content import capture_content, render_stored_content

from src.config.module_sections import MODULE_SECTIONS, get_section_title, get_sections_for_module
import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.admin import (
    format_dashboard_text,
    format_recent_activity,
    get_admin_content_keyboard,
    get_admin_content_sections_keyboard,
    get_admin_dashboard_keyboard,
    get_admin_drugs_keyboard,
    get_admin_gallery_keyboard,
    get_admin_main_keyboard,
    get_admin_reorder_keyboard,
    get_admin_tests_keyboard,
    get_admin_users_keyboard,
    get_module_selector_keyboard,
    get_topic_detail_keyboard,
    get_topic_list_keyboard,
)
from src.repositories.admin_repository import AdminRepository
from src.services.admin_service import AdminService
from src.services.topic_editor_service import TopicEditorService
from src.services.topic_service import TopicService
from src.states.admin import AdminState

from src.handlers import gallery as gallery_handlers

logger = logging.getLogger(__name__)

TOPICS_PER_PAGE = 8

# user_data key holding the parsed (in-memory) Dry Run result awaiting
# explicit admin confirmation before any database write.
IMPORT_DRY_RUN_KEY = "admin_import_dry_run"


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    """Resolve the user's language code (Arabic is the admin default)."""
    return context.user_data.get("language_code", "ar")


# ── Navigation stack ───────────────────────────────────────────────────
#
# The admin panel tracks a stack of screens in user_data so that the Back
# button always returns to the immediate previous menu. The top of the
# stack is the screen currently displayed.

ADMIN_NAV_KEY = "admin_nav_stack"
ADMIN_SEARCH_QUERY_KEY = "admin_search_query"
ADMIN_PLACEHOLDER_KEY = "admin_placeholder_section"


def _nav_stack(context: ContextTypes.DEFAULT_TYPE) -> list[str]:
    """Return the nav stack (creating it if needed)."""
    return context.user_data.setdefault(ADMIN_NAV_KEY, ["main"])


def _nav_go(context: ContextTypes.DEFAULT_TYPE, screen: str) -> None:
    """Navigate to ``screen``, discarding any deeper screens on the stack."""
    stack = _nav_stack(context)
    while stack and stack[-1] != screen:
        stack.pop()
    if not stack or stack[-1] != screen:
        stack.append(screen)


def _nav_back(context: ContextTypes.DEFAULT_TYPE) -> str:
    """Pop the current screen and return the screen to render."""
    stack = _nav_stack(context)
    if stack:
        stack.pop()
    if not stack:
        stack.append("main")
    return stack[-1]


def _nav_reset(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reset the stack to just the main menu."""
    context.user_data[ADMIN_NAV_KEY] = ["main"]
    _clear_text_routing_flags(context)


def _clear_text_routing_flags(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Clear all text-routing flags so stray messages are not mis-routed.

    The admin conversation stays in MAIN_MENU while using callback-driven
    sub-screens (Airway CMS, search area, etc.).  ``admin_text_router``
    dispatches on whichever boolean flag is armed; these flags must be
    cleared whenever the admin leaves or cancels a text-entry flow, otherwise
    the *next* unrelated text message is silently swallowed by the abandoned
    handler.
    """
    context.user_data.pop("admin_area_search_query", None)
    context.user_data.pop("admin_search_users_query", None)


async def _send_menu(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    keyboard: InlineKeyboardMarkup,
    parse_mode: str | None = None,
) -> None:
    """Render a menu, editing the current message or replying as appropriate."""
    if update.callback_query:
        await update.callback_query.edit_message_text(
            text=text, parse_mode=parse_mode, reply_markup=keyboard
        )
    else:
        await update.message.reply_text(text=text, parse_mode=parse_mode, reply_markup=keyboard)


async def _render_admin_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Render the top-level admin menu for the current update."""
    lang = _get_user_lang(context)
    _nav_reset(context)
    try:
        keyboard = get_admin_main_keyboard(lang=lang)
        text = t(Keys.ADMIN_MENU_TITLE, lang=lang)

        await _send_menu(update, context, text, keyboard)
        return AdminState.MAIN_MENU
    except Exception:
        logger.exception("Error rendering admin main menu")
        error_text = t(Keys.ERROR_GENERAL, lang=lang)
        keyboard = get_admin_main_keyboard(lang=lang)
        await _send_menu(update, context, error_text, keyboard)
        return AdminState.MAIN_MENU


def _build_section_menu(
    topic_id: int,
    sections_def: list,
    saved_keys: set[str],
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the section menu keyboard for a topic.

    Used by both post-creation flow and section menu navigation.
    Uses 'admin.sec:' prefix to avoid collision with editor handler.
    """
    keyboard: list[list[InlineKeyboardButton]] = []
    for section in sections_def:
        icon = "✅" if section["key"] in saved_keys else "⬜"
        label = f"{icon} {t(section['title_key'], lang=lang)}"
        keyboard.append([
            InlineKeyboardButton(
                label,
                callback_data=f"admin.sec:{topic_id}:{section['key']}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.content"),
    ])
    return InlineKeyboardMarkup(keyboard)


def _parse_list_callback(data: str) -> tuple[int, str, int]:
    """Parse 'admin.list:OFFSET:FILTER_TYPE:FILTER_REF' → (offset, filter_type, filter_ref)."""
    parts = data.replace("admin.list:", "").split(":")
    offset = int(parts[0]) if len(parts) > 0 else 0
    filter_type = parts[1] if len(parts) > 1 else "all"
    filter_ref = int(parts[2]) if len(parts) > 2 else 0
    return offset, filter_type, filter_ref


# ── Entry: /admin ──────────────────────────────────────────────────────


async def admin_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle '/admin' command — show the admin main menu.

    Authorization uses the shared ``auth_service.is_admin`` check (ADMIN_IDS
    override first, then the user's database role).
    """
    user_id = update.effective_user.id if update.effective_user else None
    if not user_id:
        return ConversationHandler.END

    try:
        from src.services.auth_service import is_admin as _shared_is_admin

        is_admin = await _shared_is_admin(user_id)

        if not is_admin:
            msg = update.message or (update.callback_query.message if update.callback_query else None)
            if msg:
                lang = _get_user_lang(context)
                await msg.reply_text(t(Keys.ADMIN_ACCESS_DENIED, lang=lang))
            return ConversationHandler.END

        if update.message:
            return await _render_admin_main_menu(update, context)
        if update.callback_query:
            return await _render_admin_main_menu(update, context)
        return AdminState.MAIN_MENU

    except Exception:
        logger.exception("Error in admin entry")
        if update.message:
            await update.message.reply_text(t(Keys.ERROR_GENERAL, lang=_get_user_lang(context)))
        return ConversationHandler.END


# ── Dashboard ──────────────────────────────────────────────────────────


async def dashboard_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.dash' — refresh dashboard."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    try:
        async with database_engine.async_session_factory() as session:
            service = AdminService(session)
            stats = await service.get_dashboard_stats()
            recent = await service.get_recent_activity(10)

        text = format_dashboard_text(stats, lang=lang)
        if recent:
            text += "\n" + t(Keys.ADMIN_DASHBOARD_RECENT_TITLE, lang=lang)
            text += format_recent_activity(recent, lang=lang)

        _nav_go(context, "dashboard")
        keyboard = get_admin_dashboard_keyboard(lang=lang)
        await query.edit_message_text(text=text, reply_markup=keyboard)
        return AdminState.MAIN_MENU

    except Exception:
        logger.exception("Error loading dashboard")
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_main_keyboard(lang=lang),
        )
        return AdminState.MAIN_MENU


# ── Main menu navigation (admin → main menu) ──────────────────────────


async def admin_main_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin' callback — return to the admin main menu."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    return await _render_admin_main_menu(update, context)


# ── Content Management submenu ────────────────────────────────────────


async def content_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.content' — show content management submenu."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    _nav_go(context, "content")
    keyboard = get_admin_content_keyboard(lang=lang)
    await query.edit_message_text(
        text=t(Keys.ADMIN_CONTENT_TITLE, lang=lang),
        reply_markup=keyboard,
    )
    return AdminState.CONTENT_MENU


# ── Browse by Module ──────────────────────────────────────────────────


async def browse_module_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.content.browse' — show module selector."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    try:
        async with database_engine.async_session_factory() as session:
            service = AdminService(session)
            all_modules = await service.get_active_modules()

        modules = [m for m in all_modules if m.slug in MODULE_SECTIONS]

        if not modules:
            _nav_go(context, "content")
            await query.edit_message_text(
                text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return AdminState.CONTENT_MENU

        _nav_go(context, "browse_selector")
        keyboard = get_module_selector_keyboard(modules, lang=lang)
        await query.edit_message_text(
            text=t(Keys.ADMIN_ADD_MODULE_PROMPT, lang=lang),
            reply_markup=keyboard,
        )
        return AdminState.MODULE_SELECTOR

    except Exception:
        logger.exception("Error loading modules for browse")
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_main_keyboard(lang=lang),
        )
        return AdminState.MAIN_MENU


async def browse_module_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.mod:ID' in MODULE_SELECTOR — show topics for that module."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    module_id = int(query.data.replace("admin.mod:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = AdminService(session)
            module = await service.get_module_by_id(module_id)
            paginated = await service.get_topics_by_module(module_id, offset=0, limit=TOPICS_PER_PAGE)

        title = module.display_name if module else str(module_id)
        text = t(Keys.ADMIN_TOPIC_LIST_TITLE, lang=lang, title=title, count=paginated.total)
        text += "\n" + t(Keys.ADMIN_TOPIC_LIST_FILTER_MODULE, lang=lang, module=title)

        _nav_go(context, f"list:module:{module_id}:0")
        keyboard = get_topic_list_keyboard(paginated, filter_type="module", filter_ref=module_id, lang=lang)
        await query.edit_message_text(text=text, reply_markup=keyboard)
        return AdminState.TOPIC_LIST

    except Exception:
        logger.exception("Error loading topics for module %d", module_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return AdminState.CONTENT_MENU


# ── Paginated topic list ──────────────────────────────────────────────


async def _render_topic_list(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    offset: int,
    filter_type: str,
    filter_ref: int,
) -> int:
    """Render a paginated topic list for the current update."""
    lang = _get_user_lang(context)

    try:
        async with database_engine.async_session_factory() as session:
            service = AdminService(session)

            if filter_type == "module":
                paginated = await service.get_topics_by_module(filter_ref, offset, TOPICS_PER_PAGE)
                module = await service.get_module_by_id(filter_ref)
                title = module.display_name if module else str(filter_ref)
                text = t(Keys.ADMIN_TOPIC_LIST_TITLE, lang=lang, title=title, count=paginated.total)
                text += "\n" + t(Keys.ADMIN_TOPIC_LIST_FILTER_MODULE, lang=lang, module=title)
            elif filter_type == "published":
                paginated = await service.get_published_topics(offset, TOPICS_PER_PAGE)
                title = "Published Topics"
                text = t(Keys.ADMIN_TOPIC_LIST_TITLE, lang=lang, title=title, count=paginated.total)
                text += "\n" + t(Keys.ADMIN_TOPIC_LIST_FILTER_STATUS, lang=lang, status="✅")
            elif filter_type == "draft":
                paginated = await service.get_draft_topics(offset, TOPICS_PER_PAGE)
                title = "Draft Topics"
                text = t(Keys.ADMIN_TOPIC_LIST_TITLE, lang=lang, title=title, count=paginated.total)
                text += "\n" + t(Keys.ADMIN_TOPIC_LIST_FILTER_STATUS, lang=lang, status="📝")
            else:
                paginated = await service.get_all_topics(offset, TOPICS_PER_PAGE)
                title = "All Topics"
                text = t(Keys.ADMIN_TOPIC_LIST_TITLE, lang=lang, title=title, count=paginated.total)

        if not paginated.topics:
            text = t(Keys.ADMIN_TOPIC_LIST_EMPTY, lang=lang)

        context.user_data["admin_list_filter_type"] = filter_type
        context.user_data["admin_list_filter_ref"] = filter_ref
        keyboard = get_topic_list_keyboard(paginated, filter_type, filter_ref, lang=lang)
        await _send_menu(update, context, text, keyboard)
        return AdminState.TOPIC_LIST

    except Exception:
        logger.exception("Error loading paginated topic list")
        await _send_menu(
            update,
            context,
            t(Keys.ERROR_GENERAL, lang=lang),
            get_admin_main_keyboard(lang=lang),
        )
        return AdminState.MAIN_MENU


async def paginated_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.list:OFFSET:FILTER:REF' — show paginated topic list."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    offset, filter_type, filter_ref = _parse_list_callback(query.data)

    _nav_go(context, f"list:{filter_type}:{filter_ref}:{offset}")
    return await _render_topic_list(update, context, offset, filter_type, filter_ref)


# ── Topic detail view ─────────────────────────────────────────────────


async def _render_topic_detail(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    topic_id: int,
) -> int:
    """Render the topic detail view for the current update."""
    lang = _get_user_lang(context)

    # Determine filter context from user_data (set when entering list)
    filter_type = context.user_data.get("admin_list_filter_type", "all")
    filter_ref = context.user_data.get("admin_list_filter_ref", 0)

    try:
        async with database_engine.async_session_factory() as session:
            service = AdminService(session)
            topic = await service.get_topic_detail(topic_id)

        if not topic:
            await _send_menu(
                update,
                context,
                t(Keys.ERROR_NOT_FOUND, lang=lang),
                get_admin_main_keyboard(lang=lang),
            )
            return AdminState.MAIN_MENU

        module_name = topic.module.display_name if topic.module else "—"
        status_name = topic.status.display_name if topic.status else "—"
        updated_str = topic.updated_at.strftime("%Y-%m-%d %H:%M") if topic.updated_at else "—"
        created_str = topic.created_at.strftime("%Y-%m-%d %H:%M") if topic.created_at else "—"

        text = "\n\n".join([
            t(Keys.ADMIN_TOPIC_DETAIL_TITLE, lang=lang, title=topic.title),
            t(Keys.ADMIN_TOPIC_DETAIL_MODULE, lang=lang, module=module_name),
            t(Keys.ADMIN_TOPIC_DETAIL_STATUS, lang=lang, status=status_name),
            t(Keys.ADMIN_TOPIC_DETAIL_UPDATED, lang=lang, date=updated_str),
            t(Keys.ADMIN_TOPIC_DETAIL_CREATED, lang=lang, date=created_str),
        ])

        keyboard = get_topic_detail_keyboard(topic_id, filter_type, filter_ref, lang=lang)
        await _send_menu(update, context, text, keyboard)
        return AdminState.TOPIC_DETAIL

    except Exception:
        logger.exception("Error loading topic %d detail", topic_id)
        await _send_menu(
            update,
            context,
            t(Keys.ERROR_GENERAL, lang=lang),
            get_admin_main_keyboard(lang=lang),
        )
        return AdminState.MAIN_MENU


async def topic_detail_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.topic:ID' — show topic detail."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    topic_id = int(query.data.replace("admin.topic:", ""))

    _nav_go(context, f"detail:{topic_id}")
    return await _render_topic_detail(update, context, topic_id)


# ── Add Topic flow ────────────────────────────────────────────────────


async def add_topic_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.content.add' — show module selector from DB."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    try:
        async with database_engine.async_session_factory() as session:
            service = AdminService(session)
            all_modules = await service.get_active_modules()

        modules = [m for m in all_modules if m.slug in MODULE_SECTIONS]

        if not modules:
            _nav_go(context, "content")
            await query.edit_message_text(
                text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return AdminState.CONTENT_MENU

        _nav_go(context, "add_selector")
        keyboard = get_module_selector_keyboard(modules, lang=lang)
        await query.edit_message_text(
            text=t(Keys.ADMIN_ADD_MODULE_PROMPT, lang=lang),
            reply_markup=keyboard,
        )
        return AdminState.ADD_TOPIC_MODULE

    except Exception:
        logger.exception("Error loading modules for add topic")
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_main_keyboard(lang=lang),
        )
        return AdminState.MAIN_MENU


async def add_topic_module_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.mod:ID' in ADD_TOPIC_MODULE — store module_id, ask for title."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    module_id = int(query.data.replace("admin.mod:", ""))

    context.user_data["add_topic_module_id"] = module_id

    await query.edit_message_text(
        text=t(Keys.ADMIN_ADD_TOPIC_TITLE_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.content")],
        ]),
    )
    return AdminState.ADD_TOPIC_TITLE


async def add_topic_title_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text message in ADD_TOPIC_TITLE — store title, ask for description."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    text = update.message.text
    if not text or not text.strip():
        return AdminState.ADD_TOPIC_TITLE

    lang = _get_user_lang(context)
    context.user_data["add_topic_title"] = text.strip()

    await update.message.reply_text(
        text=t(Keys.ADMIN_ADD_TOPIC_DESC_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.content")],
        ]),
    )
    return AdminState.ADD_TOPIC_DESC


async def add_topic_desc_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text message in ADD_TOPIC_DESC — store description, show status selector."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    text = update.message.text
    if not text or not text.strip():
        return AdminState.ADD_TOPIC_DESC

    lang = _get_user_lang(context)
    context.user_data["add_topic_description"] = text.strip()

    title = context.user_data.get("add_topic_title", "")

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_ADD_TOPIC_STATUS_DRAFT, lang=lang),
                callback_data="add.status:draft",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_ADD_TOPIC_STATUS_PUBLISHED, lang=lang),
                callback_data="add.status:published",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_CANCEL, lang=lang),
                callback_data="admin.content",
            ),
        ],
    ])

    await update.message.reply_text(
        text=t(Keys.ADMIN_ADD_TOPIC_STATUS_PROMPT, lang=lang, title=title),
        reply_markup=keyboard,
    )
    return AdminState.ADD_TOPIC_STATUS


async def add_topic_status_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'add.status:NAME' — create topic and transition to section menu."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    status_name = query.data.replace("add.status:", "")
    module_id = context.user_data.get("add_topic_module_id")
    title = context.user_data.get("add_topic_title", "")
    description = context.user_data.get("add_topic_description")

    if not module_id or not title:
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return AdminState.CONTENT_MENU

    try:
        async with database_engine.async_session_factory() as session:
            admin_repo = AdminRepository(session)
            admin_user = await admin_repo.get_user_by_telegram_id(
                query.from_user.id
            )
            if not admin_user:
                await query.edit_message_text(
                    text=t(Keys.ADMIN_ACCESS_DENIED, lang=lang),
                )
                return ConversationHandler.END

            topic_service = TopicService(session)
            topic = await topic_service.create_topic(
                module_id=module_id,
                title=title,
                description=description,
                status_name=status_name,
                created_by=admin_user.id,
            )

        context.user_data["admin_topic_id"] = topic.id

        status_label = "📝 Draft" if status_name == "draft" else "✅ Published"
        text = (
            t(Keys.ADMIN_ADD_TOPIC_CREATED, lang=lang, title=title)
            + f"\n\n{t(Keys.ADMIN_TOPIC_DETAIL_STATUS, lang=lang, status=status_label)}"
        )

        async with database_engine.async_session_factory() as session:
            topic_editor_svc = TopicEditorService(session)
            topic_with_module = await topic_editor_svc.get_topic_with_status(topic.id)
            module_slug = topic_with_module.module.slug if topic_with_module else ""
        sections_def = get_sections_for_module(module_slug)
        keyboard = _build_section_menu(topic.id, sections_def, set(), lang=lang)
        await query.edit_message_text(text=text, reply_markup=keyboard)
        return AdminState.TOPIC_SECTION_MENU

    except Exception:
        logger.exception("Error creating topic '%s'", title)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return AdminState.CONTENT_MENU


async def topic_section_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.sec:TOPIC_ID:KEY' in TOPIC_SECTION_MENU — show section content."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("admin.sec:", "").split(":", 1)
    topic_id = int(parts[0])
    section_key = parts[1]

    context.user_data["admin_topic_id"] = topic_id
    context.user_data["admin_section_key"] = section_key

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topic = await service.get_topic(topic_id)
            raw_content = await service.get_section_content(topic_id, section_key)
            content = render_stored_content(raw_content)

        module_slug = topic.module.slug if topic else ""
        section_title = get_section_title(section_key, module_slug, lang)

        if content:
            display = t(Keys.EDITOR_SECTION_CURRENT, lang=lang, title=section_title, content=content)
        else:
            display = t(Keys.EDITOR_SECTION_EMPTY, lang=lang, title=section_title)

        prompt = t(Keys.EDITOR_SECTION_PROMPT, lang=lang)

        await query.edit_message_text(
            text=f"{display}\n\n{prompt}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.content")],
            ]),
        )
        return AdminState.TOPIC_SECTION_EDIT

    except Exception:
        logger.exception("Error loading section '%s' for topic %d", section_key, topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def topic_section_content_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text message in TOPIC_SECTION_EDIT — save content and return to section menu."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    text = update.message.text
    if not text or not text.strip():
        return AdminState.TOPIC_SECTION_EDIT

    topic_id = context.user_data.get("admin_topic_id")
    section_key = context.user_data.get("admin_section_key")
    lang = _get_user_lang(context)

    if not topic_id or not section_key:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            stripped = text.strip()
            stored = capture_content(text, stripped, update.message.entities or [])
            await service.save_section(topic_id, section_key, stored)

            topic = await service.get_topic(topic_id)
            sections = await service.repository.get_sections(topic_id)
            saved_keys = {s.section_key for s in sections}

        module_slug = topic.module.slug if topic else ""
        sections_def = get_sections_for_module(module_slug)
        keyboard = _build_section_menu(topic_id, sections_def, saved_keys, lang)

        saved_label = t(Keys.EDITOR_SECTION_SAVED, lang=lang, title=get_section_title(section_key, module_slug, lang))
        menu_title = t(Keys.EDITOR_MENU_TITLE, lang=lang, title=topic.title if topic else "")

        await update.message.reply_text(
            text=f"{saved_label}\n\n{menu_title}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return AdminState.TOPIC_SECTION_MENU

    except Exception:
        logger.exception("Error saving section '%s' for topic %d", section_key, topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Search Topics flow ────────────────────────────────────────────────


async def search_topic_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.content.search' — ask for search query."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    await query.edit_message_text(
        text=t(Keys.ADMIN_SEARCH_TOPIC_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.content")],
        ]),
    )
    return AdminState.SEARCH_TOPIC_QUERY


async def _render_search_results(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query_text: str,
    message=None,
) -> int:
    """Render search results for ``query_text`` (or the no-results screen)."""
    lang = _get_user_lang(context)

    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        results = await service.search_topics(query_text)

    if not results:
        _nav_go(context, "content")
        text = t(Keys.ADMIN_SEARCH_TOPIC_NO_RESULTS, lang=lang)
        keyboard = get_admin_content_keyboard(lang=lang)
        if message is not None:
            await message.edit_text(text=text, reply_markup=keyboard)
        elif update.callback_query:
            await update.callback_query.edit_message_text(text=text, reply_markup=keyboard)
        else:
            await update.message.reply_text(text=text, reply_markup=keyboard)
        return AdminState.CONTENT_MENU

    count = len(results)
    summary = t(Keys.ADMIN_SEARCH_TOPIC_RESULTS, lang=lang, count=count)

    keyboard_buttons: list[list[InlineKeyboardButton]] = []
    for topic in results:
        module_name = topic.module.display_name if topic.module else "—"
        status_name = topic.status.display_name if topic.status else "—"
        label = f"📄 {topic.title}  [{module_name}] [{status_name}]"
        keyboard_buttons.append([
            InlineKeyboardButton(label, callback_data=f"admin.topic:{topic.id}"),
        ])

    keyboard_buttons.append([
        InlineKeyboardButton(t(Keys.ADMIN_BACK_CONTENT, lang=lang), callback_data="admin.back"),
    ])

    _nav_go(context, "search_results")
    if message is not None:
        await message.edit_text(
            text=summary,
            reply_markup=InlineKeyboardMarkup(keyboard_buttons),
        )
    elif update.callback_query:
        await update.callback_query.edit_message_text(
            text=summary,
            reply_markup=InlineKeyboardMarkup(keyboard_buttons),
        )
    else:
        await update.message.reply_text(
            text=summary,
            reply_markup=InlineKeyboardMarkup(keyboard_buttons),
        )
    return AdminState.SEARCH_TOPIC_RESULTS


async def admin_search_receive_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text input during admin topic search — run query and show results."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    user_text = update.message.text
    if not user_text or not user_text.strip():
        return AdminState.SEARCH_TOPIC_QUERY

    lang = _get_user_lang(context)
    query_text = user_text.strip()
    context.user_data[ADMIN_SEARCH_QUERY_KEY] = query_text

    loading_msg = await update.message.reply_text(t(Keys.COMMON_LOADING, lang=lang))

    try:
        return await _render_search_results(update, context, query_text, message=loading_msg)
    except Exception:
        logger.exception("Admin search error for query '%s'", query_text)
        await loading_msg.edit_text(t(Keys.ERROR_GENERAL, lang=lang))
        return AdminState.SEARCH_TOPIC_RESULTS


# ── Excel Import (Dry Run) ──────────────────────────────────────────


async def import_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.import' — ask the admin to send the .xlsx file."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    _nav_go(context, "import")
    await query.edit_message_text(
        text=t(Keys.ADMIN_IMPORT_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
        ]),
    )
    return AdminState.IMPORT_AWAIT_FILE


async def import_file_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle an .xlsx file in IMPORT_AWAIT_FILE — run a read-only Dry Run."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    document = update.message.document
    if document is None:
        await update.message.reply_text(t(Keys.ADMIN_IMPORT_INVALID_TYPE, lang=lang))
        return AdminState.IMPORT_AWAIT_FILE

    file_name = document.file_name or ""
    if not file_name.lower().endswith(".xlsx"):
        await update.message.reply_text(t(Keys.ADMIN_IMPORT_INVALID_TYPE, lang=lang))
        return AdminState.IMPORT_AWAIT_FILE

    # Admin-only guard (the panel itself is gated — this is defense in depth).
    async with database_engine.async_session_factory() as session:
        admin_repo = AdminRepository(session)
        admin_user = await admin_repo.get_user_by_telegram_id(update.effective_user.id)
    if not admin_user:
        await update.message.reply_text(t(Keys.ADMIN_ACCESS_DENIED, lang=lang))
        return ConversationHandler.END

    tmp = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    tmp_path = tmp.name
    tmp.close()

    from src.services.drug_import_service import (
        WorkbookError,
        analyze_workbook,
        format_dry_run_report,
    )

    try:
        file_obj = await context.bot.get_file(document.file_id)
        await file_obj.download_to_drive(tmp_path)

        result = await analyze_workbook(tmp_path, file_name=file_name, lang=lang)
        context.user_data[IMPORT_DRY_RUN_KEY] = result

        text = format_dry_run_report(result, lang)
        if result.valid_count:
            text += "\n\n" + t(
                Keys.ADMIN_IMPORT_CONFIRM_PROMPT,
                lang=lang,
                count=result.valid_count,
            )
            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        t(Keys.ADMIN_IMPORT_CONFIRM_BTN, lang=lang),
                        callback_data="import.confirm",
                    )
                ],
                [
                    InlineKeyboardButton(
                        t(Keys.ADMIN_BACK_CONTENT, lang=lang),
                        callback_data="admin.back",
                    )
                ],
                [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin")],
            ])
        else:
            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        t(Keys.ADMIN_BACK_CONTENT, lang=lang),
                        callback_data="admin.back",
                    )
                ],
                [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin")],
            ])
        await update.message.reply_text(text=text, reply_markup=keyboard)
        return AdminState.IMPORT_CONFIRM
    except WorkbookError:
        await update.message.reply_text(t(Keys.ADMIN_IMPORT_ERROR_READ, lang=lang))
        return AdminState.IMPORT_AWAIT_FILE
    except Exception:
        logger.exception("Excel import Dry Run failed for '%s'", file_name)
        await update.message.reply_text(t(Keys.ERROR_GENERAL, lang=lang))
        return AdminState.IMPORT_AWAIT_FILE
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


async def import_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'import.confirm' — write the confirmed Dry Run result to the DB.

    The import is atomic: on any failure the transaction is rolled back and
    a failure report is shown. Nothing is written before this callback fires.
    """
    from src.services.drug_import_service import (
        format_import_report,
        perform_import,
    )

    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    result = context.user_data.get(IMPORT_DRY_RUN_KEY)
    if result is None:
        await query.edit_message_text(t(Keys.ADMIN_IMPORT_NO_SESSION, lang=lang))
        return AdminState.CONTENT_MENU

    if result.valid_count == 0:
        await query.edit_message_text(t(Keys.ADMIN_IMPORT_NOTHING_TO_IMPORT, lang=lang))
        return AdminState.CONTENT_MENU

    async with database_engine.async_session_factory() as session:
        admin_repo = AdminRepository(session)
        admin_user = await admin_repo.get_user_by_telegram_id(query.from_user.id)
        if not admin_user:
            await query.edit_message_text(t(Keys.ADMIN_ACCESS_DENIED, lang=lang))
            return ConversationHandler.END
        import_result = await perform_import(
            result,
            session=session,
            created_by=admin_user.id,
        )

    text = format_import_report(import_result, lang)
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.ADMIN_BACK_CONTENT, lang=lang),
                callback_data="admin.back",
            )
        ],
        [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin")],
    ])
    await query.edit_message_text(text=text, reply_markup=keyboard)
    context.user_data.pop(IMPORT_DRY_RUN_KEY, None)
    return AdminState.CONTENT_MENU


# ── Calculator management ──────────────────────────────────────────


async def admin_calculators_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calculators' — show calculator management list."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig
    from src.keyboards.calculator import build_name_rows

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).order_by(CalculatorConfig.display_order)
        )
        configs = list(result.scalars().all())

    _nav_go(context, "calc_list")

    if not configs:
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_ADD, lang=lang), callback_data="admin.calc.add")],
            [
                InlineKeyboardButton(
                    t(Keys.CALC_CONTENT_BTN_VIEWER, lang=lang),
                    callback_data="admin.calccontent",
                ),
            ],
            [InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_BACK, lang=lang), callback_data="admin.back")],
        ])
        await query.edit_message_text(
            text=t(Keys.CALC_ADMIN_EMPTY, lang=lang),
            reply_markup=keyboard,
        )
        return AdminState.CALC_LIST

    items = [
        (f"[{'+' if cfg.enabled else '-'}] {cfg.name}", f"admin.calc.view:{cfg.calculator_slug}")
        for cfg in configs
    ]
    keyboard = build_name_rows(items, measure_texts=[cfg.name for cfg in configs])
    keyboard.append([
        InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_ADD, lang=lang), callback_data="admin.calc.add"),
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.CALC_CONTENT_BTN_VIEWER, lang=lang),
            callback_data="admin.calccontent",
        ),
    ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_BACK, lang=lang), callback_data="admin.back"),
    ])

    await query.edit_message_text(
        text=t(Keys.CALC_ADMIN_TITLE, lang=lang),
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return AdminState.CALC_LIST


# ── Calculator content viewer (READ-ONLY) ──────────────────────────


def _visibility_label(visible: bool) -> str:
    """Render a row visibility flag for the admin viewer."""
    return "true" if visible else "false"


# user_data key holding the pending (slug, lang, section[, text]) edit target
CALCCONTENT_EDIT_KEY = "admin_calccontent_edit"
CALCSTRUCT_KEY = "admin_calcstruct"


def _content_err_key(exc: ValueError):
    """Map a ``ValueError`` code from validate/update to an i18n key."""
    err_keys = {
        "empty": Keys.CALC_CONTENT_ERR_EMPTY,
        "unknown_slug": Keys.CALC_CONTENT_ERR_SLUG,
        "bad_lang": Keys.CALC_CONTENT_ERR_LANG,
        "bad_section": Keys.CALC_CONTENT_ERR_SECTION,
    }
    return err_keys.get(str(exc), Keys.CALC_CONTENT_ERR_SECTION)


def _sample_calc_values(calc):
    """Deterministic in-range sample inputs for a live preview render."""
    values = {}
    for inp in calc.inputs:
        if inp.choices:
            values[inp.key] = inp.choices[0]
        else:
            values[inp.key] = (inp.min_value + inp.max_value) / 2.0
    return values


async def _render_preview_page(
    slug: str, view_lang: str, section_key: str, proposed_text: str,
) -> str:
    """Run the REAL public renderer with the draft overlaid in memory.

    The overlay lives only on ``content_service._rows`` for the duration of
    the render call and is restored afterwards — nothing touches the DB.
    """
    from types import SimpleNamespace

    from src.calculators.registry import get_calculator
    from src.handlers.calculator import _format_result
    from src.services.calculator_content_service import (
        META_KEY_LABEL,
        META_KEY_TITLE,
        content_service,
    )

    calc = get_calculator(slug)
    if calc is None:
        raise ValueError("unknown_slug")
    config = await _resolve_preview_config(slug)

    values = _sample_calc_values(calc)

    rows_map = content_service._rows
    backup = dict(rows_map)
    shim = SimpleNamespace(section_key=section_key, title=None, content=None)
    if section_key in (META_KEY_TITLE, META_KEY_LABEL):
        shim.title = proposed_text
    else:
        shim.content = proposed_text
    rows_map[section_key] = shim
    try:
        return _format_result(calc, config, values, lang=view_lang)
    finally:
        rows_map.clear()
        rows_map.update(backup)


async def _build_content_preview_text(pending: dict, ui_lang: str) -> str:
    """Assemble the preview screen: header + draft + real rendered page."""
    from src.calculators.registry import get_calculator
    from src.services.calculator_content_service import (
        META_KEY_LABEL,
        META_KEY_TITLE,
    )

    slug = pending["slug"]
    view_lang = pending["lang"]
    section = pending["section"]
    proposed = pending.get("text") or ""
    calc = get_calculator(slug)
    name_key = _content_section_name_key(section)

    header = t(
        Keys.CALC_PREVIEW_TITLE,
        lang=ui_lang,
        name=calc.name if calc else slug,
        view_lang=_content_lang_name(view_lang, ui_lang),
        section=t(name_key, lang=ui_lang) if name_key else section,
    )
    parts = [header]

    is_meta = section in (META_KEY_TITLE, META_KEY_LABEL)
    page = None
    try:
        page = await _render_preview_page(slug, view_lang, section, proposed)
    except Exception:
        logger.exception(
            "calculator content preview render failed for %s/%s/%s",
            slug, view_lang, section,
        )
    if not is_meta or page is None:
        # Standard sections never surface their content column on the page;
        # meta sections fall back to the raw block if rendering failed.
        parts.append(t(Keys.CALC_PREVIEW_PROPOSED, lang=ui_lang, proposed=proposed))

    parts.append(t(Keys.CALC_PREVIEW_PAGE, lang=ui_lang))
    if page is not None:
        parts.append(page)
    else:
        parts.append(t(Keys.CALC_PREVIEW_RENDER_ERROR, lang=ui_lang))
    return "\n\n".join(parts)


def _content_preview_keyboard(
    ui_lang: str, slug: str, view_lang: str, section: str,
) -> InlineKeyboardMarkup:
    """Save / Edit / Cancel controls for the preview screen."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.CALC_PREVIEW_SAVE_BTN, lang=ui_lang),
                callback_data=f"admin.calccontent.save:{slug}:{view_lang}:{section}",
            ),
            InlineKeyboardButton(
                t(Keys.CALC_PREVIEW_EDIT_BTN, lang=ui_lang),
                callback_data=f"admin.calccontent.pedit:{slug}:{view_lang}:{section}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.CALC_PREVIEW_CANCEL_BTN, lang=ui_lang),
                callback_data=f"admin.calccontent.cancel:{slug}:{view_lang}",
            ),
        ],
    ])


async def _send_content_preview(update: Update, context: ContextTypes.DEFAULT_TYPE,
                                pending: dict) -> int:
    """Deliver the preview screen via reply (message) or edit (callback)."""
    ui_lang = _get_user_lang(context)
    text = await _build_content_preview_text(pending, ui_lang)
    keyboard = _content_preview_keyboard(
        ui_lang, pending["slug"], pending["lang"], pending["section"],
    )
    message = update.message
    if message is not None:
        await message.reply_text(text=text, reply_markup=keyboard)
    else:
        await update.callback_query.edit_message_text(
            text=text, reply_markup=keyboard,
        )
    return AdminState.CALC_CONTENT_PREVIEW


async def _resolve_preview_config(slug: str):
    """DB config row for the preview render (synthetic fallback)."""
    from sqlalchemy import select

    from src.calculators.registry import get_calculator
    from src.models.calculator_config import CalculatorConfig

    calc = get_calculator(slug)
    config = None
    try:
        async with database_engine.database_engine.async_session_factory() as session:
            result = await session.execute(
                select(CalculatorConfig).where(
                    CalculatorConfig.calculator_slug == slug,
                ),
            )
            config = result.scalar_one_or_none()
    except Exception:
        logger.exception("preview config lookup failed for %s", slug)
    if config is None and calc is not None:
        config = CalculatorConfig(
            calculator_slug=slug,
            name=calc.name,
            description=calc.description or "",
            result_label="",
            result_unit="",
            enabled=True,
            display_order=calc.display_order,
            inputs_json="[]",
        )
    return config


# ── Structure controls: section visibility & ordering ─────────────────


def _struct_canonical_order() -> dict:
    from src.services.calculator_content_service import (
        SECTION_ASSESSMENT,
        SECTION_CASE_DATA,
        SECTION_REFERENCES,
        SECTION_RESULTS,
    )

    return {
        SECTION_CASE_DATA: 0,
        SECTION_RESULTS: 1,
        SECTION_ASSESSMENT: 2,
        SECTION_REFERENCES: 3,
    }


def _struct_items_from_rows(rows: dict) -> list[dict]:
    """Working copy of stored standard sections in display order."""
    from src.services.calculator_content_service import (
        SECTION_ASSESSMENT,
        SECTION_CASE_DATA,
        SECTION_REFERENCES,
        SECTION_RESULTS,
    )

    canonical = {
        SECTION_CASE_DATA: 0,
        SECTION_RESULTS: 1,
        SECTION_ASSESSMENT: 2,
        SECTION_REFERENCES: 3,
    }
    items: list[dict] = []
    for key in canonical:
        row = rows.get(key)
        if row is None:
            continue
        items.append({
            "key": key,
            "visible": bool(getattr(row, "visible", True)),
            "position": int(getattr(row, "position", 0)),
        })
    items.sort(key=lambda it: (it["position"], canonical[it["key"]]))
    return items


def _build_struct_keyboard(ui_lang: str, st: dict) -> InlineKeyboardMarkup:
    """Per-section ⬆/⬇/visibility rows plus Preview / Save / Cancel."""
    slug, view_lang = st["slug"], st["lang"]
    keyboard_rows: list[list[InlineKeyboardButton]] = []
    for item in st["items"]:
        name_key = _content_section_name_key(item["key"])
        label = t(name_key, lang=ui_lang) if name_key else item["key"]
        glyph = "\U0001F441" if item["visible"] else "\U0001F648"
        keyboard_rows.append([
            InlineKeyboardButton(
                "\u2b06\ufe0f",
                callback_data=f"admin.calcstruct.up:{slug}:{view_lang}:{item['key']}",
            ),
            InlineKeyboardButton(
                "\u2b07\ufe0f",
                callback_data=f"admin.calcstruct.down:{slug}:{view_lang}:{item['key']}",
            ),
            InlineKeyboardButton(
                f"{glyph} {label}",
                callback_data=f"admin.calcstruct.vis:{slug}:{view_lang}:{item['key']}",
            ),
        ])
    keyboard_rows.append([
        InlineKeyboardButton(
            t(Keys.CALC_STRUCT_PREVIEW_BTN, lang=ui_lang),
            callback_data=f"admin.calcstruct.preview:{slug}:{view_lang}",
        ),
        InlineKeyboardButton(
            t(Keys.CALC_PREVIEW_SAVE_BTN, lang=ui_lang),
            callback_data=f"admin.calcstruct.save:{slug}:{view_lang}",
        ),
    ])
    keyboard_rows.append([
        InlineKeyboardButton(
            t(Keys.CALC_PREVIEW_CANCEL_BTN, lang=ui_lang),
            callback_data=f"admin.calcstruct.cancel:{slug}:{view_lang}",
        ),
    ])
    return InlineKeyboardMarkup(keyboard_rows)


def _build_struct_text(ui_lang: str, st: dict) -> str:
    from src.calculators.registry import get_calculator

    calc = get_calculator(st["slug"])
    return t(
        Keys.CALC_STRUCT_TITLE,
        lang=ui_lang,
        name=calc.name if calc else st["slug"],
        view_lang=_content_lang_name(st["lang"], ui_lang),
    )


def _struct_pending(context: ContextTypes.DEFAULT_TYPE, slug: str, view_lang: str):
    """Pending structure state when it matches this scope; else None."""
    st = context.user_data.get(CALCSTRUCT_KEY)
    if not isinstance(st, dict) or st.get("slug") != slug or st.get("lang") != view_lang:
        return None
    return st


async def _refresh_struct_screen(query, ui_lang: str, st: dict) -> None:
    await query.edit_message_text(
        text=_build_struct_text(ui_lang, st),
        reply_markup=_build_struct_keyboard(ui_lang, st),
    )


async def _land_content_view(query, ui_lang: str, slug: str, view_lang: str,
                             note: str | None = None) -> None:
    """Re-render the stored-content screen (shared landing for struct flow)."""
    view_text, has_rows = await _build_calc_content_view_text(slug, view_lang, ui_lang)
    text = f"{note}\n\n{view_text}" if note else view_text
    await query.edit_message_text(
        text=text,
        reply_markup=_calc_content_view_keyboard(ui_lang, slug, view_lang, has_rows),
    )


async def admin_calc_content_struct_open_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.struct:SLUG:LANG' — structure controls."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    if view_lang not in ("en", "ar"):
        view_lang = "en"

    from src.calculators.registry import get_calculator
    from src.services.calculator_content_service import content_service

    if get_calculator(slug) is None:
        return await admin_calc_content_list_callback(update, context)

    rows = await content_service.fetch_rows(slug, view_lang)
    items = _struct_items_from_rows(rows)
    if not items:
        return await admin_calc_content_view_callback(update, context)
    st = {
        "slug": slug,
        "lang": view_lang,
        "items": items,
        "orig": {it["key"]: (it["visible"], it["position"]) for it in items},
    }
    context.user_data[CALCSTRUCT_KEY] = st
    await _refresh_struct_screen(query, ui_lang, st)
    return AdminState.CALC_CONTENT_STRUCT


async def admin_calc_content_struct_move_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calcstruct.up|down:SLUG:LANG:KEY' — swap neighbours."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 4:
        return await admin_calc_content_list_callback(update, context)
    action_prefix, slug, view_lang, key = parts
    direction = action_prefix.rsplit(".", 1)[-1]
    st = _struct_pending(context, slug, view_lang)
    if st is None:
        await _land_content_view(query, ui_lang, slug, view_lang)
        return AdminState.CALC_CONTENT_VIEW

    items = st["items"]
    idx = next((i for i, it in enumerate(items) if it["key"] == key), -1)
    if idx >= 0:
        j = idx - 1 if direction == "up" else idx + 1
        if 0 <= j < len(items):
            items[idx]["position"], items[j]["position"] = (
                items[j]["position"], items[idx]["position"],
            )
            canonical = _struct_canonical_order()
            items.sort(key=lambda it: (it["position"], canonical[it["key"]]))
    await _refresh_struct_screen(query, ui_lang, st)
    return AdminState.CALC_CONTENT_STRUCT


async def admin_calc_content_struct_vis_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calcstruct.vis:SLUG:LANG:KEY' — toggle visibility."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 4:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang, key = parts
    st = _struct_pending(context, slug, view_lang)
    if st is None:
        await _land_content_view(query, ui_lang, slug, view_lang)
        return AdminState.CALC_CONTENT_VIEW

    for item in st["items"]:
        if item["key"] == key:
            item["visible"] = not item["visible"]
            break
    await _refresh_struct_screen(query, ui_lang, st)
    return AdminState.CALC_CONTENT_STRUCT


async def _render_struct_preview_page(
    slug: str, view_lang: str, items: list[dict],
) -> str:
    """Run the REAL public renderer with the proposed structure overlaid.

    Hidden sections are dropped from the overlay; order follows the
    working-copy positions. The overlay lives only on ``content_service``
    for the duration of the render — nothing touches the DB.
    """
    from types import SimpleNamespace

    from src.calculators.registry import get_calculator
    from src.handlers.calculator import _format_result
    from src.services.calculator_content_service import (
        META_KEY_LABEL,
        META_KEY_TITLE,
        content_service,
    )

    calc = get_calculator(slug)
    if calc is None:
        raise ValueError("unknown_slug")
    config = await _resolve_preview_config(slug)
    values = _sample_calc_values(calc)

    live = await content_service.fetch_rows(slug, view_lang)
    rows_map = content_service._rows
    all_map = content_service._all_rows
    backup_r, backup_a = dict(rows_map), dict(all_map)
    try:
        rows_map.clear()
        all_map.clear()
        for item in items:
            src = live.get(item["key"])
            shim = SimpleNamespace(
                section_key=item["key"],
                title=getattr(src, "title", None),
                content=getattr(src, "content", None),
                position=item["position"],
                visible=item["visible"],
            )
            all_map[item["key"]] = shim
            if item["visible"]:
                rows_map[item["key"]] = shim
        for meta_key in (META_KEY_TITLE, META_KEY_LABEL):
            src = live.get(meta_key)
            if src is not None:
                rows_map[meta_key] = src
                all_map[meta_key] = src
        return _format_result(calc, config, values, lang=view_lang)
    finally:
        rows_map.clear()
        rows_map.update(backup_r)
        all_map.clear()
        all_map.update(backup_a)


async def admin_calc_content_struct_preview_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calcstruct.preview:SLUG:LANG' — live structural preview."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    st = _struct_pending(context, slug, view_lang)
    if st is None:
        await _land_content_view(query, ui_lang, slug, view_lang)
        return AdminState.CALC_CONTENT_VIEW

    page = await _render_struct_preview_page(slug, view_lang, st["items"])
    text = "\n\n".join([
        _build_struct_text(ui_lang, st),
        t(Keys.CALC_PREVIEW_PAGE, lang=ui_lang),
        page,
    ])
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.CALC_PREVIEW_SAVE_BTN, lang=ui_lang),
                callback_data=f"admin.calcstruct.save:{slug}:{view_lang}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.CALC_PREVIEW_CANCEL_BTN, lang=ui_lang),
                callback_data=f"admin.calcstruct.cancel:{slug}:{view_lang}",
            ),
        ],
    ])
    await query.edit_message_text(text=text, reply_markup=keyboard)
    return AdminState.CALC_CONTENT_STRUCT_PREVIEW


async def admin_calc_content_struct_save_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calcstruct.save:SLUG:LANG' — commit structure changes.

    Only rows whose visibility/position actually changed are written;
    everything else about each row (identity, title, content, created_at)
    stays untouched.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    st = _struct_pending(context, slug, view_lang)
    if st is None:
        await _land_content_view(query, ui_lang, slug, view_lang)
        return AdminState.CALC_CONTENT_VIEW

    from src.services.calculator_content_service import content_service

    orig: dict = st.get("orig", {})
    updates: list[dict] = []
    for item in st["items"]:
        old_visible, old_position = orig.get(
            item["key"], (item["visible"], item["position"]),
        )
        change: dict = {"section_key": item["key"]}
        if item["visible"] != old_visible:
            change["visible"] = item["visible"]
        if item["position"] != old_position:
            change["position"] = item["position"]
        if len(change) > 1:
            updates.append(change)

    try:
        saved = await content_service.save_structure(slug, view_lang, updates)
    except ValueError as exc:
        logger.warning("structure save rejected for %s/%s: %s", slug, view_lang, exc)
        code = (
            Keys.CALC_STRUCT_ERR_DUP if str(exc) == "dup_position"
            else Keys.CALC_STRUCT_ERR_ROW
        )
        await query.edit_message_text(
            text="\n\n".join([
                _build_struct_text(ui_lang, st),
                t(code, lang=ui_lang),
            ]),
            reply_markup=_build_struct_keyboard(ui_lang, st),
        )
        return AdminState.CALC_CONTENT_STRUCT
    if updates and not saved:
        await query.edit_message_text(
            text="\n\n".join([
                _build_struct_text(ui_lang, st),
                t(Keys.CALC_STRUCT_ERR_ROW, lang=ui_lang),
            ]),
            reply_markup=_build_struct_keyboard(ui_lang, st),
        )
        return AdminState.CALC_CONTENT_STRUCT

    context.user_data.pop(CALCSTRUCT_KEY, None)
    await _land_content_view(
        query, ui_lang, slug, view_lang,
        note=t(Keys.CALC_STRUCT_SAVED, lang=ui_lang),
    )
    return AdminState.CALC_CONTENT_VIEW


async def admin_calc_content_struct_cancel_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calcstruct.cancel:SLUG:LANG' — discard, zero writes."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    context.user_data.pop(CALCSTRUCT_KEY, None)
    await _land_content_view(query, ui_lang, slug, view_lang)
    return AdminState.CALC_CONTENT_VIEW


async def admin_calc_content_struct_route_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Dispatch stale 'admin.calcstruct.*' presses from menu states."""
    data = update.callback_query.data if update.callback_query else ""
    action = data.split(":")[0].rsplit(".", 1)[-1]
    handlers = {
        "up": admin_calc_content_struct_move_callback,
        "down": admin_calc_content_struct_move_callback,
        "vis": admin_calc_content_struct_vis_callback,
        "preview": admin_calc_content_struct_preview_callback,
        "save": admin_calc_content_struct_save_callback,
        "cancel": admin_calc_content_struct_cancel_callback,
    }
    handler = handlers.get(action, admin_calc_content_struct_cancel_callback)
    return await handler(update, context)


def _content_section_name_key(section_key: str):
    """i18n key for a section's human-readable name (or None)."""
    from src.services.calculator_content_service import (
        META_KEY_LABEL,
        META_KEY_TITLE,
        SECTION_ASSESSMENT,
        SECTION_CASE_DATA,
        SECTION_REFERENCES,
        SECTION_RESULTS,
    )

    return {
        META_KEY_TITLE: Keys.CALC_CONTENT_SEC_TITLE,
        META_KEY_LABEL: Keys.CALC_CONTENT_SEC_LABEL,
        SECTION_CASE_DATA: Keys.CALC_CONTENT_SEC_CASE_DATA,
        SECTION_RESULTS: Keys.CALC_CONTENT_SEC_RESULTS,
        SECTION_ASSESSMENT: Keys.CALC_CONTENT_SEC_ASSESSMENT,
        SECTION_REFERENCES: Keys.CALC_CONTENT_SEC_REFERENCES,
    }.get(section_key)


async def admin_calc_content_list_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent' — calculator picker for the content viewer."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    _nav_go(context, "calc_content")

    from src.calculators.registry import ALL_CALCULATORS
    from src.keyboards.calculator import build_name_rows

    items = [
        (calc.name, f"admin.calccontent.calc:{calc.slug}")
        for calc in ALL_CALCULATORS
    ]
    measure_texts = [calc.name for calc in ALL_CALCULATORS]
    keyboard = build_name_rows(items, measure_texts=measure_texts)
    keyboard.append([
        InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_BACK, lang=lang), callback_data="admin.calculators"),
        InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin"),
    ])

    await query.edit_message_text(
        text=t(Keys.CALC_CONTENT_TITLE, lang=lang),
        reply_markup=InlineKeyboardMarkup(keyboard),
    )
    return AdminState.CALC_CONTENT_LIST


async def admin_calc_content_lang_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.calc:SLUG' — language picker (read-only)."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.split(":", 1)[1]

    from src.calculators.registry import get_calculator

    calc = get_calculator(slug)
    if calc is None:
        return await admin_calc_content_list_callback(update, context)

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            t(Keys.CALC_CONTENT_BTN_LANG_EN, lang=lang),
            callback_data=f"admin.calccontent.lang:{slug}:en",
        )],
        [InlineKeyboardButton(
            t(Keys.CALC_CONTENT_BTN_LANG_AR, lang=lang),
            callback_data=f"admin.calccontent.lang:{slug}:ar",
        )],
        [InlineKeyboardButton(
            t(Keys.CALC_CONTENT_BTN_BACK_CALCS, lang=lang),
            callback_data="admin.calccontent",
        )],
        [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=lang), callback_data="admin")],
    ])
    await query.edit_message_text(
        text=t(Keys.CALC_CONTENT_SELECT_LANG, lang=lang, name=calc.name),
        reply_markup=keyboard,
    )
    return AdminState.CALC_CONTENT_LANG


def _content_lang_name(view_lang: str, ui_lang: str) -> str:
    """Localized display name for a content language code."""
    return t(
        Keys.CALC_CONTENT_BTN_LANG_AR if view_lang == "ar" else Keys.CALC_CONTENT_BTN_LANG_EN,
        lang=ui_lang,
    )


def _calc_content_edit_button_row(
    ui_lang: str, slug: str, view_lang: str, has_rows: bool,
):
    """'Edit Content' row for the content-view keyboard (hidden when empty)."""
    if not has_rows:
        return None
    return [InlineKeyboardButton(
        t(Keys.CALC_CONTENT_EDIT_BTN, lang=ui_lang),
        callback_data=f"admin.calccontent.edit:{slug}:{view_lang}",
    )]


def _calc_content_view_keyboard(
    ui_lang: str, slug: str, view_lang: str, has_rows: bool,
) -> InlineKeyboardMarkup:
    """Keyboard for the stored-content screen (viewer + post-edit landing)."""
    rows: list[list[InlineKeyboardButton]] = []
    edit_row = _calc_content_edit_button_row(ui_lang, slug, view_lang, has_rows)
    if edit_row is not None:
        rows.append(edit_row)
        rows.append([InlineKeyboardButton(
            t(Keys.CALC_STRUCT_BTN, lang=ui_lang),
            callback_data=f"admin.calccontent.struct:{slug}:{view_lang}",
        )])
    rows.append([InlineKeyboardButton(
        t(Keys.CALC_CONTENT_BTN_BACK_CALCS, lang=ui_lang),
        callback_data="admin.calccontent",
    )])
    rows.append([
        InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=ui_lang), callback_data="admin"),
    ])
    return InlineKeyboardMarkup(rows)


async def _build_calc_content_view_text(
    slug: str, view_lang: str, ui_lang: str,
) -> tuple[str, bool]:
    """Render stored content; returns ``(text, any_rows_present)``."""
    from src.calculators.registry import get_calculator
    from src.services.calculator_content_service import (
        SECTION_ASSESSMENT,
        SECTION_CASE_DATA,
        SECTION_REFERENCES,
        SECTION_RESULTS,
        VIEWER_SECTION_KEYS,
        content_service,
    )

    calc = get_calculator(slug)
    if calc is None:
        return "", False
    rows = await content_service.fetch_rows(slug, view_lang)
    lang_name = _content_lang_name(view_lang, ui_lang)
    lines: list[str] = [
        t(
            Keys.CALC_CONTENT_VIEW_HEADER,
            lang=ui_lang,
            name=calc.name,
            view_lang=lang_name,
            readonly=t(Keys.CALC_CONTENT_READONLY, lang=ui_lang),
        ),
    ]

    standard_keys = (SECTION_CASE_DATA, SECTION_RESULTS, SECTION_ASSESSMENT, SECTION_REFERENCES)

    if not rows:
        lines.append(t(Keys.CALC_CONTENT_EMPTY, lang=ui_lang))
        for key in ("title", "label", *standard_keys):
            lines.append(t(Keys.CALC_CONTENT_MISSING, lang=ui_lang, section=key))
    else:
        title_row = rows.get("title")
        if title_row is not None:
            lines.append(t(
                Keys.CALC_CONTENT_META,
                lang=ui_lang,
                section=title_row.section_key,
                position=title_row.position,
                visibility=_visibility_label(title_row.visible),
                title=title_row.title or "\u2014",
            ))
        else:
            lines.append(t(Keys.CALC_CONTENT_MISSING, lang=ui_lang, section="title"))

        present = sorted(
            (row for key, row in rows.items() if key in standard_keys),
            key=lambda row: row.position,
        )
        for row in present:
            lines.append(t(
                Keys.CALC_CONTENT_SECTION,
                lang=ui_lang,
                section=row.section_key,
                position=row.position,
                visibility=_visibility_label(row.visible),
                title=row.title or "\u2014",
                content=row.content or "\u2014",
            ))
        present_keys = {row.section_key for row in present}
        for key in standard_keys:
            if key not in present_keys:
                lines.append(t(Keys.CALC_CONTENT_MISSING, lang=ui_lang, section=key))

        lines.append(t(Keys.CALC_CONTENT_LABEL_BLOCK, lang=ui_lang, section="label"))
        label_row = rows.get("label")
        if label_row is not None:
            lines.append(t(
                Keys.CALC_CONTENT_META,
                lang=ui_lang,
                section=label_row.section_key,
                position=label_row.position,
                visibility=_visibility_label(label_row.visible),
                title=label_row.title or "\u2014",
            ))
        else:
            lines.append(t(Keys.CALC_CONTENT_MISSING, lang=ui_lang, section="label"))

        known_keys = set(VIEWER_SECTION_KEYS)
        for key, row in rows.items():
            if key not in known_keys:
                lines.append(t(
                    Keys.CALC_CONTENT_SECTION,
                    lang=ui_lang,
                    section=row.section_key,
                    position=row.position,
                    visibility=_visibility_label(row.visible),
                    title=row.title or "\u2014",
                    content=row.content or "\u2014",
                ))

    return "\n\n".join(lines), bool(rows)


async def admin_calc_content_view_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.lang:SLUG:LANG' \u2014 stored content screen.

    Shows exactly what is stored in ``calculator_contents``; missing rows are
    reported explicitly. Offers the basic editor entry point when rows exist.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    if view_lang not in ("en", "ar"):
        view_lang = "en"

    from src.calculators.registry import get_calculator

    if get_calculator(slug) is None:
        return await admin_calc_content_list_callback(update, context)

    view_text, has_rows = await _build_calc_content_view_text(slug, view_lang, ui_lang)
    await query.edit_message_text(
        text=view_text,
        reply_markup=_calc_content_view_keyboard(ui_lang, slug, view_lang, has_rows),
    )
    return AdminState.CALC_CONTENT_VIEW


async def admin_calc_content_edit_select_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.edit:SLUG:LANG' \u2014 pick a stored row to edit.

    Lists ONLY sections that already have a stored DB row (rows are never
    created by this editor).
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    if view_lang not in ("en", "ar"):
        view_lang = "en"

    from src.calculators.registry import get_calculator
    from src.services.calculator_content_service import (
        VIEWER_SECTION_KEYS,
        content_service,
    )

    calc = get_calculator(slug)
    if calc is None:
        return await admin_calc_content_list_callback(update, context)

    rows = await content_service.fetch_rows(slug, view_lang)
    keyboard_rows: list[list[InlineKeyboardButton]] = []
    for key in VIEWER_SECTION_KEYS:
        if key not in rows:
            continue
        name_key = _content_section_name_key(key)
        label = t(name_key, lang=ui_lang) if name_key else key
        keyboard_rows.append([InlineKeyboardButton(
            label,
            callback_data=f"admin.calccontent.editsec:{slug}:{view_lang}:{key}",
        )])

    has_editable = bool(keyboard_rows)
    keyboard_rows.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=ui_lang),
            callback_data=f"admin.calccontent.lang:{slug}:{view_lang}",
        ),
        InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=ui_lang), callback_data="admin"),
    ])

    text = t(
        Keys.CALC_CONTENT_EDIT_SELECT_TITLE,
        lang=ui_lang,
        name=calc.name,
        view_lang=_content_lang_name(view_lang, ui_lang),
    )
    if not has_editable:
        text += "\n\n" + t(Keys.CALC_CONTENT_EMPTY, lang=ui_lang)
    await query.edit_message_text(text=text, reply_markup=InlineKeyboardMarkup(keyboard_rows))
    return AdminState.CALC_CONTENT_EDIT_SELECT


async def admin_calc_content_edit_section_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.editsec:SLUG:LANG:KEY' \u2014 prompt replacement text."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 4:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang, section = parts

    from src.calculators.registry import get_calculator
    from src.services.calculator_content_service import (
        VIEWER_SECTION_KEYS,
        content_service,
    )

    calc = get_calculator(slug)
    if calc is None or view_lang not in ("en", "ar") or section not in VIEWER_SECTION_KEYS:
        return await admin_calc_content_list_callback(update, context)

    rows = await content_service.fetch_rows(slug, view_lang)
    row = rows.get(section)
    if row is None:
        # Never auto-create rows: report and land back on the content view.
        context.user_data.pop(CALCCONTENT_EDIT_KEY, None)
        err = t(Keys.CALC_CONTENT_ERR_NO_ROW, lang=ui_lang)
        view_text, has_rows = await _build_calc_content_view_text(slug, view_lang, ui_lang)
        await query.edit_message_text(
            text=f"{err}\n\n{view_text}",
            reply_markup=_calc_content_view_keyboard(ui_lang, slug, view_lang, has_rows),
        )
        return AdminState.CALC_CONTENT_VIEW

    current = row.title if section in ("title", "label") else row.content
    name_key = _content_section_name_key(section)

    context.user_data[CALCCONTENT_EDIT_KEY] = {
        "slug": slug,
        "lang": view_lang,
        "section": section,
    }

    header = t(
        Keys.CALC_CONTENT_EDIT_HEADER,
        lang=ui_lang,
        section=t(name_key, lang=ui_lang) if name_key else section,
        name=calc.name,
        view_lang=_content_lang_name(view_lang, ui_lang),
        current=current or "\u2014",
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            t(Keys.CALC_BTN_CANCEL, lang=ui_lang),
            callback_data=f"admin.calccontent.cancel:{slug}:{view_lang}",
        )],
        [InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=ui_lang),
            callback_data=f"admin.calccontent.edit:{slug}:{view_lang}",
        )],
        [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=ui_lang), callback_data="admin")],
    ])
    await query.edit_message_text(text=header, reply_markup=keyboard)
    return AdminState.CALC_CONTENT_EDIT_INPUT


async def admin_calc_content_edit_receive(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Receive the replacement text for the pending section edit.

    Validates statically, stores the DRAFT in ``user_data`` and shows a live
    preview rendered by the real public renderer. Nothing is written until
    the admin presses Save on the preview screen.
    """
    from src.services.calculator_content_service import content_service

    message = update.message
    pending = context.user_data.pop(CALCCONTENT_EDIT_KEY, None)
    ui_lang = _get_user_lang(context)
    incoming = getattr(message, "text", None) if message is not None else None
    if message is None or not incoming or not pending:
        if incoming:
            await message.reply_text(text=t(Keys.CALC_CONTENT_EDIT_CANCELLED, lang=ui_lang))
        return ConversationHandler.END

    slug = pending["slug"]
    lang = pending["lang"]
    section = pending["section"]

    try:
        content_service.validate_content(slug, lang, section, incoming)
    except ValueError as exc:
        err_key = _content_err_key(exc)
        context.user_data[CALCCONTENT_EDIT_KEY] = pending
        await message.reply_text(text=t(err_key, lang=ui_lang))
        return AdminState.CALC_CONTENT_EDIT_INPUT

    pending["text"] = incoming
    context.user_data[CALCCONTENT_EDIT_KEY] = pending
    return await _send_content_preview(update, context, pending)


async def admin_calc_content_edit_cancel_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.cancel:SLUG:LANG' \u2014 discard the pending edit."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 3:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang = parts
    context.user_data.pop(CALCCONTENT_EDIT_KEY, None)

    note = t(Keys.CALC_CONTENT_EDIT_CANCELLED, lang=ui_lang)
    view_text, has_rows = await _build_calc_content_view_text(slug, view_lang, ui_lang)
    await query.edit_message_text(
        text=f"{note}\n\n{view_text}",
        reply_markup=_calc_content_view_keyboard(ui_lang, slug, view_lang, has_rows),
    )
    return AdminState.CALC_CONTENT_VIEW


async def admin_calc_content_preview_save_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.save:SLUG:LANG:SECTION' — commit the draft.

    Re-validates through ``content_service.update_content`` (which pins the
    UPDATE to the exact stored triple), discards the pending draft and lands
    on the read-only content view where the change is immediately visible.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 4:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang, section = parts

    pending = context.user_data.pop(CALCCONTENT_EDIT_KEY, None)
    draft = (pending or {}).get("text")
    stale = (
        not pending
        or not draft
        or pending.get("slug") != slug
        or pending.get("lang") != view_lang
        or pending.get("section") != section
    )

    saved = False
    if not stale:
        from src.services.calculator_content_service import content_service

        try:
            saved = await content_service.update_content(slug, view_lang, section, draft)
        except ValueError:
            saved = False

    if stale:
        note = t(Keys.CALC_CONTENT_EDIT_CANCELLED, lang=ui_lang)
    elif saved:
        note = t(Keys.CALC_CONTENT_SAVED, lang=ui_lang)
    else:
        note = t(Keys.CALC_CONTENT_ERR_NO_ROW, lang=ui_lang)

    view_text, has_rows = await _build_calc_content_view_text(slug, view_lang, ui_lang)
    await query.edit_message_text(
        text=f"{note}\n\n{view_text}",
        reply_markup=_calc_content_view_keyboard(ui_lang, slug, view_lang, has_rows),
    )
    return AdminState.CALC_CONTENT_VIEW


async def admin_calc_content_preview_edit_callback(
    update: Update, context: ContextTypes.DEFAULT_TYPE,
) -> int:
    """Handle 'admin.calccontent.pedit:SLUG:LANG:SECTION' — refine the draft.

    Returns to the edit-input state with the proposed text preserved as the
    starting point; the database stays untouched.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    ui_lang = _get_user_lang(context)
    parts = query.data.split(":")
    if len(parts) != 4:
        return await admin_calc_content_list_callback(update, context)
    _, slug, view_lang, section = parts

    pending = context.user_data.get(CALCCONTENT_EDIT_KEY)
    draft_ok = (
        pending is not None
        and pending.get("text")
        and pending.get("slug") == slug
        and pending.get("lang") == view_lang
        and pending.get("section") == section
    )
    if not draft_ok:
        note = t(Keys.CALC_CONTENT_EDIT_CANCELLED, lang=ui_lang)
        view_text, has_rows = await _build_calc_content_view_text(slug, view_lang, ui_lang)
        await query.edit_message_text(
            text=f"{note}\n\n{view_text}",
            reply_markup=_calc_content_view_keyboard(ui_lang, slug, view_lang, has_rows),
        )
        return AdminState.CALC_CONTENT_VIEW

    from src.calculators.registry import get_calculator

    calc = get_calculator(slug)
    name_key = _content_section_name_key(section)

    header = t(
        Keys.CALC_CONTENT_EDIT_HEADER,
        lang=ui_lang,
        section=t(name_key, lang=ui_lang) if name_key else section,
        name=calc.name,
        view_lang=_content_lang_name(view_lang, ui_lang),
        current=pending["text"],
    )
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(
            t(Keys.CALC_BTN_CANCEL, lang=ui_lang),
            callback_data=f"admin.calccontent.cancel:{slug}:{view_lang}",
        )],
        [InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=ui_lang),
            callback_data=f"admin.calccontent.edit:{slug}:{view_lang}",
        )],
        [InlineKeyboardButton(t(Keys.ADMIN_HOME, lang=ui_lang), callback_data="admin")],
    ])
    await query.edit_message_text(text=header, reply_markup=keyboard)
    return AdminState.CALC_CONTENT_EDIT_INPUT


async def _calc_cover_media(cfg) -> object | None:
    """Load the configured cover Media row for a calculator config, or None."""
    cover_id = getattr(cfg, "cover_media_id", None)
    if not isinstance(cover_id, int) or cover_id <= 0:
        return None
    from sqlalchemy import select
    from src.models.media import Media
    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(Media).where(Media.id == cover_id, Media.is_active.is_(True))
        )
        return result.scalar_one_or_none()


def _build_calc_admin_view(cfg, cover, lang: str) -> tuple[str, InlineKeyboardMarkup]:
    """Build the calculator admin detail text + keyboard, including covers."""
    status = t(Keys.CALC_ADMIN_STATUS_ENABLED, lang=lang) if cfg.enabled else t(Keys.CALC_ADMIN_STATUS_DISABLED, lang=lang)
    text = t(Keys.CALC_ADMIN_VIEW, lang=lang, name=cfg.name, slug=cfg.calculator_slug, desc=cfg.description, label=cfg.result_label, unit=cfg.result_unit, status=status, order=cfg.display_order)

    if cover is not None:
        cover_name = cover.original_filename or cover.file_name or cover.title
        text += "\n" + t(Keys.CALC_ADMIN_COVER_LINK, lang=lang, name=cover_name)
    else:
        text += "\n" + t(Keys.CALC_ADMIN_COVER_NONE, lang=lang)

    rows: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                t(Keys.CALC_BTN_DISABLE, lang=lang) if cfg.enabled else t(Keys.CALC_BTN_ENABLE, lang=lang),
                callback_data=f"admin.calc.toggle:{cfg.calculator_slug}",
            ),
            InlineKeyboardButton(t(Keys.CALC_BTN_EDIT, lang=lang), callback_data=f"admin.calc.edit:{cfg.calculator_slug}"),
        ],
        [
            InlineKeyboardButton(t(Keys.ADMIN_CALCS_REORDER, lang=lang), callback_data="admin.calc.reorder"),
        ],
    ]
    if cover is not None:
        rows.append([
            InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_COVER_PREVIEW, lang=lang), callback_data=f"admin.calc.coverprev:{cfg.calculator_slug}"),
            InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_COVER_REMOVE, lang=lang), callback_data=f"admin.calc.coverrm:{cfg.calculator_slug}"),
        ])
    rows.append([
        InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_COVER_SET, lang=lang), callback_data=f"admin.calc.cover:{cfg.calculator_slug}"),
    ])
    rows.append([
        InlineKeyboardButton(t(Keys.CALC_BTN_DELETE, lang=lang), callback_data=f"admin.calc.del:{cfg.calculator_slug}"),
    ])
    rows.append([
        InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_BACK, lang=lang), callback_data="admin.calculators"),
    ])
    return text, InlineKeyboardMarkup(rows)


async def admin_calc_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.view:SLUG' — show calculator detail."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.replace("admin.calc.view:", "")

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        cfg = result.scalar_one_or_none()

    if not cfg:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_VIEW_NOT_FOUND, lang=lang))
        return AdminState.MAIN_MENU

    cover = await _calc_cover_media(cfg)
    text, keyboard = _build_calc_admin_view(cfg, cover, lang)
    await query.edit_message_text(text=text, reply_markup=keyboard)
    return AdminState.CALC_LIST


async def admin_calc_cover_set(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.cover:SLUG' — ask for a cover photo to upload."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.replace("admin.calc.cover:", "")

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )).scalar_one_or_none()

    if not cfg:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_VIEW_NOT_FOUND, lang=lang))
        return AdminState.CALC_LIST

    context.user_data["calc_cover_slug"] = slug
    text = t(Keys.CALC_ADMIN_COVER_PROMPT, lang=lang, name=cfg.name)
    await query.edit_message_text(
        text=text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_BACK, lang=lang), callback_data="admin.calculators")],
        ]),
    )
    return AdminState.CALC_COVER_UPLOAD


async def admin_calc_cover_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle a photo upload — download, store and save as the calculator cover."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    slug = context.user_data.get("calc_cover_slug")

    if not slug:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    if not update.message.photo:
        await update.message.reply_text(text=t(Keys.CALC_ADMIN_COVER_LOAD_FAILED, lang=lang))
        return AdminState.CALC_COVER_UPLOAD

    from src.config import settings
    photo = update.message.photo[-1]
    file_id = photo.file_id
    original_filename = f"photo_{(getattr(photo, 'file_unique_id', '') or 'cover')}.jpg"
    mime_type = "image/jpeg"

    max_bytes = settings.media_max_size_mb * 1024 * 1024
    size = getattr(photo, "file_size", None)
    if size and size > max_bytes:
        size_mb = f"{size / (1024 * 1024):.1f}"
        await update.message.reply_text(text=t(
            Keys.EDITOR_MEDIA_TOO_LARGE, lang=lang,
            size=f"{size_mb} MB", max_size=settings.media_max_size_mb,
        ))
        return AdminState.CALC_COVER_UPLOAD

    from src.repositories.media_repository import MediaRepository
    from src.services.media_service import MediaService

    user_id = update.effective_user.id
    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            admin_user = await AdminRepository(session).get_user_by_telegram_id(user_id)
            uploaded_by = admin_user.id if admin_user else None

            media_id = await media_svc.download_from_telegram(
                context.bot,
                file_id,
                original_filename=original_filename,
                mime_type=mime_type,
                uploaded_by=uploaded_by,
            )

            from sqlalchemy import select
            from src.models.calculator_config import CalculatorConfig
            cfg = (await session.execute(
                select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
            )).scalar_one_or_none()
            if not cfg:
                await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
                return ConversationHandler.END
            cfg.cover_media_id = media_id
            await session.commit()
    except Exception:
        logger.exception("Error saving calculator cover image for %s", slug)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return AdminState.CALC_COVER_UPLOAD

    # Reload config and re-render the admin view with the saved cover.
    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig
    async with database_engine.async_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )).scalar_one_or_none()
    cover = await _calc_cover_media(cfg) if cfg else None
    if cfg:
        text, keyboard = _build_calc_admin_view(cfg, cover, lang)
        await update.message.reply_text(text=text, reply_markup=keyboard)
    else:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
    return AdminState.CALC_LIST


async def admin_calc_cover_remove(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.coverrm:SLUG' — remove the configured cover image."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.replace("admin.calc.coverrm:", "")

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )).scalar_one_or_none()
        if cfg:
            cfg.cover_media_id = None
            await session.commit()

    if not cfg:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_VIEW_NOT_FOUND, lang=lang))
        return AdminState.CALC_LIST

    text, keyboard = _build_calc_admin_view(cfg, None, lang)
    await query.edit_message_text(text=text, reply_markup=keyboard)
    return AdminState.CALC_LIST


async def admin_calc_cover_preview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.coverprev:SLUG' — send the current cover image."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.replace("admin.calc.coverprev:", "")

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        cfg = (await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )).scalar_one_or_none()
    if not cfg:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_VIEW_NOT_FOUND, lang=lang))
        return AdminState.CALC_LIST

    cover = await _calc_cover_media(cfg)
    if cover is None:
        await query.answer(text=t(Keys.CALC_ADMIN_COVER_NONE, lang=lang), show_alert=True)
        return AdminState.CALC_LIST

    from src.services.media_service import resolve_image_input
    kind, value = resolve_image_input(cover)
    if kind == "none":
        await query.answer(text=t(Keys.CALC_ADMIN_COVER_LOAD_FAILED, lang=lang), show_alert=True)
        return AdminState.CALC_LIST

    try:
        if kind == "file_id":
            await context.bot.send_photo(
                chat_id=query.message.chat.id, photo=value, caption=cfg.name,
            )
        else:
            from pathlib import Path
            with Path(value).open("rb") as photo_file:
                await context.bot.send_photo(
                    chat_id=query.message.chat.id, photo=photo_file, caption=cfg.name,
                )
    except Exception:
        logger.exception("Failed to send calculator cover preview for %s", slug)
        await query.answer(text=t(Keys.CALC_ADMIN_COVER_LOAD_FAILED, lang=lang), show_alert=True)
    return AdminState.CALC_LIST


async def admin_calc_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.toggle:SLUG' — toggle calculator enabled/disabled."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    slug = query.data.replace("admin.calc.toggle:", "")

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        cfg = result.scalar_one_or_none()
        if cfg:
            cfg.enabled = not cfg.enabled
            await session.commit()

    # Return to the list
    return await admin_calculators_callback(update, context)


async def admin_calc_order_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.order:SLUG:ACTION' — move calculator up/down."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    parts = query.data.replace("admin.calc.order:", "").split(":")
    if len(parts) != 2:
        return ConversationHandler.END

    slug, action = parts

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).order_by(CalculatorConfig.display_order)
        )
        configs = list(result.scalars().all())

        for i, cfg in enumerate(configs):
            if cfg.calculator_slug == slug:
                if action == "up" and i > 0:
                    configs[i].display_order, configs[i - 1].display_order = (
                        configs[i - 1].display_order,
                        configs[i].display_order,
                    )
                elif action == "down" and i < len(configs) - 1:
                    configs[i].display_order, configs[i + 1].display_order = (
                        configs[i + 1].display_order,
                        configs[i].display_order,
                    )
                break

        await session.commit()

    # Refresh the list
    return await admin_calculators_callback(update, context)


async def admin_calc_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.add' — start add calculator wizard, ask to select implementation."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    context.user_data["calc_new"] = {}
    lang = _get_user_lang(context)

    from src.calculators.registry import ALL_CALCULATORS
    from src.keyboards.calculator import build_name_rows

    items = [(c.name, f"admin.calc.add.calc:{c.slug}") for c in ALL_CALCULATORS]
    buttons = build_name_rows(items)
    cancel_row = InlineKeyboardButton(
        t(Keys.CALC_BTN_CANCEL, lang=lang), callback_data="admin.calculators"
    )
    buttons.append([cancel_row])

    await query.edit_message_text(
        text=t(Keys.CALC_ADMIN_ADD_TITLE, lang=lang),
        reply_markup=InlineKeyboardMarkup(buttons),
    )
    return AdminState.CALC_ADD_NAME


async def admin_calc_add_calc_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.add.calc:SLUG' — calculation selected, ask for display name."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    slug = query.data.replace("admin.calc.add.calc:", "")

    from src.calculators.registry import ALL_CALCULATORS
    calc_def = None
    for c in ALL_CALCULATORS:
        if c.slug == slug:
            calc_def = c
            break

    if not calc_def:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_ADD_UNKNOWN, lang=lang))
        return AdminState.MAIN_MENU

    context.user_data["calc_new"] = {"calculator_slug": slug}

    await query.edit_message_text(
        text=t(Keys.CALC_ADMIN_ADD_NAME, lang=lang, calc=calc_def.name),
    )
    return AdminState.CALC_ADD_DESC


async def admin_calc_add_name_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive calculator display name, ask for description."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    new_calc = context.user_data.get("calc_new", {})
    slug = new_calc.get("calculator_slug", "")

    from src.calculators.registry import ALL_CALCULATORS
    calc_def = None
    for c in ALL_CALCULATORS:
        if c.slug == slug:
            calc_def = c
            break

    name = update.message.text.strip() if update.message.text.strip() else (calc_def.name if calc_def else slug)
    new_calc["name"] = name

    await update.message.reply_text(t(Keys.CALC_ADMIN_ADD_DESC, lang=lang))
    return AdminState.CALC_ADD_INPUTS


async def admin_calc_add_desc_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive calculator description, ask for result label."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    new_calc = context.user_data.get("calc_new", {})
    slug = new_calc.get("calculator_slug", "")

    from src.calculators.registry import ALL_CALCULATORS
    calc_def = None
    for c in ALL_CALCULATORS:
        if c.slug == slug:
            calc_def = c
            break

    desc = update.message.text.strip() if update.message.text.strip() else (calc_def.description if calc_def else "")
    new_calc["description"] = desc

    await update.message.reply_text(t(Keys.CALC_ADMIN_ADD_RESULT_LABEL, lang=lang))
    return AdminState.CALC_ADD_RESULT


async def admin_calc_add_result_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive result label, ask for result unit."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    label = update.message.text.strip()
    context.user_data.setdefault("calc_new", {})["result_label"] = label
    await update.message.reply_text(t(Keys.CALC_ADMIN_ADD_RESULT_UNIT, lang=lang))
    return AdminState.CALC_ADD_INPUTS


async def admin_calc_add_unit_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive result unit, show confirmation."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    unit = update.message.text.strip()
    new_calc = context.user_data.get("calc_new", {})
    new_calc["result_unit"] = unit

    slug = new_calc.get("calculator_slug", "")
    from src.calculators.registry import ALL_CALCULATORS
    calc_def = None
    for c in ALL_CALCULATORS:
        if c.slug == slug:
            calc_def = c
            break

    text = t(Keys.CALC_ADMIN_ADD_REVIEW, lang=lang, name=new_calc['name'], desc=new_calc.get('description', ''), calc=calc_def.name if calc_def else slug, label=new_calc['result_label'], unit=unit)

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(t(Keys.CALC_BTN_SAVE, lang=lang), callback_data="admin.calc.add.save"),
            InlineKeyboardButton(t(Keys.CALC_BTN_CANCEL, lang=lang), callback_data="admin.calculators"),
        ],
    ])
    await update.message.reply_text(text=text, reply_markup=keyboard)
    return AdminState.CALC_ADD_CONFIRM


async def admin_calc_add_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.add.save' — save the new calculator."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    new_calc = context.user_data.get("calc_new", {})
    if not new_calc or not new_calc.get("calculator_slug"):
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_ADD_NO_DATA, lang=lang))
        return AdminState.MAIN_MENU

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        # Check for duplicate
        result = await session.execute(
            select(CalculatorConfig).where(
                CalculatorConfig.calculator_slug == new_calc["calculator_slug"]
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            await query.edit_message_text(
                text=t(Keys.CALC_ADMIN_ADD_DUPLICATE, lang=lang, slug=new_calc['calculator_slug'])
            )
            return AdminState.MAIN_MENU

        # Get max display_order
        result = await session.execute(
            select(CalculatorConfig).order_by(CalculatorConfig.display_order.desc())
        )
        last = result.scalars().first()
        next_order = (last.display_order + 10) if last else 10

        cfg = CalculatorConfig(
            calculator_slug=new_calc["calculator_slug"],
            name=new_calc["name"],
            description=new_calc.get("description", ""),
            result_label=new_calc.get("result_label", "Result"),
            result_unit=new_calc.get("result_unit", ""),
            enabled=True,
            display_order=next_order,
            inputs_json="[]",
        )
        session.add(cfg)
        await session.commit()

    context.user_data.pop("calc_new", None)
    await query.edit_message_text(text=t(Keys.CALC_ADMIN_ADD_SAVED, lang=lang, name=new_calc['name']))
    return await admin_calculators_callback(update, context)


async def admin_calc_edit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.edit:SLUG' — show edit options for a calculator."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    slug = query.data.replace("admin.calc.edit:", "")
    lang = _get_user_lang(context)

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        cfg = result.scalar_one_or_none()

    if not cfg:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_VIEW_NOT_FOUND, lang=lang))
        return AdminState.MAIN_MENU

    context.user_data["calc_edit_slug"] = slug

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(f"Name: {cfg.name}", callback_data=f"admin.calc.editfield:{slug}:name")],
        [InlineKeyboardButton(f"Description: {cfg.description[:30]}...", callback_data=f"admin.calc.editfield:{slug}:description")],
        [InlineKeyboardButton(f"Result Label: {cfg.result_label}", callback_data=f"admin.calc.editfield:{slug}:result_label")],
        [InlineKeyboardButton(f"Result Unit: {cfg.result_unit}", callback_data=f"admin.calc.editfield:{slug}:result_unit")],
        [InlineKeyboardButton(t(Keys.CALC_ADMIN_BTN_BACK, lang=lang), callback_data=f"admin.calc.view:{slug}")],
    ])

    await query.edit_message_text(
        text=f"{t(Keys.CALC_BTN_EDIT, lang=lang)}: {cfg.name}\n\nSelect field to edit:",
        reply_markup=keyboard,
    )
    return AdminState.CALC_EDIT_SELECT


async def admin_calc_edit_field_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.editfield:SLUG:FIELD' — prompt for new value."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    parts = query.data.replace("admin.calc.editfield:", "").split(":", 1)
    if len(parts) != 2:
        return ConversationHandler.END

    slug, field = parts
    context.user_data["calc_edit_slug"] = slug
    context.user_data["calc_edit_field"] = field

    await query.edit_message_text(text=f"Enter new value for {field}:")
    return AdminState.CALC_EDIT_FIELD


async def admin_calc_edit_field_received(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive new field value and update."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    slug = context.user_data.get("calc_edit_slug", "")
    field = context.user_data.get("calc_edit_field", "")
    new_value = update.message.text.strip()

    if not slug or not field:
        await update.message.reply_text("Session expired.")
        return AdminState.MAIN_MENU

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        cfg = result.scalar_one_or_none()
        if cfg:
            setattr(cfg, field, new_value)
            await session.commit()

    await update.message.reply_text(f"Updated {field}.")

    # Return to the calculator view
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("View Calculator", callback_data=f"admin.calc.view:{slug}")],
        [InlineKeyboardButton("Back to List", callback_data="admin.calculators")],
    ])
    await update.message.reply_text("Calculator updated.", reply_markup=keyboard)
    return AdminState.CALC_LIST


async def admin_calc_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.del:SLUG' — confirm deletion."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.replace("admin.calc.del:", "")

    from sqlalchemy import select
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        cfg = result.scalar_one_or_none()

    if not cfg:
        await query.edit_message_text(text=t(Keys.CALC_ADMIN_VIEW_NOT_FOUND, lang=lang))
        return AdminState.MAIN_MENU

    context.user_data["calc_delete_slug"] = slug
    text = f"Delete calculator '{cfg.name}'?\n\nThis will only remove the admin configuration. The underlying formula implementation is not affected."
    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(t(Keys.CALC_BTN_DELETE, lang=lang), callback_data=f"admin.calc.delconfirm:{slug}"),
            InlineKeyboardButton(t(Keys.CALC_BTN_CANCEL, lang=lang), callback_data=f"admin.calc.view:{slug}"),
        ],
    ])
    await query.edit_message_text(text=text, reply_markup=keyboard)
    return AdminState.CALC_DELETE_CONFIRM


async def admin_calc_delete_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.delconfirm:SLUG' — execute deletion."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    slug = query.data.replace("admin.calc.delconfirm:", "")

    from sqlalchemy import select, delete as sa_delete
    from src.models.calculator_config import CalculatorConfig

    async with database_engine.async_session_factory() as session:
        await session.execute(
            sa_delete(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        await session.commit()

    await query.edit_message_text(text="Calculator deleted.")
    return await admin_calculators_callback(update, context)


# ── Placeholder handlers for other admin sections ─────────────────────


async def admin_placeholder_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Generic placeholder for unimplemented admin sections."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    section = query.data.replace("admin.", "").replace(".", "_")
    feature_names = {
        "media": "Media Library",
        "mcq": "MCQ Management",
        "mcq_add": "Add Question",
        "mcq_exams": "Exam Management",
        "references": "References",
        "users": "Users",
        "statistics": "Statistics",
        "settings": "Settings",
        "calculators": "Medical Calculators",
    }

    feature = feature_names.get(section, section)
    text = t(Keys.PLACEHOLDER_COMING_SOON, lang=lang, feature=feature)

    context.user_data[ADMIN_PLACEHOLDER_KEY] = section
    _nav_go(context, "placeholder")

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
    ])
    await query.edit_message_text(
        text=text,
        parse_mode="Markdown",
        reply_markup=keyboard,
    )
    return AdminState.MAIN_MENU


async def _render_admin_area_menu(update, context, area: str):
    """Render one of the six main admin areas using the nav stack."""
    query = update.callback_query
    lang = _get_user_lang(context)
    if area == "content":
        text = t(Keys.ADMIN_NAV_CONTENT_TITLE, lang=lang)
        kb = get_admin_content_sections_keyboard(lang=lang)
    elif area == "calculators":
        return await admin_calculators_callback(update, context)
    elif area == "tests":
        text = t(Keys.ADMIN_NAV_TESTS_TITLE, lang=lang)
        kb = get_admin_tests_keyboard(lang=lang)
    elif area == "gallery":
        text = t(Keys.ADMIN_NAV_GALLERY_TITLE, lang=lang)
        kb = get_admin_gallery_keyboard(lang=lang)
    elif area == "users":
        text = t(Keys.ADMIN_NAV_USERS_TITLE, lang=lang)
        kb = get_admin_users_keyboard(lang=lang)
    elif area == "search":
        context.user_data.pop(ADMIN_SEARCH_QUERY_KEY, None)
        text = t(Keys.ADMIN_NAV_SEARCH_TITLE, lang=lang)
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.ADMIN_SEARCH_PROMPT, lang=lang), callback_data="admin.area.search.go")],
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
        ])
    else:
        text = t(Keys.ADMIN_MENU_TITLE, lang=lang)
        kb = get_admin_main_keyboard(lang=lang)
    _nav_go(context, f"area_{area}")
    if query:
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    return AdminState.MAIN_MENU


async def admin_area_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.area:NAME' — render one of the six main admin areas."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    _clear_text_routing_flags(context)
    area = query.data.replace("admin.area:", "").split(":")[0]
    return await _render_admin_area_menu(update, context, area)


async def admin_section_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.section:SLUG' — a content section within the CONTENT area."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    slug = query.data.replace("admin.section:", "")

    if slug == "airway":
        from src.handlers.content_tree import tree_admin_callback as _tree_admin_callback

        await _tree_admin_callback(update, context)
        _nav_go(context, "tree_admin")
        return AdminState.MAIN_MENU
    if slug == "drugs":
        text = t(Keys.ADMIN_DRUGS_TITLE, lang=lang)
        kb = get_admin_drugs_keyboard(lang=lang)
        _nav_go(context, "drugs_menu")
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
        return AdminState.MAIN_MENU
    # Other topic-based sections reuse the generic topic editor.
    return await _render_admin_area_menu(update, context, "content")


async def admin_drugs_add_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.drugs.add' — start adding a topic to the drugs module."""
    return await add_topic_start(update, context)


async def admin_drugs_manage_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.drugs.manage' — list drug topics for management."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    module = None
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        module = await service.get_module_by_slug("drugs")
    if not module:
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_drugs_keyboard(lang=lang),
        )
        return AdminState.MAIN_MENU
    return await _render_topic_list(update, context, 0, "module", module.id)


# ── Generic SWAP reorder engine ───────────────────────────────────────


async def _load_order_items(kind: str, ref: int | None, module_id: int | None = None):
    """Return a list of (entity_id, label) in current display order for a reorder kind.

    Ordering is deterministic: (display_order, id) so that items sharing the
    same display_order still resolve to a stable, sortable sequence.
    """
    from sqlalchemy import select

    if kind == "calc":
        from src.models.calculator_config import CalculatorConfig
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(CalculatorConfig).order_by(
                    CalculatorConfig.display_order.asc(), CalculatorConfig.calculator_slug.asc()
                )
            )
            return [(c.calculator_slug, c.name) for c in result.scalars().all()]
    if kind == "tree_node":
        from src.models.content_node import ContentNode
        async with database_engine.async_session_factory() as session:
            if ref in (None, 0):
                query_filter = (
                    ContentNode.module_id == module_id,
                    ContentNode.node_type == "section",
                    ContentNode.parent_id.is_(None),
                )
            else:
                query_filter = (ContentNode.parent_id == ref,)
            result = await session.execute(
                select(ContentNode).where(*query_filter).order_by(
                    ContentNode.display_order.asc(), ContentNode.id.asc()
                )
            )
            return [(n.id, n.title) for n in result.scalars().all()]
    if kind == "topic":
        from src.models.topic import Topic
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(Topic).where(Topic.module_id == ref).order_by(
                    Topic.display_order.asc(), Topic.id.asc()
                )
            )
            return [(t.id, t.title) for t in result.scalars().all()]
    if kind == "tree_page":
        from src.models.content_node_page import ContentNodePage
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(ContentNodePage)
                .where(ContentNodePage.content_node_id == ref)
                .order_by(ContentNodePage.display_order.asc(), ContentNodePage.id.asc())
            )
        return [
            (p.id, f"[Page {index + 1}]")
            for index, p in enumerate(result.scalars().all())
        ]
    return []


async def _swap_order_items(kind: str, id_a, id_b, ref: int | None, module_id: int | None = None) -> None:
    """Perform a SWAP between two items for the given reorder kind.

    Position-based: the two items exchange places in the current order and the
    whole sequence is renumbered to compact display_order values (0..n-1).
    This works even when items share display_order values.
    """
    items = await _load_order_items(kind, ref, module_id)
    ids = [item[0] for item in items]
    # Callback data always carries string ids, but the int-backed kinds
    # (tree_node / topic) load integer ids from the DB.
    # Compare via string forms so those matches work, while still swapping the
    # real (typed) ids below so the DB update writes to the correct rows.
    key_ids = [str(i) for i in ids]
    a_key, b_key = str(id_a), str(id_b)
    if a_key not in key_ids or b_key not in key_ids or a_key == b_key:
        return
    ia, ib = key_ids.index(a_key), key_ids.index(b_key)
    ids[ia], ids[ib] = ids[ib], ids[ia]

    from sqlalchemy import select
    async with database_engine.async_session_factory() as session:
        if kind == "calc":
            from src.models.calculator_config import CalculatorConfig
            result = await session.execute(select(CalculatorConfig))
            rows = {c.calculator_slug: c for c in result.scalars().all()}
            for index, entity_id in enumerate(ids):
                rows[entity_id].display_order = index
        elif kind == "tree_node":
            from src.models.content_node import ContentNode
            if ref in (None, 0):
                result = await session.execute(
                    select(ContentNode).where(
                        ContentNode.module_id == module_id,
                        ContentNode.node_type == "section",
                        ContentNode.parent_id.is_(None),
                    )
                )
            else:
                result = await session.execute(
                    select(ContentNode).where(ContentNode.parent_id == ref)
                )
            rows = {r.id: r for r in result.scalars().all()}
            for index, entity_id in enumerate(ids):
                rows[entity_id].display_order = index
        elif kind == "topic":
            from src.models.topic import Topic
            result = await session.execute(select(Topic).where(Topic.module_id == ref))
            rows = {r.id: r for r in result.scalars().all()}
            for index, entity_id in enumerate(ids):
                rows[entity_id].display_order = index
        elif kind == "tree_page":
            from src.models.content_node_page import ContentNodePage
            result = await session.execute(
                select(ContentNodePage).where(ContentNodePage.content_node_id == ref)
            )
            rows = {r.id: r for r in result.scalars().all()}
            for index, entity_id in enumerate(ids):
                rows[entity_id].display_order = index
        await session.commit()


async def admin_reorder_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.reorder.start:KIND:REF' — begin a SWAP reorder flow."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.reorder.start:", "").split(":")
    kind = parts[0]
    ref = int(parts[1]) if len(parts) > 1 and parts[1] != "" else None
    context.user_data["admin_reorder"] = {
        "kind": kind,
        "ref": ref,
        "module_id": context.user_data.get("tree_module_id"),
        "a_id": None,
        "back": "admin.back",
    }
    items = await _load_order_items(kind, ref, module_id=context.user_data["admin_reorder"]["module_id"])
    kb = get_admin_reorder_keyboard(items, kind, context.user_data["admin_reorder"]["back"], lang=lang)
    await query.edit_message_text(
        text=t(Keys.ADMIN_REORDER_TITLE, lang=lang),
        parse_mode="Markdown",
        reply_markup=kb,
    )
    return AdminState.MAIN_MENU


async def admin_reorder_pick_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.reorder.pick:KIND:ID' — pick item A, then item B to swap."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    reorder = context.user_data.get("admin_reorder")
    if not reorder:
        return AdminState.MAIN_MENU
    parts = query.data.replace("admin.reorder.pick:", "").split(":")
    kind = parts[0]
    entity_id = parts[1]
    ref = reorder.get("ref")
    module_id = reorder.get("module_id")

    if reorder.get("a_id") is None:
        reorder["a_id"] = entity_id
        context.user_data["admin_reorder"] = reorder
        items = await _load_order_items(kind, ref, module_id)
        labels = dict(items)
        a_label = labels.get(entity_id, entity_id)
        kb = get_admin_reorder_keyboard(items, kind, reorder.get("back") or "admin.back", lang=lang)
        await query.edit_message_text(
            text=t(Keys.ADMIN_REORDER_PROMPT_A, lang=lang, a=a_label),
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return AdminState.MAIN_MENU

    # Second selection → swap
    a_id = reorder.get("a_id")
    if entity_id == a_id:
        await query.answer(text=t(Keys.ADMIN_REORDER_SELECTED, lang=lang), show_alert=True)
        return AdminState.MAIN_MENU
    await _swap_order_items(kind, a_id, entity_id, ref, module_id)
    back_cb = reorder.get("back") or "admin.back"
    context.user_data.pop("admin_reorder", None)
    await query.edit_message_text(
        text=t(Keys.ADMIN_REORDER_SWAPPED, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data=back_cb)]
        ]),
    )
    return AdminState.MAIN_MENU


# ── Medical Calculators area (SWAP reorder) ────────────────────────────


async def admin_calc_reorder_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.calc.reorder' — begin SWAP reorder of calculators."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    reorder = {"kind": "calc", "ref": None, "a_id": None, "back": "admin.calculators"}
    context.user_data["admin_reorder"] = reorder
    items = await _load_order_items("calc", None)
    kb = get_admin_reorder_keyboard(items, "calc", "admin.calculators", lang=lang)
    await query.edit_message_text(
        text=t(Keys.ADMIN_REORDER_TITLE, lang=lang),
        parse_mode="Markdown",
        reply_markup=kb,
    )
    return AdminState.MAIN_MENU


# ── Tests area ─────────────────────────────────────────────────────────


async def _render_section_topic_picker(update, context, mode: str):
    """Show a Section (module) picker for the TESTS/GALLERY area."""
    query = update.callback_query
    lang = _get_user_lang(context)
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        modules = await service.get_active_modules()
    context.user_data["admin_pick_mode"] = mode
    rows = [
        [InlineKeyboardButton(m.display_name, callback_data=f"admin.picksec:{m.id}:{mode}")]
        for m in modules
    ]
    rows.append([InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")])
    kb = InlineKeyboardMarkup(rows)
    title = t(Keys.ADMIN_TESTS_PROMPT_SECTION, lang=lang) if mode.startswith("test") else t(
        Keys.ADMIN_GALLERY_PROMPT_SECTION, lang=lang
    )
    if query:
        await query.edit_message_text(text=title, parse_mode="Markdown", reply_markup=kb)
    return AdminState.MAIN_MENU


async def admin_tests_add_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.tests.add' — Section → Topic navigation (editor is out of scope)."""
    return await _render_section_topic_picker(update, context, "test_add")


async def admin_tests_manage_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.tests.manage' — Section → Topic → Tests navigation."""
    return await _render_section_topic_picker(update, context, "test_manage")


async def admin_picksec_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.picksec:SECTION_ID:MODE' — show topics of a section."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.picksec:", "").split(":")
    if len(parts) != 2:
        return AdminState.MAIN_MENU
    module_id, mode = int(parts[0]), parts[1]
    context.user_data["admin_pick_module"] = module_id
    context.user_data["admin_pick_mode"] = mode
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        topics = await service.get_topics_for_module(module_id)
    if not topics:
        await query.edit_message_text(
            text=t(Keys.ADMIN_TESTS_NO_TOPICS, lang=lang),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
            ]),
        )
        return AdminState.MAIN_MENU
    rows = [
        [InlineKeyboardButton(tp.title, callback_data=f"admin.picktopic:{tp.id}:{mode}")]
        for tp in topics
    ]
    rows.append([InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")])
    await query.edit_message_text(
        text=t(Keys.ADMIN_TESTS_PROMPT_TOPIC, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


async def admin_picktopic_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.picktopic:TOPIC_ID:MODE' — terminal navigation for tests/gallery.

    For tests: list existing tests and route to the topic editor's MCQ section.
    For gallery: route to the topic's media (gallery) management.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.picktopic:", "").split(":")
    if len(parts) != 2:
        return AdminState.MAIN_MENU
    topic_id, mode = int(parts[0]), parts[1]
    context.user_data["admin_pick_topic"] = topic_id

    if mode in ("test_add", "test_manage"):
        # The Test editor is out of scope; jump into the existing topic
        # editor focused on its MCQ section (the editor is reachable via
        # the 'proto.edit' entry point and guards admin access itself).
        rows = [
            [InlineKeyboardButton(
                t(Keys.ADMIN_CONTENT_EDIT_SECTION, lang=lang),
                callback_data=f"proto.edit:{topic_id}:mcqs",
            )],
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
        ]
        await query.edit_message_text(
            text=t(Keys.ADMIN_TESTS_MANAGE_TITLE, lang=lang),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return AdminState.MAIN_MENU
    if mode.startswith("gallery"):
        rows = [
            [InlineKeyboardButton(
                t(Keys.ADMIN_GALLERY_PREVIEW, lang=lang),
                callback_data=f"proto.edit:{topic_id}:media",
            )],
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")],
        ]
        await query.edit_message_text(
            text=t(Keys.ADMIN_GALLERY_TITLE, lang=lang),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return AdminState.MAIN_MENU
    return AdminState.MAIN_MENU


async def admin_gallery_add_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gallery.add' — Section → Topic → upload flow."""
    return await gallery_handlers.admin_gallery_add_callback(update, context)


async def admin_gallery_manage_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gallery.manage' — Section → Topic → manage flow."""
    return await gallery_handlers.admin_gallery_manage_callback(update, context)


# ── Users area ─────────────────────────────────────────────────────────


async def admin_users_all_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.users.all' — show all users."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        users = await service.list_users(limit=50)
    if not users:
        await query.edit_message_text(
            text=t(Keys.ADMIN_USERS_EMPTY, lang=lang),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
            ]),
        )
        return AdminState.MAIN_MENU
    rows = [
        [InlineKeyboardButton(u.display_name, callback_data=f"admin.userinfo:{u.id}")]
        for u in users
    ]
    rows.append([InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")])
    await query.edit_message_text(
        text=t(Keys.ADMIN_USERS_TITLE, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


async def admin_users_search_start_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.users.search' — prompt for a search query."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    context.user_data["admin_search_users_query"] = True
    await query.edit_message_text(
        text=t(Keys.ADMIN_USERS_PROMPT_SEARCH, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
        ]),
    )
    return AdminState.MAIN_MENU


async def admin_text_router(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Route incoming text messages in MAIN_MENU to the active text flow.

    MAIN_MENU holds two text-driven flows — Users search (flag
    ``admin_search_users_query``) and the Search area (flag
    ``admin_area_search_query``). pt-b's ConversationHandler selects exactly
    ONE MessageHandler for a state, so these must share a single router that
    dispatches on whichever flag was armed; otherwise the first (Users) handler
    always wins and swallows the Search-area query.

    The admin conversation stays in MAIN_MENU while the admin uses the Content
    Tree CMS (its callbacks are global and do not move the admin state), so this
    router is also selected for tree pending text entry (e.g. the "Add Topic"
    topic-name prompt). When ``tree_pending`` is armed we must hand the text
    to the tree handler, otherwise the topic name is silently swallowed.
    """
    from src.states.tree import TreePending as _TreePending
    from src.handlers.content_tree import tree_pending_message as _tree_pending_message

    if context.user_data.get("tree_pending") not in (None, _TreePending.NONE):
        await _tree_pending_message(update, context)
        return AdminState.MAIN_MENU
    if context.user_data.get("admin_search_users_query", False):
        return await _receive_users_search_query(update, context)
    if context.user_data.get("admin_area_search_query", False):
        return await _receive_area_search_query(update, context)
    return AdminState.MAIN_MENU


async def _receive_users_search_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive a message containing a user search query."""
    context.user_data.pop("admin_search_users_query", None)
    if not update.message or not update.message.text:
        return AdminState.MAIN_MENU
    lang = _get_user_lang(context)
    query_text = update.message.text.strip()
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        users = await service.search_users(query_text)
    if not users:
        await update.message.reply_text(
            text=t(Keys.ADMIN_USERS_EMPTY, lang=lang),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
            ]),
        )
        return AdminState.MAIN_MENU
    rows = [
        [InlineKeyboardButton(u.display_name, callback_data=f"admin.userinfo:{u.id}")]
        for u in users
    ]
    rows.append([InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")])
    await update.message.reply_text(
        text=t(Keys.ADMIN_USERS_SEARCH, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


async def admin_userinfo_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.userinfo:USER_ID' — show user info + activity."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    user_id = int(query.data.replace("admin.userinfo:", ""))
    async with database_engine.async_session_factory() as session:
        from sqlalchemy import select as sa_select
        from sqlalchemy.orm import selectinload
        from src.models.user import User as UserModel
        result = await session.execute(
            sa_select(UserModel)
            .where(UserModel.id == user_id)
            .options(
                selectinload(UserModel.role),
                selectinload(UserModel.created_topics),
                selectinload(UserModel.uploaded_media),
            )
        )
        user = result.scalar_one_or_none()
    if not user:
        await query.edit_message_text(text=t(Keys.ADMIN_USERS_NOT_FOUND, lang=lang))
        return AdminState.MAIN_MENU
    role = user.role.name if user.role else "—"
    joined = user.joined_at.strftime("%Y-%m-%d") if user.joined_at else "—"
    last = user.last_seen_at.strftime("%Y-%m-%d") if user.last_seen_at else "—"
    text = (
        f"{t(Keys.ADMIN_USERS_INFO_TITLE, lang=lang)}\n\n"
        f"{t(Keys.ADMIN_USERS_TELEGRAM_ID, lang=lang)}: {user.telegram_id}\n"
        f"{t(Keys.ADMIN_USERS_ROLE, lang=lang)}: {role}\n"
        f"{t(Keys.ADMIN_USERS_FIRST_SEEN, lang=lang)}: {joined}\n"
        f"{t(Keys.ADMIN_USERS_LAST_SEEN, lang=lang)}: {last}\n"
        f"{t(Keys.ADMIN_USERS_ACTIVITY, lang=lang)}:\n"
        f"  {t(Keys.ADMIN_DASHBOARD_TOPICS, lang=lang, count=len(user.created_topics))}\n"
        f"  {t(Keys.ADMIN_DASHBOARD_MEDIA, lang=lang, count=len(user.uploaded_media))}"
    )
    await query.edit_message_text(
        text=text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
        ]),
    )
    return AdminState.MAIN_MENU


# ── Search area ────────────────────────────────────────────────────────


async def admin_area_search_go_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.area.search.go' — prompt for an admin search query."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    context.user_data["admin_area_search_query"] = True
    await query.edit_message_text(
        text=t(Keys.ADMIN_SEARCH_PROMPT, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
        ]),
    )
    return AdminState.MAIN_MENU


async def _receive_area_search_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive a message containing an admin search query (topics)."""
    context.user_data.pop("admin_area_search_query", None)
    if not update.message or not update.message.text:
        return AdminState.MAIN_MENU
    query_text = update.message.text.strip()
    if not query_text:
        return AdminState.MAIN_MENU
    lang = _get_user_lang(context)
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        topics = await service.search_topics(query_text)
    if not topics:
        await update.message.reply_text(
            text=t(Keys.ADMIN_SEARCH_NO_RESULTS, lang=lang),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")]
            ]),
        )
        return AdminState.MAIN_MENU
    rows = [
        [InlineKeyboardButton(tp.title, callback_data=f"admin.topic:{tp.id}")]
        for tp in topics
    ]
    rows.append([InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin.back")])
    await update.message.reply_text(
        text=t(Keys.ADMIN_SEARCH_PROMPT, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


# ── Cancel / back ─────────────────────────────────────────────────────


async def _render_screen(update: Update, context: ContextTypes.DEFAULT_TYPE, screen: str) -> int:
    """Render the given navigation screen (used by the Back button)."""
    if screen == "main":
        return await _render_admin_main_menu(update, context)
    if screen == "content":
        return await content_menu_callback(update, context)
    if screen == "dashboard":
        return await dashboard_callback(update, context)
    if screen in ("area_content", "area_calculators", "area_tests", "area_gallery", "area_users", "area_search"):
        area = screen[5:]
        return await _render_admin_area_menu(update, context, area)
    if screen == "drugs_menu":
        lang = _get_user_lang(context)
        if update.callback_query:
            await update.callback_query.answer()
            await update.callback_query.edit_message_text(
                text=t(Keys.ADMIN_DRUGS_TITLE, lang=lang),
                parse_mode="Markdown",
                reply_markup=get_admin_drugs_keyboard(lang=lang),
            )
        return AdminState.MAIN_MENU
    if screen == "tree_admin":
        if update.callback_query:
            await update.callback_query.answer()
        from src.handlers.content_tree import tree_admin_callback as _tree_admin_callback
        return await _tree_admin_callback(update, context)
    if screen == "calc_list":
        return await admin_calculators_callback(update, context)
    if screen == "browse_selector":
        return await browse_module_start(update, context)
    if screen == "add_selector":
        return await add_topic_start(update, context)
    if screen.startswith("list:"):
        _, filter_type, filter_ref, offset = screen.split(":")
        return await _render_topic_list(update, context, int(offset), filter_type, int(filter_ref))
    if screen == "search_results":
        query_text = context.user_data.get(ADMIN_SEARCH_QUERY_KEY, "")
        return await _render_search_results(update, context, query_text)
    if screen.startswith("detail:"):
        topic_id = int(screen.split(":", 1)[1])
        return await _render_topic_detail(update, context, topic_id)
    return await _render_admin_main_menu(update, context)


async def admin_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.back' — return to the immediate previous menu."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    _clear_text_routing_flags(context)
    screen = _nav_back(context)
    return await _render_screen(update, context, screen)


async def admin_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle /cancel or 'back_to_menu' — exit admin panel."""
    _nav_reset(context)
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        lang = _get_user_lang(context)
        from src.keyboards.main_menu import get_main_menu_keyboard
        await query.edit_message_text(
            text=t(Keys.WELCOME_MESSAGE, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
    elif update.message:
        lang = _get_user_lang(context)
        await update.message.reply_text(t(Keys.COMMON_CANCEL, lang=lang))

    return ConversationHandler.END


# ── ConversationHandler factory ────────────────────────────────────────


def build_admin_conversation_handler() -> ConversationHandler:
    """Create the ConversationHandler for the admin panel flow.

    /admin is registered in EVERY state (and fallbacks) so typing it at any
    point immediately returns the user to the Admin Main Menu.
    """
    _admin_reset = CommandHandler("admin", admin_entry)

    return ConversationHandler(
        entry_points=[
            CommandHandler("admin", admin_entry),
        ],
        states={
            AdminState.MAIN_MENU: [
                _admin_reset,
                CallbackQueryHandler(dashboard_callback, pattern=r"^admin\.dash$"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(browse_module_start, pattern=r"^admin\.content\.browse$"),
                CallbackQueryHandler(browse_module_selected, pattern=r"^admin\.mod:"),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_calc_view_callback, pattern=r"^admin\.calc\.view:"),
                CallbackQueryHandler(admin_calc_cover_set, pattern=r"^admin\.calc\.cover:"),
                CallbackQueryHandler(admin_calc_cover_remove, pattern=r"^admin\.calc\.coverrm:"),
                CallbackQueryHandler(admin_calc_cover_preview, pattern=r"^admin\.calc\.coverprev:"),
                CallbackQueryHandler(admin_calc_toggle_callback, pattern=r"^admin\.calc\.toggle:"),
                CallbackQueryHandler(admin_calc_order_callback, pattern=r"^admin\.calc\.order:"),
                CallbackQueryHandler(admin_calc_add_start, pattern=r"^admin\.calc\.add$"),
                CallbackQueryHandler(admin_calc_add_calc_selected, pattern=r"^admin\.calc\.add\.calc:"),
                CallbackQueryHandler(admin_calc_edit_callback, pattern=r"^admin\.calc\.edit:"),
                CallbackQueryHandler(admin_calc_delete_callback, pattern=r"^admin\.calc\.del:"),
                CallbackQueryHandler(admin_calc_add_confirm_callback, pattern=r"^admin\.calc\.add\.save$"),
                CallbackQueryHandler(admin_calc_delete_confirm_callback, pattern=r"^admin\.calc\.delconfirm:"),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(
                    admin_calc_content_lang_callback,
                    pattern=r"^admin\.calccontent\.calc:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_select_callback,
                    pattern=r"^admin\.calccontent\.edit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_section_callback,
                    pattern=r"^admin\.calccontent\.editsec:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_cancel_callback,
                    pattern=r"^admin\.calccontent\.cancel:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_preview_save_callback,
                    pattern=r"^admin\.calccontent\.save:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_open_callback,
                    pattern=r"^admin\.calccontent\.struct:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_route_callback,
                    pattern=r"^admin\.calcstruct\.",
                ),
                CallbackQueryHandler(
                    admin_calc_content_preview_edit_callback,
                    pattern=r"^admin\.calccontent\.pedit:",
                ),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                # ── Redesigned 6-area admin ──
                CallbackQueryHandler(admin_area_callback, pattern=r"^admin\.area:"),
                CallbackQueryHandler(admin_section_callback, pattern=r"^admin\.section:"),
                CallbackQueryHandler(admin_drugs_add_callback, pattern=r"^admin\.drugs\.add$"),
                CallbackQueryHandler(admin_drugs_manage_callback, pattern=r"^admin\.drugs\.manage$"),
                CallbackQueryHandler(admin_calc_reorder_start_callback, pattern=r"^admin\.calc\.reorder$"),
                CallbackQueryHandler(admin_tests_add_callback, pattern=r"^admin\.tests\.add$"),
                CallbackQueryHandler(admin_tests_manage_callback, pattern=r"^admin\.tests\.manage$"),
                CallbackQueryHandler(admin_gallery_add_callback, pattern=r"^admin\.gallery\.add$"),
                CallbackQueryHandler(admin_gallery_manage_callback, pattern=r"^admin\.gallery\.manage$"),
                CallbackQueryHandler(admin_picksec_callback, pattern=r"^admin\.picksec:"),
                CallbackQueryHandler(admin_picktopic_callback, pattern=r"^admin\.picktopic:"),
                # ── Gallery subsystem ──
                CallbackQueryHandler(gallery_handlers._gal_module_topics, pattern=r"^admin\.gal\.mod:"),
                CallbackQueryHandler(gallery_handlers._gal_airway_topics, pattern=r"^admin\.gal\.airsec:"),
                CallbackQueryHandler(gallery_handlers._gal_airway_sections, pattern=r"^admin\.gal\.airway:"),
                CallbackQueryHandler(gallery_handlers._gal_topic_manage, pattern=r"^admin\.gal\.(topic|airtopic):"),
                CallbackQueryHandler(gallery_handlers._gal_add_start, pattern=r"^admin\.gal\.add:"),
                CallbackQueryHandler(gallery_handlers._gal_reorder_start, pattern=r"^admin\.gal\.reo:"),
                CallbackQueryHandler(gallery_handlers._gal_reorder_pick, pattern=r"^admin\.gal\.reo\.pick:"),
                CallbackQueryHandler(gallery_handlers._gal_image_detail, pattern=r"^admin\.gal\.img:"),
                CallbackQueryHandler(gallery_handlers._gal_preview, pattern=r"^admin\.gal\.preview:"),
                CallbackQueryHandler(gallery_handlers._gal_set_cover, pattern=r"^admin\.gal\.setcover:"),
                CallbackQueryHandler(gallery_handlers._gal_delete_confirm, pattern=r"^admin\.gal\.del:"),
                CallbackQueryHandler(gallery_handlers._gal_delete_yes, pattern=r"^admin\.gal\.del\.yes:"),
                CallbackQueryHandler(gallery_handlers._gal_back_callback, pattern=r"^admin\.gal\.back:"),
                CallbackQueryHandler(gallery_handlers.admin_gallery_noop, pattern=r"^admin\.gal\.noop$"),
                CallbackQueryHandler(admin_users_all_callback, pattern=r"^admin\.users\.all$"),
                CallbackQueryHandler(admin_users_search_start_callback, pattern=r"^admin\.users\.search$"),
                CallbackQueryHandler(admin_userinfo_callback, pattern=r"^admin\.userinfo:"),
                CallbackQueryHandler(admin_area_search_go_callback, pattern=r"^admin\.area\.search\.go$"),
                CallbackQueryHandler(admin_reorder_start_callback, pattern=r"^admin\.reorder\.start:"),
                CallbackQueryHandler(admin_reorder_pick_callback, pattern=r"^admin\.reorder\.pick:"),
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND, admin_text_router
                ),
                # ── end redesigned admin ──
                CallbackQueryHandler(admin_placeholder_callback, pattern=r"^admin\."),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_LIST: [
                _admin_reset,
                CallbackQueryHandler(admin_calc_view_callback, pattern=r"^admin\.calc\.view:"),
                CallbackQueryHandler(admin_calc_cover_set, pattern=r"^admin\.calc\.cover:"),
                CallbackQueryHandler(admin_calc_cover_remove, pattern=r"^admin\.calc\.coverrm:"),
                CallbackQueryHandler(admin_calc_cover_preview, pattern=r"^admin\.calc\.coverprev:"),
                CallbackQueryHandler(admin_calc_add_start, pattern=r"^admin\.calc\.add$"),
                CallbackQueryHandler(admin_calc_toggle_callback, pattern=r"^admin\.calc\.toggle:"),
                CallbackQueryHandler(admin_calc_edit_callback, pattern=r"^admin\.calc\.edit:"),
                CallbackQueryHandler(admin_calc_delete_callback, pattern=r"^admin\.calc\.del:"),
                CallbackQueryHandler(admin_calc_reorder_start_callback, pattern=r"^admin\.calc\.reorder$"),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(
                    admin_calc_content_lang_callback,
                    pattern=r"^admin\.calccontent\.calc:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_select_callback,
                    pattern=r"^admin\.calccontent\.edit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_section_callback,
                    pattern=r"^admin\.calccontent\.editsec:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_cancel_callback,
                    pattern=r"^admin\.calccontent\.cancel:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_preview_save_callback,
                    pattern=r"^admin\.calccontent\.save:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_open_callback,
                    pattern=r"^admin\.calccontent\.struct:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_route_callback,
                    pattern=r"^admin\.calcstruct\.",
                ),
                CallbackQueryHandler(
                    admin_calc_content_preview_edit_callback,
                    pattern=r"^admin\.calccontent\.pedit:",
                ),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_COVER_UPLOAD: [
                _admin_reset,
                MessageHandler(filters.PHOTO, admin_calc_cover_receive),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.GALLERY_UPLOAD: [
                _admin_reset,
                MessageHandler(filters.PHOTO, gallery_handlers.gallery_photo_receive),
                CallbackQueryHandler(gallery_handlers._gal_back_callback, pattern=r"^admin\.gal\.back:"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_ADD_NAME: [
                _admin_reset,
                CallbackQueryHandler(admin_calc_add_calc_selected, pattern=r"^admin\.calc\.add\.calc:"),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_ADD_DESC: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_calc_add_name_received),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_ADD_RESULT: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_calc_add_desc_received),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_ADD_UNIT: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_calc_add_result_received),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_ADD_CONFIRM: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_calc_add_unit_received),
                CallbackQueryHandler(admin_calc_add_confirm_callback, pattern=r"^admin\.calc\.add\.save$"),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_EDIT_SELECT: [
                _admin_reset,
                CallbackQueryHandler(admin_calc_edit_field_callback, pattern=r"^admin\.calc\.editfield:"),
                CallbackQueryHandler(admin_calc_view_callback, pattern=r"^admin\.calc\.view:"),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_EDIT_FIELD: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_calc_edit_field_received),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_DELETE_CONFIRM: [
                _admin_reset,
                CallbackQueryHandler(admin_calc_delete_confirm_callback, pattern=r"^admin\.calc\.delconfirm:"),
                CallbackQueryHandler(admin_calc_view_callback, pattern=r"^admin\.calc\.view:"),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_LIST: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_lang_callback,
                    pattern=r"^admin\.calccontent\.calc:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_LANG: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_VIEW: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_struct_open_callback,
                    pattern=r"^admin\.calccontent\.struct:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_select_callback,
                    pattern=r"^admin\.calccontent\.edit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_EDIT_SELECT: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_edit_section_callback,
                    pattern=r"^admin\.calccontent\.editsec:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_select_callback,
                    pattern=r"^admin\.calccontent\.edit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_EDIT_INPUT: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_calc_content_edit_receive),
                CallbackQueryHandler(
                    admin_calc_content_edit_cancel_callback,
                    pattern=r"^admin\.calccontent\.cancel:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_select_callback,
                    pattern=r"^admin\.calccontent\.edit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_PREVIEW: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_preview_save_callback,
                    pattern=r"^admin\.calccontent\.save:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_preview_edit_callback,
                    pattern=r"^admin\.calccontent\.pedit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_cancel_callback,
                    pattern=r"^admin\.calccontent\.cancel:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_edit_select_callback,
                    pattern=r"^admin\.calccontent\.edit:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_STRUCT: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_struct_move_callback,
                    pattern=r"^admin\.calcstruct\.(up|down):",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_vis_callback,
                    pattern=r"^admin\.calcstruct\.vis:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_preview_callback,
                    pattern=r"^admin\.calcstruct\.preview:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_save_callback,
                    pattern=r"^admin\.calcstruct\.save:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_cancel_callback,
                    pattern=r"^admin\.calcstruct\.cancel:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CALC_CONTENT_STRUCT_PREVIEW: [
                _admin_reset,
                CallbackQueryHandler(
                    admin_calc_content_struct_save_callback,
                    pattern=r"^admin\.calcstruct\.save:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_cancel_callback,
                    pattern=r"^admin\.calcstruct\.cancel:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_struct_open_callback,
                    pattern=r"^admin\.calccontent\.struct:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_view_callback,
                    pattern=r"^admin\.calccontent\.lang:",
                ),
                CallbackQueryHandler(
                    admin_calc_content_list_callback,
                    pattern=r"^admin\.calccontent$",
                ),
                CallbackQueryHandler(admin_calculators_callback, pattern=r"^admin\.calculators$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.CONTENT_MENU: [
                _admin_reset,
                CallbackQueryHandler(add_topic_start, pattern=r"^admin\.content\.add$"),
                CallbackQueryHandler(search_topic_start, pattern=r"^admin\.content\.search$"),
                CallbackQueryHandler(browse_module_start, pattern=r"^admin\.content\.browse$"),
                CallbackQueryHandler(import_start, pattern=r"^admin\.import$"),
                CallbackQueryHandler(paginated_list_callback, pattern=r"^admin\.list:"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.IMPORT_AWAIT_FILE: [
                _admin_reset,
                MessageHandler(filters.Document.ALL, import_file_received),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.IMPORT_CONFIRM: [
                _admin_reset,
                CallbackQueryHandler(import_confirm_callback, pattern=r"^import\.confirm$"),
                MessageHandler(filters.Document.ALL, import_file_received),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.MODULE_SELECTOR: [
                _admin_reset,
                CallbackQueryHandler(browse_module_selected, pattern=r"^admin\.mod:"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.ADD_TOPIC_MODULE: [
                _admin_reset,
                CallbackQueryHandler(add_topic_module_selected, pattern=r"^admin\.mod:"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.ADD_TOPIC_TITLE: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_topic_title_received),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.ADD_TOPIC_DESC: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, add_topic_desc_received),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.ADD_TOPIC_STATUS: [
                _admin_reset,
                CallbackQueryHandler(add_topic_status_selected, pattern=r"^add\.status:"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.TOPIC_SECTION_MENU: [
                _admin_reset,
                CallbackQueryHandler(topic_section_menu_callback, pattern=r"^admin\.sec:"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.TOPIC_SECTION_EDIT: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, topic_section_content_received),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.TOPIC_LIST: [
                _admin_reset,
                CallbackQueryHandler(topic_detail_callback, pattern=r"^admin\.topic:"),
                CallbackQueryHandler(paginated_list_callback, pattern=r"^admin\.list:"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.TOPIC_DETAIL: [
                _admin_reset,
                CallbackQueryHandler(paginated_list_callback, pattern=r"^admin\.list:"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.SEARCH_TOPIC_QUERY: [
                _admin_reset,
                MessageHandler(filters.TEXT & ~filters.COMMAND, admin_search_receive_query),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
            AdminState.SEARCH_TOPIC_RESULTS: [
                _admin_reset,
                CallbackQueryHandler(topic_detail_callback, pattern=r"^admin\.topic:"),
                CallbackQueryHandler(admin_back_callback, pattern=r"^admin\.back$"),
                CallbackQueryHandler(content_menu_callback, pattern=r"^admin\.content$"),
                CallbackQueryHandler(admin_main_callback, pattern=r"^admin$"),
                CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("admin", admin_entry),
            CommandHandler("cancel", admin_cancel),
            CallbackQueryHandler(admin_cancel, pattern=r"^back_to_menu$"),
        ],
        per_message=False,
    )

"""Module handlers for Takhedrology bot.

Handles:
    module:<slug>    → show topics for a module
    bookmarks        → placeholder
    profile          → placeholder
    calculator:<slug>→ placeholder
    mcq              → placeholder
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from telegram import Update
from telegram.ext import ContextTypes

import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.main_menu import get_main_menu_keyboard
from src.keyboards.module import (
    get_module_topics_keyboard,
    get_placeholder_keyboard,
)
from src.models.module import Module
from src.models.topic import Topic
from src.utils.messaging import edit_or_resend_text

logger = logging.getLogger(__name__)

# Module slug → icon emoji (matches seed data)
_MODULE_ICONS: dict[str, str] = {
    "drugs": "💊",
    "airway": "🫁",
    "ventilator": "🌬",
    "protocols": "📋",
    "lectures": "🎓",
    "calculators": "🧮",
    "mcq": "📝",
    "monitoring": "📊",
    "first-year": "1️⃣",
    "second-year": "2️⃣",
    "third-year": "3️⃣",
    "mcq-bank": "❓",
    "clinical-cases": "🔍",
}

# Module slug → translation key for module name
_MODULE_NAME_KEY: dict[str, str] = {
    "drugs": Keys.MENU_DRUGS,
    "airway": Keys.MENU_AIRWAY,
    "ventilator": Keys.MENU_VENTILATOR,
    "protocols": Keys.MENU_PROTOCOLS,
    "lectures": Keys.MENU_LECTURES,
    "calculators": Keys.MENU_CALCULATORS,
    "mcq": Keys.MENU_MCQ,
    "monitoring": Keys.SEARCH_MODULE_AIRWAY,  # reuse for now
}

# Modules that are placeholders (no content yet)
_PLACEHOLDER_MODULES = {"mcq", "bookmarks", "profile"}


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "en")


# ── Module topics list ─────────────────────────────────────────────

async def module_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'module:<slug>' — show published topics for the module."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()

    slug = query.data.replace("module:", "")
    lang = _get_user_lang(context)

    # Calculators have their own ConversationHandler — delegate directly
    if slug == "calculators":
        from src.handlers.calculator import calculator_entry
        await calculator_entry(update, context)
        return

    # Placeholder modules
    if slug in _PLACEHOLDER_MODULES:
        key_map = {
            "calculators": Keys.PLACEHOLDER_CALCULATORS,
            "mcq": Keys.PLACEHOLDER_MCQ,
            "bookmarks": Keys.PLACEHOLDER_BOOKMARKS,
            "profile": Keys.PLACEHOLDER_PROFILE,
        }
        text = t(key_map.get(slug, Keys.PLACEHOLDER_COMING_SOON), lang=lang)
        await edit_or_resend_text(
            query,
            context,
            text,
            parse_mode="Markdown",
            reply_markup=get_placeholder_keyboard(lang=lang),
        )
        return

    try:
        async with database_engine.async_session_factory() as session:
            # Fetch module by slug
            result = await session.execute(
                select(Module).where(Module.slug == slug)
            )
            module = result.scalar_one_or_none()

            if not module:
                await edit_or_resend_text(
                    query,
                    context,
                    t(Keys.ERROR_NOT_FOUND, lang=lang),
                    parse_mode="Markdown",
                    reply_markup=get_main_menu_keyboard(lang=lang),
                )
                return

            # Database-driven content tree (sections/subsections/topics).
            # Any module with content_nodes delegates to the tree browser;
            # otherwise fall through to the generic topics list below.
            from src.repositories.content_node_repository import ContentNodeRepository

            if await ContentNodeRepository(session).has_any_nodes(module.id):
                from src.handlers.content_tree import tree_user_entry
                await tree_user_entry(update, context, module.id)
                return

            # Fetch published topics for this module
            result = await session.execute(
                select(Topic)
                .where(Topic.module_id == module.id)
                .where(Topic.published_at.isnot(None))
                .order_by(Topic.title)
            )
            topics = result.scalars().all()

        icon = _MODULE_ICONS.get(slug, "📖")
        module_name = t(_MODULE_NAME_KEY.get(slug, Keys.MENU_DRUGS), lang=lang)

        if not topics:
            text = t(Keys.MODULE_EMPTY, lang=lang, icon=icon, name=module_name)
            await edit_or_resend_text(
                query,
                context,
                text,
                parse_mode="Markdown",
                reply_markup=get_main_menu_keyboard(lang=lang),
            )
            return

        # Build topic list
        topic_dicts = [
            {"id": topic.id, "title": topic.title, "subtitle": topic.description or ""}
            for topic in topics
        ]

        text = t(
            Keys.MODULE_HEADER,
            lang=lang,
            icon=icon,
            name=module_name,
            count=len(topics),
        )
        keyboard = get_module_topics_keyboard(
            topics=topic_dicts,
            module_slug=slug,
            lang=lang,
        )

        await edit_or_resend_text(
            query,
            context,
            text,
            parse_mode="Markdown",
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception("Error loading module topics for '%s'", slug)
        await edit_or_resend_text(
            query,
            context,
            t(Keys.ERROR_GENERAL, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )

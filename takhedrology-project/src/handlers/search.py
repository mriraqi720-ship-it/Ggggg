"""Search conversation handler for Takhedrology bot.

Flow:
    1. User clicks "🔍 Search" → module picker shown
    2. User picks a module → bot asks for query
    3. User types query → bot shows results
    4. User clicks result → (topic page, deferred)
"""

from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.search import (
    get_no_results_keyboard,
    get_search_module_keyboard,
    get_search_results_keyboard,
)
from src.services.search_service import SearchService
from src.states import SearchState

logger = logging.getLogger(__name__)

# Maximum results to display
_MAX_RESULTS = 8

# Module slug → translation key for the module title
_MODULE_TITLE_KEY: dict[str, str] = {
    "drugs": Keys.SEARCH_MODULE_DRUGS,
    "airway": Keys.SEARCH_MODULE_AIRWAY,
    "ventilator": Keys.SEARCH_MODULE_VENTILATOR,
    "protocols": Keys.SEARCH_MODULE_PROTOCOLS,
    "lectures": Keys.SEARCH_MODULE_LECTURES,
}

# Re-use the topic callback from the viewer handler for search results
from src.handlers.viewer import topic_callback as _topic_callback


# ── Entry point ────────────────────────────────────────────────────

async def search_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'search' callback from main menu.

    Shows the module selection keyboard and enters the conversation.
    """
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()

    lang = _get_user_lang(context)
    keyboard = get_search_module_keyboard(lang=lang)

    await query.edit_message_text(
        text=t(Keys.SEARCH_SELECT_MODULE, lang=lang),
        reply_markup=keyboard,
    )

    return SearchState.ASK_MODULE


# ── Module selected → ask for query ────────────────────────────────

async def module_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'search_mod:XX' callback.

    Stores the selected module and asks the user to type a search query.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()

    module_slug = query.data.replace("search_mod:", "")
    context.user_data["search_module"] = module_slug

    lang = _get_user_lang(context)

    if module_slug == "all":
        prompt_text = t(Keys.SEARCH_PROMPT_ALL, lang=lang)
    else:
        title_key = _MODULE_TITLE_KEY.get(module_slug)
        module_title = t(title_key, lang=lang) if title_key else module_slug
        prompt_text = t(Keys.SEARCH_PROMPT_MODULE, lang=lang, module=module_title)

    await query.edit_message_text(
        text=prompt_text,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )

    return SearchState.AWAIT_QUERY


# ── User typed query → search and show results ─────────────────────

async def receive_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle user text input with a search query.

    Runs the search and displays results as inline buttons.
    """
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    user_text = update.message.text
    if not user_text or not user_text.strip():
        return SearchState.AWAIT_QUERY

    module_slug = context.user_data.get("search_module")
    lang = _get_user_lang(context)

    # Show loading indicator
    loading_msg = await update.message.reply_text(t(Keys.COMMON_LOADING, lang=lang))

    try:
        async with database_engine.async_session_factory() as session:
            service = SearchService(session)
            results = await service.search(
                query=user_text.strip(),
                module_slug=module_slug if module_slug != "all" else None,
                limit=_MAX_RESULTS,
            )

        if not results:
            await loading_msg.edit_text(
                text=t(Keys.SEARCH_NO_RESULTS, lang=lang, query=user_text.strip()),
                reply_markup=get_no_results_keyboard(lang=lang),
            )
        else:
            # Format result summary
            count = len(results)
            summary = t(Keys.SEARCH_RESULTS_COUNT, lang=lang, count=count, query=user_text.strip())

            keyboard = get_search_results_keyboard(
                results, lang=lang, module_slug=module_slug
            )
            await loading_msg.edit_text(
                text=summary,
                reply_markup=keyboard,
            )

    except Exception:
        logger.exception("Search error for query '%s'", user_text)
        await loading_msg.edit_text(t(Keys.ERROR_GENERAL, lang=lang))

    return SearchState.SHOW_RESULTS


# ── Result selected → delegate to topic handler ────────────────────

async def result_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'topic_view:ID' callback.

    Delegates to the module handler's topic_callback for full topic display.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    # Rewrite callback_data to use topic:<id> pattern
    topic_id = query.data.replace("topic_view:", "")
    query.data = f"topic:{topic_id}"

    # Delegate to the module handler's topic_callback
    await _topic_callback(update, context)

    return ConversationHandler.END


# ── Cancel / timeout ───────────────────────────────────────────────

async def search_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle /cancel or 'back_to_menu' callback during search."""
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
        await update.message.reply_text(t(Keys.SEARCH_CANCELLED, lang=lang))

    context.user_data.pop("search_module", None)
    return ConversationHandler.END


# ── ConversationHandler factory ────────────────────────────────────

def build_search_conversation_handler() -> ConversationHandler:
    """Create the ConversationHandler for the search flow.

    This is a factory function called during bot setup.
    """
    return ConversationHandler(
        entry_points=[
            CallbackQueryHandler(search_entry, pattern=r"^search$"),
        ],
        states={
            SearchState.ASK_MODULE: [
                CallbackQueryHandler(module_selected, pattern=r"^search_mod:"),
                CallbackQueryHandler(search_cancel, pattern=r"^back_to_menu$"),
            ],
            SearchState.AWAIT_QUERY: [
                MessageHandler(
                    filters.TEXT & ~filters.COMMAND,
                    receive_query,
                ),
                CommandHandler("cancel", search_cancel),
                CallbackQueryHandler(search_cancel, pattern=r"^back_to_menu$"),
            ],
            SearchState.SHOW_RESULTS: [
                CallbackQueryHandler(result_selected, pattern=r"^topic_view:"),
                CallbackQueryHandler(search_entry, pattern=r"^search$"),
                CallbackQueryHandler(search_cancel, pattern=r"^back_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", search_cancel),
            CallbackQueryHandler(search_cancel, pattern=r"^back_to_menu$"),
        ],
        per_message=False,
    )


# ── Helpers ────────────────────────────────────────────────────────

def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    """Extract language from user data or default to English."""
    return context.user_data.get("language_code", "en")

"""Takhedrology Bot - Main Entry Point.

Educational platform for anesthesia and intensive care students.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram import Update

import src.core.database.engine as database_engine
from src.config import settings
from src.core.database import close_db, verify_db
from src.core.database.seed import seed_all
from src.handlers.admin import build_admin_conversation_handler
from src.handlers.editor import build_editor_conversation_handler
from src.handlers.module import module_callback
from src.handlers.proto import (
    proto_overview_callback,
    proto_section_callback,
)
from src.handlers.calculator import build_calculator_conversation_handler
from src.handlers.content_tree import (
    tree_admin_add_sec_start,
    tree_admin_add_sub_start,
    tree_admin_add_topic_start,
    tree_admin_callback,
    tree_admin_children_callback,
    tree_admin_delete_callback,
    tree_admin_delete_confirm,
    tree_admin_edit_start,
    tree_admin_manage_nodes,
    tree_admin_node_callback,
    tree_admin_page_add_start,
    tree_admin_page_delete,
    tree_admin_page_delete_confirm,
    tree_admin_page_edit_start,
    tree_admin_page_nav_callback,
    tree_admin_page_seed_callback,
    tree_admin_page_toggle,
    tree_admin_pages_callback,
    tree_admin_pick_parent_callback,
    tree_admin_publish_callback,
    tree_admin_rename_start,
    tree_admin_toggle_callback,
    tree_nodes_callback,
    tree_page_menu_callback,
    tree_page_next_callback,
    tree_page_prev_callback,
    tree_page_view_callback,
    tree_pending_message,
    tree_ref_add_start,
    tree_ref_delete_callback,
    tree_ref_delete_confirm,
    tree_refs_admin_callback,
    tree_refs_callback,
    tree_sections_callback,
    tree_sec_back_callback,
    tree_topic_view_callback,
)
from src.handlers.legacy_topics import (
    legacy_admin_open,
    legacy_move_start,
    legacy_sec_pick,
    legacy_sub_pick,
)
from src.handlers.search import build_search_conversation_handler
from src.handlers.settings import (
    language_callback,
    set_language_callback,
    settings_back_callback,
    settings_callback,
)
from src.handlers.start import start_command
from src.handlers.viewer import (
    docs_callback,
    gallery_callback,
    mcq_answer_callback,
    mcq_next_callback,
    mcq_quiz_callback,
    mcq_score_callback,
    open_media_callback,
    references_callback,
    topic_callback,
    videos_callback,
)
from src.i18n import Keys, get_service, t
from src.utils import setup_logging
from src.utils.bot_commands import register_bot_commands

if TYPE_CHECKING:
    from telegram import Update

logger = logging.getLogger(__name__)


def create_bot(bot: Any | None = None) -> Application[Any, Any, Any, Any, Any, Any]:
    """Create and configure the Telegram bot application.

    Args:
        bot: Optional pre-built Bot instance (used in tests to avoid network
            calls). When omitted, a real Bot is built from ``settings.bot_token``.

    Returns:
        Application: Configured bot application
    """
    # Create data directory if it doesn't exist
    Path("data").mkdir(exist_ok=True)

    builder = Application.builder()
    if bot is not None:
        builder = builder.bot(bot)
    else:
        builder = (
            builder
            .token(settings.bot_token)
            .connect_timeout(30)
            .read_timeout(30)
            .write_timeout(30)
        )

    # Build the application (generous timeout for proot/network latency)
    app = builder.build()

    # Register startup and shutdown handlers
    app.post_init = on_startup
    app.post_shutdown = on_shutdown

    # Register command handlers
    app.add_handler(CommandHandler("start", start_command))

    # Register conversation handlers (must be before plain CallbackQueryHandlers)
    app.add_handler(build_search_conversation_handler())
    app.add_handler(build_editor_conversation_handler())
    app.add_handler(build_admin_conversation_handler())
    app.add_handler(build_calculator_conversation_handler())

    # Register callback query handlers (order matters — more specific first)
    app.add_handler(CallbackQueryHandler(set_language_callback, pattern=r"^set_lang:"))
    app.add_handler(CallbackQueryHandler(language_callback, pattern=r"^settings\.language$"))
    app.add_handler(CallbackQueryHandler(settings_back_callback, pattern=r"^settings\.back$"))
    app.add_handler(CallbackQueryHandler(gallery_callback, pattern=r"^viewer\.gallery:"))
    app.add_handler(CallbackQueryHandler(videos_callback, pattern=r"^viewer\.videos:"))
    app.add_handler(CallbackQueryHandler(docs_callback, pattern=r"^viewer\.docs:"))
    app.add_handler(CallbackQueryHandler(open_media_callback, pattern=r"^viewer\.open:"))
    app.add_handler(CallbackQueryHandler(mcq_answer_callback, pattern=r"^viewer\.mcq_ans:"))
    app.add_handler(CallbackQueryHandler(mcq_next_callback, pattern=r"^viewer\.mcq_next:"))
    app.add_handler(CallbackQueryHandler(mcq_score_callback, pattern=r"^viewer\.mcq_score:"))
    app.add_handler(CallbackQueryHandler(mcq_quiz_callback, pattern=r"^viewer\.mcq:"))
    app.add_handler(CallbackQueryHandler(references_callback, pattern=r"^viewer\.refs:"))
    app.add_handler(CallbackQueryHandler(proto_overview_callback, pattern=r"^proto\.view:"))
    app.add_handler(CallbackQueryHandler(proto_section_callback, pattern=r"^proto\.sec:"))
    app.add_handler(CallbackQueryHandler(topic_callback, pattern=r"^topic:"))
    app.add_handler(CallbackQueryHandler(module_callback, pattern=r"^module:"))

    # ── Content Tree (user-facing browser) ────────────────────────────
    app.add_handler(CallbackQueryHandler(tree_sections_callback, pattern=r"^tree\.home:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_nodes_callback, pattern=r"^tree\.sec\.nodes:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_sec_back_callback, pattern=r"^tree\.sec_back$"))
    app.add_handler(CallbackQueryHandler(tree_topic_view_callback, pattern=r"^tree\.topic\.view:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_refs_callback, pattern=r"^tree\.refs:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_page_view_callback, pattern=r"^tree\.page\.view:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_page_next_callback, pattern=r"^tree\.page\.next:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_page_prev_callback, pattern=r"^tree\.page\.prev:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_page_menu_callback, pattern=r"^tree\.page\.menu:\d+$"))
    app.add_handler(CallbackQueryHandler(gallery_callback, pattern=r"^tree\.gal:\d+$"))

    # ── Content Tree (admin management) ───────────────────────────────
    app.add_handler(CallbackQueryHandler(tree_admin_callback, pattern=r"^treeadmin$"))
    app.add_handler(
        CallbackQueryHandler(tree_admin_manage_nodes, pattern=r"^treeadmin\.manage\.nodes$")
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_children_callback, pattern=r"^treeadmin\.sec\.nodes:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(
            tree_admin_node_callback,
            pattern=r"^treeadmin\.(sec|subsec|topic):\d+$",
        )
    )
    app.add_handler(CallbackQueryHandler(tree_admin_add_sec_start, pattern=r"^treeadmin\.add\.sec$"))
    app.add_handler(
        CallbackQueryHandler(tree_admin_add_sub_start, pattern=r"^treeadmin\.add\.sub(?::\d+)?$")
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_add_topic_start, pattern=r"^treeadmin\.add\.topic(?::\d+)?$")
    )
    app.add_handler(
        CallbackQueryHandler(
            tree_admin_pick_parent_callback, pattern=r"^treeadmin\.(sub|topic)\.pick:\d+$"
        )
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_rename_start, pattern=r"^treeadmin\.rename:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_toggle_callback, pattern=r"^treeadmin\.toggle:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_publish_callback, pattern=r"^treeadmin\.publish:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_edit_start, pattern=r"^treeadmin\.edit:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(tree_admin_delete_callback, pattern=r"^treeadmin\.del:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(
            tree_admin_delete_confirm, pattern=r"^treeadmin\.del\.confirm:\d+$"
        )
    )
    app.add_handler(CallbackQueryHandler(tree_refs_admin_callback, pattern=r"^treeadmin\.refs:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_ref_add_start, pattern=r"^treeadmin\.ref\.add:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_ref_delete_callback, pattern=r"^treeadmin\.ref\.del:\d+$"))
    app.add_handler(
        CallbackQueryHandler(
            tree_ref_delete_confirm, pattern=r"^treeadmin\.ref\.del\.confirm:\d+$"
        )
    )
    app.add_handler(CallbackQueryHandler(tree_admin_pages_callback, pattern=r"^treeadmin\.pages:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_admin_page_seed_callback, pattern=r"^treeadmin\.page\.seed:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_admin_page_add_start, pattern=r"^treeadmin\.page\.add:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_admin_page_nav_callback, pattern=r"^treeadmin\.page:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_admin_page_edit_start, pattern=r"^treeadmin\.page\.edit:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_admin_page_toggle, pattern=r"^treeadmin\.page\.toggle:\d+$"))
    app.add_handler(CallbackQueryHandler(tree_admin_page_delete, pattern=r"^treeadmin\.page\.del:\d+$"))
    app.add_handler(
        CallbackQueryHandler(
            tree_admin_page_delete_confirm, pattern=r"^treeadmin\.page\.del\.confirm:\d+$"
        )
    )

    # ── Legacy Topics migration admin area (temporary) ───────────────
    app.add_handler(CallbackQueryHandler(legacy_admin_open, pattern=r"^legacy\.open$"))
    app.add_handler(CallbackQueryHandler(legacy_move_start, pattern=r"^legacy\.move:\d+$"))
    app.add_handler(
        CallbackQueryHandler(legacy_sec_pick, pattern=r"^legacy\.sec\.pick:\d+:\d+$")
    )
    app.add_handler(
        CallbackQueryHandler(
            legacy_sub_pick, pattern=r"^legacy\.sub\.pick:\d+:\d+:\d+$"
        )
    )

    # Gated message handler for ongoing Content Tree admin text entry. Registered
    # last so conversation handlers take priority while active; returns early
    # unless a tree pending-flag is set.
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            tree_pending_message,
        )
    )

    app.add_handler(CallbackQueryHandler(back_to_menu_callback, pattern=r"^back_to_menu$"))
    app.add_handler(CallbackQueryHandler(settings_callback, pattern=r"^settings$"))

    return app


async def back_to_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'back_to_menu' — return to main menu from any context."""
    query = update.callback_query
    if not query or not query.from_user:
        return

    await query.answer()

    lang = context.user_data.get("language_code", "en")
    from src.keyboards.main_menu import get_main_menu_keyboard

    await query.edit_message_text(
        text=t(Keys.WELCOME_MESSAGE, lang=lang),
        parse_mode="Markdown",
        reply_markup=get_main_menu_keyboard(lang=lang),
    )


async def on_startup(application: Application[Any, Any, Any, Any, Any, Any]) -> None:
    """Perform startup tasks."""
    logger.info("Starting Takhedrology bot...")

    # Initialize translation service
    get_service()
    logger.info("Translation service initialized")

    # Register the bot's Telegram command suggestions (official
    # set_my_commands mechanism — persists server-side across restarts).
    await register_bot_commands(application.bot)
    logger.info("Bot commands registered")

    # Activate DB-backed calculator content (seeded via calculator_content_seed;
    # library default stays disabled so tests remain hermetic)
    from src.services.calculator_content_service import content_service

    content_service.db_enabled = True
    logger.info("Calculator content DB layer enabled")

    # Verify database (no schema changes — alembic manages migrations)
    await verify_db()
    logger.info("Database verified")

    # Seed reference data
    async with database_engine.async_session_factory() as session:
        await seed_all(session)
    logger.info("Reference data seeded")

    logger.info("Bot started successfully")


async def on_shutdown(application: Application[Any, Any, Any, Any, Any, Any]) -> None:
    """Perform shutdown tasks."""
    logger.info("Shutting down Takhedrology bot...")

    # Close database connections
    await close_db()
    logger.info("Database connections closed")

    logger.info("Bot shut down successfully")


def main() -> None:
    """Main entry point for the bot."""
    # Setup logging
    setup_logging(
        log_level=settings.log_level,
        log_file=settings.log_file,
    )

    logger.info("Takhedrology Bot v0.1.0")
    logger.info("Debug mode: %s", settings.debug)
    logger.info("Dev mode: %s", settings.dev_mode)

    # Create bot application
    app = create_bot()

    # Run the bot
    logger.info("Starting bot polling...")
    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=["message", "callback_query"],
    )


if __name__ == "__main__":
    main()

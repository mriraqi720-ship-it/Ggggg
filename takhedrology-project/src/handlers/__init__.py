"""Handlers package for Takhedrology bot.

This package contains Telegram bot handlers.
"""

from src.handlers.module import module_callback
from src.handlers.start import start_command
from src.handlers.viewer import topic_callback

__all__ = [
    "module_callback",
    "start_command",
    "topic_callback",
]

"""Conversation states for Takhedrology bot."""

from enum import IntEnum


class SearchState(IntEnum):
    """States for the search conversation flow."""

    ASK_MODULE = 0
    AWAIT_QUERY = 1
    SHOW_RESULTS = 2

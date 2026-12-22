"""Pending-input flags for the Content Tree flows.

Mirrors the AirwayPending pattern — stateless callback UI with pending
text-entry state tracked in ``context.user_data["tree_pending"]``.
"""

from enum import IntEnum


class TreePending(IntEnum):
    """Pending text-input actions for the tree admin flow.

    Stored as ``context.user_data["tree_pending"]``.
    """

    NONE = 0

    # Section/subsection creation
    ADD_SECTION_NAME = 1

    # Subsection creation (parent already selected)
    ADD_SUB_NAME = 2

    # Topic creation
    ADD_TOPIC_PARENT = 3   # awaiting parent selection (callback-driven)
    ADD_TOPIC_TITLE = 4
    ADD_TOPIC_RICH_TEXT = 5

    # Editing
    EDIT_TITLE = 6
    EDIT_RICH_TEXT = 7
    EDIT_SECTION_NAME = 8

    # Reference creation
    ADD_REF_TITLE = 9
    ADD_REF_AUTHORS = 10
    ADD_REF_JOURNAL = 11
    ADD_REF_YEAR = 12
    ADD_REF_SKIP = 13

    # Page creation / editing (internal pages within a topic)
    ADD_PAGE_TEXT = 14
    EDIT_PAGE_TEXT = 15

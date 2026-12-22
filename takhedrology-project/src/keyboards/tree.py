"""Keyboards for the generic Content Tree CMS.

Covers both the user-facing browser (sections -> topics -> content ->
references) and the admin management panel (add/manage tree nodes).
"""

from __future__ import annotations

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t


# ── User flow ───────────────────────────────────────────────────────


def get_tree_sections_keyboard(
    sections: list,
    module_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the user-facing list of root sections."""
    keyboard: list[list[InlineKeyboardButton]] = []
    for section in sections:
        keyboard.append([
            InlineKeyboardButton(
                section.title,
                callback_data=f"tree.sec.nodes:{section.id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_tree_children_keyboard(
    children: list,
    parent_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the user-facing list of children (containers and topics)."""
    keyboard: list[list[InlineKeyboardButton]] = []
    for child in children:
        if getattr(child, "node_type", None) == "topic":
            callback = f"tree.topic.view:{child.id}"
        else:
            callback = f"tree.sec.nodes:{child.id}"
        keyboard.append([
            InlineKeyboardButton(
                child.title,
                callback_data=callback,
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="tree.sec_back"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_tree_topic_view_keyboard(
    topic_id: int,
    has_references: bool,
    lang: str | None = None,
    image_count: int = 0,
    is_admin: bool = False,
) -> InlineKeyboardMarkup:
    """Build the topic-view keyboard (References below content + navigation).

    When ``image_count > 0`` a Gallery button is rendered.  The back button
    uses ``tree.sec_back`` so the handler can return to the parent container.
    For admins/editors an ``Edit Topic`` button opens the edit flow directly
    from the view screen; normal users never see it.
    """
    keyboard: list[list[InlineKeyboardButton]] = []
    if is_admin:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_USER_TOPIC_EDIT, lang=lang),
                callback_data=f"treeadmin.edit:{topic_id}",
            )
        ])
    if has_references:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_USER_REFERENCES, lang=lang),
                callback_data=f"tree.refs:{topic_id}",
            )
        ])
    if image_count > 0:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.VIEWER_GALLERY, lang=lang, count=image_count),
                callback_data=f"tree.gal:{topic_id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="tree.sec_back"),
    ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_HOME, lang=lang), callback_data="back_to_menu"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_tree_references_keyboard(
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the references "back to topic" keyboard."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"tree.topic.view:{topic_id}",
            )
        ],
        [InlineKeyboardButton(t(Keys.COMMON_HOME, lang=lang), callback_data="back_to_menu")],
    ])


# ── Admin flow ──────────────────────────────────────────────────────


def get_tree_admin_main_keyboard(lang: str | None = None) -> InlineKeyboardMarkup:
    """Build the Tree admin main panel (add actions + manage)."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_ADD_SECTION, lang=lang),
                callback_data="treeadmin.add.sec",
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_ADD_SUBSECTION, lang=lang),
                callback_data="treeadmin.add.sub:0",
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_ADD_TOPIC, lang=lang),
                callback_data="treeadmin.add.topic:0",
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_MANAGE, lang=lang),
                callback_data="treeadmin.sec.nodes:0",
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.LEGACY_BTN_OPEN, lang=lang),
                callback_data="legacy.open",
            )
        ],
        [InlineKeyboardButton(t(Keys.ADMIN_BTN_HOME, lang=lang), callback_data="admin.area:content")],
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="admin")],
    ])


def get_tree_admin_nodes_keyboard(
    children: list,
    parent_id: int | None,
    parent_type: str | None,
    lang: str | None = None,
    back_cb: str = "treeadmin.sec.nodes:0",
) -> InlineKeyboardMarkup:
    """Build the admin list of children under a parent node.

    The add buttons follow the strict Section → Subsection → Topic hierarchy:
    a section container offers \"Add Subsection\", a subsection container
    offers \"Add Topic\", and a root list offers neither (sections are added
    from the main panel).
    """
    keyboard: list[list[InlineKeyboardButton]] = []
    for child in children:
        status = "\u2705" if child.is_active else "\u26d4"
        node_type = getattr(child, "node_type", "section")
        if node_type == "topic":
            prefix = "treeadmin.topic"
        elif node_type == "subsection":
            prefix = "treeadmin.subsec"
        else:
            prefix = "treeadmin.sec"
        keyboard.append([
            InlineKeyboardButton(
                f"{child.title} {status}",
                callback_data=f"{prefix}:{child.id}",
            )
        ])
    if parent_type == "section":
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_ADD_SUBSECTION, lang=lang),
                callback_data=f"treeadmin.add.sub:{parent_id}",
            ),
        ])
    elif parent_type == "subsection":
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_ADD_TOPIC, lang=lang),
                callback_data=f"treeadmin.add.topic:{parent_id}",
            ),
        ])
    reorder_id = parent_id if parent_id else 0
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.TREE_ADMIN_BTN_REORDER, lang=lang),
            callback_data=f"admin.reorder.start:tree_node:{reorder_id}",
        ),
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=back_cb,
        ),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_tree_admin_node_keyboard(
    node_id: int,
    node_type: str,
    parent_id: int | None,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build per-node admin actions depending on node type."""
    if node_type == "topic":
        back_cb = (
            f"treeadmin.sec.nodes:{parent_id}"
            if parent_id
            else "treeadmin.sec.nodes:0"
        )
        return InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_EDIT_TITLE, lang=lang),
                    callback_data=f"treeadmin.rename:{node_id}",
                ),
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_EDIT_TEXT, lang=lang),
                    callback_data=f"treeadmin.edit:{node_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_PUBLISH, lang=lang),
                    callback_data=f"treeadmin.publish:{node_id}",
                ),
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_TOGGLE, lang=lang),
                    callback_data=f"treeadmin.toggle:{node_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_PAGES, lang=lang),
                    callback_data=f"treeadmin.pages:{node_id}",
                ),
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_ADD_PAGE, lang=lang),
                    callback_data=f"treeadmin.page.add:{node_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_REFS, lang=lang),
                    callback_data=f"treeadmin.refs:{node_id}",
                ),
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_DELETE, lang=lang),
                    callback_data=f"treeadmin.del:{node_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    t(Keys.TREE_ADMIN_BTN_REORDER, lang=lang),
                    callback_data=f"admin.reorder.start:tree_node:{node_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    t(Keys.COMMON_BACK, lang=lang),
                    callback_data=back_cb,
                ),
            ],
        ])

    # section or subsection
    back_cb = (
        f"treeadmin.sec.nodes:{parent_id}"
        if parent_id
        else "treeadmin.sec.nodes:0"
    )
    add_button = (
        InlineKeyboardButton(
            t(Keys.TREE_ADMIN_BTN_ADD_SUBSECTION, lang=lang),
            callback_data=f"treeadmin.add.sub:{node_id}",
        )
        if node_type == "section"
        else InlineKeyboardButton(
            t(Keys.TREE_ADMIN_BTN_ADD_TOPIC, lang=lang),
            callback_data=f"treeadmin.add.topic:{node_id}",
        )
    )
    return InlineKeyboardMarkup([
        [add_button],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_RENAME, lang=lang),
                callback_data=f"treeadmin.rename:{node_id}",
            ),
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_CHILDREN, lang=lang),
                callback_data=f"treeadmin.sec.nodes:{node_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_TOGGLE, lang=lang),
                callback_data=f"treeadmin.toggle:{node_id}",
            ),
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_DELETE, lang=lang),
                callback_data=f"treeadmin.del:{node_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_REORDER, lang=lang),
                callback_data=f"admin.reorder.start:tree_node:{node_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=back_cb,
            ),
        ],
    ])


def get_tree_admin_confirm_keyboard(
    confirm_action: str,
    node_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build a generic confirm/cancel keyboard for a destructive action."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_CONFIRM, lang=lang),
                callback_data=confirm_action,
            )
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_CANCEL, lang=lang),
                callback_data=f"treeadmin.del:{node_id}",
            ),
        ],
    ])


def get_tree_admin_refs_keyboard(
    refs: list,
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the references-management keyboard for a topic."""
    keyboard: list[list[InlineKeyboardButton]] = []
    for ref in refs:
        label = ref.title if ref.title else f"Reference #{ref.id}"
        keyboard.append([
            InlineKeyboardButton(
                f"{t(Keys.TREE_ADMIN_BTN_DELETE, lang=lang)} {label}",
                callback_data=f"treeadmin.ref.del:{ref.id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.TREE_ADMIN_BTN_ADD_REF, lang=lang),
            callback_data=f"treeadmin.ref.add:{topic_id}",
        )
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"treeadmin.topic:{topic_id}",
        )
    ])
    return InlineKeyboardMarkup(keyboard)


# ── User flow — Topic pages ───────────────────────────────────────────


def get_tree_page_keyboard(
    topic_id: int,
    page_id: int,
    *,
    has_prev: bool,
    has_next: bool,
    total: int,
    has_references: bool = False,
    image_count: int = 0,
    is_admin: bool = False,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the page-view keyboard for a multi-page topic.

    Media and references stay Topic-scoped: Refs / Gallery buttons carry the
    topic id and appear on every page. Next / Previous replace the current
    message so reading a topic feels like flipping pages.
    For admins/editors an ``Edit Page`` button opens the edit flow directly
    for this page (no Admin-menu detour); normal users never see it.
    """
    keyboard: list[list[InlineKeyboardButton]] = []
    if is_admin:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_USER_PAGE_EDIT, lang=lang),
                callback_data=f"treeadmin.page.edit:{page_id}",
            )
        ])
    if has_references:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_USER_REFERENCES, lang=lang),
                callback_data=f"tree.refs:{topic_id}",
            )
        ])
    if image_count > 0:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.VIEWER_GALLERY, lang=lang, count=image_count),
                callback_data=f"tree.gal:{topic_id}",
            )
        ])
    nav: list[InlineKeyboardButton] = []
    if has_prev:
        nav.append(
            InlineKeyboardButton(
                t(Keys.TREE_USER_PAGE_PREV, lang=lang),
                callback_data=f"tree.page.prev:{topic_id}:{page_id}",
            )
        )
    if has_next:
        nav.append(
            InlineKeyboardButton(
                t(Keys.TREE_USER_PAGE_NEXT, lang=lang),
                callback_data=f"tree.page.next:{topic_id}:{page_id}",
            )
        )
    if nav:
        keyboard.append(nav)
    if total > 1:
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_USER_PAGE_MENU, lang=lang, count=total),
                callback_data=f"tree.page.menu:{topic_id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="tree.sec_back"),
    ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_HOME, lang=lang), callback_data="back_to_menu"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_tree_pages_menu_keyboard(
    topic_id: int,
    pages: list,
    back_page_id: int | None,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the jump-to-page grid for a multi-page topic."""
    keyboard: list[list[InlineKeyboardButton]] = []
    for index, page in enumerate(pages):
        keyboard.append([
            InlineKeyboardButton(
                t(Keys.TREE_USER_PAGE_LABEL, lang=lang, n=index + 1),
                callback_data=f"tree.page.view:{topic_id}:{page.id}",
            )
        ])
    back_target = back_page_id if back_page_id is not None else pages[-1].id
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"tree.page.view:{topic_id}:{back_target}",
        )
    ])
    keyboard.append([
        InlineKeyboardButton(t(Keys.COMMON_HOME, lang=lang), callback_data="back_to_menu"),
    ])
    return InlineKeyboardMarkup(keyboard)


# ── Admin flow — Topic pages ──────────────────────────────────────────


def get_tree_admin_pages_keyboard(
    pages: list,
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the admin pages-management list for a topic."""
    keyboard: list[list[InlineKeyboardButton]] = []
    for index, page in enumerate(pages):
        status = "\u2705" if page.is_active else "\u26d4"
        keyboard.append([
            InlineKeyboardButton(
                f"{t(Keys.TREE_USER_PAGE_LABEL, lang=lang, n=index + 1)} {status}",
                callback_data=f"treeadmin.page:{page.id}",
            )
        ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.TREE_ADMIN_BTN_ADD_PAGE, lang=lang),
            callback_data=f"treeadmin.page.add:{topic_id}",
        ),
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.TREE_ADMIN_BTN_REORDER, lang=lang),
            callback_data=f"admin.reorder.start:tree_page:{topic_id}",
        ),
    ])
    keyboard.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data=f"treeadmin.topic:{topic_id}",
        ),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_tree_admin_page_keyboard(
    page_id: int,
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build per-page admin actions."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_EDIT_TEXT, lang=lang),
                callback_data=f"treeadmin.page.edit:{page_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_TOGGLE, lang=lang),
                callback_data=f"treeadmin.page.toggle:{page_id}",
            ),
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_BTN_DELETE, lang=lang),
                callback_data=f"treeadmin.page.del:{page_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"treeadmin.pages:{topic_id}",
            ),
        ],
    ])


def get_tree_admin_page_seed_keyboard(
    topic_id: int,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the seed choice for converting an existing topic to pages.

    Offers either reusing the topic's current text as [Page 1] or starting
    with brand-new page content.
    """
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_PAGE_USE_TOPIC_TEXT, lang=lang),
                callback_data=f"treeadmin.page.seed:{topic_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.TREE_ADMIN_PAGE_NEW_TEXT, lang=lang),
                callback_data=f"treeadmin.page.add:{topic_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"treeadmin.topic:{topic_id}",
            ),
        ],
    ])

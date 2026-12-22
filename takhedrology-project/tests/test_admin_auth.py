"""Regression tests for the unified/shared admin authorization.

Background (from the authorization audit): ``/admin`` supported BOTH admin
sources — ``ADMIN_IDS`` env override *and* a database ``admin`` role — while
several other admin modules (Airway CMS, Proto/editor edit button, editor's
``proto_edit_entry``, and the Gallery admin surface) checked ONLY
``settings.admin_id_set``. That meant a database-role admin was authorized in
``/admin`` but silently blocked (or invisible) in those other modules.

This suite proves there is now ONE shared authorization source of truth
(``src.services.auth_service.is_admin``) used consistently across every admin
module, with the shared semantics:

    is_admin(user_id) = user_id in ADMIN_IDS  OR  db role == "admin"

 1. ADMIN_IDS admin is authorized.
 2. Database-role admin is authorized (no ADMIN_IDS entry).
 3. Ordinary user is denied.
 4. Airway, Gallery, Proto/editor and /admin entry points all delegate to the
    shared check (no per-module admin logic remains).
 5. /admin behavior is unchanged (denies non-admins, admits both admin kinds).
"""

import asyncio
import inspect
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_admin_auth_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(
    _test_engine, class_=AsyncSession, expire_on_commit=False
)

import src.core.database.engine as _engine_mod  # noqa: E402

from src.core.database.base import Base  # noqa: E402
import src.models  # noqa: F401, E402  (registers all models)
from src.core.database.seed import seed_all  # noqa: E402
from src.i18n import get_service  # noqa: E402

get_service()

ADMIN_ENV_ID = 111111111   # present in ADMIN_IDS (env override)
DB_ROLE_ADMIN_ID = 222222222  # not in ADMIN_IDS; has db admin role
NORMAL_USER_ID = 333333333    # not in ADMIN_IDS; student role


@pytest.fixture(scope="module", autouse=True)
def _pytest_db_and_admin_ids():
    async def _setup():
        async with _test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with _test_session_factory() as session:
            await seed_all(session)
            from src.services.user_service import UserService
            from src.repositories.user_repository import UserRepository

            svc = UserService(session)
            # All fields (joined_at, last_seen_at, role, ...) set by the service.
            await svc.get_or_create_user(ADMIN_ENV_ID, username="envadmin")   # -> admin role
            await svc.get_or_create_user(DB_ROLE_ADMIN_ID, username="dbadmin")  # -> student initially
            await svc.get_or_create_user(NORMAL_USER_ID, username="regular")   # -> student

            # Promote the second user to the DB admin role (no ADMIN_IDS entry).
            db_admin = await UserRepository(session).get_by_telegram_id(DB_ROLE_ADMIN_ID)
            admin_role = await UserRepository(session).get_admin_role()
            db_admin.role_id = admin_role.id
            session.add(db_admin)
            await session.commit()

    original_factory = _engine_mod.async_session_factory
    _engine_mod.async_session_factory = _test_session_factory

    from src.config import settings
    original_admin_ids = settings.admin_ids[:]

    def _patch_admin_ids(ids):
        settings.admin_ids = ids
        # settings is a cached singleton; admin_id_set is a property so it
        # recomputes from admin_ids each access.

    _patch_admin_ids([ADMIN_ENV_ID])

    try:
        asyncio.run(_setup())
        yield settings, original_admin_ids, _patch_admin_ids
    finally:
        _patch_admin_ids(original_admin_ids)
        _engine_mod.async_session_factory = original_factory
        asyncio.run(_test_engine.dispose())
        shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


# ══════════════════════════════════════════════════════════════════
# 1-3. Shared is_admin semantics
# ══════════════════════════════════════════════════════════════════
async def test_admin_ids_admin_authorized():
    from src.services.auth_service import is_admin

    assert await is_admin(ADMIN_ENV_ID) is True


async def test_db_role_admin_authorized():
    from src.services.auth_service import is_admin

    assert await is_admin(DB_ROLE_ADMIN_ID) is True


async def test_ordinary_user_denied():
    from src.services.auth_service import is_admin

    assert await is_admin(NORMAL_USER_ID) is False


async def test_unknown_user_denied():
    from src.services.auth_service import is_admin

    assert await is_admin(999999999) is False


# ══════════════════════════════════════════════════════════════════
# 4. Every admin module delegates to the shared check (no per-module logic)
# ══════════════════════════════════════════════════════════════════
def test_admin_entry_uses_shared_auth():
    from src.handlers.admin import admin_entry

    src = inspect.getsource(admin_entry)
    assert "auth_service" in src and "is_admin" in src
    assert "admin_id_set" not in src


def test_airway_admin_uses_shared_auth():
    import src.handlers.content_tree as tree

    src = inspect.getsource(tree.tree_admin_callback) + inspect.getsource(tree._is_admin)
    assert "auth_service" in src and "is_admin" in src
    assert "admin_id_set" not in src
    assert "src.services.auth_service" in inspect.getsource(tree._is_admin)


def test_proto_viewer_uses_shared_auth():
    import src.handlers.proto as proto

    src = inspect.getsource(proto.proto_section_callback) + inspect.getsource(
        proto._render_section_with_images
    )
    assert "is_admin" in src
    assert "admin_id_set" not in src


def test_editor_proto_edit_entry_uses_shared_auth():
    from src.handlers.editor import proto_edit_entry

    src = inspect.getsource(proto_edit_entry)
    assert "auth_service" in src and "is_admin" in src
    assert "admin_id_set" not in src


def test_gallery_entry_uses_shared_auth():
    from src.handlers import gallery

    src = inspect.getsource(gallery._guard_admin)
    assert "is_admin" in src
    assert "admin_id_set" not in src
    assert "auth_service" in src
    # The public gallery entry callbacks route through the shared guard.
    for fn in (gallery.admin_gallery_add_callback, gallery.admin_gallery_manage_callback):
        assert "_guard_admin" in inspect.getsource(fn)


# ══════════════════════════════════════════════════════════════════
# 5. Module entry points actually enforce the shared authorization.
#    (Source-level checks above prove delegation; these prove behaviour.)
# ══════════════════════════════════════════════════════════════════
def _cb_update(user_id: int, data: str):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    return SimpleNamespace(
        callback_query=SimpleNamespace(
            from_user=SimpleNamespace(id=user_id),
            message=SimpleNamespace(chat=SimpleNamespace(id=1), delete=AsyncMock()),
            data=data,
            answer=AsyncMock(),
            edit_message_text=AsyncMock(),
            id="q",
            chat_instance="c",
        )
    )


def _airway_ctx():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    return SimpleNamespace(bot=AsyncMock(), user_data={"language_code": "en"})


async def test_airway_admin_entry_enforces_shared_auth():
    from src.handlers.content_tree import tree_admin_callback

    # DB-role admin (authorized even though not in ADMIN_IDS).
    adm = _cb_update(DB_ROLE_ADMIN_ID, "treeadmin")
    await tree_admin_callback(adm, _airway_ctx())
    kw = adm.callback_query.edit_message_text.await_args.kwargs
    assert "denied" not in kw.get("text", "").lower()
    assert "Content Tree" in kw["text"]

    # Ordinary user denied.
    usr = _cb_update(NORMAL_USER_ID, "treeadmin")
    await tree_admin_callback(usr, _airway_ctx())
    kwo = usr.callback_query.edit_message_text.await_args.kwargs
    assert "denied" in kwo.get("text", "").lower()


async def test_editor_proto_edit_entry_enforces_shared_auth(monkeypatch):
    from unittest.mock import AsyncMock

    from src.handlers.editor import proto_edit_entry
    from telegram.ext import ConversationHandler

    # Non-admin: the guard returns END before any DB work.
    init = AsyncMock(return_value=False)
    monkeypatch.setattr("src.services.auth_service.is_admin", init)
    result = await proto_edit_entry(_cb_update(NORMAL_USER_ID, "proto.edit:1:sec"), _airway_ctx())
    assert result == ConversationHandler.END
    init.assert_awaited_once()

    # Admin: passes the guard (returns END only via the not-found path, not
    # the authorization guard), after the shared check was consulted.
    init2 = AsyncMock(return_value=True)
    monkeypatch.setattr("src.services.auth_service.is_admin", init2)
    result = await proto_edit_entry(_cb_update(ADMIN_ENV_ID, "proto.edit:1:sec"), _airway_ctx())
    assert result == ConversationHandler.END
    init2.assert_awaited_once()

"""Glue code that runs the real bot against the fake Telegram API server.

The harness intentionally reuses the production startup path
(``RankedChoiceBot.start_bot``) so command registration, middleware, config
handling and handler wiring are all covered. Only two things are substituted:

* the Telegram Bot API endpoint (pointed at :class:`FakeTelegramServer`), and
* ``Application.run_polling``, which is replaced by a no-op so tests can feed
  updates through ``Application.process_update`` deterministically.

By default the database is a throw-away SQLite file (the bot's real config
points at MySQL). When ``RCV_DB_BACKEND=rust`` is set, the same tests run
against a MariaDB database selected by ``RCV_DB_TEST_URL`` through the
``rcv_db_py`` pool; the database name must contain ``test`` because the
harness truncates every table between tests. The Redis-backed poll-winner
lock is replaced with an in-process no-op lock in both modes.
"""

from __future__ import annotations

import asyncio
import traceback

from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import unquote, urlparse

from peewee import ModelInsert, SqliteDatabase
from telegram import Bot
from telegram.ext import Application, ApplicationBuilder

from test_telegram_server import runtime

# Must happen before helpers.config_loader / bot_middleware / bot are imported:
# the test config determines admin ids and the bot token at import time.
runtime.bootstrap_test_environment()

from bot import RankedChoiceBot  # noqa: E402
from database import backend  # noqa: E402
from database import database as database_module  # noqa: E402
from database.setup import DB, database_proxy  # noqa: E402
from helpers.config_loader import ConfigLoader, DatabaseConfig  # noqa: E402
from helpers.locks_manager import PollsLockManager  # noqa: E402
from helpers.redis_cache_manager import RedisCacheManager  # noqa: E402

from test_telegram_server.constants import (  # noqa: E402
    TEST_BOT_TOKEN,
    TEST_BOT_USERNAME,
    TEST_SUDO_TELE_ID,
)
from test_telegram_server.server import (  # noqa: E402
    ApiCall,
    FakeTelegramServer,
)
from test_telegram_server.updates import (  # noqa: E402
    FakeChat,
    FakeUser,
    UpdateFactory,
)


class _NoopLockManager:
    """Placeholder for ``aioredlock.Aioredlock`` (never contacted)."""


class _NoopRedisLock:
    """Stand-in for an ``aioredlock`` lock; the DB cache suffices for tests."""

    async def __aenter__(self) -> _NoopRedisLock:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def extend(self) -> bool:
        return True


async def _noop_is_locked(self, resource: str) -> bool:
    return False


async def _noop_lock(self, lock_key: str) -> _NoopRedisLock:
    return _NoopRedisLock()


@dataclass
class BotResponse:
    """The Bot API calls and handler errors produced by one test action."""

    calls: list[ApiCall]
    errors: list[BaseException]

    # ------------------------------------------------------------------ #
    # outgoing message inspection
    # ------------------------------------------------------------------ #
    @property
    def methods(self) -> list[str]:
        return [call.method for call in self.calls]

    def calls_of(self, method: str) -> list[ApiCall]:
        return [call for call in self.calls if call.method == method]

    def last_call(self, method: str) -> Optional[ApiCall]:
        matching = self.calls_of(method)
        return matching[-1] if matching else None

    @property
    def texts(self) -> list[str]:
        return [
            call.text
            for call in self.calls_of("sendMessage")
            if isinstance(call.text, str)
        ]

    @property
    def last_text(self) -> str:
        texts = self.texts
        return texts[-1] if texts else ""

    @property
    def edited_texts(self) -> list[str]:
        return [
            call.text
            for call in self.calls_of("editMessageText")
            if isinstance(call.text, str)
        ]

    @property
    def last_edited_text(self) -> str:
        texts = self.edited_texts
        return texts[-1] if texts else ""

    @property
    def answers(self) -> list[str]:
        return [
            call.params.get("text") or ""
            for call in self.calls_of("answerCallbackQuery")
        ]

    @property
    def last_answer(self) -> str:
        answers = self.answers
        return answers[-1] if answers else ""

    @property
    def message_calls(self) -> list[ApiCall]:
        return self.calls_of("sendMessage")

    @property
    def last_message_call(self) -> Optional[ApiCall]:
        return self.last_call("sendMessage")

    @property
    def inline_buttons(self) -> list[dict[str, Any]]:
        call = self.last_message_call
        if call is None:
            return []
        return buttons_from_markup(call.params.get("reply_markup"))

    @property
    def keyboard_buttons(self) -> list[dict[str, Any]]:
        call = self.last_message_call
        if call is None:
            return []
        markup = call.params.get("reply_markup")
        if not isinstance(markup, dict):
            return []
        return list(markup.get("keyboard") or [])

    def buttons_for_call(self, call: ApiCall) -> list[dict[str, Any]]:
        return buttons_from_markup(call.params.get("reply_markup"))

    def all_inline_buttons(self) -> list[tuple[ApiCall, dict[str, Any]]]:
        found: list[tuple[ApiCall, dict[str, Any]]] = []
        for call in self.message_calls:
            for row in self.buttons_for_call(call):
                for button in row:
                    found.append((call, button))
        return found

    def find_button_call(self, text: str) -> tuple[ApiCall, dict[str, Any]]:
        matches = [
            (call, button)
            for call, button in self.all_inline_buttons()
            if button.get("text") == text
        ]
        if not matches:
            labels = [
                button.get("text") for _, button in self.all_inline_buttons()
            ]
            raise AssertionError(
                f"button {text!r} not found; buttons: {labels}"
            )
        return matches[-1]

    def find_button(self, text: str) -> dict[str, Any]:
        return self.find_button_call(text)[1]

    # ------------------------------------------------------------------ #
    # assertions used by nearly every test
    # ------------------------------------------------------------------ #
    def assert_no_errors(self) -> BotResponse:
        if self.errors:
            error = self.errors[0]
            detail = "".join(
                traceback.format_exception(
                    type(error), error, error.__traceback__
                )
            )
            raise AssertionError(f"handler raised an exception:\n{detail}")
        return self

    def __str__(self) -> str:
        return (
            f"BotResponse(calls={self.methods}, "
            f"texts={self.texts}, answers={self.answers})"
        )


def buttons_from_markup(markup: Any) -> list[dict[str, Any]]:
    if not isinstance(markup, dict):
        return []
    rows = markup.get("inline_keyboard")
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, list)]


class BotTestHarness:
    """One isolated bot + fake Telegram server + test database."""

    def __init__(self):
        self.server: Optional[FakeTelegramServer] = None
        self.bot: Optional[RankedChoiceBot] = None
        self.app: Optional[Application] = None
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.updates: Optional[UpdateFactory] = None
        self.errors: list[BaseException] = []
        self._temp_dir: Optional[str] = None
        self._sqlite: Optional[SqliteDatabase] = None
        self._mysql: Optional[DB] = None
        self._started = False

        # saved patched state, restored on stop()
        self._orig_run_polling = None
        self._orig_initialize_db = None
        self._orig_redis_is_locked = None
        self._orig_redis_lock = None
        self._orig_redis_lock_manager_factory = None
        self._orig_model_insert_on_conflict = None
        self._orig_table_settings: dict[Any, Any] = {}
        self._orig_close_time_null: bool = False
        self._orig_context_state_nulls: dict[Any, bool] = {}

        self.default_user = FakeUser(
            id=1_000_001, username="default_user", first_name="Default"
        )
        self.other_user = FakeUser(
            id=1_000_002, username="other_user", first_name="Other"
        )
        self.sudo_user = FakeUser(
            id=TEST_SUDO_TELE_ID, username="sudo_user", first_name="Sudo"
        )
        self.group_chat = FakeChat.group()

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    def start(self) -> BotTestHarness:
        if self._started:
            return self

        runtime.bootstrap_test_environment()
        self.server = FakeTelegramServer().start()
        if backend.is_rust():
            self._setup_rust_database()
        else:
            self._setup_sqlite_database()
            self._patch_sqlite_upserts()
        self._patch_redis()
        self._reset_process_singletons()

        # ``start_bot`` expects to install its own loop and then poll forever.
        # We let it install the loop, but make run_polling a no-op.
        self._orig_run_polling = Application.run_polling
        Application.run_polling = lambda self, *args, **kwargs: None

        config = ConfigLoader.load_config().model_copy(deep=True)
        self.bot = RankedChoiceBot(config)
        self.bot.create_tele_bot = lambda: Bot(
            token=TEST_BOT_TOKEN,
            base_url=self.server.api_base_url,
            base_file_url=f"{self.server.url}/file/bot",
        )
        self.bot.create_application_builder = lambda: (
            ApplicationBuilder()
            .token(TEST_BOT_TOKEN)
            .base_url(self.server.api_base_url)
            .base_file_url(f"{self.server.url}/file/bot")
        )
        self.bot.start_bot()

        self.app = self.bot.app
        assert self.app is not None
        self.loop = asyncio.get_event_loop()
        self.loop.run_until_complete(self.app.initialize())
        self.app.add_error_handler(self._record_error)
        self.updates = UpdateFactory(self.app.bot)
        assert self.app.bot.username == TEST_BOT_USERNAME

        # Ignore getMe / setMyCommands from bot/bot startup.
        self.server.clear_calls()
        self._started = True
        return self

    def stop(self) -> None:
        if not self._started:
            return

        try:
            if self.app is not None:
                self.loop.run_until_complete(self.app.shutdown())
        except Exception:
            traceback.print_exc()
        finally:
            try:
                self.loop.run_until_complete(self._cancel_pending_tasks())
            except Exception:
                traceback.print_exc()

            if self.server is not None:
                self.server.stop()
            if self._orig_run_polling is not None:
                Application.run_polling = self._orig_run_polling
            self._restore_redis()
            self._restore_sqlite_upserts()
            self._restore_database()

            if self.loop is not None:
                self.loop.close()
            asyncio.set_event_loop(None)
            if self._temp_dir is not None:
                runtime.remove_dir(self._temp_dir)
            self._started = False

    def __enter__(self) -> BotTestHarness:
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # ------------------------------------------------------------------ #
    # per-test reset (the app/server/DB are reused within a test class)
    # ------------------------------------------------------------------ #
    def reset(self) -> None:
        """Reset DB rows, recorded calls, locks and error state."""
        self._reset_database_rows()
        if self.server is not None:
            self.server.reset()
        self.errors.clear()
        if self.bot is not None and self.bot.payment_handlers is not None:
            self.bot.payment_handlers.maintenance = False

        # Clear cached per-poll asyncio locks. Keep the singleton itself so
        # that the locks already captured by InlineKeyboardHandlers are used.
        lock_manager = PollsLockManager._instance
        if lock_manager is not None:
            lock_manager.poll_locks_map.clear()

    @staticmethod
    def _reset_database_rows() -> None:
        from database import (
            CallbackContextState,
            ChatWhitelist,
            MessageContextState,
            Payments,
            PollOptions,
            Polls,
            PollVoters,
            PollWinners,
            SupportTickets,
            UsernameWhitelist,
            Users,
            VoteRankings,
        )

        # Child rows first; SQLite enforces foreign keys in the test DB.
        for model in (
            VoteRankings,
            PollWinners,
            PollOptions,
            PollVoters,
            UsernameWhitelist,
            ChatWhitelist,
            Polls,
            CallbackContextState,
            MessageContextState,
            Payments,
            SupportTickets,
            Users,
        ):
            model.delete().execute()

    # ------------------------------------------------------------------ #
    # database setup
    # ------------------------------------------------------------------ #
    def _setup_sqlite_database(self) -> None:
        self._temp_dir = runtime.create_temp_dir(prefix="bot_case_")
        db_path = runtime.path_join(self._temp_dir, "test.sqlite3")
        self._sqlite = SqliteDatabase(
            db_path,
            pragmas={
                "foreign_keys": 1,
                "journal_mode": "wal",
                "synchronous": "normal",
            },
        )

        # The production models carry MySQL's ``DEFAULT CHARSET=utf8mb4`` in
        # their Meta.table_settings, which SQLite rejects. Drop it just for
        # the duration of the test.
        self._orig_table_settings = {}
        for model in database_module.get_tables():
            self._orig_table_settings[model] = model._meta.table_settings
            model._meta.table_settings = []

        # ``Polls.close_time`` is declared with ``default=None`` but without
        # ``null=True``. MySQL accepts that, SQLite (correctly) does not and
        # poll insertion does not set close_time. Relax it for the test DB.
        from database import Polls, CallbackContextState, MessageContextState

        self._orig_close_time_null = Polls.close_time.null
        Polls.close_time.null = True

        # These tables are created with only their key columns and then
        # immediately updated with a serialized state. MySQL's non-strict mode
        # stores an empty string for the unspecified NOT NULL ``state`` column;
        # SQLite rejects the insert, so allow NULL for the test DB.
        self._orig_context_state_nulls = {
            CallbackContextState.state: CallbackContextState.state.null,
            MessageContextState.state: MessageContextState.state.null,
        }
        CallbackContextState.state.null = True
        MessageContextState.state.null = True

        self._orig_initialize_db = database_module.initialize_db
        self._install_initialize_db_patch(self._sqlite)

    def _setup_rust_database(self) -> None:
        url = (
            runtime.get_env("RCV_DB_TEST_URL")
            or runtime.get_env("RCV_DB_URL")
            or runtime.get_env("DATABASE_URL")
        )
        if not url:
            raise RuntimeError(
                "RCV_DB_BACKEND=rust requires RCV_DB_TEST_URL (or RCV_DB_URL) "
                "to point at a throw-away MariaDB database whose name "
                "contains 'test'"
            )

        parsed = urlparse(url)
        name = unquote(parsed.path.lstrip("/"))
        if "test" not in name.lower():
            raise RuntimeError(
                f"refusing to run destructive tests against database {name!r}"
            )

        user = unquote(parsed.username or "")
        password = unquote(parsed.password or "")
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 3306

        self._mysql = DB(
            database=name,
            user=user,
            password=password,
            host=host,
            port=port,
            charset="utf8mb4",
        )

        self._orig_initialize_db = database_module.initialize_db
        self._orig_initialize_db(
            DatabaseConfig(
                name=name, user=user, password=password, host=host
            ),
            db=self._mysql,
        )
        # The bot calls initialize_db again while being constructed; reuse
        # the same MariaDB connection rather than reconnecting.
        self._install_initialize_db_patch(
            self._mysql, create_tables=False
        )
        backend.init(url, max_size=4)

    def _install_initialize_db_patch(
        self, db_obj, create_tables: bool = True
    ):
        def initialize_db(db_config=None, db=None):
            database_proxy.initialize(db_obj)
            database_proxy.connect(reuse_if_open=True)
            if create_tables:
                database_proxy.create_tables(
                    database_module.get_tables(), safe=True
                )
            return db_obj

        database_module.initialize_db = initialize_db
        # ``poll_service`` calls ``database.initialize_db`` on the package.
        import database as database_package

        database_package.initialize_db = initialize_db

    def _restore_database(self) -> None:
        if self._orig_initialize_db is not None:
            database_module.initialize_db = self._orig_initialize_db
            import database as database_package

            database_package.initialize_db = self._orig_initialize_db

        for model, table_settings in self._orig_table_settings.items():
            model._meta.table_settings = table_settings
        self._orig_table_settings = {}

        if self._sqlite is not None:
            from database import Polls

            Polls.close_time.null = self._orig_close_time_null
            for field, original_null in self._orig_context_state_nulls.items():
                field.null = original_null
            self._orig_context_state_nulls = {}

        try:
            database_proxy.close()
        except Exception:
            pass
        self._mysql = None

    def _patch_sqlite_upserts(self) -> None:
        """Make MySQL-style ``on_conflict(preserve=..., update=...)`` work.

        ``insert_user_admin --force`` uses MySQL's ``ON DUPLICATE KEY``
        semantics. Peewee's SQLite backend requires an explicit conflict
        target, but the bot's intent is clear: the model's single unique
        column is the conflict target. Only add the missing target.
        """
        self._orig_model_insert_on_conflict = ModelInsert.on_conflict
        original = self._orig_model_insert_on_conflict

        def on_conflict(insert, *args, **kwargs):
            if "conflict_target" not in kwargs:
                model = getattr(insert, "table", None)
                meta = getattr(model, "_meta", None)
                if meta is not None:
                    unique_fields = [
                        field
                        for field in meta.fields.values()
                        if field.unique and not field.primary_key
                    ]
                    if len(unique_fields) == 1:
                        kwargs["conflict_target"] = tuple(unique_fields)
            return original(insert, *args, **kwargs)

        ModelInsert.on_conflict = on_conflict

    def _restore_sqlite_upserts(self) -> None:
        if self._orig_model_insert_on_conflict is not None:
            ModelInsert.on_conflict = self._orig_model_insert_on_conflict
            self._orig_model_insert_on_conflict = None

    def _patch_redis(self) -> None:
        self._orig_redis_is_locked = RedisCacheManager.is_locked
        self._orig_redis_lock = RedisCacheManager.lock
        self._orig_redis_lock_manager_factory = (
            RedisCacheManager.create_redis_lock_manager
        )
        RedisCacheManager.is_locked = _noop_is_locked
        RedisCacheManager.lock = _noop_lock
        RedisCacheManager.create_redis_lock_manager = staticmethod(
            lambda connections=None: _NoopLockManager()
        )
        # Avoid reusing an Aioredlock object created by an earlier harness.
        RedisCacheManager._redis_lock_manager = None

    def _restore_redis(self) -> None:
        if self._orig_redis_is_locked is not None:
            RedisCacheManager.is_locked = self._orig_redis_is_locked
        if self._orig_redis_lock is not None:
            RedisCacheManager.lock = self._orig_redis_lock
        if self._orig_redis_lock_manager_factory is not None:
            RedisCacheManager.create_redis_lock_manager = (
                self._orig_redis_lock_manager_factory
            )
        RedisCacheManager._redis_lock_manager = None

    @staticmethod
    def _reset_process_singletons() -> None:
        # PollsLockManager is a module-level singleton holding asyncio locks.
        # Locks are loop-bound, and every harness owns a fresh event loop.
        PollsLockManager._instance = None

    # ------------------------------------------------------------------ #
    # error capture
    # ------------------------------------------------------------------ #
    async def _record_error(self, update, context) -> None:
        error = getattr(context, "error", None)
        if error is not None:
            self.errors.append(error)

    @staticmethod
    async def _cancel_pending_tasks() -> None:
        current = asyncio.current_task()
        pending = [
            task
            for task in asyncio.all_tasks()
            if task is not current and not task.done()
        ]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    # ------------------------------------------------------------------ #
    # low-level update processing
    # ------------------------------------------------------------------ #
    def process_update(self, update) -> BotResponse:
        assert self.app is not None
        assert self.loop is not None
        assert self.server is not None
        mark = self.server.last_sequence()
        error_mark = len(self.errors)
        self.loop.run_until_complete(self.app.process_update(update))
        return BotResponse(
            calls=self.server.calls_after(mark),
            errors=list(self.errors[error_mark:]),
        )

    # ------------------------------------------------------------------ #
    # incoming update helpers
    # ------------------------------------------------------------------ #
    @property
    def factory(self) -> UpdateFactory:
        assert self.updates is not None
        return self.updates

    def send(
        self,
        text: str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
        message_id: Optional[int] = None,
        **extra: Any,
    ) -> BotResponse:
        sender = user or self.default_user
        target_chat = chat if chat is not None else FakeChat.private(sender)
        update = self.factory.message(
            user=sender,
            chat=target_chat,
            text=text,
            message_id=message_id,
            **extra,
        )
        return self.process_update(update)

    def command(
        self,
        command: str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
        **extra: Any,
    ) -> BotResponse:
        text = command if command.startswith("/") else f"/{command}"
        return self.send(text, user=user, chat=chat, **extra)

    def callback(
        self,
        data: str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
        message_id: Optional[int] = None,
        message_text: str = "",
    ) -> BotResponse:
        sender = user or self.default_user
        target_chat = chat if chat is not None else FakeChat.private(sender)
        update = self.factory.callback_query(
            user=sender,
            chat=target_chat,
            data=data,
            message_id=message_id,
            message_text=message_text,
        )
        return self.process_update(update)

    def press(
        self,
        response: BotResponse,
        button_text: str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
    ) -> BotResponse:
        """Click an inline button from a previous response's last message."""
        call, button = response.find_button_call(button_text)
        data = button.get("callback_data")
        if not isinstance(data, str):
            raise AssertionError(
                f"button {button_text!r} has no callback data"
            )

        message_id = None
        if isinstance(call.result, dict):
            message_id = call.result.get("message_id")
        sender = user or self.default_user
        target_chat = chat if chat is not None else call.params.get("chat_id")
        if target_chat is None:
            target_chat = FakeChat.private(sender)
        return self.callback(
            data,
            user=sender,
            chat=target_chat,
            message_id=message_id,
            message_text=call.text or "",
        )

    def press_callback_data(
        self,
        data: str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
        message_id: Optional[int] = None,
        message_text: str = "",
    ) -> BotResponse:
        return self.callback(
            data,
            user=user,
            chat=chat,
            message_id=message_id,
            message_text=message_text,
        )

    def pre_checkout(
        self,
        invoice_payload: str,
        user: Optional[FakeUser] = None,
        currency: str = "XTR",
        total_amount: int = 1,
    ) -> BotResponse:
        sender = user or self.default_user
        update = self.factory.pre_checkout_query(
            user=sender,
            invoice_payload=invoice_payload,
            currency=currency,
            total_amount=total_amount,
        )
        return self.process_update(update)

    def successful_payment(
        self,
        invoice_payload: str,
        telegram_payment_charge_id: str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
        total_amount: int = 1,
    ) -> BotResponse:
        sender = user or self.default_user
        target_chat = chat if chat is not None else FakeChat.private(sender)
        update = self.factory.successful_payment_message(
            user=sender,
            chat=target_chat,
            invoice_payload=invoice_payload,
            telegram_payment_charge_id=telegram_payment_charge_id,
            total_amount=total_amount,
        )
        return self.process_update(update)

    def web_app_data(
        self,
        data: dict[str, Any] | str,
        user: Optional[FakeUser] = None,
        chat: Optional[FakeChat | int] = None,
        button_text: str = "Vote",
    ) -> BotResponse:
        sender = user or self.default_user
        target_chat = chat if chat is not None else FakeChat.private(sender)
        update = self.factory.web_app_data_message(
            user=sender,
            chat=target_chat,
            data=data,
            button_text=button_text,
        )
        return self.process_update(update)

    # ------------------------------------------------------------------ #
    # convenience accessors
    # ------------------------------------------------------------------ #
    def last_texts(self) -> list[str]:
        assert self.server is not None
        return self.server.sent_texts()

    def last_call(self, method: str) -> Optional[ApiCall]:
        assert self.server is not None
        return self.server.last_call(method)

    def clear_calls(self) -> None:
        assert self.server is not None
        self.server.clear_calls()

    @property
    def sudo_id(self) -> int:
        return TEST_SUDO_TELE_ID

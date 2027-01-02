"""A tiny fake Telegram Bot API server used by the bot's unit tests.

``python-telegram-bot`` lets a ``Bot`` / ``Application`` talk to an alternative
Bot API endpoint via ``base_url``. This module implements just enough of that
HTTP API for the ranked-choice bot:

* every request is recorded (method + JSON parameters) so tests can assert on
  exactly what the bot tried to send to Telegram,
* responses are shaped like real Bot API responses so PTB parses them into its
  own ``Message`` / ``User`` / ``CallbackQuery`` objects,
* individual calls can be made to fail, which makes error-handling paths
  testable, and
* ``getUpdates`` is supported so the server can also be used with polling if
  that is ever useful.

The whole implementation is standard-library only and runs in a background
thread. It imports neither ``os`` nor ``sys``; environment/filesystem access is
routed through :mod:`test_telegram_server.runtime`.
"""

from __future__ import annotations

import copy
import itertools
import json
import threading
import time

from collections import defaultdict, deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl

from test_telegram_server.constants import (
    TEST_BOT_TOKEN,
    TEST_BOT_USERNAME,
    TEST_BOT_ID,
    bot_user_dict,
)


@dataclass(frozen=True)
class ApiCall(object):
    """One HTTP request made by the bot to the fake Telegram API."""

    sequence: int
    method: str
    params: dict[str, Any]
    result: Any = None
    error: Optional[str] = None

    @property
    def text(self) -> Optional[str]:
        text = self.params.get("text")
        return text if isinstance(text, str) else None

    @property
    def chat_id(self) -> Optional[int]:
        chat_id = self.params.get("chat_id")
        if isinstance(chat_id, int):
            return chat_id
        if isinstance(chat_id, str):
            try:
                return int(chat_id)
            except ValueError:
                return None
        return None


@dataclass
class _PendingFailure(object):
    description: str
    error_code: int = 400


class FakeTelegramServer(object):
    """Threaded fake implementation of the subset of the Bot API we need."""

    def __init__(
        self,
        token: str = TEST_BOT_TOKEN,
        bot_username: str = TEST_BOT_USERNAME,
        bot_id: int = TEST_BOT_ID,
    ):
        self.token = token
        self.bot_username = bot_username
        self.bot_id = bot_id

        self._calls: list[ApiCall] = []
        self._lock = threading.Lock()
        self._sequence = itertools.count(1)
        self._message_ids = itertools.count(1)

        self._pending_failures: dict[str, deque[_PendingFailure]] = (
            defaultdict(deque)
        )
        self._response_overrides: dict[str, Any] = {}
        self._queued_updates: deque[dict[str, Any]] = deque()

        self._httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), _FakeBotApiRequestHandler
        )
        self._httpd.fake_server = self  # type: ignore[attr-defined]
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=lambda: self._httpd.serve_forever(poll_interval=0.02),
            name="fake-telegram-api",
            daemon=True,
        )
        self._started = False

    # ------------------------------------------------------------------ #
    # lifecycle
    # ------------------------------------------------------------------ #
    def start(self) -> FakeTelegramServer:
        if not self._started:
            self._thread.start()
            self._started = True
        return self

    def stop(self) -> None:
        if self._started:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._thread.join(timeout=5)
            self._started = False

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def api_base_url(self) -> str:
        """Value to pass to ``Bot(base_url=...)`` / ``ApplicationBuilder``."""
        return f"{self.url}/bot"

    def __enter__(self) -> FakeTelegramServer:
        return self.start()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()

    # ------------------------------------------------------------------ #
    # inspection helpers
    # ------------------------------------------------------------------ #
    def clear_calls(self) -> None:
        with self._lock:
            self._calls.clear()

    def reset(self) -> None:
        """Clear recorded calls and any injected failures/overrides/updates."""
        with self._lock:
            self._calls.clear()
            self._pending_failures.clear()
            self._response_overrides.clear()
            self._queued_updates.clear()

    @property
    def call_count(self) -> int:
        with self._lock:
            return len(self._calls)

    def calls(self, method: Optional[str] = None) -> list[ApiCall]:
        with self._lock:
            calls = list(self._calls)
        if method is None:
            return calls
        return [call for call in calls if call.method == method]

    def calls_after(self, mark: int) -> list[ApiCall]:
        with self._lock:
            return [call for call in self._calls if call.sequence > mark]

    def last_sequence(self) -> int:
        """Sequence number of the most recent recorded call (0 if none)."""
        with self._lock:
            if not self._calls:
                return 0
            return self._calls[-1].sequence

    def last_call(self, method: str) -> Optional[ApiCall]:
        matching = self.calls(method)
        return matching[-1] if matching else None

    def sent_texts(self, method: str = "sendMessage") -> list[str]:
        return [
            call.text
            for call in self.calls(method)
            if isinstance(call.text, str)
        ]

    def edited_texts(self) -> list[str]:
        return self.sent_texts("editMessageText")

    # ------------------------------------------------------------------ #
    # failure / update injection
    # ------------------------------------------------------------------ #
    def fail_next(
        self,
        method: str,
        description: str = "Bad Request",
        error_code: int = 400,
    ) -> None:
        """Make the next call to ``method`` return a Bot API error."""
        with self._lock:
            self._pending_failures[method].append(
                _PendingFailure(description=description, error_code=error_code)
            )

    def set_response(self, method: str, result: Any) -> None:
        """Override the result returned for a Bot API method."""
        with self._lock:
            self._response_overrides[method] = result

    def clear_response_override(self, method: str) -> None:
        with self._lock:
            self._response_overrides.pop(method, None)

    def enqueue_update(self, update: dict[str, Any]) -> None:
        """Queue a raw update to be returned by ``getUpdates``."""
        with self._lock:
            self._queued_updates.append(copy.deepcopy(update))

    # ------------------------------------------------------------------ #
    # request handling (called from the HTTP server thread)
    # ------------------------------------------------------------------ #
    def _next_message_id(self) -> int:
        return next(self._message_ids)

    def _bot_user(self) -> dict[str, Any]:
        user = bot_user_dict()
        user["id"] = self.bot_id
        user["username"] = self.bot_username
        return user

    def _make_chat(self, params: dict[str, Any]) -> dict[str, Any]:
        raw_chat_id = params.get("chat_id")
        if raw_chat_id is None:
            raw_chat_id = params.get("from", {}).get("id", 0)
        if isinstance(raw_chat_id, str):
            try:
                chat_id: int | str = int(raw_chat_id)
            except ValueError:
                chat_id = raw_chat_id
        else:
            chat_id = raw_chat_id

        chat_type = params.get("_chat_type")
        if not isinstance(chat_id, int):
            chat_type = chat_type or "private"
        elif chat_id < 0:
            chat_type = chat_type or "group"
        else:
            chat_type = chat_type or "private"

        chat: dict[str, Any] = {"id": chat_id, "type": chat_type}
        if chat_type != "private":
            chat["title"] = "Test chat"
        return chat

    def _make_message(
        self,
        params: dict[str, Any],
        text: Optional[str],
        message_id: Optional[int] = None,
    ) -> dict[str, Any]:
        message: dict[str, Any] = {
            "message_id": (
                message_id
                if message_id is not None
                else self._next_message_id()
            ),
            "date": int(time.time()),
            "chat": self._make_chat(params),
            "from": self._bot_user(),
        }
        if text is not None:
            message["text"] = text
        # ``Message.reply_markup`` is an InlineKeyboardMarkup. Reply keyboards
        # are not echoed back by the real Bot API and PTB refuses to parse
        # them here, so only echo inline keyboards.
        reply_markup = params.get("reply_markup")
        if (
            isinstance(reply_markup, dict)
            and "inline_keyboard" in reply_markup
        ):
            message["reply_markup"] = reply_markup
        return message

    def _dispatch(
        self, method: str, params: dict[str, Any]
    ) -> tuple[Any, Optional[_PendingFailure]]:
        with self._lock:
            failure: Optional[_PendingFailure] = None
            if self._pending_failures[method]:
                failure = self._pending_failures[method].popleft()
            override_present = method in self._response_overrides
            override = self._response_overrides.get(method)

        if failure is not None:
            return None, failure

        if override_present:
            result = copy.deepcopy(override)
        else:
            result = self._default_result(method, params)

        sequence = next(self._sequence)
        call = ApiCall(
            sequence=sequence,
            method=method,
            params=copy.deepcopy(params),
            result=copy.deepcopy(result),
        )
        with self._lock:
            self._calls.append(call)
        return result, None

    def _default_result(self, method: str, params: dict[str, Any]) -> Any:
        if method == "getMe":
            return self._bot_user()
        if method == "getUpdates":
            with self._lock:
                updates = list(self._queued_updates)
                self._queued_updates.clear()
            return updates
        if method == "sendMessage":
            return self._make_message(params, params.get("text"))
        if method in (
            "editMessageText",
            "editMessageCaption",
            "editMessageReplyMarkup",
        ):
            raw_message_id = params.get("message_id")
            try:
                message_id = int(raw_message_id)
            except (TypeError, ValueError):
                message_id = None
            text = params.get("text")
            return self._make_message(
                params,
                text if isinstance(text, str) else None,
                message_id=message_id,
            )
        if method == "sendInvoice":
            title = params.get("title")
            return self._make_message(
                params, title if isinstance(title, str) else "Invoice"
            )
        if method in ("sendPhoto", "sendDocument", "sendAnimation"):
            caption = params.get("caption")
            return self._make_message(
                params, caption if isinstance(caption, str) else None
            )
        if method == "getChat":
            return self._make_chat(params)
        if method == "getChatMember":
            return {
                "status": "member",
                "user": self._bot_user(),
            }
        # answerCallbackQuery, answerPreCheckoutQuery, setMyCommands,
        # deleteMessage, deleteWebhook, setWebhook, refundStarPayment,
        # sendChatAction, ...
        return True

    def _record_failed_call(
        self,
        method: str,
        params: dict[str, Any],
        failure: _PendingFailure,
    ) -> None:
        call = ApiCall(
            sequence=next(self._sequence),
            method=method,
            params=copy.deepcopy(params),
            result=None,
            error=failure.description,
        )
        with self._lock:
            self._calls.append(call)


class _FakeBotApiRequestHandler(BaseHTTPRequestHandler):
    """Routes ``/bot<token>/<method>`` requests to the fake server."""

    server: ThreadingHTTPServer

    def log_message(self, format, *args):  # noqa: A002 - stdlib signature
        # Keep pytest output clean.
        pass

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - stdlib signature
        fake: FakeTelegramServer = getattr(self.server, "fake_server")
        content_length = int(self.headers.get("Content-Length", "0") or 0)
        raw_body = self.rfile.read(content_length) if content_length else b""
        content_type = (self.headers.get("Content-Type") or "").lower()
        try:
            if "application/json" in content_type:
                params = json.loads(raw_body.decode("utf-8") or "{}")
            else:
                # PTB sends form-urlencoded data whose values are individually
                # JSON-encoded (strings stay raw, ints/dicts/lists are JSON).
                params = _decode_form_params(raw_body.decode("utf-8"))
            if not isinstance(params, dict):
                raise ValueError("request body is not an object")
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
            self._send_json(
                400,
                {
                    "ok": False,
                    "error_code": 400,
                    "description": "Bad Request: malformed request body",
                },
            )
            return

        path_parts = self.path.strip("/").split("/")
        if len(path_parts) < 2:
            self._send_json(
                404,
                {
                    "ok": False,
                    "error_code": 404,
                    "description": "Not Found",
                },
            )
            return

        raw_token = path_parts[0]
        method = path_parts[-1]
        if not raw_token.startswith("bot"):
            self._send_json(
                404,
                {
                    "ok": False,
                    "error_code": 404,
                    "description": "Not Found",
                },
            )
            return

        token = raw_token[3:]
        if token != fake.token:
            self._send_json(
                401,
                {
                    "ok": False,
                    "error_code": 401,
                    "description": "Unauthorized",
                },
            )
            return

        result, failure = fake._dispatch(method, params)
        if failure is not None:
            fake._record_failed_call(method, params, failure)
            self._send_json(
                failure.error_code,
                {
                    "ok": False,
                    "error_code": failure.error_code,
                    "description": failure.description,
                },
            )
            return

        self._send_json(200, {"ok": True, "result": result})

    def do_GET(self) -> None:  # noqa: N802 - stdlib signature
        # Useful for a quick health check from tests/scripts.
        if self.path.rstrip("/") == "":
            self._send_json(200, {"ok": True, "result": True})
            return
        self._send_json(
            404,
            {
                "ok": False,
                "error_code": 404,
                "description": "Not Found",
            },
        )


def calls_for(calls: Iterable[ApiCall], method: str) -> list[ApiCall]:
    return [call for call in calls if call.method == method]


def _decode_form_value(raw_value: str) -> Any:
    """Decode one form-urlencoded Bot API parameter value.

    PTB's ``RequestData.json_parameters`` keeps strings as-is and JSON-encodes
    everything else. Only decode values that look structurally JSON-y so that
    plain strings such as ``"1"`` or ``"{}"``-shaped user text keep their
    original type where possible.
    """
    stripped = raw_value.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            return json.loads(stripped)
        except json.JSONDecodeError:
            return raw_value
    if stripped in ("true", "false", "null"):
        return json.loads(stripped)
    return raw_value


_NUMERIC_PARAM_NAMES = frozenset(
    {
        "chat_id",
        "message_id",
        "from_chat_id",
        "user_id",
        "total_amount",
        "offset",
        "limit",
        "timeout",
        "max_connections",
    }
)


def _decode_form_params(raw_body: str) -> dict[str, Any]:
    pairs = parse_qsl(raw_body, keep_blank_values=True)
    params: dict[str, Any] = {}
    for key, value in pairs:
        if key in _NUMERIC_PARAM_NAMES:
            try:
                params[key] = int(value)
                continue
            except ValueError:
                pass
        params[key] = _decode_form_value(value)
    return params

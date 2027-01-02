"""
The bot's data layer.

* `database.backend` - the `rcv_db_py` connection pool, clock and escape hatch.
* `database.schema`  - schema bootstrap (`initialize_db`), DSN building and the
  test-only `truncate_all`.
* `database.api.*`   - every query the bot runs, one module per table group.
* `database.errors`  - `DoesNotExist` / `MultipleObjectsReturned`.
* `database.chat_context` - the pydantic conversation-state payloads.
"""

from . import api, backend
from .chat_context import (
    ChatContextStateTypes,
    MessageContextStateTypes,
    SerializableChatContext,
    SerializableMessageContext,
)
from .errors import DoesNotExist, MultipleObjectsReturned
from .schema import (
    initialize_db, schema_sql, truncate_all, upgrade_legacy_schema
)
from .subscription_tiers import SubscriptionTiers
from .types import UserID

__all__ = [
    "api",
    "backend",
    "ChatContextStateTypes",
    "MessageContextStateTypes",
    "DoesNotExist",
    "MultipleObjectsReturned",
    "SerializableChatContext",
    "SerializableMessageContext",
    "SubscriptionTiers",
    "UserID",
    "initialize_db",
    "schema_sql",
    "truncate_all",
    "upgrade_legacy_schema",
]

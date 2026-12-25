"""
Schema bootstrap and the maintenance helpers that operate on whole tables.

`database/schema.sql` is the single source of truth for the DDL: it is what
`initialize_db()` applies at startup, what the rust integration tests replay
against `rcv_db`, and what the test harness truncates between cases.
"""

from __future__ import annotations

import pathlib
from urllib.parse import quote

from database import backend

SCHEMA_PATH = pathlib.Path(__file__).with_name("schema.sql")

# child tables first: truncation and FK-safe deletes must not trip a constraint
TABLES = (
    "voterankings",
    "pollwinners",
    "pollvoters",
    "polloptions",
    "usernamewhitelist",
    "chatwhitelist",
    "payments",
    "supporttickets",
    "callbackcontextstate",
    "messagecontextstate",
    "polls",
    "users",
)

DEFAULT_PORT = 3306


def schema_sql() -> str:
    return SCHEMA_PATH.read_text(encoding="utf-8")


def build_url(
    name: str,
    user: str,
    password: str,
    host: str = "localhost",
    port: int = DEFAULT_PORT,
) -> str:
    """
    Assemble a `mysql://` DSN from the config fields.

    User, password and database name are percent-encoded so credentials with
    `@ : / # ? & = + $ , ;` or non-ASCII characters cannot corrupt the DSN.
    """
    return (
        f"mysql://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:{int(port)}/{quote(name, safe='')}"
    )


def initialize_db(db_config, url: str | None = None) -> None:
    """
    Open the connection pool and create any missing tables.

    Idempotent: the pool is created once per process, and every statement in
    `database/schema.sql` is `CREATE TABLE IF NOT EXISTS`.
    """
    if url is None:
        url = build_url(
            name=db_config.name,
            user=db_config.user,
            password=db_config.password,
            host=getattr(db_config, "host", "localhost"),
            port=getattr(db_config, "port", None) or DEFAULT_PORT,
        )
    backend.init(url)
    backend.execute_batch(schema_sql())


def truncate_all() -> None:
    """
    Empty every table, resetting auto-increment counters.

    Test isolation only (the harness calls it between cases): bot code never
    wipes the database. `FOREIGN_KEY_CHECKS` is disabled for the duration so
    the truncation order does not matter.
    """
    statements = ["SET FOREIGN_KEY_CHECKS = 0"]
    statements += [f"TRUNCATE TABLE `{table}`" for table in TABLES]
    statements.append("SET FOREIGN_KEY_CHECKS = 1")
    backend.execute_batch(";\n".join(statements) + ";")

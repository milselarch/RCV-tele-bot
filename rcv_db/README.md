# rcv_db

Rust port of the rcv_bot database layer (python peewee → diesel/MySQL,
targeting MariaDB for deployment).

Query functions are free functions taking `&mut MysqlConnection` as their
first argument, mirroring the python module-level helpers; everything is
re-exported through `rcv_db::prelude`.

## Module map

| python | rust |
|---|---|
| `database/users.py::Users` | `users.rs` — `get_by_tele_id`, `select_by_username`, `get_or_create_by_tele_id`, `upsert_username`, `update`, `batch_insert`, `delete_account`, `prune_deleted_users` |
| `database/payments.py::Payments` | `payments.rs` — `create`, `get`, `update`, `prune_expired`, `list_by_user` |
| `database/payments.py::SupportTickets` | `payments.rs` — `create_support_ticket`, `get_support_ticket`, `list_support_tickets` |
| `database/callback_context_state.py` | `contexts.rs` — `callback_get`, `callback_save_state`, `callback_delete_context`, `prune_expired_callback_contexts` |
| `database/message_context_state.py` | `contexts.rs` — `message_get`, `message_save_state`, `message_delete_context`, `prune_expired_message_contexts` |
| `database/database.py::Polls` | `polls.rs` — `create`, `create_many`, `get`, `get_is_closed`, `get_as_creator`, `read_poll_metadata`, `owned_polls`, `count_polls_created`, `update`, `set_closed`, `set_poll_status`, `delete_owned`, `bump_num_voters`, `bump_num_votes`, `bump_deleted_voters` |
| `database/database.py::ChatWhitelist` | `whitelists.rs` — `get_or_create`, `is_whitelisted`, `get`, `batch_insert` |
| `database/database.py::UsernameWhitelist` | `whitelists.rs` — `usernamewhitelist_batch_insert`, `username_get`, `set_user_id`, `usernames_for_poll`, `rows_for_poll` |
| `database/database.py::PollOptions` | `vote_rows.rs` — `options_for_poll`, `option_get`, `options_batch_insert` |
| `database/database.py::PollVoters` | `vote_rows.rs` — `poll_voter_get_or_create`, `poll_voter_get`, `voters_for_poll`, `voters_batch_insert`, `mark_voted`, `has_voted` |
| `database/database.py::VoteRankings` | `vote_rows.rs` — `insert_rankings`, `clear_rankings_for_poll_voter`, `rankings_for_poll`, `cast_vote` |
| `database/database.py::PollWinners` | `vote_rows.rs` — `read_poll_winner_id`, `save_poll_winner`, `delete_winner_for_poll` |
| `bot.py::_set_poll_status` | `polls.rs::set_poll_status` (clear winner + flip `closed`, atomically) |
| `database/subscription_tiers.py` | `types.rs::SubscriptionTiers` (+ `max_voters()` / `max_polls()`) |
| `helpers/constants.py` | `constants.rs` |
| `database/db_helpers.py` (`BaseModel`, `get_or_create`, …) | `models.rs` value structs + the per-module `get_or_create*` fns |
| `db.atomic()` | `connection::atomic(conn, \|tx\| { … })` (`conn` may be bare or pooled) |
| peewee `Proxy` reconnect behaviour | `pool` — `pool_url`, `pool`, `get`, `PoolConfig` (r2d2) |
| `Polls`/`PollVoter` table layout | `schema.rs` (diesel `table!` macros, mirrors the migrations) |

Mapping rules:

- peewee `DoesNotExist` → `Err(DbError::NotFound)`; every other diesel error
  stays a `DbError::Database`, so a dropped connection never masquerades as
  "no row". Failures to *connect* get their own variant,
  `DbError::Connection`, which `DbError::is_retryable()` reports as safe to
  replay (as are pool exhaustion and `ClosedConnection` / deadlock errors).
- `build_from_fields(...)` → plain value structs (`NewUser`, `NewPoll`, …);
  every `NOT NULL` column without a DB default is a field on them, so strict
  mode can never reject an insert.
- `get_or_create()` → `get_or_create*` fns returning `(row, created)`.
- `update({...}).where(...)` → `update(conn, id, &XUpdate { .. })`; only `Some`
  fields are written, `None` means "leave alone", and nullable columns use
  `Option<Option<T>>` so `Some(None)` clears them (`UserUpdate::username` /
  `deleted_at`, `PaymentUpdate::refunded_at`). A nullable column written through
  a value struct instead of an update (`PollWinner::option_id`,
  `NewPollWinner::option_id`) is a plain `Option<T>`; clearing it goes through
  `vote_rows::save_poll_winner(conn, poll_id, None)`.
- counter increments (`F()` expressions) → `bump_*` helpers issuing a single
  `SET col = col + 1`, never a read-modify-write.
- row structs derive `Queryable + Selectable`, so `Table::as_select()` is
  available and the struct↔column mapping is compile-checked (a renamed or
  retyped field breaks the build instead of shifting a positional read). See
  `models::tests::row_structs_map_onto_their_tables`.
- `db.atomic()` blocks → `connection::atomic(conn, |tx| { … })`, rollback on `Err`.

## Connections

`connection::connect` / `connect_url` return a bare `MysqlConnection`; use them
for one-shot scripts and tests. Long-running processes should share a pool from
`pool`, because MariaDB severs connections idle past `wait_timeout` and a bare
connection then fails with "server has gone away" — the failure mode peewee's
`Proxy` hides from the python bot.

The host and port are separate arguments (`host` is a bare hostname; use
`connection::DEFAULT_PORT` for 3306), so a port can neither be lost nor
specified twice. Only `connect_url` / `pool_url` take a whole DSN — use those
for IPv6 literals or unix sockets.

```rust
let pool = pool::pool(host, port, user, password, dbname)?;  // or pool_url / *_with
let mut conn = pool::get(&pool)?;                       // pinged, replaced if dead
let (user, _) = users::get_or_create_by_tele_id(&mut conn, tele_id, None)?;
atomic(&mut conn, |tx| polls::bump_num_votes(tx, poll_id))?;
```

`PooledConn` derefs to `MysqlConnection`, so it is accepted anywhere the crate
takes a connection, and `atomic` accepts either. Defaults (`PoolConfig`):
10 connections, idle conns retired after 10 min, hard lifetime 30 min, and a
ping on every checkout — that last one is what converts a server-side kill into
an invisible reconnect. Note `pool`/`pool_url` open one connection eagerly, so a
misconfigured database blocks for `connection_timeout` (30 s) at startup rather
than failing on first query; lower it if you need faster failure.

Startup connects return `DbError::Connection`; checkout failures return
`DbError::Pool`. Both satisfy `DbError::is_retryable()`, so one retry policy
covers "server is not up yet" and "pool is momentarily saturated":

```rust
loop { match pool::get(&pool) { Ok(c) => break c, Err(e) if e.is_retryable() && n < 3 => n += 1, Err(e) => return Err(e) } }
```

## Build

The mysql driver links `libmysqlclient` dynamically; a static link does not run
on this musl host.

```
apk add gcc musl-dev pkgconf mariadb-connector-c-dev   # Debian/Ubuntu: build-essential pkg-config libmariadb-dev
export RUSTFLAGS="-C target-feature=-crt-static"

cargo check
cargo test --lib      # unit tests only, no database needed
```

A bare `cargo test` also builds and runs `tests/integration.rs`, which needs a
live MariaDB and **fails** when `RCV_DB_TEST_URL` is unset (see below).

## Integration tests

```
RCV_DB_TEST_URL='mysql://rcv:rcv@127.0.0.1:3307/rcv_test' cargo test --test integration
```

The suite **fails** if `RCV_DB_TEST_URL` is unset (a skipped run must not look
like a passing build) and refuses any database whose name is not `test` and does
not end with `_test`, since it drops and recreates every table.

The schema comes from `tests/production_schema.sql`, a `mysqldump --no-data` of
a MariaDB instance whose tables were created by the real python path
(`setup.py::initialize_db` → `create_tables(get_tables(), safe=True)` after
migrations 001/002). It is the production DDL, not a DDL this crate invented,
so column names, nullability, index and FK layout are exercised exactly as
deployed.

The file was verified byte-for-byte identical to a fresh dump of a database
built by that python path (peewee 4.5.3 against MariaDB 11.4), so the column
order, index names, collation and inline `CHECK (special_value < 0)` are the
real ones, not a plausible reconstruction. To regenerate:

```
python3 -m venv /tmp/pwvenv
/tmp/pwvenv/bin/pip install peewee pymysql pydantic pydantic-yaml pytest result
PYTHONPATH=/workspace/rcv_bot /tmp/pwvenv/bin/python -c '
import pymysql; pymysql.install_as_MySQLdb()
from database.setup import DB, database_proxy
from database.database import get_tables
db = DB(database="peewee_truth", user="rcv", password="rcv",
        host="127.0.0.1", port=3307, charset="utf8mb4")
database_proxy.initialize(db); database_proxy.connect()
database_proxy.create_tables(get_tables(), safe=True)'
mariadb-dump --no-data --skip-comments --skip-add-drop-table peewee_truth \
  > tests/production_schema.sql
```

Coverage (33 tests) targets the defects found during review rather than only
happy paths: strict-mode inserts with no DB defaults, `num_active_voters`,
tie-vs-not-computed winner storage, ranking order
(`poll_voter_id, ranking`) that `PyVotesCounter` relies on, `cast_vote`
atomicity, the `delete_account` cascade over open/closed polls, all four prune
cutoffs, `utf8mb4` round-trips, and the callback/message context tables being
distinct. The pooling tests assert the property the pool exists for: a
connection killed server-side (`KILL CONNECTION`, i.e. what `wait_timeout` does)
is replaced on the next checkout instead of surfacing as "server has gone away".

## Local dev environment (this VM)

The harness sandbox is ephemeral (`/tmp` is tmpfs, no packages preinstalled)
while `/workspace` persists, so the dev database lives in `/workspace/.devdb`
and `scripts/devdb.sh` (repo root) bootstraps everything idempotently:

```
. scripts/devdb.sh     # apk deps, MariaDB 11.4 on :3307, rcv_test, env vars
```

It starts `mysqld` with `--socket=/tmp/rcvdev.sock --port=3307
--skip-networking=0` (`my.cnf.d/mariadb-server.cnf` disables TCP by default,
and the tests connect over `127.0.0.1`), then exports `RCV_DB_TEST_URL` plus the
`RUSTUP_HOME` / `CARGO_HOME` / `PATH` / `RUSTFLAGS` shown below. `rcv_test` is
the scratch database for this suite; `peewee_truth` (created by the python
bootstrap above) is only needed when regenerating the fixture.

The rust toolchain lives at `/workspace/.toolchain` and its binaries are not on
`PATH`. Both the concrete toolchain bin and the `cargo/bin` rustup shim work
once the two home variables are set; the concrete bin is the most predictable:

```
RUSTUP_HOME=/workspace/.toolchain/rustup \
CARGO_HOME=/workspace/.toolchain/cargo \
PATH=/workspace/.toolchain/rustup/toolchains/stable-x86_64-unknown-linux-musl/bin:$PATH \
RUSTFLAGS='-C target-feature=-crt-static' \
RCV_DB_TEST_URL='mysql://rcv:rcv@127.0.0.1:3307/rcv_test' \
cargo test --offline
```

## Time zone contract

Every timestamp this crate writes is **UTC**, and values are read back as the
naive `DATETIME` MariaDB holds — no conversion happens in either direction.
Two obligations follow:

- **The python backend must pass UTC too.** It shares these tables, and its
  `datetime.datetime.now()` is host-local; run it with `TZ=UTC` (or switch it to
  `datetime.datetime.now(datetime.timezone.utc)`). The peewee layer forwards
  naive datetimes unchanged, exactly like this crate, so a mixed-zone pair of
  writers silently skews every cutoff comparison.
- **Do not use SQL time functions** (`NOW()`, `CURRENT_TIMESTAMP`) against these
  columns: they yield server-local time and reintroduce the same skew. Bind
  `connection::now()` instead.

Timestamps are truncated to whole seconds before being sent, matching the
`DATETIME` (not `DATETIME(6)`) columns, so a value written and read back is
bit-identical.

## Deliberate behavioural divergences from the python port

1. **`users::delete_account` keeps username-whitelist grants.** Python deletes
   the user row and lets `ON DELETE CASCADE` drop the matching
   `usernamewhitelist` rows. This crate nulls their `user_id` instead, so a
   `(poll_id, username)` grant outlives the account: re-registering the same
   username later (or `prune_deleted_users` running) does not revoke the vetting
   the poll already performed. Rows read back as "unlinked but still granted".
2. **Errors are not swallowed.** Any error that is not "row not found"
   propagates (`DbError::Database` / `DbError::Connection` / `DbError::Pool`)
   instead of collapsing to a falsy/`None` result, so a dead connection can
   never be mistaken for "not whitelisted" or "no winner".
3. **`PollMetadata` is explicit.** It exposes `num_voters`, `num_deleted`,
   `num_active_voters`, `num_votes`, `open_registration` and both timestamps as
   separate fields rather than python's computed properties.
4. **The poll-winner cache is keyed on `poll_id` alone.**
   `vote_rows::save_poll_winner` overwrites an existing winner row instead of
   python's `PollWinners.build_from_fields(...).get_or_create()`, which filters
   on `(poll_id, option_id)` and would insert a *second* row for a poll whose
   recomputed winner differs — after which `read_poll_winner_id`'s
   `WHERE poll_id = ?` would raise `MultipleObjectsReturned`. Re-running the
   tally is now idempotent. `read_poll_winner_id` also returns `Ok(None)` for a
   stored tie (`option_id IS NULL`); the python original dereferences
   `poll_winner.option.id` and raises `AttributeError` in that case.
5. **`VoteRankings` insert path validates "exactly one of `option_id` /
   `special_value`"** (`NewVoteRanking::new`), because the schema's
   `CHECK (special_value < 0)` cannot express it (it permits both being NULL).
   The `database/api/vote_rows.py` peewee branch performs the same check so the
   two backends reject the same inputs.
6. **Paid voter-limit increases are one transaction.**
   `payments::apply_voter_increase` raises `polls.max_voters` and sets
   `payments.processed` inside a single transaction, mirroring the
   `db.atomic()` block in `payment_handlers.py`. Neither write can land without
   the other, so a crash cannot sell voters that were never recorded.

## Known gaps

- `VoteRankings.special_value`'s `CHECK (special_value < 0)` exists only if the
  tables were created from the peewee models (`create_tables`); migration 001
  does not declare it. The Rust side enforces the invariant in
  `NewVoteRanking::new` instead of relying on the constraint.
- `tests/production_schema.sql` is transcribed by hand from
  `migrations/001_migrations.py` plus `database/*.py`; keep the two in sync when
  the python models change.

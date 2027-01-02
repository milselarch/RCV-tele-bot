# Porting the DB layer to `rcv_db` (Rust)

Status: **complete — all five phases done.** Peewee is gone: `database/api/*`
calls the `rcv_db_py` bridge directly, `database/schema.sql` replaced the ORM
models and `peewee-migrate` history, and the `RCV_DB_BACKEND` switch and the old
`database/{database,users,payments,db_helpers,setup}.py` helpers were deleted.
`tests/test_database.py` covers the api layer against a real MariaDB, and
`unittests/` runs the whole bot against it.

The goal is to move every database access in the Python bot onto the Rust
`rcv_db` crate. Python must stop issuing SQL through peewee while keeping the
same behaviour, so the app is switched table-by-table behind a backend switch.

## Architecture

```
python call site
      |  database.api.<submodule>.<function>(...)
      v
database/api/*.py  ---->  database.backend (pool, clock, execute_batch)
      |  backend.rust() -> Db handle (staticmethods, typed by rcv_db_py.pyi)
      v
rcv_db_py (pyo3 bindings)  ---->  rcv_db (diesel)
```

* `database/api/` - one module per table group (`users`, `polls`, `options`,
  `voters`, `vote_rows`, `winners`, `whitelists`, `payments`, `contexts`,
  `misc`). Each function calls a named method on the bridge's `Db` handle and
  converts the returned rows into lightweight dataclasses; the api layer is the
  **only** place that knows the bridge exists.
* `database/backend.py` - the process-wide `r2d2` pool (`init` / `rust`), the
  crate clock (`now`) and `execute_batch` (schema bootstrap + test fixtures).
  It also re-exports the bridge's exception classes, so `database/api/*` writes
  `except backend.NotFound` and never imports the extension itself.
* `database/schema.py` + `database/schema.sql` - schema bootstrap and
  DSN building.
* `rcv_db_py` - thin pyo3 wrapper: borrows a pooled connection per call,
  converts values in and out, and maps `DbError` onto `rcv_db_py` exceptions.
* `rcv_db` - the diesel implementation of every query.

Connection parameters come from the config (`database.name/user/password/host/
port`) or `RCV_DB_URL` / `DATABASE_URL`; the tests use `RCV_DB_TEST_URL`.

## Phases

| phase | scope | state |
| --- | --- | --- |
| 1 | `rcv_db` crate fixes (schema, errors, semantics), `rcv_db_py`, test DB + parity test harness | done |
| 2 | leaf tables: payments + support tickets, chat/username whitelists, callback/message context state, timestamps + pruning | **done** |
| 3 | users (lookup/upsert/get_or_create, `delete_account`, `prune_deleted_users`) | **done** |
| 4 | polls, poll options, poll voters, vote rows, poll winners (incl. the tally flow and the poll-creation batch inserts) | done — api modules + every call site rewired |
| 5 | delete the peewee implementations of the ported api modules and the `RCV_DB_BACKEND` switch, then remove the peewee models/migrations and the remaining db helpers | **done** |

## Phase 2 notes

* Context JSON state (`state` / `last_updated_at`) is kept in the api layer:
  `contexts.callback_save_state(state_json)` / `message_save_state(state_json)`
  write the encoded JSON string, mirroring `SerializableChatContext.save_state`.
* `users.delete_account` is atomic in the Rust backend: the poll deletions, the
  `deleted_voters` increments and the final user delete happen in one
  transaction (the peewee version did the same inside `db.atomic()`).
* `polls.update` is still called from `users.update` paths through the api; that
  path is revisited in phase 3 where the poll modules get their atomic helpers.

## Phase 3 notes

* `database/api/users.py` returns `UserRow`, an immutable snapshot with the
  slice of the peewee model's interface the handlers use (`get_user_id`,
  `get_tele_id`, `is_deleted`, `get_subscription_tier`, `get_owned_polls`).
  `ModifiedTeleUpdate.user` is therefore a `UserRow` and handler code that only
  reads user fields is backend-agnostic.
* `user_get_or_create` is keyed on `tele_id` alone and returns the existing row
  untouched (`created=False`). peewee's `BoundRowFields.get_or_create` filters
  on *every* supplied field, so a mismatched username made it raise on the
  duplicate key; the admin "user already exists, use --force" path expects the
  existing row to win, so the api layer implements that contract for both
  backends.
* `user_upsert_username` is one `INSERT ... ON DUPLICATE KEY UPDATE
  username = ?` in both backends. `bot.py` has two admin sites, the second
  passing `preserve=[Users.id]`; on MySQL that is the same statement.
* Every user write goes through the partial-update struct, so no read-then-write
  window: `user_soft_delete` (the `/delete` scheduling step) is a single
  `UPDATE users SET deleted_at = ?`, and `credits` / `subscription_tier` are
  never clobbered by an update that does not mention them.
* `user_delete_account` performs the poll deletions, the `deleted_voters`
  increments (one `SET deleted_voters = deleted_voters + 1` per open poll) and
  the final user delete in one Rust transaction.
* Call sites migrated in phase 3: `bot_middleware` (through `tele_helpers`),
  `bot.py` (admin user create/lookup, `/polls`, `/delete`, vote-count and
  viewer handlers), `poll_service.py` (username resolution + the vote path user
  load), `handlers/inline_keyboard_handlers.py` (registration user load).
  The two remaining `Users.build_from_fields` uses in `helpers/chat_contexts.py`
  and `tele_helpers.py` construct rows for `PollBuilderTemplate`, i.e. they
  belong to the poll-creation transaction and move in phase 4.

## Phase 4 notes (api modules)

`database/api/{polls,options,voters,vote_rows,winners}.py` follow the phase-2/3
pattern — immutable row dataclasses and one function per call-site idiom (while
both backends existed, each function also had a `backend.is_rust()` dispatch;
phase 5 deleted the peewee side).

* `polls.poll_create` takes `close_time` explicitly and writes every column
  (finding §1), so it works under `STRICT_TRANS_TABLES`; `poll_create_many`
  takes `(desc, creator_id, open_time, close_time, vote_algorithm,
  open_registration, max_voters, auto_refill)` rows and returns the row count.
* `polls.poll_update` is a partial `UPDATE`, never a read-modify-write; the
  counter bumps (`poll_bump_num_voters` / `_num_votes` / `_deleted_voters`) are
  single `SET x = x + 1` statements, and `poll_set_poll_status` flips `closed`
  and drops the cached winner in one transaction.
* `options.poll_options_for_poll` is ordered by `option_number` on both
  backends — display order, the `/vote` number mapping and the tally all
  depend on it.
* `voters.poll_voter_get` keeps the peewee `Result` shape (`Err(DoesNotExist)`
  = "not registered", the auto-enrol trigger in `poll_service`), and
  `poll_voters_with_users` mirrors `bot.py`'s left join, so a registration
  whose account was deleted comes back as `(row, None)`.
* `vote_rows.vote_cast` is the single vote transaction (delete + insert + mark
  voted + bump `num_votes`, returning `is_first_vote`), and
  `vote_rankings_for_poll` is ordered `(poll_voter_id, ranking)` on both
  backends — `PyVotesCounter` flushes per voter and relies on that adjacency.
  `option_id`/`special_value` exclusivity is validated in the api layer too, so
  the peewee branch cannot store what rust rejects.
* `whitelists.username_whitelist_get` / `_rows_for_poll` /
  `_get_or_create` / `_set_user_id` return `UsernameWhitelistRow`, a snapshot
  with `id`, `poll_id`, `user_id`, `username`. Call sites that used
  `whitelist_entry.user.username` now resolve the account through
  `users.user_get_by_id(entry.user_id)`, so the whitelist read no longer drags
  a join along.
* `payments.payment_apply_voter_increase` is the `_process_payment`
  transaction: raise `max_voters` and set `processed` in one transaction
  (`VoterIncrease` on the Rust side), so a crash between the two writes can
  never grant voters that were not paid for.
* `winners.poll_winner_read_id` fixes the pre-port tie bug: `Ok(None)` for a
  stored tie, `Err(DoesNotExist)` only when no row exists.
  `poll_winner_get_or_create` keeps at most one row per poll on both backends
  (see the divergence list in `rcv_db/README.md`).

* Call sites migrated in phase 4: `bot.py` (`/has_voted`, poll-creation limit,
  admin registration, `/view_votes`, `_set_poll_status`, title/algorithm
  edits, `/whitelist_username`, `/delete`, `/voters`),
  `poll_service.py` (`register_voter`, the whitelist claim +
  `_whitelist_username_for_poll`, `register_vote`, `unverified_read_poll_info`,
  `get_poll_closed`, `get_poll_as_owner`, `has_access_to_poll*`),
  `handlers/inline_keyboard_handlers.py` (`_register_voter`, the delete and
  add-vote callbacks), `handlers/chat_context_handlers.py` (poll creation,
  close-poll, title/limit edits), `handlers/payment_handlers.py` +
  `handlers/start_handlers.py` (voter-limit invoices), `helpers/rcv_tally.py`
  and `bot.py::view_all_polls` (`poll_owned_polls`).
* The `db.atomic()` blocks around registration and voting now live *inside*
  the api/rust layer (`poll_voter_register`, `vote_cast`,
  `payment_apply_voter_increase`, `poll_set_poll_status`), so handler code
  holds no locks across `await` points any more.

## Phase 5 notes (peewee removed)

* `database/schema.sql` is now the single source of truth for the DDL. It was
  moved from `rcv_db/tests/production_schema.sql` (the `mysqldump` of the tables
  the peewee models created) and every statement is `CREATE TABLE IF NOT
  EXISTS`. `database/schema.py::initialize_db` opens the pool and applies it, so
  the bot still self-bootstraps on an empty database. The rust integration tests
  `include_str!("../../../database/schema.sql")`, so both layers are checked
  against the same DDL.
* `database/backend.py` is rust-only: `init` / `rust` / `now` / `aio`, plus
  `execute_batch(sql)`, the documented escape hatch the schema bootstrap and
  test fixtures use (bot code never calls it).
* One exception type: `database.errors.DoesNotExist` replaces every
  `Users.DoesNotExist` / `Polls.DoesNotExist` / ... catch clause (13 call
  sites), and the bridge's `rcv_db_py.NotFound` is translated into it.
* `database/chat_context.py` keeps only the pydantic conversation-state
  payloads (`SerializableChatContext`, `SerializableMessageContext`, both
  enums); the two ORM models next to them are gone.
* `database/db_helpers.py`'s `UserID` moved to `database/types.py`; the rest of
  that module (`BoundRowFields`, `TypedModel`, `Empty`) had no meaning without
  peewee and was deleted, together with `database/{database,users,payments,
  setup,test_database}.py`, `migrations/`, `migrations.json` and the
  `peewee*`/`SQLAlchemy`/`pymysql` requirements.
* The test harness no longer boots SQLite or patches model metadata: it opens
  the `rcv_db_py` pool against `RCV_DB_TEST_URL`, applies `database/schema.sql`
  and empties the tables with `database.schema.truncate_all()` between cases.
  The unit tests now assert through `database.api.*` (plus `execute_batch` for
  fixtures the api deliberately does not expose, e.g. a `pollvoters` row with
  `user_id IS NULL`).
* `tests/test_db_backend_parity.py` became `tests/test_database.py`: same
  assertions, one backend.

## Findings while porting (pre-existing bugs, fixed at the call sites)

The port is behaviour-preserving except where noted, so these were **not**
silently changed in the middle of a phase. Both only bite when the database
layer actually runs:

The port is behaviour-preserving, so these were **not** silently changed.
Both only bite when the database layer actually runs:

1. `Polls.build_from_fields(...)` accepts no `close_time`, but
   `polls.close_time` is `NOT NULL` with no DB default. Under
   `STRICT_TRANS_TABLES` every poll creation would fail. The Rust `NewPoll`
   already requires both `open_time` and `close_time`.
2. `SerializableChatContext.save_state` (and the message variant) call
   `build_from_fields(...).get_or_create()` without `state`, so a newly created
   context row is inserted with no `state` value - `state` is `TEXT NOT NULL`.
   A first-time save therefore fails before the follow-up `update_state` can
   run. The Rust path passes the encoded state into the insert instead.

Decision: fixed at their call sites in phases 3-5 rather than changing
`build_from_fields` semantics inside a porting phase; both fixes are gone with
peewee itself now.

## Owner decisions (settled divergences)

The port is not required to be a line-by-line transliteration; these four
deviations were reviewed and **approved**, so they are behaviour, not bugs:

1. **`users::delete_account` keeps username-whitelist grants** (R9). Python
   deletes the user row and lets `ON DELETE CASCADE` drop the matching
   `usernamewhitelist` rows; `rcv_db` nulls their `user_id` instead, so a
   `(poll_id, username)` grant outlives the account. Rationale: the poll already
   vetted that username, and silently revoking it makes a re-registering user
   (or `prune_deleted_users`) see an unexpected refusal. Documented on the
   function and in the README's divergences section.
2. **All timestamps are UTC, in both directions.** `connection::now()` is
   `chrono::Utc::now()`, truncated to whole seconds, and values are read back as
   the naive `DATETIME` MariaDB holds. `database.backend.now()` is the same
   clock, so there is only one source of "now" for cutoffs; nothing may use
   server-side `NOW()`.
3. **The port is an explicit argument to `connect` / `pool`**
   (`host, port, user, password, dbname`), never part of `host`; the DSN
   helpers (`connect_url`, `pool_url`) remain the escape hatch for IPv6
   literals. `connection::DEFAULT_PORT` is 3306.
4. **Optional ergonomics that were kept**: the twelve full-row structs derive
   `Selectable` (so `Table::as_select()` exists and a struct↔column mismatch is
   a compile error — see `models::tests::row_structs_map_onto_their_tables`),
   and `DbError::Connection` sits alongside `DbError::Pool` with
   `DbError::is_retryable()` covering both plus mid-query `ClosedConnection` and
   deadlock (`SerializationFailure`) errors. The pyo3 bridge surfaces the new
   variant as `rcv_db_py.ConnectionError`.

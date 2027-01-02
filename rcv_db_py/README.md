# rcv_db_py — the python ↔ rust database bridge

A `pyo3` extension module that exposes [`rcv_db`](../rcv_db) to the python
bot. Python calls **named functions with ids and value structs**; it never
builds a query, never sees a live ORM object, and never holds a connection.

```
python handler  ──named fn──▶  rcv_db_py  ──rcv_db──▶  r2d2 pool ──▶ MariaDB
```

Why an extension and not a subprocess/REST shim: the tally hot path reads
every ranking row of a poll, and the write paths are transactions that python
must not be able to interleave. Both are cheap in-process and awkward across a
process boundary.

---

## 1. Build and install

The crate is standalone (path dependency on `../rcv_db`), so it builds without
touching the parent `py_rcv` package:

```sh
cd rcv_db_py
cargo build --release                       # -> target/release/librcv_db_py.so
cp target/release/librcv_db_py.so path/to/rcv_db_py.so
```

`python` must find the file named `rcv_db_py.so` (any `EXT_SUFFIX` works), and
the type stubs next to it as `rcv_db_py.pyi` (see §2).
Requirements: the MariaDB client headers (`mariadb-dev`, needed by
`mysqlclient-sys`), the python headers (`python3-dev`, needed to link the stub
generator) and, on musl, `RUSTFLAGS='-C target-feature=-crt-static'`.

`extension-module` is a default feature, so a plain `cargo build --release`
links the way an extension module must (no `libpython`). The stub generator
needs the opposite, which is why it lives behind its own flag (see §2).

## 2. Type stubs

`rcv_db_py.pyi` is generated from the `#[gen_stub_*]` annotations in `src/` by
[`pyo3-stub-gen`](https://github.com/Jij-Inc/pyo3-stub-gen), so editors and
type checkers see the real signatures instead of `Any`:

```python
h = db.Db()                        # the handle the functions live on
poll = h.polls_get(1)              # revealed as rcv_db_py.Poll
poll.desc                         # str
h.polls_get_or_none(1)            # Poll | None
h.poll_voters_with_users(1)       # list[VoterWithUser]
h.polls_update(1, db.PollUpdate(max_voters=5))   # typed changeset
```

The functions are `#[staticmethod]`s on a `#[pyclass]` handle rather than
module-level functions, because a module object has no *nameable* type: only a
class can be used in an annotation, and that is what makes `type: ignore`-free
call sites possible (`database/backend.py` does exactly that).

Regenerate it after touching any `#[staticmethod]`, `#[pyclass]`, exception or
row field:

```sh
cd rcv_db_py
# `--no-default-features` links libpython (a binary cannot use extension-module)
cargo run --no-default-features --features stub-gen --bin stub_gen
```

or, for both crates in this repository at once, `. scripts/gen_stubs.sh`.

The stub file name and location come from `rcv_db_py/pyproject.toml`
(`module-name`, `python-source = ".."` — that crate is built with plain cargo,
not maturin; the file only configures the generator). `tests/test_db_py_stub.py`
fails if the stub and the compiled module drift apart.

The update functions take typed changeset objects (`PollUpdate`, `UserUpdate`,
`PaymentUpdate`) rather than `**kwargs`, precisely so the stub can spell out
the column names: the api layer's `*_update` functions then get a typo caught
by mypy instead of by a runtime check. No `**kwargs` is left in the bridge, so
nothing is emitted as `typing.Any`.

## 3. Startup

```python
import rcv_db_py as db

h = db.Db()
h.init_pool("mysql://rcv_user:pw@127.0.0.1:3306/rcv_bot", max_size=10)
assert h.is_pool_initialised()
h.pool_state()           # {'connections': 10, 'idle_connections': 9}
```

`init_pool` is process-wide and idempotent-once (a second call raises
`RcvDbError`). Every other function borrows a pooled connection internally;
there is no connection object to pass around or close. `test_on_check_out`
(default on) pings each checkout, which is what turns MariaDB's `wait_timeout`
kill into an invisible reconnect instead of `server has gone away`.

| kwarg | default | notes |
|---|---|---|
| `url` | — | `mysql://user:pass@host:port/db` |
| `max_size` | 10 | keep `workers × max_size < max_connections` |
| `min_idle` | `None` | `None` lets an idle bot shrink to zero connections |
| `connection_timeout` | 30.0 | seconds to wait for a free connection |
| `idle_timeout` | 600.0 | retire idle connections (well under `wait_timeout`) |
| `max_lifetime` | 1800.0 | hard cap on a connection's age |
| `test_on_check_out` | `True` | round-trip ping on every checkout |

## 4. Calling conventions

* **Ids are `users.id` / `polls.id` (`i64`/`i32`), not telegram ids.** Anything
  named `user_id` takes `users.id`; anything named `tele_id` takes the telegram
  id. Resolve with `users_get_by_tele_id(tele_id)` first — this is the single
  most common mistake when porting a call site (`PollVoters.user` is a FK to
  `users.id`, so `poll_voter_get_or_create(poll_id, user.id)`).
* **`created` flags** are returned as `(row, created)` tuples, matching
  `get_or_create`.
* **Timestamps** are naive `datetime.datetime` in UTC (the process and the
  database must both run `TZ=UTC`; the 2-hour context-pruning cutoff depends
  on it). Use `h.now()` for "the application's current time" so python and
  rust agree.
* **Partial updates are explicit.** `polls_update(poll_id, PollUpdate(...))`,
  `users_update(id, UserUpdate(...))` and
  `payment_update(id, PaymentUpdate(...))` take typed changesets whose fields
  default to "leave this column alone" — `None` included, on every column.
  Setting a nullable column to SQL `NULL` needs the marker:
  `users_update(1, UserUpdate(deleted_at=Clear()))`. Unknown field names raise
  `TypeError` instead of silently doing nothing.
* Every function releases the GIL, but it is still **blocking**: call it from
  `asyncio.to_thread` in async code (see §7).

## 5. Errors

```
RcvDbError (Exception)
├── NotFound         row does not exist  <-- the only "expected" error
├── DatabaseError    the server rejected the query (schema/constraint/connection)
├── ConnectionError  the server could not be reached  (retryable)
├── PoolError        no connection available (pool exhausted / saturated) (retryable)
└── InternalError    semantic failure inside rust (e.g. id overflow)
```

`ConnectionError` and `PoolError` are the two transient failures — the rust
`DbError::is_retryable()` classifies them (plus a mid-query `ClosedConnection`
or a deadlock) as safe to replay; `DatabaseError` is not, since replaying a
constraint violation just fails again.

`NotFound` is deliberately narrow: `users_get_by_tele_id` raises it only when
the row is genuinely absent, never when the query failed. `database/api/*`
translates it into `database.errors.DoesNotExist`, which is the exception the
bot's call sites catch:

```python
rust = backend.rust()
try:
    row = rust.users_get_by_tele_id(tele_id)
except rust.NotFound as e:
    raise DoesNotExist(tele_id) from e
```

## 6. API reference

72 functions, 14 row classes. Prefix = the `rcv_db` module that owns the SQL
(`vote_rows` covers options + voters + rankings + winners).

### pool / time (`misc`)

| function | notes |
|---|---|
| `init_pool(url, **cfg)` | §2 |
| `is_pool_initialised() -> bool` | |
| `pool_state() -> dict` | `connections`, `idle_connections` |
| `now() -> datetime` | `chrono::Utc::now().naive_utc()` |

### users (`users`)

| function | notes |
|---|---|
| `users_get_by_tele_id(tele_id) -> User` | `NotFound` if absent |
| `users_get_or_create_by_tele_id(tele_id) -> (User, created)` | atomic: `INSERT IGNORE` + re-select |
| `users_upsert_username(tele_id, username) -> User` | atomic `ON DUPLICATE KEY UPDATE username` |
| `users_select_by_username(username) -> [User]` | username is **not** unique |
| `users_update(user_id, UserUpdate(...)) -> User` | `username`, `credits`, `subscription_tier`, `deleted_at`; `Clear()` for `NULL` |
| `users_delete_account(tele_id)` | one transaction: polls, registrations, counters, user |
| `users_prune_deleted_users() -> [User]` | soft-deleted > `DELETE_USERS_BACKLOG` (28d) |
| `users_batch_insert([(tele_id, username)])` | `INSERT IGNORE`, like `Users.batch_insert` |

### polls (`polls`)

| function | notes |
|---|---|
| `polls_create(desc, creator_id, open_time, close_time, vote_algorithm=0, open_registration=False, max_voters=10, auto_refill=False) -> Poll` | counters start at 0, `closed=False` |
| `polls_create_many([(desc, creator_id, open_time, close_time, vote_algorithm, open_registration, max_voters, auto_refill)]) -> int` | |
| `polls_get(poll_id) -> Poll` / `polls_get_or_none(poll_id) -> Poll | None` | |
| `polls_get_is_closed(poll_id) -> bool` | |
| `polls_get_as_creator(poll_id, user_id) -> Poll` | ownership-scoped read |
| `polls_read_poll_metadata(poll_id) -> PollMetadata` | `num_active_voters = num_voters - deleted_voters` |
| `polls_owned_polls(user_id) -> [Poll]` | no ordering guarantee |
| `polls_count_polls_created(user_id) -> int` | subscription-limit checks |
| `polls_update(poll_id, **kw) -> Poll` | `desc, close_time, closed, vote_algorithm, open_registration, auto_refill, max_voters, num_voters, num_votes, deleted_voters` |
| `polls_set_closed(poll_id, closed) -> Poll` | flag only |
| `polls_set_poll_status(poll_id, closed) -> Poll` | flag **and** drop the cached winner, atomically (`bot.py::_set_poll_status`) |
| `polls_bump_num_voters(poll_id)` / `polls_bump_num_votes(poll_id)` / `polls_bump_deleted_voters(poll_id)` | single-statement `SET c = c + 1`; use these instead of read-modify-write |
| `polls_delete_owned(poll_id, creator_id) -> int` | ownership-checked delete |
| `polls_delete(poll_id) -> int` | **admin** delete, no ownership check — authorise first |

### options / voters / rankings / winners (`vote_rows`)

| function | notes |
|---|---|
| `poll_options_for_poll(poll_id) -> [PollOption]` | ordered by `option_number` |
| `poll_options_batch_insert(poll_id, [(option_name, option_number)]) -> int` | |
| `poll_option_get(option_id) -> PollOption` | |
| `poll_voter_get_or_create(poll_id, user_id) -> (PollVoter, created)` | `user_id` is `users.id` |
| `poll_voter_get(poll_id, user_id) -> PollVoter | None` | |
| `poll_voters_for_poll(poll_id) -> [PollVoter]` | ordered by `id` |
| `poll_voters_with_users(poll_id) -> [VoterWithUser]` | LEFT JOIN voters→users (`voter`, `user`) |
| `poll_voter_mark_voted(poll_voter_id)` | |
| `poll_voters_batch_insert(poll_id, [user_id]) -> int` | |
| `has_voted(poll_id, user_id) -> bool` | |
| `vote_rankings_replace(poll_voter_id, [(option_id, special_value, ranking)]) -> int` | clear + insert, **not** in one transaction — use `cast_vote` on the vote path |
| `vote_rankings_clear(poll_voter_id) -> int` | returns rows deleted (`0` ⇒ first vote) |
| `vote_rankings_for_poll(poll_id) -> [VoteRanking]` | ordered `(poll_voter_id, ranking)` — required by the tally |
| `cast_vote(poll_id, poll_voter_id, [(option_id, special_value, ranking)]) -> is_first_vote` | one transaction: replace rankings, set `voted`, `num_votes += 1` |
| `poll_winner_save(poll_id, option_id | None) -> PollWinner` | keyed on `poll_id`; `None` records a tie |
| `poll_winner_read_id(poll_id) -> option_id | None` | `NotFound` = never tallied; `None` = stored tie |
| `poll_winner_delete(poll_id) -> int` | |

Ranking rows: exactly one of `option_id` / `special_value` per row;
`special_value = -1` abstain, `-2` withhold.

### whitelists (`whitelists`)

| function | notes |
|---|---|
| `chat_whitelist_get_or_create(poll_id, chat_id) -> (ChatWhitelist, created)` | |
| `chat_whitelist_is_whitelisted(poll_id, chat_id) -> bool` | |
| `chat_whitelist_get(poll_id, chat_id) -> ChatWhitelist` | |
| `chat_whitelist_batch_insert(poll_id, [chat_id])` | aborts on duplicates (like python) |
| `username_whitelist_batch_insert(poll_id, [(username, user_id | None)])` | aborts on duplicates (like python) |
| `username_whitelist_usernames_for_poll(poll_id) -> [str]` | |
| `username_whitelist_rows_for_poll(poll_id) -> [UsernameWhitelist]` | |
| `username_whitelist_get(poll_id, username) -> UsernameWhitelist` | |
| `username_whitelist_get_or_create(poll_id, username) -> (row, created)` | creates with `user_id = None` |
| `username_whitelist_set_user_id(entry_id, user_id) -> row` | the `USERNAME_TAKEN` flow |

### payments / support tickets (`payments`)

| function | notes |
|---|---|
| `payment_create(user_id, amount, telegram_payment_charge_id="", invoice_payload="") -> Payment` | unpaid/unprocessed; pass the charge id when known |
| `payment_get(payment_id) -> Payment` | |
| `payment_update(payment_id, PaymentUpdate(...)) -> Payment` | `telegram_payment_charge_id`, `amount`, `paid`, `processed`, `invoice_payload`, `refunded_at`, `refund_amount`; `Clear()` for `NULL` |
| `payment_list_by_user(user_id) -> [Payment]` | |
| `payment_prune_expired()` | unrefunded older than `2 × RECEIPT_VALIDITY_BACKLOG` (48h) |
| `support_ticket_create(info, is_payment_support=False, resolved=False) -> SupportTicket` | |
| `support_ticket_get(ticket_id) -> SupportTicket` | |
| `support_ticket_list(resolved=None) -> [SupportTicket]` | |

### conversation state (`contexts`)

| function | notes |
|---|---|
| `callback_context_get(user_id, chat_id, context_type) -> CallbackContextState` | |
| `callback_context_save_state(user_id, chat_id, context_type, state_json) -> row` | one transaction; drops the same user+chat rows for **other** context types |
| `callback_context_delete(user_id, chat_id, context_type) -> bool` | `False` when absent |
| `message_context_get(user_id, message_id, context_type) -> MessageContextState` | keyed by `message_id` |
| `message_context_save_state(user_id, message_id, context_type, state_json) -> row` | no sibling cleanup (python behaves the same) |
| `message_context_delete(user_id, message_id, context_type) -> bool` | |
| `prune_expired_callback_contexts()` / `prune_expired_message_contexts()` | `last_updated_at < now - 2h` |

`context_type` is the stored string literal: `POLL_CREATION`,
`INCREASE_MAX_VOTERS`, `PAY_SUPPORT`, `CLOSE_POLL`, `EDIT_POLL_TITLE`, `VOTE`
(messages: `VOTE`). An unknown name raises `InternalError`.

## 7. Row classes

Frozen snapshots (`__repr__`, `__eq__`), getters only — no `.save()`, no lazy
FK access, no `to_dict()`.

| class | fields |
|---|---|
| `User` | `id, tele_id, username, credits, subscription_tier, deleted_at`, `is_deleted()` |
| `Poll` | `id, desc, close_time, open_time, closed, open_registration, auto_refill, creator_id, max_voters, num_voters, num_votes, deleted_voters, vote_algorithm`, `num_active_voters()` |
| `PollMetadata` | `id, question, num_voters, num_deleted, num_active_voters, num_votes, max_voters, open_registration, closed, close_time, open_time` |
| `PollOption` | `id, poll_id, option_name, option_number` |
| `PollVoter` | `id, poll_id, user_id, voted` |
| `VoteRanking` | `id, poll_voter_id, option_id, special_value, ranking` |
| `PollWinner` | `id, poll_id, option_id` (`None` = tie) |
| `ChatWhitelist` | `id, poll_id, chat_id, broadcasted` |
| `UsernameWhitelist` | `id, username, poll_id, user_id` (`None` = unclaimed) |
| `Payment` | `id, user_id, telegram_payment_charge_id, amount, paid, processed, invoice_payload, created_at, refunded_at, refund_amount` |
| `SupportTicket` | `id, info, is_payment_support, resolved` |
| `CallbackContextState` | `id, user_id, chat_id, context_type, state, last_updated_at` |
| `MessageContextState` | `id, user_id, message_id, context_type, state, last_updated_at` |
| `VoterWithUser` | `voter: PollVoter`, `user: User | None` |

Pure-logic helpers stay in python as methods/properties on the api dataclasses
(`is_deleted`, `get_subscription_tier`, `num_active_voters`, ...); anything
else (subscription-tier caps, context JSON decoding) belongs in the python
layer.

## 8. Calling from async code

The module is synchronous. Wrap it once, at the edge:

```python
import asyncio, functools
import rcv_db_py as db

h = db.Db()

def aio(fn, *args, **kwargs):
    """Run a blocking db call on the default executor."""
    return asyncio.to_thread(functools.partial(fn, *args, **kwargs))

async def show_poll(poll_id: int) -> str:
    meta = await aio(h.polls_read_poll_metadata, poll_id)
    return f"{meta.question}: {meta.num_active_voters} voters open"
```

Do **not** call `h.*` directly inside `async def` — a 5 ms query on the loop
thread stalls every other handler. Size the executor to the pool's
`max_size` so a task cannot sit on a connection it cannot get.

## 9. What this layer does *not* do

* **No migrations.** The schema lives in `../database/schema.sql` and is
  applied with `CREATE TABLE IF NOT EXISTS` at startup; a schema *change*
  needs a hand-written `ALTER TABLE` for existing deployments.
* **No query builder.** There is no `select()` / `filter()` /
  `get_or_create()` equivalent; each call site is one named function. The
  mapping is in
  [`docs/rust_db_migration_plan.md`](../docs/rust_db_migration_plan.md).
* **No cross-call transactions.** Every multi-statement transaction is already
  a single Rust function (`cast_vote`, `delete_account`, `set_poll_status`,
  `*_save_state`). A `with db.atomic():` block cannot be split across FFI
  calls.

## 10. Smoke test

`rcv_db_py/smoke.py` exercises every group against a scratch database
(`scripts/devdb.sh` boots one and exports `RCV_DB_TEST_URL`):

```sh
. ../scripts/devdb.sh                       # MariaDB on :3307 + rcv_test
cd rcv_db_py && cargo build && cp target/debug/librcv_db_py.so /tmp/pymod/rcv_db_py.so
cd /tmp/pymod && python3 /workspace/rcv_bot/rcv_db_py/smoke.py
```

`smoke.py` imports `process_env` (the repository's single `os`/`sys` boundary,
see `AGENTS.md`), so the repository root has to be importable too — when the
script is run from inside `rcv_db_py/`, use
`PYTHONPATH=.. python3 smoke.py`.

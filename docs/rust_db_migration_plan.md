# Migrating the python backend onto the rust database layer (`rcv_db`)

Status (updated 2026-12-23, **all phases done — peewee removed**):

* **phase 0 (map)** — done.
* **phase 1 (extension skeleton)** — done. `rcv_db` is feature-complete and
  tested (crate integration tests against the real peewee-created schema); the
  `rcv_db_py` bridge exports the whole model surface (72 functions, 14 frozen
  row classes) and is smoke-tested end to end (`rcv_db_py/smoke.py`, reference
  in `rcv_db_py/README.md`). Crate hardening since then: `Selectable` on all
  row structs, a retryable `DbError::Connection` beside `DbError::Pool`, an
  explicit `port` parameter on `connect`/`pool`, and a documented UTC
  timestamp contract.
* **phase 2 (leaf modules)** — done. `database/backend.py` plus
  `database/api/{payments,contexts,whitelists,misc}.py`, covered by
  `tests/test_database.py`.
* **phase 3 (users)** — done. `database/api/users.py` plus every user call
  site (middleware, `bot.py` admin + `/delete`, `poll_service.py`, inline
  handlers).
* **phase 4 (polls / options / voters / votes / winners)** — done.
  `database/api/{polls,options,voters,vote_rows,winners}.py`, parity-tested,
  and wired through `bot.py`, `poll_service.py`, `handlers/*`,
  `helpers/rcv_tally.py`, `helpers/chat_contexts.py` and `tele_helpers.py`. No
  application code issues peewee poll/option/voter/vote/winner queries any
  more; the transactions (registration, vote cast, poll status flip, the
  paid voter-limit increase) live in the api/rust layer.
* **phase 5 (delete the peewee implementations + the backend switch)** — done.
  `database/api/*` calls the bridge directly, `database/schema.sql` replaced the
  models and `peewee-migrate`, `database/{database,users,payments,db_helpers,
  setup,test_database}.py` and `migrations/` are deleted, and `RCV_DB_BACKEND`
  is gone (the rust layer is the only backend). `database/backend.py` keeps the
  pool, the crate clock and `execute_batch` (schema bootstrap + test fixtures);
  `tests/test_db_backend_parity.py` became `tests/test_database.py`, and the
  unittest harness runs against MariaDB through the same pool.

## 1. What actually has to change

Coupling inventory (`grep` over the working tree):

| metric | count |
|---|---|
| files importing peewee models | 19 |
| peewee API touch points (`select/filter/get/update/delete/insert/save/atomic/build_from_fields/safe_get/get_or_create`) | ~215 |
| of those, inside `database/` (the layer being replaced) | ~95 |
| of those, in callers that must be rewritten | ~120 |
| LOC in `bot.py` + `poll_service.py` + `database/` + `handlers/` + `helpers/` | 7,933 |
| async functions touching the DB (`bot.py`, `handlers/`) | 88 |

Per-file touch points:

```
50 bot.py                        10 helpers/chat_contexts.py
37 poll_service.py                5 helpers/rcv_tally.py
20 database/database.py           4 handlers/start_handlers.py
17 handlers/payment_handlers.py   3 helpers/message_contexts.py
16 handlers/chat_context_handlers.py  2 database/payments.py
15 database/db_helpers.py        11 database/users.py
13 handlers/inline_keyboard_handlers.py
11 database/callback_context_state.py / 10 database/message_context_state.py
```

So the work is not "swap a driver": roughly 120 call sites outside
`database/` use the ORM directly and have to move behind functions the Rust
crate (or a thin python shim) exposes.

## 2. Target architecture

```
python (telegram handlers, redis, business logic, formatting)
   |  plain function calls, no query objects
   v
rcv_db_py  — one maturin extension module, pyo3, holds the r2d2 pool
   |
   v
rcv_db     — SQL, transactions, pooling (unchanged)
```

Decisions this implies (each is a firm rule for the refactor):

1. **No query builder over FFI.** Python calls named functions with ids and
   value structs (`polls::read_poll_metadata(poll_id)`), never builds `where`
   clauses. Any ad-hoc query found in a caller becomes a named Rust function
   first. That is what keeps 120 call sites from turning into a mini-ORM.
2. **Every multi-statement transaction is one Rust function.** `db.atomic()`
   blocks that straddle several statements already exist in Rust
   (`users::delete_account`, `vote_rows::cast_vote`, `polls::set_poll_status`,
   `contexts::*_save_state`). A `with db.atomic():` may **not** be split across
   FFI calls; if a transaction genuinely needs python-side work inside it, it
   gets an explicit `Tx` handle object instead (see §6, phase 3).
3. **Rows cross the boundary as plain data**, not live ORM objects: frozen
   `pyclass` snapshots of the Rust structs (as implemented; the plan
   originally said dataclasses — same contract, no marshalling layer). That
   means no `.save()`, no
   lazy FK access (`poll.creator`), no `to_dict()`. Pure-logic members that
   callers rely on (`num_active_voters`, `is_deleted`,
   `subscription_tier`, context-state JSON (de)serialisation) stay in python as
   dataclass properties/methods.
4. **Errors map to python exceptions** with the same vocabulary as today:
   `DbError::NotFound` → `rcv_db_py.NotFound` (subclass of the existing
   peewee `DoesNotExist` during the transition so `except` clauses keep
   working), `DbError::Database` → `rcv_db_py.DatabaseError`,
   `DbError::Pool` → `rcv_db_py.PoolError`.
5. **Nothing blocking on the event loop.** Every FFI call releases the GIL
   (`py.detach`) and is invoked through `asyncio.to_thread` (or a bounded
   executor sized to the pool). 88 async functions touch the DB today; a
   synchronous FFI call on the loop thread would stall the whole bot.

## 3. Gaps to close in Rust before the cutover

Found by diffing caller queries against the exported API. Status as of the
bridge landing:

| gap | evidence | status |
|---|---|---|
| `voters_with_users_for_poll` (LEFT JOIN voters→users) | `bot.py:1630` is the one live `JOIN.LEFT_OUTER` | **closed** — `poll_voters_with_users` |
| arbitrary-scope delete | `bot.py:1506` deletes polls by an admin-built query | **closed** — `polls::delete` (no ownership check; authorise in python) |
| `Polls.get_or_none` | `bot.py:1498` | **closed** — `polls_get_or_none` maps `NotFound` to `None` |
| `vote_rows` + option map assembly | `bot.py:689-715` | **closed for storage** — `options_for_poll` (ordered by `option_number`) + `rankings_for_poll` (ordered by `poll_voter_id, ranking`, joined, one call). The display map stays in python; ordering is now guaranteed by the query, not the caller |
| migration story | `diesel_migrations` was dropped from `Cargo.toml`; the peewee history went with peewee | **closed for greenfield, intentionally small**: `database/schema.sql` is applied idempotently at startup (`CREATE TABLE IF NOT EXISTS`). Evolving an *existing* deployment still means hand-writing the `ALTER TABLE`s — no `rcv_db_migrate` binary, by choice (see the phase 5 note in `docs/rcv_db_port_plan.md`) |

Everything else in the caller inventory already has an equivalent and is
exported: `is_whitelisted`, `select_by_username`, `mark_voted`,
`bump_num_*`, `clear_rankings_for_poll_voter`, `cast_vote` (the whole atomic
vote transaction), `save_poll_winner` / `read_poll_winner_id` /
`delete_winner_for_poll`, `set_closed` / `set_poll_status`, context
save/get/delete + prune, payments, support tickets, username-whitelist
resolution + linking.

### 3.1 Contracts the bridge had to settle while writing the smoke test

* **`read_poll_winner_id` is a cache-miss signal, not just a read.** The
  python caller (`helpers/rcv_tally.get_poll_winner`) does
  `cache_result.is_ok()` → serve cached (a `None` value is a *cached tie*),
  `is_err()` → compute. So "no `pollwinners` row" must be `Err(NotFound)` and
  "row with `option_id IS NULL`" must be `Ok(None)`. The first implementation
  collapsed both into `Ok(None)`, which would have made every untallied poll
  look like a cached tie and never compute a winner. Fixed, with the rust
  integration test renamed to `winner_storage_distinguishes_tie_from_not_computed`.
* **`user_id` means `users.id`, never `tele_id`.** `pollvoters.user_id`,
  `usernamewhitelist.user_id`, `payments.user_id` and the context tables are
  FKs to `users.id`; passing a telegram id fails with a foreign-key error.
  Every call site must resolve `users_get_by_tele_id(tele_id)` first (or keep
  the `User` it already has and pass `user.id`).
* **`polls_get_or_none` exists so `bot.py:1498` does not need a try/except**
  around `polls_get`; it only swallows `NotFound`, never `DatabaseError`.
* **Unknown `**kwargs` raise `TypeError`** rather than silently no-op'ing, so a
  mistyped field name in a ported call site fails loudly instead of quietly
  not updating a column. *(Since superseded: the update functions take typed
  changeset objects — `PollUpdate`, `UserUpdate`, `PaymentUpdate` — so the
  typo is a mypy error before it ever runs.)*

## 4. Phases

Each phase ends with an exit criterion that is checkable, and leaves the bot
runnable.

**Phase 0 — freeze and map (≈0.5 day).**
Produce the call-site matrix: every peewee touch point → target rust fn (or
"needs new fn"). Output lives next to this plan.
*Exit:* no row in the matrix marked "unknown"; the four gaps in §3 have owners.

**Phase 1 — extension skeleton (≈1–2 days). DONE.**
`rcv_db_py` is a standalone crate with a `path` dependency on `../rcv_db` (no
`[workspace]` needed, its own lockfile stays independent of `py_rcv`). It
exports the pool (`init_pool(dsn, **cfg)`), 14 frozen row classes, the
exception hierarchy, and **all 72 functions** — not just the representative
four, because the call-site matrix showed every model method is needed anyway.
Built with `cargo build` (maturin not required; the `.so` is renamed by hand).
The bridge also ships pyo3-stub-gen annotations: `cargo run --no-default-features
--features stub-gen --bin stub_gen` (or `. scripts/gen_stubs.sh`) regenerates
`rcv_db_py.pyi`, and `tests/test_db_py_stub.py` fails if the stub drifts from
the compiled module.
*Exit (met):* `rcv_db_py/smoke.py` drives users → polls → options → whitelists
→ vote → tally → contexts → payments → cascade against `rcv_test` and asserts
the semantics, not just the round trips; every call goes through the
GIL-releasing `with_conn` wrapper, which is what makes `to_thread` safe
(§7 of `rcv_db_py/README.md`).

**Phase 2 — port the leaf modules. DONE.**
Order by fewest call sites and no transactions: `payments`,
`supporttickets`, `contexts`, `whitelists`, then `types`/`constants` (pure
data, trivial). Each ported helper existed twice (peewee and rust) behind
`RCV_DB_BACKEND=peewee|rust`.
*Exit:* both backends passed the database tests; flipping the env var changed
nothing observable.

**Phase 3 — users / polls / votes (the risky one). DONE**
(users, polls, options, voters, vote rows, winners; every call site rewired).
These carry the transactions, the `F()` counters and the tally path.
Two sub-decisions:
* Whole-transaction functions (`delete_account`, `cast_vote`,
  `set_poll_status`, context save) — already one Rust call each; port
  directly.
* Poll creation (`poll_service.py` ~300–400) interleaves a DB transaction with
  Redis locks and telegram calls. Either (a) restructure so the DB part is one
  Rust fn called once (preferred), or (b) export a `Tx` pyclass wrapping
  `PooledConn` with `begin/commit/rollback`, pinned to the executor thread.
  Decide with the actual code in hand; (a) needs a lock-ordering review.
*Exit:* vote-casting and account deletion pass the differential suite
(§5), including the counter values read back after concurrent votes.

**Phase 4 — differential testing in staging (≈2 days).**
Shadow-read: for reads, call both backends and diff (row counts, field
values, ordering); for writes, run the rust path and verify with peewee reads.
Log every divergence with the poll/user id. Keep the suite in-tree so it can
be re-run after future schema changes.
*Exit:* a full staging exercise (create poll → register voters → vote →
tally → close → delete account) produces zero divergences across N runs.

**Phase 5 — flip and observe (1 release).** Superseded: there was never a
dual-backend release. The api modules were ported function by function with the
dual-backend switch in place, and flipping became deleting the switch.

**Phase 6 — delete peewee (done).** `peewee`/`peewee-migrate`/`SQLAlchemy`/
`pymysql` are gone from `requirements.txt`, `database/{database,users,payments,
db_helpers,setup,test_database}.py` and `migrations/` are deleted, the models'
DDL lives on as `database/schema.sql`, and the docs/READMEs describe the Rust
layer as the only one.
*Exit:* `grep -r peewee --include=*.py` is empty (the remaining mentions in
`docs/` and `rcv_db/README.md` are port history), and startup applies
`database/schema.sql`.

## 5. Parity strategy

Three layers, in order of when they run:

1. **Per-function tests in Rust** (already there: 32 integration tests against
   the production DDL fixture). These stay the ground truth for SQL semantics.
2. **Backend-parameterised python tests**: every `database/api` case ran twice
   (peewee, rust) while both backends existed; with peewee deleted the same
   assertions live on as `tests/test_database.py` against the real DDL.
3. **Differential shadow reads** in staging (phase 4), which catch marshalling
   and semantic drift the unit tests cannot see.

## 6. Risks

| risk | why it bites | mitigation |
|---|---|---|
| Blocking the asyncio loop | a 5 ms query on the loop thread × 88 handlers = visible stalls; the old code had the same problem, but FFI makes it easy to add *more* | mandatory `to_thread` wrapper in the shim; a lint/test that greps for direct `rcv_db_py.` calls inside `async def` |
| Cross-boundary transactions | `db.atomic()` semantics (nesting → savepoints) cannot be reproduced by ad-hoc FFI calls | one Rust fn per business transaction; `Tx` handle only if §4 phase 3 forces it |
| Marshalling overhead | a `Poll` row → dataclass per call; loops over 200 voters are fine, loops over `select()` streams are not | return `Vec<Row>` in one call, never row-by-row iteration |
| datetime drift | Rust `now()` is UTC, python used local time; `DATETIME` has second precision | deploy `TZ=UTC` (already documented); differential tests assert equal timestamps |
| integer widths | `users.id`/`tele_id` are i64, `polls.id`/`payments.id` are i32 | rows expose i64 in python; ids pass through the pyo3 layer as `i64` and are range-checked in Rust (`DbError::Internal` on overflow) |
| panics | a Rust panic in an FFI call aborts the interpreter if not caught | pyo3 converts panics into `PanicException`. `src/` has no `unwrap()` on caller input — only four `expect()`s on infallible chrono arithmetic (`now() ± backlog`) — so this is a guard-rail, not a live defect |
| pool sizing per process | bot + handlers run in one process today, but multiple workers would multiply `max_size` | `PoolConfig.max_size` from env; document that N workers × max_size must stay under `max_connections` |
| rollback | peewee no longer exists, so "going back" means restoring `database/` and the ORM models | `database/schema.sql` is unchanged by the port (byte-identical table layout), so a rollback needs code only, not data |

## 7. Sequencing summary

```
phase 0 (map)  →  phase 1 (FFI skeleton, 4 fns)  →  phase 2 (leaves)
      →  phase 3 (users/polls/votes + transactions)  →  phase 4 (differential)
      →  phase 5 (flip, 1 release)  →  phase 6 (delete peewee)
```

The only irreversible step is phase 6; everything before it keeps a working
peewee fallback, which is the main safety property of this plan.

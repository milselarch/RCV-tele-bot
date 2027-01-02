# AGENTS.md

Conventions for anyone (human or agent) changing this repository. They are the
house style: existing code follows them, reviews reject code that doesn't, and
the mechanical rules exist because breaking them has already caused churn.

## What this is

A Telegram ranked-choice-voting bot. Python 3.12 for the bot/webapp, with two
pyo3 extensions built from Rust:

```
bot.py / poll_service.py / handlers/ / helpers/     no SQL, ever
        │  database.api.<module>.<function>(...)
        ▼
database/                    the data layer: api/ is the only door to the DB
        │  database.backend.rust()
        ▼
rcv_db_py/ (pyo3) ──rcv_db──▶ rcv_db/ (diesel: SQL, transactions)
```

| path | what lives there |
| --- | --- |
| `database/api/*.py` | one module per table group; every query the bot runs |
| `database/schema.py`, `database/schema.sql` | schema bootstrap + DDL |
| `database/backend.py` | pool, UTC clock, `execute_batch` escape hatch |
| `database/chat_context.py` | pydantic payloads for stored context state |
| `tests/` | database-layer tests, stub parity (bot suite is `unittests/`) |
| `unittests/` | the whole bot against a fake Telegram server (needs MariaDB) |
| `rcv_db/`, `rcv_db_py/` | the Rust crate and its pyo3 bridge |
| `scripts/devdb.sh`, `scripts/gen_stubs.sh` | dev database, stub generation |

## Python style

### Docstrings and triple-quoted strings

The text starts on the line **after** the opening quotes, never on the same
line — including one-liners:

```python
def now():
    """
    The crate clock (UTC, whole seconds).
    """
```

```python
class ContextStateRow(object):
    """
    The columns both conversation-state tables share.

    ...
    """
```

Not `"""The crate clock..."""`. The same rule applies to multi-line messages
built with `textwrap.dedent(f"""` — the body starts on the next line and the
closing `"""` stays with the call parens (`""")))`).

When reformatting, **only touch code you are already changing**. A repo-wide
script that rewrites every `"""` will mangle unrelated `textwrap.dedent(f"""…
"""))` blocks; if you do run one, re-read the diff before moving on.

### Class declarations

Always name the base class, even when it is `object`:

```python
class PollRow(object):
    ...

class DoesNotExist(Exception):
    ...

class FakeChat(object):
    ...
```

### Annotations

Add `from __future__ import annotations` when you introduce annotations in a
module that lacks it, and then name forward references with the class itself,
not a string:

```python
    @classmethod
    def from_row(cls, row) -> PollRow: ...
```

Not `-> "PollRow"`. Annotate parameters and return types on new code as a
matter of course; untyped public functions are treated as unfinished. Use
`if TYPE_CHECKING:` imports (not function-local imports) when a genuine import
cycle exists, e.g. `database/chat_context.py` ↔
`database/api/contexts.py`.

### Type strictly

Loose types are a bug waiting to happen; the data layer is typed end to end.

* Parse stored strings into the enum/union at the boundary (in the `from_row`
  adapter), then keep the field strictly typed:
  `context_type: ChatContextStateTypes`, not `context_type: str`.
* Name reusable unions with a `TypeAlias` (`ContextType`).
* Constrain "one of these strings" arguments with `Literal` (or an `Enum` when
  the value is also stored or round-tripped).
* When a value genuinely cannot be represented (e.g. a stored enum this
  version does not know), raise a typed error that carries enough context to
  recover (`UnknownContextType(ValueError)` with `context_id` / `raw_type`)
  rather than returning a half-typed object.

### Named arguments

Spell the argument names out at call sites once there is more than one — in
particular for every `database.backend.rust()` call, and for any api function
that takes more than one id (`poll_id`, `user_id`, `chat_id` are all `int`):

```python
# yes
rust.callback_context_get(
    user_id=user_id, chat_id=chat_id, context_type=str(context_type)
)
polls.poll_set_closed(poll_id=poll_id, closed=closed)

# no: which int is which?
rust.callback_context_get(user_id, chat_id, str(context_type))
```

A single obvious argument (`poll_get(poll_id)`) can stay positional, and
`**kwargs`-style pass-through is not used at all (see "Type strictly"). The
bridge methods are generated with real parameter names, so a wrong name is a
`TypeError` at review time rather than a silently transposed id at runtime.

### Line length and layout

79 columns, matching the existing files. The only tolerated overflow is a long
`from package import (a, b, c)` line that was already there. Keep section
separators and blank-line grouping the way the surrounding file has them.

### Imports

Standard library, third party, then `database`/`helpers`/`handlers` — the
existing files are the reference. Import at module level; a function-local
import is only acceptable with a comment explaining a real cycle, and a
`TYPE_CHECKING` import is usually the better answer when the name is only used
in annotations.

### Dangerous imports go through `process_env`

`process_env.py` is the **only** module that imports `os`, `sys`,
`subprocess`, `shutil`, `socket`, `signal`, `ctypes` or `multiprocessing`. It
exposes narrow typed functions instead of the modules themselves —
`env(name)`, `first_env(*names)`, `int_env(name, default)`,
`exit_with(message)` — and everything else imports *those*:

```python
# yes: the call site says what it wants
url = url or first_env("RCV_DB_URL", "DATABASE_URL")
size = max_size or int_env("RCV_DB_POOL_SIZE", DEFAULT_POOL_SIZE)

# no: mechanism leaks into every caller, and a reviewer has to grep for it
url = url or os.environ.get("RCV_DB_URL") or os.environ.get("DATABASE_URL")
```

Add a wrapper when a new need appears rather than importing the module "just
this once". `tests/test_import_boundaries.py` enforces this: it fails on a new
direct import, and its `EXCEPTIONS` set (currently `bot.py`,
`helpers/constants.py`, `helpers/config_loader.py`,
`test_telegram_server/runtime.py`, `tests/parent_import.py`) is the list of
pre-existing offenders still to migrate — delete a line after migrating one.

### Modules expose their surface

Data-layer modules end with `__all__ = [...]` listing the public functions and
row classes, and start with a docstring that states the contract (ordering,
what raises, which transaction something belongs to).

## Data-layer rules

* **Never reach into the bridge with `getattr`.** Write the call out
  (`rust.polls_set_closed(poll_id, closed)`). A `getattr(rust, "name")` string
  turns a Rust rename into a runtime `AttributeError`, hides the call from a
  grep for the function name, and defeats the stub. Duplicating two lines of
  `except backend.NotFound` is cheaper than a dispatch layer.
* **Bridge calls are type-checked, and that rests on three things:** the
  functions live on the `Db` handle (a `#[pyclass]`, not module-level
  functions) so `backend.rust()` can be annotated `-> Db`; update functions
  take typed changesets (`PollUpdate`, `UserUpdate`, `PaymentUpdate`) rather
  than `**kwargs`, so the stub lists the column names; and a nullable column
  is set to `NULL` with the explicit `Clear()` marker, never with `None`
  (which means "leave alone", like an omitted field). Losing any one of them
  silently turns mypy back into a no-op — a module object, `**kwargs` or
  `Optional[Any]` has no nameable type.
* **`database/backend.py` re-exports the bridge's classes** (`Db`,
  `NotFound`, `PollUpdate`, ...) so that `database/api/*` never imports
  `rcv_db_py` itself and the pool guard stays in one place.
* **Bot code never touches the DB.** Handlers, `bot.py`, `poll_service.py`
  call `database.api.*`; only `database/api/*` calls `backend.rust()`.
* **`backend.execute_batch` is for schema bootstrap and test fixtures.** A
  query that belongs in the bot goes in `database/api/*` as a named function.
* **One not-found exception:** `database.errors.DoesNotExist`. The bridge
  raises `rcv_db_py.NotFound`; the api layer translates it. Don't invent
  per-table `DoesNotExist` subclasses.
* **Transactions belong to Rust.** Every multi-statement operation is one
  `rcv_db` function (`cast_vote`, `poll_voter_register`,
  `payment_apply_voter_increase`, `poll_set_poll_status`, `*_save_state`).
  Python must never split one across calls.
* **Timestamps are UTC.** Use `database.backend.now()` (the crate clock), never
  `datetime.now()`, and never SQL `NOW()` / `CURRENT_TIMESTAMP`.
* **Schema changes touch two files:** `database/schema.sql` (authoritative DDL,
  applied with `CREATE TABLE IF NOT EXISTS`) and `rcv_db/src/schema.rs`. An
  existing deployment needs the `ALTER TABLE` written out by hand.
* **Legacy databases are repaired at startup, not by hand.**
  `database/schema.py::LEGACY_SCHEMA_UPGRADES` holds every pre-port fix-up and
  `upgrade_legacy_schema()` must stay idempotent (`IF NOT EXISTS`, guarded
  `UPDATE`), because `initialize_db()` runs it on every start and in every
  test. New column order must match a migrated production table: columns added
  after the initial deploy go last, so positional dumps keep lining up.
* **Rows are immutable snapshots.** `XxxRow.from_row(...)` adapters, no ORM
  objects, no lazy loading, no `save()`.

## Rust rules

* `rcv_db` owns the SQL; `rcv_db_py` only marshals. No query building in the
  bridge, no python-side SQL strings.
* Every bridge function is a named function with a doc comment explaining the
  python method it replaces and any semantic subtlety. They are
  `#[staticmethod]`s on the `Db` pyclass (`src/lib.rs`), one `impl Db` block
  per `api/*.rs` module (that needs `pyo3/multiple-pymethods`), **not**
  module-level `#[pyfunction]`s: a python module object has no nameable type,
  so a typed `backend.rust()` is what keeps every call site checked.
* Add `#[gen_stub_pymethods]` / `#[gen_stub_pyclass]` next to `#[pymethods]` /
  `#[pyclass]` — without them the type stubs silently lose the item.
* `cargo build --release` builds the extension (`extension-module` is a default
  feature). The stub generator is behind `--features stub-gen` and needs
  `--no-default-features`, because a binary cannot link against an
  extension-module build.
* The crates are not rustfmt-normalised; match the surrounding style instead of
  reformatting whole files.

## Generated files

`py_rcv.pyi` and `rcv_db_py.pyi` are **generated** (see `rcv_db_py/README.md`
section 2). Never edit them by hand — regenerate and commit:

```sh
sh scripts/gen_stubs.sh
```

`tests/test_db_py_stub.py` compares the committed stub against the compiled
module, so a bridge change without a regenerated stub fails the suite. CI runs
the same generator and `git diff --exit-code`s the two files.

## Tests

There is no SQLite/peewee fallback: the database tests and the bot tests need a
real MariaDB and the built `rcv_db_py` extension. They **fail** (never skip)
when it is missing, so a misconfigured run cannot look green.

```sh
. scripts/devdb.sh      # MariaDB on :3307, exports RCV_DB_TEST_URL + TZ=UTC
cd rcv_db_py && cargo build --release
cp target/release/librcv_db_py.so ../rcv_db_py.so && cd ..

TZ=UTC python -m pytest unittests tests/test_database.py \
    tests/test_db_py_stub.py -q
cd rcv_db && cargo test --offline     # crate-level SQL semantics
```

* Fixtures go through `database/api/*`. `backend.execute_batch` is only for
  states the api deliberately cannot express (a `pollvoters` row with
  `user_id IS NULL`, backdated timestamps) — comment why.
* A behaviour change needs a test. If you add a branch for a bad state (unknown
  stored type, missing account, rolled-back transaction), cover it.
* The bot suite runs the real `RankedChoiceBot` against
  `test_telegram_server/`; add cases there rather than mocking handlers.
* CI (`.github/workflows/unittests.yml`) runs exactly the three paths above
  against a `mariadb:11.4` service container. `tests/enum_test.py` and
  `tests/test_ranked_vote.py` are the DB-free algorithm tests
  (`algo_tests.yml`); `tests/test_webapp.py` is a manual script against a live
  deployment and must not be added to a CI job.
* Both extensions must be importable from the repo root first: `py_rcv` via
  `maturin develop --bindings pyo3 --release`, `rcv_db_py` via
  `cargo build --release` + copying `librcv_db_py.so` to `../rcv_db_py.so`.

Optional static checks (not in CI, run them on the files you touch):

```sh
python -m pyflakes database/api/*.py
python -m mypy --ignore-missing-imports --explicit-package-bases \
    database/api/contexts.py
```

## Change hygiene

* **Scope mechanical edits to your diff.** Don't reformat, reorder or
  re-document code you are not otherwise changing; a review diff full of
  unrelated churn is rejected.
* **Never leave stale references.** Peewee, `RCV_DB_BACKEND`, SQLite,
  `database/database.py`, peewee migrations and "both backends" are gone —
  comments, docstrings and READMEs must describe the current architecture. Port
  history belongs in `docs/`, not in module docstrings.
* **Keep the docs honest.** `docs/rcv_db_port_plan.md` and
  `docs/rust_db_migration_plan.md` carry the history; `README.md`,
  `rcv_db_py/README.md` and `rcv_db/README.md` carry the current instructions.
  Update them in the same change as the code they describe.
* **Say what you verified.** Report the actual command output (test counts,
  which suites ran) instead of "should work".

## Checklist before you call it done

1. Code follows the style above (docstrings on their own line, explicit bases,
   unquoted forward refs, ≤79 columns, strict types).
2. New queries live in `database/api/*` with a docstring; no SQL or
   `backend.rust()` calls leaked into bot code.
3. Bridge change ⇒ `#[gen_stub_*]` annotations added and
   `sh scripts/gen_stubs.sh` run; the `.pyi` files are part of the change.
4. Tests added/updated for the new behaviour, and they pass:
   `pytest unittests tests/test_database.py tests/test_db_py_stub.py` plus
   `cargo test` when Rust changed.
5. `pyflakes` (and `mypy` on the modules you touched) clean for your files.
6. Docs/READMEs still describe what the code does.

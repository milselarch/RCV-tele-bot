# rcv_db

Rust port of the rcv_bot database layer (python peewee → diesel/MySQL,
targeting MariaDB for deployment).

## Status

Complete port of the `database/` layer:

| python module | rust module / fn |
|---|---|
| `users.py::Users` | `users.rs` — `get_by_tele_id`, `select_by_username`, `get_or_create_by_tele_id`, `upsert_username`, `update`, `batch_insert`, `delete_account`, `prune_deleted_users`, `owned_polls` |
| `payments.py::Payments` | `payments.rs` — `create`, `get`, `update`, `prune_expired`, `list_by_user` |
| `callback_context_state.py` | `contexts.rs` — `callback_get`, `callback_save_state`, `callback_delete_context`, `prune_expired_callback_contexts` |
| `message_context_state.py` | `contexts.rs` — `message_get`, `message_save_state`, `message_delete_context`, `prune_expired_message_contexts` |
| `database.py::Polls` | `polls.rs` — `create`, `create_many`, `get`, `get_is_closed`, `read_poll_metadata`, `get_as_creator`, `count_polls_created`, `owned_polls`, `update`, `delete_owned` |
| `database.py::ChatWhitelist` | `whitelists.rs` — `get_or_create`, `is_whitelisted`, `get`, `batch_insert` |
| `database.py::UsernameWhitelist` | `whitelists.rs` — `batch_insert`, `usernames_for_poll`, `rows_for_poll` |
| `database.py::PollOptions` | `vote_rows.rs` — `options_for_poll`, `get`, `batch_insert` |
| `database.py::PollVoters` | `vote_rows.rs` — `get_or_create`, `batch_insert`, `voters_for_poll`, `has_voted`, `mark_voted`, `get` |
| `database.py::VoteRankings` | `vote_rows.rs` — `insert_many`, `rankings_for_poll`, `clear_for_poll_voter` |
| `database.py::PollWinners` | `vote_rows.rs` — `read_poll_winner_id`, `save_poll_winner`, `delete_for_poll` |
| `database.py::SupportTickets` | `payments.rs` — `create_support_ticket`, `get_support_ticket`, `list_support_tickets` |
| `subscription_tiers.py` | `types.rs::SubscriptionTiers` (+ `max_voters()` / `max_polls()`) |
| `helpers/constants.py` (backlogs, limits) | `constants.rs` |
| `setup.py::initialize_db` | `connection.rs::create_tables` |
| `db.atomic()` | `connection.rs::atomic` |

Mapping rules:
- peewee `DoesNotExist` → `Err(DbError::NotFound)`
- `build_from_fields(...)` → plain value structs (`NewUser`, `UserUpdate`, …)
- `get_or_create()` → `get_or_create*` fns returning `(row, created)`
- `safe_get()` → function returning `Result<_, DbError::NotFound>`
- `insert_many` / `batch_insert` → `*_many` / `batch_insert` fns
- `update({...}).where(...)` → `update(conn, id, &XUpdate{..})` (only `Some` fields written)
- `db.atomic()` blocks → `connection::atomic(conn, |tx| {…})` (rollback on `Err`)

## Build

```
# system libmysqlclient dev headers are required (the mysql driver must
# link dynamically; a static link fails to run on this musl VM):
apt-get install -y mariadb-dev
export RUSTFLAGS="-C target-feature=-crt-static"   # not strictly required, harmless

cargo check
cargo test        # unit level (no DB needed)

# integration tests: skipped unless RCV_DB_TEST_URL or DATABASE_URL points
# at a live MariaDB
RCV_DB_TEST_URL=mysql://user:pass@host:3306/db cargo test
```

`tests/integration.rs` is skipped unless `RCV_DB_TEST_URL` or
`DATABASE_URL` is set; it creates all 12 tables via
`rcv_db::create_tables` (mirroring `setup.py::initialize_db`) and
covers: users round-trip + `delete_account` cascade,
poll→options→voters→rankings→winner + account cascade,
chat/username whitelists, support tickets, payments, and both context
state stores.

## Local test environment (this VM)

MariaDB 11.4.13 is installed at `/usr/bin/mariadbd`; a live instance
for tests can be started with:

```
mariadb-install-db --datadir=/tmp/mdb
mariadbd --datadir=/tmp/mdb --socket=/tmp/mdbrun/m.sock --port=3307 --skip-name-resolve &
mariadb --socket=/tmp/mdbrun/m.sock -uroot \
  -e "CREATE DATABASE rcv_test; CREATE USER 'rcv'@'127.0.0.1' IDENTIFIED BY 'rcv';
      GRANT ALL ON rcv_test.* TO 'rcv'@'127.0.0.1';"
export DATABASE_URL="mysql://rcv:rcv@127.0.0.1:3307/rcv_test"
cargo test
```

## Notes on the previous environment

The agent that started this task deleted the Rust toolchain (and git)
from the VM. A working toolchain was reinstalled at
`/workspace/.toolchain/cargo` + `/workspace/.toolchain/rustup`
(rustc 1.99.1, `x86_64-unknown-linux-musl`); put
`/workspace/.toolchain/cargo/bin` on `PATH`. This crate's
`Cargo.toml`/`Cargo.lock` are self-contained.

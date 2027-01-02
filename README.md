# Ranked Choice Voting Telegram Bot
Ranked choice voting telegram bot - try it at [@ranked_choice_voting_bot](https://t.me/ranked_choice_voting_bot).  
Bot and webapp backends were written in Python3.12 using the python-telegram-bot bot
library, with all database access going through a Rust layer (`rcv_db`, diesel)
exposed to Python by a pyo3 bridge. Voting webapp interface integration was written in 
TypeScript using React and [react-telegram-web-app](https://github.com/vkruglikov/react-telegram-web-app) components. 
The actual poll result calculation logic has been moved to its
own rust repo [https://github.com/milselarch/trie_rcv](https://github.com/milselarch/trie_rcv) that is 
called from Python via a maturin bridge.

![RCV-3S2-50p](https://github.com/milselarch/RCV-tele-bot/blob/chore/image_update/images/RCV-SS3-small.png)

### Commands
1) `/start` - start bot
2) `/user_details` - Shows your username and user id
3) `/create_poll ...` - Creates a new poll
   ```
   /create_poll @user_1 @user_2 ... @user_n:  
   poll title  
   poll option 1  
   poll option 2
   ...
   poll option m
   ```
4) `/create_group_poll ...`  
   Creates a new poll that chat members can self-register for
   ```
   /create_group_poll @user_1 @user_2 ... @user_n:  
   poll title  
   poll option 1  
   poll option 2
   ...
   poll option m
   ```
5) `/register_user_id {poll_id} {user_id}` - registers a user by user_id for a poll
6) `/whitelist_chat_registration {poll_id}`  
whitelists the current chat so that chat members can self-register
for the poll specified by poll_id within the chat group
7) `/blacklist_chat_registration {poll_id}`  
whitelists the current chat so that chat members can self-register
for the poll specified by poll_id within the chat group
8) `/view_poll {poll_id}` - Shows poll details given `poll_id`
9) `/vote ...` - Vote for the poll with the specified `poll_id`
   ```
   /vote {poll_id}: {option_1} > {option_2} > ... > {option_n} 
   /vote {poll_id} {option_1} > {option_2} > ... > {option_n} 
   /vote {poll_id} {option_1} {option_2} ... {option_n}
   ```
   requires that the user is one of the registered 
   voters of the poll  
   The last option of the ranked vote can also accept 2 special values, 
   `abstain` and `withhold`:
   - Vote `withhold` to cast a vote of no-confidence and boycott all the
     options in the poll  
     (In this scenario, no vote will be given to any of the candidates,
     but the voter will still be counted towards the total number of 
     voters needed to achieve a majority in the polling result calculation)
   - Vote `abstain` to effectively exclude yourself from the poll  
     (In this scenario, no vote will be given to any of the candidates, 
     and the voter will no longer be counted towards the total number of 
     voters needed to achieve a majority in the polling result calculation)
10) `/poll_results {poll_id}` - Returns poll results if the poll has been closed
11) `/has_voted {poll_id}` - Tells you if you've voted for the poll with the 
specified poll_id
12) `/close_poll {poll_id}` - Close the poll with the specified poll_id.   
note that only the poll's creator is allowed
to issue this command to close the poll
13) `/view_votes {poll_id}` - View all the votes entered for the poll 
with the specified poll_id. This can only be done after the poll 
has been closed first
14) `/view_voters {poll_id}` - Show which voters have voted and which have not
15) `/about` - View miscellaneous information about the bot
16) `/view_polls` - View all polls created by you
17) `/delete_poll {poll_id}` - Delete poll by poll_id
18) `/help` - View commands available to the bot

Commands for testing and debugging purposes: 
1) `/vote_admin ...` - Casts a vote on behalf of the specified user  
   ```
   /vote_admin @{username} {poll_id}: {option_1} > {option_2} > ... > {option_n}
   ```
2) `/close_poll_admin {poll_id}` - Close a poll
(typically only the poll's author is allowed to do this)
3) `/unclose_poll_admin {poll_id}` - Reopen a poll (typically a poll cannot be reopened)
4) `/lookup_from_username_admin {username}` - Resolve user ID(s) given username
5) `/insert_user_admin {user_id} {username}` - Insert a user with user_id and username  
    `/insert_user_admin {user_id} {username}`  
    `/insert_user_admin {user_id} {username} --force`

### Backend Setup
Project was built using `Python3.12`

1. Create a database and database user for the bot program to use as follows:
   ```SQL
   create database ranked_choice_voting;
   create user 'rcv_user'@'localhost' identified by <YOUR_MYSQL_PASSWORD>;
   GRANT create, alter, delete, index, insert, select, update, references ON ranked_choice_voting.* TO 'rcv_user'@'localhost';
   GRANT reload ON *.* TO 'rcv_user'@'localhost';
   ```
2. Create a config.yml file at the project root using config.example.yml as a template,
   and fill it up with MySQL credentials and telegram bot API token
3. Create a new virtual env at the project root and activate it
   ```shell
   $ python3.12 -m venv venv
   $ source venv/bin/activate
   ```
4. Install dependencies
   ```shell
   (venv) $ python -m pip install -r requirements.txt
   ```
   The schema is created on startup (`database/schema.sql`, applied with
   `CREATE TABLE IF NOT EXISTS`), so there is no separate bootstrap step.
5. Set up the `pyo3` rust extensions  
   5.1. Install rust and native dependencies  
   `sudo apt install rustc cargo python3-dev libmariadb-dev`  
   5.2. Generate the python type stubs (`py_rcv.pyi`, `rcv_db_py.pyi`) so
   editors and type checkers see the real signatures  
   `. scripts/gen_stubs.sh`  
   5.3. Build the tally extension  
   `maturin develop --bindings pyo3 --release`  
   5.4. Build the database bridge (needs `rcv_db_py.so` at the project root)  
   `cd rcv_db_py && cargo build --release && cp target/release/librcv_db_py.so ../rcv_db_py.so`
6. Install and run Redis cache
    - `sudo apt update`
    - `sudo apt install redis-server -y`
    - `sudo vim /etc/redis/redis.conf`
      - Change `supervised no` to `supervised systemd`
    - `sudo systemctl restart redis`
    - `sudo systemctl status redis`
    - `sudo systemctl enable --now redis-server`
7. Run the bot
   ```shell
   (venv) $ python bot.py
   ```
8. Run the webapp backend server  
   8.1. development    
   `python webapp.py --port <YOUR_PORT_NUMBER>`  
   8.2. production (requires ASGI configuration as well)  
   `uvicorn webapp:app --host 0.0.0.0 --port <YOUR_PORT_NUMBER>`

## Docker Deployment
To run supporting Redis and MariaDB containers, create 
a `db_user_pw.txt` file with your DB password and 
run the following command from the project root:

```shell
sudo docker compose -f ./docker-compose.dev.yml up -d
```

Tear down everything including volumes with:
```shell
sudo docker compose -f ./docker-compose.dev.yml down -v
```

There's also a docker compose for starting the MariaDB containers 
directly at `docker-compose.mariadb.yml`:
1. `sudo docker compose -f ./docker-compose.mariadb.yml up`diesel = { version = "2.3",
2. `sudo docker compose -f ./docker-compose.mariadb.yml down`

### Schema

`database/schema.sql` is the single source of truth for the schema: the bot
applies it at startup (`CREATE TABLE IF NOT EXISTS`, so it is idempotent) and
the Rust integration tests replay it against a scratch database. There is no
migration framework — to change a column, edit `database/schema.sql` and
`rcv_db/src/schema.rs` together and apply the corresponding `ALTER TABLE` to
existing deployments.

`database/schema.py::initialize_db()` then runs the idempotent legacy upgrades
in `LEGACY_SCHEMA_UPGRADES`, so a database created before the Rust port is
repaired in place on start-up: it adds the `users_tele_id` unique key and the
`users_username` index that the Rust `ON DUPLICATE KEY` upserts rely on, and it
gives legacy zero `polls.close_time` values the same nominal one-day window new
polls get (diesel/chrono cannot deserialize `0000-00-00 00:00:00`). The
`voterankings` CHECK constraint only exists in the fresh schema: old MariaDB
versions ignore CHECK constraints and never dump them, and the write path
enforces the same invariant anyway.

`polls.vote_algorithm` is the last column in both files because migration 002
added it with `ALTER TABLE`; keep it there so a data-only dump restored with
positional `INSERT INTO polls VALUES (...)` keeps lining up.


### Running unit tests
Unit tests live in `unittests/` (bot behaviour) and `tests/` (database +
algorithm layers). The bot-interaction tests need both Rust extensions (setup
step 5) **and** a throw-away MariaDB, because the database layer is the only
one there is: the harness refuses to run without one rather than silently
skipping.

The quickest way to get everything locally is the dev-database bootstrap,
which installs the MariaDB client headers, starts a server on `:3307` and
exports the two variables below:

```shell
$ . scripts/devdb.sh          # RCV_DB_TEST_URL + TZ=UTC are set for you
(venv) $ python -m pytest unittests tests/test_database.py -v
```

CI (`.github/workflows/unittests.yml`) does the same thing with a `mariadb:11.4`
service container and `RCV_DB_TEST_URL=mysql://rcv:rcv@127.0.0.1:3306/rcv_test`;
the database name must contain `test` because every table is truncated between
cases. `TZ=UTC` matters too: every timestamp in the database is UTC.

Run a single test file:
```shell
(venv) $ python -m pytest unittests/test_handler_signatures.py -v
```

Note: use `python -m pytest` from the project root, not bare `pytest`,
so that project modules such as `handlers` can be imported.

#### Fake Telegram server for tests

The bot command/interaction tests do not talk to Telegram. Instead they run
the real `RankedChoiceBot` application against:

* `test_telegram_server/` - a small threaded fake Bot API server. It records
  every outgoing Bot API call (so tests can assert on messages, keyboards,
  callback answers, invoices, etc.), returns Bot API-shaped responses, and
  supports injecting failures for error-handling tests.
* a throw-away MariaDB database selected by `RCV_DB_TEST_URL` (see
  `scripts/devdb.sh`), reached through the `rcv_db_py` pool, and
* a generated test config under `.test_run/config/config.yml`. No developer
  `config/config.yml` is read or modified.

Incoming updates are built with `test_telegram_server/updates.py` and fed
through `Application.process_update`, so command parsing, filters, middleware,
chat contexts and callback routing are all exercised end to end.

All filesystem/environment/`sys.path` access for this test infrastructure is
isolated in `test_telegram_server/runtime.py`; every other test-server module
and test file imports helpers from there instead of importing `os` or `sys`.

Run just the bot interaction tests with:

```shell
(venv) $ python -m pytest unittests -v
```

To run them, build the `rcv_db_py` extension and start the dev MariaDB (see
`scripts/devdb.sh`), then:

```shell
(venv) $ RCV_DB_TEST_URL=mysql://rcv:rcv@127.0.0.1:3307/rcv_test \
    TZ=UTC python -m pytest unittests tests -v
```

The harness opens the `rcv_db_py` pool against that database and applies
`database/schema.sql`; the database name must contain `test` because every
table is truncated between tests. `TZ=UTC` matters: every timestamp in the
database is UTC.


### Database Schema
The DDL lives in `database/schema.sql`; the Rust row definitions are in
`rcv_db/src/schema.rs`

![Schema Image](https://raw.githubusercontent.com/milselarch/RCV-tele-bot/master/database/db-diagram.svg)

### Frontend Setup
Uses node `v20.10.0`   

Installation:  
1. `nvm use v20.10.0`
2. `cd telegram-webapp`
3. `npm install`

Development run instructions:
1. `cd telegram-webapp`
2. `npm run start`

Production build instructions:
1. `firebase init`
2. `npm run build`
3. `firebase deploy`

### Conventions

House style and the rules a change is reviewed against live in
[`AGENTS.md`](AGENTS.md) (docstring layout, explicit base classes, strict
typing, where SQL is allowed, how the stubs and tests are regenerated/run).

### TODO:
1. webapp for poll creation and management
2. use a shortcode to reference polls rather than by ID
3. remove chat contexts after a new command has been issued
4. move chat contexts to redis cache instead of database
5. organization from which all members are whitelisted for a poll
   - delegate appointment
   - vote to admit and remove members
6. visible exit polling
7. simple yes / no poll support
8. allow multiple poll option entries to be entered at once in interactive mode
9. dockerization
10. GitHub Action for CI/CD
11. add a todo bot (I ran out of bots)
    - auto-uncheck conditions
      - when any subconditions are unchecked
    - auto-check conditions
      - when all subconditions are checked
    - reminders for uncompleted tasks
      - days of the week
      - X amount of time since last reminder
      - when unchecked for >X amount of time
      - when going from checked to unchecked
12. migrate DB from MySQL to postgres
13. add explanation of RCV elimination strategies in /edit_poll_strategy
14. implement homomorphically encrypted computation of poll results
15. rewrite everything in rust
    - could probably start with db-related code

### todos done:
1. load config from yml using dataclass 
2. GitHub action for version increments
3. add webapp interface for voting
4. handle emoji support in poll options
5. use own maturin lib for RCV poll result computation
6. support the choice of RCV algorithm for poll result computation
7. desegregate id and tele_id in the users table
8. allow voter registration by telegram ID
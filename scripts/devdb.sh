#!/bin/sh
# Bootstrap the throwaway dev environment for rcv_db work.
#
# The harness runs every command in a fresh sandbox: /tmp is tmpfs and no
# packages are preinstalled, while /workspace persists. So each call that
# needs to compile or test has to (re)install the toolchain deps and start
# MariaDB. This script is idempotent and cheap when the data dir already
# exists (the DB itself lives in /workspace so it survives between calls).
set -e

DEVDB_DIR=${DEVDB_DIR:-/workspace/.devdb}
PORT=${DEVDB_PORT:-3307}
SOCK=/tmp/rcvdev.sock

apk add --no-cache -q gcc musl-dev binutils mariadb mariadb-client mariadb-dev \
  >/tmp/apk.log 2>&1 || { tail -20 /tmp/apk.log; exit 1; }

mkdir -p "$DEVDB_DIR"
if [ ! -d "$DEVDB_DIR/mysql" ]; then
  mariadb-install-db --user=root --datadir="$DEVDB_DIR" --auth-root-authentication-method=normal \
    >/tmp/installdb.log 2>&1 || { tail -20 /tmp/installdb.log; exit 1; }
fi

if ! mariadb --socket="$SOCK" -uroot -e 'select 1' >/dev/null 2>&1; then
  mysqld --datadir="$DEVDB_DIR" --socket="$SOCK" --port="$PORT" \
    --bind-address=127.0.0.1 --skip-networking=0 \
    --pid-file=/tmp/rcvdev.pid --user=root \
    --innodb-buffer-pool-size=64M --skip-log-bin \
    >/tmp/mysqld.log 2>&1 &
  for _ in $(seq 1 60); do
    mariadb --socket="$SOCK" -uroot -e 'select 1' >/dev/null 2>&1 && break
    sleep 0.5
  done
  mariadb --socket="$SOCK" -uroot -e 'select 1' >/dev/null 2>&1 || { tail -30 /tmp/mysqld.log; exit 1; }
fi

mariadb --socket="$SOCK" -uroot <<'SQL'
CREATE DATABASE IF NOT EXISTS rcv_test DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
CREATE USER IF NOT EXISTS 'rcv'@'127.0.0.1' IDENTIFIED BY 'rcv';
CREATE USER IF NOT EXISTS 'rcv'@'localhost' IDENTIFIED BY 'rcv';
GRANT ALL PRIVILEGES ON rcv_test.* TO 'rcv'@'127.0.0.1';
GRANT ALL PRIVILEGES ON rcv_test.* TO 'rcv'@'localhost';
FLUSH PRIVILEGES;
SQL

export RCV_DB_TEST_URL="mysql://rcv:rcv@127.0.0.1:${PORT}/rcv_test"
# every timestamp in the database is UTC (see rcv_db/README.md)
export TZ=UTC
export RUSTUP_HOME=/workspace/.toolchain/rustup
export CARGO_HOME=/workspace/.toolchain/cargo
export PATH=/workspace/.toolchain/rustup/toolchains/stable-x86_64-unknown-linux-musl/bin:$PATH
export RUSTFLAGS='-C target-feature=-crt-static'

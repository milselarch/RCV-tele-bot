#!/bin/sh
# Regenerate the python type stubs for both rust extension modules:
#
#   py_rcv.pyi     <- py_rcv    (tally / vote algorithms)
#   rcv_db_py.pyi  <- rcv_db_py (database bridge)
#
# Run from anywhere; it cds to the repository root itself. Needs the rust
# toolchain and the python headers (`python3-dev`) so the generator binaries can
# link libpython.
set -e

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

echo "==> py_rcv.pyi"
cargo run --no-default-features --bin stub_gen

echo "==> rcv_db_py.pyi"
cd "$ROOT/rcv_db_py"
# `--no-default-features` drops `extension-module`; `stub-gen` enables the bin.
cargo run --no-default-features --features stub-gen --bin stub_gen

echo "done: $ROOT/py_rcv.pyi, $ROOT/rcv_db_py.pyi"

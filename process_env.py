"""
The one place that imports `os` and `sys`.

Everything the bot needs from the *process* - environment variables, the
interpreter's exit path - is wrapped in a small typed function here, so a
reviewer can audit the whole dangerous surface by reading this file instead of
grepping the codebase for `os.environ` and `sys.exit` call sites.

Rules (see the "Dangerous imports" section of `AGENTS.md`):

* only this module imports `os`, `sys`, `subprocess`, `shutil`, `socket`,
  `signal`, `ctypes` or `multiprocessing`;
* every such use sits inside a function whose signature says what it does
  (`env`, `exit_with`), never a bare module re-export;
* everything else imports *these functions*, so a call site reads as intent
  ("the configured database URL") rather than as mechanism.

Kept dependency-free on purpose: `database/*` and the dev scripts both import
it, so it must not import either of them.
"""

from __future__ import annotations

import os
import sys
from typing import NoReturn, Optional


def env(name: str) -> Optional[str]:
    """
    The environment variable, or None when it is unset or blank.

    Blank is folded into None so `first_env("A", "B")` behaves like
    `os.environ.get("A") or os.environ.get("B")` - an empty variable counts as
    "not configured" rather than as an empty value.
    """
    value = os.environ.get(name)
    if value is None or not value.strip():
        return None
    return value


def first_env(*names: str) -> Optional[str]:
    """
    The first of `names` that is set (see `env`), else None.
    """
    for name in names:
        value = env(name)
        if value is not None:
            return value
    return None


def int_env(name: str, default: int) -> int:
    """
    The variable parsed as an int, or `default` when it is unset.

    A set-but-unparseable value raises `ValueError`: silently falling back
    would hide a typo in a deployment file.
    """
    value = env(name)
    if value is None:
        return default
    return int(value)


def exit_with(message: str, code: int = 1) -> NoReturn:
    """
    Print `message` to stderr and terminate the process.

    For command-line entry points only (dev scripts, bootstrap helpers); bot
    code raises a typed exception instead of killing the process.
    """
    print(message, file=sys.stderr)
    raise SystemExit(code)


__all__ = ["env", "first_env", "int_env", "exit_with"]

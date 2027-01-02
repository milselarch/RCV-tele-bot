"""
`os` / `sys` (and friends) are imported in exactly one module: `process_env`.

The convention exists so a reviewer can audit every interaction with the
process by reading one short file (see the "Dangerous imports" section of
`AGENTS.md`). This test keeps it honest: it walks the package and fails when a
module imports one of those names directly, unless the module is the boundary
itself or one of the pre-existing exceptions listed below.
"""

from __future__ import annotations

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: Modules whose whole job is the boundary (`process_env`) or the test harness
#: for it.
BOUNDARY = {"process_env.py"}

#: Modules that still import these directly. Each is either a command-line
#: entry point or a pre-existing file this convention has not reached yet;
#: delete a line after migrating that module.
EXCEPTIONS = {
    "bot.py",
    "helpers/constants.py",
    "helpers/config_loader.py",
    "test_telegram_server/runtime.py",
    "tests/parent_import.py",
}

DANGEROUS = {
    "os",
    "sys",
    "subprocess",
    "shutil",
    "socket",
    "signal",
    "ctypes",
    "multiprocessing",
}

SKIP_DIRS = {
    "target", ".devdb", "__pycache__", ".test_run", ".git", ".mypy_cache",
}


def _modules():
    for path in sorted(ROOT.rglob("*.py")):
        parts = set(path.relative_to(ROOT).parts)
        if parts & SKIP_DIRS:
            continue
        yield path.relative_to(ROOT).as_posix(), path


def _imported_names(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            if node.module:
                yield node.module.split(".")[0]


def test_only_the_boundary_module_imports_os_and_sys():
    offenders = {}
    for name, path in _modules():
        if name in BOUNDARY or name in EXCEPTIONS:
            continue
        names = set(_imported_names(ast.parse(path.read_text())))
        hits = DANGEROUS.intersection(names)
        if hits:
            offenders[name] = sorted(hits)

    assert not offenders, (
        "these modules must import from `process_env` instead of importing "
        f"the process directly: {offenders}"
    )


def test_the_boundary_module_exists_and_exports_the_wrappers():
    import process_env

    for name in ("env", "first_env", "int_env", "exit_with"):
        assert hasattr(process_env, name), name
    assert process_env.__all__ == ["env", "first_env", "int_env", "exit_with"]


def test_exceptions_are_real_files():
    for name in sorted(EXCEPTIONS | BOUNDARY):
        assert (ROOT / name).is_file(), (
            f"{name} is listed as an exception but does not exist; drop it so "
            "the list cannot rot"
        )

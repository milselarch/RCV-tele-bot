"""
The extension module and its generated type stubs must stay in sync.

`rcv_db_py.pyi` is produced by `pyo3-stub-gen` from the `#[gen_stub_*]`
annotations in `rcv_db_py/src` (see `rcv_db_py/src/bin/stub_gen.rs`). Nothing
enforces that at build time, so this test compares the stub against the
compiled module: it fails when a `#[staticmethod]`, a `#[pyclass]`, a member or
an exception base is added/renamed without regenerating the stub (or when the
stub is regenerated but the annotation is missing).
"""

from __future__ import annotations

import ast
import pathlib

import rcv_db_py

STUB_PATH = pathlib.Path(rcv_db_py.__file__).with_suffix(".pyi")


def _stub() -> ast.Module:
    assert STUB_PATH.is_file(), (
        f"{STUB_PATH} is missing; regenerate it with "
        "`sh scripts/gen_stubs.sh`"
    )
    return ast.parse(STUB_PATH.read_text(encoding="utf-8"))


def _stub_functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


def _stub_classes(tree: ast.Module) -> dict[str, ast.ClassDef]:
    return {
        node.name: node for node in tree.body if isinstance(node, ast.ClassDef)
    }


def _is_exception(obj) -> bool:
    return isinstance(obj, type) and issubclass(obj, BaseException)


def _runtime_names() -> tuple[set[str], set[str]]:
    functions, classes = set(), set()
    for name in dir(rcv_db_py):
        if name.startswith("_"):
            continue
        member = getattr(rcv_db_py, name)
        (classes if isinstance(member, type) else functions).add(name)
    return functions, classes


def test_stub_functions_match_the_module():
    tree = _stub()
    stub_functions = set(_stub_functions(tree))
    runtime_functions, _ = _runtime_names()

    missing = runtime_functions - stub_functions
    stale = stub_functions - runtime_functions
    assert not missing, (
        "these module-level functions exist at runtime but not in "
        f"rcv_db_py.pyi: {sorted(missing)}"
    )
    assert not stale, (
        f"these functions are in rcv_db_py.pyi but no longer exist: "
        f"{sorted(stale)}"
    )


def test_stub_classes_match_the_module():
    tree = _stub()
    stub_classes = set(_stub_classes(tree))
    _, runtime_classes = _runtime_names()

    assert stub_classes == runtime_classes, (
        "class mismatch - runtime only: "
        f"{sorted(runtime_classes - stub_classes)}, stub only: "
        f"{sorted(stub_classes - runtime_classes)}"
    )


def test_exception_hierarchy_is_preserved():
    """
    A derived exception is listed as `class X(Base)`, not `builtins.X`.
    """
    classes = _stub_classes(_stub())
    for name, node in classes.items():
        member = getattr(rcv_db_py, name)
        if not _is_exception(member):
            continue
        # `builtins.Exception` in the stub is `Exception` at runtime
        stub_bases = [
            ast.unparse(base).removeprefix("builtins.") for base in node.bases
        ]
        runtime_base = member.__mro__[1].__name__
        assert stub_bases == [runtime_base], (
            f"{name}: stub bases {stub_bases} != [{runtime_base!r}]"
        )


def test_stub_members_match_each_class():
    classes = _stub_classes(_stub())
    for name, node in classes.items():
        cls = getattr(rcv_db_py, name)
        if _is_exception(cls):
            # exceptions are opaque in python; the stub only records the base
            continue
        stub_members = {
            member.name
            for member in node.body
            if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        runtime_members = {
            member for member in dir(cls) if not member.startswith("_")
        }
        # dunders the stub lists explicitly (they are part of `dir`, but the
        # filter above hides them); `#[new]` lands in `cls.__dict__` too
        runtime_members |= {
            member
            for member in ("__eq__", "__new__", "__repr__")
            if member in cls.__dict__
        }
        assert stub_members == runtime_members, (
            f"{name}: runtime only {sorted(runtime_members - stub_members)}, "
            f"stub only {sorted(stub_members - runtime_members)}"
        )

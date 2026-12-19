# mypy: allow-untyped-defs
"""File for checking typing issues.

This file is not executed, it is only checked by mypy to ensure that
none of the code triggers any mypy errors.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Literal

from typing_extensions import assert_type

from _pytest._py.path import LocalPath
import pytest
from pytest import MonkeyPatch
from pytest import ScopeName
from pytest import TestReport
from pytest import Traceback
from pytest import TracebackEntry


def check_traceback_filter(
    item: pytest.Item, excinfo: pytest.ExceptionInfo[BaseException]
) -> None:
    def keep(entry: TracebackEntry) -> bool:
        return entry.path == item.path

    assert_type(item.traceback_filter(excinfo), Traceback)
    assert_type(excinfo.traceback.filter(keep), Traceback)

    class CustomItem(pytest.Item):
        def traceback_filter(
            self, excinfo: pytest.ExceptionInfo[BaseException]
        ) -> Traceback:
            return super().traceback_filter(excinfo).filter(keep)


# Issue #7488.
@pytest.mark.xfail(raises=RuntimeError)
def check_mark_xfail_raises() -> None:
    pass


# Issue #7494.
@pytest.fixture(params=[(0, 0), (1, 1)], ids=lambda x: str(x[0]))
def check_fixture_ids_callable() -> None:
    pass


# Issue #7494.
@pytest.mark.parametrize("func", [str, int], ids=lambda x: str(x.__name__))
def check_parametrize_ids_callable(func) -> None:
    pass


# Issue #10999.
def check_monkeypatch_typeddict(monkeypatch: MonkeyPatch) -> None:
    from typing import TypedDict

    class Foo(TypedDict):
        x: int
        y: float

    a: Foo = {"x": 1, "y": 3.14}
    monkeypatch.setitem(a, "x", 2)
    monkeypatch.delitem(a, "y")


def check_raises_is_a_context_manager(val: bool) -> None:
    with pytest.raises(RuntimeError) if val else contextlib.nullcontext() as excinfo:
        pass
    assert_type(excinfo, pytest.ExceptionInfo[RuntimeError] | None)


# Issue #12941.
def check_testreport_attributes(report: TestReport) -> None:
    assert_type(report.when, Literal["setup", "call", "teardown"])
    assert_type(report.location, tuple[str, int | None, str])


# Issue #14234.
@pytest.mark.parametrize("x", [1, 2], ids=[pytest.HIDDEN_PARAM, "visible"])
def test_hidden_param(x: int) -> None:
    pass


# Issue #14137.
def check_scope_typing() -> None:

    custom_scope: ScopeName = "function"
    assert_type(custom_scope, ScopeName)


# Issue #14606.
@pytest.mark.parametrize("x", [ImportError, AttributeError])
def check_mypy_bug_with_argvalues(x) -> None:
    pass


def check_local_path_join(tmpdir: LocalPath) -> None:
    tmpdir.join("subdir", Path("example.txt"))

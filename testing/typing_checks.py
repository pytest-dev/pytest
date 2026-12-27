# mypy: allow-untyped-defs
"""File for checking typing issues.

This file is not executed, it is only checked by mypy to ensure that
none of the code triggers any mypy errors.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from collections.abc import Generator
from collections.abc import Iterator
import contextlib
from pathlib import Path
from typing import Literal

from typing_extensions import assert_type

from _pytest._py.path import LocalPath
import pytest
from pytest import MonkeyPatch
from pytest import ScopeName
from pytest import TestReport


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


# Issue #14853.
def check_fixture_factory(value: str) -> pytest.FixtureFunctionDefinition[str]:
    @pytest.fixture
    def generated_fixture() -> str:
        return value

    return generated_fixture


# Issue #14853: a bare annotation defaults the value type to Any.
def check_fixture_factory_bare(value: str) -> pytest.FixtureFunctionDefinition:
    return check_fixture_factory(value)


@pytest.fixture
def returning_fixture() -> int:
    return 1


@pytest.fixture(scope="module")
def yielding_fixture() -> Iterator[str]:
    yield ""


@pytest.fixture
def generator_fixture() -> Generator[bytes]:
    yield b""


@pytest.fixture
async def async_yielding_fixture() -> AsyncIterator[float]:
    yield 1.0


def check_fixture_function_definition_value() -> None:
    assert_type(returning_fixture, pytest.FixtureFunctionDefinition[int])
    assert_type(yielding_fixture, pytest.FixtureFunctionDefinition[str])
    assert_type(generator_fixture, pytest.FixtureFunctionDefinition[bytes])
    assert_type(async_yielding_fixture, pytest.FixtureFunctionDefinition[float])


def check_fixture_direct_call_rejected() -> None:
    returning_fixture()  # type: ignore[operator]

# mypy: allow-untyped-defs
from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
import os
import sys
import traceback
import types
from typing import Literal
import warnings

import pluggy

from _pytest.config import Config
from _pytest.config import parse_warning_filter
from _pytest.main import Session
from _pytest.nodes import Item
from _pytest.nodes import MarkerOrder
from _pytest.terminal import TerminalReporter
from _pytest.tracemalloc import tracemalloc_message
import pytest


# Frames from these directories are pytest's own call machinery; the stack
# shown for a warning starts after the last of them.
_INTERNAL_DIRS = (
    os.path.dirname(__file__) + os.sep,
    os.path.dirname(pluggy.__file__) + os.sep,
)
# Python 3.14 moved the pure Python implementation to _py_warnings.
_WARNINGS_FILES = {
    os.path.normcase(path)
    for module in (warnings, sys.modules.get("_py_warnings"))
    if (path := getattr(module, "__file__", None)) is not None
}


def _user_stack(frame: types.FrameType) -> traceback.StackSummary:
    """Extract the stack up to ``frame``, keeping only frames after the
    last pytest/pluggy frame and dropping the warnings module itself."""
    frames = [
        fs
        for fs in traceback.extract_stack(frame)
        if os.path.normcase(fs.filename) not in _WARNINGS_FILES
    ]
    last_internal = max(
        (i for i, fs in enumerate(frames) if fs.filename.startswith(_INTERNAL_DIRS)),
        default=-1,
    )
    frames = [
        fs
        for fs in frames[last_internal + 1 :]
        if not fs.filename.startswith("<frozen ")
    ]
    return traceback.StackSummary.from_list(frames)


def record_warning_with_stack(
    log: list[warnings.WarningMessage],
    message,
    category,
    filename,
    lineno,
    file=None,
    line=None,
) -> None:
    """``warnings.showwarning`` replacement used at ``-vv``.

    Records the warning like ``catch_warnings(record=True)`` does, plus the
    stack it was issued from, which only exists while ``warnings.warn`` runs.
    """
    caller = sys._getframe(1)
    # warnings._showwarnmsg() holds the full WarningMessage (with ``source``,
    # used for the tracemalloc hint); fall back to rebuilding it.
    msg = caller.f_locals.get("msg")
    if not isinstance(msg, warnings.WarningMessage):
        msg = warnings.WarningMessage(message, category, filename, lineno, file, line)
    msg._pytest_stack = _user_stack(caller)  # type: ignore[attr-defined]
    log.append(msg)


@contextmanager
def catch_warnings_for_item(
    config: Config,
    ihook,
    when: Literal["config", "collect", "runtest"],
    item: Item | None,
    *,
    record: bool = True,
) -> Generator[None]:
    """Context manager that catches warnings generated in the contained execution block.

    ``item`` can be None if we are not in the context of an item execution.

    Each warning captured triggers the ``pytest_warning_recorded`` hook.
    """
    with config._catch_configured_warnings(record=record) as log:
        # apply filters from "filterwarnings" marks
        nodeid = "" if item is None else item.nodeid
        if item is not None:
            # The filter applied last wins, so apply the closest one last.
            for _node, mark in item._iter_markers_with_node(
                name="filterwarnings", order=MarkerOrder.FARTHEST_FIRST
            ):
                for arg in mark.args:
                    warnings.filterwarnings(*parse_warning_filter(arg, escape=False))

        try:
            yield
        finally:
            if record:
                # mypy can't infer that record=True means log is not None; help it.
                assert log is not None

                for warning_message in log:
                    ihook.pytest_warning_recorded.call_historic(
                        kwargs=dict(
                            warning_message=warning_message,
                            nodeid=nodeid,
                            when=when,
                            location=None,
                        )
                    )


def warning_record_to_str(warning_message: warnings.WarningMessage) -> str:
    """Convert a warnings.WarningMessage to a string."""
    result = warnings.formatwarning(
        str(warning_message.message),
        warning_message.category,
        warning_message.filename,
        warning_message.lineno,
        warning_message.line,
    )
    stack = getattr(warning_message, "_pytest_stack", None)
    if stack:
        result += "Issued from:\n" + "".join(stack.format())
    return result + tracemalloc_message(warning_message.source)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_protocol(item: Item) -> Generator[None, object, object]:
    with catch_warnings_for_item(
        config=item.config, ihook=item.ihook, when="runtest", item=item
    ):
        return (yield)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection(session: Session) -> Generator[None, object, object]:
    config = session.config
    with catch_warnings_for_item(
        config=config, ihook=config.hook, when="collect", item=None
    ):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_terminal_summary(
    terminalreporter: TerminalReporter,
) -> Generator[None]:
    config = terminalreporter.config
    with catch_warnings_for_item(
        config=config, ihook=config.hook, when="config", item=None
    ):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_sessionfinish(session: Session) -> Generator[None]:
    config = session.config
    with catch_warnings_for_item(
        config=config, ihook=config.hook, when="config", item=None
    ):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_load_initial_conftests(
    early_config: Config,
) -> Generator[None]:
    with catch_warnings_for_item(
        config=early_config, ihook=early_config.hook, when="config", item=None
    ):
        return (yield)


def pytest_configure(config: Config) -> None:
    config.addinivalue_line(
        "markers",
        "filterwarnings(warning): add a warning filter to the given test. "
        "see https://docs.pytest.org/en/stable/how-to/capture-warnings.html#pytest-mark-filterwarnings ",
    )

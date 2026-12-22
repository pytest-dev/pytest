from __future__ import annotations

from collections.abc import Generator
import math
import os
import sys
import threading
from typing import TYPE_CHECKING

from _pytest import timing
from _pytest.config import Config
from _pytest.config import UsageError
from _pytest.config.argparsing import Parser
from _pytest.debugging import pytestPDB
from _pytest.nodes import Item
from _pytest.nodes import Node
from _pytest.stash import StashKey
import pytest


if TYPE_CHECKING:
    from bdb import Bdb


fault_handler_original_stderr_fd_key = StashKey[int]()
fault_handler_stderr_fd_key = StashKey[int]()


def pytest_addoption(parser: Parser) -> None:
    help_timeout = (
        "Dump the traceback of all threads if a test takes "
        "more than TIMEOUT seconds to finish"
    )
    help_exit_on_timeout = (
        "Exit the test process if a test takes more than "
        "faulthandler_timeout seconds to finish"
    )
    parser.addini("faulthandler_timeout", help_timeout, type=float | str, default=0.0)
    parser.addini(
        "faulthandler_exit_on_timeout", help_exit_on_timeout, type="bool", default=False
    )


def pytest_configure(config: Config) -> None:
    import faulthandler

    # Eagerly validate the value; it is only read lazily when a test runs.
    get_timeout_config_value(config)

    # at teardown we want to restore the original faulthandler fileno
    # but faulthandler has no api to return the original fileno
    # so here we stash the stderr fileno to be used at teardown
    # sys.stderr and sys.__stderr__ may be closed or patched during the session
    # so we can't rely on their values being good at that point (#11572).
    stderr_fileno = get_stderr_fileno()
    if faulthandler.is_enabled():
        config.stash[fault_handler_original_stderr_fd_key] = stderr_fileno
    config.stash[fault_handler_stderr_fd_key] = os.dup(stderr_fileno)
    faulthandler.enable(file=config.stash[fault_handler_stderr_fd_key])


def pytest_unconfigure(config: Config) -> None:
    import faulthandler

    faulthandler.disable()
    # Close the dup file installed during pytest_configure.
    if fault_handler_stderr_fd_key in config.stash:
        os.close(config.stash[fault_handler_stderr_fd_key])
        del config.stash[fault_handler_stderr_fd_key]
    # Re-enable the faulthandler if it was originally enabled.
    if fault_handler_original_stderr_fd_key in config.stash:
        faulthandler.enable(config.stash[fault_handler_original_stderr_fd_key])
        del config.stash[fault_handler_original_stderr_fd_key]


def get_stderr_fileno() -> int:
    try:
        fileno = sys.stderr.fileno()
        # The Twisted Logger will return an invalid file descriptor since it is not backed
        # by an FD. So, let's also forward this to the same code path as with pytest-xdist.
        if fileno == -1:
            raise AttributeError()
        return fileno
    except (AttributeError, ValueError):
        # pytest-xdist monkeypatches sys.stderr with an object that is not an actual file.
        # https://docs.python.org/3/library/faulthandler.html#issue-with-file-descriptors
        # This is potentially dangerous, but the best we can do.
        assert sys.__stderr__ is not None
        return sys.__stderr__.fileno()


def get_timeout_config_value(config: Config) -> float:
    value = config.getini("faulthandler_timeout")
    try:
        timeout = float(value or 0.0)
    except ValueError:
        raise UsageError(
            f"{config.inipath}: config option 'faulthandler_timeout' expects a "
            f"number, got {value!r}"
        ) from None
    # nan would silently disable the timeout, and faulthandler.dump_traceback_later
    # raises OverflowError for values above threading.TIMEOUT_MAX (inf included).
    if not math.isfinite(timeout) or timeout > threading.TIMEOUT_MAX:
        raise UsageError(
            f"{config.inipath}: config option 'faulthandler_timeout' expects a "
            f"finite number up to {threading.TIMEOUT_MAX:g}, got {value!r}"
        )
    return timeout


def get_exit_on_timeout_config_value(config: Config) -> bool:
    exit_on_timeout = config.getini("faulthandler_exit_on_timeout")
    assert isinstance(exit_on_timeout, bool)
    return exit_on_timeout


class DumpTracebackTimer:
    """The ``faulthandler_timeout`` of a single test.

    Can be paused while a person might be interacting with the process. The
    paused time does not count towards the timeout, and resuming continues with
    the time which was left, so a test cannot extend its timeout by failing
    repeatedly (e.g. with subtests).
    """

    def __init__(self, timeout: float, *, file: int, exit: bool) -> None:
        self._remaining = timeout
        self._file = file
        self._exit = exit
        self._running_since: timing.Instant | None = None

    def resume(self) -> None:
        """Start or continue the timeout, unless it is running or has expired."""
        import faulthandler

        if self._running_since is None and self._remaining > 0:
            self._running_since = timing.Instant()
            faulthandler.dump_traceback_later(
                self._remaining, file=self._file, exit=self._exit
            )

    def pause(self) -> bool:
        """Stop the timeout, return whether it was running."""
        import faulthandler

        if self._running_since is None:
            return False
        faulthandler.cancel_dump_traceback_later()
        self._remaining -= self._running_since.elapsed().seconds
        self._running_since = None
        return True


dump_traceback_timer_key = StashKey[DumpTracebackTimer]()


@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_protocol(item: Item) -> Generator[None, object, object]:
    timeout = get_timeout_config_value(item.config)
    if timeout <= 0:
        return (yield)

    timer = DumpTracebackTimer(
        timeout,
        file=item.config.stash[fault_handler_stderr_fd_key],
        exit=get_exit_on_timeout_config_value(item.config),
    )
    item.config.stash[dump_traceback_timer_key] = timer
    timer.resume()
    try:
        return (yield)
    finally:
        timer.pause()
        del item.config.stash[dump_traceback_timer_key]


@pytest.hookimpl(tryfirst=True)
def pytest_enter_pdb(config: Config) -> None:
    """Pause the timeout before entering pdb."""
    timer = config.stash.get(dump_traceback_timer_key, None)
    if timer is not None:
        timer.pause()


@pytest.hookimpl(trylast=True)
def pytest_leave_pdb(config: Config, pdb: Bdb) -> None:
    """Resume the timeout after leaving pdb.

    pytest_enter_pdb is not called when pdb stops at one of its own breakpoints
    after a ``continue``, or when returning from a recursive debugger to the
    outer one. Keep the timeout paused if either can happen, otherwise it would
    expire at the prompt.
    """
    timer = config.stash.get(dump_traceback_timer_key, None)
    if timer is not None and not pdb.breaks and not pytestPDB._recursive_debug:
        timer.resume()


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_exception_interact(node: Node) -> Generator[None, object, object]:
    """Pause the timeout while plugins handle an exception interactively.

    This is called for every failure, so the timeout must continue afterwards
    in order to cover the rest of the test and its teardown (#15180).
    """
    timer = node.config.stash.get(dump_traceback_timer_key, None)
    paused = timer is not None and timer.pause()
    try:
        return (yield)
    finally:
        # Leave it alone if it was already paused by an earlier pdb session.
        if timer is not None and paused:
            timer.resume()

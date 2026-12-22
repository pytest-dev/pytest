# mypy: allow-untyped-defs
from __future__ import annotations

import bdb
from collections.abc import Iterator
import io
import os
import sys

from _pytest import faulthandler as faulthandler_plugin
from _pytest.debugging import pytestPDB
from _pytest.faulthandler import dump_traceback_timer_key
from _pytest.faulthandler import DumpTracebackTimer
from _pytest.pytester import Pytester
from _pytest.timing import MockTiming
import pytest


def test_enabled(pytester: Pytester) -> None:
    """Test single crashing test displays a traceback."""
    pytester.makepyfile(
        """
    import faulthandler
    def test_crash():
        faulthandler._sigabrt()
    """
    )
    result = pytester.runpytest_subprocess()
    result.stderr.fnmatch_lines(["*Fatal Python error*"])
    assert result.ret != 0


def setup_crashing_test(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import faulthandler
        import atexit
        def test_ok():
            atexit.register(faulthandler._sigabrt)
        """
    )


def test_crash_during_shutdown_captured(pytester: Pytester) -> None:
    """
    Re-enable faulthandler if pytest encountered it enabled during configure.
    We should be able to then see crashes during interpreter shutdown.
    """
    setup_crashing_test(pytester)
    args = (sys.executable, "-Xfaulthandler", "-mpytest")
    result = pytester.run(*args)
    result.stderr.fnmatch_lines(["*Fatal Python error*"])
    assert result.ret != 0


def test_crash_during_shutdown_not_captured(pytester: Pytester) -> None:
    """
    Check that pytest leaves faulthandler disabled if it was not enabled during configure.
    This prevents us from seeing crashes during interpreter shutdown (see #8260).
    """
    setup_crashing_test(pytester)
    args = (sys.executable, "-mpytest")
    result = pytester.run(*args)
    result.stderr.no_fnmatch_line("*Fatal Python error*")
    assert result.ret != 0


def test_disabled(pytester: Pytester) -> None:
    """Test option to disable fault handler in the command line."""
    pytester.makepyfile(
        """
    import faulthandler
    def test_disabled():
        assert not faulthandler.is_enabled()
    """
    )
    result = pytester.runpytest_subprocess("-p", "no:faulthandler")
    result.stdout.fnmatch_lines(["*1 passed*"])
    assert result.ret == 0


@pytest.mark.keep_ci_var
@pytest.mark.parametrize(
    "enabled",
    [
        pytest.param(
            True,
            marks=pytest.mark.skipif(
                bool(os.environ.get("CI"))
                and sys.platform == "linux"
                and sys.version_info >= (3, 14),
                reason="sometimes crashes on CI because of truncated outputs (#7022)",
            ),
        ),
        False,
    ],
)
def test_timeout(pytester: Pytester, enabled: bool) -> None:
    """Test option to dump tracebacks after a certain timeout.

    If faulthandler is disabled, no traceback will be dumped.
    """
    pytester.makepyfile(
        """
    import os, time
    def test_timeout():
        time.sleep(1 if "CI" in os.environ else 0.1)
    """
    )
    pytester.makeini(
        """
        [pytest]
        faulthandler_timeout = 0.01
        """
    )
    args = ["-p", "no:faulthandler"] if not enabled else []

    result = pytester.runpytest_subprocess(*args)
    tb_output = "most recent call first"
    if enabled:
        result.stderr.fnmatch_lines([f"*{tb_output}*"])
    else:
        assert tb_output not in result.stderr.str()
    result.stdout.fnmatch_lines(["*1 passed*"])
    assert result.ret == 0


@pytest.mark.parametrize(
    ("value", "expected"), [(5, 5), (0.01, 0.01), ('"0.01"', "0.01")]
)
def test_timeout_toml(
    pytester: Pytester, value: float | str, expected: float | str
) -> None:
    """The timeout accepts native TOML numbers and strings."""
    pytester.maketoml(
        f"""
        [pytest]
        faulthandler_timeout = {value}
        """
    )
    config = pytester.parseconfig()
    assert config.getini("faulthandler_timeout") == expected


def test_timeout_invalid(pytester: Pytester) -> None:
    """An invalid timeout is a usage error, not an internal error."""
    pytester.makeini("[pytest]\nfaulthandler_timeout = abc\n")
    pytester.makepyfile("def test(): pass")

    result = pytester.runpytest()

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(
        ["*config option 'faulthandler_timeout' expects a number, got 'abc'"]
    )
    result.stdout.no_fnmatch_line("*INTERNALERROR*")


@pytest.mark.parametrize(
    "value, shown",
    [
        ("inf", "inf"),
        ("-inf", "-inf"),
        ("nan", "nan"),
        ("1e20", "1e+20"),
    ],
)
def test_timeout_not_finite_or_too_large(
    pytester: Pytester, value: str, shown: str
) -> None:
    """A timeout faulthandler can't take is a usage error, and nan doesn't
    silently disable the timeout."""
    pytester.makeini(f"[pytest]\nfaulthandler_timeout = {value}\n")
    pytester.makepyfile("def test(): pass")

    result = pytester.runpytest()

    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(
        [f"*config option 'faulthandler_timeout' expects a finite number*, got {shown}"]
    )
    result.stdout.no_fnmatch_line("*INTERNALERROR*")


@pytest.mark.keep_ci_var
@pytest.mark.skipif(
    "CI" in os.environ and sys.platform == "linux" and sys.version_info >= (3, 14),
    reason="sometimes crashes on CI because of truncated outputs (#7022)",
)
@pytest.mark.parametrize("exit_on_timeout", [True, False])
def test_timeout_and_exit(pytester: Pytester, exit_on_timeout: bool) -> None:
    """Test option to force exit pytest process after a certain timeout."""
    pytester.makepyfile(
        """
    import os, time
    def test_long_sleep_and_raise():
        time.sleep(1 if "CI" in os.environ else 0.1)
        raise AssertionError(
            "This test should have been interrupted before reaching this point."
        )
    """
    )
    pytester.makeini(
        f"""
        [pytest]
        faulthandler_timeout = 0.01
        faulthandler_exit_on_timeout = {"true" if exit_on_timeout else "false"}
        """
    )
    result = pytester.runpytest_subprocess()
    tb_output = "most recent call first"
    result.stderr.fnmatch_lines([f"*{tb_output}*"])
    if exit_on_timeout:
        result.stdout.no_fnmatch_line("*1 failed*")
        result.stdout.no_fnmatch_line("*AssertionError*")
    else:
        result.stdout.fnmatch_lines(["*1 failed*"])
        result.stdout.fnmatch_lines(["*AssertionError*"])
    assert result.ret == 1


@pytest.mark.parametrize("name", ["test_call", "test_setup", "test_subtest"])
def test_timeout_after_failure(pytester: Pytester, name: str) -> None:
    """The timeout still covers whatever runs after a failure (#15180)."""
    p = pytester.makepyfile(
        """
        import time
        import pytest

        @pytest.fixture
        def hang():
            yield
            time.sleep(30)

        @pytest.fixture
        def broken(hang):
            assert 0

        def test_call(hang):
            assert 0

        def test_setup(broken):
            pass

        def test_subtest(subtests):
            with subtests.test():
                assert 0
            time.sleep(30)
        """
    )
    pytester.makeini(
        """
        [pytest]
        faulthandler_timeout = 1
        faulthandler_exit_on_timeout = true
        """
    )
    result = pytester.runpytest_subprocess(f"{p}::{name}")
    result.stderr.fnmatch_lines(["*most recent call first*"])
    result.stdout.no_fnmatch_line("*1 failed*")
    assert result.ret == 1


class TestDumpTracebackTimer:
    @pytest.fixture
    def armed(self, monkeypatch: pytest.MonkeyPatch) -> list[float]:
        """The timeouts passed to faulthandler, emptied when cancelled."""
        import faulthandler

        armed: list[float] = []
        monkeypatch.setattr(
            faulthandler,
            "dump_traceback_later",
            lambda timeout, file, exit: armed.append(timeout),
        )
        monkeypatch.setattr(faulthandler, "cancel_dump_traceback_later", armed.clear)
        return armed

    @pytest.fixture
    def timer(
        self, armed: list[float], mock_timing: MockTiming, pytestconfig: pytest.Config
    ) -> Iterator[DumpTracebackTimer]:
        """A running timer with a timeout of 10s, used by the plugin's hooks."""
        stash = pytestconfig.stash
        original = stash.get(dump_traceback_timer_key, None)
        timer = DumpTracebackTimer(10, file=2, exit=False)
        stash[dump_traceback_timer_key] = timer
        timer.resume()
        yield timer
        if original is None:
            del stash[dump_traceback_timer_key]
        else:
            stash[dump_traceback_timer_key] = original

    def test_paused_time_does_not_count(
        self, timer: DumpTracebackTimer, armed: list[float], mock_timing: MockTiming
    ) -> None:
        assert armed == [10]
        mock_timing.sleep(4)
        assert timer.pause()
        assert not timer.pause()
        assert armed == []
        mock_timing.sleep(100)
        timer.resume()
        timer.resume()
        assert armed == [6]

    def test_not_resumed_when_expired(
        self, timer: DumpTracebackTimer, armed: list[float], mock_timing: MockTiming
    ) -> None:
        mock_timing.sleep(11)
        assert timer.pause()
        timer.resume()
        assert armed == []

    def test_pdb(
        self, timer: DumpTracebackTimer, armed: list[float], pytestconfig: pytest.Config
    ) -> None:
        debugger = bdb.Bdb()
        faulthandler_plugin.pytest_enter_pdb(pytestconfig)
        assert armed == []
        faulthandler_plugin.pytest_leave_pdb(pytestconfig, debugger)
        assert armed == [10]

    def test_pdb_might_prompt_again(
        self,
        timer: DumpTracebackTimer,
        armed: list[float],
        pytestconfig: pytest.Config,
        request: pytest.FixtureRequest,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Stay paused with breakpoints left, and in a recursive debugger."""
        debugger = bdb.Bdb()
        faulthandler_plugin.pytest_enter_pdb(pytestconfig)

        with monkeypatch.context() as mp:
            mp.setattr(debugger, "breaks", {__file__: [1]})
            faulthandler_plugin.pytest_leave_pdb(pytestconfig, debugger)
            assert armed == []
        with monkeypatch.context() as mp:
            mp.setattr(pytestPDB, "_recursive_debug", 1)
            faulthandler_plugin.pytest_leave_pdb(pytestconfig, debugger)
            assert armed == []

        # A later failure does not resume it either.
        hook = faulthandler_plugin.pytest_exception_interact(request.node)
        next(hook)
        with pytest.raises(StopIteration):
            next(hook)
        assert armed == []

    def test_exception_interact(
        self,
        timer: DumpTracebackTimer,
        armed: list[float],
        request: pytest.FixtureRequest,
    ) -> None:
        hook = faulthandler_plugin.pytest_exception_interact(request.node)
        next(hook)
        assert armed == []
        with pytest.raises(StopIteration):
            next(hook)
        assert armed == [10]


def test_already_initialized_crash(pytester: Pytester) -> None:
    """Even if faulthandler is already initialized, we still dump tracebacks on crashes (#8258)."""
    pytester.makepyfile(
        """
        def test():
            import faulthandler
            faulthandler._sigabrt()
    """
    )
    result = pytester.run(
        sys.executable,
        "-X",
        "faulthandler",
        "-mpytest",
        pytester.path,
    )
    result.stderr.fnmatch_lines(["*Fatal Python error*"])
    assert result.ret != 0


def test_get_stderr_fileno_invalid_fd() -> None:
    """Test for faulthandler being able to handle invalid file descriptors for stderr (#8249)."""
    from _pytest.faulthandler import get_stderr_fileno

    class StdErrWrapper(io.StringIO):
        """
        Mimic ``twisted.logger.LoggingFile`` to simulate returning an invalid file descriptor.

        https://github.com/twisted/twisted/blob/twisted-20.3.0/src/twisted/logger/_io.py#L132-L139
        """

        def fileno(self):
            return -1

    wrapper = StdErrWrapper()

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("sys.stderr", wrapper)

        # Even when the stderr wrapper signals an invalid file descriptor,
        # ``_get_stderr_fileno()`` should return the real one.
        assert get_stderr_fileno() == 2

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING

from _pytest.config import ExitCode
from _pytest.looponfail import get_command
from _pytest.looponfail import PollingWatcher
from _pytest.monkeypatch import MonkeyPatch
from _pytest.pathlib import symlink_or_skip
from _pytest.pytester import Pytester
import pytest


if TYPE_CHECKING:
    import pexpect

    Spawn = Callable[[str], pexpect.spawn]

WAITING = "waiting for changes"


def write(path: Path, content: str) -> None:
    """Write a file so that its modification time is sure to change."""
    before = path.stat().st_mtime_ns if path.exists() else 0
    path.write_text(content, encoding="utf-8")
    os.utime(path, ns=(before + 10**9, before + 10**9))


@pytest.fixture
def spawn(pytester: Pytester, request: pytest.FixtureRequest) -> Spawn:
    def spawn(args: str) -> pexpect.spawn:
        child = pytester.spawn_pytest(f"--looponfail {args}", expect_timeout=20.0)
        request.addfinalizer(lambda: stop(child))
        return child

    return spawn


def stop(child: pexpect.spawn) -> None:
    """End the loop like a user does, so the process can exit normally."""
    if child.isalive():
        child.sendintr()
        child.read()
    child.close(force=True)


class TestLoop:
    def test_fail_fix_rerun_all(self, pytester: Pytester, spawn: Spawn) -> None:
        path = pytester.makepyfile("def test_a(): assert 0\ndef test_b(): pass")
        child = spawn("")
        child.expect("1 failed, 1 passed")
        child.expect(WAITING)
        write(path, "def test_a(): assert 1\ndef test_b(): pass")
        child.expect("1 passed")  # Only the failure.
        child.expect("2 passed")  # Then everything, without another change.
        child.expect(WAITING)

    def test_collection_error(self, pytester: Pytester, spawn: Spawn) -> None:
        path = pytester.makepyfile("syntax error")
        child = spawn("")
        child.expect("1 error")
        child.expect(WAITING)
        write(path, "def test_a(): pass")
        child.expect("1 passed")
        child.expect("1 passed")
        child.expect(WAITING)

    def test_failing_test_removed(self, pytester: Pytester, spawn: Spawn) -> None:
        path = pytester.makepyfile("def test_a(): assert 0\ndef test_b(): pass")
        child = spawn("")
        child.expect("1 failed, 1 passed")
        child.expect(WAITING)
        write(path, "def test_b(): pass")
        child.expect("1 passed")
        child.expect(WAITING)

    def test_crash_does_not_end_the_loop(
        self, pytester: Pytester, spawn: Spawn
    ) -> None:
        path = pytester.makepyfile("import os\ndef test_a(): os._exit(9)")
        child = spawn("")
        child.expect(WAITING)
        write(path, "def test_a(): pass")
        child.expect("1 passed")
        child.expect(WAITING)

    def test_change_during_the_run(self, pytester: Pytester, spawn: Spawn) -> None:
        """A change made while tests are running is not lost."""
        pytester.makepyfile(
            """
            from pathlib import Path

            def test_a():
                path = Path("other.py")
                if not path.exists():
                    path.touch()
                    assert 0
            """
        )
        child = spawn("")
        child.expect("1 failed")
        child.expect("1 passed")
        child.expect("1 passed")
        child.expect(WAITING)

    def test_option_in_addopts(self, pytester: Pytester) -> None:
        """The child does not start a loop itself."""
        pytester.makeini("[pytest]\naddopts = -f")
        pytester.makepyfile("def test_a(): pass")
        child = pytester.spawn_pytest("", expect_timeout=20.0)
        child.expect("1 passed")
        child.expect(WAITING)
        stop(child)

    def test_interrupt_while_waiting(self, pytester: Pytester, spawn: Spawn) -> None:
        pytester.makepyfile("def test_a(): pass")
        child = spawn("")
        child.expect(WAITING)
        child.sendintr()
        child.expect_exact("\r\n")
        child.wait()
        assert child.exitstatus == ExitCode.INTERRUPTED

    def test_interrupt_while_running(self, pytester: Pytester, spawn: Spawn) -> None:
        """The child completes its teardown and report."""
        pytester.makepyfile(
            """
            from pathlib import Path
            import time
            import pytest

            @pytest.fixture
            def slow_teardown():
                yield
                time.sleep(1)
                Path("teardown").touch()

            def test_a(slow_teardown):
                print("STARTED")
                time.sleep(30)
            """
        )
        child = spawn("-s")
        child.expect("STARTED")
        child.sendintr()
        child.expect("KeyboardInterrupt")
        child.expect("no tests ran")
        child.wait()
        assert child.exitstatus == ExitCode.INTERRUPTED
        assert (pytester.path / "teardown").exists()

    def test_pdb(self, pytester: Pytester, spawn: Spawn) -> None:
        """The child owns the terminal."""
        pytester.makepyfile("def test_a():\n    value = 41\n    assert 0")
        child = spawn("--pdb")
        child.expect("(Pdb)")
        child.sendline("print(value + 1)")
        child.expect("42")
        child.sendline("c")
        child.expect("1 failed")
        child.expect(WAITING)

    def test_custom_watcher(self, pytester: Pytester, spawn: Spawn) -> None:
        pytester.makeconftest(
            """
            class Watcher:
                count = 0

                def wait(self):
                    self.count += 1
                    if self.count == 2:
                        raise KeyboardInterrupt
                    print("CUSTOM")

            def pytest_looponfail_watcher(config):
                return Watcher()
            """
        )
        pytester.makepyfile("def test_a(): pass")
        child = spawn("-p no:capture")
        child.expect("1 passed")
        child.expect("CUSTOM")
        child.expect("1 passed")
        child.wait()
        assert child.exitstatus == ExitCode.INTERRUPTED

    def test_xdist(
        self, pytester: Pytester, monkeypatch: MonkeyPatch, spawn: Spawn
    ) -> None:
        """The plugin of the same name in released pytest-xdist is ignored."""
        pytest.importorskip("xdist")
        monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", raising=False)
        path = pytester.makepyfile("def test_a(): assert 0\ndef test_b(): pass")
        child = spawn("-p xdist -p xdist.looponfail -n2 --tb=line")
        child.expect("1 failed, 1 passed")
        child.expect(WAITING)
        assert b"def test_a" not in child.before
        write(path, "def test_a(): assert 1\ndef test_b(): pass")
        child.expect("1 passed")
        child.expect("2 passed")
        child.expect(WAITING)


class TestUsageErrors:
    def test_requires_cacheprovider(self, pytester: Pytester) -> None:
        result = pytester.runpytest_subprocess("--looponfail", "-p", "no:cacheprovider")
        assert result.ret == ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(["*requires the cacheprovider plugin*"])

    def test_pytest_main(self, pytester: Pytester) -> None:
        result = pytester.runpytest_inprocess("--looponfail")
        assert result.ret == ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(["*only supported on the command line*"])

    def test_help_takes_precedence(self, pytester: Pytester) -> None:
        result = pytester.runpytest_subprocess("--looponfail", "--help")
        assert result.ret == ExitCode.OK
        result.stdout.no_fnmatch_line(f"*{WAITING}*")
        result.stdout.no_fnmatch_line("*--looponfail-child*")


def test_command_uses_the_current_interpreter(
    pytester: Pytester, monkeypatch: MonkeyPatch
) -> None:
    """``sys.orig_argv`` has the base interpreter for macOS virtual environments."""
    config = pytester.parseconfig("--capture=no")
    args = list(config.invocation_params.args)
    monkeypatch.setattr(sys, "orig_argv", ["/base/python", "-m", "pytest", *args])
    assert get_command(config) == ([sys.executable, "-m", "pytest"], args)


def test_polling_watcher(pytester: Pytester) -> None:
    pytester.makeini("[pytest]")
    path = pytester.makepyfile("")
    for name in ("sub", "node_modules", "__pycache__"):
        (pytester.path / name).mkdir()
    watcher = PollingWatcher(pytester.parseconfig("--capture=no"))

    def changed() -> bool:
        state = watcher._scan()
        result = state != watcher._state
        watcher._state = state
        return result

    assert not changed()
    for ignored in ("data.txt", "node_modules/a.py", "__pycache__/a.py"):
        write(pytester.path / ignored, "")
        assert not changed(), ignored
    for watched in (path, pytester.path / "sub/new.py", pytester.path / "tox.ini"):
        write(watched, "[pytest]\n")
        assert changed(), watched
    path.unlink()
    assert changed()


def test_polling_watcher_ignores_broken_symlinks(pytester: Pytester) -> None:
    symlink_or_skip("missing.py", pytester.path / "broken.py")
    watcher = PollingWatcher(pytester.parseconfig("--capture=no"))
    assert pytester.path / "broken.py" not in watcher._state

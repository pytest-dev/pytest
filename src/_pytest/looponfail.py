"""Implementation of ``--looponfail``: run tests again whenever files change.

The main process only starts pytest as a child process and waits for changes. The
child gets the original command line, so there is no config to transfer, and it
inherits the terminal, so colors and debuggers work as in a normal run.

Which tests failed is left to ``--last-failed``.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterator
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Protocol

from _pytest.config import Config
from _pytest.config import create_terminal_writer
from _pytest.config import ExitCode
from _pytest.config import hookimpl
from _pytest.config import UsageError
from _pytest.config.argparsing import Parser
from _pytest.main import _in_venv
from _pytest.pathlib import fnmatch_ex


POLL_INTERVAL = 0.5


def pytest_addoption(parser: Parser) -> None:
    group = parser.getgroup("general")
    group._addoption(  # private to use reserved lower-case short option
        "-f",
        "--looponfail",
        # The "looponfail" dest makes pytest-xdist<4 issue a deprecation warning.
        dest="loop_on_fail",
        action="store_true",
        help="Run tests in a subprocess, wait for files to change, then run the "
        "failed tests again until all pass, followed by all tests",
    )
    # Marks the child process. This is an option and not an environment variable, so
    # it reaches the workers of pytest-xdist, but not pytest runs started by tests.
    group.addoption("--looponfail-child", action="store_true", help=argparse.SUPPRESS)


def pytest_cmdline_main(config: Config) -> ExitCode | None:
    if not config.option.loop_on_fail or config.option.looponfail_child:
        return None
    if not config.pluginmanager.hasplugin("cacheprovider"):
        raise UsageError("--looponfail requires the cacheprovider plugin")
    return loop(config, get_command(config))


def get_command(config: Config) -> tuple[list[str], list[str]]:
    """Split the command of this process into the part before pytest's arguments, and
    pytest's arguments."""
    args = list(config.invocation_params.args)
    # In a virtual environment on macOS, orig_argv starts with the base interpreter.
    command = [sys.executable, *sys.orig_argv[1:]]
    split = len(command) - len(args)
    if config._parser.prog == "pytest.main()" or command[split:] != args:
        raise UsageError("--looponfail is only supported on the command line")
    return command[:split], args


def loop(config: Config, command: tuple[list[str], list[str]]) -> ExitCode:
    # Give the terminal back, output capturing keeps stdin redirected.
    capman = config.pluginmanager.getplugin("capturemanager")
    if capman is not None:
        capman.stop_global_capturing()

    pytest_command, args = command
    tw = create_terminal_writer(config, sys.stdout)
    # Created before the first run, to notice changes made while tests are running.
    watcher = config.hook.pytest_looponfail_watcher(config=config)
    failing = False
    try:
        while True:
            options = ["--looponfail-child", *(["--last-failed"] if failing else [])]
            status = run([*pytest_command, *options, *args])
            passed = status in (ExitCode.OK, ExitCode.NO_TESTS_COLLECTED)
            if passed and failing:
                failing = False
                continue
            failing = not passed
            tw.sep("#", "waiting for changes", bold=True)
            tw.flush()
            watcher.wait()
    except KeyboardInterrupt:
        tw.line()
        return ExitCode.INTERRUPTED


def run(command: list[str]) -> int:
    with subprocess.Popen(command) as process:
        try:
            return process.wait()
        except KeyboardInterrupt:
            # The terminal interrupts the child as well, let it finish its report.
            process.wait()
            raise


class LoopOnFailWatcher(Protocol):
    def wait(self) -> None:
        """Block until a file has changed."""


class PollingWatcher:
    """Watch Python files and the configuration file by polling."""

    def __init__(self, config: Config) -> None:
        self._root = config.rootpath
        self._inipath = config.inipath
        self._norecurse = config.getini("norecursedirs")
        self._state = self._scan()

    def wait(self) -> None:
        while (state := self._scan()) == self._state:
            time.sleep(POLL_INTERVAL)
        self._state = state

    def _scan(self) -> dict[Path, tuple[int, int]]:
        state = {}
        for path in self._files():
            try:
                stat = path.stat()
            except OSError:
                continue
            state[path] = (stat.st_mtime_ns, stat.st_size)
        return state

    def _files(self) -> Iterator[Path]:
        if self._inipath is not None:
            yield self._inipath
        for dirname, dirnames, filenames in os.walk(self._root):
            directory = Path(dirname)
            dirnames[:] = [
                name for name in dirnames if not self._is_ignored(directory / name)
            ]
            for name in filenames:
                if name.endswith(".py"):
                    yield directory / name

    def _is_ignored(self, path: Path) -> bool:
        return (
            path.name == "__pycache__"
            or any(fnmatch_ex(pattern, path) for pattern in self._norecurse)
            or _in_venv(path)
        )


@hookimpl(trylast=True)
def pytest_looponfail_watcher(config: Config) -> PollingWatcher:
    return PollingWatcher(config)

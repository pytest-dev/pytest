"""Integration tests for ``--help-group`` (#9452).

These check ``--help-group`` against the ways real projects and plugins
add options: conftest files in different places, plugins loaded through
``-p``, entry points, ``PYTEST_PLUGINS`` and ``pytest_plugins``, and plugins
that add options to groups they share with pytest or with other plugins.

The unit and regression tests for the flag live in ``test_help_group.py``.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import re
from types import ModuleType

from _pytest.config import ExitCode
from _pytest.monkeypatch import MonkeyPatch
from _pytest.pytester import Pytester
from _pytest.pytester import RunResult
import pytest


PLUGIN = """
def pytest_addoption(parser):
    group = parser.getgroup("myplugin", "myplugin options")
    group.addoption("--myplugin-opt", help="myplugin option help")
"""

MYPLUGIN_OPTION = ("--myplugin-opt=MYPLUGIN_OPT", "myplugin option help")

NESTED_CONFTEST = """
def pytest_addoption(parser):
    parser.getgroup("nested", "nested options").addoption(
        "--nested-opt", help="nested option help"
    )
"""

MIXED_CONFTEST = """
def pytest_addoption(parser):
    parser.getgroup("myproject", "myproject options").addoption(
        "--env", help="env option help"
    )
    parser.getgroup("general").addoption(
        "--slow", action="store_true", help="slow option help"
    )
    parser.addoption("--db-url", help="db url option help")
"""


## Helpers


def _flat_output(result: RunResult) -> str:
    """The output with all whitespace collapsed.

    argparse puts the help text on the same line as the option when the
    option is short, and on the next line when it's long, so tests compare
    against this instead of exact lines.
    """
    return " ".join(result.stdout.str().split())


def _contains_option(text: str, option: str) -> bool:
    """Whether ``option`` appears as a whole word (``--env`` but not ``--envs``)."""
    return re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", text) is not None


def assert_group_shown(
    result: RunResult, header: str, *options: tuple[str, str]
) -> None:
    """Check the group printed OK, with its header and each (option, help) pair."""
    assert result.ret == ExitCode.OK, result.stderr.str()
    result.stdout.fnmatch_lines([header])
    text = _flat_output(result)
    for option, help_text in options:
        assert f"{option} {help_text}" in text, f"{option!r} not shown in:\n{text}"


def assert_options_hidden(result: RunResult, *options: str) -> None:
    text = _flat_output(result)
    for option in options:
        assert not _contains_option(text, option), f"{option!r} should be hidden"


def assert_unknown_group(result: RunResult, name: str) -> None:
    assert result.ret == ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines([f"*unknown help group {name!r}*"])


def make_nested_conftest(pytester: Pytester, dirname: str = "sub") -> None:
    pytester.mkdir(dirname)
    pytester.makepyfile(**{f"{dirname}/conftest": NESTED_CONFTEST})


## Fixtures


@pytest.fixture
def plugin_module(pytester: Pytester) -> None:
    """Make an importable ``myplugin`` module that adds the "myplugin" group."""
    pytester.makepyfile(myplugin=PLUGIN)
    pytester.syspathinsert()


@pytest.fixture
def entry_point_plugin(monkeypatch: MonkeyPatch, plugin_module: None) -> None:
    """Install ``myplugin`` as a fake ``pytest11`` entry point, with autoload on."""

    class DummyEntryPoint:
        name = "myplugin"
        group = "pytest11"
        value = "myplugin"

        def load(self) -> ModuleType:
            return importlib.import_module("myplugin")

    class DummyDistribution:
        version = "1.0"
        files = ("myplugin.py",)
        metadata = {"name": "pytest-myplugin"}
        entry_points = (DummyEntryPoint(),)

    monkeypatch.setattr(
        importlib.metadata, "distributions", lambda: (DummyDistribution(),)
    )
    # The test suite may run with autoloading turned off.
    monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", raising=False)


## Options defined in conftest.py


@pytest.mark.parametrize(
    ("group", "header", "shown", "hidden"),
    [
        pytest.param(
            "myproject",
            "myproject options:",
            [("--env=ENV", "env option help")],
            ["--slow", "--db-url", "-k"],
            id="own-group",
        ),
        pytest.param(
            "general",
            "general:",
            [("-k EXPRESSION", "Only run tests"), ("--slow", "slow option help")],
            ["--env", "--db-url"],
            id="builtin-group",
        ),
        pytest.param(
            "_anonymous",
            "Custom options:",
            [("--db-url=DB_URL", "db url option help")],
            ["--env", "--slow", "-k"],
            id="anonymous-group",
        ),
    ],
)
def test_conftest_options_split_across_groups(
    pytester: Pytester,
    group: str,
    header: str,
    shown: list[tuple[str, str]],
    hidden: list[str],
) -> None:
    """A conftest can put options in its own group, a builtin group, or no group.

    Each one should show up under its own group and nowhere else.
    """
    pytester.makeconftest(MIXED_CONFTEST)
    result = pytester.runpytest(f"--help-group={group}")
    assert_group_shown(result, header, *shown)
    assert_options_hidden(result, *hidden)


def test_nested_conftest_group_found_with_path(pytester: Pytester) -> None:
    make_nested_conftest(pytester)
    result = pytester.runpytest("--help-group=nested", "sub")
    assert_group_shown(
        result, "nested options:", ("--nested-opt=NESTED_OPT", "nested option help")
    )


def test_nested_conftest_group_unknown_without_path(pytester: Pytester) -> None:
    """Like ``--help``, a conftest in a subdirectory is only loaded for its path."""
    make_nested_conftest(pytester)
    result = pytester.runpytest("--help-group=nested")
    assert_unknown_group(result, "nested")


def test_conftest_in_testpaths_group_found(pytester: Pytester) -> None:
    pytester.makeini("[pytest]\ntestpaths = sub\n")
    make_nested_conftest(pytester)
    result = pytester.runpytest("--help-group=nested")
    assert_group_shown(
        result, "nested options:", ("--nested-opt=NESTED_OPT", "nested option help")
    )


def test_pytest_plugins_in_conftest(pytester: Pytester, plugin_module: None) -> None:
    pytester.makeconftest('pytest_plugins = ["myplugin"]')
    result = pytester.runpytest("--help-group=myplugin")
    assert_group_shown(result, "myplugin options:", MYPLUGIN_OPTION)


def test_broken_conftest_does_not_block_help_group(pytester: Pytester) -> None:
    """A conftest that fails to import shouldn't stop builtin groups from showing."""
    pytester.makeconftest("raise ImportError('boom')")
    result = pytester.runpytest("--help-group=general")
    assert_group_shown(result, "general:", ("-k EXPRESSION", "Only run tests"))


## Options defined by external plugins


def test_plugin_loaded_with_p(pytester: Pytester, plugin_module: None) -> None:
    result = pytester.runpytest("-p", "myplugin", "--help-group=myplugin")
    assert_group_shown(result, "myplugin options:", MYPLUGIN_OPTION)
    assert_options_hidden(result, "-k")


def test_plugin_group_unknown_when_not_loaded(
    pytester: Pytester, plugin_module: None
) -> None:
    """The module exists, but nothing loads it, so its group doesn't exist either."""
    result = pytester.runpytest("--help-group=myplugin")
    assert_unknown_group(result, "myplugin")


def test_plugin_from_pytest_plugins_env(
    pytester: Pytester, monkeypatch: MonkeyPatch, plugin_module: None
) -> None:
    monkeypatch.setenv("PYTEST_PLUGINS", "myplugin")
    result = pytester.runpytest("--help-group=myplugin")
    assert_group_shown(result, "myplugin options:", MYPLUGIN_OPTION)


def test_plugin_from_entry_point(pytester: Pytester, entry_point_plugin: None) -> None:
    result = pytester.runpytest("--help-group=myplugin")
    assert_group_shown(result, "myplugin options:", MYPLUGIN_OPTION)


@pytest.mark.parametrize("method", ["env_var", "flag"])
def test_entry_point_plugin_group_unknown_when_autoload_disabled(
    pytester: Pytester, monkeypatch: MonkeyPatch, entry_point_plugin: None, method: str
) -> None:
    args = ["--help-group=myplugin"]
    if method == "env_var":
        monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    else:
        args.append("--disable-plugin-autoload")
    result = pytester.runpytest(*args)
    assert_unknown_group(result, "myplugin")


def test_entry_point_plugin_group_unknown_when_blocked(
    pytester: Pytester, entry_point_plugin: None
) -> None:
    result = pytester.runpytest("-p", "no:myplugin", "--help-group=myplugin")
    assert_unknown_group(result, "myplugin")


def test_plugin_adds_to_builtin_group(pytester: Pytester) -> None:
    """Plugin options in a builtin group show up next to pytest's own.

    This also checks a group name with a space in it.
    """
    pytester.makepyfile(
        reportplugin="""
        def pytest_addoption(parser):
            parser.getgroup("terminal reporting").addoption(
                "--fancy-report", action="store_true", help="fancy report help"
            )
        """
    )
    pytester.syspathinsert()
    result = pytester.runpytest("-p", "reportplugin", "--help-group=terminal reporting")
    assert_group_shown(
        result,
        "Reporting:",
        ("--durations=N", "Show N slowest"),
        ("--fancy-report", "fancy report help"),
    )
    assert_options_hidden(result, "-k")


def test_plugin_and_conftest_share_group(pytester: Pytester) -> None:
    """Every source that adds to a group is shown, not just the first one."""
    pytester.makepyfile(
        sharedplugin="""
        def pytest_addoption(parser):
            parser.getgroup("shared", "shared options").addoption(
                "--from-plugin", help="plugin option help"
            )
        """
    )
    pytester.syspathinsert()
    pytester.makeconftest(
        """
        def pytest_addoption(parser):
            parser.getgroup("shared").addoption(
                "--from-conftest", help="conftest option help"
            )
        """
    )
    result = pytester.runpytest("-p", "sharedplugin", "--help-group=shared")
    assert_group_shown(
        result,
        "shared options:",
        ("--from-plugin=FROM_PLUGIN", "plugin option help"),
        ("--from-conftest=FROM_CONFTEST", "conftest option help"),
    )


## End to End


def test_help_group_in_subprocess(pytester: Pytester, plugin_module: None) -> None:
    """Run a real ``pytest`` process with a conftest and a ``-p`` plugin."""
    pytester.makeconftest(MIXED_CONFTEST)

    result = pytester.runpytest_subprocess("-p", "myplugin", "--help-group=myplugin")
    assert_group_shown(result, "myplugin options:", MYPLUGIN_OPTION)
    assert_options_hidden(result, "--env")

    result = pytester.runpytest_subprocess("-p", "myplugin", "--help-group=myproject")
    assert_group_shown(result, "myproject options:", ("--env=ENV", "env option help"))
    assert_options_hidden(result, "--myplugin-opt")

    result = pytester.runpytest_subprocess("--help-group=nope")
    assert_unknown_group(result, "nope")

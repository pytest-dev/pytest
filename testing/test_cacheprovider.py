from __future__ import annotations

from collections.abc import Generator
from collections.abc import Sequence
from enum import auto
from enum import Enum
import errno
import os
from pathlib import Path
import shutil
import sys
from typing import Any
from unittest.mock import mock_open

from _pytest.compat import assert_never
from _pytest.config import ExitCode
from _pytest.monkeypatch import MonkeyPatch
from _pytest.pytester import Pytester
from _pytest.tmpdir import TempPathFactory
import pytest


pytest_plugins = ("pytester",)


class TestNewAPI:
    def test_config_cache_mkdir(self, pytester: Pytester) -> None:
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        assert config.cache is not None
        with pytest.raises(ValueError):
            config.cache.mkdir("key/name")

        p = config.cache.mkdir("name")
        assert p.is_dir()

    def test_config_cache_mkdir_escape(self, pytester: Pytester) -> None:
        """`..` is a single path part, so it passes the separator check."""
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        assert config.cache is not None
        with pytest.raises(ValueError):
            config.cache.mkdir("..")

    @pytest.mark.parametrize(
        "key",
        [
            "../escaped",
            "plugin/../../escaped",
            "/absolute/escaped",
            "//absolute/escaped",
        ],
    )
    def test_cache_key_escape(self, pytester: Pytester, key: str) -> None:
        """Keys must not resolve outside the cache's values directory."""
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        assert config.cache is not None
        with pytest.raises(ValueError):
            config.cache.set(key, 1)
        with pytest.raises(ValueError):
            config.cache.get(key, None)

    def test_cache_key_normalized(self, pytester: Pytester) -> None:
        """A `..` that cancels out within the values directory is fine."""
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        assert config.cache is not None
        config.cache.set("plugin/sub/../value", 42)
        assert config.cache.get("plugin/value", None) == 42

    def test_cache_dir_permissions(self, pytester: Pytester) -> None:
        """The .pytest_cache directory should have world-readable permissions
        (depending on umask).

        Regression test for #12308.
        """
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        assert config.cache is not None
        p = config.cache.mkdir("name")
        assert p.is_dir()
        # Instead of messing with umask, make sure .pytest_cache has the same
        # permissions as the default that `mkdir` gives `p`.
        assert (p.parent.stat().st_mode & 0o777) == (p.stat().st_mode & 0o777)

    def test_config_cache_dataerror(self, pytester: Pytester) -> None:
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        assert config.cache is not None
        cache = config.cache
        with pytest.raises(TypeError):
            cache.set("key/name", cache)
        config.cache.set("key/name", 0)
        config.cache._getvaluepath("key/name").write_bytes(b"123invalid")
        val = config.cache.get("key/name", -2)
        assert val == -2

    @pytest.mark.filterwarnings("ignore:could not create cache path")
    def test_cache_writefail_cachefile_silent(self, pytester: Pytester) -> None:
        pytester.makeini("[pytest]")
        pytester.path.joinpath(".pytest_cache").write_text(
            "gone wrong", encoding="utf-8"
        )
        config = pytester.parseconfigure()
        cache = config.cache
        assert cache is not None
        cache.set("test/broken", [])

    @pytest.mark.parametrize("failure", ["open", "write", "close"])
    def test_cache_writefail_warns(
        self, pytester: Pytester, monkeypatch: MonkeyPatch, failure: str
    ) -> None:
        config = pytester.parseconfigure()
        cache = config.cache
        assert cache is not None
        cache.set("test/broken", [])
        mocked_open = mock_open()
        failing_operation = {
            "open": mocked_open,
            "write": mocked_open.return_value.write,
            "close": mocked_open.return_value.__exit__,
        }[failure]
        failing_operation.side_effect = OSError(errno.ENOSPC, "No space left on device")

        with monkeypatch.context() as m:
            m.setattr(Path, "open", mocked_open)
            with pytest.warns(
                pytest.PytestCacheWarning,
                match="cache could not write path .*: .*No space left on device",
            ):
                cache.set("test/broken", [])

    @pytest.fixture
    def unwritable_cache_dir(self, pytester: Pytester) -> Generator[Path]:
        cache_dir = pytester.path.joinpath(".pytest_cache")
        cache_dir.mkdir()
        mode = cache_dir.stat().st_mode
        cache_dir.chmod(0)
        if os.access(cache_dir, os.W_OK):
            pytest.skip("Failed to make cache dir unwritable")

        yield cache_dir
        cache_dir.chmod(mode)

    @pytest.mark.filterwarnings(
        "ignore:could not create cache path:pytest.PytestWarning"
    )
    def test_cache_writefail_permissions(
        self, unwritable_cache_dir: Path, pytester: Pytester
    ) -> None:
        pytester.makeini("[pytest]")
        config = pytester.parseconfigure()
        cache = config.cache
        assert cache is not None
        cache.set("test/broken", [])

    @pytest.mark.filterwarnings("default")
    def test_cache_failure_warns(
        self,
        pytester: Pytester,
        monkeypatch: MonkeyPatch,
        unwritable_cache_dir: Path,
    ) -> None:
        monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")

        pytester.makepyfile("def test_error(): raise Exception")
        result = pytester.runpytest()
        assert result.ret == 1
        # warnings from nodeids and lastfailed
        result.stdout.fnmatch_lines(
            [
                # Validate location/stacklevel of warning from cacheprovider.
                "*= warnings summary =*",
                "*/cacheprovider.py:*",
                "  */cacheprovider.py:*: PytestCacheWarning: could not create cache path "
                f"{unwritable_cache_dir}/v/cache/nodeids: *",
                '    config.cache.set("cache/nodeids", sorted(str(n) for n in self.cached_nodeids))',
                "*1 failed, 2 warnings in*",
            ]
        )

    def test_config_cache(self, pytester: Pytester) -> None:
        pytester.makeconftest(
            """
            def pytest_configure(config):
                # see that we get cache information early on
                assert hasattr(config, "cache")
        """
        )
        pytester.makepyfile(
            """
            def test_session(pytestconfig):
                assert hasattr(pytestconfig, "cache")
        """
        )
        result = pytester.runpytest()
        assert result.ret == 0
        result.stdout.fnmatch_lines(["*1 passed*"])

    def test_cachefuncarg(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest
            def test_cachefuncarg(cache):
                val = cache.get("some/thing", None)
                assert val is None
                cache.set("some/thing", [1])
                with pytest.raises(TypeError):
                    cache.get("some/thing")
                val = cache.get("some/thing", [])
                assert val == [1]
        """
        )
        result = pytester.runpytest()
        assert result.ret == 0
        result.stdout.fnmatch_lines(["*1 passed*"])

    def test_custom_rel_cache_dir(self, pytester: Pytester) -> None:
        rel_cache_dir = os.path.join("custom_cache_dir", "subdir")
        pytester.makeini(
            f"""
            [pytest]
            cache_dir = {rel_cache_dir}
        """
        )
        pytester.makepyfile(test_errored="def test_error():\n    assert False")
        pytester.runpytest()
        assert pytester.path.joinpath(rel_cache_dir).is_dir()

    def test_custom_abs_cache_dir(
        self, pytester: Pytester, tmp_path_factory: TempPathFactory
    ) -> None:
        tmp = tmp_path_factory.mktemp("tmp")
        abs_cache_dir = tmp / "custom_cache_dir"
        pytester.makeini(
            f"""
            [pytest]
            cache_dir = {abs_cache_dir}
        """
        )
        pytester.makepyfile(test_errored="def test_error():\n    assert False")
        pytester.runpytest()
        assert abs_cache_dir.is_dir()

    def test_custom_cache_dir_with_env_var(
        self, pytester: Pytester, monkeypatch: MonkeyPatch
    ) -> None:
        monkeypatch.setenv("env_var", "custom_cache_dir")
        pytester.makeini(
            """
            [pytest]
            cache_dir = {cache_dir}
        """.format(cache_dir="$env_var")
        )
        pytester.makepyfile(test_errored="def test_error():\n    assert False")
        pytester.runpytest()
        assert pytester.path.joinpath("custom_cache_dir").is_dir()


@pytest.mark.parametrize("env", ((), ("TOX_ENV_DIR", "mydir/tox-env")))
def test_cache_reportheader(
    env: Sequence[str], pytester: Pytester, monkeypatch: MonkeyPatch
) -> None:
    pytester.makepyfile("""def test_foo(): pass""")
    if env:
        monkeypatch.setenv(*env)
        expected = os.path.join(env[1], ".pytest_cache")
    else:
        monkeypatch.delenv("TOX_ENV_DIR", raising=False)
        expected = ".pytest_cache"
    result = pytester.runpytest("-v")
    result.stdout.fnmatch_lines([f"cachedir: {expected}"])


def test_cache_reportheader_external_abspath(
    pytester: Pytester, tmp_path_factory: TempPathFactory
) -> None:
    external_cache = tmp_path_factory.mktemp(
        "test_cache_reportheader_external_abspath_abs"
    )

    pytester.makepyfile("def test_hello(): pass")
    pytester.makeini(
        f"""
    [pytest]
    cache_dir = {external_cache}
    """
    )
    result = pytester.runpytest("-v")
    result.stdout.fnmatch_lines([f"cachedir: {external_cache}"])


FAILING_AND_PASSING = """
def test_fail(): assert False
def test_pass(): pass
"""


def test_cache_dir_with_dotdot(pytester: Pytester) -> None:
    """A cache_dir with ``..`` crashed every key access with an INTERNALERROR (#15295)."""
    rootdir = pytester.mkdir("sub")
    rootdir.joinpath("pytest.ini").write_text(
        "[pytest]\ncache_dir = ../.pytest_cache\n", encoding="utf-8"
    )
    rootdir.joinpath("test_it.py").write_text(FAILING_AND_PASSING, encoding="utf-8")
    pytester.runpytest(rootdir).assert_outcomes(passed=1, failed=1)

    result = pytester.runpytest(rootdir, "--lf")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["run-last-failure: rerun previous 1 failure"])
    assert pytester.path.joinpath(".pytest_cache", "v", "cache", "lastfailed").is_file()


def test_cache_dir_dotdot_through_symlinked_rootdir(
    pytester: Pytester, tmp_path_factory: TempPathFactory
) -> None:
    """``..`` is resolved the way the OS does.

    POSIX follows the symlink first, so ``link/..`` is the target's parent.
    Windows collapses ``..`` lexically first, so it is the link's own parent.
    """
    from _pytest.pathlib import symlink_or_skip

    elsewhere = tmp_path_factory.mktemp("elsewhere")
    real_rootdir = elsewhere / "sub"
    real_rootdir.mkdir()
    real_rootdir.joinpath("pytest.ini").write_text(
        "[pytest]\ncache_dir = ../cache\n", encoding="utf-8"
    )
    real_rootdir.joinpath("test_it.py").write_text(
        FAILING_AND_PASSING, encoding="utf-8"
    )
    link = pytester.path / "link"
    symlink_or_skip(real_rootdir, link)

    pytester.runpytest(link).assert_outcomes(passed=1, failed=1)
    expected, other = elsewhere, pytester.path
    if sys.platform == "win32":
        expected, other = other, expected
    assert expected.joinpath("cache", "v", "cache", "lastfailed").is_file()
    assert not other.joinpath("cache").exists()


def test_tox_env_dir_with_dotdot(pytester: Pytester, monkeypatch: MonkeyPatch) -> None:
    """``toxworkdir = ../.tox`` crashed every run that configured no cache_dir (#15295)."""
    rootdir = pytester.mkdir("sub")
    rootdir.joinpath("pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    rootdir.joinpath("test_it.py").write_text(FAILING_AND_PASSING, encoding="utf-8")
    monkeypatch.setenv("TOX_ENV_DIR", str(rootdir / ".." / ".tox" / "py"))
    pytester.runpytest(rootdir).assert_outcomes(passed=1, failed=1)

    result = pytester.runpytest(rootdir, "--lf", "-v")
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["run-last-failure: rerun previous 1 failure"])
    tox_cache = pytester.path.joinpath(".tox", "py", ".pytest_cache")
    assert tox_cache.joinpath("v", "cache", "lastfailed").is_file()
    assert not rootdir.joinpath(".pytest_cache").exists()


def test_cache_clear_skips_untagged_dir(pytester: Pytester) -> None:
    """``--cache-clear`` leaves a directory without ``CACHEDIR.TAG`` alone and warns.

    It used to delete ``v/`` and ``d/`` from any directory cache_dir named.
    """
    rootdir = pytester.mkdir("sub")
    rootdir.joinpath("pytest.ini").write_text(
        "[pytest]\ncache_dir = ..\n", encoding="utf-8"
    )
    rootdir.joinpath("test_it.py").write_text("def test_pass(): pass", encoding="utf-8")
    user_files = [pytester.path.joinpath(d, "important.txt") for d in ("v", "d")]
    for user_file in user_files:
        user_file.parent.mkdir()
        user_file.write_text("keep me", encoding="utf-8")

    result = pytester.runpytest(rootdir, "--cache-clear")
    result.assert_outcomes(passed=1, warnings=1)
    result.stdout.fnmatch_lines(
        [
            "*PytestCacheWarning: --cache-clear: not clearing *, as it has no "
            "CACHEDIR.TAG and may not be a pytest cache directory"
        ]
    )
    for user_file in user_files:
        assert user_file.read_text(encoding="utf-8") == "keep me"


def test_cache_clear_clears_pytest_created_dir(pytester: Pytester) -> None:
    pytester.makepyfile("def test_pass(): pass")
    pytester.runpytest()
    nodeids = pytester.path.joinpath(".pytest_cache", "v", "cache", "nodeids")
    assert nodeids.is_file()
    cache_subdir = pytester.path.joinpath(".pytest_cache", "d", "x")
    cache_subdir.mkdir(parents=True)
    pytester.makeconftest(
        """
        def pytest_configure(config):
            assert config.cache.get("cache/nodeids", None) is None
        """
    )
    pytester.runpytest("--cache-clear").assert_outcomes(passed=1)
    assert not cache_subdir.parent.exists()


def test_cache_clear_clears_precreated_empty_dir(pytester: Pytester) -> None:
    """A cache dir the user created empty, e.g. a container volume, is still clearable."""
    pytester.makepyfile("def test_pass(): pass")
    cachedir = pytester.mkdir(".pytest_cache")
    pytester.runpytest().assert_outcomes(passed=1)
    stale = cachedir.joinpath("v", "stale")
    stale.write_text("{}", encoding="utf-8")

    pytester.runpytest("--cache-clear").assert_outcomes(passed=1, warnings=0)
    assert not stale.exists()


def test_cache_reportheader_symlinked_rootdir(
    pytester: Pytester, tmp_path_factory: TempPathFactory
) -> None:
    from _pytest.pathlib import symlink_or_skip

    real = tmp_path_factory.mktemp("real")
    real.joinpath("pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    real.joinpath("test_it.py").write_text("def test_pass(): pass", encoding="utf-8")
    link = pytester.path / "link"
    symlink_or_skip(real, link)
    result = pytester.runpytest(link, "-v")
    result.stdout.fnmatch_lines(["cachedir: .pytest_cache"])


def test_cache_show(pytester: Pytester) -> None:
    result = pytester.runpytest("--cache-show")
    assert result.ret == 0
    result.stdout.fnmatch_lines(["*cache is empty*"])
    pytester.makeconftest(
        """
        def pytest_configure(config):
            config.cache.set("my/name", [1,2,3])
            config.cache.set("my/hello", "world")
            config.cache.set("other/some", {1:2})
            dp = config.cache.mkdir("mydb")
            dp.joinpath("hello").touch()
            dp.joinpath("world").touch()
    """
    )
    result = pytester.runpytest()
    assert result.ret == 5  # no tests executed

    result = pytester.runpytest("--cache-show")
    result.stdout.fnmatch_lines(
        [
            "*cachedir:*",
            "*- cache values for '[*]' -*",
            "cache/nodeids contains:",
            "my/name contains:",
            "  [1, 2, 3]",
            "other/some contains:",
            "  {*'1': 2}",
            "*- cache directories for '[*]' -*",
            "*mydb/hello*length 0*",
            "*mydb/world*length 0*",
        ]
    )
    assert result.ret == 0

    result = pytester.runpytest("--cache-show", "*/hello")
    result.stdout.fnmatch_lines(
        [
            "*cachedir:*",
            "*- cache values for '[*]/hello' -*",
            "my/hello contains:",
            "  *'world'",
            "*- cache directories for '[*]/hello' -*",
            "d/mydb/hello*length 0*",
        ]
    )
    stdout = result.stdout.str()
    assert "other/some" not in stdout
    assert "d/mydb/world" not in stdout
    assert result.ret == 0


def test_cache_show_escaping_glob(pytester: Pytester) -> None:
    """A glob with `..` must not reach outside the cache directory."""
    pytester.makeconftest(
        """
        def pytest_configure(config):
            config.cache.set("my/name", [1, 2, 3])
            config.cache.mkdir("mydb").joinpath("hello").touch()
    """
    )
    assert pytester.runpytest().ret == 5  # no tests executed
    pytester.path.joinpath("secret.json").write_text(
        '{"token": "s3cr3t"}', encoding="utf-8"
    )

    result = pytester.runpytest("--cache-show", "../../../secret.json")
    assert result.ret == 0
    stdout = result.stdout.str()
    # the glob itself is echoed in the section headers, the contents are not.
    assert "s3cr3t" not in stdout
    assert "contains" not in stdout
    assert "is a file of length" not in stdout


class TestLastFailed:
    def test_lastfailed_usecase(
        self, pytester: Pytester, monkeypatch: MonkeyPatch
    ) -> None:
        monkeypatch.setattr("sys.dont_write_bytecode", True)
        p = pytester.makepyfile(
            """
            def test_1(): assert 0
            def test_2(): assert 0
            def test_3(): assert 1
            """
        )
        result = pytester.runpytest(str(p))
        result.stdout.fnmatch_lines(["*2 failed*"])
        p = pytester.makepyfile(
            """
            def test_1(): assert 1
            def test_2(): assert 1
            def test_3(): assert 0
            """
        )
        result = pytester.runpytest(str(p), "--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 3 items / 1 deselected / 2 selected",
                "run-last-failure: rerun previous 2 failures",
                "*= 2 passed, 1 deselected in *",
            ]
        )
        result = pytester.runpytest(str(p), "--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 3 items",
                "run-last-failure: no previously failed tests, not deselecting items.",
                "*1 failed*2 passed*",
            ]
        )
        pytester.path.joinpath(".pytest_cache", ".git").mkdir(parents=True)
        result = pytester.runpytest(str(p), "--lf", "--cache-clear")
        result.stdout.fnmatch_lines(["*1 failed*2 passed*"])
        assert pytester.path.joinpath(".pytest_cache", "README.md").is_file()
        assert pytester.path.joinpath(".pytest_cache", ".git").is_dir()

        # Run this again to make sure clear-cache is robust
        if os.path.isdir(".pytest_cache"):
            shutil.rmtree(".pytest_cache")
        result = pytester.runpytest("--lf", "--cache-clear")
        result.stdout.fnmatch_lines(["*1 failed*2 passed*"])

    def test_failedfirst_order(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            test_a="def test_always_passes(): pass",
            test_b="def test_always_fails(): assert 0",
        )
        result = pytester.runpytest()
        # Test order will be collection order; alphabetical
        result.stdout.fnmatch_lines(["test_a.py*", "test_b.py*"])
        result = pytester.runpytest("--ff")
        # Test order will be failing tests first
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: rerun previous 1 failure first",
                "test_b.py*",
                "test_a.py*",
            ]
        )

    def test_lastfailed_failedfirst_order(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            test_a="def test_always_passes(): assert 1",
            test_b="def test_always_fails(): assert 0",
        )
        result = pytester.runpytest()
        # Test order will be collection order; alphabetical
        result.stdout.fnmatch_lines(["test_a.py*", "test_b.py*"])
        result = pytester.runpytest("--lf", "--ff")
        # Test order will be failing tests first
        result.stdout.fnmatch_lines(["test_b.py*"])
        result.stdout.no_fnmatch_line("*test_a.py*")

    def test_lastfailed_difference_invocations(
        self, pytester: Pytester, monkeypatch: MonkeyPatch
    ) -> None:
        monkeypatch.setattr("sys.dont_write_bytecode", True)
        pytester.makepyfile(
            test_a="""
                def test_a1(): assert 0
                def test_a2(): assert 1
            """,
            test_b="def test_b1(): assert 0",
        )
        p = pytester.path.joinpath("test_a.py")
        p2 = pytester.path.joinpath("test_b.py")

        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["*2 failed*"])
        result = pytester.runpytest("--lf", p2)
        result.stdout.fnmatch_lines(["*1 failed*"])

        pytester.makepyfile(test_b="def test_b1(): assert 1")
        result = pytester.runpytest("--lf", p2)
        result.stdout.fnmatch_lines(["*1 passed*"])
        result = pytester.runpytest("--lf", p)
        result.stdout.fnmatch_lines(
            [
                "collected 2 items / 1 deselected / 1 selected",
                "run-last-failure: rerun previous 1 failure",
                "*= 1 failed, 1 deselected in *",
            ]
        )

    def test_lastfailed_usecase_splice(
        self, pytester: Pytester, monkeypatch: MonkeyPatch
    ) -> None:
        monkeypatch.setattr("sys.dont_write_bytecode", True)
        pytester.makepyfile(
            "def test_1(): assert 0", test_something="def test_2(): assert 0"
        )
        p2 = pytester.path.joinpath("test_something.py")
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["*2 failed*"])
        result = pytester.runpytest("--lf", p2)
        result.stdout.fnmatch_lines(["*1 failed*"])
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(["*2 failed*"])

    def test_lastfailed_xpass(self, pytester: Pytester) -> None:
        pytester.inline_runsource(
            """
            import pytest
            @pytest.mark.xfail
            def test_hello():
                assert 1
        """
        )
        config = pytester.parseconfigure()
        assert config.cache is not None
        lastfailed = config.cache.get("cache/lastfailed", -1)
        assert lastfailed == -1

    def test_non_serializable_parametrize(self, pytester: Pytester) -> None:
        """Test that failed parametrized tests with unmarshable parameters
        don't break pytest-cache.
        """
        pytester.makepyfile(
            r"""
            import pytest

            @pytest.mark.parametrize('val', [
                b'\xac\x10\x02G',
            ])
            def test_fail(val):
                assert False
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["*1 failed in*"])

    @pytest.mark.parametrize("parent", ("directory", "package"))
    def test_terminal_report_lastfailed(self, pytester: Pytester, parent: str) -> None:
        if parent == "package":
            pytester.makepyfile(
                __init__="",
            )

        test_a = pytester.makepyfile(
            test_a="""
            def test_a1(): pass
            def test_a2(): pass
        """
        )
        test_b = pytester.makepyfile(
            test_b="""
            def test_b1(): assert 0
            def test_b2(): assert 0
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 4 items", "*2 failed, 2 passed in*"])

        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: rerun previous 2 failures (skipped 1 file)",
                "*2 failed in*",
            ]
        )

        result = pytester.runpytest(test_a, "--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: 2 known failures not in selected tests",
                "*2 passed in*",
            ]
        )

        result = pytester.runpytest(test_b, "--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: rerun previous 2 failures",
                "*2 failed in*",
            ]
        )

        result = pytester.runpytest("test_b.py::test_b1", "--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: rerun previous 1 failure",
                "*1 failed in*",
            ]
        )

    def test_terminal_report_failedfirst(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            test_a="""
            def test_a1(): assert 0
            def test_a2(): pass
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 2 items", "*1 failed, 1 passed in*"])

        result = pytester.runpytest("--ff")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: rerun previous 1 failure first",
                "*1 failed, 1 passed in*",
            ]
        )

    def test_lastfailed_collectfailure(
        self, pytester: Pytester, monkeypatch: MonkeyPatch
    ) -> None:
        pytester.makepyfile(
            test_maybe="""
            import os
            env = os.environ
            if '1' == env['FAILIMPORT']:
                raise ImportError('fail')
            def test_hello():
                assert '0' == env['FAILTEST']
        """
        )

        def rlf(fail_import: int, fail_run: int) -> Any:
            monkeypatch.setenv("FAILIMPORT", str(fail_import))
            monkeypatch.setenv("FAILTEST", str(fail_run))

            pytester.runpytest("-q")
            config = pytester.parseconfigure()
            assert config.cache is not None
            lastfailed = config.cache.get("cache/lastfailed", -1)
            return lastfailed

        lastfailed = rlf(fail_import=0, fail_run=0)
        assert lastfailed == -1

        lastfailed = rlf(fail_import=1, fail_run=0)
        assert list(lastfailed) == ["test_maybe.py"]

        lastfailed = rlf(fail_import=0, fail_run=1)
        assert list(lastfailed) == ["test_maybe.py::test_hello"]

    def test_lastfailed_failure_subset(
        self, pytester: Pytester, monkeypatch: MonkeyPatch
    ) -> None:
        pytester.makepyfile(
            test_maybe="""
            import os
            env = os.environ
            if '1' == env['FAILIMPORT']:
                raise ImportError('fail')
            def test_hello():
                assert '0' == env['FAILTEST']
        """
        )

        pytester.makepyfile(
            test_maybe2="""
            import os
            env = os.environ
            if '1' == env['FAILIMPORT']:
                raise ImportError('fail')

            def test_hello():
                assert '0' == env['FAILTEST']

            def test_pass():
                pass
        """
        )

        def rlf(
            fail_import: int, fail_run: int, args: Sequence[str] = ()
        ) -> tuple[Any, Any]:
            monkeypatch.setenv("FAILIMPORT", str(fail_import))
            monkeypatch.setenv("FAILTEST", str(fail_run))

            result = pytester.runpytest("-q", "--lf", *args)
            config = pytester.parseconfigure()
            assert config.cache is not None
            lastfailed = config.cache.get("cache/lastfailed", -1)
            return result, lastfailed

        result, lastfailed = rlf(fail_import=0, fail_run=0)
        assert lastfailed == -1
        result.stdout.fnmatch_lines(["*3 passed*"])

        result, lastfailed = rlf(fail_import=1, fail_run=0)
        assert sorted(lastfailed) == ["test_maybe.py", "test_maybe2.py"]

        result, lastfailed = rlf(fail_import=0, fail_run=0, args=("test_maybe2.py",))
        assert list(lastfailed) == ["test_maybe.py"]

        # edge case of test selection - even if we remember failures
        # from other tests we still need to run all tests if no test
        # matches the failures
        result, lastfailed = rlf(fail_import=0, fail_run=0, args=("test_maybe2.py",))
        assert list(lastfailed) == ["test_maybe.py"]
        result.stdout.fnmatch_lines(["*2 passed*"])

    def test_lastfailed_creates_cache_when_needed(self, pytester: Pytester) -> None:
        # Issue #1342
        pytester.makepyfile(test_empty="")
        pytester.runpytest("-q", "--lf")
        assert not os.path.exists(".pytest_cache/v/cache/lastfailed")

        pytester.makepyfile(test_successful="def test_success():\n    assert True")
        pytester.runpytest("-q", "--lf")
        assert not os.path.exists(".pytest_cache/v/cache/lastfailed")

        pytester.makepyfile(test_errored="def test_error():\n    assert False")
        pytester.runpytest("-q", "--lf")
        assert os.path.exists(".pytest_cache/v/cache/lastfailed")

    def test_xfail_not_considered_failure(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest
            @pytest.mark.xfail
            def test(): assert 0
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["*1 xfailed*"])
        assert self.get_cached_last_failed(pytester) == []

    def test_xfail_strict_considered_failure(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest
            @pytest.mark.xfail(strict=True)
            def test(): pass
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["*1 failed*"])
        assert self.get_cached_last_failed(pytester) == [
            "test_xfail_strict_considered_failure.py::test"
        ]

    @pytest.mark.parametrize("mark", ["mark.xfail", "mark.skip"])
    def test_failed_changed_to_xfail_or_skip(
        self, pytester: Pytester, mark: str
    ) -> None:
        pytester.makepyfile(
            """
            import pytest
            def test(): assert 0
        """
        )
        result = pytester.runpytest()
        assert self.get_cached_last_failed(pytester) == [
            "test_failed_changed_to_xfail_or_skip.py::test"
        ]
        assert result.ret == 1

        pytester.makepyfile(
            f"""
            import pytest
            @pytest.{mark}
            def test(): assert 0
        """
        )
        result = pytester.runpytest()
        assert result.ret == 0
        assert self.get_cached_last_failed(pytester) == []
        assert result.ret == 0

    @pytest.mark.parametrize("quiet", [True, False])
    @pytest.mark.parametrize("opt", ["--ff", "--lf"])
    def test_lf_and_ff_prints_no_needless_message(
        self, quiet: bool, opt: str, pytester: Pytester
    ) -> None:
        # Issue 3853
        pytester.makepyfile("def test(): assert 0")
        args = [opt]
        if quiet:
            args.append("-q")
        result = pytester.runpytest(*args)
        result.stdout.no_fnmatch_line("*run all*")

        result = pytester.runpytest(*args)
        if quiet:
            result.stdout.no_fnmatch_line("*run all*")
        else:
            assert "rerun previous" in result.stdout.str()

    def get_cached_last_failed(self, pytester: Pytester) -> list[str]:
        config = pytester.parseconfigure()
        assert config.cache is not None
        return sorted(config.cache.get("cache/lastfailed", {}))

    def test_cache_cumulative(self, pytester: Pytester) -> None:
        """Test workflow where user fixes errors gradually file by file using --lf."""
        # 1. initial run
        test_bar = pytester.makepyfile(
            test_bar="""
            def test_bar_1(): pass
            def test_bar_2(): assert 0
        """
        )
        test_foo = pytester.makepyfile(
            test_foo="""
            def test_foo_3(): pass
            def test_foo_4(): assert 0
        """
        )
        pytester.runpytest()
        assert self.get_cached_last_failed(pytester) == [
            "test_bar.py::test_bar_2",
            "test_foo.py::test_foo_4",
        ]

        # 2. fix test_bar_2, run only test_bar.py
        pytester.makepyfile(
            test_bar="""
            def test_bar_1(): pass
            def test_bar_2(): pass
        """
        )
        result = pytester.runpytest(test_bar)
        result.stdout.fnmatch_lines(["*2 passed*"])
        # ensure cache does not forget that test_foo_4 failed once before
        assert self.get_cached_last_failed(pytester) == ["test_foo.py::test_foo_4"]

        result = pytester.runpytest("--last-failed")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: rerun previous 1 failure (skipped 1 file)",
                "*= 1 failed in *",
            ]
        )
        assert self.get_cached_last_failed(pytester) == ["test_foo.py::test_foo_4"]

        # 3. fix test_foo_4, run only test_foo.py
        test_foo = pytester.makepyfile(
            test_foo="""
            def test_foo_3(): pass
            def test_foo_4(): pass
        """
        )
        result = pytester.runpytest(test_foo, "--last-failed")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items / 1 deselected / 1 selected",
                "run-last-failure: rerun previous 1 failure",
                "*= 1 passed, 1 deselected in *",
            ]
        )
        assert self.get_cached_last_failed(pytester) == []

        result = pytester.runpytest("--last-failed")
        result.stdout.fnmatch_lines(["*4 passed*"])
        assert self.get_cached_last_failed(pytester) == []

    def test_lastfailed_keep_group_until_all_pass(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            test_a="""
                from pathlib import Path

                def test_repaired_then_regresses():
                    assert Path("fixed-a").is_file()
            """,
            test_b="""
                from pathlib import Path

                def test_repaired_last():
                    assert Path("fixed-b").is_file()

                def test_unrelated_passes():
                    pass
            """,
        )
        pytester.makeconftest(
            """
            from pathlib import Path

            def pytest_runtest_logreport(report):
                if report.when == "call":
                    with Path("outcomes").open("a", encoding="utf-8") as stream:
                        print(report.nodeid, report.outcome, file=stream)
            """
        )

        outcomes = pytester.path / "outcomes"

        def run(exit_code: ExitCode, expected: list[str], *args: str) -> None:
            outcomes.write_text("", encoding="utf-8")
            result = pytester.runpytest_subprocess(*args)
            assert result.ret == exit_code
            assert sorted(outcomes.read_text(encoding="utf-8").splitlines()) == sorted(
                expected
            )

        test_a = "test_a.py::test_repaired_then_regresses"
        test_b = "test_b.py::test_repaired_last"
        test_c = "test_b.py::test_unrelated_passes"
        fixed_a = pytester.path / "fixed-a"
        fixed_b = pytester.path / "fixed-b"
        keep = ("--lf", "--lf-keep")

        run(
            ExitCode.TESTS_FAILED,
            [f"{test_a} failed", f"{test_b} failed", f"{test_c} passed"],
        )
        assert self.get_cached_last_failed(pytester) == [test_a, test_b]

        fixed_a.touch()
        run(ExitCode.TESTS_FAILED, [f"{test_a} passed", f"{test_b} failed"], *keep)
        assert self.get_cached_last_failed(pytester) == [test_b]

        fixed_a.unlink()
        run(ExitCode.TESTS_FAILED, [f"{test_a} failed", f"{test_b} failed"], *keep)

        fixed_a.touch()
        fixed_b.touch()
        run(ExitCode.OK, [f"{test_a} passed", f"{test_b} passed"], *keep)

        run(ExitCode.NO_TESTS_COLLECTED, [], *keep, "--lfnf=none")
        run(
            ExitCode.OK,
            [f"{test_a} passed", f"{test_b} passed", f"{test_c} passed"],
            *keep,
            "--lfnf=all",
        )

    def get_cached_last_failed_group(self, pytester: Pytester) -> list[str]:
        config = pytester.parseconfigure()
        assert config.cache is not None
        group = config.cache.get("cache/lastfailed_group", [])
        assert isinstance(group, list)
        assert all(isinstance(nodeid, str) for nodeid in group)
        return group

    def test_lastfailed_keep_partial_and_ordinary_modes(
        self, pytester: Pytester
    ) -> None:
        pytester.makepyfile(
            test_a="""
                from pathlib import Path

                def test_a():
                    assert Path("fixed-a").exists()
            """,
            test_b="""
                from pathlib import Path

                def test_b():
                    assert Path("fixed-b").exists()

                def test_control():
                    pass
            """,
        )
        a = "test_a.py::test_a"
        b = "test_b.py::test_b"
        control = "test_b.py::test_control"
        keep = ("--lf", "--lf-keep")

        def run(
            code: ExitCode,
            failures: list[str],
            group: list[str],
            outcomes: list[str],
            *args: str,
        ) -> None:
            result = pytester.runpytest("-v", *args)
            assert result.ret == code
            assert [
                line.split()[:2]
                for line in result.stdout.lines
                if line.startswith(("test_a.py::", "test_b.py::"))
            ] == [outcome.split() for outcome in outcomes]
            assert self.get_cached_last_failed(pytester) == failures
            assert self.get_cached_last_failed_group(pytester) == group

        run(
            ExitCode.TESTS_FAILED,
            [a, b],
            [],
            [f"{a} FAILED", f"{b} FAILED", f"{control} PASSED"],
        )
        (pytester.path / "fixed-a").touch()
        run(ExitCode.OK, [b], [a, b], [f"{a} PASSED"], *keep, a)
        run(ExitCode.TESTS_FAILED, [b], [a, b], [f"{b} FAILED"], "--lf")
        run(
            ExitCode.TESTS_FAILED,
            [b],
            [a, b],
            [f"{b} FAILED", f"{a} PASSED", f"{control} PASSED"],
            "--ff",
        )
        (pytester.path / "fixed-b").touch()
        run(ExitCode.OK, [], [a, b], [f"{b} PASSED"], *keep, "test_b.py")
        run(ExitCode.OK, [], [], [f"{a} PASSED", f"{b} PASSED"], *keep)

    @pytest.mark.parametrize(
        "variant, outcomes, resolved",
        [
            ("setup", {"errors": 1}, False),
            ("teardown", {"passed": 1, "errors": 1}, False),
            ("skip", {"skipped": 1}, True),
            ("xfail", {"xfailed": 1}, True),
            ("xpass", {"xpassed": 1}, True),
            ("strict_xpass", {"failed": 1}, False),
        ],
    )
    def test_lastfailed_keep_phase_completion(
        self, pytester: Pytester, variant: str, outcomes: dict[str, int], resolved: bool
    ) -> None:
        pytester.makepyfile(test_phase="def test_member(): assert False")
        pytester.runpytest().assert_outcomes(failed=1)
        source = {
            "setup": "def setup_function(): assert False",
            "teardown": "def teardown_function(): assert False",
            "skip": "@pytest.mark.skip",
            "xfail": "@pytest.mark.xfail",
            "xpass": "@pytest.mark.xfail(strict=False)",
            "strict_xpass": "@pytest.mark.xfail(strict=True)",
        }
        body = "assert False" if variant == "xfail" else "pass"
        pytester.makepyfile(
            test_phase=f"import pytest\n{source[variant]}\n"
            f"def test_member(): {body}\n"
            "def test_control(): pass"
        )
        keep = ("--lf", "--lf-keep")
        result = pytester.runpytest(*keep)
        result.assert_outcomes(**outcomes)
        assert result.ret == (ExitCode.OK if resolved else ExitCode.TESTS_FAILED)
        remaining = [] if resolved else ["test_phase.py::test_member"]
        assert self.get_cached_last_failed(pytester) == remaining
        assert self.get_cached_last_failed_group(pytester) == remaining
        if not resolved:
            pytester.makepyfile(
                test_phase="def test_member(): pass\ndef test_control(): pass"
            )
            pytester.runpytest(*keep).assert_outcomes(passed=1)
            assert self.get_cached_last_failed(pytester) == []
            assert self.get_cached_last_failed_group(pytester) == []

    @pytest.mark.parametrize("discover_in_retained_mode", [False, True])
    def test_lastfailed_keep_adds_new_failure(
        self, pytester: Pytester, discover_in_retained_mode: bool
    ) -> None:
        pytester.makepyfile(
            test_new="""
                from pathlib import Path

                def test_a():
                    assert Path("fixed-a").exists()

                def test_b():
                    assert Path("fixed-b").exists()

                def test_c():
                    assert not Path("break-c").exists()
            """
        )
        a, b, c = [f"test_new.py::test_{name}" for name in "abc"]
        keep = ("--lf", "--lf-keep")
        pytester.runpytest().assert_outcomes(failed=2, passed=1)
        (pytester.path / "fixed-a").touch()
        pytester.runpytest(*keep).assert_outcomes(failed=1, passed=1)
        assert self.get_cached_last_failed(pytester) == [b]
        assert self.get_cached_last_failed_group(pytester) == [a, b]

        (pytester.path / "break-c").touch()
        if discover_in_retained_mode:
            pytester.runpytest(*keep, "test_new.py::test_c").assert_outcomes(failed=1)
            assert self.get_cached_last_failed_group(pytester) == [a, b, c]
        else:
            pytester.runpytest().assert_outcomes(failed=2, passed=1)
            assert self.get_cached_last_failed_group(pytester) == [a, b]
        assert self.get_cached_last_failed(pytester) == [b, c]
        pytester.runpytest(*keep).assert_outcomes(failed=2, passed=1)
        assert self.get_cached_last_failed_group(pytester) == [a, b, c]

        result = pytester.runpytest(*keep, "--cache-clear", "--lfnf=none")
        assert result.ret == ExitCode.NO_TESTS_COLLECTED
        assert self.get_cached_last_failed(pytester) == []
        assert self.get_cached_last_failed_group(pytester) == []

    @pytest.mark.parametrize("invalid_group", [None, {"unexpected": True}, [42]])
    def test_lastfailed_keep_loads_legacy_cache(
        self, pytester: Pytester, invalid_group: object
    ) -> None:
        pytester.makepyfile(
            test_legacy="def test_bad(): assert False\ndef test_control(): pass"
        )
        pytester.runpytest().assert_outcomes(failed=1, passed=1)
        config = pytester.parseconfigure()
        assert config.cache is not None
        if invalid_group is not None:
            config.cache.set("cache/lastfailed_group", invalid_group)
        pytester.runpytest("--lf", "--lf-keep").assert_outcomes(failed=1)
        assert self.get_cached_last_failed(pytester) == ["test_legacy.py::test_bad"]
        assert self.get_cached_last_failed_group(pytester) == [
            "test_legacy.py::test_bad"
        ]

    def test_lastfailed_keep_recovers_collector_after_early_filter(
        self, pytester: Pytester
    ) -> None:
        pytester.makepyfile(
            test_a="def test_a(): assert False",
            test_b="raise RuntimeError('broken import')",
        )
        pytester.runpytest("--continue-on-collection-errors").assert_outcomes(
            failed=1, errors=1
        )
        assert self.get_cached_last_failed(pytester) == [
            "test_a.py::test_a",
            "test_b.py",
        ]
        pytester.makepyfile(
            test_a="def test_a(): pass",
            test_b="def test_b(): assert False\ndef test_other_child(): pass",
            test_unrelated="raise RuntimeError('unrelated import must be skipped')",
        )
        keep = ("--lf", "--lf-keep")
        result = pytester.runpytest("-v", *keep)
        result.assert_outcomes(failed=1, passed=2)
        a = "test_a.py::test_a"
        b = "test_b.py::test_b"
        child = "test_b.py::test_other_child"
        result.stdout.fnmatch_lines(
            [f"{a} PASSED*", f"{b} FAILED*", f"{child} PASSED*"]
        )
        assert self.get_cached_last_failed(pytester) == [b]
        assert self.get_cached_last_failed_group(pytester) == [a, b, child]
        pytester.makepyfile(test_b="def test_b(): pass\ndef test_other_child(): pass")
        pytester.runpytest(*keep).assert_outcomes(passed=3)
        assert self.get_cached_last_failed(pytester) == []
        assert self.get_cached_last_failed_group(pytester) == []

    def test_lastfailed_keep_recovers_nested_collector(
        self, pytester: Pytester
    ) -> None:
        keep = ("--lf", "--lf-keep")
        a = "test_a.py::test_a"
        b = "test_b.py::TestB::test_b"
        sibling = "test_b.py::TestB::test_sibling"
        pytester.makepyfile(
            test_a="def test_a(): assert False",
            test_b="raise RuntimeError('broken import')",
        )
        seed = pytester.runpytest(*keep, "--continue-on-collection-errors")
        assert seed.ret == ExitCode.TESTS_FAILED
        seed.assert_outcomes(failed=1, errors=1)
        assert self.get_cached_last_failed_group(pytester) == [a, "test_b.py"]

        pytester.makepyfile(
            test_a="def test_a(): pass",
            test_b="""
                from pathlib import Path

                class TestB:
                    def test_b(self):
                        assert Path("fixed-b").exists()

                    def test_sibling(self):
                        pass
            """,
        )
        for _ in range(2):
            result = pytester.runpytest(*keep, "-v")
            assert result.ret == ExitCode.TESTS_FAILED
            result.assert_outcomes(passed=2, failed=1)
            for nodeid, outcome in [(a, "PASSED"), (b, "FAILED"), (sibling, "PASSED")]:
                result.stdout.fnmatch_lines([f"{nodeid} {outcome}*"])
            assert self.get_cached_last_failed_group(pytester) == [a, b, sibling]

        (pytester.path / "fixed-b").touch()
        result = pytester.runpytest(*keep, "-v")
        assert result.ret == ExitCode.OK
        result.assert_outcomes(passed=3)
        for nodeid in (a, b, sibling):
            result.stdout.fnmatch_lines([f"{nodeid} PASSED*"])
        assert self.get_cached_last_failed_group(pytester) == []

    def test_lastfailed_keep_recovers_explicit_children(
        self, pytester: Pytester
    ) -> None:
        keep = ("--lf", "--lf-keep")
        a = "test_a.py::test_a"
        b = "test_b.py::test_b"
        sibling = "test_b.py::TestMore::test_sibling"
        pytester.makepyfile(
            test_a="def test_a(): assert False",
            test_b="raise RuntimeError('broken import')",
            test_c="def test_c(): assert False",
        )
        c = "test_c.py::test_c"
        seed = pytester.runpytest(*keep, "--continue-on-collection-errors")
        assert seed.ret == ExitCode.TESTS_FAILED
        seed.assert_outcomes(failed=2, errors=1)
        assert self.get_cached_last_failed_group(pytester) == [a, "test_b.py", c]

        pytester.makepyfile(
            test_a="def test_a(): pass",
            test_b="""
                def test_b():
                    pass

                class TestMore:
                    def test_sibling(self):
                        pass
            """,
            test_c="def test_c(): pass",
        )
        result = pytester.runpytest(*keep, "-v", "test_a.py", b)
        assert result.ret == ExitCode.OK
        result.assert_outcomes(passed=2)
        for nodeid in (a, b):
            result.stdout.fnmatch_lines([f"{nodeid} PASSED*"])
        assert self.get_cached_last_failed_group(pytester) == [
            a,
            "test_b.py::TestMore",
            b,
            c,
        ]

        result = pytester.runpytest(*keep, "-v", "test_a.py", b, c)
        assert result.ret == ExitCode.OK
        result.assert_outcomes(passed=3)
        assert self.get_cached_last_failed_group(pytester) == [
            a,
            "test_b.py::TestMore",
            b,
            c,
        ]

        result = pytester.runpytest(*keep, "-v")
        assert result.ret == ExitCode.OK
        result.assert_outcomes(passed=4)
        for nodeid in (a, b, sibling, c):
            result.stdout.fnmatch_lines([f"{nodeid} PASSED*"])
        assert self.get_cached_last_failed_group(pytester) == []

    @pytest.mark.parametrize("extra_args", [(), ("--ff",)])
    def test_lastfailed_keep_requires_last_failed(
        self, pytester: Pytester, extra_args: tuple[str, ...]
    ) -> None:
        pytester.makepyfile("def test_bad(): assert False")
        pytester.runpytest("--last-failed", "--lf-keep").assert_outcomes(failed=1)
        cache = pytester.path / ".pytest_cache" / "v" / "cache"
        failure_files = [cache / "lastfailed", cache / "lastfailed_group"]
        before = [path.read_bytes() for path in failure_files]

        result = pytester.runpytest("--lf-keep", *extra_args, "--cache-clear")

        assert result.ret == ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(["ERROR: --lf-keep requires --lf*"])
        assert [path.read_bytes() for path in failure_files] == before

    @pytest.mark.parametrize("retain_descendant", [False, True])
    def test_lastfailed_keep_recovers_empty_collector(
        self, pytester: Pytester, retain_descendant: bool
    ) -> None:
        keep = ("--lf", "--lf-keep")
        a = "test_a.py::test_a"
        collector = "test_b.py"
        descendant = "test_b.py::test_b"
        pytester.makepyfile(test_a="def test_a(): assert False")
        if retain_descendant:
            pytester.makepyfile(test_b="def test_b(): assert False")
            pytester.runpytest(*keep).assert_outcomes(failed=2)
        pytester.makepyfile(test_b="raise RuntimeError('broken import')")
        pytester.runpytest(*keep, "--continue-on-collection-errors").assert_outcomes(
            failed=1, errors=1
        )
        members = [a, collector, descendant] if retain_descendant else [a, collector]
        assert self.get_cached_last_failed_group(pytester) == members

        pytester.makepyfile(test_a="def test_a(): pass")
        pytester.runpytest(*keep, "test_a.py").assert_outcomes(passed=1)
        assert self.get_cached_last_failed_group(pytester) == members

        pytester.makepyfile(
            test_b="import pytest; pytest.skip('unavailable', allow_module_level=True)"
        )
        pytester.runpytest(*keep).assert_outcomes(passed=1, skipped=1)
        assert self.get_cached_last_failed_group(pytester) == members

        pytester.makepyfile(test_b="# Repaired module with no tests.")
        pytester.runpytest(*keep).assert_outcomes(passed=1)
        assert self.get_cached_last_failed_group(pytester) == (
            [a, descendant] if retain_descendant else []
        )

    @pytest.mark.parametrize("interrupt", [False, True])
    def test_lastfailed_keep_incomplete_run(
        self, pytester: Pytester, interrupt: bool
    ) -> None:
        pytester.makepyfile(
            test_stop="def test_a(): assert False\ndef test_b(): assert False"
        )
        pytester.runpytest().assert_outcomes(failed=2)
        members = ["test_stop.py::test_a", "test_stop.py::test_b"]
        action = "raise KeyboardInterrupt" if interrupt else "assert False"
        pytester.makepyfile(
            test_stop=f"def test_a(): {action}\n"
            "def test_b(): raise AssertionError('B should never start')"
        )
        keep = ("--lf", "--lf-keep")
        result = pytester.runpytest_subprocess(*keep, "-x", "-v")
        assert result.ret == (
            ExitCode.INTERRUPTED if interrupt else ExitCode.TESTS_FAILED
        )
        result.stdout.fnmatch_lines(["*test_stop.py::test_a*"])
        result.stdout.no_fnmatch_line("*B should never start*")
        result.stdout.no_fnmatch_line("*test_stop.py::test_b*")
        assert self.get_cached_last_failed(pytester) == members
        assert self.get_cached_last_failed_group(pytester) == members
        pytester.makepyfile(test_stop="def test_a(): pass\ndef test_b(): pass")
        pytester.runpytest(*keep).assert_outcomes(passed=2)
        assert self.get_cached_last_failed(pytester) == []
        assert self.get_cached_last_failed_group(pytester) == []

    def test_lastfailed_keep_observation(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            test_view="def test_a(): assert False\ndef test_b(): assert False"
        )
        pytester.runpytest().assert_outcomes(failed=2)
        pytester.makepyfile(test_view="def test_a(): pass\ndef test_b(): assert False")
        keep = ("--lf", "--lf-keep")
        pytester.runpytest(*keep).assert_outcomes(failed=1, passed=1)

        def check_cache() -> None:
            assert self.get_cached_last_failed(pytester) == ["test_view.py::test_b"]
            assert self.get_cached_last_failed_group(pytester) == [
                "test_view.py::test_a",
                "test_view.py::test_b",
            ]

        result = pytester.runpytest(*keep, "--collect-only", "-q")
        assert result.ret == ExitCode.OK
        result.stdout.fnmatch_lines(["test_view.py::test_a", "test_view.py::test_b"])
        check_cache()
        result = pytester.runpytest("--cache-show", "cache/lastfailed*")
        assert result.ret == ExitCode.OK
        result.stdout.fnmatch_lines(
            ["cache/lastfailed contains:*", "cache/lastfailed_group contains:*"]
        )
        check_cache()

    def test_lastfailed_no_failures_behavior_all_passed(
        self, pytester: Pytester
    ) -> None:
        pytester.makepyfile(
            """
            def test_1(): pass
            def test_2(): pass
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["*2 passed*"])
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(["*2 passed*"])
        result = pytester.runpytest("--lf", "--lfnf", "all")
        result.stdout.fnmatch_lines(["*2 passed*"])

        # Ensure the list passed to pytest_deselected is a copy,
        # and not a reference which is cleared right after.
        pytester.makeconftest(
            """
            deselected = []

            def pytest_deselected(items):
                global deselected
                deselected = items

            def pytest_sessionfinish():
                print("\\ndeselected={}".format(len(deselected)))
        """
        )

        result = pytester.runpytest("--lf", "--lfnf", "none")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items / 2 deselected / 0 selected",
                "run-last-failure: no previously failed tests, deselecting all items.",
                "deselected=2",
                "* 2 deselected in *",
            ]
        )
        assert result.ret == ExitCode.NO_TESTS_COLLECTED

    def test_lastfailed_no_failures_behavior_empty_cache(
        self, pytester: Pytester
    ) -> None:
        pytester.makepyfile(
            """
            def test_1(): pass
            def test_2(): assert 0
        """
        )
        result = pytester.runpytest("--lf", "--cache-clear")
        result.stdout.fnmatch_lines(["*1 failed*1 passed*"])
        result = pytester.runpytest("--lf", "--cache-clear", "--lfnf", "all")
        result.stdout.fnmatch_lines(["*1 failed*1 passed*"])
        result = pytester.runpytest("--lf", "--cache-clear", "--lfnf", "none")
        result.stdout.fnmatch_lines(["*2 desel*"])

    def test_lastfailed_skip_collection(self, pytester: Pytester) -> None:
        """
        Test --lf behavior regarding skipping collection of files that are not marked as
        failed in the cache (#5172).
        """
        pytester.makepyfile(
            **{
                "pkg1/test_1.py": """
                import pytest

                @pytest.mark.parametrize('i', range(3))
                def test_1(i): pass
            """,
                "pkg2/test_2.py": """
                import pytest

                @pytest.mark.parametrize('i', range(5))
                def test_1(i):
                    assert i not in (1, 3)
            """,
            }
        )
        # first run: collects 8 items (test_1: 3, test_2: 5)
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 8 items", "*2 failed*6 passed*"])
        # second run: collects only 5 items from test_2, because all tests from test_1 have passed
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: rerun previous 2 failures (skipped 1 file)",
                "*= 2 failed in *",
            ]
        )

        # add another file and check if message is correct when skipping more than 1 file
        pytester.makepyfile(
            **{
                "pkg1/test_3.py": """
                def test_3(): pass
            """
            }
        )
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: rerun previous 2 failures (skipped 2 files)",
                "*= 2 failed in *",
            ]
        )

    def test_lastfailed_skip_collection_with_nesting(self, pytester: Pytester) -> None:
        """Check that file skipping works even when the file with failures is
        nested at a different level of the collection tree."""
        pytester.makepyfile(
            **{
                "test_1.py": """
                    def test_1(): pass
                """,
                "pkg/__init__.py": "",
                "pkg/test_2.py": """
                    def test_2(): assert False
                """,
            }
        )
        # first run
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 2 items", "*1 failed*1 passed*"])
        # second run - test_1.py is skipped.
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: rerun previous 1 failure (skipped 1 file)",
                "*= 1 failed in *",
            ]
        )

    def test_lastfailed_with_known_failures_not_being_selected(
        self, pytester: Pytester
    ) -> None:
        pytester.makepyfile(
            **{
                "pkg1/test_1.py": """def test_1(): assert 0""",
                "pkg1/test_2.py": """def test_2(): pass""",
            }
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 2 items", "* 1 failed, 1 passed in *"])

        Path("pkg1/test_1.py").unlink()
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: 1 known failures not in selected tests",
                "* 1 passed in *",
            ]
        )

        # Recreate file with known failure.
        pytester.makepyfile(**{"pkg1/test_1.py": """def test_1(): assert 0"""})
        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: rerun previous 1 failure (skipped 1 file)",
                "* 1 failed in *",
            ]
        )

        # Remove/rename test: collects the file again.
        pytester.makepyfile(**{"pkg1/test_1.py": """def test_renamed(): assert 0"""})
        result = pytester.runpytest("--lf", "-rf")
        result.stdout.fnmatch_lines(
            [
                "collected 2 items",
                "run-last-failure: 1 known failures not in selected tests",
                "pkg1/test_1.py F *",
                "pkg1/test_2.py . *",
                "FAILED pkg1/test_1.py::test_renamed - assert 0",
                "* 1 failed, 1 passed in *",
            ]
        )

        result = pytester.runpytest("--lf", "--co")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: rerun previous 1 failure (skipped 1 file)",
                "",
                "<Dir *>",
                "  <Dir pkg1>",
                "    <Module test_1.py>",
                "      <Function test_renamed>",
            ]
        )

    def test_lastfailed_args_with_deselected(self, pytester: Pytester) -> None:
        """Test regression with --lf running into NoMatch error.

        This was caused by it not collecting (non-failed) nodes given as
        arguments.
        """
        pytester.makepyfile(
            **{
                "pkg1/test_1.py": """
                    def test_pass(): pass
                    def test_fail(): assert 0
                """,
            }
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 2 items", "* 1 failed, 1 passed in *"])
        assert result.ret == 1

        result = pytester.runpytest("pkg1/test_1.py::test_pass", "--lf", "--co")
        assert result.ret == 0
        result.stdout.fnmatch_lines(
            [
                "*collected 1 item",
                "run-last-failure: 1 known failures not in selected tests",
                "",
                "<Dir *>",
                "  <Dir pkg1>",
                "    <Module test_1.py>",
                "      <Function test_pass>",
            ],
            consecutive=True,
        )

        result = pytester.runpytest(
            "pkg1/test_1.py::test_pass", "pkg1/test_1.py::test_fail", "--lf", "--co"
        )
        assert result.ret == 0
        result.stdout.fnmatch_lines(
            [
                "collected 2 items / 1 deselected / 1 selected",
                "run-last-failure: rerun previous 1 failure",
                "",
                "<Dir *>",
                "  <Dir pkg1>",
                "    <Module test_1.py>",
                "      <Function test_fail>",
                "*= 1/2 tests collected (1 deselected) in *",
            ],
        )

    def test_lastfailed_with_class_items(self, pytester: Pytester) -> None:
        """Test regression with --lf deselecting whole classes."""
        pytester.makepyfile(
            **{
                "pkg1/test_1.py": """
                    class TestFoo:
                        def test_pass(self): pass
                        def test_fail(self): assert 0

                    def test_other(): assert 0
                """,
            }
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 3 items", "* 2 failed, 1 passed in *"])
        assert result.ret == 1

        result = pytester.runpytest("--lf", "--co")
        assert result.ret == 0
        result.stdout.fnmatch_lines(
            [
                "collected 3 items / 1 deselected / 2 selected",
                "run-last-failure: rerun previous 2 failures",
                "",
                "<Dir *>",
                "  <Dir pkg1>",
                "    <Module test_1.py>",
                "      <Class TestFoo>",
                "        <Function test_fail>",
                "      <Function test_other>",
                "",
                "*= 2/3 tests collected (1 deselected) in *",
            ],
            consecutive=True,
        )

    def test_lastfailed_with_all_filtered(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            **{
                "pkg1/test_1.py": """
                    def test_fail(): assert 0
                    def test_pass(): pass
                """,
            }
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 2 items", "* 1 failed, 1 passed in *"])
        assert result.ret == 1

        # Remove known failure.
        pytester.makepyfile(
            **{
                "pkg1/test_1.py": """
                    def test_pass(): pass
                """,
            }
        )
        result = pytester.runpytest("--lf", "--co")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: 1 known failures not in selected tests",
                "",
                "<Dir *>",
                "  <Dir pkg1>",
                "    <Module test_1.py>",
                "      <Function test_pass>",
                "",
                "*= 1 test collected in*",
            ],
            consecutive=True,
        )
        assert result.ret == 0

    def test_packages(self, pytester: Pytester) -> None:
        """Regression test for #7758.

        The particular issue here was that Package nodes were included in the
        filtering, being themselves Modules for the __init__.py, even if they
        had failed Modules in them.

        The tests includes a test in an __init__.py file just to make sure the
        fix doesn't somehow regress that, it is not critical for the issue.
        """
        pytester.makepyfile(
            **{
                "__init__.py": "",
                "a/__init__.py": "def test_a_init(): assert False",
                "a/test_one.py": "def test_1(): assert False",
                "b/__init__.py": "",
                "b/test_two.py": "def test_2(): assert False",
            },
        )
        pytester.makeini(
            """
            [pytest]
            python_files = *.py
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(failed=3)
        result = pytester.runpytest("--lf")
        result.assert_outcomes(failed=3)

    def test_non_python_file_skipped(
        self,
        pytester: Pytester,
        dummy_yaml_custom_test: None,
    ) -> None:
        pytester.makepyfile(
            **{
                "test_bad.py": """def test_bad(): assert False""",
            },
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["collected 2 items", "* 1 failed, 1 passed in *"])

        result = pytester.runpytest("--lf")
        result.stdout.fnmatch_lines(
            [
                "collected 1 item",
                "run-last-failure: rerun previous 1 failure (skipped 1 file)",
                "* 1 failed in *",
            ]
        )


class TestNewFirst:
    @pytest.mark.parametrize("cached", [False, True])
    def test_newfirst_duplicate_paths(self, pytester: Pytester, cached: bool) -> None:
        pytester.makepyfile(test_example="def test_example(): pass")
        if cached:
            pytester.runpytest("test_example.py").assert_outcomes(passed=1)
        result = pytester.runpytest(
            "--nf", "--keep-duplicates", "test_example.py", "test_example.py"
        )
        result.assert_outcomes(passed=2)

    def test_newfirst_usecase(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            **{
                "test_1/test_1.py": """
                def test_1(): assert 1
            """,
                "test_2/test_2.py": """
                def test_1(): assert 1
            """,
            }
        )

        p1 = pytester.path.joinpath("test_1/test_1.py")
        os.utime(p1, ns=(p1.stat().st_atime_ns, int(1e9)))

        result = pytester.runpytest("-v")
        result.stdout.fnmatch_lines(
            ["*test_1/test_1.py::test_1 PASSED*", "*test_2/test_2.py::test_1 PASSED*"]
        )

        result = pytester.runpytest("-v", "--nf")
        result.stdout.fnmatch_lines(
            ["*test_2/test_2.py::test_1 PASSED*", "*test_1/test_1.py::test_1 PASSED*"]
        )

        p1.write_text(
            "def test_1(): assert 1\ndef test_2(): assert 1\n", encoding="utf-8"
        )
        os.utime(p1, ns=(p1.stat().st_atime_ns, int(1e9)))

        result = pytester.runpytest("--nf", "--collect-only", "-q")
        result.stdout.fnmatch_lines(
            [
                "test_1/test_1.py::test_2",
                "test_2/test_2.py::test_1",
                "test_1/test_1.py::test_1",
            ]
        )

        # Newest first with (plugin) pytest_collection_modifyitems hook.
        pytester.makepyfile(
            myplugin="""
            def pytest_collection_modifyitems(items):
                items[:] = sorted(items, key=lambda item: item.nodeid)
                print("new_items:", [x.nodeid for x in items])
            """
        )
        pytester.syspathinsert()
        result = pytester.runpytest("--nf", "-p", "myplugin", "--collect-only", "-q")
        result.stdout.fnmatch_lines(
            [
                "new_items: *test_1.py*test_1.py*test_2.py*",
                "test_1/test_1.py::test_2",
                "test_2/test_2.py::test_1",
                "test_1/test_1.py::test_1",
            ]
        )

    def test_newfirst_parametrize(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            **{
                "test_1/test_1.py": """
                import pytest
                @pytest.mark.parametrize('num', [1, 2])
                def test_1(num): assert num
            """,
                "test_2/test_2.py": """
                import pytest
                @pytest.mark.parametrize('num', [1, 2])
                def test_1(num): assert num
            """,
            }
        )

        p1 = pytester.path.joinpath("test_1/test_1.py")
        os.utime(p1, ns=(p1.stat().st_atime_ns, int(1e9)))

        result = pytester.runpytest("-v")
        result.stdout.fnmatch_lines(
            [
                "*test_1/test_1.py::test_1[1*",
                "*test_1/test_1.py::test_1[2*",
                "*test_2/test_2.py::test_1[1*",
                "*test_2/test_2.py::test_1[2*",
            ]
        )

        result = pytester.runpytest("-v", "--nf")
        result.stdout.fnmatch_lines(
            [
                "*test_2/test_2.py::test_1[1*",
                "*test_2/test_2.py::test_1[2*",
                "*test_1/test_1.py::test_1[1*",
                "*test_1/test_1.py::test_1[2*",
            ]
        )

        p1.write_text(
            "import pytest\n"
            "@pytest.mark.parametrize('num', [1, 2, 3])\n"
            "def test_1(num): assert num\n",
            encoding="utf-8",
        )
        os.utime(p1, ns=(p1.stat().st_atime_ns, int(1e9)))

        # Running only a subset does not forget about existing ones.
        result = pytester.runpytest("-v", "--nf", "test_2/test_2.py")
        result.stdout.fnmatch_lines(
            ["*test_2/test_2.py::test_1[1*", "*test_2/test_2.py::test_1[2*"]
        )

        result = pytester.runpytest("-v", "--nf")
        result.stdout.fnmatch_lines(
            [
                "*test_1/test_1.py::test_1[3*",
                "*test_2/test_2.py::test_1[1*",
                "*test_2/test_2.py::test_1[2*",
                "*test_1/test_1.py::test_1[1*",
                "*test_1/test_1.py::test_1[2*",
            ]
        )


class TestReadme:
    def check_readme(self, pytester: Pytester) -> bool:
        config = pytester.parseconfigure()
        assert config.cache is not None
        readme = config.cache._cachedir.joinpath("README.md")
        return readme.is_file()

    def test_readme_passed(self, pytester: Pytester) -> None:
        pytester.makepyfile("def test_always_passes(): pass")
        pytester.runpytest()
        assert self.check_readme(pytester) is True

    def test_readme_failed(self, pytester: Pytester) -> None:
        pytester.makepyfile("def test_always_fails(): assert 0")
        pytester.runpytest()
        assert self.check_readme(pytester) is True


class Action(Enum):
    """Action to perform on the cache directory."""

    MKDIR = auto()
    SET = auto()


@pytest.mark.parametrize("action", list(Action))
def test_gitignore(
    pytester: Pytester,
    action: Action,
) -> None:
    """Ensure we automatically create .gitignore file in the pytest_cache directory (#3286)."""
    from _pytest.cacheprovider import Cache

    config = pytester.parseconfig()
    cache = Cache.for_config(config, _ispytest=True)
    if action == Action.MKDIR:
        cache.mkdir("foo")
    elif action == Action.SET:
        cache.set("foo", "bar")
    else:
        assert_never(action)
    msg = "# Created by pytest automatically.\n*\n"
    gitignore_path = cache._cachedir.joinpath(".gitignore")
    assert gitignore_path.read_text(encoding="UTF-8") == msg

    # Does not overwrite existing/custom one.
    gitignore_path.write_text("custom", encoding="utf-8")
    if action == Action.MKDIR:
        cache.mkdir("something")
    elif action == Action.SET:
        cache.set("something", "else")
    else:
        assert_never(action)
    assert gitignore_path.read_text(encoding="UTF-8") == "custom"


def test_preserve_keys_order(pytester: Pytester) -> None:
    """Ensure keys order is preserved when saving dicts (#9205)."""
    from _pytest.cacheprovider import Cache

    config = pytester.parseconfig()
    cache = Cache.for_config(config, _ispytest=True)
    cache.set("foo", {"z": 1, "b": 2, "a": 3, "d": 10})
    read_back = cache.get("foo", None)
    assert list(read_back.items()) == [("z", 1), ("b", 2), ("a", 3), ("d", 10)]


def test_does_not_create_boilerplate_in_existing_dirs(pytester: Pytester) -> None:
    from _pytest.cacheprovider import Cache

    pytester.makeini(
        """
        [pytest]
        cache_dir = .
        """
    )
    config = pytester.parseconfig()
    cache = Cache.for_config(config, _ispytest=True)
    cache.set("foo", "bar")

    assert os.path.isdir("v")  # cache contents
    assert not os.path.exists(".gitignore")
    assert not os.path.exists("README.md")
    assert not os.path.exists("CACHEDIR.TAG")


def test_cachedir_tag(pytester: Pytester) -> None:
    """Ensure we automatically create CACHEDIR.TAG file in the pytest_cache directory (#4278)."""
    from _pytest.cacheprovider import Cache
    from _pytest.cacheprovider import CACHEDIR_FILES

    config = pytester.parseconfig()
    cache = Cache.for_config(config, _ispytest=True)
    cache.set("foo", "bar")
    cachedir_tag_path = cache._cachedir.joinpath("CACHEDIR.TAG")
    assert cachedir_tag_path.read_bytes() == CACHEDIR_FILES["CACHEDIR.TAG"]


def test_clioption_with_cacheshow_and_help(pytester: Pytester) -> None:
    result = pytester.runpytest("--cache-show", "--help")
    assert result.ret == 0


def test_make_cachedir_cleans_up_on_base_exception(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    """Ensure _make_cachedir cleans up the temp directory on BaseException.

    When a BaseException (like KeyboardInterrupt) is raised during cache
    directory creation, the temporary directory should be cleaned up before
    re-raising the exception.
    """
    from _pytest.cacheprovider import _make_cachedir

    target = tmp_path / ".pytest_cache"

    def raise_keyboard_interrupt(self: Path, target: Path) -> None:
        raise KeyboardInterrupt("simulated interrupt")

    # Patch Path.rename only for the duration of the _make_cachedir call
    with monkeypatch.context() as m:
        m.setattr(Path, "rename", raise_keyboard_interrupt)

        # Verify the exception is re-raised
        with pytest.raises(KeyboardInterrupt, match="simulated interrupt"):
            _make_cachedir(target)

    # Verify no temp directories were left behind
    temp_dirs = list(tmp_path.glob("pytest-cache-files-*"))
    assert temp_dirs == [], f"Temp directories not cleaned up: {temp_dirs}"

    # Verify the target directory was not created
    assert not target.exists()

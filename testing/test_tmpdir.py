# mypy: allow-untyped-defs
from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
import dataclasses
import itertools
import os
from pathlib import Path
import shutil
import stat
import sys
from typing import Any
from typing import cast
import uuid
import warnings

from _pytest import pathlib
from _pytest.config import Config
from _pytest.monkeypatch import MonkeyPatch
from _pytest.pathlib import _chmod_rwx
from _pytest.pathlib import cleanup_numbered_dir
from _pytest.pathlib import create_cleanup_lock
from _pytest.pathlib import get_lock_path
from _pytest.pathlib import make_locked_numbered_dir
from _pytest.pathlib import make_numbered_dir
from _pytest.pathlib import make_numbered_dir_with_cleanup
from _pytest.pathlib import maybe_delete_a_numbered_dir
from _pytest.pathlib import on_rm_rf_error
from _pytest.pathlib import register_cleanup_lock_removal
from _pytest.pathlib import rm_rf
from _pytest.pathlib import symlink_or_skip
from _pytest.pytester import Pytester
from _pytest.tmpdir import get_user
from _pytest.tmpdir import TempPathFactory
import pytest


def test_tmp_path_fixture(pytester: Pytester) -> None:
    p = pytester.copy_example("tmpdir/tmp_path_fixture.py")
    results = pytester.runpytest(p)
    results.stdout.fnmatch_lines(["*1 passed*"])


@dataclasses.dataclass
class FakeConfig:
    basetemp: str | Path

    @property
    def trace(self):
        return self

    def get(self, key):
        return lambda *k: None

    def getini(self, name):
        if name == "tmp_path_retention_count":
            return 3
        elif name == "tmp_path_retention_policy":
            return "all"
        else:
            assert False

    @property
    def option(self):
        return self


class TestTmpPathHandler:
    def test_mktemp(self, tmp_path: Path) -> None:
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        tmp = t.mktemp("world")
        assert str(tmp.relative_to(t.getbasetemp())) == "world0"
        tmp = t.mktemp("this")
        assert str(tmp.relative_to(t.getbasetemp())).startswith("this")
        tmp2 = t.mktemp("this")
        assert str(tmp2.relative_to(t.getbasetemp())).startswith("this")
        assert tmp2 != tmp

    def test_mktemp_does_not_list_basetemp(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """Mktemp counts per prefix instead of listing basetemp (#15254)."""
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        (t.getbasetemp() / "world1").mkdir()
        # Listing basetemp would fail.
        monkeypatch.setattr("_pytest.tmpdir.find_suffixes", None)
        names = [t.mktemp("world").name for _ in range(3)]
        # The existing "world1" is skipped.
        assert names == ["world0", "world2", "world3"]

    @pytest.mark.parametrize("kind", ["dir", "file", "dangling_symlink"])
    def test_counted_dir_skips_unexpected_entries(
        self, tmp_path: Path, kind: str
    ) -> None:
        """Something else taking the next name is skipped (#15254)."""
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        first = t._make_counted_dir("test_a")
        taken = t.getbasetemp() / "test_a1"
        if kind == "dir":
            taken.mkdir()
        elif kind == "file":
            taken.touch()
        else:
            symlink_or_skip(t.getbasetemp() / "missing", taken)
        names = [t._make_counted_dir("test_a").name for _ in range(2)]
        assert first.name == "test_a0"
        assert names == ["test_a2", "test_a3"]

    def test_counted_dir_jumps_past_long_run(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """A long run of taken names is skipped with one listing (#15254)."""
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        for i in range(50):
            (t.getbasetemp() / f"test_a{i}").mkdir()
        listed: list[str] = []
        orig = pathlib.find_suffixes

        def find_suffixes(root: Path, prefix: str):
            listed.append(prefix)
            return orig(root, prefix)

        monkeypatch.setattr("_pytest.tmpdir.find_suffixes", find_suffixes)
        names = [t._make_counted_dir("test_a").name for _ in range(2)]
        assert names == ["test_a50", "test_a51"]
        assert listed == ["test_a"]

    def test_counted_dir_overlapping_prefixes(self, tmp_path: Path) -> None:
        """Prefixes "test_a" and "test_a1" share names like "test_a10" (#15254)."""
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        names = [
            t._make_counted_dir(prefix).name
            for _ in range(30)
            for prefix in ("test_a", "test_a1")
        ]
        assert len(set(names)) == len(names)

    def test_counted_dir_gives_up(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """A filesystem that reports every name as taken raises instead of
        looping forever (#15254)."""
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        t.getbasetemp()

        def mkdir(self: Path, mode: int = 0o777) -> None:
            raise FileExistsError(self)

        monkeypatch.setattr(Path, "mkdir", mkdir)
        with pytest.raises(OSError, match="after 20 tries"):
            t._make_counted_dir("test_a")

    def test_counted_dir_retries_other_errors(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """Other OSErrors are retried too, e.g. PermissionError on Windows for a
        name that is still being deleted (#15254)."""
        config = cast(Config, FakeConfig(tmp_path))
        t = TempPathFactory.from_config(config, _ispytest=True)
        t.getbasetemp()
        orig_mkdir = Path.mkdir

        def mkdir(self: Path, mode: int = 0o777) -> None:
            if self.name == "test_a0":
                raise PermissionError(self)
            orig_mkdir(self, mode)

        monkeypatch.setattr(Path, "mkdir", mkdir)
        assert t._make_counted_dir("test_a").name == "test_a1"

        def always_fail(self: Path, mode: int = 0o777) -> None:
            raise PermissionError(self)

        monkeypatch.setattr(Path, "mkdir", always_fail)
        with pytest.raises(OSError, match="after 20 tries") as excinfo:
            t._make_counted_dir("test_b")
        assert isinstance(excinfo.value.__cause__, PermissionError)

    def test_tmppath_relative_basetemp_absolute(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """#4425"""
        monkeypatch.chdir(tmp_path)
        config = cast(Config, FakeConfig("hello"))
        t = TempPathFactory.from_config(config, _ispytest=True)
        assert t.getbasetemp().resolve() == (tmp_path / "hello").resolve()


class TestConfigTmpPath:
    def test_getbasetemp_custom_removes_old(self, pytester: Pytester) -> None:
        mytemp = pytester.path.joinpath("xyz")
        p = pytester.makepyfile(
            """
            def test_1(tmp_path):
                pass
        """
        )
        pytester.runpytest(p, f"--basetemp={mytemp}")
        assert mytemp.exists()
        mytemp.joinpath("hello").touch()

        pytester.runpytest(p, f"--basetemp={mytemp}")
        assert mytemp.exists()
        assert not mytemp.joinpath("hello").exists()

    def test_policy_none_delete_all(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
            def test_1(tmp_path):
                assert 0 == 0
        """
        )
        p_failed = pytester.makepyfile(
            another_file_name="""
            def test_1(tmp_path):
                assert 0 == 1
        """
        )
        pytester.makepyprojecttoml(
            """
            [tool.pytest.ini_options]
            tmp_path_retention_policy = "none"
        """
        )

        pytester.inline_run(p)
        pytester.inline_run(p_failed)

        root = pytester._test_tmproot
        for child in root.iterdir():
            base_dir = list(child.iterdir())
            # Check the base dir itself is gone without depending on test results
            assert base_dir == []

    def test_retention_count_toml_string_deprecated(self, pytester: Pytester) -> None:
        pytester.maketoml('[pytest]\ntmp_path_retention_count = "2"\n')
        pytester.makepyfile(
            """
            def test_1(tmp_path_factory):
                assert tmp_path_factory._retention_count == 2
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1, warnings=1)
        result.stdout.fnmatch_lines(
            ["*PytestRemovedIn10Warning: tmp_path_retention_count = '2' in TOML*"]
        )

    def test_retention_count_invalid(self, pytester: Pytester) -> None:
        """An invalid count is a usage error, not an internal error."""
        pytester.makeini("[pytest]\ntmp_path_retention_count = abc\n")
        pytester.makepyfile("def test(): pass")

        result = pytester.runpytest()

        assert result.ret == pytest.ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(
            ["*config option 'tmp_path_retention_count' expects an int, got 'abc'"]
        )
        result.stdout.no_fnmatch_line("*INTERNALERROR*")

    @pytest.mark.parametrize("policy", ['"failed"', '"all"'])
    @pytest.mark.parametrize("count", [0, 1, 3])
    def test_retention_count(self, pytester: Pytester, policy, count) -> None:
        p = pytester.makepyfile(
            """
            def test_1(tmp_path):
                assert 0 == 0
        """
        )
        p_failed = pytester.makepyfile(
            another_file_name="""
            def test_1(tmp_path):
                assert 0 == 1
        """
        )

        pytester.makepyprojecttoml(
            f"""
            [tool.pytest.ini_options]
            tmp_path_retention_policy = {policy}
            tmp_path_retention_count = {count}
        """
        )

        pytester.inline_run(p)
        pytester.inline_run(p_failed)
        pytester.inline_run(p)
        pytester.inline_run(p_failed)
        pytester.inline_run(p)
        pytester.inline_run(p_failed)
        pytester.inline_run(p)
        pytester.inline_run(p_failed)

        root = pytester._test_tmproot
        for child in root.iterdir():
            base_dir = filter(lambda x: not x.is_symlink(), child.iterdir())
            assert len(list(base_dir)) == count

    def test_policy_failed_removes_only_passed_dir(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
            def test_1(tmp_path):
                assert 0 == 0
            def test_2(tmp_path):
                assert 0 == 1
        """
        )
        pytester.makepyprojecttoml(
            """
            [tool.pytest.ini_options]
            tmp_path_retention_policy = "failed"
        """
        )

        pytester.inline_run(p)
        root = pytester._test_tmproot

        for child in root.iterdir():
            base_dir = list(
                filter(lambda x: x.is_dir() and not x.is_symlink(), child.iterdir())
            )
            assert len(base_dir) == 1
            test_dir = list(
                filter(
                    lambda x: x.is_dir() and not x.is_symlink(), base_dir[0].iterdir()
                )
            )
            # Check only the failed one remains
            assert len(test_dir) == 1
            assert test_dir[0].name == "test_20"

    def test_policy_failed_removes_basedir_when_all_passed(
        self, pytester: Pytester
    ) -> None:
        p = pytester.makepyfile(
            """
            def test_1(tmp_path):
                assert 0 == 0
        """
        )
        pytester.makepyprojecttoml(
            """
            [tool.pytest.ini_options]
            tmp_path_retention_policy = "failed"
        """
        )

        pytester.inline_run(p)
        root = pytester._test_tmproot
        for child in root.iterdir():
            # This symlink will be deleted by cleanup_numbered_dir **after**
            # the test finishes because it's triggered by atexit.
            # So it has to be ignored here.
            base_dir = filter(lambda x: not x.is_symlink(), child.iterdir())
            # Check the base dir itself is gone
            assert len(list(base_dir)) == 0

    def test_policy_failed_removes_read_only_tmp_path(self, pytester: Pytester) -> None:
        """A passed test's tmp_path is removed even if it has a read-only file,
        which blocks removal on Windows, in a read-only directory, which blocks
        it elsewhere."""
        pytester.makepyfile(
            """
            def test_pass(tmp_path):
                subdir = tmp_path / "subdir"
                subdir.mkdir()
                subdir.joinpath("file.txt").touch(mode=0o400)
                subdir.chmod(0o500)

            # Keeps the base directory from being removed after the session.
            def test_fail(tmp_path):
                assert 0
            """
        )
        pytester.makeini("[pytest]\ntmp_path_retention_policy = failed")

        pytester.inline_run().assertoutcome(passed=1, failed=1)

        remaining = {p.name for p in pytester._test_tmproot.glob("*/pytest-0/test_*0")}
        assert remaining == {"test_fail0"}

    def test_policy_failed_removes_read_only_basetemp(self, pytester: Pytester) -> None:
        """Same as above, for the base directory when all tests passed."""
        pytester.makepyfile(
            """
            def test_pass(tmp_path_factory):
                subdir = tmp_path_factory.mktemp("subdir")
                subdir.joinpath("file.txt").touch(mode=0o400)
                subdir.chmod(0o500)
            """
        )
        pytester.makeini("[pytest]\ntmp_path_retention_policy = failed")

        pytester.inline_run().assertoutcome(passed=1)

        assert not list(pytester._test_tmproot.glob("*/pytest-0"))

    def test_policy_failed_ignores_file_that_cannot_be_removed(
        self, pytester: Pytester
    ) -> None:
        """An open file, which Windows does not remove, neither fails the run nor
        keeps the other files from being removed."""
        pytester.makepyfile(
            """
            def test_pass(tmp_path, request):
                # Closed after the base directory was cleaned up.
                file = open(tmp_path / "a_open.txt", "w", encoding="utf-8")
                request.config.add_cleanup(file.close)
                read_only = tmp_path / "b_read_only.txt"
                read_only.touch()
                read_only.chmod(0o400)
            """
        )
        pytester.makeini("[pytest]\ntmp_path_retention_policy = failed")

        reprec = pytester.inline_run("-Werror")

        reprec.assertoutcome(passed=1)
        assert reprec.ret == 0
        remaining = [p.name for p in pytester._test_tmproot.glob("*/pytest-0/*/*.txt")]
        assert remaining == (["a_open.txt"] if sys.platform == "win32" else [])

    # issue #10502
    def test_policy_failed_removes_dir_when_skipped_from_fixture(
        self, pytester: Pytester
    ) -> None:
        p = pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def fixt(tmp_path):
                pytest.skip()

            def test_fixt(fixt):
                pass
        """
        )
        pytester.makepyprojecttoml(
            """
            [tool.pytest.ini_options]
            tmp_path_retention_policy = "failed"
        """
        )

        pytester.inline_run(p)

        # Check if the whole directory is removed
        root = pytester._test_tmproot
        for child in root.iterdir():
            base_dir = list(child.iterdir())
            assert base_dir == []

    # issue #10502
    def test_policy_all_keeps_dir_when_skipped_from_fixture(
        self, pytester: Pytester
    ) -> None:
        p = pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def fixt(tmp_path):
                pytest.skip()

            def test_fixt(fixt):
                pass
        """
        )
        pytester.makepyprojecttoml(
            """
            [tool.pytest.ini_options]
            tmp_path_retention_policy = "all"
        """
        )
        pytester.inline_run(p)

        # Check if the whole directory is kept
        root = pytester._test_tmproot
        for child in root.iterdir():
            base_dir = list(
                filter(lambda x: x.is_dir() and not x.is_symlink(), child.iterdir())
            )
            assert len(base_dir) == 1
            test_dir = list(
                filter(
                    lambda x: x.is_dir() and not x.is_symlink(), base_dir[0].iterdir()
                )
            )
            assert len(test_dir) == 1


testdata = [
    ("mypath", True),
    ("/mypath1", False),
    ("./mypath1", True),
    ("../mypath3", False),
    ("../../mypath4", False),
    ("mypath5/..", False),
    ("mypath6/../mypath6", True),
    ("mypath7/../mypath7/..", False),
]


@pytest.mark.parametrize("basename, is_ok", testdata)
def test_mktemp(pytester: Pytester, basename: str, is_ok: bool) -> None:
    mytemp = pytester.mkdir("mytemp")
    p = pytester.makepyfile(
        f"""
        def test_abs_path(tmp_path_factory):
            tmp_path_factory.mktemp('{basename}', numbered=False)
        """
    )

    result = pytester.runpytest(p, f"--basetemp={mytemp}")
    if is_ok:
        assert result.ret == 0
        assert mytemp.joinpath(basename).exists()
    else:
        assert result.ret == 1
        result.stdout.fnmatch_lines("*ValueError*")


def test_tmp_path_always_is_realpath(pytester: Pytester, monkeypatch) -> None:
    # the reason why tmp_path should be a realpath is that
    # when you cd to it and do "os.getcwd()" you will anyway
    # get the realpath.  Using the symlinked path can thus
    # easily result in path-inequality
    # XXX if that proves to be a problem, consider using
    # os.environ["PWD"]
    realtemp = pytester.mkdir("myrealtemp")
    linktemp = pytester.path.joinpath("symlinktemp")
    attempt_symlink_to(linktemp, str(realtemp))
    monkeypatch.setenv("PYTEST_DEBUG_TEMPROOT", str(linktemp))
    pytester.makepyfile(
        """
        def test_1(tmp_path):
            assert tmp_path.resolve() == tmp_path
    """
    )
    reprec = pytester.inline_run()
    reprec.assertoutcome(passed=1)


def test_tmp_path_too_long_on_parametrization(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.mark.parametrize("arg", ["1"*1000])
        def test_some(arg, tmp_path):
            tmp_path.joinpath("hello").touch()
    """
    )
    reprec = pytester.inline_run()
    reprec.assertoutcome(passed=1)


def test_tmp_path_factory(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.fixture(scope='session')
        def session_dir(tmp_path_factory):
            return tmp_path_factory.mktemp('data', numbered=False)
        def test_some(session_dir):
            assert session_dir.is_dir()
    """
    )
    reprec = pytester.inline_run()
    reprec.assertoutcome(passed=1)


def test_tmp_path_fallback_tox_env(pytester: Pytester, monkeypatch) -> None:
    """Test that tmp_path works even if environment variables required by getpass
    module are missing (#1010).
    """
    monkeypatch.delenv("USER", raising=False)
    monkeypatch.delenv("USERNAME", raising=False)
    pytester.makepyfile(
        """
        def test_some(tmp_path):
            assert tmp_path.is_dir()
    """
    )
    reprec = pytester.inline_run()
    reprec.assertoutcome(passed=1)


@pytest.fixture
def break_getuser(monkeypatch):
    monkeypatch.setattr("os.getuid", lambda: -1)
    # taken from python 2.7/3.4
    for envvar in ("LOGNAME", "USER", "LNAME", "USERNAME"):
        monkeypatch.delenv(envvar, raising=False)


@pytest.mark.usefixtures("break_getuser")
@pytest.mark.skipif(sys.platform.startswith("win"), reason="no os.getuid on windows")
def test_tmp_path_fallback_uid_not_found(pytester: Pytester) -> None:
    """Test that tmp_path works even if the current process's user id does not
    correspond to a valid user.
    """
    pytester.makepyfile(
        """
        def test_some(tmp_path):
            assert tmp_path.is_dir()
    """
    )
    reprec = pytester.inline_run()
    reprec.assertoutcome(passed=1)


@pytest.mark.usefixtures("break_getuser")
@pytest.mark.skipif(sys.platform.startswith("win"), reason="no os.getuid on windows")
def test_get_user_uid_not_found():
    """Test that get_user() function works even if the current process's
    user id does not correspond to a valid user (e.g. running pytest in a
    Docker container with 'docker run -u'.
    """
    assert get_user() is None


@pytest.mark.skipif(not sys.platform.startswith("win"), reason="win only")
def test_get_user(monkeypatch):
    """Test that get_user() function works even if environment variables
    required by getpass module are missing from the environment on Windows
    (#1010).
    """
    monkeypatch.delenv("USER", raising=False)
    monkeypatch.delenv("USERNAME", raising=False)
    assert get_user() is None


class TestNumberedDir:
    PREFIX = "fun-"

    def test_make(self, tmp_path):
        for i in range(10):
            d = make_numbered_dir(root=tmp_path, prefix=self.PREFIX)
            assert d.name.startswith(self.PREFIX)
            assert d.name.endswith(str(i))

        symlink = tmp_path.joinpath(self.PREFIX + "current")
        if symlink.exists():
            # unix
            assert symlink.is_symlink()
            assert symlink.resolve() == d.resolve()

    def test_cleanup_lock_create(self, tmp_path):
        d = tmp_path.joinpath("test")
        d.mkdir()
        lockfile = create_cleanup_lock(d)
        with pytest.raises(OSError, match=r"cannot create lockfile in .*"):
            create_cleanup_lock(d)

        lockfile.unlink()

    def test_lock_register_cleanup_removal(self, tmp_path: Path) -> None:
        lock = create_cleanup_lock(tmp_path)

        registry: list[Callable[..., None]] = []
        register_cleanup_lock_removal(lock, register=registry.append)

        (cleanup_func,) = registry

        assert lock.is_file()

        cleanup_func(original_pid="intentionally_different")

        assert lock.is_file()

        cleanup_func()

        assert not lock.exists()

        cleanup_func()

        assert not lock.exists()

    def _do_cleanup(self, tmp_path: Path, keep: int = 2) -> None:
        self.test_make(tmp_path)
        cleanup_numbered_dir(
            root=tmp_path,
            prefix=self.PREFIX,
            keep=keep,
            consider_lock_dead_if_created_before=0,
        )

    def test_cleanup_keep(self, tmp_path):
        self._do_cleanup(tmp_path)
        a, b = (x for x in tmp_path.iterdir() if not x.is_symlink())
        print(a, b)

    def test_cleanup_keep_0(self, tmp_path: Path):
        self._do_cleanup(tmp_path, 0)
        dir_num = len(list(tmp_path.iterdir()))
        assert dir_num == 0

    def test_cleanup_locked(self, tmp_path):
        p = make_numbered_dir(root=tmp_path, prefix=self.PREFIX)

        create_cleanup_lock(p)

        assert not pathlib.ensure_deletable(
            p, consider_lock_dead_if_created_before=p.stat().st_mtime - 1
        )
        assert pathlib.ensure_deletable(
            p, consider_lock_dead_if_created_before=p.stat().st_mtime + 1
        )

    def test_cleanup_ignores_symlink(self, tmp_path):
        the_symlink = tmp_path / (self.PREFIX + "current")
        attempt_symlink_to(the_symlink, tmp_path / (self.PREFIX + "5"))
        self._do_cleanup(tmp_path)

    def test_cleanup_dead_symlink_removed_concurrently(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        the_symlink = tmp_path / (self.PREFIX + "current")
        attempt_symlink_to(the_symlink, tmp_path / (self.PREFIX + "5"))
        resolve = Path.resolve

        def resolve_after_concurrent_unlink(path: Path, strict: bool = False) -> Path:
            assert path == the_symlink
            path.unlink()  # another session removes the dead symlink first
            return resolve(path, strict)

        monkeypatch.setattr(Path, "resolve", resolve_after_concurrent_unlink)
        pathlib.cleanup_dead_symlinks(tmp_path)
        assert not the_symlink.is_symlink()

    def test_cleanup_keeps_symlink_that_cannot_be_resolved(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        the_symlink = tmp_path / (self.PREFIX + "current")
        attempt_symlink_to(the_symlink, tmp_path / (self.PREFIX + "5"))
        monkeypatch.setattr(Path, "resolve", _raise_oserror)
        pathlib.cleanup_dead_symlinks(tmp_path)
        assert the_symlink.is_symlink()

    def test_make_locked(self, tmp_path: Path) -> None:
        for i in range(3):
            d, lock = make_locked_numbered_dir(root=tmp_path, prefix=self.PREFIX)
            assert d.name == f"{self.PREFIX}{i}"
            assert lock == get_lock_path(d)
            assert lock.is_file()
        assert not list(tmp_path.glob(f"{self.PREFIX}tmp-*"))

    def test_make_locked_is_never_numbered_without_lock(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """A cleanup by another session must not find the new directory
        numbered but unlocked (#4246)."""
        seen: list[tuple[str, bool]] = []
        rename = Path.rename

        def checking_rename(path: Path, target: Path) -> Path:
            seen.append((target.name, get_lock_path(path).is_file()))
            return rename(path, target)

        monkeypatch.setattr(Path, "rename", checking_rename)
        make_locked_numbered_dir(root=tmp_path, prefix=self.PREFIX)
        assert seen == [(f"{self.PREFIX}0", True)]

    def test_make_locked_skips_taken_number(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """If another session takes the number first, the next one is used."""
        rename = Path.rename

        def racing_rename(path: Path, target: Path) -> Path:
            monkeypatch.setattr(Path, "rename", rename)
            target.mkdir()  # another session got there first
            create_cleanup_lock(target)
            return rename(path, target)

        monkeypatch.setattr(Path, "rename", racing_rename)
        d, _ = make_locked_numbered_dir(root=tmp_path, prefix=self.PREFIX)
        assert d.name == f"{self.PREFIX}1"
        assert get_lock_path(tmp_path / f"{self.PREFIX}0").is_file()

    def test_make_locked_gives_up(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        monkeypatch.setattr(Path, "rename", _raise_oserror)
        with pytest.raises(OSError, match="after 10 tries"):
            make_locked_numbered_dir(root=tmp_path, prefix=self.PREFIX)
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.parametrize("failures", [1, 10])
    def test_make_with_cleanup_retries(
        self, tmp_path: Path, monkeypatch: MonkeyPatch, failures: int
    ) -> None:
        """A new directory taken over by another session's cleanup before it
        was locked is replaced by another one, up to 10 times."""
        attempts = itertools.count()
        real = pathlib.make_locked_numbered_dir

        def flaky(root: Path, prefix: str, mode: int) -> tuple[Path, Path]:
            if next(attempts) < failures:
                raise OSError("taken over")
            return real(root, prefix, mode)

        monkeypatch.setattr(pathlib, "make_locked_numbered_dir", flaky)
        registered: list[object] = []

        def make() -> Path:
            return make_numbered_dir_with_cleanup(
                root=tmp_path,
                prefix=self.PREFIX,
                mode=0o700,
                keep=3,
                lock_timeout=pathlib.LOCK_TIMEOUT,
                register=lambda *args: registered.append(args),
            )

        if failures < 10:
            assert make().name == f"{self.PREFIX}0"
        else:
            with pytest.raises(OSError, match="taken over"):
                make()
            assert registered == []

    @pytest.mark.parametrize("keep", [0, 3])
    def test_cleanup_spares_running_session(self, tmp_path: Path, keep: int) -> None:
        """A session's cleanup must not remove the directory of another session
        that is still running, also when no directories are kept."""
        registered: dict[str, list[tuple[Callable[..., object], tuple[object, ...]]]]
        registered = {}

        def make(name: str) -> Path:
            def register(func: Callable[..., object], *args: object) -> None:
                registered.setdefault(name, []).append((func, args))

            return make_numbered_dir_with_cleanup(
                root=tmp_path,
                prefix=self.PREFIX,
                mode=0o700,
                keep=keep,
                lock_timeout=pathlib.LOCK_TIMEOUT,
                register=register,
            )

        running = make("running")
        (running / "data").write_text("in use", encoding="utf-8")
        finished = [make(f"s{i}") for i in range(4)]
        for func, args in reversed(registered["s0"]):  # s0 finishes
            func(*args)

        assert (running / "data").is_file()
        # The finished session's own directory is not among the 3 newest.
        assert not finished[0].exists()

    def test_removal_accepts_lock(self, tmp_path):
        dir = make_numbered_dir(root=tmp_path, prefix=self.PREFIX)
        create_cleanup_lock(dir)
        maybe_delete_a_numbered_dir(dir)
        assert dir.is_dir()

    def _make_dir_with_file(self, path: Path) -> Path:
        path.joinpath("sub").mkdir(parents=True)
        path.joinpath("sub", "file").write_bytes(b"x")
        return path

    def _cleanup(
        self, root: Path, consider_lock_dead_if_created_before: float = 0
    ) -> None:
        cleanup_numbered_dir(
            root=root,
            prefix=self.PREFIX,
            keep=3,
            consider_lock_dead_if_created_before=consider_lock_dead_if_created_before,
        )

    def _pin_names(self, monkeypatch: MonkeyPatch) -> None:
        """Rename directories to garbage-0, garbage-1 and so on instead of to
        random names, so that the cleanup is the same on every run."""
        numbers = itertools.count()
        monkeypatch.setattr(uuid, "uuid4", lambda: next(numbers))

    def test_cleanup_garbage_race_with_removal(
        self,
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
        recwarn: pytest.WarningsRecorder,
    ) -> None:
        """A cleanup must not make another cleanup of the same root fail.

        rm_rf removes a garbage directory's lock long before its last rmdir, so
        another process cleaning up the same root can find the directory
        unlocked in between. If that process writes into the directory before
        renaming it, the last rmdir fails with "Directory not empty" and rm_rf
        warns.

        The overlap is replayed in one process, in a fixed order: the other
        cleanup runs just before the last rmdir, and the last rmdir is made
        when the other cleanup renames the directory.
        """
        for i in range(4):
            self._make_dir_with_file(tmp_path / f"{self.PREFIX}{i}")
        self._pin_names(monkeypatch)
        real_rmdir = os.rmdir
        real_rename = Path.rename
        held: list[Path] = []
        outcome: list[OSError | None] = []
        other_running: list[None] = []

        def rmdir(path: str, *, dir_fd: int | None = None) -> None:
            if (
                dir_fd is None
                and os.path.basename(path).startswith("garbage-")
                and not held
            ):
                held.append(Path(path))
                other_running.append(None)
                self._cleanup(tmp_path)  # The other process.
                other_running.pop()
                # The held rmdir was made at the other cleanup's rename, and
                # its outcome is checked below.
                return
            real_rmdir(path, dir_fd=dir_fd)

        def rename(path: Path, target: Path) -> Path:
            if other_running and not outcome and path.name == held[0].name:
                outcome.append(_raised(real_rmdir, path))
            return real_rename(path, target)

        monkeypatch.setattr(os, "rmdir", rmdir)
        monkeypatch.setattr(Path, "rename", rename)
        self._cleanup(tmp_path)

        assert [p.name for p in held] == ["garbage-0"]
        assert outcome == [None]
        assert not recwarn.list
        assert sorted(p.name for p in tmp_path.iterdir()) == ["fun-1", "fun-2", "fun-3"]

    def test_cleanup_removes_garbage(
        self,
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
        recwarn: pytest.WarningsRecorder,
    ) -> None:
        """An unlocked garbage directory is taken over by renaming it, with
        nothing written into it first, and removed."""
        for i in range(3):
            self._make_dir_with_file(tmp_path / f"{self.PREFIX}{i}")
        self._make_dir_with_file(tmp_path / "garbage-a")
        self._pin_names(monkeypatch)
        real_rename = Path.rename
        renamed: list[tuple[str, str, list[str]]] = []

        def rename(path: Path, target: Path) -> Path:
            contents = sorted(p.name for p in path.iterdir())
            renamed.append((path.name, target.name, contents))
            return real_rename(path, target)

        monkeypatch.setattr(Path, "rename", rename)
        self._cleanup(tmp_path)

        assert renamed == [("garbage-a", "garbage-0", ["sub"])]
        assert sorted(p.name for p in tmp_path.iterdir()) == ["fun-0", "fun-1", "fun-2"]
        assert not recwarn.list

    def test_cleanup_garbage_locked(
        self,
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
        recwarn: pytest.WarningsRecorder,
    ) -> None:
        """A garbage directory is left alone until its lock is dead."""
        garbage = self._make_dir_with_file(tmp_path / "garbage-a")
        lock = get_lock_path(garbage)
        lock.touch()
        os.utime(lock, (1000, 1000))
        self._pin_names(monkeypatch)

        self._cleanup(tmp_path, consider_lock_dead_if_created_before=1000)
        assert sorted(p.name for p in garbage.iterdir()) == [".lock", "sub"]

        self._cleanup(tmp_path, consider_lock_dead_if_created_before=1001)
        assert list(tmp_path.iterdir()) == []
        assert not recwarn.list

    def test_cleanup_lock_held_while_emptying(
        self,
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
        recwarn: pytest.WarningsRecorder,
    ) -> None:
        """A numbered directory keeps its lock until everything else in it is
        removed, so that no other process can lock it in the meantime (#15435).

        A process that looked the directory up before it was renamed creates
        its lock in the renamed directory. The test creates that lock there
        while the directory is being emptied.
        """
        d = tmp_path / f"{self.PREFIX}0"
        d.mkdir()
        d.joinpath("file").write_bytes(b"x")
        self._pin_names(monkeypatch)
        garbage = tmp_path / "garbage-0"
        real_unlink = os.unlink
        outcomes: list[OSError | None] = []

        def unlink(path: str, *, dir_fd: int | None = None) -> None:
            if os.path.basename(path) == "file":
                outcomes.append(_raised(create_cleanup_lock, garbage))
            real_unlink(path, dir_fd=dir_fd)

        monkeypatch.setattr(os, "unlink", unlink)
        maybe_delete_a_numbered_dir(d)

        assert [str(e) for e in outcomes] == [f"cannot create lockfile in {garbage}"]
        assert list(tmp_path.iterdir()) == []
        assert not recwarn.list

    def test_removal_failure_drops_lock(
        self,
        tmp_path: Path,
        monkeypatch: MonkeyPatch,
        recwarn: pytest.WarningsRecorder,
    ) -> None:
        """If removing the renamed directory raises, its lock is still
        removed, so that a later cleanup can take the directory."""
        d = self._make_dir_with_file(tmp_path / f"{self.PREFIX}0")
        self._pin_names(monkeypatch)
        monkeypatch.setattr(pathlib, "_rm_rf_lock_last", _raise_oserror)

        maybe_delete_a_numbered_dir(d)

        garbage = tmp_path / "garbage-0"
        assert [p.name for p in tmp_path.iterdir()] == ["garbage-0"]
        assert [p.name for p in garbage.iterdir()] == ["sub"]
        assert not recwarn.list


def _raised(func: Callable[..., object], *args: object) -> OSError | None:
    """Call ``func`` and return the OSError it raises, or None if it returns."""
    try:
        func(*args)
    except OSError as e:
        return e
    return None


def _raise_oserror(*args: object, **kwargs: object) -> None:
    raise OSError("simulated failure")


class TestRmRf:
    def test_rm_rf(self, tmp_path):
        adir = tmp_path / "adir"
        adir.mkdir()
        rm_rf(adir)

        assert not adir.exists()

        adir.mkdir()
        afile = adir / "afile"
        afile.write_bytes(b"aa")

        rm_rf(adir)
        assert not adir.exists()

    def test_rm_rf_with_read_only_file(self, tmp_path):
        """Ensure rm_rf can remove directories with read-only files in them (#5524)"""
        fn = tmp_path / "dir/foo.txt"
        fn.parent.mkdir()

        fn.touch()

        self.chmod_r(fn)

        rm_rf(fn.parent)

        assert not fn.parent.is_dir()

    def chmod_r(self, path):
        mode = os.stat(str(path)).st_mode
        os.chmod(str(path), mode & ~stat.S_IWRITE)

    def test_rm_rf_with_read_only_directory(self, tmp_path):
        """Ensure rm_rf can remove read-only directories (#5524)"""
        adir = tmp_path / "dir"
        adir.mkdir()

        (adir / "foo.txt").touch()
        self.chmod_r(adir)

        rm_rf(adir)

        assert not adir.is_dir()

    @pytest.mark.skipif(not hasattr(os, "getuid"), reason="unix permissions")
    def test_rm_rf_with_no_exec_permission_directories(self, tmp_path):
        """Ensure rm_rf can remove directories without S_IXUSR (#7940).

        This is the exact scenario from the original issue: nested directories
        and files with all permissions stripped.
        """
        p = tmp_path / "foo" / "bar" / "baz"
        p.parent.mkdir(parents=True)
        p.touch(mode=0)
        for parent in p.parents:  # pragma: no branch
            if parent == tmp_path:
                break
            parent.chmod(mode=0)

        rm_rf(tmp_path / "foo")

        assert not (tmp_path / "foo").exists()

    def test_rm_rf_does_not_follow_link(self, tmp_path: Path) -> None:
        target = tmp_path / "target"
        target.mkdir()
        (target / "foo.txt").touch()
        link = tmp_path / "link"
        if sys.platform == "win32":
            import _winapi

            _winapi.CreateJunction(str(target), str(link))
        else:
            link.symlink_to(target)

        rm_rf(link, ignore_errors=True)

        assert (target / "foo.txt").is_file()

    def test_on_rm_rf_error(self, tmp_path: Path) -> None:
        adir = tmp_path / "dir"
        adir.mkdir()

        fn = adir / "foo.txt"
        fn.touch()
        self.chmod_r(fn)

        # unknown exception
        with pytest.warns(pytest.PytestWarning):
            exc_info1 = (RuntimeError, RuntimeError(), None)
            on_rm_rf_error(os.unlink, str(fn), exc_info1, start_path=tmp_path)
            assert fn.is_file()

        # we ignore FileNotFoundError
        exc_info2 = (FileNotFoundError, FileNotFoundError(), None)
        assert not on_rm_rf_error(None, str(fn), exc_info2, start_path=tmp_path)

        # unknown function
        with pytest.warns(
            pytest.PytestWarning,
            match=r"^\(rm_rf\) unknown function None when removing .*foo.txt:\n<class 'PermissionError'>: ",
        ):
            exc_info3 = (PermissionError, PermissionError(), None)
            on_rm_rf_error(None, str(fn), exc_info3, start_path=tmp_path)
            assert fn.is_file()

        # os.unlink PermissionError is handled (chmod + retry)
        exc_info5 = PermissionError()
        on_rm_rf_error(os.unlink, str(fn), exc_info5, start_path=tmp_path)
        assert not fn.is_file()

    def test_on_rm_rf_error_os_open_handles_file(self, tmp_path: Path) -> None:
        """os.open PermissionError on a file is handled by fixing
        permissions and removing it (#7940)."""
        adir = tmp_path / "dir"
        adir.mkdir()
        fn = adir / "foo.txt"
        fn.touch()
        self.chmod_r(fn)

        with warnings.catch_warnings(record=True) as w:
            exc_info = PermissionError()
            on_rm_rf_error(os.open, str(fn), exc_info, start_path=tmp_path)
            assert not fn.exists()
            assert not [x.message for x in w]

    @pytest.mark.skipif(not hasattr(os, "getuid"), reason="unix permissions")
    def test_on_rm_rf_error_os_open_handles_directory(self, tmp_path: Path) -> None:
        """os.open PermissionError on a directory is handled by fixing
        permissions and recursively removing it (#7940)."""
        adir = tmp_path / "dir"
        adir.mkdir()
        (adir / "child").mkdir()
        (adir / "child" / "file.txt").touch()
        os.chmod(str(adir), stat.S_IRUSR | stat.S_IWUSR)

        with warnings.catch_warnings(record=True) as w:
            exc_info = PermissionError()
            on_rm_rf_error(os.open, str(adir), exc_info, start_path=tmp_path)
            assert not adir.exists()
            assert not [x.message for x in w]

    @pytest.mark.skipif(not hasattr(os, "getuid"), reason="unix permissions")
    def test_on_rm_rf_error_os_open_parent_perms(self, tmp_path: Path) -> None:
        """When the PermissionError is caused by the *parent* directory lacking
        S_IXUSR, fixing the parent is sufficient even if the child already has
        correct permissions."""
        parent = tmp_path / "parent"
        parent.mkdir()
        child = parent / "child"
        child.mkdir()
        (child / "file.txt").touch()
        # Child has full perms, but parent lacks execute -> os.open(child) fails.
        os.chmod(str(parent), stat.S_IRUSR | stat.S_IWUSR)

        with warnings.catch_warnings(record=True) as w:
            exc_info = PermissionError()
            result = on_rm_rf_error(os.open, str(child), exc_info, start_path=tmp_path)
            assert result is True
            assert not child.exists()
            assert not [x.message for x in w]

    def test_chmod_rwx_returns_false_on_nonexistent_path(self, tmp_path: Path) -> None:
        """_chmod_rwx returns False when the path doesn't exist (OSError)."""
        nonexistent = tmp_path / "does_not_exist"
        assert _chmod_rwx(str(nonexistent)) is False

    def test_chmod_rwx_returns_false_when_chmod_fails(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """_chmod_rwx returns False when os.chmod raises OSError.

        A real FS layout that makes chmod fail while the path remains
        (immutable bit, RO mount, foreign ownership) is not portable in CI,
        so pin this branch with a monkeypatch.
        """
        fn = tmp_path / "file.txt"
        fn.touch(mode=0)  # needs bits so we reach os.chmod
        monkeypatch.setattr(os, "chmod", _raise_oserror)
        assert _chmod_rwx(str(fn)) is False

    def test_chmod_rwx_returns_false_when_already_sufficient(
        self, tmp_path: Path
    ) -> None:
        """_chmod_rwx returns False when permissions are already sufficient."""
        d = tmp_path / "dir"
        d.mkdir(mode=stat.S_IRWXU)
        assert _chmod_rwx(str(d)) is False

        f = tmp_path / "file"
        f.touch(mode=stat.S_IRUSR | stat.S_IWUSR)
        assert _chmod_rwx(str(f)) is False

    def test_on_rm_rf_error_os_open_returns_false_when_chmod_ineffective(
        self, tmp_path: Path
    ) -> None:
        """os.open handler returns False when neither parent nor path chmod
        changes anything (recursion guard)."""
        adir = tmp_path / "dir"
        adir.mkdir(mode=stat.S_IRWXU)
        exc_info = PermissionError()
        result = on_rm_rf_error(os.open, str(adir), exc_info, start_path=tmp_path)
        assert result is False
        assert adir.exists()

    def test_on_rm_rf_error_os_open_unlink_fails(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """os.open handler returns False when chmod succeeds but os.unlink
        still raises OSError (e.g. sandbox or other mechanism)."""
        fn = tmp_path / "stubborn.txt"
        fn.touch(mode=0)

        monkeypatch.setattr(os, "unlink", _raise_oserror)

        exc_info = PermissionError()
        result = on_rm_rf_error(os.open, str(fn), exc_info, start_path=tmp_path)
        assert result is False
        assert fn.exists()

    @pytest.mark.skipif(not hasattr(os, "getuid"), reason="unix permissions")
    def test_on_rm_rf_error_chmod_retry_walks_parents(self, tmp_path: Path) -> None:
        """The os.rmdir/os.unlink handler walks up through multiple parent
        directories to fix permissions before retrying."""
        deep = tmp_path / "a" / "b" / "c"
        deep.mkdir(parents=True)
        fn = deep / "file.txt"
        fn.touch()
        # Remove write from intermediate dirs (keep exec so traversal works,
        # but os.unlink needs write on the parent).
        for parent in fn.parents:  # pragma: no branch
            if parent == tmp_path:
                break
            parent.chmod(
                stat.S_IRUSR
                | stat.S_IXUSR
                | stat.S_IRGRP
                | stat.S_IXGRP
                | stat.S_IROTH
                | stat.S_IXOTH
            )

        exc_info = PermissionError()
        on_rm_rf_error(os.unlink, str(fn), exc_info, start_path=tmp_path)
        assert not fn.exists()

    @pytest.mark.skipif(not hasattr(os, "getuid"), reason="unix permissions")
    def test_rm_rf_empty_dir_under_read_only_parent(self, tmp_path: Path) -> None:
        root = tmp_path / "root"
        parent = root / "parent"
        empty = parent / "empty"
        empty.mkdir(parents=True)
        parent.chmod(0o500)

        try:
            rm_rf(root)
        finally:
            with suppress(FileNotFoundError):
                parent.chmod(0o700)
        assert not root.exists()

    def test_on_rm_rf_error_chmods_empty_dir_parents(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        parent = tmp_path / "parent"
        empty = parent / "empty"
        empty.mkdir(parents=True)
        chmod_paths: list[str] = []

        def record_chmod(path: str) -> bool:
            chmod_paths.append(path)
            return _chmod_rwx(path)

        monkeypatch.setattr(pathlib, "_chmod_rwx", record_chmod)
        assert on_rm_rf_error(
            os.rmdir, str(empty), PermissionError(), start_path=tmp_path
        )
        assert str(parent) in chmod_paths
        assert not empty.exists()

    def test_on_rm_rf_error_does_not_chmod_above_start_path(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """Nothing above start_path is changed if removing start_path itself fails."""
        root = tmp_path / "root"
        root.mkdir()
        chmod_paths: list[str] = []
        monkeypatch.setattr(pathlib, "_chmod_rwx", chmod_paths.append)

        assert on_rm_rf_error(os.rmdir, str(root), PermissionError(), start_path=root)

        assert chmod_paths == [str(root)]
        assert not root.exists()

    @pytest.mark.skipif(not hasattr(os, "getuid"), reason="unix permissions")
    def test_rm_rf_inaccessible_dir_under_read_only_root(self, tmp_path: Path) -> None:
        """The nested rm_rf call can still make the original path writable."""
        root = tmp_path / "root"
        adir = root / "dir"
        adir.mkdir(parents=True)
        (adir / "foo.txt").touch()
        adir.chmod(0)
        root.chmod(0o500)

        try:
            rm_rf(root)
        finally:
            with suppress(FileNotFoundError):
                root.chmod(0o700)
        assert not root.exists()

    def test_on_rm_rf_error_ignore_errors(self, tmp_path: Path) -> None:
        """What cannot be removed is skipped without an error or a warning."""
        adir = tmp_path / "dir"
        adir.mkdir()
        (adir / "foo.txt").touch()

        with warnings.catch_warnings():
            warnings.simplefilter("error")
            for func, exc in (
                (os.unlink, RuntimeError()),
                (None, PermissionError()),
                # Fails again, because the directory is not empty.
                (os.rmdir, PermissionError()),
            ):
                assert not on_rm_rf_error(
                    func, str(adir), exc, start_path=tmp_path, ignore_errors=True
                )
        assert adir.is_dir()

        # Without the flag, the error of the second attempt is raised.
        with pytest.raises(OSError):
            on_rm_rf_error(os.rmdir, str(adir), PermissionError(), start_path=tmp_path)

    def test_on_rm_rf_error_ignore_errors_in_inaccessible_directory(
        self, tmp_path: Path, monkeypatch: MonkeyPatch
    ) -> None:
        """A file that cannot be removed does not keep the other files of a
        directory that had to be made accessible first."""
        adir = tmp_path / "dir"
        adir.mkdir()
        for name in ("a.txt", "b.txt", "c.txt"):
            (adir / name).touch()
        self.chmod_r(adir)
        stuck: list[str] = []
        unlink = os.unlink

        def unlink_all_but_first(path: str, **kwargs: Any) -> None:
            name = os.path.basename(path)
            if not stuck:
                stuck.append(name)
            if name in stuck:
                raise PermissionError(path)
            unlink(path, **kwargs)

        monkeypatch.setattr(os, "unlink", unlink_all_but_first)
        on_rm_rf_error(
            os.scandir,
            str(adir),
            PermissionError(),
            start_path=tmp_path,
            ignore_errors=True,
        )

        assert [p.name for p in adir.iterdir()] == stuck


def attempt_symlink_to(path, to_path):
    """Try to make a symlink from "path" to "to_path", skipping in case this platform
    does not support it or we don't have sufficient privileges (common on Windows)."""
    try:
        Path(path).symlink_to(Path(to_path))
    except OSError:
        pytest.skip("could not create symbolic link")


def test_basetemp_with_read_only_files(pytester: Pytester) -> None:
    """Integration test for #5524"""
    pytester.makepyfile(
        """
        import os
        import stat

        def test(tmp_path):
            fn = tmp_path / 'foo.txt'
            fn.write_text('hello', encoding='utf-8')
            mode = os.stat(str(fn)).st_mode
            os.chmod(str(fn), mode & ~stat.S_IREAD)
    """
    )
    result = pytester.runpytest("--basetemp=tmp")
    assert result.ret == 0
    # running a second time and ensure we don't crash
    result = pytester.runpytest("--basetemp=tmp")
    assert result.ret == 0


def test_tmp_path_factory_handles_invalid_dir_characters(
    tmp_path_factory: TempPathFactory, monkeypatch: MonkeyPatch
) -> None:
    monkeypatch.setattr("getpass.getuser", lambda: "os/<:*?;>agnostic")
    # _basetemp / _given_basetemp are cached / set in parallel runs, patch them
    monkeypatch.setattr(tmp_path_factory, "_basetemp", None)
    monkeypatch.setattr(tmp_path_factory, "_given_basetemp", None)
    p = tmp_path_factory.getbasetemp()
    assert "pytest-of-unknown" in str(p)


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="checks unix permissions")
def test_tmp_path_factory_create_directory_with_safe_permissions(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Verify that pytest creates directories under /tmp with private permissions."""
    # Use the test's tmp_path as the system temproot (/tmp).
    monkeypatch.setenv("PYTEST_DEBUG_TEMPROOT", str(tmp_path))
    tmp_factory = TempPathFactory(None, 3, "all", lambda *args: None, _ispytest=True)
    basetemp = tmp_factory.getbasetemp()

    # No world-readable permissions.
    assert (basetemp.stat().st_mode & 0o077) == 0
    # Parent too (pytest-of-foo).
    assert (basetemp.parent.stat().st_mode & 0o077) == 0


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="checks unix permissions")
def test_tmp_path_factory_fixes_up_world_readable_permissions(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Verify that if a /tmp/pytest-of-foo directory already exists with
    world-readable permissions, it is fixed.

    pytest used to mkdir with such permissions, that's why we fix it up.
    """
    # Use the test's tmp_path as the system temproot (/tmp).
    monkeypatch.setenv("PYTEST_DEBUG_TEMPROOT", str(tmp_path))
    tmp_factory = TempPathFactory(None, 3, "all", lambda *args: None, _ispytest=True)
    basetemp = tmp_factory.getbasetemp()

    # Before - simulate bad perms.
    os.chmod(basetemp.parent, 0o777)
    assert (basetemp.parent.stat().st_mode & 0o077) != 0

    tmp_factory = TempPathFactory(None, 3, "all", lambda *args: None, _ispytest=True)
    basetemp = tmp_factory.getbasetemp()

    # After - fixed.
    assert (basetemp.parent.stat().st_mode & 0o077) == 0


@pytest.mark.skipif(
    not hasattr(os, "getuid") or os.stat not in os.supports_follow_symlinks,
    reason="checks unix permissions and symlinks",
)
def test_tmp_path_factory_doesnt_follow_symlinks(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Verify that if a /tmp/pytest-of-foo directory is a symbolic link,
    it is rejected (#13669, CVE-2025-71176)."""
    attacker_controlled = tmp_path / "attacker_controlled"
    attacker_controlled.mkdir()

    # Use the test's tmp_path as the system temproot (/tmp).
    monkeypatch.setenv("PYTEST_DEBUG_TEMPROOT", str(tmp_path))

    # First just get the pytest-of-user path.
    tmp_factory = TempPathFactory(None, 3, "all", lambda *args: None, _ispytest=True)
    pytest_of_user = tmp_factory.getbasetemp().parent
    # Just for safety in the test, before we nuke it.
    assert "pytest-of-" in str(pytest_of_user)
    shutil.rmtree(pytest_of_user)

    pytest_of_user.symlink_to(attacker_controlled)

    # This now tries to use the directory when it's a symlink.
    tmp_factory = TempPathFactory(None, 3, "all", lambda *args: None, _ispytest=True)
    with pytest.raises(OSError, match=r"temporary directory .* is a symbolic link"):
        tmp_factory.getbasetemp()


def test_get_user_handles_getpass_oserror(monkeypatch: MonkeyPatch) -> None:
    """Regression test: get_user() should return None when getpass.getuser()
    raises OSError (Python 3.13+ behavior, #13835)."""
    import getpass

    def _raise_oserror():
        raise OSError("No username set in the environment")

    monkeypatch.setattr(getpass, "getuser", _raise_oserror)
    assert get_user() is None


def test_tmp_path_retention_policy_invalid(pytester: Pytester) -> None:
    """An invalid tmp_path_retention_policy fails with a clean usage error."""
    pytester.makepyprojecttoml(
        """
        [tool.pytest]
        tmp_path_retention_policy = "compress"
        """
    )
    pytester.makepyfile("def test(): pass")
    result = pytester.runpytest()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(
        [
            "*ERROR: *config option 'tmp_path_retention_policy' expects one of "
            "'all' | 'failed' | 'none', got 'compress'"
        ]
    )

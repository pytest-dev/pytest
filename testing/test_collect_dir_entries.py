from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field
import os
from pathlib import Path
import sys
from types import SimpleNamespace

from _pytest.main import _classify_dir_entry
from _pytest.main import _collect_dir_entries
from _pytest.pytester import Pytester
import pytest


@dataclass
class FakeEntry:
    path: str
    kind: str | None = None
    error: OSError | None = None

    def _is(self, kind: str) -> bool:
        if self.error:
            raise self.error
        return self.kind == kind

    def is_dir(self) -> bool:
        return self._is("dir")

    def is_file(self) -> bool:
        return self._is("file")


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        (FakeEntry("/a", "dir"), "dir"),
        (FakeEntry("/a", "file"), "file"),
        (FakeEntry("/a", None), None),
        (FakeEntry("/a", error=PermissionError(13, "denied")), "dir"),
    ],
)
def test_classify(entry: FakeEntry, expected: str | None) -> None:
    assert _classify_dir_entry(entry) == expected


def test_classify_reraises_other_errors() -> None:
    with pytest.raises(OSError, match="boom"):
        _classify_dir_entry(FakeEntry("/a", error=OSError("boom")))


@dataclass
class FakeHooks:
    ignored: set[Path]
    calls: list[tuple[str, Path]] = field(default_factory=list)

    def pytest_ignore_collect(self, collection_path: Path, config: object) -> bool:
        return collection_path in self.ignored

    def pytest_collect_directory(self, path: Path, parent: object) -> str:
        self.calls.append(("dir", path))
        return f"dir:{path.name}"

    def pytest_collect_file(self, file_path: Path, parent: object) -> list[str]:
        self.calls.append(("file", file_path))
        return [f"file:{file_path.name}"]


def make_collector(ignored: set[Path]) -> SimpleNamespace:
    session = SimpleNamespace(isinitpath=lambda path, with_parents=False: False)
    return SimpleNamespace(session=session, config=None, ihook=FakeHooks(ignored))


def test_unreadable_entry_is_ignorable_and_does_not_break_siblings() -> None:
    entries = [
        FakeEntry("/p/denied", error=PermissionError(13, "denied")),
        FakeEntry("/p/fifo", None),
        FakeEntry("/p/ok", "dir"),
        FakeEntry("/p/test_x.py", "file"),
    ]
    collector = make_collector(ignored={Path("/p/denied")})
    collected: list[object] = list(_collect_dir_entries(collector, entries))  # type: ignore[arg-type]
    assert collected == ["dir:ok", "file:test_x.py"]


def test_unreadable_entry_not_ignored_is_collected_as_directory() -> None:
    entries = [FakeEntry("/p/denied", error=PermissionError(13, "denied"))]
    collector = make_collector(ignored=set())
    collected: list[object] = list(_collect_dir_entries(collector, entries))  # type: ignore[arg-type]
    assert collected == ["dir:denied"]


@pytest.mark.skipif(
    sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX non-root"
)
@pytest.mark.parametrize("ignore", [True, False])
def test_symlink_into_unsearchable_dir(pytester: Pytester, ignore: bool) -> None:
    """#9089: a symlink into a directory we cannot search."""
    pytester.makepyfile(test_ok="def test_a(): pass")
    outer = pytester.mkdir("outer")
    target = outer / "inner"
    target.mkdir()
    pytester.path.joinpath("link").symlink_to(target)
    outer.chmod(0o000)
    try:
        args = ["--ignore=outer"] + (["--ignore=link"] if ignore else [])
        result = pytester.runpytest(*args)
    finally:
        outer.chmod(0o755)
    if ignore:
        result.assert_outcomes(passed=1)
    else:
        result.assert_outcomes(errors=1)
        result.stdout.fnmatch_lines(["ERROR link - PermissionError*"])

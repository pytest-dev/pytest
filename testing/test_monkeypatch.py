# mypy: allow-untyped-defs
from __future__ import annotations

from collections.abc import Generator
import enum
import os
from pathlib import Path
import re
import sys
import textwrap
import types
from types import MappingProxyType
from typing import Any
from typing import Literal
from unittest.mock import create_autospec
from unittest.mock import MagicMock
import warnings

from _pytest.monkeypatch import MonkeyPatch
from _pytest.pytester import Pytester
import pytest


@pytest.fixture
def mp() -> Generator[MonkeyPatch]:
    cwd = os.getcwd()
    sys_path = list(sys.path)
    yield MonkeyPatch()
    sys.path[:] = sys_path
    os.chdir(cwd)


def test_setattr() -> None:
    class A:
        x = 1

    monkeypatch = MonkeyPatch()
    with pytest.raises(AttributeError):
        monkeypatch.setattr(A, "notexists", 2)
    monkeypatch.setattr(A, "y", 2, raising=False)
    assert A.y == 2  # type: ignore
    monkeypatch.undo()
    assert not hasattr(A, "y")

    monkeypatch = MonkeyPatch()
    monkeypatch.setattr(A, "x", 2)
    assert A.x == 2
    monkeypatch.setattr(A, "x", 3)
    assert A.x == 3
    monkeypatch.undo()
    assert A.x == 1

    A.x = 5
    monkeypatch.undo()  # double-undo makes no modification
    assert A.x == 5

    with pytest.raises(TypeError):
        monkeypatch.setattr(A, "y")  # type: ignore[call-overload]


class TestSetattrWithImportPath:
    def test_string_expression(self, monkeypatch: MonkeyPatch) -> None:
        with monkeypatch.context() as mp:
            mp.setattr("os.path.abspath", lambda x: "hello2")
            assert os.path.abspath("123") == "hello2"

    def test_string_expression_class(self, monkeypatch: MonkeyPatch) -> None:
        with monkeypatch.context() as mp:
            mp.setattr("_pytest.config.Config", 42)
            import _pytest

            assert _pytest.config.Config == 42  # type: ignore

    def test_unicode_string(self, monkeypatch: MonkeyPatch) -> None:
        with monkeypatch.context() as mp:
            mp.setattr("_pytest.config.Config", 42)
            import _pytest

            assert _pytest.config.Config == 42  # type: ignore
            mp.delattr("_pytest.config.Config")

    def test_wrong_target(self, monkeypatch: MonkeyPatch) -> None:
        with pytest.raises(TypeError):
            monkeypatch.setattr(None, None)  # type: ignore[call-overload]

    def test_unknown_import(self, monkeypatch: MonkeyPatch) -> None:
        with pytest.raises(ImportError):
            monkeypatch.setattr("unkn123.classx", None)

    def test_unknown_attr(self, monkeypatch: MonkeyPatch) -> None:
        with pytest.raises(AttributeError):
            monkeypatch.setattr("os.path.qweqwe", None)

    def test_unknown_attr_non_raising(self, monkeypatch: MonkeyPatch) -> None:
        # https://github.com/pytest-dev/pytest/issues/746
        with monkeypatch.context() as mp:
            mp.setattr("os.path.qweqwe", 42, raising=False)
            assert os.path.qweqwe == 42  # type: ignore

    def test_setattr_failure_does_not_corrupt_undo(
        self, monkeypatch: MonkeyPatch
    ) -> None:
        """If setattr() raises (e.g. target doesn't support attribute
        setting), the undo stack should not contain a stale entry that
        crashes during teardown (#14161)."""

        class Immutable:
            __slots__ = ()

        target = Immutable()
        with pytest.raises(AttributeError):
            monkeypatch.setattr(target, "x", 42, raising=False)
        # undo() must not raise — no entry should be on the undo stack.
        monkeypatch.undo()

    def test_delattr(self, monkeypatch: MonkeyPatch) -> None:
        with monkeypatch.context() as mp:
            mp.delattr("os.path.abspath")
            assert not hasattr(os.path, "abspath")
            mp.undo()
            assert os.path.abspath  # type:ignore[truthy-function]


def test_delattr() -> None:
    class A:
        x = 1

    monkeypatch = MonkeyPatch()
    monkeypatch.delattr(A, "x")
    assert not hasattr(A, "x")
    monkeypatch.undo()
    assert A.x == 1

    monkeypatch = MonkeyPatch()
    monkeypatch.delattr(A, "x")
    with pytest.raises(AttributeError):
        monkeypatch.delattr(A, "y")
    monkeypatch.delattr(A, "y", raising=False)
    monkeypatch.setattr(A, "x", 5, raising=False)
    assert A.x == 5
    monkeypatch.undo()
    assert A.x == 1


def test_setitem() -> None:
    d = {"x": 1}
    monkeypatch = MonkeyPatch()
    monkeypatch.setitem(d, "x", 2)
    monkeypatch.setitem(d, "y", 1700)
    monkeypatch.setitem(d, "y", 1700)
    assert d["x"] == 2
    assert d["y"] == 1700
    monkeypatch.setitem(d, "x", 3)
    assert d["x"] == 3
    monkeypatch.undo()
    assert d["x"] == 1
    assert "y" not in d
    d["x"] = 5
    monkeypatch.undo()
    assert d["x"] == 5


def test_setitem_deleted_meanwhile() -> None:
    d: dict[str, object] = {}
    monkeypatch = MonkeyPatch()
    monkeypatch.setitem(d, "x", 2)
    del d["x"]
    monkeypatch.undo()
    assert not d


@pytest.mark.parametrize("before", [True, False])
def test_setenv_deleted_meanwhile(before: bool) -> None:
    key = "qwpeoip123"
    if before:
        os.environ[key] = "world"
    monkeypatch = MonkeyPatch()
    monkeypatch.setenv(key, "hello")
    del os.environ[key]
    monkeypatch.undo()
    if before:
        assert os.environ[key] == "world"
        del os.environ[key]
    else:
        assert key not in os.environ


def test_delitem() -> None:
    d: dict[str, object] = {"x": 1}
    monkeypatch = MonkeyPatch()
    monkeypatch.delitem(d, "x")
    assert "x" not in d
    monkeypatch.delitem(d, "y", raising=False)
    with pytest.raises(KeyError):
        monkeypatch.delitem(d, "y")
    assert not d
    monkeypatch.setitem(d, "y", 1700)
    assert d["y"] == 1700
    d["hello"] = "world"
    monkeypatch.setitem(d, "x", 1500)
    assert d["x"] == 1500
    monkeypatch.undo()
    assert d == {"hello": "world", "x": 1}


def test_failed_delattr(monkeypatch: MonkeyPatch) -> None:
    """If delattr() raises, no stale undo entry should be recorded (#14909)."""

    class A:
        __slots__ = ()
        x = 1

    a = A()
    with pytest.raises(AttributeError):
        monkeypatch.delattr(a, "x")
    assert a.x == 1
    # undo() must not raise — no entry should be on the undo stack.
    monkeypatch.undo()


def test_failed_setitem(monkeypatch: MonkeyPatch) -> None:
    """If setitem() raises, no stale undo entry should be recorded (#14909)."""
    mapping = MappingProxyType({"x": 1})
    with pytest.raises(TypeError):
        monkeypatch.setitem(mapping, "x", 2)
    assert mapping["x"] == 1
    # undo() must not raise — no entry should be on the undo stack.
    monkeypatch.undo()


def test_failed_delitem(monkeypatch: MonkeyPatch) -> None:
    """If delitem() raises, no stale undo entry should be recorded (#14909)."""
    mapping = MappingProxyType({"x": 1})
    with pytest.raises(TypeError):
        monkeypatch.delitem(mapping, "x")
    assert mapping["x"] == 1
    # undo() must not raise — no entry should be on the undo stack.
    monkeypatch.undo()


def test_setitem_delitem_oldval_captured_before_mutation(
    monkeypatch: MonkeyPatch,
) -> None:
    """For setitem/delitem the old value must be captured *before* the
    mutation so undo() restores the correct value (#14909). This case
    exercises both the capture-before line and the append-after line in
    the success path (no exception), so codecov patch coverage for the
    new lines stays 100% even when the surrounding pytest suite changes.
    """
    inner: dict[str, int] = {"x": 1, "y": 2}
    monkeypatch.setitem(inner, "x", 99)
    monkeypatch.delitem(inner, "y")
    monkeypatch.undo()
    assert inner == {"x": 1, "y": 2}


def test_setenv() -> None:
    monkeypatch = MonkeyPatch()
    with pytest.warns(pytest.PytestWarning):
        monkeypatch.setenv("XYZ123", 2)  # type: ignore[arg-type]
    import os

    assert os.environ["XYZ123"] == "2"
    monkeypatch.undo()
    assert "XYZ123" not in os.environ


def test_delenv() -> None:
    name = "xyz1234"
    assert name not in os.environ
    monkeypatch = MonkeyPatch()
    with pytest.raises(KeyError):
        monkeypatch.delenv(name, raising=True)
    monkeypatch.delenv(name, raising=False)
    monkeypatch.undo()
    os.environ[name] = "1"
    try:
        monkeypatch = MonkeyPatch()
        monkeypatch.delenv(name)
        assert name not in os.environ
        monkeypatch.setenv(name, "3")
        assert os.environ[name] == "3"
        monkeypatch.undo()
        assert os.environ[name] == "1"
    finally:
        if name in os.environ:
            del os.environ[name]


class TestEnvironWarnings:
    """
    os.environ keys and values should be native strings, otherwise it will cause problems with other modules (notably
    subprocess). On Python 2 os.environ accepts anything without complaining, while Python 3 does the right thing
    and raises an error.
    """

    VAR_NAME = "PYTEST_INTERNAL_MY_VAR"

    def test_setenv_non_str_warning(self, monkeypatch: MonkeyPatch) -> None:
        value = 2
        msg = (
            "Value of environment variable PYTEST_INTERNAL_MY_VAR type should be str, "
            "but got 2 (type: int); converted to str implicitly"
        )
        with pytest.warns(pytest.PytestWarning, match=re.escape(msg)):
            monkeypatch.setenv(str(self.VAR_NAME), value)  # type: ignore[arg-type]


def test_setenv_prepend() -> None:
    import os

    monkeypatch = MonkeyPatch()
    monkeypatch.setenv("XYZ123", "2", prepend="-")
    monkeypatch.setenv("XYZ123", "3", prepend="-")
    assert os.environ["XYZ123"] == "3-2"
    monkeypatch.undo()
    assert "XYZ123" not in os.environ


def test_setenv_prepend_empty_existing_warns() -> None:
    import os

    monkeypatch = MonkeyPatch()
    monkeypatch.setenv("XYZ123", "")
    with pytest.warns(pytest.PytestWarning, match="XYZ123 is set but empty"):
        monkeypatch.setenv("XYZ123", "2", prepend="-")
    assert os.environ["XYZ123"] == "2-"
    monkeypatch.undo()
    assert "XYZ123" not in os.environ


@pytest.mark.parametrize(("empty", "expected"), [("keep", "2-"), ("skip", "2")])
def test_setenv_prepend_empty_existing_explicit(
    empty: Literal["keep", "skip"], expected: str
) -> None:
    import os

    monkeypatch = MonkeyPatch()
    monkeypatch.setenv("XYZ123", "")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        monkeypatch.setenv("XYZ123", "2", prepend="-", empty=empty)
    assert os.environ["XYZ123"] == expected
    monkeypatch.undo()
    assert "XYZ123" not in os.environ


@pytest.mark.parametrize("empty", [None, "keep", "skip"])
def test_setenv_prepend_unset(empty: Literal["keep", "skip"] | None) -> None:
    import os

    monkeypatch = MonkeyPatch()
    monkeypatch.delenv("XYZ123", raising=False)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        monkeypatch.setenv("XYZ123", "2", prepend="-", empty=empty)
    assert os.environ["XYZ123"] == "2"
    monkeypatch.undo()
    assert "XYZ123" not in os.environ


def test_setenv_invalid_empty() -> None:
    monkeypatch = MonkeyPatch()
    with pytest.raises(ValueError, match="empty must be"):
        monkeypatch.setenv("XYZ123", "2", prepend="-", empty="drop")  # type: ignore[arg-type]


def test_monkeypatch_plugin(pytester: Pytester) -> None:
    reprec = pytester.inline_runsource(
        """
        def test_method(monkeypatch):
            assert monkeypatch.__class__.__name__ == "MonkeyPatch"
    """
    )
    res = reprec.countoutcomes()
    assert tuple(res) == (1, 0, 0), res


def test_syspath_prepend(mp: MonkeyPatch) -> None:
    old = list(sys.path)
    mp.syspath_prepend("world")
    mp.syspath_prepend("hello")
    assert sys.path[0] == "hello"
    assert sys.path[1] == "world"
    mp.undo()
    assert sys.path == old
    mp.undo()
    assert sys.path == old


def test_syspath_prepend_double_undo(mp: MonkeyPatch) -> None:
    old_syspath = sys.path[:]
    try:
        mp.syspath_prepend("hello world")
        mp.undo()
        sys.path.append("more hello world")
        mp.undo()
        assert sys.path[-1] == "more hello world"
    finally:
        sys.path[:] = old_syspath


def test_chdir_with_path_local(mp: MonkeyPatch, tmp_path: Path) -> None:
    mp.chdir(tmp_path)
    assert os.getcwd() == str(tmp_path)


def test_chdir_with_str(mp: MonkeyPatch, tmp_path: Path) -> None:
    mp.chdir(str(tmp_path))
    assert os.getcwd() == str(tmp_path)


def test_chdir_undo(mp: MonkeyPatch, tmp_path: Path) -> None:
    cwd = os.getcwd()
    mp.chdir(tmp_path)
    mp.undo()
    assert os.getcwd() == cwd


def test_chdir_double_undo(mp: MonkeyPatch, tmp_path: Path) -> None:
    mp.chdir(str(tmp_path))
    mp.undo()
    os.chdir(tmp_path)
    mp.undo()
    assert os.getcwd() == str(tmp_path)


def test_issue185_time_breaks(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import time
        def test_m(monkeypatch):
            def f():
                raise Exception
            monkeypatch.setattr(time, "time", f)
    """
    )
    result = pytester.runpytest()
    result.stdout.fnmatch_lines(
        """
        *1 passed*
    """
    )


def test_importerror(pytester: Pytester) -> None:
    p = pytester.mkpydir("package")
    p.joinpath("a.py").write_text(
        textwrap.dedent(
            """\
        import doesnotexist

        x = 1
    """
        ),
        encoding="utf-8",
    )
    pytester.path.joinpath("test_importerror.py").write_text(
        textwrap.dedent(
            """\
        def test_importerror(monkeypatch):
            monkeypatch.setattr('package.a.x', 2)
    """
        ),
        encoding="utf-8",
    )
    result = pytester.runpytest()
    result.stdout.fnmatch_lines(
        """
        *import error in package.a: No module named 'doesnotexist'*
    """
    )


class Sample:
    @staticmethod
    def hello() -> bool:
        return True


class SampleInherit(Sample):
    pass


@pytest.mark.parametrize(
    "Sample",
    [Sample, SampleInherit],
    ids=["new", "new-inherit"],
)
def test_issue156_undo_staticmethod(Sample: type[Sample]) -> None:
    monkeypatch = MonkeyPatch()

    monkeypatch.setattr(Sample, "hello", None)
    assert Sample.hello is None

    monkeypatch.undo()  # type: ignore[unreachable]
    assert Sample.hello()


def test_undo_class_descriptors_delattr() -> None:
    class SampleParent:
        @classmethod
        def hello(_cls):
            pass

        @staticmethod
        def world():
            pass

    class SampleChild(SampleParent):
        pass

    monkeypatch = MonkeyPatch()

    original_hello = SampleChild.hello
    original_world = SampleChild.world
    monkeypatch.delattr(SampleParent, "hello")
    monkeypatch.delattr(SampleParent, "world")
    assert getattr(SampleParent, "hello", None) is None
    assert getattr(SampleParent, "world", None) is None

    monkeypatch.undo()
    assert original_hello == SampleChild.hello
    assert original_world == SampleChild.world


def test_undo_inherited_attribute_on_instance() -> None:
    """Undo must not leave an inherited attribute behind in the instance dict.

    See #10644.
    """

    class Parent:
        x = 1

    class Child(Parent):
        pass

    obj = Child()
    monkeypatch = MonkeyPatch()

    monkeypatch.setattr(obj, "x", 2)
    assert obj.x == 2
    assert vars(obj)["x"] == 2

    monkeypatch.undo()
    assert obj.x == 1
    assert "x" not in vars(obj)


def test_undo_inherited_non_data_descriptor_on_instance() -> None:
    """Undo must not freeze a descriptor which resolves dynamically.

    See #10644.
    """

    class Dynamic:
        def __init__(self) -> None:
            self.calls = 0

        def __get__(self, instance: object, owner: type | None = None) -> int:
            self.calls += 1
            return self.calls

    class Sample:
        value = Dynamic()

    obj = Sample()
    first, second = obj.value, obj.value
    assert first != second

    monkeypatch = MonkeyPatch()
    monkeypatch.setattr(obj, "value", -1)
    assert obj.value == -1

    monkeypatch.undo()
    assert "value" not in vars(obj)
    third, fourth = obj.value, obj.value
    assert third != fourth


def test_undo_inherited_method_on_instance() -> None:
    """Patching a method on an instance must not leave a bound method behind."""

    class Sample:
        def hello(self) -> str:
            return "hello"

    obj = Sample()
    monkeypatch = MonkeyPatch()

    monkeypatch.setattr(obj, "hello", lambda: "patched")
    assert obj.hello() == "patched"

    monkeypatch.undo()
    assert obj.hello() == "hello"
    assert "hello" not in vars(obj)


def test_undo_own_attribute_on_instance() -> None:
    """An attribute owned by the instance is still restored to its old value."""

    class Sample:
        x = "class"

        def __init__(self) -> None:
            self.x = "instance"

    obj = Sample()
    monkeypatch = MonkeyPatch()

    monkeypatch.setattr(obj, "x", "patched")
    assert obj.x == "patched"

    monkeypatch.undo()
    assert vars(obj)["x"] == "instance"


def test_undo_data_descriptor_on_instance() -> None:
    """A data descriptor owns the attribute, so the old value is set back through it."""

    class Sample:
        def __init__(self) -> None:
            self._x = 1

        @property
        def x(self) -> int:
            return self._x

        @x.setter
        def x(self, value: int) -> None:
            self._x = value

    obj = Sample()
    monkeypatch = MonkeyPatch()

    monkeypatch.setattr(obj, "x", 2)
    assert obj.x == 2

    monkeypatch.undo()
    assert obj.x == 1
    assert "x" not in vars(obj)


def test_undo_slot_attribute_on_instance() -> None:
    """Slot descriptors are data descriptors, so undo restores the slot value."""

    class Sample:
        __slots__ = ("x",)

        def __init__(self) -> None:
            self.x = 1

    obj = Sample()
    monkeypatch = MonkeyPatch()

    monkeypatch.setattr(obj, "x", 2)
    assert obj.x == 2

    monkeypatch.undo()
    assert obj.x == 1


class _StoreProxy:
    """Keeps attributes in a private mapping instead of ``__dict__``."""

    _data: dict[str, object]

    def __init__(self) -> None:
        object.__setattr__(self, "_data", {"debug": False})

    def __getattr__(self, name: str) -> object:
        try:
            return self._data[name]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name: str, value: object) -> None:
        self._data[name] = value


def test_undo_attribute_stored_outside_instance_dict() -> None:
    """Undo restores an attribute that a custom ``__setattr__`` stores elsewhere (#15099)."""
    config = _StoreProxy()
    with pytest.raises(AttributeError):
        config.missing  # noqa: B018
    monkeypatch = MonkeyPatch()
    monkeypatch.setattr(config, "debug", True)
    assert config.debug is True
    assert "debug" not in vars(config)
    monkeypatch.undo()
    assert config.debug is False


def test_undo_custom_setattr_writes_old_value_back() -> None:
    """We cannot know what a custom ``__setattr__`` does with the value, so undo
    writes the old one back through it, even if that leaves an instance entry."""

    class Mirrored:
        def __init__(self) -> None:
            object.__setattr__(self, "seen", {})

        def meth(self) -> str:
            return "orig"

        def __setattr__(self, name: str, value: object) -> None:
            self.seen[name] = value  # type: ignore[attr-defined]
            super().__setattr__(name, value)

    obj = Mirrored()
    original = obj.meth
    with MonkeyPatch.context() as mp:
        mp.setattr(obj, "meth", lambda: "patched")
        assert obj.meth() == "patched"
    assert obj.meth() == "orig"
    assert vars(obj)["seen"] == {"meth": original}
    assert vars(obj)["meth"] == original


@pytest.mark.parametrize("raising", [True, False])
def test_undo_dynamic_module_setting(raising: bool) -> None:
    settings: dict[str, object] = {"enabled": True}

    class BackendModule(types.ModuleType):
        inherited = "inherited"

        def __getattr__(self, name: str) -> object:
            return settings[name]

        def __setattr__(self, name: str, value: object) -> None:
            if name in settings:
                settings[name] = value
            else:
                super().__setattr__(name, value)

    backend = BackendModule("backend")
    with MonkeyPatch.context() as mp:
        mp.setattr(backend, "enabled", False, raising=raising)
        mp.setattr(backend, "inherited", "patched", raising=raising)
        assert backend.enabled is False
        assert backend.inherited == "patched"
    assert settings == {"enabled": True}
    assert "enabled" not in vars(backend)
    assert backend.inherited == "inherited"


@pytest.mark.parametrize("raising", [True, False])
@pytest.mark.parametrize("replacement", [object(), MagicMock()], ids=["object", "mock"])
def test_undo_mock_child(raising: bool, replacement: object) -> None:
    """The children of a mock are not stored in its ``__dict__`` (#15287)."""
    target = MagicMock()
    original = target.connect
    with MonkeyPatch.context() as mp:
        mp.setattr(target, "connect", object(), raising=raising)
        mp.setattr(target, "connect", replacement, raising=raising)
        assert target.connect is replacement
    assert target.connect is original


def test_undo_autospec_method() -> None:
    class Service:
        def get(self) -> int:
            raise NotImplementedError

    mock = create_autospec(Service, instance=True)
    original = mock.get
    with MonkeyPatch.context() as mp:
        mp.setattr(mock, "get", lambda: 2)
        assert mock.get() == 2
    assert mock.get is original


def test_undo_getattr_with_stock_setattr_is_not_frozen() -> None:
    class Defaults:
        def __getattr__(self, name: str) -> object:
            return object()

    obj = Defaults()
    with MonkeyPatch.context() as mp:
        mp.setattr(obj, "x", 2)
        assert obj.x == 2
    assert vars(obj) == {}
    assert obj.x is not obj.x


def test_undo_stock_setattr_with_unreliable_dict() -> None:
    """``__dict__`` might be overridden, and not be what ``setattr`` writes to."""

    class Lying:
        x = 1

        @property
        def __dict__(self):  # type: ignore[override]
            return {}

    obj = Lying()
    obj.x = 2
    assert vars(obj) == {}
    with MonkeyPatch.context() as mp:
        mp.setattr(obj, "x", 3)
        assert obj.x == 3
    assert obj.x == 2


def test_undo_module_getattr_attribute() -> None:
    """A PEP 562 module ``__getattr__`` attribute must not get frozen into the
    module ``__dict__``."""
    mod = types.ModuleType("dynamic_mod")

    def module_getattr(name: str) -> int:
        if name == "dyn":
            return 5
        raise AttributeError(name)

    mod.__getattr__ = module_getattr  # type: ignore[method-assign]
    with pytest.raises(AttributeError):
        mod.missing  # noqa: B018
    monkeypatch = MonkeyPatch()
    monkeypatch.setattr(mod, "dyn", 7)
    assert mod.dyn == 7
    monkeypatch.undo()
    assert "dyn" not in vars(mod)
    assert mod.dyn == 5


@pytest.mark.parametrize("kind", ["class", "instance", "module"])
def test_undo_target_already_deleted(kind: str) -> None:
    """Code under test may delete the attribute which we added (#15402)."""

    class Parent:
        foo = "real"

    class Child(Parent):
        pass

    target: Any
    if kind == "class":
        target = Child
    elif kind == "instance":
        target = Child()
    else:
        target = types.ModuleType("dynamic_mod")
        target.__getattr__ = lambda name: "real"

    with MonkeyPatch.context() as mp:
        mp.setattr(target, "foo", "patched")
        del target.foo
    assert target.foo == "real"
    assert "foo" not in vars(target)


@pytest.mark.parametrize("raising", [True, False])
def test_issue1938_patch_class_bases(raising: bool) -> None:
    class Loud:
        def thing(self) -> str:
            return "!!!!"

    class Quiet:
        def thing(self) -> str:
            return "sssh..."

    class ThingToTest(Loud):
        pass

    monkeypatch = MonkeyPatch()
    monkeypatch.setattr(ThingToTest, "__bases__", (Quiet,), raising=raising)
    assert ThingToTest().thing() == "sssh..."
    monkeypatch.undo()
    assert ThingToTest.__bases__ == (Loud,)
    assert ThingToTest().thing() == "!!!!"


def test_undo_class_attribute_with_metaclass_setattr() -> None:
    store: dict[str, object] = {"opt": 1}

    class Meta(type):
        def __setattr__(cls, name: str, value: object) -> None:
            store[name] = value

        def __getattr__(cls, name: str) -> object:
            try:
                return store[name]
            except KeyError:
                raise AttributeError(name) from None

    class Configured(metaclass=Meta):
        pass

    with pytest.raises(AttributeError):
        Configured.missing  # noqa: B018
    monkeypatch = MonkeyPatch()
    monkeypatch.setattr(Configured, "opt", 2)
    assert store == {"opt": 2}
    monkeypatch.undo()
    assert store == {"opt": 1}


def test_undo_enum_method() -> None:
    """Enum classes have a metaclass with a custom ``__setattr__``."""

    class Color(enum.Enum):
        RED = 1

        @staticmethod
        def describe() -> str:
            return "red"

    raw = vars(Color)["describe"]
    assert Color.describe() == "red"
    with MonkeyPatch.context() as mp:
        mp.setattr(Color, "describe", lambda: "patched")
        mp.setattr(Color, "extra", 1, raising=False)
        assert Color.describe() == "patched"
    assert vars(Color)["describe"] is raw
    assert "extra" not in vars(Color)


def test_undo_class_metadata() -> None:
    class Doc:
        def __get__(self, instance: object, owner: type | None = None) -> str:
            return "dynamic"

    class Sample:
        __doc__ = Doc()

    raw = vars(Sample)["__doc__"]
    module = Sample.__module__
    with MonkeyPatch.context() as mp:
        mp.setattr(Sample, "__name__", "Renamed")
        mp.setattr(Sample, "__module__", "elsewhere")
        mp.setattr(Sample, "__doc__", "patched")
        assert Sample.__name__ == "Renamed"
        assert Sample.__doc__ == "patched"
    assert Sample.__name__ == "Sample"
    assert Sample.__module__ == module
    assert vars(Sample)["__doc__"] is raw


def test_undo_eager_class_annotations() -> None:
    class Sample:
        pass

    Sample.__annotations__ = {"a": int}
    with MonkeyPatch.context() as mp:
        mp.setattr(Sample, "__annotations__", {"b": str})
        assert Sample.__annotations__ == {"b": str}
    assert Sample.__annotations__ == {"a": int}


@pytest.mark.skipif(sys.version_info < (3, 14), reason="needs PEP 649 annotations")
@pytest.mark.parametrize("kind", ["class", "function", "module"])
@pytest.mark.parametrize("raising", [True, False])
def test_undo_lazy_annotations(kind: str, raising: bool) -> None:
    """Lazy annotations stay lazy, and are not evaluated (#15286)."""
    namespace = types.ModuleType("lazy")
    source = {
        "class": "class target:\n    x: Undefined",
        "function": "def target(x: Undefined): ...",
        "module": "x: Undefined",
    }[kind]
    # compile() would inherit our own ``from __future__ import annotations``.
    exec(compile(source, "lazy", "exec", dont_inherit=True), vars(namespace))
    target: Any = namespace if kind == "module" else namespace.target
    annotate = target.__annotate__
    assert annotate is not None

    with MonkeyPatch.context() as mp:
        mp.setattr(target, "__annotations__", {"x": 1}, raising=raising)
        mp.setattr(target, "__annotations__", {"x": 2}, raising=raising)
        assert target.__annotations__ == {"x": 2}
    assert target.__annotate__ is annotate
    with pytest.raises(NameError):
        target.__annotations__  # noqa: B018
    vars(namespace)["Undefined"] = int
    assert target.__annotations__ == {"x": int}
    with MonkeyPatch.context() as mp:
        mp.delattr(target, "__annotations__", raising=raising)
    assert target.__annotations__ == {"x": int}


@pytest.mark.parametrize("operation", ["setattr", "delattr"])
@pytest.mark.parametrize("raises", [False, True])
def test_non_raising_class_descriptor_not_bound(operation: str, raises: bool) -> None:
    """With ``raising=False`` descriptors are not bound just to look them up (#10646)."""
    calls = []

    class Descriptor:
        def __get__(self, instance: object, owner: type | None = None) -> int:
            calls.append(True)
            if raises:
                raise RuntimeError("descriptor should not execute")
            return 42

    descriptor = Descriptor()

    class Target:
        value = descriptor

    if raises:
        with pytest.raises(RuntimeError, match="descriptor should not execute"):
            Target.value  # noqa: B018
    else:
        assert Target.value == 42
    calls.clear()

    with MonkeyPatch.context() as mp:
        if operation == "setattr":
            mp.setattr(Target, "value", 99, raising=False)
            assert vars(Target)["value"] == 99
        else:
            mp.delattr(Target, "value", raising=False)
            assert "value" not in vars(Target)
    assert vars(Target)["value"] is descriptor
    assert calls == []


def test_non_raising_inherited_descriptor_not_bound() -> None:
    class Descriptor:
        def __get__(self, instance: object, owner: type | None = None) -> int:
            raise RuntimeError("descriptor should not execute")

    class Parent:
        value = Descriptor()

    class Child(Parent):
        pass

    obj = Child()
    with MonkeyPatch.context() as mp:
        mp.setattr(Child, "value", 99, raising=False)
        mp.setattr(obj, "value", 100, raising=False)
        assert Child.value == 99
        assert obj.value == 100
    assert "value" not in vars(Child)
    assert "value" not in vars(obj)

    with MonkeyPatch.context() as mp:
        with pytest.raises(RuntimeError, match="descriptor should not execute"):
            mp.setattr(Child, "value", 99)


@pytest.mark.parametrize("operation", ["setattr", "delattr"])
def test_non_raising_data_descriptor_undo(operation: str) -> None:
    """Data descriptors are still read, because undo writes back through them."""

    class Target:
        def __init__(self) -> None:
            self._value = 42

        @property
        def value(self) -> int:
            return self._value

        @value.setter
        def value(self, value: int) -> None:
            self._value = value

        @value.deleter
        def value(self) -> None:
            del self._value

    obj = Target()
    with MonkeyPatch.context() as mp:
        if operation == "setattr":
            mp.setattr(obj, "value", 99, raising=False)
            assert obj.value == 99
        else:
            mp.delattr(obj, "value", raising=False)
            assert not hasattr(obj, "_value")
    assert obj.value == 42


@pytest.mark.parametrize("operation", ["setattr", "delattr"])
def test_non_raising_slot_undo(operation: str) -> None:
    class Target:
        __slots__ = ("value",)
        value: int

    obj = Target()
    obj.value = 42
    with MonkeyPatch.context() as mp:
        if operation == "setattr":
            mp.setattr(obj, "value", 99, raising=False)
            assert obj.value == 99
        else:
            mp.delattr(obj, "value", raising=False)
            assert not hasattr(obj, "value")
    assert obj.value == 42


def test_non_raising_dynamic_attribute() -> None:
    class Target:
        def __getattr__(self, name: str) -> int:
            if name == "value":
                return 42
            raise AttributeError(name)

    obj = Target()
    with MonkeyPatch.context() as mp:
        mp.setattr(obj, "value", 99, raising=False)
        assert obj.value == 99
    assert "value" not in vars(obj)
    assert obj.value == 42
    with pytest.raises(AttributeError):
        obj.missing  # noqa: B018


def test_undo_finishes_after_error(mp: MonkeyPatch, tmp_path: Path) -> None:
    """A patch which cannot be undone must not leak all the other ones."""

    class Sample:
        x = 1

    data = {"key": "old"}
    cwd = os.getcwd()
    sys_path = list(sys.path)

    mp.setattr(Sample, "x", 2)
    # This proxy offers no way to remove the new attribute again.
    mp.setattr(_StoreProxy(), "new", 1, raising=False)
    mp.setitem(data, "key", "new")
    mp.syspath_prepend(tmp_path)
    mp.chdir(tmp_path)

    with pytest.raises(AttributeError) as excinfo:
        mp.undo()
    if sys.version_info >= (3, 11):
        [note] = excinfo.value.__notes__
        assert note.startswith("while undoing monkeypatch of attribute 'new' of <")
    assert Sample.x == 1
    assert data == {"key": "old"}
    assert sys.path == sys_path
    assert os.getcwd() == cwd
    mp.undo()  # The stack has been consumed.


def test_undo_raises_group_for_multiple_errors(mp: MonkeyPatch, tmp_path: Path) -> None:
    class ReadOnlyLater(dict[str, int]):
        frozen = False

        def __setitem__(self, key: str, value: int) -> None:
            if self.frozen:
                raise TypeError("frozen")
            super().__setitem__(key, value)

    data = ReadOnlyLater(key=1)
    mp.setattr(_StoreProxy(), "new", 1, raising=False)
    mp.setitem(data, "key", 2)
    data.frozen = True
    mp._cwd = str(tmp_path / "missing")

    with pytest.RaisesGroup(
        AttributeError, pytest.RaisesExc(TypeError, match="frozen"), FileNotFoundError
    ):
        mp.undo()


def test_issue1338_name_resolving() -> None:
    pytest.importorskip("requests")
    monkeypatch = MonkeyPatch()
    try:
        monkeypatch.delattr("requests.sessions.Session.request")
    finally:
        monkeypatch.undo()


def test_context() -> None:
    monkeypatch = MonkeyPatch()

    import functools
    import inspect

    with monkeypatch.context() as m:
        m.setattr(functools, "partial", 3)
        assert not inspect.isclass(functools.partial)
    assert inspect.isclass(functools.partial)  # type: ignore[unreachable]


def test_context_classmethod() -> None:
    class A:
        x = 1

    with MonkeyPatch.context() as m:
        m.setattr(A, "x", 2)
        assert A.x == 2
    assert A.x == 1


@pytest.mark.filterwarnings(
    r"ignore:.*\bpkg_resources\b:DeprecationWarning",
    r"ignore:.*\bpkg_resources\b:UserWarning",
)
def test_syspath_prepend_with_namespace_packages(
    pytester: Pytester, monkeypatch: MonkeyPatch
) -> None:
    # Needs to be in sys.modules.
    pytest.importorskip("pkg_resources")

    for dirname in "hello", "world":
        d = pytester.mkdir(dirname)
        ns = d.joinpath("ns_pkg")
        ns.mkdir()
        ns.joinpath("__init__.py").write_text(
            "__import__('pkg_resources').declare_namespace(__name__)", encoding="utf-8"
        )
        lib = ns.joinpath(dirname)
        lib.mkdir()
        lib.joinpath("__init__.py").write_text(
            f"def check(): return {dirname!r}", encoding="utf-8"
        )

    # First call should not warn - namespace package not registered yet.
    monkeypatch.syspath_prepend("hello")
    # This registers ns_pkg as a namespace package.
    import ns_pkg.hello

    assert ns_pkg.hello.check() == "hello"

    with pytest.raises(ImportError):
        import ns_pkg.world

    # Prepending should call fixup_namespace_packages.
    # This call should warn - ns_pkg is now registered and "world" contains it
    with pytest.warns(pytest.PytestRemovedIn10Warning, match="legacy namespace"):
        monkeypatch.syspath_prepend("world")
    import ns_pkg.world

    assert ns_pkg.world.check() == "world"

    # Should invalidate caches via importlib.invalidate_caches.
    # Should not warn for path without namespace packages.
    modules_tmpdir = pytester.mkdir("modules_tmpdir")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        monkeypatch.syspath_prepend(str(modules_tmpdir))

    modules_tmpdir.joinpath("main_app.py").write_text("app = True", encoding="utf-8")
    from main_app import app  # noqa: F401

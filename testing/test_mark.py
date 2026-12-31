# mypy: allow-untyped-defs
from __future__ import annotations

from collections.abc import Iterator
import os
import sys
from typing import cast
from unittest import mock

from _pytest.config import Config
from _pytest.config import ExitCode
from _pytest.config import RegisteredMarker
from _pytest.config import UsageError
from _pytest.mark import _validate_marker_names
from _pytest.mark import MarkGenerator
from _pytest.mark.expression import Expression
from _pytest.mark.structures import _EmptyParameterSetMark
from _pytest.mark.structures import EMPTY_PARAMETERSET_OPTION
from _pytest.nodeid import NodeId
from _pytest.nodes import Collector
from _pytest.nodes import Node
from _pytest.pytester import Pytester
import pytest


class TestMark:
    @pytest.mark.parametrize("attr", ["mark", "param"])
    def test_pytest_exists_in_namespace_all(self, attr: str) -> None:
        module = sys.modules["pytest"]
        assert attr in module.__all__

    def test_pytest_mark_notcallable(self) -> None:
        mark = MarkGenerator(_ispytest=True)
        with pytest.raises(TypeError):
            mark()  # type: ignore[operator]

    def test_mark_with_param(self):
        def some_function(abc):
            pass

        class SomeClass:
            pass

        assert pytest.mark.foo(some_function) is some_function
        marked_with_args = pytest.mark.foo.with_args(some_function)
        assert marked_with_args is not some_function

        assert pytest.mark.foo(SomeClass) is SomeClass
        assert pytest.mark.foo.with_args(SomeClass) is not SomeClass  # type: ignore[comparison-overlap]

    def test_pytest_mark_name_starts_with_underscore(self) -> None:
        mark = MarkGenerator(_ispytest=True)
        with pytest.raises(AttributeError):
            _ = mark._some_name


def test_marked_class_run_twice(pytester: Pytester) -> None:
    """Test fails file is run twice that contains marked class.
    See issue#683.
    """
    py_file = pytester.makepyfile(
        """
    import pytest
    @pytest.mark.parametrize('abc', [1, 2, 3])
    class Test1(object):
        def test_1(self, abc):
            assert abc in [1, 2, 3]
    """
    )
    file_name = os.path.basename(py_file)
    rec = pytester.inline_run("--keep-duplicates", file_name, file_name)
    rec.assertoutcome(passed=6)


def test_ini_markers(pytester: Pytester) -> None:
    pytester.makeini(
        """
        [pytest]
        markers =
            a1: this is a webtest marker
            a2: this is a smoke marker
    """
    )
    pytester.makepyfile(
        """
        def test_markers(pytestconfig):
            markers = pytestconfig.getini("markers")
            print(markers)
            assert len(markers) >= 2
            assert markers[0].startswith("a1:")
            assert markers[1].startswith("a2:")
    """
    )
    rec = pytester.inline_run()
    rec.assertoutcome(passed=1)


def test_markers_option(pytester: Pytester) -> None:
    pytester.makeini(
        """
        [pytest]
        markers =
            a1: this is a webtest marker
            a1some: another marker
            nodescription
    """
    )
    result = pytester.runpytest("--markers")
    result.stdout.fnmatch_lines(
        ["*a1*this is a webtest*", "*a1some*another marker", "*nodescription*"]
    )


def test_ini_markers_whitespace(pytester: Pytester) -> None:
    pytester.makeini(
        """
        [pytest]
        markers =
            a1 : this is a whitespace marker
    """
    )
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.a1
        def test_markers():
            assert True
    """
    )
    rec = pytester.inline_run("--strict-markers", "-m", "a1")
    rec.assertoutcome(passed=1)


def test_marker_without_description(pytester: Pytester) -> None:
    pytester.makefile(
        ".cfg",
        setup="""
        [tool:pytest]
        markers=slow
    """,
    )
    pytester.makeconftest(
        """
        import pytest
        pytest.mark.xfail('FAIL')
    """
    )
    ftdir = pytester.mkdir("ft1_dummy")
    pytester.path.joinpath("conftest.py").replace(ftdir.joinpath("conftest.py"))
    rec = pytester.runpytest("--strict-markers")
    rec.assert_outcomes()


def test_markers_option_with_plugin_in_current_dir(pytester: Pytester) -> None:
    pytester.makeconftest('pytest_plugins = "flip_flop"')
    pytester.makepyfile(
        flip_flop="""\
        def pytest_configure(config):
            config.addinivalue_line("markers", "flip:flop")

        def pytest_generate_tests(metafunc):
            try:
                mark = metafunc.function.flipper
            except AttributeError:
                return
            metafunc.parametrize("x", (10, 20))"""
    )
    pytester.makepyfile(
        """\
        import pytest
        @pytest.mark.flipper
        def test_example(x):
            assert x"""
    )

    result = pytester.runpytest("--markers")
    result.stdout.fnmatch_lines(["*flip*flop*"])


def test_mark_on_pseudo_function(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.r(lambda x: 0/0)
        def test_hello():
            pass
    """
    )
    reprec = pytester.inline_run()
    reprec.assertoutcome(passed=1)


@pytest.mark.parametrize(
    "option",
    [
        "--strict-markers",
        "--strict",
        "strict_markers = true",
        "strict = true",
        "addopts = --strict-markers",
    ],
)
def test_strict_prohibits_unregistered_markers(pytester: Pytester, option: str) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.mark.unregisteredmark
        def test_hello():
            pass
    """
    )
    if option.startswith("-"):
        result = pytester.runpytest(option)
    else:
        pytester.makeini(
            f"""
            [pytest]
            {option}
            """
        )
        result = pytester.runpytest()
    assert result.ret != 0
    result.stdout.fnmatch_lines(
        ["'unregisteredmark' not found in `markers` configuration option"]
    )


class TestValidateMarkerNames:
    """Tests for _validate_marker_names (issue #2781)."""

    class FakeConfig:
        def __init__(
            self,
            markers: list[str],
            strict_markers: bool | None = None,
            strict: bool = False,
        ) -> None:
            self._ini: dict[str, list[str] | bool | None] = {
                "markers": markers,
                "strict_markers": strict_markers,
                "strict": strict,
            }

        def getini(self, name: str) -> list[str] | bool | None:
            return self._ini[name]

        def _iter_registered_markers(self) -> Iterator[RegisteredMarker]:
            yield from Config._iter_registered_markers(cast(Config, self))

    def _make_config(
        self,
        strict_markers: bool | None = None,
        strict: bool = False,
    ) -> Config:
        return cast(
            Config,
            self.FakeConfig(
                markers=["registered: a registered marker"],
                strict_markers=strict_markers,
                strict=strict,
            ),
        )

    def test_unknown_marker_with_strict_markers(self) -> None:
        expr = Expression.compile("unknown_marker")

        with pytest.raises(UsageError, match=r"Unknown marker.*unknown_marker"):
            _validate_marker_names(expr, self._make_config(strict_markers=True))

    def test_unknown_marker_with_strict(self) -> None:
        expr = Expression.compile("unknown_marker")

        with pytest.raises(UsageError, match=r"Unknown marker.*unknown_marker"):
            _validate_marker_names(expr, self._make_config(strict=True))

    def test_registered_marker_passes(self) -> None:
        expr = Expression.compile("registered")

        _validate_marker_names(expr, self._make_config(strict_markers=True))

    def test_no_validation_without_strict(self) -> None:
        expr = Expression.compile("any_marker")

        _validate_marker_names(expr, self._make_config())


@pytest.fixture
def markexpr_pytester(pytester: Pytester) -> Pytester:
    pytester.makeini(
        """
        [pytest]
        markers =
            registered: a registered marker
        """
    )
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.registered
        def test_registered():
            pass

        def test_plain():
            pass
        """
    )
    return pytester


@pytest.mark.parametrize("option", ["--strict-markers", "--strict"])
def test_strict_prohibits_unregistered_markers_in_markexpr(
    markexpr_pytester: Pytester, option: str
) -> None:
    result = markexpr_pytester.runpytest(option, "-m", "registered or unregisteredmark")
    assert result.ret == ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(
        ["*Unknown marker(s) in '-m' expression: unregisteredmark*"]
    )


def test_strict_allows_registered_markers_in_markexpr(
    markexpr_pytester: Pytester,
) -> None:
    result = markexpr_pytester.runpytest("--strict-markers", "-m", "registered")
    result.assert_outcomes(passed=1, deselected=1)


def test_unregistered_markers_in_markexpr_allowed_without_strict(
    markexpr_pytester: Pytester,
) -> None:
    result = markexpr_pytester.runpytest("-m", "unregisteredmark")
    result.assert_outcomes(deselected=2)


@pytest.mark.parametrize(
    ("expr", "expected_passed"),
    [
        ("xyz", ["test_one"]),
        ("(((  xyz))  )", ["test_one"]),
        ("not not xyz", ["test_one"]),
        ("xyz and xyz2", []),
        ("xyz2", ["test_two"]),
        ("xyz or xyz2", ["test_one", "test_two"]),
    ],
)
def test_mark_option(
    expr: str, expected_passed: list[str | None], pytester: Pytester
) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.mark.xyz
        def test_one():
            pass
        @pytest.mark.xyz2
        def test_two():
            pass
    """
    )
    rec = pytester.inline_run("-m", expr)
    passed, _skipped, _fail = rec.listoutcomes()
    passed_str = [x.nodeid.split("::")[-1] for x in passed]
    assert passed_str == expected_passed


@pytest.mark.parametrize(
    ("expr", "expected_passed"),
    [
        ("car(color='red')", ["test_one"]),
        ("car(color='red') or car(color='blue')", ["test_one", "test_two"]),
        ("car and not car(temp=5)", ["test_one", "test_three"]),
        ("car(temp=4)", ["test_one"]),
        ("car(temp=4) or car(temp=5)", ["test_one", "test_two"]),
        ("car(temp=4) and car(temp=5)", []),
        ("car(temp=-5)", ["test_three"]),
        ("car(ac=True)", ["test_one"]),
        ("car(ac=False)", ["test_two"]),
        ("car(ac=None)", ["test_three"]),  # test NOT_NONE_SENTINEL
    ],
    ids=str,
)
def test_mark_option_with_kwargs(
    expr: str, expected_passed: list[str | None], pytester: Pytester
) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.mark.car
        @pytest.mark.car(ac=True)
        @pytest.mark.car(temp=4)
        @pytest.mark.car(color="red")
        def test_one():
            pass
        @pytest.mark.car
        @pytest.mark.car(ac=False)
        @pytest.mark.car(temp=5)
        @pytest.mark.car(color="blue")
        def test_two():
            pass
        @pytest.mark.car
        @pytest.mark.car(ac=None)
        @pytest.mark.car(temp=-5)
        def test_three():
            pass

    """
    )
    rec = pytester.inline_run("-m", expr)
    passed, _skipped, _fail = rec.listoutcomes()
    passed_str = [x.nodeid.split("::")[-1] for x in passed]
    assert passed_str == expected_passed


@pytest.mark.parametrize(
    ("expr", "expected_passed"),
    [("interface", ["test_interface"]), ("not interface", ["test_nointer"])],
)
def test_mark_option_custom(
    expr: str, expected_passed: list[str], pytester: Pytester
) -> None:
    pytester.makeconftest(
        """
        import pytest
        def pytest_collection_modifyitems(items):
            for item in items:
                if "interface" in item.nodeid:
                    item.add_marker(pytest.mark.interface)
    """
    )
    pytester.makepyfile(
        """
        def test_interface():
            pass
        def test_nointer():
            pass
    """
    )
    rec = pytester.inline_run("-m", expr)
    passed, _skipped, _fail = rec.listoutcomes()
    passed_str = [x.nodeid.split("::")[-1] for x in passed]
    assert passed_str == expected_passed


@pytest.mark.parametrize(
    ("expr", "expected_passed"),
    [
        ("interface", ["test_interface"]),
        ("not interface", ["test_nointer", "test_pass", "test_1", "test_2"]),
        ("pass", ["test_pass"]),
        ("not pass", ["test_interface", "test_nointer", "test_1", "test_2"]),
        ("not not not (pass)", ["test_interface", "test_nointer", "test_1", "test_2"]),
        ("1 or 2", ["test_1", "test_2"]),
        ("not (1 or 2)", ["test_interface", "test_nointer", "test_pass"]),
    ],
)
def test_keyword_option_custom(
    expr: str, expected_passed: list[str], pytester: Pytester
) -> None:
    pytester.makepyfile(
        """
        def test_interface():
            pass
        def test_nointer():
            pass
        def test_pass():
            pass
        def test_1():
            pass
        def test_2():
            pass
    """
    )
    rec = pytester.inline_run("-k", expr)
    passed, _skipped, _fail = rec.listoutcomes()
    passed_str = [x.nodeid.split("::")[-1] for x in passed]
    assert passed_str == expected_passed


def test_keyword_option_considers_mark(pytester: Pytester) -> None:
    pytester.copy_example("marks/marks_considered_keywords")
    rec = pytester.inline_run("-k", "foo")
    passed = rec.listoutcomes()[0]
    assert len(passed) == 1


@pytest.mark.parametrize(
    ("expr", "expected_passed"),
    [
        ("None", ["test_func[None]"]),
        ("[1.3]", ["test_func[1.3]"]),
        ("2-3", ["test_func[2-3]"]),
    ],
)
def test_keyword_option_parametrize(
    expr: str, expected_passed: list[str], pytester: Pytester
) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.mark.parametrize("arg", [None, 1.3, "2-3"])
        def test_func(arg):
            pass
    """
    )
    rec = pytester.inline_run("-k", expr)
    passed, _skipped, _fail = rec.listoutcomes()
    passed_str = [x.nodeid.split("::")[-1] for x in passed]
    assert passed_str == expected_passed


def test_parametrize_with_module(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import pytest
        @pytest.mark.parametrize("arg", [pytest,])
        def test_func(arg):
            pass
    """
    )
    rec = pytester.inline_run()
    passed, _skipped, _fail = rec.listoutcomes()
    expected_id = "test_func[" + pytest.__name__ + "]"
    assert passed[0].nodeid.split("::")[-1] == expected_id


@pytest.mark.parametrize(
    ("expr", "expected_error"),
    [
        (
            "foo or",
            "at column 7: expected not OR left parenthesis OR identifier; got end of input",
        ),
        (
            "foo or or",
            "at column 8: expected not OR left parenthesis OR identifier; got or",
        ),
        (
            "(foo",
            "at column 5: expected right parenthesis; got end of input",
        ),
        (
            "foo bar",
            "at column 5: expected end of input; got identifier",
        ),
        (
            "or or",
            "at column 1: expected not OR left parenthesis OR identifier; got or",
        ),
        (
            "not or",
            "at column 5: expected not OR left parenthesis OR identifier; got or",
        ),
        (
            "nonexistent_mark(non_supported='kwarg')",
            "Keyword expressions do not support call parameters",
        ),
    ],
)
def test_keyword_option_wrong_arguments(
    expr: str, expected_error: str, pytester: Pytester, capsys
) -> None:
    pytester.makepyfile(
        """
            def test_func(arg):
                pass
        """
    )
    pytester.inline_run("-k", expr)
    err = capsys.readouterr().err
    assert expected_error in err


def test_parametrized_collected_from_command_line(pytester: Pytester) -> None:
    """Parametrized test not collected if test named specified in command
    line issue#649."""
    py_file = pytester.makepyfile(
        """
        import pytest
        @pytest.mark.parametrize("arg", [None, 1.3, "2-3"])
        def test_func(arg):
            pass
    """
    )
    file_name = os.path.basename(py_file)
    rec = pytester.inline_run(file_name + "::" + "test_func")
    rec.assertoutcome(passed=3)


def test_parametrized_collect_with_wrong_args(pytester: Pytester) -> None:
    """Test collect parametrized func with wrong number of args."""
    py_file = pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize('foo, bar', [(1, 2, 3)])
        def test_func(foo, bar):
            pass
    """
    )

    result = pytester.runpytest(py_file)
    result.stdout.fnmatch_lines(
        [
            'test_parametrized_collect_with_wrong_args.py::test_func: in "parametrize" the number of names (2):',
            "  ['foo', 'bar']",
            "must be equal to the number of values (3):",
            "  (1, 2, 3)",
        ]
    )


def test_parametrized_collect_with_non_sequence_values(pytester: Pytester) -> None:
    """Test collect parametrized func with tuple-style argnames and scalar values."""
    py_file = pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("x,", [None])
        def test_func(x):
            pass
    """
    )

    result = pytester.runpytest(py_file)
    result.stdout.fnmatch_lines(
        [
            "test_parametrized_collect_with_non_sequence_values.py::test_func: "
            'in "parametrize" expected a sequence of values, '
            "for a single value use a one-element tuple like ('value',), "
            "got NoneType:",
            "  None",
        ]
    )


def test_parametrized_with_kwargs(pytester: Pytester) -> None:
    """Test collect parametrized func with wrong number of args."""
    py_file = pytester.makepyfile(
        """
        import pytest

        @pytest.fixture(params=[1,2])
        def a(request):
            return request.param

        @pytest.mark.parametrize(argnames='b', argvalues=[1, 2])
        def test_func(a, b):
            pass
    """
    )

    result = pytester.runpytest(py_file)
    assert result.ret == 0


def test_parametrize_iterator(pytester: Pytester) -> None:
    """`parametrize` should work with generators (#5354)."""
    py_file = pytester.makepyfile(
        """\
        import pytest

        def gen():
            yield 1
            yield 2
            yield 3

        @pytest.mark.parametrize('a', gen())
        def test(a):
            assert a >= 1
        """
    )
    result = pytester.runpytest(py_file)
    assert result.ret == 0
    # should not skip any tests
    result.stdout.fnmatch_lines(["*3 passed*"])


class TestFunctional:
    def test_merging_markers_deep(self, pytester: Pytester) -> None:
        # issue 199 - propagate markers into nested classes
        p = pytester.makepyfile(
            """
            import pytest
            class TestA(object):
                pytestmark = pytest.mark.a
                def test_b(self):
                    assert True
                class TestC(object):
                    # this one didn't get marked
                    def test_d(self):
                        assert True
        """
        )
        items, _rec = pytester.inline_genitems(p)
        for item in items:
            print(item, item.keywords)
            assert [x for x in item.iter_markers() if x.name == "a"]

    def test_mark_decorator_subclass_does_not_propagate_to_base(
        self, pytester: Pytester
    ) -> None:
        p = pytester.makepyfile(
            """
            import pytest

            @pytest.mark.a
            class Base(object): pass

            @pytest.mark.b
            class Test1(Base):
                def test_foo(self): pass

            class Test2(Base):
                def test_bar(self): pass
        """
        )
        items, _rec = pytester.inline_genitems(p)
        self.assert_markers(items, test_foo=("a", "b"), test_bar=("a",))

    def test_mark_should_not_pass_to_siebling_class(self, pytester: Pytester) -> None:
        """#568"""
        p = pytester.makepyfile(
            """
            import pytest

            class TestBase(object):
                def test_foo(self):
                    pass

            @pytest.mark.b
            class TestSub(TestBase):
                pass


            class TestOtherSub(TestBase):
                pass

        """
        )
        items, _rec = pytester.inline_genitems(p)
        base_item, sub_item, sub_item_other = items
        print(items, [x.nodeid for x in items])
        # new api segregates
        assert not list(base_item.iter_markers(name="b"))
        assert not list(sub_item_other.iter_markers(name="b"))
        assert list(sub_item.iter_markers(name="b"))

    def test_mark_decorator_baseclasses_merged(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
            import pytest

            @pytest.mark.a
            class Base(object): pass

            @pytest.mark.b
            class Base2(Base): pass

            @pytest.mark.c
            class Test1(Base2):
                def test_foo(self): pass

            class Test2(Base2):
                @pytest.mark.d
                def test_bar(self): pass
        """
        )
        items, _rec = pytester.inline_genitems(p)
        self.assert_markers(items, test_foo=("a", "b", "c"), test_bar=("a", "b", "d"))

    def test_mark_closest(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
            import pytest

            @pytest.mark.c(location="class")
            class Test:
                @pytest.mark.c(location="function")
                def test_has_own(self):
                    pass

                def test_has_inherited(self):
                    pass

        """
        )
        items, _rec = pytester.inline_genitems(p)
        has_own, has_inherited = items
        has_own_marker = has_own.get_closest_marker("c")
        has_inherited_marker = has_inherited.get_closest_marker("c")
        assert has_own_marker is not None
        assert has_inherited_marker is not None
        assert has_own_marker.kwargs == {"location": "function"}
        assert has_inherited_marker.kwargs == {"location": "class"}
        assert has_own.get_closest_marker("missing") is None

    def test_mark_closest_default_mark_decorator(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
            def test_without_mark():
                pass
        """
        )
        items, _rec = pytester.inline_genitems(p)
        (item,) = items
        default = pytest.mark.foo(location="default")
        assert item.get_closest_marker("foo", default) is default.mark

    def test_mark_closest_mro(self, pytester: Pytester) -> None:
        """Marks should be collected from MRO from nearest to furthest (#14329)."""
        pytester.makepyfile(
            """
            import pytest


            @pytest.mark.foo(0)
            class TestParent:
                def test_only_class(self, request):
                    assert request.node.get_closest_marker("foo").args[0] == 0
                    assert [mark.args[0] for mark in request.node.iter_markers("foo")] == [0]

                @pytest.mark.foo(1)
                def test_function_and_class(self, request):
                    assert request.node.get_closest_marker("foo").args[0] == 1
                    assert [mark.args[0] for mark in request.node.iter_markers("foo")] == [1, 0]


            @pytest.mark.foo(2)
            class TestChild(TestParent):
                def test_only_class(self, request):
                    assert request.node.get_closest_marker("foo").args[0] == 2
                    assert [mark.args[0] for mark in request.node.iter_markers("foo")] == [2, 0]

                @pytest.mark.foo(3)
                def test_function_and_class(self, request):
                    assert request.node.get_closest_marker("foo").args[0] == 3
                    assert [mark.args[0] for mark in request.node.iter_markers("foo")] == [3, 2, 0]
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=4)

    def test_mark_closest_mro_with_dynamic_class_marker(
        self, pytester: Pytester
    ) -> None:
        """Dynamic markers added to a Class collector via add_marker keep
        their ``append`` semantics relative to the MRO markers (#14329).

        MRO markers iterate closest-first (child=1, base=0); a marker
        prepended with ``append=False`` must come before them, an appended
        one (``append=True``) after them.
        """
        pytester.makeconftest(
            """
            import pytest

            def pytest_collectstart(collector):
                if getattr(collector, "name", None) == "TestChild":
                    # resolve obj first so the MRO markers are already stored in
                    # own_markers, giving add_marker(append=True) a defined slot
                    # after them (prepend/insert(0) is closest regardless).
                    collector.obj
                    collector.add_marker(pytest.mark.foo("appended"))
                    collector.add_marker(pytest.mark.foo("prepended"), append=False)
            """
        )
        pytester.makepyfile(
            """
            import pytest

            @pytest.mark.foo(0)
            class TestBase:
                pass

            @pytest.mark.foo(1)
            class TestChild(TestBase):
                def test_it(self, request):
                    args = [m.args[0] for m in request.node.iter_markers("foo")]
                    # prepended (closest), MRO child->base, then appended (farthest)
                    assert args == ["prepended", 1, 0, "appended"]
                    assert request.node.get_closest_marker("foo").args[0] == "prepended"
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1)

    def test_mark_with_wrong_marker(self, pytester: Pytester) -> None:
        reprec = pytester.inline_runsource(
            """
                import pytest
                class pytestmark(object):
                    pass
                def test_func():
                    pass
        """
        )
        values = reprec.getfailedcollections()
        assert len(values) == 1
        assert "TypeError" in str(values[0].longrepr)

    def test_mark_dynamically_in_funcarg(self, pytester: Pytester) -> None:
        pytester.makeconftest(
            """
            import pytest
            @pytest.fixture
            def arg(request):
                request.applymarker(pytest.mark.hello)
            def pytest_terminal_summary(terminalreporter):
                values = terminalreporter.stats['passed']
                terminalreporter._tw.line("keyword: %s" % values[0].keywords)
        """
        )
        pytester.makepyfile(
            """
            def test_func(arg):
                pass
        """
        )
        result = pytester.runpytest()
        result.stdout.fnmatch_lines(["keyword: *hello*"])

    def test_no_marker_match_on_unmarked_names(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
            import pytest
            @pytest.mark.shouldmatch
            def test_marked():
                assert 1

            def test_unmarked():
                assert 1
        """
        )
        reprec = pytester.inline_run("-m", "test_unmarked", p)
        passed, skipped, failed = reprec.listoutcomes()
        assert len(passed) + len(skipped) + len(failed) == 0
        dlist = reprec.getcalls("pytest_deselected")
        deselected_tests = dlist[0].items
        assert len(deselected_tests) == 2

    def test_keywords_at_node_level(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest
            @pytest.fixture(scope="session", autouse=True)
            def some(request):
                request.keywords["hello"] = 42
                assert "world" not in request.keywords

            @pytest.fixture(scope="function", autouse=True)
            def funcsetup(request):
                assert "world" in request.keywords
                assert "hello" in  request.keywords

            @pytest.mark.world
            def test_function():
                pass
        """
        )
        reprec = pytester.inline_run()
        reprec.assertoutcome(passed=1)

    def test_keyword_added_for_session(self, pytester: Pytester) -> None:
        pytester.makeconftest(
            """
            import pytest
            def pytest_collection_modifyitems(session):
                session.add_marker("mark1")
                session.add_marker(pytest.mark.mark2)
                session.add_marker(pytest.mark.mark3)
                with pytest.raises(ValueError):
                    session.add_marker(10)
        """
        )
        pytester.makepyfile(
            """
            def test_some(request):
                assert "mark1" in request.keywords
                assert "mark2" in request.keywords
                assert "mark3" in request.keywords
                assert 10 not in request.keywords
                marker = request.node.get_closest_marker("mark1")
                assert marker.name == "mark1"
                assert marker.args == ()
                assert marker.kwargs == {}
        """
        )
        reprec = pytester.inline_run("-m", "mark1")
        reprec.assertoutcome(passed=1)

    def assert_markers(self, items, **expected) -> None:
        """Assert that given items have expected marker names applied to them.
        expected should be a dict of (item name -> seq of expected marker names).

        Note: this could be moved to ``pytester`` if proven to be useful
        to other modules.
        """
        items = {x.name: x for x in items}
        for name, expected_markers in expected.items():
            markers = {m.name for m in items[name].iter_markers()}
            assert markers == set(expected_markers)

    @pytest.mark.filterwarnings("ignore")
    def test_mark_from_parameters(self, pytester: Pytester) -> None:
        """#1540"""
        pytester.makepyfile(
            """
            import pytest

            pytestmark = pytest.mark.skipif(True, reason='skip all')

            # skipifs inside fixture params
            params = [pytest.mark.skipif(False, reason='dont skip')('parameter')]


            @pytest.fixture(params=params)
            def parameter(request):
                return request.param


            def test_1(parameter):
                assert True
        """
        )
        reprec = pytester.inline_run()
        reprec.assertoutcome(skipped=1)

    def test_reevaluate_dynamic_expr(self, pytester: Pytester) -> None:
        """#7360"""
        py_file1 = pytester.makepyfile(
            test_reevaluate_dynamic_expr1="""
            import pytest

            skip = True

            @pytest.mark.skipif("skip")
            def test_should_skip():
                assert True
        """
        )
        py_file2 = pytester.makepyfile(
            test_reevaluate_dynamic_expr2="""
            import pytest

            skip = False

            @pytest.mark.skipif("skip")
            def test_should_not_skip():
                assert True
        """
        )

        file_name1 = os.path.basename(py_file1)
        file_name2 = os.path.basename(py_file2)
        reprec = pytester.inline_run(file_name1, file_name2)
        reprec.assertoutcome(passed=1, skipped=1)


class TestKeywordSelection:
    @pytest.mark.parametrize("package", [False, True], ids=["directory", "package"])
    @pytest.mark.parametrize(
        ("expression", "expected"),
        [
            ("/common", "test_in_common"),
            ("COMMON/test_common.py and test_in_common", "test_in_common"),
            ("not common/", "test_in_desktop"),
        ],
    )
    def test_select_relative_path(
        self, pytester: Pytester, expression: str, expected: str, package: bool
    ) -> None:
        if package:
            pytester.makepyfile(
                **{
                    "tests/__init__.py": "",
                    "tests/common/__init__.py": "",
                    "tests/desktop/__init__.py": "",
                }
            )
        pytester.makepyfile(
            **{
                "tests/common/test_common.py": "def test_in_common(): pass",
                "tests/desktop/test_desktop.py": "def test_in_desktop(): pass",
            }
        )

        result = pytester.runpytest("-v", "-k", expression)

        result.assert_outcomes(passed=1, deselected=1)
        result.stdout.fnmatch_lines([f"*::{expected} PASSED*"])

    def test_select_simple(self, pytester: Pytester) -> None:
        file_test = pytester.makepyfile(
            """
            def test_one():
                assert 0
            class TestClass(object):
                def test_method_one(self):
                    assert 42 == 43
        """
        )

        def check(keyword, name):
            reprec = pytester.inline_run("-s", "-k", keyword, file_test)
            _passed, _skipped, failed = reprec.listoutcomes()
            assert len(failed) == 1
            assert failed[0].nodeid.split("::")[-1] == name
            assert len(reprec.getcalls("pytest_deselected")) == 1

        for keyword in ["test_one", "est_on"]:
            check(keyword, "test_one")
        check("TestClass and test", "test_method_one")

    @pytest.mark.parametrize(
        "keyword",
        [
            "xxx",
            "xxx and test_2",
            "TestClass",
            "xxx and not test_1",
            "TestClass and test_2",
            "xxx and TestClass and test_2",
        ],
    )
    def test_select_extra_keywords(self, pytester: Pytester, keyword) -> None:
        p = pytester.makepyfile(
            test_select="""
            def test_1():
                pass
            class TestClass(object):
                def test_2(self):
                    pass
        """
        )
        pytester.makepyfile(
            conftest="""
            import pytest
            @pytest.hookimpl(wrapper=True)
            def pytest_pycollect_makeitem(name):
                item = yield
                if name == "TestClass":
                    item.extra_keyword_matches.add("xxx")
                return item
        """
        )
        reprec = pytester.inline_run(p.parent, "-s", "-k", keyword)
        print("keyword", repr(keyword))
        passed, _skipped, _failed = reprec.listoutcomes()
        assert len(passed) == 1
        assert passed[0].nodeid.endswith("test_2")
        dlist = reprec.getcalls("pytest_deselected")
        assert len(dlist) == 1
        assert dlist[0].items[0].name == "test_1"

    def test_keyword_extra(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
           def test_one():
               assert 0
           test_one.mykeyword = True
        """
        )
        reprec = pytester.inline_run("-k", "mykeyword", p)
        _passed, _skipped, failed = reprec.countoutcomes()
        assert failed == 1

    @pytest.mark.parametrize("keyword", ["pytestmark", "wrapped", "cache_parameters"])
    def test_no_match_on_ignored_function_attributes(
        self, pytester: Pytester, keyword: str
    ) -> None:
        """`-k` ignores attributes that end up in a test function's __dict__
        without being meant as keywords (#4569)."""
        pytester.makepyfile(
            """
            import functools
            import pytest

            def deco(fn):
                @functools.wraps(fn)
                def wrapper(*args, **kwargs):
                    return fn(*args, **kwargs)
                return wrapper

            @pytest.mark.some_mark
            def test_marked(): pass

            @deco
            def test_decorated(): pass

            @functools.lru_cache
            def test_cached(): pass
            """
        )
        result = pytester.runpytest("-k", keyword)
        result.assert_outcomes(deselected=3)

    @pytest.mark.xfail
    def test_keyword_extra_dash(self, pytester: Pytester) -> None:
        p = pytester.makepyfile(
            """
           def test_one():
               assert 0
           test_one.mykeyword = True
        """
        )
        # with argparse the argument to an option cannot
        # start with '-'
        reprec = pytester.inline_run("-k", "-mykeyword", p)
        passed, skipped, failed = reprec.countoutcomes()
        assert passed + skipped + failed == 0

    @pytest.mark.parametrize(
        "keyword",
        ["__", "+", ".."],
    )
    def test_no_magic_values(self, pytester: Pytester, keyword: str) -> None:
        """Make sure the tests do not match on magic values,
        no double underscored values, like '__dict__' and '+'.
        """
        p = pytester.makepyfile(
            """
            def test_one(): assert 1
        """
        )

        reprec = pytester.inline_run("-k", keyword, p)
        passed, skipped, failed = reprec.countoutcomes()
        dlist = reprec.getcalls("pytest_deselected")
        assert passed + skipped + failed == 0
        deselected_tests = dlist[0].items
        assert len(deselected_tests) == 1

    def test_no_match_directories_outside_the_suite(
        self,
        pytester: Pytester,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """`-k` should not match against directories containing the test suite (#7040)."""
        pytester.makefile(
            **{
                "suite/pytest": """[pytest]""",
            },
            ext=".ini",
        )
        pytester.makepyfile(
            **{
                "suite/ddd/tests/__init__.py": "",
                "suite/ddd/tests/test_foo.py": """
                def test_aaa(): pass
                def test_ddd(): pass
            """,
            }
        )
        monkeypatch.chdir(pytester.path / "suite")

        def get_collected_names(*args: str) -> list[str]:
            _, rec = pytester.inline_genitems(*args)
            calls = rec.getcalls("pytest_collection_finish")
            assert len(calls) == 1
            return [x.name for x in calls[0].session.items]

        # sanity check: collect both tests in normal runs
        assert get_collected_names() == ["test_aaa", "test_ddd"]

        # do not collect anything based on names outside the collection tree
        assert get_collected_names("-k", pytester._name) == []

    def test_keyword_matches_marks_from_parents(self, pytester: Pytester) -> None:
        """`-k` matches marker names from the module, class and base classes."""
        pytester.makepyfile(
            """
            import pytest
            pytestmark = pytest.mark.modmark

            @pytest.mark.basemark
            class Base:
                def test_inherited(self): pass

            @pytest.mark.classmark
            class TestClass(Base):
                def test_method(self): pass

            def test_toplevel(): pass
            """
        )
        for keyword, selected in [
            ("modmark", 3),
            ("classmark", 2),
            ("basemark", 2),
        ]:
            result = pytester.runpytest("-k", keyword)
            result.assert_outcomes(passed=selected, deselected=3 - selected)

    def test_keyword_does_not_match_mark_arguments(self, pytester: Pytester) -> None:
        """`-k` matches marker names, not what the marker was called with."""
        pytester.makepyfile(
            """
            import pytest

            @pytest.mark.mymark("someargument", somekwarg="anotherargument")
            def test_one(): pass
            """
        )
        for keyword in ["someargument", "anotherargument", "somekwarg"]:
            result = pytester.runpytest("-k", keyword)
            result.assert_outcomes(deselected=1)

    def test_keyword_matches_dynamically_added_mark(self, pytester: Pytester) -> None:
        """A mark added in a conftest `pytest_collection_modifyitems` is seen by
        `-k`, because conftest hook implementations run before the ones of the
        mark plugin doing the deselection."""
        pytester.makeconftest(
            """
            def pytest_collection_modifyitems(items):
                for item in items:
                    if item.name == "test_one":
                        item.add_marker("addedmark")
            """
        )
        pytester.makepyfile(
            """
            def test_one(): pass
            def test_two(): pass
            """
        )
        result = pytester.runpytest("-k", "addedmark")
        result.assert_outcomes(passed=1, deselected=1)

    def test_keyword_matches_item_extra_keyword_matches(
        self, pytester: Pytester
    ) -> None:
        """`extra_keyword_matches` is honoured on the item itself, not just on
        a parent collector."""
        pytester.makeconftest(
            """
            def pytest_collection_modifyitems(items):
                for item in items:
                    if item.name == "test_one":
                        item.extra_keyword_matches.add("extrakeyword")
            """
        )
        pytester.makepyfile(
            """
            def test_one(): pass
            def test_two(): pass
            """
        )
        result = pytester.runpytest("-k", "extrakeyword")
        result.assert_outcomes(passed=1, deselected=1)

    @pytest.mark.parametrize("option", ["-k", "-m"])
    def test_writing_to_keywords_does_not_select(
        self, pytester: Pytester, option: str
    ) -> None:
        """Writing into `item.keywords` does not make a test selectable: `-k`
        collects its names separately, and `-m` only looks at markers."""
        pytester.makeconftest(
            """
            def pytest_collection_modifyitems(items):
                for item in items:
                    item.keywords["setviakeywords"] = True
            """
        )
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest(option, "setviakeywords")
        result.assert_outcomes(deselected=1)


class TestDiscardedExpressionsNote:
    @pytest.mark.parametrize("option", ["-k", "-m"])
    def test_note_lists_discarded_expressions(
        self, pytester: Pytester, option: str
    ) -> None:
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest(option, "a", option, "b", option, "c")
        result.stdout.fnmatch_lines(
            [
                f"note: {option} expressions are not combined; "
                "discarded 'a', 'b', using 'c'"
            ]
        )

    @pytest.mark.parametrize("option", ["-k", "-m"])
    @pytest.mark.parametrize("args", [[], ["a"], ["a", "a"], ["", "a"]])
    def test_no_note_without_discarded_expression(
        self, pytester: Pytester, option: str, args: list[str]
    ) -> None:
        pytester.makepyfile("def test_one(): pass")
        cmdline = [arg for value in args for arg in (option, value)]
        result = pytester.runpytest(*cmdline)
        result.stdout.no_fnmatch_line("note: *")

    def test_note_for_expression_overridden_from_addopts(
        self, pytester: Pytester
    ) -> None:
        pytester.makeini("[pytest]\naddopts = -m slow")
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest("-m", "fast")
        result.stdout.fnmatch_lines(
            ["note: -m expressions are not combined; discarded 'slow', using 'fast'"]
        )

    def test_note_for_expression_overridden_from_pytest_addopts_env(
        self, pytester: Pytester, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PYTEST_ADDOPTS", "-k slow")
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest("-k", "fast")
        result.stdout.fnmatch_lines(
            ["note: -k expressions are not combined; discarded 'slow', using 'fast'"]
        )

    def test_note_when_clearing_expression(self, pytester: Pytester) -> None:
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest("-m", "slow", "-m", "")
        result.stdout.fnmatch_lines(
            ["note: -m expressions are not combined; discarded 'slow', using ''"]
        )

    def test_notes_for_both_options(self, pytester: Pytester) -> None:
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest("-k", "a", "-m", "x", "-k", "b", "-m", "y")
        result.stdout.fnmatch_lines(
            [
                "note: -k expressions are not combined; discarded 'a', using 'b'",
                "note: -m expressions are not combined; discarded 'x', using 'y'",
            ]
        )

    def test_selection_still_uses_last_expression(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.mark.foo
            def test_foo(): pass

            @pytest.mark.bar
            def test_bar(): pass
            """
        )
        result = pytester.runpytest("-v", "-m", "foo", "-m", "bar")
        result.assert_outcomes(passed=1, deselected=1)
        result.stdout.fnmatch_lines(["*test_bar PASSED*"])

    def test_note_shown_once_with_xdist(
        self, pytester: Pytester, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pytest.importorskip("xdist")
        monkeypatch.delenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", raising=False)
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest("-n", "1", "-m", "a", "-m", "b")
        assert result.stdout.str().count("note: -m expressions") == 1

    def test_no_note_with_no_header(self, pytester: Pytester) -> None:
        pytester.makepyfile("def test_one(): pass")
        result = pytester.runpytest("--no-header", "-k", "a", "-k", "b")
        result.stdout.no_fnmatch_line("note: *")


class TestMarkDecorator:
    @pytest.mark.parametrize(
        "lhs, rhs, expected",
        [
            (pytest.mark.foo(), pytest.mark.foo(), True),
            (pytest.mark.foo(), pytest.mark.bar(), False),
            (pytest.mark.foo(), "bar", False),
            ("foo", pytest.mark.bar(), False),
        ],
    )
    def test__eq__(self, lhs, rhs, expected) -> None:
        assert (lhs == rhs) == expected

    def test_aliases(self) -> None:
        md = pytest.mark.foo(1, "2", three=3)
        assert md.name == "foo"
        assert md.args == (1, "2")
        assert md.kwargs == {"three": 3}


@pytest.mark.parametrize("mark", [None, "skip", "xfail"])
def test_parameterset_for_parametrize_marks(
    pytester: Pytester, mark: _EmptyParameterSetMark | None
) -> None:
    if mark is not None:
        pytester.makeini(
            f"""
        [pytest]
        {EMPTY_PARAMETERSET_OPTION}={mark}
        """
        )

    config = pytester.parseconfig()
    from _pytest.mark import get_empty_parameterset_mark
    from _pytest.mark import pytest_configure

    pytest_configure(config)
    result_mark = get_empty_parameterset_mark(config, ["a"], all)
    if mark is None:
        # normalize to the default
        mark = "skip"
    assert result_mark.name == mark
    assert result_mark.kwargs["reason"].startswith("got empty parameter set ")
    if mark == "xfail":
        assert result_mark.kwargs.get("run") is False


def test_parameterset_for_parametrize_marks_invalid(pytester: Pytester) -> None:
    pytester.makeini(
        f"""
        [pytest]
        {EMPTY_PARAMETERSET_OPTION}=dontcare
        """
    )
    result = pytester.runpytest()
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stderr.fnmatch_lines(
        [
            f"*ERROR: *: config option '{EMPTY_PARAMETERSET_OPTION}' expects one of "
            "'skip' | 'xfail' | 'fail_at_collect', got 'dontcare'"
        ]
    )


def test_parameterset_for_fail_at_collect(pytester: Pytester) -> None:
    pytester.makeini(
        f"""
    [pytest]
    {EMPTY_PARAMETERSET_OPTION}=fail_at_collect
    """
    )

    config = pytester.parseconfig()
    from _pytest.mark import get_empty_parameterset_mark
    from _pytest.mark import pytest_configure

    pytest_configure(config)

    with pytest.raises(
        Collector.CollectError,
        match=r"Empty parameter set in 'pytest_configure' at line \d\d+",
    ):
        get_empty_parameterset_mark(config, ["a"], pytest_configure)

    p1 = pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("empty", [])
        def test():
            pass
        """
    )
    result = pytester.runpytest(str(p1))
    result.stdout.fnmatch_lines(
        [
            "collected 0 items / 1 error",
            "* ERROR collecting test_parameterset_for_fail_at_collect.py *",
            "Empty parameter set in 'test' at line 3",
            "*= 1 error in *",
        ]
    )
    assert result.ret == ExitCode.INTERRUPTED


def test_paramset_empty_no_idfunc(
    pytester: Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty parameter set should not call the user provided id function (#13031)."""
    p1 = pytester.makepyfile(
        """
        import pytest

        def idfunc(value):
            raise ValueError()
        @pytest.mark.parametrize("param", [], ids=idfunc)
        def test(param):
            pass
        """
    )
    result = pytester.runpytest(p1, "-v", "-rs")
    result.stdout.fnmatch_lines(
        [
            "* collected 1 item",
            "test_paramset_empty_no_idfunc* SKIPPED *",
            "SKIPPED [1] test_paramset_empty_no_idfunc.py:5: got empty parameter set for (param)",
            "*= 1 skipped in *",
        ]
    )


def test_mark_expressions_no_smear(pytester: Pytester) -> None:
    pytester.makepyfile(
        """
        import pytest

        class BaseTests(object):
            def test_something(self):
                pass

        @pytest.mark.FOO
        class TestFooClass(BaseTests):
            pass

        @pytest.mark.BAR
        class TestBarClass(BaseTests):
            pass
    """
    )

    reprec = pytester.inline_run("-m", "FOO")
    passed, skipped, failed = reprec.countoutcomes()
    dlist = reprec.getcalls("pytest_deselected")
    assert passed == 1
    assert skipped == failed == 0
    deselected_tests = dlist[0].items
    assert len(deselected_tests) == 1

    # Marks used to smear onto the shared base class function object, so that
    # -k FOO matched both subclasses; it no longer does.
    reprec_keywords = pytester.inline_run("-k", "FOO")
    passed_k, skipped_k, failed_k = reprec_keywords.countoutcomes()
    assert passed_k == 1
    assert skipped_k == failed_k == 0

    # -m matches marker names exactly, so the case has to match too.
    reprec_lower = pytester.inline_run("-m", "foo")
    assert reprec_lower.countoutcomes() == [0, 0, 0]


def test_addmarker_order(pytester) -> None:
    session = mock.Mock(spec=Collector)
    session.own_markers = []
    session._iter_own_markers_closest_first.return_value = session.own_markers
    session.parent = None
    session.nodeid = ""
    session.id = NodeId(path="")
    session.path = pytester.path
    node = Node.from_parent(session, name="Test")
    node.add_marker("foo")
    node.add_marker("bar")
    node.add_marker("baz", append=False)
    extracted = [x.name for x in node.iter_markers()]
    assert extracted == ["baz", "foo", "bar"]


@pytest.mark.filterwarnings("ignore")
def test_markers_from_parametrize(pytester: Pytester) -> None:
    """#3605"""
    pytester.makepyfile(
        """
        import pytest

        first_custom_mark = pytest.mark.custom_marker
        custom_mark = pytest.mark.custom_mark
        @pytest.fixture(autouse=True)
        def trigger(request):
            custom_mark = list(request.node.iter_markers('custom_mark'))
            print("Custom mark %s" % custom_mark)

        @custom_mark("custom mark non parametrized")
        def test_custom_mark_non_parametrized():
            print("Hey from test")

        @pytest.mark.parametrize(
            "obj_type",
            [
                first_custom_mark("first custom mark")("template"),
                pytest.param( # Think this should be recommended way?
                    "disk",
                    marks=custom_mark('custom mark1')
                ),
                custom_mark("custom mark2")("vm"),  # Tried also this
            ]
        )
        def test_custom_mark_parametrized(obj_type):
            print("obj_type is:", obj_type)
    """
    )

    result = pytester.runpytest()
    result.assert_outcomes(passed=4)


def test_pytest_param_id_requires_string() -> None:
    with pytest.raises(TypeError) as excinfo:
        pytest.param(id=True)  # type: ignore[arg-type]
    (msg,) = excinfo.value.args
    expected = (
        "Expected id to be a string or a `pytest.HIDDEN_PARAM` sentinel, "
        "got <class 'bool'>: True"
    )
    assert msg == expected


@pytest.mark.parametrize("s", (None, "hello world"))
def test_pytest_param_id_allows_none_or_string(s) -> None:
    assert pytest.param(id=s)


@pytest.mark.parametrize("expr", ("NOT internal_err", "NOT (internal_err)", "bogus="))
def test_marker_expr_eval_failure_handling(pytester: Pytester, expr) -> None:
    foo = pytester.makepyfile(
        """
        import pytest

        @pytest.mark.internal_err
        def test_foo():
            pass
        """
    )
    expected = f"ERROR: Wrong expression passed to '-m': {expr}: *"
    result = pytester.runpytest(foo, "-m", expr)
    result.stderr.fnmatch_lines([expected])
    assert result.ret == ExitCode.USAGE_ERROR


def test_mark_mro() -> None:
    xfail = pytest.mark.xfail

    @xfail("a")
    class A:
        pass

    @xfail("b")
    class B:
        pass

    @xfail("c")
    class C(A, B):
        pass

    from _pytest.mark.structures import get_unpacked_marks

    all_marks = get_unpacked_marks(C)

    assert all_marks == [xfail("b").mark, xfail("a").mark, xfail("c").mark]

    assert get_unpacked_marks(C, consider_mro=False) == [xfail("c").mark]


def test_pytestmark_accepts_any_sequence() -> None:
    """``pytestmark`` may be any sequence of marks, not just a list."""
    from _pytest.mark.structures import get_unpacked_marks

    xfail = pytest.mark.xfail

    class A:
        pytestmark: tuple[pytest.MarkDecorator, ...] = (xfail("a"), xfail("b"))

    class B(A):
        pytestmark = (xfail("c"),)

    assert get_unpacked_marks(A, consider_mro=False) == [
        xfail("a").mark,
        xfail("b").mark,
    ]
    assert get_unpacked_marks(B) == [
        xfail("a").mark,
        xfail("b").mark,
        xfail("c").mark,
    ]

    class Single:
        pytestmark = xfail("single")

    assert get_unpacked_marks(Single) == [xfail("single").mark]


def test_pytestmark_string_reports_the_string() -> None:
    """A ``str`` is not unpacked as a sequence, so the error names it."""
    from _pytest.mark.structures import get_unpacked_marks

    class Oops:
        pytestmark = "xfail"

    with pytest.raises(TypeError, match="got 'xfail' instead of Mark"):
        get_unpacked_marks(Oops)


def test_pytestmark_tuple_on_module_and_class(pytester: Pytester) -> None:
    """End to end: tuple ``pytestmark`` works at module and class level."""
    pytester.makepyfile(
        """
        import pytest

        pytestmark = (pytest.mark.mod_a, pytest.mark.mod_b)

        class TestBase:
            pytestmark = (pytest.mark.base,)

        class TestChild(TestBase):
            pytestmark = (pytest.mark.child,)

            def test_it(self, request):
                names = [mark.name for mark in request.node.iter_markers()]
                assert names == ["child", "base", "mod_a", "mod_b"]
        """
    )
    result = pytester.runpytest("-W", "ignore::pytest.PytestUnknownMarkWarning")
    result.assert_outcomes(passed=1)


# @pytest.mark.issue("https://github.com/pytest-dev/pytest/issues/10447")
def test_mark_fixture_order_mro(pytester: Pytester):
    """This ensures we walk marks of the mro starting with the base classes
    the action at a distance fixtures are taken as minimal example from a real project

    """
    foo = pytester.makepyfile(
        """
        import pytest

        @pytest.fixture
        def add_attr1(request):
            request.instance.attr1 = object()


        @pytest.fixture
        def add_attr2(request):
            request.instance.attr2 = request.instance.attr1


        @pytest.mark.usefixtures('add_attr1')
        class Parent:
            pass


        @pytest.mark.usefixtures('add_attr2')
        class TestThings(Parent):
            def test_attrs(self):
                assert self.attr1 == self.attr2
        """
    )
    result = pytester.runpytest(foo)
    result.assert_outcomes(passed=1)


def test_mark_usefixtures_order_unaffected_by_mro(pytester: Pytester) -> None:
    """Closest-first marker *lookup* must not reorder ``usefixtures`` setup.

    ``usefixtures`` markers compose rather than shadow each other, so they keep
    following ``own_markers`` storage order: base class before subclass, and
    stacked decorators bottom-up (#14329).
    """
    pytester.makepyfile(
        """
        import pytest

        order = []

        @pytest.fixture
        def mod(): order.append("mod")

        @pytest.fixture
        def base(): order.append("base")

        @pytest.fixture
        def first(): order.append("first")

        @pytest.fixture
        def second(): order.append("second")

        pytestmark = pytest.mark.usefixtures("mod")

        @pytest.mark.usefixtures("base")
        class Base:
            pass

        @pytest.mark.usefixtures("first")
        @pytest.mark.usefixtures("second")
        class TestThings(Base):
            def test_order(self):
                assert order == ["base", "second", "first", "mod"]
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)


def test_mark_parametrize_ids_unaffected_by_mro(pytester: Pytester) -> None:
    """Closest-first marker *lookup* must not reorder ``parametrize`` IDs.

    An inherited class-level ``parametrize`` keeps composing base-first, so the
    generated IDs stay what they were before #14329.
    """
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("a", ["x"])
        class Base:
            pass

        @pytest.mark.parametrize("b", [1])
        class TestChild(Base):
            def test_it(self, a, b):
                pass
        """
    )
    result = pytester.runpytest("--collect-only", "-q")
    result.stdout.fnmatch_lines(["*::TestChild::test_it[[]x-1[]]"])


def test_mark_mro_marker_object_reused_by_add_marker(pytester: Pytester) -> None:
    """A mark object applied via the MRO *and* added dynamically must not
    confuse the closest-first reordering of a Class collector (#14329)."""
    pytester.makeconftest(
        """
        import pytest

        shared = pytest.mark.foo("shared")

        def pytest_collectstart(collector):
            if getattr(collector, "name", None) == "TestChild":
                collector.obj  # resolve, so the MRO markers are in own_markers
                collector.add_marker(shared)
        """
    )
    pytester.makepyfile(
        """
        import pytest

        from conftest import shared

        @shared
        class TestBase:
            pass

        class TestChild(TestBase):
            def test_it(self, request):
                args = [m.args[0] for m in request.node.iter_markers("foo")]
                assert args == ["shared", "shared"]
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)


def test_mark_iter_markers_does_not_resolve_class_obj(pytester: Pytester) -> None:
    """Iterating a Class collector's markers must not force ``obj`` resolution.

    Importing the class is a side effect a plugin inspecting markers during
    collection has no reason to trigger, so without a resolved ``obj`` the
    stored ``own_markers`` are yielded as-is (#14329).
    """
    pytester.makeconftest(
        """
        import pytest

        seen = []

        def pytest_collectstart(collector):
            if getattr(collector, "name", None) == "TestChild":
                collector.add_marker(pytest.mark.foo("dynamic"))
                args = [m.args[0] for m in collector.iter_markers("foo")]
                seen.append((args, getattr(collector, "_obj", None) is None))

        def pytest_sessionfinish():
            assert seen == [(["dynamic"], True)], seen
        """
    )
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.foo(0)
        class TestBase:
            pass

        @pytest.mark.foo(1)
        class TestChild(TestBase):
            def test_it(self):
                pass
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)


@pytest.mark.parametrize(
    "rewrite, expected",
    [
        pytest.param(
            "collector.own_markers.insert(0, pytest.mark.foo('inserted').mark)",
            ["inserted", "child", "base"],
            id="insert-before-run",
        ),
        pytest.param(
            "collector.add_marker(pytest.mark.foo('prepended'), append=False)",
            ["prepended", "child", "base"],
            id="add_marker-prepend",
        ),
        pytest.param(
            "del collector.own_markers[0]",
            ["child"],
            id="run-broken",
        ),
    ],
)
def test_mark_class_own_markers_rewritten_by_plugin(
    pytester: Pytester, rewrite: str, expected: list[str]
) -> None:
    """A plugin shifting the MRO run in ``own_markers`` must not make marker
    iteration splice a stale run back in, losing or duplicating marks; a run
    it broke up is iterated as stored (#14329)."""
    pytester.makeconftest(
        f"""
        import pytest

        def pytest_collectstart(collector):
            if getattr(collector, "name", None) == "TestChild":
                collector.obj  # resolve, so the MRO run is recorded
                {rewrite}
        """
    )
    pytester.makepyfile(
        f"""
        import pytest

        @pytest.mark.foo("base")
        class TestBase:
            pass

        @pytest.mark.foo("child")
        class TestChild(TestBase):
            def test_it(self, request):
                args = [m.args[0] for m in request.node.iter_markers("foo")]
                assert args == {expected!r}
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)


def test_mark_class_own_markers_emptied_by_plugin(pytester: Pytester) -> None:
    """A plugin rewriting ``own_markers`` must not make marker iteration splice
    a stale MRO run back in (#14329)."""
    pytester.makeconftest(
        """
        import pytest

        def pytest_collectstart(collector):
            if getattr(collector, "name", None) == "TestChild":
                collector.obj  # resolve, so the MRO run is recorded
                collector.own_markers.clear()
        """
    )
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.foo(0)
        class TestBase:
            pass

        @pytest.mark.foo(1)
        class TestChild(TestBase):
            def test_it(self, request):
                assert list(request.node.iter_markers("foo")) == []
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=1)


def test_mark_parametrize_over_staticmethod(pytester: Pytester) -> None:
    """Check that applying marks works as intended on classmethods and staticmethods.

    Regression test for #12863.
    """
    pytester.makepyfile(
        """
        import pytest

        class TestClass:
            @pytest.mark.parametrize("value", [1, 2])
            @classmethod
            def test_classmethod_wrapper(cls, value: int):
                assert value in [1, 2]

            @classmethod
            @pytest.mark.parametrize("value", [1, 2])
            def test_classmethod_wrapper_on_top(cls, value: int):
                assert value in [1, 2]

            @pytest.mark.parametrize("value", [1, 2])
            @staticmethod
            def test_staticmethod_wrapper(value: int):
                assert value in [1, 2]

            @staticmethod
            @pytest.mark.parametrize("value", [1, 2])
            def test_staticmethod_wrapper_on_top(value: int):
                assert value in [1, 2]
        """
    )
    result = pytester.runpytest()
    result.assert_outcomes(passed=8)


def test_fixture_disallow_on_marked_functions() -> None:
    """Test that applying @pytest.fixture to a marked function errors (#3364)."""
    with pytest.raises(
        pytest.fail.Exception,
        match=r"Marks cannot be applied to fixtures",
    ):

        @pytest.fixture
        @pytest.mark.parametrize("example", ["hello"])
        @pytest.mark.usefixtures("tmp_path")
        def foo():
            raise NotImplementedError()


def test_fixture_disallow_marks_on_fixtures() -> None:
    """Test that applying a mark to a fixture errors (#3364)."""
    with pytest.raises(
        pytest.fail.Exception,
        match=r"Marks cannot be applied to fixtures",
    ):

        @pytest.mark.parametrize("example", ["hello"])
        @pytest.mark.usefixtures("tmp_path")
        @pytest.fixture
        def foo():
            raise NotImplementedError()


def test_fixture_disallowed_between_marks() -> None:
    """Test that applying a mark to a fixture errors (#3364)."""
    with pytest.raises(
        pytest.fail.Exception,
        match=r"Marks cannot be applied to fixtures",
    ):

        @pytest.mark.parametrize("example", ["hello"])
        @pytest.fixture
        @pytest.mark.usefixtures("tmp_path")
        def foo():
            raise NotImplementedError()


def test_module_getattr_without_attributeerror(pytester: Pytester) -> None:
    """
    Test that a helpful warning is emitted when a module-level
    __getattr__ returns None instead of raising AttributeError.

    Regression test for https://github.com/pytest-dev/pytest/issues/8265
    """
    pytester.makepyfile(
        """
        def __getattr__(key):
            # Bug: should raise AttributeError, but returns None
            return None

        def test_something():
            assert True
        """
    )
    result = pytester.runpytest("-W", "always::pytest.PytestCollectionWarning")
    result.stdout.fnmatch_lines(
        [
            "*PytestCollectionWarning*__getattr__*returns None*AttributeError*",
        ]
    )
    # The module is buggy (__getattr__ returns None for all attributes),
    # so no tests are collected, but pytest should NOT crash with a TypeError.
    assert result.ret != ExitCode.INTERNAL_ERROR


class TestPackageMarks:
    """``pytestmark`` in a package's ``__init__.py`` applies to its contents (#14737)."""

    def test_inherited_by_all_descendants(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            **{
                "pkg/__init__.py": "import pytest\npytestmark = pytest.mark.pkgmark",
                "pkg/test_a.py": "def test_a(): pass",
                "pkg/sub/__init__.py": "",
                "pkg/sub/test_sub.py": "def test_sub(): pass",
                "pkg/plain/test_plain.py": "def test_plain(): pass",
            }
        )
        pytester.makefile(".txt", **{"pkg/test_doc": ">>> 1\n1"})
        items, _ = pytester.inline_genitems("--doctest-glob=*.txt")
        assert len(items) == 4
        for item in items:
            found = list(item.iter_markers_with_node("pkgmark"))
            assert len(found) == 1, item.nodeid
            node, _ = found[0]
            assert isinstance(node, pytest.Package)
            assert node.name == "pkg"

        result = pytester.runpytest("--doctest-glob=*.txt", "-m", "not pkgmark")
        result.assert_outcomes(deselected=4)
        result = pytester.runpytest("--doctest-glob=*.txt", "-k", "pkgmark")
        result.assert_outcomes(passed=4)

    def test_non_python_only(self, pytester: Pytester) -> None:
        """Marks apply even when no Python test module is in the package."""
        pytester.makepyfile(
            **{"pkg/__init__.py": "import pytest\npytestmark = pytest.mark.pkgmark"}
        )
        pytester.makefile(".txt", **{"pkg/test_doc": ">>> 1\n1"})
        (item,) = pytester.getitems(pytester.path / "pkg")
        assert item.get_closest_marker("pkgmark") is not None

    def test_skip(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            **{
                "pkg/__init__.py": (
                    "import pytest\npytestmark = pytest.mark.skip(reason='off')"
                ),
                "pkg/test_a.py": "def test_a(): assert False",
            }
        )
        pytester.runpytest().assert_outcomes(skipped=1)
        pytester.runpytest("pkg/test_a.py").assert_outcomes(skipped=1)

    def test_collection_time_marks(self, pytester: Pytester) -> None:
        """Marks used while collecting (parametrize, usefixtures) apply too."""
        pytester.makeconftest("import pytest\n@pytest.fixture\ndef fx(): pass")
        pytester.makepyfile(
            **{
                "pkg/__init__.py": (
                    "import pytest\n"
                    "pytestmark = [\n"
                    "    pytest.mark.parametrize('x', [1, 2]),\n"
                    "    pytest.mark.usefixtures('fx'),\n"
                    "]"
                ),
                "pkg/test_a.py": (
                    "def test_a(x, request):\n    assert 'fx' in request.fixturenames"
                ),
            }
        )
        pytester.runpytest().assert_outcomes(passed=2)

    def test_init_module_does_not_duplicate(self, pytester: Pytester) -> None:
        """A collected __init__.py leaves its marks to the Package node."""
        pytester.makeini("[pytest]\npython_files = *.py")
        pytester.makepyfile(
            **{
                "pkg/__init__.py": (
                    "import pytest\n"
                    "pytestmark = pytest.mark.pkgmark\n"
                    "def test_in_init(): pass"
                ),
            }
        )
        (item,) = pytester.getitems(pytester.path / "pkg")
        found = list(item.iter_markers_with_node("pkgmark"))
        assert len(found) == 1
        assert isinstance(found[0][0], pytest.Package)

    def test_package_without_tests_not_imported(self, pytester: Pytester) -> None:
        """A package with only non-test subdirectories is not imported."""
        pytester.makepyfile("def test(): pass")
        pkg = pytester.mkpydir("foopkg")
        pkg.joinpath("__init__.py").write_text("assert False", encoding="utf-8")
        pkg.joinpath("data").mkdir()
        pkg.joinpath("data", "x.txt").write_text("x", encoding="utf-8")
        result = pytester.runpytest("--collect-only")
        assert result.ret == ExitCode.OK

    def test_marks_loaded_once(self, pytester: Pytester) -> None:
        """Collecting a package twice does not add its marks again."""
        pytester.makepyfile(
            **{
                "pkg/__init__.py": "import pytest\npytestmark = pytest.mark.pkgmark",
                "pkg/test_a.py": "def test_a(): pass",
            }
        )
        (item,) = pytester.getitems(pytester.path / "pkg")
        (package,) = (n for n in item.listchain() if isinstance(n, pytest.Package))
        list(package.collect())
        list(package.collect())
        assert [m.name for m in package.own_markers] == ["pkgmark"]
        assert "pkgmark" in item.keywords

    def test_not_duplicated_with_several_args(self, pytester: Pytester) -> None:
        """Two command line args in one package collect the package twice."""
        pytester.makepyfile(
            **{
                "pkg/__init__.py": "import pytest\npytestmark = pytest.mark.pkgmark",
                "pkg/test_a.py": "def test_a(): pass",
                "pkg/test_b.py": "def test_b(): pass",
            }
        )
        items, _ = pytester.inline_genitems("pkg/test_a.py", "pkg/test_b.py")
        assert len(items) == 2
        for item in items:
            assert len(list(item.iter_markers("pkgmark"))) == 1, item.nodeid

    @pytest.mark.parametrize("import_mode", ["prepend", "append", "importlib"])
    @pytest.mark.parametrize(
        "init",
        [
            pytest.param("pytestmark = 1", id="invalid-mark"),
            pytest.param("raise RuntimeError('broken')", id="broken-init"),
        ],
    )
    def test_failed_load_is_an_error_for_every_file(
        self, pytester: Pytester, init: str, import_mode: str
    ) -> None:
        """No test runs without the marks when they can't be loaded."""
        pytester.makepyfile(
            **{
                "pkg/__init__.py": init,
                "pkg/test_a.py": "def test_a(): pass",
                "pkg/test_b.py": "def test_b(): pass",
            }
        )
        pytester.makefile(
            ".txt", **{"pkg/test_c": ">>> 1\n1", "pkg/test_d": ">>> 1\n1"}
        )
        result = pytester.runpytest(
            "--doctest-glob=*.txt",
            "--continue-on-collection-errors",
            f"--import-mode={import_mode}",
        )
        result.assert_outcomes(errors=4)
        result.stdout.no_fnmatch_line("*cooperative constructor*")

    def test_custom_item_gets_module_marks_once(self, pytester: Pytester) -> None:
        """An item created before the module was imported has its marks once."""
        pytester.makeconftest(
            """
            import pytest

            class CustomItem(pytest.Item):
                def runtest(self): pass

            class CustomModule(pytest.Module):
                def collect(self):
                    yield CustomItem.from_parent(self, name="custom")

            def pytest_pycollect_makemodule(module_path, parent):
                return CustomModule.from_parent(parent, path=module_path)
            """
        )
        pytester.makepyfile("import pytest\npytestmark = pytest.mark.modmark")
        items, _ = pytester.inline_genitems()
        assert [m.name for m in items[0].iter_markers()] == ["modmark"]

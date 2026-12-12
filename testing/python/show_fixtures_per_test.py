from __future__ import annotations

from _pytest.pytester import Pytester


def test_should_show_no_output_when_zero_items(pytester: Pytester) -> None:
    result = pytester.runpytest("--fixtures-per-test")
    result.stdout.no_fnmatch_line("*fixtures used by*")
    assert result.ret == 0


def test_fixtures_in_module(pytester: Pytester) -> None:
    p = pytester.makepyfile(
        '''
        import pytest
        @pytest.fixture
        def _arg0():
            """hidden arg0 fixture"""
        @pytest.fixture
        def arg1():
            """arg1 docstring"""
        def test_arg1(arg1):
            pass
    '''
    )

    result = pytester.runpytest("--fixtures-per-test", p)
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_arg1*",
            "*(test_fixtures_in_module.py:8)*",
            "arg1 -- test_fixtures_in_module.py:5",
            "    arg1 docstring",
        ]
    )
    result.stdout.no_fnmatch_line("*_arg0*")


def test_fixtures_in_conftest(pytester: Pytester) -> None:
    pytester.makeconftest(
        '''
        import pytest
        @pytest.fixture
        def arg1():
            """arg1 docstring"""
        @pytest.fixture
        def arg2():
            """arg2 docstring"""
        @pytest.fixture
        def arg3(arg1, arg2):
            """arg3
            docstring
            """
    '''
    )
    p = pytester.makepyfile(
        """
        def test_arg2(arg2):
            pass
        def test_arg3(arg3):
            pass
    """
    )
    result = pytester.runpytest("--fixtures-per-test", p)
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_arg2*",
            "*(test_fixtures_in_conftest.py:1)*",
            "arg2 -- conftest.py:5",
            "    arg2 docstring",
            "*fixtures used by test_arg3*",
            "*(test_fixtures_in_conftest.py:3)*",
            "arg1 -- conftest.py:2",
            "    arg1 docstring",
            "arg2 -- conftest.py:5",
            "    arg2 docstring",
            "arg3 -- conftest.py:8",
            "    arg3",
        ]
    )


def test_should_show_fixtures_used_by_test(pytester: Pytester) -> None:
    pytester.makeconftest(
        '''
        import pytest
        @pytest.fixture
        def arg1():
            """arg1 from conftest"""
        @pytest.fixture
        def arg2():
            """arg2 from conftest"""
    '''
    )
    p = pytester.makepyfile(
        '''
        import pytest
        @pytest.fixture
        def arg1():
            """arg1 from testmodule"""
        def test_args(arg1, arg2):
            pass
    '''
    )
    result = pytester.runpytest("--fixtures-per-test", p)
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_args*",
            "*(test_should_show_fixtures_used_by_test.py:5)*",
            "arg1 -- test_should_show_fixtures_used_by_test.py:2",
            "    arg1 from testmodule",
            "arg2 -- conftest.py:5",
            "    arg2 from conftest",
        ]
    )


def test_verbose_include_private_fixtures_and_loc(pytester: Pytester) -> None:
    pytester.makeconftest(
        '''
        import pytest
        @pytest.fixture
        def _arg1():
            """_arg1 from conftest"""
        @pytest.fixture
        def arg2(_arg1):
            """arg2 from conftest"""
    '''
    )
    p = pytester.makepyfile(
        '''
        import pytest
        @pytest.fixture
        def arg3():
            """arg3 from testmodule"""
        def test_args(arg2, arg3):
            pass
    '''
    )
    result = pytester.runpytest("--fixtures-per-test", "-v", p)
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_args*",
            "*(test_verbose_include_private_fixtures_and_loc.py:5)*",
            "_arg1 -- conftest.py:2",
            "    _arg1 from conftest",
            "arg2 -- conftest.py:5",
            "    arg2 from conftest",
            "arg3 -- test_verbose_include_private_fixtures_and_loc.py:2",
            "    arg3 from testmodule",
        ]
    )


def test_doctest_items(pytester: Pytester) -> None:
    pytester.makepyfile(
        '''
        def foo():
            """
            >>> 1 + 1
            2
            """
    '''
    )
    pytester.maketxtfile(
        """
        >>> 1 + 1
        2
    """
    )
    result = pytester.runpytest(
        "--fixtures-per-test", "--doctest-modules", "--doctest-glob=*.txt", "-v"
    )
    assert result.ret == 0

    result.stdout.fnmatch_lines(["*collected 2 items*"])


def test_doctest_items_with_fixtures(pytester: Pytester) -> None:
    """Doctest items that use fixtures should not crash --fixtures-per-test (#15051)."""
    pytester.makeconftest(
        """
        import pytest

        @pytest.fixture(autouse=True)
        def sample_fixture():
            \"\"\"Sample fixture docstring.\"\"\"
            return 42
        """
    )
    pytester.makepyfile(
        test_mod='''
        def foo():
            """
            >>> 1 + 1
            2
            """
        '''
    )
    pytester.maketxtfile(
        test_doc="""
        >>> 1 + 1
        2
        """
    )
    result = pytester.runpytest(
        "--fixtures-per-test", "--doctest-modules", "--doctest-glob=*.txt", "-v"
    )
    assert result.ret == 0
    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_doc.txt*",
            "*(test_doc.txt:1)*",
            "*sample_fixture -- conftest.py:3*",
            "*Sample fixture docstring.*",
            "*fixtures used by test_mod.foo*",
            "*(test_mod.py:2)*",
            "*sample_fixture -- conftest.py:3*",
        ]
    )


def test_custom_item_without_function_and_lineno(pytester: Pytester) -> None:
    """Custom items without .function or lineno fall back to relative path (#15051)."""
    pytester.makeconftest(
        """
        import pytest

        @pytest.fixture(autouse=True)
        def custom_fix():
            \"\"\"Custom fixture docstring.\"\"\"
            return "ok"

        class CustomItem(pytest.Item):
            def __init__(self, name, parent):
                super().__init__(name, parent)
                fm = self.session._fixturemanager
                self._fixtureinfo = fm.getfixtureinfo(node=self, func=None, cls=None)

            def runtest(self):
                pass

            def reportinfo(self):
                return self.path, None, self.name

        class CustomFile(pytest.File):
            def collect(self):
                yield CustomItem.from_parent(self, name="custom_item")

        def pytest_collect_file(file_path, parent):
            if file_path.suffix == ".custom":
                return CustomFile.from_parent(parent, path=file_path)
        """
    )
    pytester.makefile(".custom", example="")
    result = pytester.runpytest("--fixtures-per-test")
    assert result.ret == 0
    result.stdout.fnmatch_lines(
        [
            "*fixtures used by custom_item*",
            "*(example.custom)*",
            "*custom_fix -- conftest.py:3*",
            "*Custom fixture docstring.*",
        ]
    )


def test_multiline_docstring_in_module(pytester: Pytester) -> None:
    p = pytester.makepyfile(
        '''
        import pytest
        @pytest.fixture
        def arg1():
            """Docstring content that spans across multiple lines,
            through second line,
            and through third line.

            Docstring content that extends into a second paragraph.

            Docstring content that extends into a third paragraph.
            """
        def test_arg1(arg1):
            pass
    '''
    )

    result = pytester.runpytest("--fixtures-per-test", p)
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_arg1*",
            "*(test_multiline_docstring_in_module.py:12)*",
            "arg1 -- test_multiline_docstring_in_module.py:2",
            "    Docstring content that spans across multiple lines,",
            "    through second line,",
            "    and through third line.",
        ]
    )


def test_verbose_include_multiline_docstring(pytester: Pytester) -> None:
    p = pytester.makepyfile(
        '''
        import pytest
        @pytest.fixture
        def arg1():
            """Docstring content that spans across multiple lines,
            through second line,
            and through third line.

            Docstring content that extends into a second paragraph.

            Docstring content that extends into a third paragraph.
            """
        def test_arg1(arg1):
            pass
    '''
    )

    result = pytester.runpytest("--fixtures-per-test", "-v", p)
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_arg1*",
            "*(test_verbose_include_multiline_docstring.py:12)*",
            "arg1 -- test_verbose_include_multiline_docstring.py:2",
            "    Docstring content that spans across multiple lines,",
            "    through second line,",
            "    and through third line.",
            "    ",
            "    Docstring content that extends into a second paragraph.",
            "    ",
            "    Docstring content that extends into a third paragraph.",
        ]
    )


def test_should_not_show_direct_param_fixtures(pytester: Pytester) -> None:
    """A direct-param fixture is a helper fixture created as an implementation
    detail of direct parametrization.

    These fixtures should not be included in the output because they don't
    satisfy user expectations for how fixtures are created and used (#11295).
    """
    pytester.makepyfile(
        """
        import pytest

        @pytest.mark.parametrize("x", [1])
        def test_pseudo_fixture(x):
            pass
        """
    )
    result = pytester.runpytest("--fixtures-per-test")
    result.stdout.no_fnmatch_line("*fixtures used by*")
    assert result.ret == 0


def test_should_show_parametrized_fixtures_used_by_test(pytester: Pytester) -> None:
    """A fixture with parameters should be included if it was created using
    the @pytest.fixture decorator, including those that are indirectly
    parametrized."""
    pytester.makepyfile(
        '''
        import pytest

        @pytest.fixture(params=['a', 'b'])
        def directly(request):
            """parametrized fixture"""
            return request.param

        @pytest.fixture
        def indirectly(request):
            """indirectly parametrized fixture"""
            return request.param

        def test_directly_parametrized_fixture(directly):
            pass

        @pytest.mark.parametrize("indirectly", ["a", "b"], indirect=True)
        def test_indirectly_parametrized_fixture(indirectly):
            pass
        '''
    )
    result = pytester.runpytest("--fixtures-per-test")
    assert result.ret == 0

    result.stdout.fnmatch_lines(
        [
            "*fixtures used by test_directly_parametrized_fixture*",
            "*(test_should_show_parametrized_fixtures_used_by_test.py:13)*",
            "directly -- test_should_show_parametrized_fixtures_used_by_test.py:3",
            "    parametrized fixture",
            "*fixtures used by test_directly_parametrized_fixture*",
            "*(test_should_show_parametrized_fixtures_used_by_test.py:13)*",
            "directly -- test_should_show_parametrized_fixtures_used_by_test.py:3",
            "    parametrized fixture",
            "*fixtures used by test_indirectly_parametrized_fixture*",
            "*(test_should_show_parametrized_fixtures_used_by_test.py:16)*",
            "indirectly -- test_should_show_parametrized_fixtures_used_by_test.py:8",
            "    indirectly parametrized fixture",
            "*fixtures used by test_indirectly_parametrized_fixture*",
            "*(test_should_show_parametrized_fixtures_used_by_test.py:16)*",
            "indirectly -- test_should_show_parametrized_fixtures_used_by_test.py:8",
            "    indirectly parametrized fixture",
        ]
    )

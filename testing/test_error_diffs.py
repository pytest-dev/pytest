"""
Tests and examples for correct "+/-" usage in error diffs.

See https://github.com/pytest-dev/pytest/issues/3333 for details.

"""

from __future__ import annotations

from _pytest.pytester import Pytester
import pytest


TESTCASES = [
    pytest.param(
        """
        def test_this():
            result =   [1, 4, 3]
            expected = [1, 2, 3]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       assert [1, 4, 3] == [1, 2, 3]
        E         At index 1 diff: 4 != 2
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               1,
        E         -     2,
        E         ?     ^
        E         +     4,
        E         ?     ^
        E               3,
        E           ]
        """,
        id="Compare lists, one item differs",
    ),
    pytest.param(
        """
        def test_this():
            result =   [1, 2, 3]
            expected = [1, 2]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       assert [1, 2, 3] == [1, 2]
        E         Left contains one more item: 3
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               1,
        E               2,
        E         +     3,
        E           ]
        """,
        id="Compare lists, one extra item",
    ),
    pytest.param(
        """
        def test_this():
            result =   [1, 3]
            expected = [1, 2, 3]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       assert [1, 3] == [1, 2, 3]
        E         At index 1 diff: 3 != 2
        E         Right contains one more item: 2
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               1,
        E         -     2,
        E               3,
        E           ]
        """,
        id="Compare lists, one item missing",
    ),
    pytest.param(
        """
        def test_this():
            result =   [1, 2, 3]
            expected = [1, 2, 0, 3]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       assert [1, 2, 3] == [1, 2, 0, 3]
        E         At index 2 diff: 3 != 0
        E         Right contains one more item: 0
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               1,
        E               2,
        E         -     0,
        E               3,
        E           ]
        """,
        id="Compare lists, one extra item inserted mid-list",
    ),
    pytest.param(
        """
        def test_this():
            result =   (1, 4, 3)
            expected = (1, 2, 3)
            assert result == expected
        """,
        """
        >       assert result == expected
        E       assert (1, 4, 3) == (1, 2, 3)
        E         At index 1 diff: 4 != 2
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           (
        E               1,
        E         -     2,
        E         ?     ^
        E         +     4,
        E         ?     ^
        E               3,
        E           )
        """,
        id="Compare tuples",
    ),
    pytest.param(
        """
        def test_this():
            result =   {1, 3, 4}
            expected = {1, 2, 3}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       assert {1, 3, 4} == {1, 2, 3}
        E         Extra items in the left set:
        E         4
        E         Extra items in the right set:
        E         2
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               1,
        E         -     2,
        E               3,
        E         +     4,
        E           }
        """,
        id="Compare sets",
    ),
    pytest.param(
        """
        def test_this():
            result =   {1: 'spam', 3: 'eggs'}
            expected = {1: 'spam', 2: 'eggs'}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert {1: 'spam', 3: 'eggs'} == {1: 'spam', 2: 'eggs'}
        E         Common items:
        E         {1: 'spam'}
        E         Left contains 1 more item:
        E         {3: 'eggs'}
        E         Right contains 1 more item:
        E         {2: 'eggs'}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               1: 'spam',
        E         -     2: 'eggs',
        E         ?     ^
        E         +     3: 'eggs',
        E         ?     ^
        E           }
        """,
        id="Compare dicts with differing keys",
    ),
    pytest.param(
        """
        def test_this():
            result =   {1: 'spam', 2: 'eggs'}
            expected = {1: 'spam', 2: 'bacon'}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert {1: 'spam', 2: 'eggs'} == {1: 'spam', 2: 'bacon'}
        E         Common items:
        E         {1: 'spam'}
        E         Differing items:
        E         {2: 'eggs'} != {2: 'bacon'}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               1: 'spam',
        E         -     2: 'bacon',
        E         +     2: 'eggs',
        E           }
        """,
        id="Compare dicts with differing values",
    ),
    pytest.param(
        """
        def test_this():
            result =   {1: 'spam', 2: 'eggs'}
            expected = {1: 'spam', 3: 'bacon'}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert {1: 'spam', 2: 'eggs'} == {1: 'spam', 3: 'bacon'}
        E         Common items:
        E         {1: 'spam'}
        E         Left contains 1 more item:
        E         {2: 'eggs'}
        E         Right contains 1 more item:
        E         {3: 'bacon'}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               1: 'spam',
        E         -     3: 'bacon',
        E         +     2: 'eggs',
        E           }
        """,
        id="Compare dicts with differing items",
    ),
    pytest.param(
        """
        def test_this():
            result =   "spmaeggs"
            expected = "spameggs"
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert 'spmaeggs' == 'spameggs'
        E         - spameggs
        E         ?    -
        E         + spmaeggs
        E         ?   +
        """,
        id="Compare strings",
    ),
    pytest.param(
        """
        def test_this():
            result =   "spam bacon eggs"
            assert "bacon" not in result
        """,
        """
        >       assert "bacon" not in result
        E       AssertionError: assert 'bacon' not in 'spam bacon eggs'
        E         'bacon' is contained here:
        E           spam bacon eggs
        E         ?      +++++
        """,
        id='Test "not in" string',
    ),
    pytest.param(
        """
        from unittest.mock import ANY

        def test_this():
            result =   [{'id': 1, 'val': 5}]
            expected = [{'id': ANY, 'val': 4}]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert [{'id': 1, 'val': 5}] == [{'id': <ANY>, 'val': 4}]
        E         At index 0 diff: {'id': 1, 'val': 5} != {'id': <ANY>, 'val': 4}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               {
        E                   'id': 1,
        E         -         'val': 4,
        E         ?                ^
        E         +         'val': 5,
        E         ?                ^
        E               },
        E           ]
        """,
        id="Compare list of dicts with mock.ANY (#3638)",
    ),
    pytest.param(
        """
        from unittest.mock import ANY

        def test_this():
            result =   [{'id': 1}, {'id': 2, 'val': 5}]
            expected = [{'id': ANY}, {'id': ANY, 'val': 4}]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert [{'id': 1}, {'id': 2, 'val': 5}] == [{'id': <ANY>}, {'id': <ANY>, 'val': 4}]
        E         At index 1 diff: {'id': 2, 'val': 5} != {'id': <ANY>, 'val': 4}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               {
        E                   'id': 1,
        E               },
        E               {
        E                   'id': 2,
        E         -         'val': 4,
        E         ?                ^
        E         +         'val': 5,
        E         ?                ^
        E               },
        E           ]
        """,
        id="Compare list of dicts with repeated mock.ANY (#3638)",
    ),
    pytest.param(
        """
        from unittest.mock import ANY

        def test_this():
            result =   {'id': 1, 'val': 5}
            expected = {'id': ANY, 'val': 4}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert {'id': 1, 'val': 5} == {'id': <ANY>, 'val': 4}
        E         Common items:
        E         {'id': 1}
        E         Differing items:
        E         {'val': 5} != {'val': 4}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               'id': 1,
        E         -     'val': 4,
        E         ?            ^
        E         +     'val': 5,
        E         ?            ^
        E           }
        """,
        id="Compare dicts with mock.ANY (#3638)",
    ),
    pytest.param(
        """
        class MyStrSubclass(str):
            def __repr__(self):
                return f"{type(self).__name__}({super().__repr__()})"

        def test_this():
            result =   {"foo": "foo", "one": 2}
            expected = {"foo": MyStrSubclass("foo"), "one": 1}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert {'foo': 'foo', 'one': 2} == {'foo': MyStrSubclass('foo'), 'one': 1}
        E         Common items:
        E         {'foo': 'foo'}
        E         Differing items:
        E         {'one': 2} != {'one': 1}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               'foo': 'foo',
        E         -     'one': 1,
        E         ?            ^
        E         +     'one': 2,
        E         ?            ^
        E           }
        """,
        id="Compare dicts with equal str subclass value (#3638)",
    ),
    pytest.param(
        """
        def test_this():
            result =   [{'id': 1, 'val': 5}]
            expected = [{'id': 2, 'val': 4}]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert [{'id': 1, 'val': 5}] == [{'id': 2, 'val': 4}]
        E         At index 0 diff: {'id': 1, 'val': 5} != {'id': 2, 'val': 4}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               {
        E         -         'id': 2,
        E         ?               ^
        E         +         'id': 1,
        E         ?               ^
        E         -         'val': 4,
        E         ?                ^
        E         +         'val': 5,
        E         ?                ^
        E               },
        E           ]
        """,
        id="Genuinely differing values are still marked (#3638)",
    ),
    pytest.param(
        """
        from unittest.mock import ANY

        def test_this():
            result =   [{'id': ANY, 'val': 5}]
            expected = [{'id': 1, 'val': 4}]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert [{'id': <ANY>, 'val': 5}] == [{'id': 1, 'val': 4}]
        E         At index 0 diff: {'id': <ANY>, 'val': 5} != {'id': 1, 'val': 4}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               {
        E                   'id': <ANY>,
        E         -         'val': 4,
        E         ?                ^
        E         +         'val': 5,
        E         ?                ^
        E               },
        E           ]
        """,
        id="Compare list of dicts with mock.ANY on the left (#3638)",
    ),
    pytest.param(
        """
        class MyStrSubclass(str):
            def __repr__(self):
                return f"{type(self).__name__}({super().__repr__()})"

        def test_this():
            result =   {"foo": MyStrSubclass("foo"), "one": 2}
            expected = {"foo": "foo", "one": 1}
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert {'foo': MyStrSubclass('foo'), 'one': 2} == {'foo': 'foo', 'one': 1}
        E         Common items:
        E         {'foo': MyStrSubclass('foo')}
        E         Differing items:
        E         {'one': 2} != {'one': 1}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           {
        E               'foo': MyStrSubclass('foo'),
        E         -     'one': 1,
        E         ?            ^
        E         +     'one': 2,
        E         ?            ^
        E           }
        """,
        id="Compare dicts with equal str subclass value on the left (#3638)",
    ),
    pytest.param(
        """
        def test_this():
            result =   [{'id': 1, 'val': 5}]
            expected = [{'id': True, 'val': 4}]
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert [{'id': 1, 'val': 5}] == [{'id': True, 'val': 4}]
        E         At index 0 diff: {'id': 1, 'val': 5} != {'id': True, 'val': 4}
        E         Full diff: (-: missing in left side, +: extra in left side)
        E           [
        E               {
        E                   'id': 1,
        E         -         'val': 4,
        E         ?                ^
        E         +         'val': 5,
        E         ?                ^
        E               },
        E           ]
        """,
        id="Equal plain literals with different reprs are common (#3638)",
    ),
    pytest.param(
        """
        from dataclasses import dataclass

        @dataclass
        class A:
            a: int
            b: str

        def test_this():
            result =   A(1, 'spam')
            expected = A(2, 'spam')
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert A(a=1, b='spam') == A(a=2, b='spam')
        E         Matching attributes:
        E         ['b']
        E         Differing attributes:
        E         ['a']
        E         Drill down into differing attribute a:
        E           a: 1 != 2
        """,
        id="Compare data classes",
    ),
    pytest.param(
        """
        import attr

        @attr.s(auto_attribs=True)
        class A:
            a: int
            b: str

        def test_this():
            result =   A(1, 'spam')
            expected = A(1, 'eggs')
            assert result == expected
        """,
        """
        >       assert result == expected
        E       AssertionError: assert A(a=1, b='spam') == A(a=1, b='eggs')
        E         Matching attributes:
        E         ['a']
        E         Differing attributes:
        E         ['b']
        E         Drill down into differing attribute b:
        E           b: 'spam' != 'eggs'
        E           - eggs
        E           + spam
        """,
        id="Compare attrs classes",
    ),
]


@pytest.mark.parametrize("code, expected", TESTCASES)
def test_error_diff(code: str, expected: str, pytester: Pytester) -> None:
    expected_lines = [line.lstrip() for line in expected.splitlines()]
    p = pytester.makepyfile(code)
    result = pytester.runpytest(p, "-vv")
    result.stdout.fnmatch_lines(expected_lines)
    assert result.ret == 1


def test_align_equal_items_edge_cases() -> None:
    """Raising ``__eq__`` and cycles leave the right side unchanged (#3638)."""
    from _pytest.assertion._compare_sequence import _align_equal_items

    class BadEq:
        def __eq__(self, other: object) -> bool:
            raise RuntimeError("boom")

    right = [BadEq()]
    assert _align_equal_items([1], right) is right

    left: list[object] = [1]
    left.append(left)
    cyclic: list[object] = [2]
    cyclic.append(cyclic)
    assert _align_equal_items(left, cyclic) is cyclic


def test_align_equal_items_depth_limit() -> None:
    """Nesting beyond the depth limit is left as is (#3638)."""
    from _pytest.assertion._compare_sequence import _align_equal_items
    from _pytest.assertion._compare_sequence import _ALIGN_MAX_DEPTH

    def nest(leaf: object, depth: int) -> object:
        for _ in range(depth):
            leaf = [leaf, 0]
        return leaf

    right = nest(None, _ALIGN_MAX_DEPTH + 1)
    aligned = _align_equal_items(nest(1, _ALIGN_MAX_DEPTH + 1), right)
    for _ in range(_ALIGN_MAX_DEPTH):
        assert isinstance(aligned, list)
        aligned = aligned[0]
    assert aligned == [None, 0]

    deep = nest(None, 5000)
    _align_equal_items(nest(1, 5000), deep)  # must not raise

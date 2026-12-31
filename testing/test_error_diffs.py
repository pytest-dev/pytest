"""
Tests and examples for correct "+/-" usage in error diffs.

See https://github.com/pytest-dev/pytest/issues/3333 for details.

"""

from __future__ import annotations

from collections.abc import Iterable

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


def _structural_diff(left: object, right: object) -> list[str]:
    from _pytest._io.pprint import PrettyPrinter
    from _pytest.assertion._compare_sequence import _StructuralDiff

    return [
        line.rstrip() for line in _StructuralDiff(PrettyPrinter()).diff(left, right)
    ]


def test_structural_diff_edge_cases() -> None:
    """Raising ``__eq__`` and cycles fall back to a text diff (#3638)."""

    class BadEq:
        def __eq__(self, other: object) -> bool:
            raise RuntimeError("boom")

        def __repr__(self) -> str:
            return "BadEq()"

    assert _structural_diff([1], [BadEq()]) == [
        "  [",
        "-     BadEq(),",
        "+     1,",
        "  ]",
    ]

    left: list[object] = [1]
    left.append(left)
    cyclic: list[object] = [2]
    cyclic.append(cyclic)
    out = _structural_diff(left, cyclic)
    assert "-     2," in out
    assert "+     1," in out

    assert _structural_diff([1], [1]) == ["  [", "      1,", "  ]"]


def test_structural_diff_depth_limit() -> None:
    """Nesting beyond the depth limit is diffed as text, without raising (#3638)."""

    def nest(leaf: object, depth: int) -> object:
        for _ in range(depth):
            leaf = [leaf, 0]
        return leaf

    out = _structural_diff(nest(1, 40), nest(None, 40))
    assert any(line.startswith("-") for line in out)
    assert any(line.startswith("+") for line in out)


def test_structural_diff_aligns_items_by_equality() -> None:
    """An inserted and a removed item do not shift every item between them."""
    right = [{"k": i} for i in range(6)]
    left = [dict(x) for x in right]
    del left[1]
    left.insert(4, {"k": 99})
    out = _structural_diff(left, right)
    changed = [line for line in out if line[:1] in "-+?"]
    assert changed == [
        "-     {",
        "-         'k': 1,",
        "-     },",
        "+     {",
        "+         'k': 99,",
        "+     },",
    ]


def test_structural_diff_unhashable_items_match_by_text() -> None:
    """Unhashable items without structure are matched by their text, so an
    insertion and a removal stay local (#3638)."""

    class Obj:
        def __init__(self, v: object) -> None:
            self.v = v

        def __eq__(self, other: object) -> bool:
            return isinstance(other, Obj) and (self.v == other.v) is True

        def __repr__(self) -> str:
            return f"Obj({self.v})"

    from unittest.mock import ANY

    right = [Obj(i) for i in range(40)]
    left = [Obj(i) for i in range(40)]
    del left[5]  # removed
    left.insert(20, Obj(99))  # inserted
    right[30] = Obj(-30)  # changed in place
    right[32] = Obj(ANY)  # equal, but its text differs
    right.append(Obj(100))  # removed at the end, next to a change
    left.append(Obj(101))
    left.append(Obj(102))  # extra at the end
    right.append(Obj(200))  # common suffix
    left.append(Obj(200))
    out = _structural_diff(left, right)
    changed = [line for line in out if line[:1] in "-+"]
    assert changed == [
        "-     Obj(5),",
        "+     Obj(99),",
        "-     Obj(-30),",
        "+     Obj(30),",
        "-     Obj(100),",
        "+     Obj(101),",
        "+     Obj(102),",
    ]
    assert "      Obj(32)," in out
    assert out[-2:] == ["      Obj(200),", "  ]"]


def test_structural_diff_dict_moved_and_renamed_keys() -> None:
    """Keys present on both sides are diffed by value even when moved;
    renamed keys are diffed as text (#3638)."""
    right = {"a": 1, "b": 2, "c": 3, "d": 4}
    left = {"a": 1, "c": 3, "x": 2, "b": 5, "d": 4}
    out = _structural_diff(left, right)
    changed = [line for line in out if line[:1] in "-+"]
    assert changed == ["+     'x': 2,", "-     'b': 2,", "+     'b': 5,"]

    right = {"a": 1, "b": 2, "m": 0, "c": 3}
    left = {"a": 1, "c": 3, "b": 2, "x": 4}
    out = _structural_diff(left, right)
    assert [line for line in out if line[:1] in "-+"] == [
        "-     'm': 0,",
        "+     'x': 4,",
    ]


def _folded_diff(left: Iterable[object], right: Iterable[object]) -> list[str]:
    from _pytest.assertion._compare_sequence import _compare_eq_iterable

    def highlighter(source: str, lexer: str = "python") -> str:
        return source

    out = list(_compare_eq_iterable(left, right, highlighter, verbose=1))
    return out[2:]  # drop the blank line and the "Full diff" header


def test_full_diff_folds_equal_runs_at_verbosity_1() -> None:
    """At -v, runs of equal items are folded to 3 items around each change;
    -vv keeps the full dump (#3638)."""
    left = list(range(20))
    right = list(range(20))
    right[10] = -10
    assert _folded_diff(left, right) == [
        "  [",
        "      ...  # 7 equal items",
        "      7,",
        "      8,",
        "      9,",
        "-     -10,",
        "?     -",
        "+     10,",
        "      11,",
        "      12,",
        "      13,",
        "      ...  # 6 equal items",
        "  ]",
    ]


def test_full_diff_folds_long_equal_items() -> None:
    """Equal context items longer than 10 lines become one line (#3638)."""
    big = list(range(20))
    left = [0, 1, 2, 3, big, 5, 6, 7, 8]
    right = [0, 1, 2, 3, big, -5, 6, 7, 8]
    assert _folded_diff(left, right) == [
        "  [",
        "      ...  # 2 equal items",
        "      2,",
        "      3,",
        "      [...],",
        "-     -5,",
        "?     -",
        "+     5,",
        "      6,",
        "      7,",
        "      8,",
        "  ]",
    ]


def test_full_diff_folds_dicts() -> None:
    """Dict entries fold like list items; removed keys flush the run (#3638)."""
    right = {k: i for i, k in enumerate("abcdefghij")}
    left = dict(right)
    del left["b"]
    left["e"] = -1
    out = _folded_diff(left, right)
    assert out == [
        "  {",
        "      'a': 0,",
        "-     'b': 1,",
        "      'c': 2,",
        "      'd': 3,",
        "-     'e': 4,",
        "?          ^",
        "+     'e': -1,",
        "?          ^^",
        "      'f': 5,",
        "      'g': 6,",
        "      'h': 7,",
        "      ...  # 2 equal items",
        "  }",
    ]


def test_ndiff_skips_intraline_hints_for_large_blocks() -> None:
    """Large replaced blocks are shown line by line without the quadratic
    intraline pass; small ones keep ndiff's output (#7206)."""
    import difflib

    from _pytest.assertion.compare_text import _ndiff_lines as _ndiff

    small_a = ["spam", "eggs", "ham"]
    small_b = ["spam", "eggz", "ham"]
    assert list(_ndiff(small_a, small_b)) == list(difflib.ndiff(small_a, small_b))

    a = [f"line {i:03}" for i in range(40)] + ["same"] + ["value 1", "y"]
    b = [f"line {i:03}!" for i in range(41)] + ["same"] + ["value 2", "y"]
    out = list(_ndiff(a, b))
    # The 40x41 block: every line shown, removed side first as it is shorter.
    assert out[:40] == [f"- line {i:03}" for i in range(40)]
    assert out[40:81] == [f"+ line {i:03}!" for i in range(41)]
    # Equal lines and a small replaced block after it are as ndiff shows them.
    assert out[81:] == [
        "  same",
        "- value 1",
        "?       ^\n",
        "+ value 2",
        "?       ^\n",
        "  y",
    ]

    out = list(_ndiff([f"{i}" for i in range(41)], [f"{i}!" for i in range(40)]))
    assert out[0] == "+ 0!"  # the shorter block first, like ndiff


def test_mixed_bytes_and_bytearray_line_up_by_content() -> None:
    """A long bytes/bytearray pair only marks the lines whose bytes differ;
    a short pair keeps the plain repr diff (#7206)."""
    out = _structural_diff(b"x" * 150 + b"y", bytearray(b"x" * 150 + b"q"))
    assert [line for line in out if line[:1] in "-+"] == [
        "- bytearray(",
        "+ bytes(",
        "-     b'xxxxxxq'",
        "+     b'xxxxxxy'",
    ]
    assert out[-1] == "  )"

    assert _structural_diff(b"spam", bytearray(b"eggs")) == [
        "- bytearray(b'eggs')",
        "+ b'spam'",
    ]


def test_ndiff_keeps_repeated_equal_lines_in_large_input() -> None:
    """Lines repeated many times are junk to SequenceMatcher; equal leading
    and trailing ones still show as unchanged (#7206)."""
    from _pytest.assertion.compare_text import _ndiff_lines as _ndiff

    a = ["zero"] * 300 + ["one"] + ["zero"] * 300
    b = ["zero"] * 300 + ["two"] + ["zero"] * 300
    out = list(_ndiff(a, b))
    assert [line for line in out if line[:1] in "-+"] == ["- one", "+ two"]
    assert len(out) == 602


def test_issue_7206_example_shows_only_the_changed_line() -> None:
    """The #7206 example: a 64 KiB bytes/bytearray pair at -vv shows the type
    line and the one changed content line, quickly."""
    out = _structural_diff(b"\x00" * 0xFFFF + b"\x01", bytearray(0x10000))
    changed = [line for line in out if line[:1] in "-+"]
    assert changed == [
        "- bytearray(",
        "+ bytes(",
        "-     b'" + "\\x00" * 16 + "'",
        "+     b'" + "\\x00" * 15 + "\\x01'",
    ]

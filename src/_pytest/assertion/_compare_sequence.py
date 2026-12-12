from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Iterator
from collections.abc import Sequence

from _pytest._io.pprint import PrettyPrinter
from _pytest._io.saferepr import saferepr
from _pytest.assertion._typing import _HighlightFunc
from _pytest.assertion._typing import NO_TRUNCATION_BUDGET
from _pytest.assertion._typing import TruncationBudget
from _pytest.assertion.compare_text import _ndiff
from _pytest.compat import running_on_ci


def _compare_eq_iterable(
    left: Iterable[object],
    right: Iterable[object],
    highlighter: _HighlightFunc,
    verbose: int = 0,
    truncation_budget: TruncationBudget = NO_TRUNCATION_BUDGET,
) -> Iterator[str]:
    if verbose <= 0 and not running_on_ci():
        yield "Use -v to get more diff"
        return
    pp = PrettyPrinter()
    # ``pformat_lines`` spells an unbounded dimension ``None``; the budget spells it ``0``.
    max_lines = truncation_budget.max_lines or None
    max_chars = truncation_budget.max_chars or None
    left_formatting = pp.pformat_lines(left, max_lines=max_lines, max_chars=max_chars)
    # Format the expected side with the nested items that already compare
    # equal taken from the left side, so the text diff only marks what
    # actually differs (#3638).
    right_formatting = pp.pformat_lines(
        _align_equal_items(left, right), max_lines=max_lines, max_chars=max_chars
    )

    yield ""
    yield "Full diff: (-: missing in left side, +: extra in left side)"
    # "right" is the expected base against which we compare "left",
    # see https://github.com/pytest-dev/pytest/issues/3333
    # Highlight each ndiff line individually so the streaming truncator can
    # stop pulling from ``difflib.ndiff`` once its budget is full; the diff
    # lexer is line-oriented, so per-line highlighting is equivalent.
    for line in _ndiff(right_formatting, left_formatting):
        yield highlighter(line.rstrip(), lexer="diff")


_ALIGN_MAX_DEPTH = 32


class _CycleFound(Exception):
    pass


def _align_equal_items(left: object, right: object) -> object:
    """Return ``right`` with each nested item that compares equal to its
    counterpart in ``left`` replaced by that counterpart (#3638).

    Only plain lists, tuples and dicts are rebuilt, at most
    ``_ALIGN_MAX_DEPTH`` levels deep; anything else is kept.
    Self-referential structures are returned unchanged.
    """
    active: set[int] = set()

    def align(left: object, right: object, depth: int) -> object:
        try:
            if (left == right) is True:
                return left
        except Exception:
            return right
        if depth >= _ALIGN_MAX_DEPTH:
            return right
        if id(right) in active:
            raise _CycleFound
        active.add(id(right))
        try:
            if type(right) in (list, tuple) and isinstance(left, (list, tuple)):
                assert isinstance(right, (list, tuple))
                items = [
                    align(lt, rt, depth + 1)
                    for lt, rt in zip(left, right, strict=False)
                ]
                return type(right)(items + list(right[len(items) :]))
            if type(right) is dict and isinstance(left, dict):
                assert isinstance(right, dict)
                return {
                    k: align(left[k], v, depth + 1) if k in left else v
                    for k, v in right.items()
                }
            return right
        finally:
            active.discard(id(right))

    try:
        return align(left, right, 0)
    except _CycleFound:
        return right


def _items_equal(a: object, b: object) -> bool:
    if a is b:
        return True
    try:
        return bool(a == b)
    except Exception:
        return False


def _suffix_matches(
    longer: Sequence[object], shorter: Sequence[object], index: int
) -> bool:
    if isinstance(longer, range) and isinstance(shorter, range):
        # Ranges compare their slices in O(1); avoid walking a huge suffix.
        return longer[index + 1 :] == shorter[index:]
    return all(
        _items_equal(longer[index + 1 + offset], shorter[index + offset])
        for offset in range(len(shorter) - index)
    )


def _compare_eq_sequence(
    left: Sequence[object],
    right: Sequence[object],
    highlighter: _HighlightFunc,
    verbose: int = 0,
) -> Iterator[str]:
    comparing_bytes = isinstance(left, bytes) and isinstance(right, bytes)
    len_left = len(left)
    len_right = len(right)
    found_diff = False
    i = -1
    common_length = min(len_left, len_right)
    if isinstance(left, range) and isinstance(right, range):
        # First two items fix start and step, so the prefix check is O(1).
        common_length = min(common_length, 2)
    for i in range(common_length):
        if not _items_equal(left[i], right[i]):
            if comparing_bytes:
                # when comparing bytes, we want to see their ascii representation
                # instead of their numeric values (#5260)
                # using a slice gives us the ascii representation:
                # >>> s = b'foo'
                # >>> s[0]
                # 102
                # >>> s[0:1]
                # b'f'
                left_value: object = left[i : i + 1]
                right_value: object = right[i : i + 1]
            else:
                left_value = left[i]
                right_value = right[i]

            yield (
                f"At index {i} diff:"
                f" {highlighter(repr(left_value))} != {highlighter(repr(right_value))}"
            )
            found_diff = True
            break

    if comparing_bytes:
        # when comparing bytes, it doesn't help to show the "sides contain one or more
        # items" longer explanation, so skip it
        return

    len_diff = len_left - len_right
    if len_diff:
        if len_diff > 0:
            dir_with_more = "Left"
            if found_diff and len_diff == 1 and _suffix_matches(left, right, i):
                extra = saferepr(left[i])
            else:
                extra = saferepr(left[len_right])
        else:
            len_diff = 0 - len_diff
            dir_with_more = "Right"
            if found_diff and len_diff == 1 and _suffix_matches(right, left, i):
                extra = saferepr(right[i])
            else:
                extra = saferepr(right[len_left])

        if len_diff == 1:
            yield f"{dir_with_more} contains one more item: {highlighter(extra)}"
        else:
            yield f"{dir_with_more} contains {len_diff} more items, first extra item: {highlighter(extra)}"

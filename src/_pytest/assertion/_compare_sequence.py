from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Iterator
from collections.abc import Sequence
from itertools import islice

from _pytest._io.pprint import _safe_key
from _pytest._io.pprint import PrettyPrinter
from _pytest._io.saferepr import saferepr
from _pytest.assertion._typing import _HighlightFunc
from _pytest.assertion._typing import NO_TRUNCATION_BUDGET
from _pytest.assertion._typing import TruncationBudget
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
    # dynamic import to speedup pytest
    import difflib

    pp = PrettyPrinter()
    # ``pformat_lines`` spells an unbounded dimension ``None``; the budget spells it ``0``.
    max_lines = truncation_budget.max_lines or None
    max_chars = truncation_budget.max_chars or None
    left_formatting = pp.pformat_lines(left, max_lines=max_lines, max_chars=max_chars)
    right_formatting = pp.pformat_lines(right, max_lines=max_lines, max_chars=max_chars)
    left_formatting, right_formatting = _normalize_equal_value_reprs(
        left, right, left_formatting, right_formatting
    )

    yield ""
    yield "Full diff: (-: missing in left side, +: extra in left side)"
    # "right" is the expected base against which we compare "left",
    # see https://github.com/pytest-dev/pytest/issues/3333
    # Highlight each ndiff line individually so the streaming truncator can
    # stop pulling from ``difflib.ndiff`` once its budget is full; the diff
    # lexer is line-oriented, so per-line highlighting is equivalent.
    for line in difflib.ndiff(right_formatting, left_formatting):
        yield highlighter(line.rstrip(), lexer="diff")


def _is_plain_literal_repr(repr_text: str) -> bool:
    """Whether a repr looks like a plain literal (number, bool, None, str/bytes).

    Such reprs are short and common substrings of unrelated text, so they are
    not safe to rewrite textually in the formatted output.
    """
    if repr_text in ("True", "False", "None", "..."):
        return True
    if repr_text[:1] in ("'", '"') or repr_text[:2] in ("b'", 'b"'):
        return True
    try:
        float(repr_text)
    except ValueError:
        return False
    return True


def _values_equal(left: object, right: object) -> bool:
    try:
        result = left == right
    except Exception:
        return False
    # ``==`` may return a non-bool (e.g. an array); only trust a plain True.
    return result is True


def _collect_equal_repr_pairs(
    left: object, right: object, max_pairs: int
) -> list[tuple[str, str]]:
    """Collect (left_repr, right_repr) for nested values that compare equal
    under ``==`` but have different reprs, e.g. ``1`` vs ``unittest.mock.ANY``.

    Only walks the builtin containers which the pretty-printer formats
    structurally, pairing items positionally (sequences), by common key
    (mappings), or by equality (sets).
    """
    pairs: list[tuple[str, str]] = []
    # Iterative walk with a bound, so pathological structures (very deep,
    # huge, or self-referential) cannot make the explanation hang. Pairs
    # already seen by identity are not revisited, which also breaks cycles.
    stack: list[tuple[object, object]] = [(left, right)]
    seen: set[tuple[int, int]] = set()
    while stack and len(seen) < max_pairs:
        left_item, right_item = stack.pop()
        identity = (id(left_item), id(right_item))
        if identity in seen:
            continue
        seen.add(identity)
        if left_item is not right_item and _values_equal(left_item, right_item):
            try:
                left_repr = repr(left_item)
                right_repr = repr(right_item)
            except Exception:
                left_repr = right_repr = ""
            if (
                left_repr != right_repr
                and "\n" not in left_repr
                and "\n" not in right_repr
            ):
                pairs.append((left_repr, right_repr))
        # Child pairing is bounded by max_pairs as well, so huge containers
        # do not pay quadratic (or even linear) pairing work for a display
        # which will be truncated anyway. Children are visited in the order
        # the pretty-printer emits them (sequences positionally, mappings
        # and sets sorted), so collected pairs are in document order; that
        # is what lets repeated reprs such as ``<ANY>`` be rewritten
        # occurrence by occurrence below.
        children: list[tuple[object, object]] = []
        if isinstance(left_item, (list, tuple)) and isinstance(
            right_item, (list, tuple)
        ):
            children = list(islice(zip(left_item, right_item, strict=False), max_pairs))
        elif isinstance(left_item, dict) and isinstance(right_item, dict):
            # The equal key in the right mapping may be a different object
            # with a different repr (e.g. a str subclass); map keys to
            # themselves so it can be retrieved in O(1).
            right_keys = {k: k for k in islice(right_item, max_pairs)}
            common_keys = [k for k in islice(left_item, max_pairs) if k in right_keys]
            for key in sorted(common_keys, key=_safe_key):
                children.append((key, right_keys[key]))
                children.append((left_item[key], right_item[key]))
        elif isinstance(left_item, (set, frozenset)) and isinstance(
            right_item, (set, frozenset)
        ):
            unmatched = list(islice(right_item, max_pairs))
            for left_element in sorted(islice(left_item, max_pairs), key=_safe_key):
                for index, right_element in enumerate(unmatched):
                    if _values_equal(left_element, right_element):
                        children.append((left_element, right_element))
                        del unmatched[index]
                        break
        stack.extend(reversed(children))
    return pairs


def _normalize_equal_value_reprs(
    left: object,
    right: object,
    left_formatting: list[str],
    right_formatting: list[str],
) -> tuple[list[str], list[str]]:
    """Rewrite reprs of equal-but-differently-repr'd values in the formatted
    lines so the textual full diff does not mark them as differing (#3638).

    For each such pair, the side whose repr is not a plain literal (for
    example ``<ANY>`` or ``MyStrSubclass('foo')``) is rewritten to the other
    side's repr. The rewrite is only applied when the repr occurs in the
    formatted lines exactly as many times as the value was found, so
    unrelated occurrences of the same text are never touched.
    """
    # (side, source repr) -> target reprs, in document order.
    replacements: dict[tuple[int, str], list[str]] = {}
    # Bound the walk by the size of the formatted display, so a huge
    # comparison whose diff is truncated does not pay repr/equality work
    # for elements which will not be shown anyway.
    max_pairs = 16 + len(left_formatting) + len(right_formatting)
    for left_repr, right_repr in _collect_equal_repr_pairs(left, right, max_pairs):
        if not _is_plain_literal_repr(right_repr):
            side, source, target = 1, right_repr, left_repr
        elif not _is_plain_literal_repr(left_repr):
            side, source, target = 0, left_repr, right_repr
        else:
            continue
        replacements.setdefault((side, source), []).append(target)

    formatting = [left_formatting, right_formatting]
    # Longest sources first, so a whole-container repr is rewritten before
    # the reprs nested inside it (which then no longer occur and are
    # skipped by the occurrence check).
    for (side, source), targets in sorted(
        replacements.items(), key=lambda item: -len(item[0][1])
    ):
        lines = formatting[side]
        if sum(line.count(source) for line in lines) != len(targets):
            continue
        remaining = iter(targets)
        formatting[side] = [
            _replace_occurrences(line, source, remaining) for line in lines
        ]
    return formatting[0], formatting[1]


def _replace_occurrences(line: str, source: str, targets: Iterator[str]) -> str:
    """Replace successive occurrences of ``source`` with successive targets."""
    parts = line.split(source)
    if len(parts) == 1:
        return line
    result = [parts[0]]
    for part in parts[1:]:
        result.append(next(targets))
        result.append(part)
    return "".join(result)


def _compare_eq_sequence(
    left: Sequence[object],
    right: Sequence[object],
    highlighter: _HighlightFunc,
    verbose: int = 0,
) -> Iterator[str]:
    comparing_bytes = isinstance(left, bytes) and isinstance(right, bytes)
    len_left = len(left)
    len_right = len(right)
    for i in range(min(len_left, len_right)):
        if left[i] != right[i]:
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
            break

    if comparing_bytes:
        # when comparing bytes, it doesn't help to show the "sides contain one or more
        # items" longer explanation, so skip it
        return

    len_diff = len_left - len_right
    if len_diff:
        if len_diff > 0:
            dir_with_more = "Left"
            extra = saferepr(left[len_right])
        else:
            len_diff = 0 - len_diff
            dir_with_more = "Right"
            extra = saferepr(right[len_left])

        if len_diff == 1:
            yield f"{dir_with_more} contains one more item: {highlighter(extra)}"
        else:
            yield f"{dir_with_more} contains {len_diff} more items, first extra item: {highlighter(extra)}"

from __future__ import annotations

from collections.abc import Iterator

from _pytest._io.saferepr import saferepr
from _pytest._io.wcwidth import wcwidth
from _pytest.assertion._typing import _AssertionTextDiffStyle
from _pytest.assertion._typing import _HighlightFunc
from _pytest.assertion._typing import NO_TRUNCATION_BUDGET
from _pytest.assertion._typing import TruncationBudget
from _pytest.assertion.highlight import dummy_highlighter
from _pytest.compat import assert_never


# Above this many line pairs in one replaced block, ``_ndiff_lines`` skips the
# character-level pass (the ``?`` hint lines): its cost grows with the
# product of the block sizes, and ~1000 pairs is already ~0.1s (#7206).
_NDIFF_MAX_REPLACE_PAIRS = 1000


def _ndiff_lines(a: list[str], b: list[str]) -> Iterator[str]:
    """``difflib.ndiff(a, b)`` that stays fast on large input.

    Lines are matched the same way. A replaced block small enough keeps
    ndiff's intraline ``?`` hints; a larger one is shown as removed and
    added lines, so every line is still there (#7206).
    """
    import difflib

    if len(a) * len(b) <= _NDIFF_MAX_REPLACE_PAIRS:
        yield from difflib.ndiff(a, b)
        return
    # Equal leading and trailing lines first: SequenceMatcher treats lines
    # repeated many times (e.g. runs of zero bytes) as junk and would
    # otherwise mark them all as changed.
    start = 0
    while start < min(len(a), len(b)) and a[start] == b[start]:
        start += 1
    end = 0
    while end < min(len(a), len(b)) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    yield from ("  " + line for line in a[:start])
    a_mid, b_mid = a[start : len(a) - end], b[start : len(b) - end]
    matcher = difflib.SequenceMatcher(None, a_mid, b_mid)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            yield from ("  " + line for line in a_mid[i1:i2])
        elif op == "replace" and (i2 - i1) * (j2 - j1) <= _NDIFF_MAX_REPLACE_PAIRS:
            yield from difflib.ndiff(a_mid[i1:i2], b_mid[j1:j2])
        else:
            # Like ndiff's own plain replace: the shorter block first.
            removed = ["- " + line for line in a_mid[i1:i2]]
            added = ["+ " + line for line in b_mid[j1:j2]]
            if len(added) < len(removed):
                yield from added
                yield from removed
            else:
                yield from removed
                yield from added
    yield from ("  " + line for line in a[len(a) - end :])


def _compare_eq_text(
    left: str,
    right: str,
    highlighter: _HighlightFunc,
    verbose: int,
    assertion_text_diff_style: _AssertionTextDiffStyle,
    truncation_budget: TruncationBudget = NO_TRUNCATION_BUDGET,
) -> Iterator[str]:
    match assertion_text_diff_style:
        case "block":
            yield from _diff_text_block(left, right)
        case "ndiff":
            yield from _diff_text(left, right, highlighter, verbose, truncation_budget)
        case unreachable:
            assert_never(unreachable)


def _diff_text_block(left: str, right: str) -> Iterator[str]:
    yield "Left:"
    yield from _format_text_block_lines(left)
    yield ""
    yield "Right:"
    yield from _format_text_block_lines(right)


def _format_text_block_lines(text: str) -> Iterator[str]:
    for line in text.split("\n"):
        yield f"  {line}"


def _ndiff(expected: list[str], actual: list[str]) -> Iterator[str]:
    """Like ``difflib.ndiff``, fast on large input (see ``_ndiff_lines``),
    with intraline markers aligned to terminal columns."""
    previous = ""
    for line in _ndiff_lines(expected, actual):
        if line.startswith("? ") and not previous.isascii():
            # ndiff emits one marker per code point, omits trailing spaces
            # and copies whitespace such as tabs from the source line.
            markers: list[str] = []
            for index, mark in enumerate(line[2:-1], start=2):
                char = previous[index]
                width = wcwidth(char)
                if width == 0:
                    # Combining marks share the base character's columns.
                    if mark == " " or (markers and not markers[-1].isspace()):
                        continue
                    # Keep any copied whitespace (e.g. a tab) intact.
                    if markers and markers[-1] in (" ", "  "):
                        markers[-1] = mark * len(markers[-1])
                        continue
                if char == mark:
                    markers.append(mark)
                else:
                    markers.append(mark * max(1, width))
            line = "? " + "".join(markers) + "\n"
        yield line
        previous = line


def _diff_text(
    left: str,
    right: str,
    highlighter: _HighlightFunc,
    verbose: int = 0,
    truncation_budget: TruncationBudget = NO_TRUNCATION_BUDGET,
) -> Iterator[str]:
    """Yield the explanation for the diff between text.

    Unless --verbose is used this will skip leading and trailing
    characters which are identical to keep the diff minimal.

    When a truncation budget is set, the inputs to ``ndiff`` are capped
    first, so the truncated head may differ from the head of the
    unbounded diff.
    """
    if verbose < 1:
        i = 0  # just in case left or right has zero length
        for i in range(min(len(left), len(right))):
            if left[i] != right[i]:
                break
        if i > 42:
            # Prefer complete lines so trimming does not turn a removed line
            # into a replacement. Keep the context bounded for long lines.
            line_start = (
                max(left.rfind("\n", i - 42, i), left.rfind("\r", i - 42, i)) + 1
            )
            i = line_start if line_start else i - 10
            yield f"Skipping {i} identical leading characters in diff, use -v to show"
            left = left[i:]
            right = right[i:]
        if len(left) == len(right):
            for i in range(1, len(left) + 1):
                if left[-i] != right[-i]:
                    break
            if i > 42:
                i -= 10  # Provide some context
                yield (
                    f"Skipping {i} identical trailing "
                    "characters in diff, use -v to show"
                )
                left = left[:-i]
                right = right[:-i]
    keepends = True
    if left.isspace() or right.isspace():
        left = repr(str(left))
        right = repr(str(right))
        yield "Strings contain only whitespace, escaping them using repr()"
    left_lines = _cap_ndiff_input(left, keepends, truncation_budget)
    right_lines = _cap_ndiff_input(right, keepends, truncation_budget)
    # "right" is the expected base against which we compare "left",
    # see https://github.com/pytest-dev/pytest/issues/3333
    yield from highlighter(
        "\n".join(line.strip("\n") for line in _ndiff(right_lines, left_lines)),
        lexer="diff",
    ).splitlines()


def _cap_ndiff_input(text: str, keepends: bool, budget: TruncationBudget) -> list[str]:
    """Cap an ``ndiff`` input to the truncation budget, as split lines.

    A char slice first (bounds a few huge lines, whose intraline diff is
    O(len^2)), then a line slice (bounds many lines). A ``0`` limit leaves
    that dimension unbounded.
    """
    if budget.max_chars > 0:
        text = text[: budget.max_chars]
    lines = text.splitlines(keepends)
    if budget.max_lines > 0:
        lines = lines[: budget.max_lines]
    return lines


def _notin_text(
    term: str,
    text: str,
    verbose: int = 0,
    truncation_budget: TruncationBudget = NO_TRUNCATION_BUDGET,
) -> Iterator[str]:
    index = text.find(term)
    head = text[:index]
    tail = text[index + len(term) :]
    correct_text = head + tail
    diff = _diff_text(text, correct_text, dummy_highlighter, verbose, truncation_budget)
    yield f"{saferepr(term, maxsize=42)} is contained here:"
    for line in diff:
        if line.startswith("Skipping"):
            continue
        if line.startswith("- "):
            continue
        if line.startswith("+ "):
            yield "  " + line[2:]
        else:
            yield line

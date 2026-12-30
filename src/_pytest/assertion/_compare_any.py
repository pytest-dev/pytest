from __future__ import annotations

from collections.abc import Iterator
from collections.abc import Mapping
from collections.abc import Sequence
from collections.abc import Set as AbstractSet
import dataclasses

from _pytest._io.pprint import PrettyPrinter
from _pytest.assertion._compare_mapping import _compare_eq_mapping
from _pytest.assertion._compare_sequence import _compare_eq_iterable
from _pytest.assertion._compare_sequence import _compare_eq_sequence
from _pytest.assertion._compare_set import _compare_eq_set
from _pytest.assertion._guards import has_default_eq
from _pytest.assertion._guards import isattrs
from _pytest.assertion._guards import isdatacls
from _pytest.assertion._guards import isiterable
from _pytest.assertion._guards import isnamedtuple
from _pytest.assertion._typing import _AssertionTextDiffStyle
from _pytest.assertion._typing import _HighlightFunc
from _pytest.assertion._typing import NO_TRUNCATION_BUDGET
from _pytest.assertion._typing import TruncationBudget
from _pytest.assertion.compare_text import _compare_eq_text


def _compare_eq_any(
    left: object,
    right: object,
    highlighter: _HighlightFunc,
    verbose: int,
    assertion_text_diff_style: _AssertionTextDiffStyle,
    truncation_budget: TruncationBudget = NO_TRUNCATION_BUDGET,
) -> Iterator[str]:
    """Yield the per-line explanation for ``left == right`` (without summary).

    Yields nothing when no specialised explanation applies, so consumers
    can stream the output and bail out early (e.g. for truncation) without
    materialising the entire diff first.
    """
    from _pytest.approx import Approx

    match (left, right):
        # Although the common order should be obtained == approx(...), allow both ways.
        # ``approx()`` can wrap a string, so it comes before the ``str`` cases.
        case (_, Approx()):
            yield from right._repr_compare(left)
        case (Approx(), _):
            yield from left._repr_compare(right)
        # ``str`` is a ``Sequence``/iterable: diff two of them as text, and stop for
        # any other pairing before it gets diffed per character below.
        case (str(), str()):
            yield from _compare_eq_text(
                left,
                right,
                highlighter,
                verbose,
                assertion_text_diff_style,
                truncation_budget,
            )
            return
        case (str(), _) | (_, str()):
            return
        case _ if (
            type(left) is type(right)
            # Dataclass and attrs classes (not instances) have no field values.
            and not isinstance(left, type)
            and (isdatacls(left) or isattrs(left) or isnamedtuple(left))
        ):
            # Note: unlike dataclasses/attrs, namedtuples compare only the
            # field values, not the type or field names. But this branch
            # intentionally only handles the same-type case, which was often
            # used in older code bases before dataclasses/attrs were available.
            yield from _compare_eq_cls(
                left,
                right,
                highlighter,
                verbose,
                assertion_text_diff_style,
            )
        case (Sequence(), Sequence()):
            yield from _compare_eq_sequence(left, right, highlighter, verbose)
        case (AbstractSet(), AbstractSet()):
            yield from _compare_eq_set(left, right, highlighter, verbose)
        case (Mapping(), Mapping()):
            yield from _compare_eq_mapping(
                left, right, highlighter, verbose, truncation_budget
            )

    if isinstance(left, range) and isinstance(right, range):
        # Sequence output already covers ranges; skip the noisy repr diff.
        return
    if isiterable(left) and isiterable(right):
        yield from _compare_eq_iterable(
            left, right, highlighter, verbose, truncation_budget
        )


def _format_field_names(names: list[str], highlighter: _HighlightFunc) -> Iterator[str]:
    """Keep short field lists inline so the drill-down is not truncated."""
    formatted = repr(names)
    if len(formatted) <= 80:
        yield highlighter(formatted)
    else:
        yield from (highlighter(line) for line in PrettyPrinter().pformat_lines(names))


def _compare_eq_cls(
    left: object,
    right: object,
    highlighter: _HighlightFunc,
    verbose: int,
    assertion_text_diff_style: _AssertionTextDiffStyle,
) -> Iterator[str]:
    if not has_default_eq(left):
        return
    if isdatacls(left):
        all_fields = dataclasses.fields(left)
        fields_to_check = [info.name for info in all_fields if info.compare]
    elif isattrs(left):
        all_fields = left.__attrs_attrs__  # type: ignore[attr-defined]
        fields_to_check = [field.name for field in all_fields if getattr(field, "eq")]
    elif isnamedtuple(left):
        fields_to_check = left._fields  # type: ignore[attr-defined]
    else:
        assert False

    indent = "  "
    same = []
    diff = []
    for field in fields_to_check:
        if getattr(left, field) == getattr(right, field):
            same.append(field)
        else:
            diff.append(field)

    if same or diff:
        yield ""
    if same and verbose < 2:
        yield f"Omitting {len(same)} identical items, use -vv to show"
    elif same:
        yield "Matching attributes:"
        yield from _format_field_names(same, highlighter)
    if diff:
        yield "Differing attributes:"
        yield from _format_field_names(diff, highlighter)
        for field in diff:
            field_left = getattr(left, field)
            field_right = getattr(right, field)
            yield ""
            yield f"Drill down into differing attribute {field}:"
            yield f"{indent}{field}: {highlighter(repr(field_left))} != {highlighter(repr(field_right))}"
            for line in _compare_eq_any(
                field_left,
                field_right,
                highlighter,
                verbose,
                assertion_text_diff_style,
            ):
                yield indent + line

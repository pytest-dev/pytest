from __future__ import annotations

from collections.abc import Collection
from collections.abc import Iterator
from collections.abc import KeysView
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
import heapq

from _pytest._io.pprint import _safe_key
from _pytest._io.pprint import PrettyPrinter
from _pytest._io.saferepr import saferepr
from _pytest.assertion._typing import _HighlightFunc
from _pytest.assertion._typing import NO_TRUNCATION_BUDGET
from _pytest.assertion._typing import TruncationBudget


def _keys_view(mapping: Mapping[object, object]) -> AbstractSet[object]:
    """Return a set-like view of ``mapping``'s keys.

    Some mappings override ``keys()`` to return a plain list (for example
    ``starlette.datastructures.Headers``); wrap those in a ``KeysView``, which
    still resolves membership through the mapping.
    """
    keys = mapping.keys()
    return keys if isinstance(keys, AbstractSet) else KeysView(mapping)


def _compare_eq_mapping(
    left: Mapping[object, object],
    right: Mapping[object, object],
    highlighter: _HighlightFunc,
    verbose: int = 0,
    truncation_budget: TruncationBudget = NO_TRUNCATION_BUDGET,
) -> Iterator[str]:
    # Use the key views rather than ``set(left)``/``set(right)``: their set
    # operations resolve membership through the mappings themselves, so a
    # mapping with its own key equivalence (case-insensitive keys, for
    # example) is compared the way it compares itself.
    keys_left = _keys_view(left)
    keys_right = _keys_view(right)
    common = keys_left & keys_right
    same = {k: left[k] for k in common if left[k] == right[k]}
    if same and verbose < 2:
        yield f"Omitting {len(same)} identical items, use -vv to show"
    elif same:
        yield "Common items:"
        ordered = {k: same[k] for k in sorted(same, key=_safe_key)}
        pp = PrettyPrinter()
        yield from (highlighter(line) for line in pp.pformat_lines(ordered))
    diff = {k for k in common if left[k] != right[k]}
    if diff:
        yield "Differing items:"
        for k in diff:
            yield (
                highlighter(saferepr({k: left[k]}))
                + " != "
                + highlighter(saferepr({k: right[k]}))
            )
    extra_left = keys_left - keys_right
    len_extra_left = len(extra_left)
    if len_extra_left:
        yield f"Left contains {len_extra_left} more item{'' if len_extra_left == 1 else 's'}:"
        yield from _format_extra_items(left, extra_left, highlighter, truncation_budget)
    extra_right = keys_right - keys_left
    len_extra_right = len(extra_right)
    if len_extra_right:
        yield f"Right contains {len_extra_right} more item{'' if len_extra_right == 1 else 's'}:"
        yield from _format_extra_items(
            right, extra_right, highlighter, truncation_budget
        )


def _format_extra_items(
    mapping: Mapping[object, object],
    keys: Collection[object],
    highlighter: _HighlightFunc,
    truncation_budget: TruncationBudget,
) -> Iterator[str]:
    """Render the "X contains N more items" subdict."""
    max_lines = truncation_budget.max_lines
    if max_lines == 0 or len(keys) <= max_lines:
        # If no need to truncate, let the pretty printer handle it.
        lines = PrettyPrinter().pformat_lines(
            {k: mapping[k] for k in sorted(keys, key=_safe_key)},
            max_lines=truncation_budget.max_lines or None,
            max_chars=truncation_budget.max_chars or None,
        )
        yield from (highlighter(line) for line in lines)
    else:
        # To avoid spending effort on formatting entries that would be truncated,
        # only format the needed entries, keeping a deterministic key order.
        for k in heapq.nsmallest(max_lines, keys, key=_safe_key):
            yield highlighter(saferepr({k: mapping[k]}))

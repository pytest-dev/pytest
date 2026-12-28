from __future__ import annotations

from collections import deque
from collections.abc import Callable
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

    yield ""
    yield "Full diff: (-: missing in left side, +: extra in left side)"
    # "right" is the expected base against which we compare "left",
    # see https://github.com/pytest-dev/pytest/issues/3333
    # The diff is produced lazily line by line, so the streaming truncator
    # can stop pulling once its budget is full.
    # ``_StructuralDiff`` spells an unbounded dimension ``None``; the budget
    # spells it ``0``.
    differ = _StructuralDiff(
        PrettyPrinter(),
        max_lines=truncation_budget.max_lines or None,
        max_chars=truncation_budget.max_chars or None,
        # -vv shows the full dump, -v folds equal runs around each change.
        context=None if verbose >= 2 else _FOLD_CONTEXT,
    )
    for line in differ.diff(left, right):
        yield highlighter(line.rstrip(), lexer="diff")


_DIFF_MAX_DEPTH = 32
_PLAIN_CONTAINERS: dict[type, str] = {list: "[]", tuple: "()", dict: "{}"}
_CLOSERS = {"[": "]", "(": ")", "{": "}"}
# Equal items shown next to a change at -v; longer ones are folded to a line.
_FOLD_CONTEXT = 3
_FOLD_ITEM_LINES = 10


def _safe_eq(left: object, right: object) -> bool:
    try:
        return (left == right) is True
    except Exception:
        return False


def _shallow_hash(obj: object, depth: int = 2) -> int:
    """A hash that objects comparing equal share, looking a little way
    into plain containers so unhashable items can be matched by
    :class:`difflib.SequenceMatcher`.

    Objects that compare equal without sharing a hash (e.g.
    ``unittest.mock.ANY``) only lose alignment hints; equality is still
    decided by ``==``.
    """
    try:
        return hash(obj)
    except Exception:
        pass
    t = type(obj)
    if depth and t is dict:
        assert isinstance(obj, dict)
        return hash(
            (t, tuple((k, _shallow_hash(v, depth - 1)) for k, v in obj.items()))
        )
    if depth and t in (list, tuple):
        assert isinstance(obj, (list, tuple))
        return hash((t, tuple(_shallow_hash(v, depth - 1) for v in obj)))
    try:
        return hash((t.__name__, len(obj)))  # type: ignore[arg-type]
    except Exception:
        return hash(t.__name__)


def _too_many_collisions(keys: Sequence[_MatchKey]) -> bool:
    """Whether most keys share a hash (unhashable items without structure),
    which would make ``SequenceMatcher`` do O(n*m) ``==`` calls."""
    return len(keys) > 32 and len({key.hash for key in keys}) * 2 < len(keys)


class _MatchKey:
    __slots__ = ("hash", "obj")

    def __init__(self, obj: object) -> None:
        self.obj = obj
        self.hash = _shallow_hash(obj)

    def __hash__(self) -> int:
        return self.hash

    def __eq__(self, other: object) -> bool:
        assert isinstance(other, _MatchKey)
        return _safe_eq(self.obj, other.obj)


class _StructuralDiff:
    """Diff two objects and pretty-print them in one walk (#3638).

    Produces the same line format as ``difflib.ndiff`` over the
    pretty-printed right and left sides, but:

    * subtrees that compare equal are formatted once, from the left side,
      and never diffed, so equal values with different reprs (e.g.
      ``unittest.mock.ANY``) are not marked as changed;
    * plain lists, tuples and dicts that differ are recursed into, items
      aligned by ``==`` instead of by text;
    * only the differing leaves go through ``_ndiff``, to keep the
      ``?`` intraline hints.

    Recursion is limited to ``_DIFF_MAX_DEPTH`` levels and stops at
    self-referential structures; below that the subtrees are diffed as text.
    """

    def __init__(
        self,
        pp: PrettyPrinter,
        max_lines: int | None = None,
        max_chars: int | None = None,
        context: int | None = None,
    ) -> None:
        self._pp = pp
        # ``None``: show every equal item. Otherwise fold runs of equal items
        # to ``context`` items next to each change.
        self._context = context
        self._step = pp._indent_per_level
        self._active: set[int] = set()
        # Bound the formatting of a single subtree; the caller stops
        # pulling lines once its own budget is full.
        self._max_lines = max_lines
        self._max_chars = max_chars

    def diff(self, left: object, right: object) -> Iterator[str]:
        yield from self._diff(left, right, 0, "", "", 0, known_unequal=False)

    def _lines(
        self, obj: object, indent: int, head: str, tail: str, level: int = 0
    ) -> list[str]:
        chunks = self._pp._format(obj, indent, 1, set(), level)
        if self._max_lines is None and self._max_chars is None:
            body = "".join(chunks)
        else:
            parts: list[str] = []
            n_lines = n_chars = 0
            for chunk in chunks:
                parts.append(chunk)
                n_chars += len(chunk)
                if "\n" in chunk:
                    n_lines += chunk.count("\n")
                if (self._max_lines is not None and n_lines >= self._max_lines) or (
                    self._max_chars is not None and n_chars >= self._max_chars
                ):
                    break
            body = "".join(parts)
        return (" " * indent + head + body + tail).split("\n")

    def _emit(
        self, tag: str, obj: object, indent: int, head: str, tail: str
    ) -> Iterator[str]:
        for line in self._lines(obj, indent, head, tail):
            yield tag + line

    def _diff(
        self,
        left: object,
        right: object,
        indent: int,
        head: str,
        tail: str,
        depth: int,
        known_unequal: bool,
    ) -> Iterator[str]:
        if not known_unequal and _safe_eq(left, right):
            yield from self._emit("  ", left, indent, head, tail)
            return
        brackets = _PLAIN_CONTAINERS.get(type(right))
        if (
            brackets is not None
            and type(left) is type(right)
            and left
            and right
            and depth < _DIFF_MAX_DEPTH
            and id(right) not in self._active
        ):
            self._active.add(id(right))
            try:
                pad = " " * indent
                yield "  " + pad + head + brackets[0]
                if type(right) is dict:
                    assert isinstance(left, dict) and isinstance(right, dict)
                    yield from self._diff_dict(left, right, indent + self._step, depth)
                else:
                    assert isinstance(left, (list, tuple))
                    assert isinstance(right, (list, tuple))
                    yield from self._diff_seq(left, right, indent + self._step, depth)
                yield "  " + pad + brackets[1] + tail
            finally:
                self._active.discard(id(right))
            return
        right_lines = self._lines(right, indent, head, tail)
        left_lines = self._lines(left, indent, head, tail)
        if (
            isinstance(left, (bytes, bytearray))
            and isinstance(right, (bytes, bytearray))
            and type(left) is not type(right)
            and (len(left_lines) > 1 or len(right_lines) > 1)
        ):
            # bytes and bytearray wrap their content at different widths, so
            # every line would differ; lay both out the same way (#7206).
            right_lines = self._bytes_lines(right, indent, head, tail)
            left_lines = self._bytes_lines(left, indent, head, tail)
            # The type lines always differ; diff the content on its own so
            # equal leading and trailing content lines stay unchanged.
            yield from _ndiff(right_lines[:1], left_lines[:1])
            yield from _ndiff(right_lines[1:-1], left_lines[1:-1])
            yield from _ndiff(right_lines[-1:], left_lines[-1:])
            return
        yield from _ndiff(right_lines, left_lines)

    def _bytes_lines(
        self, obj: bytes | bytearray, indent: int, head: str, tail: str
    ) -> list[str]:
        """``obj`` as ``<type>(`` + its content as bytes lines + ``)``, so two
        bytes-like objects of different types line up by content."""
        pad = " " * indent
        content = self._lines(bytes(obj), indent + self._step, "", "", level=1)
        return [
            pad + head + type(obj).__name__ + "(",
            *(" " * (indent + self._step) + line.lstrip() for line in content),
            pad + ")" + tail,
        ]

    def _context_lines(self, obj: object, indent: int, head: str) -> list[str]:
        """Lines of an equal item; folded to one line if it is long."""
        if self._context is None:
            return self._lines(obj, indent, head, ",")
        parts: list[str] = []
        n_lines = 0
        for chunk in self._pp._format(obj, indent, 1, set(), 0):
            parts.append(chunk)
            n_lines += chunk.count("\n")
            if n_lines > _FOLD_ITEM_LINES:
                closer = _CLOSERS.get(parts[0][-1:], "")
                return [" " * indent + head + parts[0] + "..." + closer + ","]
        return (" " * indent + head + "".join(parts) + ",").split("\n")

    def _diff_seq(
        self,
        left: Sequence[object],
        right: Sequence[object],
        indent: int,
        depth: int,
    ) -> Iterator[str]:
        import difflib

        def item(obj: object) -> Callable[[], list[str]]:
            return lambda: self._context_lines(obj, indent, "")

        run = _EqualRun(self._context, indent)
        # Stream the common prefix before doing any matching work, so a
        # truncated display stops early; trim the common suffix too.
        common = min(len(left), len(right))
        start = 0
        while start < common and _safe_eq(left[start], right[start]):
            yield from run.add(item(left[start]))
            start += 1
        end = 0
        while end < common - start and _safe_eq(left[-1 - end], right[-1 - end]):
            end += 1
        left_mid = left[start : len(left) - end]
        right_mid = right[start : len(right) - end]

        right_keys = [_MatchKey(x) for x in right_mid]
        left_keys = [_MatchKey(x) for x in left_mid]
        if _too_many_collisions(right_keys) or _too_many_collisions(left_keys):
            # Mostly unhashable items: matching by ``==`` would cost O(n*m),
            # so match by text, like ndiff.
            right_text = [self._lines(x, indent, "", ",") for x in right_mid]
            left_text = [self._lines(x, indent, "", ",") for x in left_mid]
            right_seq: Sequence[object] = ["\n".join(t) for t in right_text]
            left_seq: Sequence[object] = ["\n".join(t) for t in left_text]
        else:
            left_text = right_text = []
            right_seq, left_seq = right_keys, left_keys

        def equal_item(j: int) -> Callable[[], list[str]]:
            if left_text:
                return lambda: left_text[j]
            return item(left_mid[j])

        matcher = difflib.SequenceMatcher(None, right_seq, left_seq, autojunk=False)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            if op == "equal":
                for j in range(j1, j2):
                    yield from run.add(equal_item(j))
                continue
            n = min(i2 - i1, j2 - j1)
            for k in range(n):
                lt, rt = left_mid[j1 + k], right_mid[i1 + k]
                if _safe_eq(lt, rt):  # e.g. unittest.mock.ANY
                    yield from run.add(equal_item(j1 + k))
                    continue
                yield from run.flush(final=False)
                yield from self._diff(lt, rt, indent, "", ",", depth + 1, True)
            yield from run.flush(final=False)
            for i in range(i1 + n, i2):
                if right_text:
                    yield from ("- " + line for line in right_text[i])
                else:
                    yield from self._emit("- ", right_mid[i], indent, "", ",")
            for j in range(j1 + n, j2):
                if left_text:
                    yield from ("+ " + line for line in left_text[j])
                else:
                    yield from self._emit("+ ", left_mid[j], indent, "", ",")
        for obj in left[len(left) - end :]:
            yield from run.add(item(obj))
        yield from run.flush(final=True)

    def _diff_dict(
        self,
        left: dict[object, object],
        right: dict[object, object],
        indent: int,
        depth: int,
    ) -> Iterator[str]:
        import difflib

        def head(key: object) -> str:
            return self._pp._repr(key, set(), 0) + ": "

        def entry(d: dict[object, object], key: object) -> list[str]:
            return self._lines(d[key], indent, head(key), ",")

        def item(key: object) -> Callable[[], list[str]]:
            return lambda: self._context_lines(left[key], indent, head(key))

        run = _EqualRun(self._context, indent)

        def common_key(key: object) -> Iterator[str]:
            if _safe_eq(left[key], right[key]):
                yield from run.add(item(key))
            else:
                yield from run.flush(final=False)
                yield from self._diff(
                    left[key], right[key], indent, head(key), ",", depth + 1, True
                )

        right_keys = list(right)
        left_keys = list(left)
        matcher = difflib.SequenceMatcher(None, right_keys, left_keys, autojunk=False)
        for op, i1, i2, j1, j2 in matcher.get_opcodes():
            if op == "equal":
                for key in right_keys[i1:i2]:
                    yield from common_key(key)
                continue
            # Keys in both dicts but out of order are diffed where the right
            # side has them; the rest is diffed as text, like ndiff would.
            missing: list[str] = []
            for key in right_keys[i1:i2]:
                if key in left:
                    if missing:
                        yield from run.flush(final=False)
                        yield from _ndiff(missing, [])
                        missing = []
                    yield from common_key(key)
                else:
                    missing += entry(right, key)
            extra: list[str] = []
            for key in left_keys[j1:j2]:
                if key not in right:
                    extra += entry(left, key)
            if missing or extra:
                yield from run.flush(final=False)
                yield from _ndiff(missing, extra)
        yield from run.flush(final=True)


class _EqualRun:
    """Collects a run of equal items between changes and emits it, folded
    to ``context`` items next to each change when ``context`` is set.

    With ``context=None`` every item is emitted as soon as it is added.
    """

    def __init__(self, context: int | None, indent: int) -> None:
        self._context = context
        self._indent = indent
        self._changed = False
        self._reset()

    def _reset(self) -> None:
        self._count = 0
        self._head: list[Callable[[], list[str]]] = []
        self._tail: deque[Callable[[], list[str]]] = deque(maxlen=self._context)

    def add(self, render: Callable[[], list[str]]) -> Iterator[str]:
        if self._context is None:
            for line in render():
                yield "  " + line
            return
        self._count += 1
        if len(self._head) <= 2 * self._context:
            self._head.append(render)
        self._tail.append(render)

    def flush(self, *, final: bool) -> Iterator[str]:
        ctx = self._context
        if ctx is not None and self._count:
            keep_head = ctx if self._changed else 0
            keep_tail = 0 if final else ctx
            if self._count <= keep_head + keep_tail + 1:
                shown = self._head[: self._count]
                folded = 0
            else:
                shown = self._head[:keep_head]
                folded = self._count - keep_head - keep_tail
            for render in shown:
                for line in render():
                    yield "  " + line
            if folded:
                # Always at least 2: folding one item would not save a line.
                yield f"  {' ' * self._indent}...  # {folded} equal items"
                for render in list(self._tail)[len(self._tail) - keep_tail :]:
                    for line in render():
                        yield "  " + line
        self._changed = True
        self._reset()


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

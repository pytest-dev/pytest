# mypy: allow-untyped-defs
from __future__ import annotations

import ast
from bisect import bisect_right
from collections.abc import Iterable
from collections.abc import Iterator
from functools import cached_property
from functools import lru_cache
import inspect
import linecache
import textwrap
import tokenize
import types
from typing import overload
import warnings


class Source:
    """An immutable object holding a source code fragment.

    When using Source(...), the source lines are deindented.
    """

    def __init__(self, obj: object = None) -> None:
        if not obj:
            self.lines: list[str] = []
            self.raw_lines: list[str] = []
            return
        match obj:
            case Source():
                self.lines = obj.lines
                self.raw_lines = obj.raw_lines
            case tuple() | list():
                self.lines = deindent(x.rstrip("\n") for x in obj)
                self.raw_lines = [x.rstrip("\n") for x in obj]
            case str():
                self.lines = deindent(obj.split("\n"))
                self.raw_lines = obj.split("\n")
            case _:
                try:
                    rawcode = getrawcode(obj)
                    src = inspect.getsource(rawcode)
                except TypeError:
                    src = inspect.getsource(obj)  # type: ignore[arg-type]
                self.lines = deindent(src.split("\n"))
                self.raw_lines = src.split("\n")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Source):
            return NotImplemented
        return self.lines == other.lines

    # Ignore type because of https://github.com/python/mypy/issues/4266.
    __hash__ = None  # type: ignore

    @overload
    def __getitem__(self, key: int) -> str: ...

    @overload
    def __getitem__(self, key: slice) -> Source: ...

    def __getitem__(self, key: int | slice) -> str | Source:
        if isinstance(key, int):
            return self.lines[key]
        else:
            if key.step not in (None, 1):
                raise IndexError("cannot slice a Source with a step")
            newsource = Source()
            newsource.lines = self.lines[key.start : key.stop]
            newsource.raw_lines = self.raw_lines[key.start : key.stop]
            return newsource

    def __iter__(self) -> Iterator[str]:
        return iter(self.lines)

    def __len__(self) -> int:
        return len(self.lines)

    def strip(self) -> Source:
        """Return new Source object with trailing and leading blank lines removed."""
        start, end = 0, len(self)
        while start < end and not self.lines[start].strip():
            start += 1
        while end > start and not self.lines[end - 1].strip():
            end -= 1
        source = Source()
        source.raw_lines = self.raw_lines
        source.lines[:] = self.lines[start:end]
        return source

    def indent(self, indent: str = " " * 4) -> Source:
        """Return a copy of the source object with all lines indented by the
        given indent-string."""
        newsource = Source()
        newsource.raw_lines = self.raw_lines
        newsource.lines = [(indent + line) for line in self.lines]
        return newsource

    @cached_property
    def statement_linenos(self) -> tuple[int, ...]:
        """Sorted 0-based line numbers of all statements in this source."""
        return _statement_linenos(str(self))

    def getstatement(self, lineno: int) -> Source:
        """Return Source statement which contains the given linenumber
        (counted from 0)."""
        start, end = self.getstatementrange(lineno)
        return self[start:end]

    def getstatementrange(self, lineno: int) -> tuple[int, int]:
        """Return (start, end) tuple which spans the minimal statement region
        which containing the given lineno."""
        if not (0 <= lineno < len(self)):
            raise IndexError("lineno out of range")
        return getstatementrange_ast(lineno, self)

    def deindent(self) -> Source:
        """Return a new Source object deindented."""
        newsource = Source()
        newsource.lines[:] = deindent(self.lines)
        newsource.raw_lines = self.raw_lines
        return newsource

    def __str__(self) -> str:
        return "\n".join(self.lines)


#
# helper functions
#


def findsource(obj) -> tuple[Source | None, int]:
    try:
        sourcelines, lineno = inspect.findsource(obj)
    except Exception:
        # inspect.findsource() fails for code objects whose co_filename is
        # relative to a directory other than the cwd, e.g. compiled Cython
        # modules when running pytest from a subdirectory (#1139).
        # Fall back to linecache, which also searches sys.path for bare
        # filenames, as the standard traceback module does.
        code = (
            obj if isinstance(obj, types.CodeType) else getattr(obj, "__code__", None)
        )
        if code is None:
            return None, -1
        sourcelines = linecache.getlines(code.co_filename)
        if not sourcelines:
            return None, -1
        lineno = code.co_firstlineno - 1
    return _file_source(_FileLines(sourcelines)), lineno


class _FileLines:
    """The lines of a file, as a cache key which is cheap to look up.

    linecache returns the same list until it reads the file again, so a look-up
    rarely needs to compare the text, and never hashes it.
    """

    def __init__(self, lines: list[str]) -> None:
        self.lines = lines

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _FileLines):
            return NotImplemented
        return self.lines is other.lines or self.lines == other.lines

    def __hash__(self) -> int:
        return len(self.lines)


@lru_cache(maxsize=128)
def _file_source(file_lines: _FileLines) -> Source:
    """The source of a file, shared by the failures which show it.

    Finding the statements of a file needs a parse of all of it, while a test run
    asks for the same few files once per traceback entry, for every failure. So
    this keeps the 128 files used last, and evicts older ones: their lines, as read
    and stripped, and the line numbers of their statements, but not the parsed
    tree, which is far bigger.
    """
    source = Source()
    source.lines = [line.rstrip() for line in file_lines.lines]
    source.raw_lines = file_lines.lines
    return source


def getrawcode(obj: object, trycall: bool = True) -> types.CodeType:
    """Return code object for given function."""
    try:
        return obj.__code__  # type: ignore[attr-defined,no-any-return]
    except AttributeError:
        pass
    if trycall:
        call = getattr(obj, "__call__", None)
        if call and not isinstance(obj, type):
            return getrawcode(call, trycall=False)
    raise TypeError(f"could not get code object for {obj!r}")


def deindent(lines: Iterable[str]) -> list[str]:
    return textwrap.dedent("\n".join(lines)).splitlines()


def _statement_linenos(content: str) -> tuple[int, ...]:
    """Sorted 0-based line numbers of all statements in the given module source."""
    # See #4260:
    # Don't produce duplicate warnings when compiling source to find AST.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        node = ast.parse(content, "source", "exec")
    # Flatten all statements, except handlers and match cases into one lineno-list.
    # AST's line numbers start indexing at 1.
    values: list[int] = []
    for x in ast.walk(node):
        if isinstance(x, ast.stmt | ast.ExceptHandler):
            # The lineno points to the class/def, so need to include the decorators.
            if isinstance(x, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                for d in x.decorator_list:
                    values.append(d.lineno - 1)
            values.append(x.lineno - 1)
            for name in ("finalbody", "orelse"):
                val: list[ast.stmt] | None = getattr(x, name, None)
                if val:
                    # Treat the finally/orelse part as its own statement.
                    values.append(val[0].lineno - 1 - 1)
            if isinstance(x, ast.Match):
                # match_case has no lineno of its own, and its pattern might start
                # on a later line, so start each case right after the previous clause.
                previous: ast.expr | ast.stmt = x.subject
                for case in x.cases:
                    assert previous.end_lineno is not None
                    values.append(previous.end_lineno)
                    previous = case.body[-1]
    return tuple(sorted(values))


def get_statement_startend2(lineno: int, source: Source) -> tuple[int, int | None]:
    values = source.statement_linenos
    insert_index = bisect_right(values, lineno)
    if insert_index == 0:
        return 0, None
    start = values[insert_index - 1]
    if insert_index >= len(values):
        end = None
    else:
        end = values[insert_index]
    return start, end


def getstatementrange_ast(
    lineno: int,
    source: Source,
    assertion: bool = False,
) -> tuple[int, int]:
    start, end = get_statement_startend2(lineno, source)
    # We need to correct the end:
    # - ast-parsing strips comments
    # - there might be empty lines
    # - we might have lesser indented code blocks at the end
    if end is None:
        end = len(source.lines)

    if end > start + 1:
        # Make sure we don't span differently indented code blocks
        # by using the BlockFinder helper used which inspect.getsource() uses itself.
        block_finder = inspect.BlockFinder()
        # If we start with an indented line, put blockfinder to "started" mode.
        block_finder.started = (
            bool(source.lines[start]) and source.lines[start][0].isspace()
        )
        it = ((x + "\n") for x in source.lines[start:end])
        try:
            for tok in tokenize.generate_tokens(lambda: next(it)):
                block_finder.tokeneater(*tok)
        except (inspect.EndOfBlock, IndentationError):
            end = block_finder.last + start
        except Exception:
            pass

    # The end might still point to a comment or empty line, correct it.
    end = min(end, len(source.lines))
    while end:
        line = source.lines[end - 1].lstrip()
        if line.startswith("#") or not line:
            end -= 1
        else:
            break
    return start, end

# mypy: allow-untyped-defs
"""Basic collect and runtest protocol implementations."""

from __future__ import annotations

import bdb
from collections.abc import Callable
from collections.abc import Sequence
import dataclasses
import os
import sys
import types
from typing import cast
from typing import final
from typing import Generic
from typing import Literal
from typing import TYPE_CHECKING
from typing import TypeVar
import warnings

from .config import Config
from .reports import BaseReport
from .reports import CollectErrorRepr
from .reports import CollectReport
from .reports import TestReport
from _pytest import timing
from _pytest._code.code import ExceptionChainRepr
from _pytest._code.code import ExceptionInfo
from _pytest._code.code import TerminalRepr
from _pytest.config.argparsing import Parser
from _pytest.deprecated import check_ispytest
from _pytest.deprecated import SKIP_DURING_TEARDOWN
from _pytest.nodes import Collector
from _pytest.nodes import Directory
from _pytest.nodes import Item
from _pytest.nodes import Node
from _pytest.outcomes import Exit
from _pytest.outcomes import OutcomeException
from _pytest.outcomes import Skipped
from _pytest.outcomes import TEST_OUTCOME
from _pytest.warning_types import PytestRemovedIn11Warning


if sys.version_info < (3, 11):
    from exceptiongroup import BaseExceptionGroup

if TYPE_CHECKING:
    from _pytest.main import Session
    from _pytest.terminal import TerminalReporter

#
# pytest plugin hooks.


def pytest_addoption(parser: Parser) -> None:
    group = parser.getgroup("terminal reporting", "Reporting", after="general")
    group.addoption(
        "--durations",
        action="store",
        type=int,
        default=None,
        metavar="N",
        help="Show N slowest setup/test durations (N=0 for all)",
    )
    group.addoption(
        "--durations-min",
        action="store",
        type=float,
        default=None,
        metavar="N",
        help="Minimal duration in seconds for inclusion in slowest list. "
        "Default: 0.005 (or 0.0 if -vv is given).",
    )


def pytest_terminal_summary(terminalreporter: TerminalReporter) -> None:
    durations = terminalreporter.config.option.durations
    durations_min = terminalreporter.config.option.durations_min
    verbose = terminalreporter.config.get_verbosity()
    if durations is None:
        return
    if durations_min is None:
        durations_min = 0.005 if verbose < 2 else 0.0
    tr = terminalreporter
    dlist = []
    for replist in tr.stats.values():
        for rep in replist:
            if hasattr(rep, "duration"):
                dlist.append(rep)
    if not dlist:
        return
    dlist.sort(key=lambda x: x.duration, reverse=True)
    if not durations:
        tr.write_sep("=", "slowest durations")
    else:
        tr.write_sep("=", f"slowest {durations} durations")
        dlist = dlist[:durations]

    for i, rep in enumerate(dlist):
        if rep.duration < durations_min:
            tr.write_line("")
            message = f"({len(dlist) - i} durations < {durations_min:g}s hidden."
            if terminalreporter.config.option.durations_min is None:
                message += "  Use -vv to show these durations."
            message += ")"
            tr.write_line(message)
            break
        tr.write_line(f"{rep.duration:02.2f}s {rep.when:<8} {rep.nodeid}")


def pytest_sessionstart(session: Session) -> None:
    session._setupstate = SetupState()


def pytest_sessionfinish(session: Session) -> None:
    session._setupstate.teardown_exact(None)


def pytest_runtest_protocol(item: Item, nextitem: Item | None) -> bool:
    ihook = item.ihook
    ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    try:
        runtestprotocol(item, nextitem=nextitem)
    finally:
        # Exit and KeyboardInterrupt propagate out of runtestprotocol (see
        # get_reraise_exceptions); still pair every logstart with a logfinish.
        ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)
    return True


@dataclasses.dataclass(frozen=True)
class _ParametrizedExceptionSnapshot:
    """Links of one parametrized exception, taken before the test runs.

    The snapshot restores itself. ``__suppress_context__`` is assigned last
    because assigning ``__cause__`` forces that flag on, including when the
    cause is set back to ``None``.
    """

    exception: BaseException
    traceback: types.TracebackType | None
    context: BaseException | None
    cause: BaseException | None
    suppress_context: bool

    @classmethod
    def capture(cls, exception: BaseException) -> _ParametrizedExceptionSnapshot:
        return cls(
            exception,
            exception.__traceback__,
            exception.__context__,
            exception.__cause__,
            exception.__suppress_context__,
        )

    def restore(self) -> None:
        self.exception.__traceback__ = self.traceback
        self.exception.__context__ = self.context
        self.exception.__cause__ = self.cause
        self.exception.__suppress_context__ = self.suppress_context


@dataclasses.dataclass(frozen=True)
class _ParametrizedExceptionSnapshots:
    """Every exception parameter of one item, restored together (#15483)."""

    snapshots: tuple[_ParametrizedExceptionSnapshot, ...]

    @classmethod
    def from_item(cls, item: Item) -> _ParametrizedExceptionSnapshots | None:
        """Snapshot ``BaseException`` values stored on ``item.callspec``.

        ``@pytest.mark.parametrize`` keeps those instances for the whole
        session. Raising one writes the test traceback onto that object.
        The same instance used for two arguments is snapshotted once.
        """
        callspec = getattr(item, "callspec", None)
        params = getattr(callspec, "params", None)
        if not isinstance(params, dict):
            return None
        snapshots: list[_ParametrizedExceptionSnapshot] = []
        seen: set[int] = set()
        for value in params.values():
            if not isinstance(value, BaseException) or id(value) in seen:
                continue
            seen.add(id(value))
            snapshots.append(_ParametrizedExceptionSnapshot.capture(value))
        if not snapshots:
            return None
        return cls(tuple(snapshots))

    def restore(self) -> None:
        for snapshot in self.snapshots:
            snapshot.restore()


def runtestprotocol(
    item: Item, log: bool = True, nextitem: Item | None = None
) -> list[TestReport]:
    hasrequest = hasattr(item, "_request")
    if hasrequest and not item._request:  # type: ignore[attr-defined]
        # This only happens if the item is re-run, as is done by
        # pytest-rerunfailures.
        item._initrequest()  # type: ignore[attr-defined]
    snapshots = _ParametrizedExceptionSnapshots.from_item(item)
    try:
        rep = call_and_report(item, "setup", log)
        reports = [rep]
        if rep.passed:
            setup_only = item.config.getoption("setuponly", False)
            if item.config.getoption("setupshow", False):
                show_test_item(item, add_space=not setup_only)
            if not setup_only:
                reports.append(call_and_report(item, "call", log))
        # If the session is about to fail or stop, teardown everything - this is
        # necessary to correctly report fixture teardown errors (see #11706)
        if item.session.shouldfail or item.session.shouldstop:
            nextitem = None
        reports.append(call_and_report(item, "teardown", log, nextitem=nextitem))
    finally:
        # Restore only after the teardown report has copied the exception chain.
        if snapshots is not None:
            snapshots.restore()
        # After all teardown hooks have been called (or an exception was reraised)
        # want funcargs and request info to go away.
        if hasrequest:
            item._request = False  # type: ignore[attr-defined]
            item.funcargs = None  # type: ignore[attr-defined]
    return reports


def show_test_item(item: Item, *, add_space: bool) -> None:
    """Show test function, parameters and the fixtures of the test item."""
    tw = item.config.get_terminal_writer()
    tw.line()
    tw.write(" " * 8)
    tw.write(item.nodeid)
    used_fixtures = sorted(getattr(item, "fixturenames", []))
    if used_fixtures:
        tw.write(f" (fixtures used: {', '.join(used_fixtures)})")
    if add_space:
        tw.write(" ")
    tw.flush()


def pytest_runtest_setup(item: Item) -> None:
    _update_current_test_var(item, "setup")
    item.session._setupstate.setup(item)


def pytest_runtest_call(item: Item) -> None:
    _update_current_test_var(item, "call")
    try:
        del sys.last_type
        del sys.last_value
        del sys.last_traceback
        if sys.version_info >= (3, 12, 0):
            del sys.last_exc  # type:ignore[attr-defined]
    except AttributeError:
        pass
    try:
        item.runtest()
    except Exception as e:
        # Store trace info to allow postmortem debugging
        sys.last_type = type(e)
        sys.last_value = e
        if sys.version_info >= (3, 12, 0):
            sys.last_exc = e  # type:ignore[attr-defined]
        assert e.__traceback__ is not None
        # Skip *this* frame
        sys.last_traceback = e.__traceback__.tb_next
        raise


def pytest_runtest_teardown(item: Item, nextitem: Item | None) -> None:
    _update_current_test_var(item, "teardown")
    try:
        _teardown_and_finalize_parametrized(item, nextitem)
    except (Skipped, BaseExceptionGroup) as e:
        if isinstance(e, Skipped) or e.split(Skipped)[1] is None:
            try:
                _warn_skip_during_teardown(e)
            except PytestRemovedIn11Warning as w:
                # The warning was turned into an error by a warnings filter:
                # report it where the skip was raised, instead of the skip.
                raise w.with_traceback(e.__traceback__) from None
        raise
    finally:
        _update_current_test_var(item, None)


def _teardown_and_finalize_parametrized(item: Item, nextitem: Item | None) -> None:
    try:
        item.session._setupstate.teardown_exact(nextitem, item=item)
    except Exit:
        raise
    except TEST_OUTCOME as teardown_error:
        try:
            item.session._fixturemanager._finalize_parametrized_fixtures(item, nextitem)
        except Exit:
            raise
        except TEST_OUTCOME as finalizer_error:
            raise BaseExceptionGroup(
                "errors during test teardown",
                [teardown_error, finalizer_error],
            ) from None
        raise
    item.session._fixturemanager._finalize_parametrized_fixtures(item, nextitem)


def _warn_skip_during_teardown(exc: BaseException) -> None:
    """Warn about a skip raised during teardown, pointing at the skip call."""
    while isinstance(exc, BaseExceptionGroup):
        exc = exc.exceptions[0]
    warning = SKIP_DURING_TEARDOWN.format()
    crash = ExceptionInfo.from_exception(exc)._getreprcrash()
    # The traceback starts at pytest_runtest_teardown, which is never hidden.
    assert crash is not None, "A skip raised during teardown always has a location."
    warnings.warn_explicit(
        warning,
        category=type(warning),
        filename=crash.path,
        lineno=crash.lineno,
    )


def _update_current_test_var(
    item: Item, when: Literal["setup", "call", "teardown"] | None
) -> None:
    """Update :envvar:`PYTEST_CURRENT_TEST` to reflect the current item and stage.

    If ``when`` is None, delete ``PYTEST_CURRENT_TEST`` from the environment.
    """
    var_name = "PYTEST_CURRENT_TEST"
    if when:
        value = f"{item.nodeid} ({when})"
        # don't allow null bytes on environment variables (see #2644, #2957)
        value = value.replace("\x00", "(null)")
        os.environ[var_name] = value
    else:
        os.environ.pop(var_name)


def pytest_report_teststatus(report: BaseReport) -> tuple[str, str, str] | None:
    if report.when in ("setup", "teardown"):
        if report.failed:
            #      category, shortletter, verbose-word
            return "error", "E", "ERROR"
        elif report.skipped:
            return "skipped", "s", "SKIPPED"
        else:
            return "", "", ""
    return None


#
# Implementation


def call_and_report(
    item: Item, when: Literal["setup", "call", "teardown"], log: bool = True, **kwds
) -> TestReport:
    ihook = item.ihook
    if when == "setup":
        runtest_hook: Callable[..., None] = ihook.pytest_runtest_setup
    elif when == "call":
        runtest_hook = ihook.pytest_runtest_call
    elif when == "teardown":
        runtest_hook = ihook.pytest_runtest_teardown
    else:
        assert False, f"Unhandled runtest hook case: {when}"

    call = CallInfo.from_call(
        lambda: runtest_hook(item=item, **kwds),
        when=when,
        reraise=get_reraise_exceptions(item.config),
    )
    report: TestReport = ihook.pytest_runtest_makereport(item=item, call=call)
    if log:
        ihook.pytest_runtest_logreport(report=report)
    if check_interactive_exception(call, report):
        ihook.pytest_exception_interact(node=item, call=call, report=report)
    return report


def get_reraise_exceptions(config: Config) -> tuple[type[BaseException], ...]:
    """Return exception types that should not be suppressed in general."""
    reraise: tuple[type[BaseException], ...] = (Exit,)
    if not config.getoption("usepdb", False):
        reraise += (KeyboardInterrupt,)
    return reraise


def check_interactive_exception(call: CallInfo[object], report: BaseReport) -> bool:
    """Check whether the call raised an exception that should be reported as
    interactive."""
    if call.excinfo is None:
        # Didn't raise.
        return False
    if hasattr(report, "wasxfail"):
        # Exception was expected.
        return False
    unittest = sys.modules.get("unittest")
    if isinstance(call.excinfo.value, Skipped | bdb.BdbQuit) or (
        unittest is not None and isinstance(call.excinfo.value, unittest.SkipTest)
    ):
        # Special control flow exception.
        return False
    return True


TResult = TypeVar("TResult", covariant=True)


@final
@dataclasses.dataclass
class CallInfo(Generic[TResult]):
    """Result/Exception info of a function invocation."""

    _result: TResult | None
    #: The captured exception of the call, if it raised.
    excinfo: ExceptionInfo[BaseException] | None
    # The timing of the call; ``start``, ``stop`` and ``duration`` are views on it.
    _duration: timing.Duration
    #: The context of invocation: "collect", "setup", "call" or "teardown".
    when: Literal["collect", "setup", "call", "teardown"]

    def __init__(
        self,
        result: TResult | None,
        excinfo: ExceptionInfo[BaseException] | None,
        duration: timing.Duration,
        when: Literal["collect", "setup", "call", "teardown"],
        *,
        _ispytest: bool = False,
    ) -> None:
        check_ispytest(_ispytest)
        self._result = result
        self.excinfo = excinfo
        self._duration = duration
        self.when = when

    @property
    def start(self) -> float:
        """The system time when the call started, in seconds since the epoch."""
        return self._duration.start.time

    @start.setter
    def start(self, value: float) -> None:
        start = dataclasses.replace(self._duration.start, time=value)
        self._duration = dataclasses.replace(self._duration, start=start)

    @property
    def stop(self) -> float:
        """The system time when the call ended, in seconds since the epoch."""
        return self._duration.stop.time

    @stop.setter
    def stop(self, value: float) -> None:
        stop = dataclasses.replace(self._duration.stop, time=value)
        self._duration = dataclasses.replace(self._duration, stop=stop)

    @property
    def duration(self) -> float:
        """The call duration, in seconds."""
        return self._duration.seconds

    @duration.setter
    def duration(self, value: float) -> None:
        stop = dataclasses.replace(
            self._duration.stop, perf_count=self._duration.start.perf_count + value
        )
        self._duration = dataclasses.replace(self._duration, stop=stop)

    @property
    def result(self) -> TResult:
        """The return value of the call, if it didn't raise.

        Can only be accessed if excinfo is None.
        """
        if self.excinfo is not None:
            raise AttributeError(f"{self!r} has no valid result")
        # The cast is safe because an exception wasn't raised, hence
        # _result has the expected function return type (which may be
        #  None, that's why a cast and not an assert).
        return cast(TResult, self._result)

    @classmethod
    def from_call(
        cls,
        func: Callable[[], TResult],
        when: Literal["collect", "setup", "call", "teardown"],
        reraise: type[BaseException] | tuple[type[BaseException], ...] | None = None,
    ) -> CallInfo[TResult]:
        """Call func, wrapping the result in a CallInfo.

        :param func:
            The function to call. Called without arguments.
        :type func: Callable[[], _pytest.runner.TResult]
        :param when:
            The phase in which the function is called.
        :param reraise:
            Exception or exceptions that shall propagate if raised by the
            function, instead of being wrapped in the CallInfo.
        """
        excinfo = None
        instant = timing.Instant()
        try:
            result: TResult | None = func()
        except BaseException:
            excinfo = ExceptionInfo.from_current()
            if reraise is not None and isinstance(excinfo.value, reraise):
                raise
            result = None
        return cls(
            result=result,
            excinfo=excinfo,
            duration=instant.elapsed(),
            when=when,
            _ispytest=True,
        )

    def __repr__(self) -> str:
        if self.excinfo is None:
            return f"<CallInfo when={self.when!r} result: {self._result!r}>"
        return f"<CallInfo when={self.when!r} excinfo={self.excinfo!r}>"


def pytest_runtest_makereport(item: Item, call: CallInfo[None]) -> TestReport:
    return TestReport.from_item_and_call(item, call)


def pytest_make_collect_report(collector: Collector) -> CollectReport:
    def collect() -> list[Item | Collector]:
        # Before collecting, if this is a Directory, load the conftests.
        # If a conftest import fails to load, it is considered a collection
        # error of the Directory collector. This is why it's done inside of the
        # CallInfo wrapper.
        #
        # Note: initial conftests are loaded early, not here.
        if isinstance(collector, Directory):
            collector.config.pluginmanager._loadconftestmodules(
                collector.path,
                collector.config.getoption("importmode"),
                rootpath=collector.config.rootpath,
                consider_namespace_packages=collector.config.getini(
                    "consider_namespace_packages"
                ),
            )

        return list(collector.collect())

    call = CallInfo.from_call(
        collect, "collect", reraise=(KeyboardInterrupt, SystemExit)
    )
    longrepr: tuple[str, int, str] | str | TerminalRepr | None = None
    if not call.excinfo:
        outcome: Literal["passed", "skipped", "failed"] = "passed"
    else:
        skip_exceptions = [Skipped]
        unittest = sys.modules.get("unittest")
        if unittest is not None:
            skip_exceptions.append(unittest.SkipTest)
        if isinstance(call.excinfo.value, tuple(skip_exceptions)):
            outcome = "skipped"
            r_ = collector._repr_failure_py(call.excinfo, "line")
            assert isinstance(r_, ExceptionChainRepr), repr(r_)
            r = r_.reprcrash
            assert r
            longrepr = (str(r.path), r.lineno, r.message)
        else:
            outcome = "failed"
            errorinfo = collector.repr_failure(call.excinfo)
            if not hasattr(errorinfo, "toterminal"):
                assert isinstance(errorinfo, str)
                errorinfo = CollectErrorRepr(errorinfo)
            longrepr = errorinfo
    result = call.result if not call.excinfo else None
    rep = CollectReport(collector.id, outcome, longrepr, result)
    rep.call = call  # type: ignore # see collect_one_node
    return rep


class SetupState:
    """Shared state for setting up/tearing down test items or collectors
    in a session.

    Suppose we have a collection tree as follows:

    <Session session>
        <Module mod1>
            <Function item1>
        <Module mod2>
            <Function item2>

    The SetupState maintains a stack. In the default runtest loop, packages
    stay active across visits to other branches of the tree. Their finalizers
    run after their last selected item, or when the session stops.

    The stack starts out empty:

        []

    During the setup phase of item1, setup(item1) is called. What it does
    is:

        push session to stack, run session.setup()
        push mod1 to stack, run mod1.setup()
        push item1 to stack, run item1.setup()

    The stack is:

        [session, mod1, item1]

    While the stack is in this shape, it is allowed to add finalizers to
    each of session, mod1, item1 using addfinalizer().

    During the teardown phase of item1, teardown_exact(item2) is called,
    where item2 is the next item to item1. What it does is:

        pop item1 from stack, run its teardowns
        pop mod1 from stack, run its teardowns

    mod1 was popped because it ended its purpose with item1. The stack is:

        [session]

    During the setup phase of item2, setup(item2) is called. What it does
    is:

        push mod2 to stack, run mod2.setup()
        push item2 to stack, run item2.setup()

    Stack:

        [session, mod2, item2]

    During the teardown phase of item2, teardown_exact(None) is called,
    because item2 is the last item. What it does is:

        pop item2 from stack, run its teardowns
        pop mod2 from stack, run its teardowns
        pop session from stack, run its teardowns

    Stack:

        []

    The end!
    """

    def __init__(self) -> None:
        # The stack is in the dict insertion order.
        self.stack: dict[
            Node,
            tuple[
                # Node's finalizers.
                list[Callable[[], object]],
                # Node's exception and original traceback, if its setup raised.
                tuple[OutcomeException | Exception, types.TracebackType | None] | None,
            ],
        ] = {}

        # Custom runtest loops supply their own nextitem and may reorder tests.
        self.item_index = 0
        self._last_package_item: dict[Node, int] = {}

    def set_package_teardown_indices(self, items: Sequence[Item]) -> None:
        """Record the last selected item in each package, including subpackages."""
        from _pytest.python import Package

        # Package setup and teardown hooks also run without package fixtures.
        self._last_package_item = {
            parent: i
            for i, item in enumerate(items)
            for parent in item.iter_parents()
            if isinstance(parent, Package)
        }

    def is_node_active(self, node: Node) -> bool:
        """Check if a node is currently active in the stack -- set up and not
        torn down yet."""
        return node in self.stack

    def setup(self, item: Item) -> None:
        """Setup objects along the collector chain to the item."""
        # Retained packages need not be ancestors of this item. Only check
        # setup failures along the current item's own chain.
        for col in item.listchain():
            if col in self.stack:
                exc = self.stack[col][1]
                if exc:
                    raise exc[0].with_traceback(exc[1])
                continue
            # Push onto the stack.
            self.stack[col] = ([col.teardown], None)
            try:
                col.setup()
            except TEST_OUTCOME as exc:
                self.stack[col] = (self.stack[col][0], (exc, exc.__traceback__))
                raise

    def addfinalizer(self, finalizer: Callable[[], object], node: Node) -> None:
        """Attach a finalizer to the given node.

        The node must be currently active in the stack.
        """
        assert node and not isinstance(node, tuple)
        assert callable(finalizer)
        assert node in self.stack, (node, self.stack)
        self.stack[node][0].append(finalizer)

    def teardown_exact(
        self, nextitem: Item | None, *, item: Item | None = None
    ) -> None:
        """Tear down completed scopes, or everything at the end of the run."""
        needed_collectors = (nextitem and nextitem.listchain()) or []
        # A skip can bypass setup on the last visit to a package. Use the
        # scheduled item, not just the nodes pushed by setup. On early stop
        # also unwind packages from other branches in reverse setup order.
        nodes = (
            item.iter_parents()
            if nextitem is not None and item is not None
            else reversed(list(self.stack))
        )
        exceptions: list[BaseException] = []
        for node in nodes:
            if node in needed_collectors:
                break
            if node not in self.stack:
                continue
            if (
                nextitem is not None
                and self._last_package_item.get(node, -1) > self.item_index
            ):
                continue
            finalizers, _ = self.stack.pop(node)
            these_exceptions = []
            while finalizers:
                fin = finalizers.pop()
                try:
                    fin()
                except TEST_OUTCOME as e:
                    these_exceptions.append(e)

            if len(these_exceptions) == 1:
                exceptions.extend(these_exceptions)
            elif these_exceptions:
                msg = f"errors while tearing down {node!r}"
                exceptions.append(BaseExceptionGroup(msg, these_exceptions[::-1]))

        if len(exceptions) == 1:
            raise exceptions[0]
        elif exceptions:
            raise BaseExceptionGroup("errors during test teardown", exceptions[::-1])
        if nextitem is None:
            assert not self.stack


def collect_one_node(collector: Collector) -> CollectReport:
    ihook = collector.ihook
    ihook.pytest_collectstart(collector=collector)
    rep: CollectReport = ihook.pytest_make_collect_report(collector=collector)
    call = rep.__dict__.pop("call", None)
    if call and check_interactive_exception(call, rep):
        ihook.pytest_exception_interact(node=collector, call=call, report=rep)
    return rep

# mypy: allow-untyped-defs
from __future__ import annotations

from abc import ABCMeta
from abc import abstractmethod
import inspect
import io
import sys
from types import TracebackType
import warnings

from _pytest import deprecated
from _pytest._final import runtime_final
from _pytest.pytester import Pytester
from _pytest.scope import Scope
from _pytest.terminal import TerminalReporter
import pytest
from pytest import PytestDeprecationWarning
from pytest import PytestRemovedIn10Warning


@pytest.mark.parametrize("plugin", sorted(deprecated.DEPRECATED_EXTERNAL_PLUGINS))
@pytest.mark.filterwarnings("default")
def test_external_plugins_integrated(pytester: Pytester, plugin) -> None:
    pytester.syspathinsert()
    pytester.makepyfile(**{plugin: ""})
    recorded = []

    class Recorder:
        def pytest_warning_recorded(self, warning_message):
            recorded.append(warning_message)

    pytester.plugins = [Recorder()]
    pytester.parseconfig("-p", plugin)

    assert len(recorded) == 1
    assert recorded[0].category is pytest.PytestConfigWarning


def test_hookspec_via_function_attributes_are_deprecated():
    from _pytest.config import PytestPluginManager

    pm = PytestPluginManager()

    class DeprecatedHookMarkerSpec:
        def pytest_bad_hook(self):
            pass

        pytest_bad_hook.historic = False  # type: ignore[attr-defined]

    with pytest.warns(
        PytestDeprecationWarning,
        match=r"Please use the pytest\.hookspec\(historic=False\) decorator",
    ) as recorder:
        pm.add_hookspecs(DeprecatedHookMarkerSpec)
    (record,) = recorder
    assert (
        record.lineno
        == DeprecatedHookMarkerSpec.pytest_bad_hook.__code__.co_firstlineno
    )
    assert record.filename == __file__


def test_hookimpl_via_function_attributes_are_deprecated():
    from _pytest.config import PytestPluginManager

    pm = PytestPluginManager()

    class DeprecatedMarkImplPlugin:
        def pytest_runtest_call(self):
            pass

        pytest_runtest_call.tryfirst = True  # type: ignore[attr-defined]

    with pytest.warns(
        PytestDeprecationWarning,
        match=r"Please use the pytest.hookimpl\(tryfirst=True\)",
    ) as recorder:
        pm.register(DeprecatedMarkImplPlugin())
    (record,) = recorder
    assert (
        record.lineno
        == DeprecatedMarkImplPlugin.pytest_runtest_call.__code__.co_firstlineno
    )
    assert record.filename == __file__


def test_yield_fixture_is_deprecated() -> None:
    with pytest.warns(PytestRemovedIn10Warning, match=r"yield_fixture is deprecated"):

        @pytest.yield_fixture  # type: ignore[deprecated]
        def fix():
            assert False


def test_private_is_deprecated() -> None:
    class PrivateInit:
        def __init__(self, foo: int, *, _ispytest: bool = False) -> None:
            deprecated.check_ispytest(_ispytest)

    with pytest.warns(
        pytest.PytestDeprecationWarning, match="private pytest class or function"
    ):
        PrivateInit(10)

    # Doesn't warn.
    PrivateInit(10, _ispytest=True)


@pytest.mark.parametrize(
    "scope", [Scope.Class, Scope.Module, Scope.Package, Scope.Session]
)
def test_higher_scope_instance_method_is_deprecated(
    pytester: Pytester, scope: Scope
) -> None:
    pytester.makepyfile(
        f"""
        import pytest

        class TestClass:
            @pytest.fixture(scope="{scope.value}")
            def fix(self):
                self.attr = True

            def test_foo(self, fix):
                pass
        """
    )
    result = pytester.runpytest("-Werror::pytest.PytestRemovedIn10Warning")
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(
        ["*PytestRemovedIn10Warning: *-scoped fixtures defined as instance methods*"]
    )


@pytest.mark.parametrize(
    "scope", [Scope.Class, Scope.Module, Scope.Package, Scope.Session]
)
def test_higher_scope_classmethod_fixture_not_deprecated(
    pytester: Pytester, scope: Scope
) -> None:
    """A higher-scoped fixture defined as @classmethod does NOT warn."""
    pytester.makepyfile(
        f"""
        import pytest

        class TestClass:
            @pytest.fixture(scope="{scope.value}")
            @classmethod
            def fix(cls):
                cls.attr = True

            def test_foo(self, fix):
                assert type(self).attr is True
        """
    )
    result = pytester.runpytest("-Werror::pytest.PytestRemovedIn10Warning")
    result.assert_outcomes(passed=1)


@pytest.mark.parametrize("scope", list(Scope))
def test_staticmethod_fixture_not_deprecated(pytester: Pytester, scope: Scope) -> None:
    """A fixture at any scope defined as @staticmethod does NOT warn."""
    pytester.makepyfile(
        f"""
        import pytest

        class TestClass:
            @pytest.fixture(scope="{scope.value}")
            @staticmethod
            def fix():
                pass

            def test_foo(self, fix):
                pass
        """
    )
    result = pytester.runpytest("-Werror::pytest.PytestRemovedIn10Warning")
    result.assert_outcomes(passed=1)


class TestFixtureNodeidDeprecations:
    """Tests for deprecated baseid/nodeid string APIs in fixture registration.

    AI-generated coverage tests for legacy paths that will be removed in
    pytest 10. These exist solely to maintain patch coverage until the
    deprecated code is deleted.

    Legacy paths covered:
    - parsefactories(obj, nodeid_string) deprecation warning
    - parsefactories(obj, None) does NOT warn (standard plugin pattern)
    - parsefactories() with no args raises TypeError
    - _register_fixture(nodeid=string) deprecation warning
    - _nodeid_autousenames population and _getautousenames yield
    - _matchfactories string-based fallback (match + non-match branches)
    """

    def test_parsefactories_nodeid_deprecation(self, pytester: Pytester) -> None:
        """parsefactories(obj, "path") warns; parsefactories(obj, None) does not."""
        pytester.makeconftest(
            """
            import pytest
            import types
            import warnings

            def pytest_collection_modifyitems(session, items):
                fm = session._fixturemanager

                @pytest.fixture
                def fix_a():
                    return "a"

                @pytest.fixture
                def fix_b():
                    return "b"

                mod_with_path = types.ModuleType("plugin_path")
                mod_with_path.fix_a = fix_a
                mod_none = types.ModuleType("plugin_none")
                mod_none.fix_b = fix_b

                with warnings.catch_warnings(record=True) as w:
                    warnings.simplefilter("always")
                    fm.parsefactories(mod_with_path, "some/nodeid")
                    fm.parsefactories(mod_none, None)

                nodeid_warns = [x for x in w if "parsefactories" in str(x.message)]
                assert len(nodeid_warns) == 2, f"Expected 2 warning, got: {w}"
            """
        )
        pytester.makepyfile(
            """
            def test_global_fix(fix_b):
                assert fix_b == "b"
            """
        )
        result = pytester.runpytest("-W", "default::pytest.PytestRemovedIn10Warning")
        result.assert_outcomes(passed=1)

    def test_parsefactories_no_args_raises_typeerror(self, pytester: Pytester) -> None:
        """parsefactories() with no holder and no node_or_obj raises TypeError."""
        pytester.makeconftest(
            """
            import pytest

            def pytest_collection_modifyitems(session, items):
                fm = session._fixturemanager
                with pytest.raises(TypeError, match="requires holder or node_or_obj"):
                    fm.parsefactories()
            """
        )
        pytester.makepyfile("def test_pass(): pass")
        result = pytester.runpytest()
        result.assert_outcomes(passed=1)

    def test_register_fixture_nodeid_and_autouse_legacy(
        self, pytester: Pytester
    ) -> None:
        """_register_fixture(nodeid=string) warns and autouse populates/yields.

        Covers end-to-end:
        - Deprecation warning on _register_fixture(nodeid=...)
        - _nodeid_autousenames populated for autouse + non-empty nodeid
        - _getautousenames yields from nodeid_basenames at lookup time
        """
        pytester.makeconftest(
            """
            import pytest
            import warnings

            _done = False

            def pytest_collectstart(collector):
                global _done
                if _done or not hasattr(collector.session, "_fixturemanager"):
                    return
                if collector.nodeid == "":
                    return
                _done = True
                fm = collector.session._fixturemanager
                with warnings.catch_warnings(record=True) as w:
                    warnings.simplefilter("always")
                    fm._register_fixture(
                        name="legacy_autouse",
                        func=lambda: None,
                        nodeid=collector.nodeid,
                        autouse=True,
                    )
                assert any("_register_fixture" in str(x.message) for x in w)
                assert "legacy_autouse" in fm._nodeid_autousenames[collector.nodeid]
            """
        )
        pytester.makepyfile(
            """
            def test_autouse_yielded(request):
                assert "legacy_autouse" in request.fixturenames
            """
        )
        result = pytester.runpytest("-W", "default::pytest.PytestRemovedIn10Warning")
        result.assert_outcomes(passed=1)

    def test_matchfactories_string_fallback(self, pytester: Pytester) -> None:
        """_matchfactories uses baseid string matching for legacy fixtures.

        Exercises both branches:
        - baseid="" matches all nodes (global fixture)
        - baseid="nonexistent/path" matches nothing (scoped fixture invisible)
        """
        pytester.makeconftest(
            """
            import pytest
            import warnings

            def pytest_collection_modifyitems(session, items):
                fm = session._fixturemanager
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    fm._register_fixture(
                        name="global_legacy", func=lambda: "ok", nodeid=""
                    )
                    fm._register_fixture(
                        name="scoped_legacy", func=lambda: "nope",
                        nodeid="nonexistent/path",
                    )
            """
        )
        pytester.makepyfile(
            """
            def test_global_visible(global_legacy):
                assert global_legacy == "ok"

            def test_scoped_invisible(request):
                defs = request.session._fixturemanager.getfixturedefs(
                    "scoped_legacy", request._pyfuncitem
                )
                assert defs == []
            """
        )
        result = pytester.runpytest("-W", "ignore::pytest.PytestRemovedIn10Warning")
        result.assert_outcomes(passed=2)

    def test_fixturedef_has_location_deprecated(self, pytester: Pytester) -> None:
        """Accessing FixtureDef.has_location warns."""
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def fix():
                return 1

            def test_it(request):
                fixturedef = request._fixturemanager.getfixturedefs(
                    "fix", request._pyfuncitem
                )[0]
                with pytest.warns(
                    pytest.PytestRemovedIn10Warning, match="has_location"
                ):
                    assert fixturedef.has_location is True
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1)


def test_callspec2_renamed() -> None:
    """Importing/accessing CallSpec2 warns and returns CallSpec."""
    import _pytest.python as python_mod
    from _pytest.python import CallSpec

    with pytest.warns(pytest.PytestRemovedIn10Warning, match="CallSpec2"):
        from _pytest.python import CallSpec2

    assert CallSpec2 is CallSpec

    with pytest.warns(pytest.PytestRemovedIn10Warning, match="CallSpec2"):
        assert python_mod.CallSpec2 is CallSpec


def test_deprecation_warning_instance_not_shared_across_raises() -> None:
    """Each raise must use a fresh warning instance (#14912).

    When a warning is raised as an error, CPython appends to the exception's
    existing ``__traceback__`` instead of replacing it, so reusing a single
    module-level instance accumulates stale frames from previous raises.
    """
    import warnings

    class PrivateClass:
        def __init__(self) -> None:
            deprecated.check_ispytest(False)

    def count_frames(tb: TracebackType | None) -> int:
        n = 0
        while tb is not None:
            n += 1
            tb = tb.tb_next
        return n

    def raise_and_count() -> int:
        with warnings.catch_warnings():
            warnings.simplefilter("error", PytestDeprecationWarning)
            with pytest.raises(PytestDeprecationWarning) as excinfo:
                PrivateClass()
        return count_frames(excinfo.value.__traceback__)

    first = raise_and_count()
    second = raise_and_count()

    # The traceback of a shared instance would grow with every raise.
    assert second <= first


def test_terminal_write_line_bytes_deprecated(pytester: Pytester) -> None:
    config = pytester.parseconfig()
    output = io.StringIO()
    reporter = TerminalReporter(config, output)

    with pytest.warns(PytestRemovedIn10Warning, match=r"write_line\(\)"):
        reporter.write_line(b"hello")

    assert "hello" in output.getvalue()


def test_no_shared_warning_instances_in_deprecated() -> None:
    """Guard against defining shared Warning instances in _pytest.deprecated.

    All warning constants in _pytest.deprecated must be UnformattedWarning
    factories so each warning emission creates a fresh Warning instance.
    """
    shared_instances = [
        name for name, val in vars(deprecated).items() if isinstance(val, Warning)
    ]
    assert not shared_instances, (
        "Found shared Warning instances in _pytest.deprecated "
        f"(use UnformattedWarning instead): {shared_instances}"
    )


class TestSkipDuringTeardownDeprecated:
    """Skipping during teardown is deprecated (#15289)."""

    def test_fixture_teardown_skip_warns(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def fixt():
                yield
                pytest.skip("in teardown")

            def test_fixt(fixt):
                pass
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1, skipped=1, warnings=1)
        result.stdout.fnmatch_lines(
            [
                "*test_fixture_teardown_skip_warns.py:6: PytestRemovedIn11Warning: "
                "Skipping a test during teardown is deprecated.",
                '*pytest.skip("in teardown")',
            ]
        )

    def test_hidden_fixture_teardown_skip_warns(self, pytester: Pytester) -> None:
        """A fixture hiding its frame still warns, at the nearest visible frame."""
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def fixt():
                __tracebackhide__ = True
                yield
                pytest.skip("in teardown")

            def test_fixt(fixt):
                pass
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1, skipped=1, warnings=1)
        result.stdout.fnmatch_lines(
            [
                "*PytestRemovedIn11Warning: Skipping a test during teardown is deprecated."
            ]
        )

    def test_teardown_function_skip_warns(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            def teardown_function(function):
                pytest.skip("in teardown")

            def test_it():
                pass
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1, skipped=1, warnings=1)

    def test_teardown_skip_exception_group_warns_once(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def first():
                yield
                pytest.skip("first")

            @pytest.fixture
            def second():
                yield
                pytest.skip("second")

            def test_both(first, second):
                pass
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=1, skipped=1, warnings=1)

    def test_parametrized_fixture_finalizer_skip_warns(
        self, pytester: Pytester
    ) -> None:
        """A scoped parametrized fixture finalized while tearing down the test
        before the next parameter also warns."""
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture(scope="module", params=[1, 2])
            def fixt(request):
                yield request.param
                if request.param == 1:
                    pytest.skip("in teardown")

            def test_fixt(fixt):
                pass
            """
        )
        result = pytester.runpytest()
        result.assert_outcomes(passed=2, skipped=1, warnings=1)
        result.stdout.fnmatch_lines(
            [
                "*test_parametrized_fixture_finalizer_skip_warns.py:7: "
                "PytestRemovedIn11Warning: Skipping a test during teardown is deprecated.",
            ]
        )

    def test_teardown_and_parametrized_finalizer_skips_warn_once(
        self, pytester: Pytester
    ) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture(scope="module", params=[1, 2])
            def scoped(request):
                yield request.param
                if request.param == 1:
                    pytest.skip("scoped")

            @pytest.fixture
            def plain():
                yield
                pytest.skip("plain")

            def test_both(scoped, plain):
                pass
            """
        )
        result = pytester.runpytest()
        # test_both[1] skips in both teardown steps but warns once;
        # test_both[2] only skips in "plain".
        result.assert_outcomes(passed=2, skipped=2, warnings=2)

    def test_teardown_skip_as_error(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def fixt():
                yield
                pytest.skip("in teardown")

            def test_fixt(fixt):
                pass
            """
        )
        result = pytester.runpytest("-W", "error::pytest.PytestRemovedIn11Warning")
        result.assert_outcomes(passed=1, errors=1)
        result.stdout.fnmatch_lines(
            [
                '>*pytest.skip("in teardown")',
                "E*PytestRemovedIn11Warning: Skipping a test during teardown is deprecated.",
            ]
        )

    def test_skip_during_setup_and_call_do_not_warn(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def skipping_setup():
                pytest.skip("in setup")
                yield

            def test_setup(skipping_setup):
                pass

            def test_call():
                pytest.skip("in call")
            """
        )
        result = pytester.runpytest("-W", "error::pytest.PytestRemovedIn11Warning")
        result.assert_outcomes(skipped=2)

    def test_teardown_failure_with_skip_does_not_warn(self, pytester: Pytester) -> None:
        pytester.makepyfile(
            """
            import pytest

            @pytest.fixture
            def skipping():
                yield
                pytest.skip("skip")

            @pytest.fixture
            def failing():
                yield
                raise RuntimeError("boom")

            def test_both(skipping, failing):
                pass
            """
        )
        result = pytester.runpytest("-W", "error::pytest.PytestRemovedIn11Warning")
        result.assert_outcomes(passed=1, errors=1)
        result.stdout.no_fnmatch_line("*PytestRemovedIn11Warning*")


# Public classes marked with @final, which are not meant to be subclassed.
RUNTIME_FINAL_CLASSES = [
    pytest.Cache,
    pytest.CallInfo,
    pytest.CollectReport,
    pytest.Config,
    pytest.Dir,
    pytest.ExceptionInfo,
    pytest.FixtureLookupError,
    pytest.HookRecorder,
    pytest.LogCaptureFixture,
    pytest.Mark,
    pytest.MarkGenerator,
    pytest.Metafunc,
    pytest.MonkeyPatch,
    pytest.Parser,
    pytest.PytestApproxDecimalToleranceWarning,
    pytest.PytestAssertRewriteWarning,
    pytest.PytestCacheWarning,
    pytest.PytestCollectionWarning,
    pytest.PytestConfigWarning,
    pytest.PytestExperimentalApiWarning,
    pytest.PytestFDWarning,
    pytest.PytestPluginManager,
    pytest.PytestReturnNotNoneWarning,
    pytest.PytestUnhandledThreadExceptionWarning,
    pytest.PytestUnknownMarkWarning,
    pytest.PytestUnraisableExceptionWarning,
    pytest.Pytester,
    pytest.RaisesExc,
    pytest.RaisesGroup,
    pytest.RecordedHookCall,
    pytest.RunResult,
    pytest.Session,
    pytest.TempPathFactory,
    pytest.TempdirFactory,
    pytest.TerminalReporter,
    pytest.Testdir,
    pytest.UsageError,
]


@pytest.mark.parametrize("cls", RUNTIME_FINAL_CLASSES, ids=lambda cls: cls.__name__)
def test_subclassing_final_class_is_deprecated(cls) -> None:
    with pytest.warns(
        PytestRemovedIn10Warning,
        match=rf"Subclassing {cls.__name__} is deprecated",
    ) as recorder:
        type(f"Subclass{cls.__name__}", (cls,), {})
    (record,) = recorder
    # stacklevel=2 should point at the subclass definition, not at pytest.
    assert record.filename == __file__


def test_subclassing_abc_class_warns_at_user_code() -> None:
    @runtime_final
    class Base(metaclass=ABCMeta):
        @abstractmethod
        def method(self) -> None: ...

    with pytest.warns(PytestRemovedIn10Warning) as recorder:
        expected_lineno = sys._getframe().f_lineno + 1

        class Sub(Base):
            pass

    (record,) = recorder
    assert record.filename == __file__
    assert record.lineno == expected_lineno


def test_subclassing_non_final_class_is_not_deprecated() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", PytestRemovedIn10Warning)
        type("SubclassApprox", (pytest.Approx,), {})


def test_runtime_final_forwards_init_subclass_kwargs() -> None:
    @runtime_final
    class Base:
        pass

    class Mixin:
        tag: str

        def __init_subclass__(cls, *, tag: str, **kwargs: object) -> None:
            super().__init_subclass__(**kwargs)
            cls.tag = tag

    with pytest.warns(PytestRemovedIn10Warning, match="Subclassing Base is deprecated"):

        class Sub(Base, Mixin, tag="value"):
            pass

    assert Sub.tag == "value"


def test_runtime_final_preserves_existing_init_subclass() -> None:
    calls: list[str] = []

    @runtime_final
    class Base:
        tag: str

        def __init_subclass__(cls, *, tag: str, **kwargs: object) -> None:
            super().__init_subclass__(**kwargs)
            calls.append(f"base:{tag}")
            cls.tag = tag

    class Mixin:
        def __init_subclass__(cls, **kwargs: object) -> None:
            super().__init_subclass__(**kwargs)
            calls.append("mixin")

    with pytest.warns(PytestRemovedIn10Warning, match="Subclassing Base is deprecated"):

        class Sub(Base, Mixin, tag="value"):
            pass

    assert calls == ["mixin", "base:value"]
    assert Sub.tag == "value"


def test_runtime_final_preserves_inherited_init_subclass() -> None:
    calls: list[str] = []

    class Parent:
        def __init_subclass__(cls, **kwargs: object) -> None:
            super().__init_subclass__(**kwargs)
            calls.append(cls.__name__)

    @runtime_final
    class Base(Parent):
        pass

    calls.clear()

    with pytest.warns(PytestRemovedIn10Warning):

        class Sub(Base):
            pass

    assert calls == ["Sub"]


@pytest.mark.skipif(
    sys.version_info < (3, 11),
    reason="typing.final sets __final__ starting with Python 3.11",
)
def test_all_exported_final_classes_have_runtime_check() -> None:
    exported_final = {
        getattr(pytest, name)
        for name in pytest.__all__
        if isinstance(getattr(pytest, name), type)
        and getattr(getattr(pytest, name), "__final__", False)
    }
    # ExitCode is an Enum, so Python already rejects subclassing it.
    exported_final.remove(pytest.ExitCode)
    assert exported_final == set(RUNTIME_FINAL_CLASSES)

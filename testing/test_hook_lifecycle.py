"""Check what doc/en/explanation/hook-lifecycle.rst says about hook calls.

The order of the hooks is read from the picture on the page. If a test here fails after an
intentional change to pytest, update the page.
"""

from __future__ import annotations

import inspect
import itertools
from pathlib import Path
import re

from _pytest import hookspec
from _pytest.config import ExitCode
from _pytest.config import PytestPluginManager
from _pytest.pytester import Pytester
import pytest


PAGE = Path(__file__).parent.parent / "doc/en/explanation/hook-lifecycle.rst"

#: Hooks which the page deliberately does not mention.
NOT_ON_PAGE = {
    "pytest_addhooks",
    "pytest_assertion_pass",
    "pytest_collect_directory",
    "pytest_collection_finish",
    "pytest_collectreport",
    "pytest_collectstart",
    "pytest_enter_pdb",
    "pytest_fixture_post_finalizer",
    "pytest_fixture_setup",
    "pytest_internalerror",
    "pytest_itemcollected",
    "pytest_leave_pdb",
    "pytest_make_collect_report",
    "pytest_make_parametrize_id",
    "pytest_markeval_namespace",
    "pytest_plugin_registered",
    "pytest_pycollect_makeitem",
    "pytest_pycollect_makemodule",
    "pytest_pyfunc_call",
    "pytest_report_collectionfinish",
    "pytest_report_from_serializable",
    "pytest_report_teststatus",
    "pytest_report_to_serializable",
    "pytest_runtest_logstart",
    "pytest_warning_recorded",
}


@pytest.fixture(scope="module")
def page() -> str:
    if not PAGE.is_file():
        pytest.skip("the documentation sources are not available")
    return PAGE.read_text(encoding="utf-8")


def documented_order(page: str) -> list[str]:
    """Return the hooks in the picture from top to bottom."""
    _, _, rest = page.partition(".. container:: hook-timeline\n")
    assert rest, "the picture is missing"
    # The picture ends at the first line which is not indented.
    picture = re.split(r"^(?=\S)", rest, maxsplit=1, flags=re.MULTILINE)[0]
    return re.findall(r":hook:`(?:\w+ <)?(pytest_\w+)>?`", picture)


class HookCalls:
    """Plugin which records the order of the calls to the given hooks."""

    def __init__(self, names: list[str]) -> None:
        self.names = names
        self.calls: list[str] = []

    def pytest_addhooks(self, pluginmanager: PytestPluginManager) -> None:
        def before(hook_name: str, hook_impls: object, kwargs: object) -> None:
            if hook_name in self.names:
                self.calls.append(hook_name)

        def after(
            outcome: object, hook_name: str, hook_impls: object, kwargs: object
        ) -> None:
            pass

        pluginmanager.add_hookcall_monitoring(before, after)


def test_every_hook_is_on_page_or_deliberately_not(page: str) -> None:
    hooks = {
        name
        for name, _ in inspect.getmembers(hookspec, inspect.isfunction)
        if name.startswith("pytest_")
    }
    on_page = set(re.findall(r"\bpytest_\w+", page))
    assert hooks - on_page == NOT_ON_PAGE


def test_order_of_run(pytester: Pytester, page: str) -> None:
    expected = documented_order(page)
    pytester.makeconftest("def pytest_addoption(): pass")
    pytester.makepyfile("def test(): pass")
    recorder = HookCalls(expected)
    pytester.inline_run(plugins=[recorder]).assertoutcome(passed=1)

    # Hooks which are called for each plugin, file or function count once.
    assert [hook for hook, _ in itertools.groupby(recorder.calls)] == expected


@pytest.mark.parametrize(
    "test, reports, interact",
    [
        ("def test(): assert 0", ["setup passed", "call failed", "teardown passed"], 1),
        ("def test(bad_setup): pass", ["setup failed", "teardown passed"], 1),
        (
            "def test(bad_teardown): pass",
            ["setup passed", "call passed", "teardown failed"],
            1,
        ),
        (
            "@pytest.mark.skip\ndef test(): pass",
            ["setup skipped", "teardown passed"],
            0,
        ),
        (
            "def test(): pytest.skip()",
            ["setup passed", "call skipped", "teardown passed"],
            0,
        ),
        (
            "@pytest.mark.xfail\ndef test(): assert 0",
            ["setup passed", "call skipped wasxfail", "teardown passed"],
            0,
        ),
    ],
    ids=["fail", "bad-setup", "bad-teardown", "skip-mark", "skip-call", "xfail"],
)
def test_other_outcomes(
    pytester: Pytester, test: str, reports: list[str], interact: int
) -> None:
    pytester.makeconftest(
        """
        import pytest

        @pytest.fixture
        def bad_setup(): raise ValueError

        @pytest.fixture
        def bad_teardown():
            yield
            raise ValueError
        """
    )
    pytester.makepyfile(f"import pytest\n{test}")
    rec = pytester.inline_run()
    assert [
        f"{call.report.when} {call.report.outcome}"
        + (" wasxfail" if hasattr(call.report, "wasxfail") else "")
        for call in rec.getcalls("pytest_runtest_logreport")
    ] == reports
    assert len(rec.getcalls("pytest_exception_interact")) == interact


LOG_CONFTEST = """
import pytest

def pytest_configure(): print("LOG", {name!r}, "configure")
def pytest_addoption(): print("LOG", {name!r}, "addoption")
def pytest_load_initial_conftests(): print("LOG", {name!r}, "load_initial_conftests")
def pytest_cmdline_parse(): print("LOG", {name!r}, "cmdline_parse")
def pytest_cmdline_main(): print("LOG", {name!r}, "cmdline_main")
def pytest_sessionstart(): print("LOG", {name!r}, "sessionstart")
def pytest_report_header(): print("LOG", {name!r}, "report_header")
def pytest_collection(): print("LOG", {name!r}, "collection")
def pytest_collection_modifyitems(items): print("LOG", {name!r}, "modifyitems", len(items))
def pytest_runtest_setup(): print("LOG", {name!r}, "setup")
def pytest_runtest_teardown(): print("LOG", {name!r}, "teardown")
def pytest_sessionfinish(): print("LOG", {name!r}, "sessionfinish")

@pytest.fixture
def {name}_fixture():
    print("LOG", {name!r}, "fixture created")
    yield
    print("LOG", {name!r}, "fixture torn down")
"""


def logged(pytester: Pytester, *args: str) -> list[str]:
    result = pytester.runpytest("-s", *args)
    return re.findall(r"LOG (.*)", result.stdout.str())


def test_conftest_location_and_order(pytester: Pytester) -> None:
    pytester.makeconftest(LOG_CONFTEST.format(name="root"))
    sub = pytester.mkdir("sub")
    sub.joinpath("conftest.py").write_text(
        LOG_CONFTEST.format(name="sub"), encoding="utf-8"
    )
    sub.joinpath("test_sub.py").write_text(
        "def test_sub(sub_fixture): pass", encoding="utf-8"
    )
    pytester.makepyfile(test_root="def test_root(): pass")

    assert logged(pytester) == [
        "root addoption",
        "root cmdline_main",
        "root configure",
        "root sessionstart",
        "root report_header",
        "root collection",
        # Registered during collection.
        "sub addoption",
        "sub configure",
        "sub modifyitems 2",
        "root modifyitems 2",
        # The test in the subdirectory.
        "sub setup",
        "root setup",
        "sub fixture created",
        "sub teardown",
        "root teardown",
        "sub fixture torn down",
        # The test in the root directory.
        "root setup",
        "root teardown",
        "sub sessionfinish",
        "root sessionfinish",
    ]

    # The same conftest file is initial if its directory is given.
    assert "sub sessionstart" in logged(pytester, "sub")


END_CONFTEST = """
import pytest

def pytest_configure(config):
    print("LOG configure")
    {configure}
def pytest_sessionstart():
    print("LOG sessionstart")
    {sessionstart}
def pytest_runtestloop(): print("LOG runtestloop")
def pytest_runtest_logreport(report): print("LOG logreport", report.when)
def pytest_runtest_logfinish(): print("LOG logfinish")
def pytest_keyboard_interrupt(): print("LOG keyboard_interrupt")
def pytest_sessionfinish(): print("LOG sessionfinish")
def pytest_terminal_summary(): print("LOG terminal_summary")
def pytest_unconfigure(): print("LOG unconfigure")

@pytest.fixture(scope="session")
def session_fixture():
    yield
    print("LOG fixture torn down")
"""

INTERRUPTED_TEST = [
    "configure",
    "sessionstart",
    "runtestloop",
    "logreport setup",
    "logfinish",
    "keyboard_interrupt",
    "sessionfinish",
    "fixture torn down",
    "terminal_summary",
    "unconfigure",
]


@pytest.mark.parametrize(
    "configure, sessionstart, module, args, expected",
    [
        pytest.param("", "", "", ["--help"], ["configure", "unconfigure"], id="help"),
        pytest.param(
            "raise pytest.UsageError",
            "",
            "",
            [],
            ["configure", "unconfigure"],
            id="usage-error",
        ),
        pytest.param(
            "",
            "pytest.exit('stop')",
            "",
            [],
            ["configure", "sessionstart", "keyboard_interrupt", "unconfigure"],
            id="exit-in-sessionstart",
        ),
        pytest.param(
            "",
            "",
            "raise ValueError",
            [],
            [
                "configure",
                "sessionstart",
                "runtestloop",
                "keyboard_interrupt",
                "sessionfinish",
                "terminal_summary",
                "unconfigure",
            ],
            id="collection-error",
        ),
        pytest.param(
            "",
            "",
            "def test(): pass",
            ["--collect-only"],
            [
                "configure",
                "sessionstart",
                "runtestloop",
                "sessionfinish",
                "terminal_summary",
                "unconfigure",
            ],
            id="collect-only",
        ),
        pytest.param(
            "",
            "",
            "def test(session_fixture): raise KeyboardInterrupt",
            [],
            INTERRUPTED_TEST,
            id="ctrl-c",
        ),
        pytest.param(
            "",
            "",
            "import pytest\ndef test(session_fixture): pytest.exit('stop')",
            [],
            INTERRUPTED_TEST,
            id="exit-in-test",
        ),
    ],
)
def test_run_ends_early(
    pytester: Pytester,
    configure: str,
    sessionstart: str,
    module: str,
    args: list[str],
    expected: list[str],
) -> None:
    pytester.makeconftest(
        END_CONFTEST.format(configure=configure, sessionstart=sessionstart)
    )
    pytester.makepyfile(module)
    # Not in-process: an in-process run propagates KeyboardInterrupt.
    result = pytester.runpytest_subprocess("-s", *args)
    assert re.findall(r"LOG (.*)", result.stdout.str()) == expected


@pytest.mark.parametrize(
    "hook, ret",
    [
        ("pytest_collect_file", ExitCode.INTERRUPTED),
        ("pytest_fixture_setup", ExitCode.TESTS_FAILED),
        ("pytest_collection_finish", ExitCode.INTERNAL_ERROR),
    ],
)
def test_exception_in_hook(pytester: Pytester, hook: str, ret: ExitCode) -> None:
    """See "hook function validation and execution" in writing_hook_functions.rst."""
    pytester.makeconftest(f"def {hook}(): raise ValueError")
    pytester.makepyfile("def test(tmp_path): pass")
    assert pytester.runpytest().ret == ret


def test_debug_log_starts_after_parsing(pytester: Pytester) -> None:
    pytester.makeconftest("def pytest_addoption(): pass")
    pytester.runpytest("--debug")
    log = pytester.path.joinpath("pytestdebug.log").read_text(encoding="utf-8")
    assert "pytest_configure" in log
    assert "pytest_addoption" not in log
    assert "pytest_load_initial_conftests" not in log

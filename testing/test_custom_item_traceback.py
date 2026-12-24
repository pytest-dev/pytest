from __future__ import annotations

from pathlib import Path

from _pytest.pytester import Pytester
import pytest


@pytest.fixture
def custom_item_file(pytester: Pytester) -> Path:
    pytester.makepyfile(
        support="""
        def fail_in_user_code():
            raise ValueError("custom item failure")

        def hidden_helper():
            __tracebackhide__ = True
            fail_in_user_code()

        def user_helper():
            hidden_helper()
        """
    )
    pytester.makeconftest(
        """
        import pytest
        from support import user_helper

        def pytest_collect_file(parent, file_path):
            if file_path.suffix == ".demo":
                return DemoFile.from_parent(parent, path=file_path)

        class DemoFile(pytest.File):
            def collect(self):
                yield DemoItem.from_parent(self, name="custom_failure")

        class DemoItem(pytest.Item):
            def runtest(self):
                user_helper()
        """
    )
    return pytester.makefile(".demo", test_custom="custom test input")


@pytest.mark.parametrize("tbstyle", ["auto", "long", "short"])
def test_custom_item_traceback_filters_framework(
    pytester: Pytester, custom_item_file: Path, tbstyle: str
) -> None:
    """Regression for #15297: retain user frames without framework noise."""
    result = pytester.runpytest(str(custom_item_file), f"--tb={tbstyle}")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*user_helper()*", "*hidden_helper()*", "*ValueError: custom item failure*"]
    )
    output = result.stdout.str().replace("\\", "/")
    assert "support.py" in output
    assert "_pytest/runner.py" not in output
    assert "/pluggy/" not in output


@pytest.mark.parametrize(
    "item_methods",
    [
        pytest.param(
            """
    def runtest(self):
        __tracebackhide__ = True
        raise ValueError("custom item failure")
""",
            id="all-frames-hidden",
        ),
        pytest.param(
            """
    def runtest(self):
        raise ValueError("custom item failure")

    def _traceback_filter(self, excinfo):
        return excinfo.traceback
""",
            id="subclass-override",
        ),
    ],
)
def test_custom_item_retains_diagnostic_traceback(
    pytester: Pytester, item_methods: str
) -> None:
    pytester.makeconftest(
        """
import pytest

def pytest_collection_modifyitems(items):
    original = items[0]
    items[:] = [CustomItem.from_parent(original.parent, name="custom_failure")]

class CustomItem(pytest.Item):
"""
        + item_methods
    )
    test_file = pytester.makepyfile("def test_placeholder(): pass")

    result = pytester.runpytest(str(test_file), "--tb=long")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*ValueError: custom item failure*"])
    output = result.stdout.str().replace("\\", "/")
    assert "conftest.py" in output
    assert "_pytest/runner.py" in output


def test_custom_item_traceback_respects_tracebackhide(
    pytester: Pytester, custom_item_file: Path
) -> None:
    result = pytester.runpytest(str(custom_item_file), "--tb=long")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*def user_helper():*",
            "*def fail_in_user_code():*",
            "*ValueError: custom item failure*",
        ]
    )
    result.stdout.no_fnmatch_line("*def hidden_helper():*")


def test_custom_item_full_trace_preserves_framework_and_hidden_frames(
    pytester: Pytester, custom_item_file: Path
) -> None:
    result = pytester.runpytest(str(custom_item_file), "--full-trace")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        ["*def hidden_helper():*", "*ValueError: custom item failure*"]
    )
    output = result.stdout.str().replace("\\", "/")
    assert "_pytest/runner.py" in output
    assert "/pluggy/" in output


def test_python_function_traceback_filters_framework(
    pytester: Pytester, custom_item_file: Path
) -> None:
    test_file = pytester.makepyfile(
        test_python="""
        from support import user_helper

        def test_failure():
            user_helper()
        """
    )
    result = pytester.runpytest(str(test_file), "--tb=long")

    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(
        [
            "*def user_helper():*",
            "*def fail_in_user_code():*",
            "*ValueError: custom item failure*",
        ]
    )
    result.stdout.no_fnmatch_line("*def hidden_helper():*")
    output = result.stdout.str().replace("\\", "/")
    assert "_pytest/runner.py" not in output
    assert "/pluggy/" not in output

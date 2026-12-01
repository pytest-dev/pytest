from __future__ import annotations

from pytest import Pytester


def test_subtest_parent_finalized_before_reporting(pytester: Pytester) -> None:
    pytester.makeconftest("""
        import pytest
        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_logreport(report):
            if type(report).__name__ == 'TestReport' and report.when == 'call':
                print("PARENT", report.outcome)
    """)
    pytester.makepyfile("""
        def test_parent(subtests):
            with subtests.test():
                assert False
            with subtests.test():
                assert True
    """)
    result = pytester.runpytest("-s")
    result.stdout.fnmatch_lines(["*PARENT failed*"])

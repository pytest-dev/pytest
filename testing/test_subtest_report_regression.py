from __future__ import annotations

from _pytest.subtests import SubtestReport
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


def test_subtest_failure_count_cleared_between_runs(pytester: Pytester) -> None:
    pytester.makeconftest("""
        def pytest_runtestloop(session):
            [item] = session.items
            for _ in range(2):
                item.ihook.pytest_runtest_protocol(item=item, nextitem=None)
            return True
    """)
    reprec = pytester.inline_runsource("""
        from itertools import count

        runs = count()

        def test_parent(subtests):
            with subtests.test():
                assert next(runs) > 0
    """)
    outcomes = [
        report.outcome
        for report in reprec.getreports("pytest_runtest_logreport")
        if report.when == "call" and not isinstance(report, SubtestReport)
    ]
    assert outcomes == ["failed", "passed"]

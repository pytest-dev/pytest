from __future__ import annotations

from _pytest.assertion.compare_text import _compare_eq_text
from _pytest.assertion.highlight import dummy_highlighter


def test_text_diff_markers_align_after_wide_characters() -> None:
    lines = list(
        _compare_eq_text("订单号=1002", "订单号=1001", dummy_highlighter, 0, "ndiff")
    )
    assert lines == [
        "- 订单号=1001",
        "? " + " " * 10 + "^",
        "+ 订单号=1002",
        "? " + " " * 10 + "^",
    ]


def test_text_diff_markers_align_for_wide_changed_character() -> None:
    lines = list(
        _compare_eq_text("订单号一", "订单号二", dummy_highlighter, 0, "ndiff")
    )
    assert lines == [
        "- 订单号二",
        "? " + " " * 6 + "^ ",
        "+ 订单号一",
        "? " + " " * 6 + "^ ",
    ]


def test_text_diff_markers_keep_control_characters() -> None:
    lines = list(
        _compare_eq_text("x\ty\nfoo", "x\tz\nfoo", dummy_highlighter, 0, "ndiff")
    )
    assert lines == [
        "- x\tz",
        "?  \t^",
        "+ x\ty",
        "?  \t^",
        "  foo",
    ]

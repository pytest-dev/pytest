from __future__ import annotations

import pytest


@pytest.mark.parametrize("reverse", [False, True])
def test_signed_zero_parameters(pytester: pytest.Pytester, reverse: bool) -> None:
    pytester.makepyfile(
        f"""
        import math
        import pytest

        cases = [(0.0, 1), (-0.0, -1)]
        if {reverse}:
            cases.reverse()

        @pytest.fixture(scope="module")
        def derived_sign(value):
            return math.copysign(1, value)

        @pytest.mark.parametrize("value, sign", cases, scope="module")
        def test_sign(value, sign, derived_sign):
            assert math.copysign(1, value) == sign
            assert derived_sign == sign
        """
    )
    pytester.runpytest("-q").assert_outcomes(passed=2)

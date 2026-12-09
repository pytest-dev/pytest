from __future__ import annotations

from dataclasses import dataclass


@dataclass
class WithoutDefault:
    value: int


@dataclass
class OtherWithoutDefault:
    value: int


@dataclass
class WithDefault:
    value: int = 1


@dataclass
class OtherWithDefault:
    value: int = 1


def test_comparing_classes_without_default() -> None:
    assert WithoutDefault == OtherWithoutDefault  # type: ignore[comparison-overlap]


def test_comparing_classes_with_default() -> None:
    assert WithDefault == OtherWithDefault  # type: ignore[comparison-overlap]

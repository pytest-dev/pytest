from __future__ import annotations

import sys
from types import FrameType
from typing import Any
from typing import cast
from typing import TypeVar
import warnings


_T = TypeVar("_T", bound=type[Any])


def runtime_final(cls: _T) -> _T:
    """Emit a deprecation warning when *cls* is subclassed.

    :func:`typing.final` is only checked by static type checkers.
    """
    original_init_subclass = cls.__dict__.get("__init_subclass__")

    def __init_subclass__(subcls: type[Any], **kwargs: Any) -> None:
        # Avoid a circular import; warning_types imports this module.
        from _pytest.warning_types import PytestRemovedIn10Warning

        # Skip frames from abc so the warning points to the user's class definition.
        stacklevel = 2
        frame: FrameType | None = sys._getframe(1)
        while frame is not None and frame.f_globals.get("__name__") == "abc":
            stacklevel += 1
            frame = frame.f_back

        warnings.warn(
            f"Subclassing {cls.__name__} is deprecated.\n"
            "Use composition instead of inheritance.\n"
            "See https://docs.pytest.org/en/stable/deprecations.html"
            "#subclassing-final-classes",
            PytestRemovedIn10Warning,
            stacklevel=stacklevel,
        )
        if original_init_subclass is None:
            super(cast("type[Any]", cls), subcls).__init_subclass__(**kwargs)
        else:
            # Bind the original hook to the new subclass so zero-argument super()
            # continues after cls in its MRO.
            original_init_subclass.__get__(None, subcls)(**kwargs)

    # __init_subclass__ is implicitly a classmethod in the class body, but not
    # when assigned later.
    setattr(cls, "__init_subclass__", classmethod(__init_subclass__))
    return cls

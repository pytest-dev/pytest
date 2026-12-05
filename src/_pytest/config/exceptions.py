from __future__ import annotations

from typing import final

from _pytest._final import runtime_final


@final
@runtime_final
class UsageError(Exception):
    """Error in pytest usage or invocation."""

    __module__ = "pytest"


class PrintHelp(Exception):
    """Raised when pytest should print its help to skip the rest of the
    argument parsing and validation."""

"""One error for everything that stops an invocation before it starts."""
from __future__ import annotations


class SetupError(Exception):
    """Nothing was run; the message says what to fix."""

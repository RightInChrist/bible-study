"""Structured importer errors."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ImportError_:
    """Structured importer error value.

    Named ``ImportError_`` (trailing underscore) to avoid clashing with the
    Python builtin ``ImportError``.
    """

    code: str
    message: str
    details: dict[str, object] | None = None


class FixtureImportError(Exception):
    """Raised when the importer aborts (hash mismatch, missing file, …)."""

    def __init__(
        self, code: str, message: str, details: dict[str, object] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

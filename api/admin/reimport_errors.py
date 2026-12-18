"""Domain errors for the safe-reimport service (plan §4D-iv/v)."""
from __future__ import annotations

from pathlib import Path

from api.admin.schemas import OrphanSummary
from api.errors import DomainError


def _with_backup_path(
    details: dict[str, object] | None, backup_path: Path | str | None
) -> dict[str, object]:
    merged = dict(details or {})
    merged["backup_path"] = (
        str(backup_path) if backup_path is not None else None
    )
    return merged


class RunsActiveError(DomainError):
    status_code = 409
    code = "runs_active"

    def __init__(self, run_ids: list[str]) -> None:
        super().__init__(
            "Generation runs are pending or running; finish or cancel them "
            "before reimporting.",
            details={"run_ids": run_ids},
        )
        self.run_ids = run_ids


class BackupFailedError(DomainError):
    status_code = 503
    code = "backup_failed"

    def __init__(self, message: str, *, backup_path: Path | str | None = None) -> None:
        super().__init__(
            "Pre-reimport backup failed; reimport aborted and nothing was changed. "
            f"{message}",
            details=_with_backup_path(None, backup_path),
        )


class FixtureHashMismatchError(DomainError):
    status_code = 400
    code = "fixture_hash_mismatch"

    def __init__(self, errors: list[str]) -> None:
        super().__init__(
            "One or more fixture files do not match their pinned SHA-256.",
            details={"errors": errors},
        )


class OrphansDetectedError(DomainError):
    status_code = 409
    code = "orphans_detected"

    def __init__(self, summary: OrphanSummary) -> None:
        super().__init__(
            f"{summary.total} orphan(s) reference sentences that the new "
            "fixture set would remove or change. Resolve dispositions and "
            "retry with force=true and the orphan fingerprint.",
            details={"orphan_summary": summary.model_dump()},
        )
        self.summary = summary


class OrphansChangedError(DomainError):
    status_code = 409
    code = "orphans_changed"

    def __init__(self, summary: OrphanSummary) -> None:
        super().__init__(
            "The orphan set changed since the preview; review the fresh "
            "orphan summary and retry.",
            details={"orphan_summary": summary.model_dump()},
        )
        self.summary = summary


class DispositionsIncompleteError(DomainError):
    status_code = 422
    code = "dispositions_incomplete"

    def __init__(
        self,
        *,
        missing_sentence_ids: list[str],
        missing_range_keys: list[str],
    ) -> None:
        super().__init__(
            "force=true requires a disposition for every orphan sentence "
            "and range.",
            details={
                "missing_sentence_ids": missing_sentence_ids,
                "missing_range_keys": missing_range_keys,
            },
        )


class InvalidDispositionError(DomainError):
    status_code = 422
    code = "invalid_disposition"

    def __init__(self, message: str, details: dict[str, object] | None = None) -> None:
        super().__init__(message, details=details)


class RangeReattachConflictError(DomainError):
    status_code = 409
    code = "reattach_conflict"

    def __init__(self, message: str, details: dict[str, object] | None = None) -> None:
        super().__init__(message, details=details)


class RemapConflictError(DomainError):
    status_code = 409
    code = "remap_conflict"

    def __init__(self, conflicts: list[dict[str, object]]) -> None:
        super().__init__(
            "Remap dispositions would collide on the post-remap state; "
            "delete one side and retry.",
            details={"conflicts": conflicts, "pairs": conflicts},
        )
        self.conflicts = conflicts


class OverlayRangeEmptiedError(DomainError):
    status_code = 409
    code = "overlay_range_emptied"

    def __init__(self, emptied_ranges: list[dict[str, object]]) -> None:
        super().__init__(
            "A red-letter overlay or source range would be emptied by this "
            "reimport; refusing to write.",
            details={"emptied_ranges": emptied_ranges},
        )


class ForeignKeyViolationError(DomainError):
    status_code = 409
    code = "orphans_detected"

    def __init__(
        self,
        summary: OrphanSummary,
        violations: list[list[object]],
    ) -> None:
        super().__init__(
            "PRAGMA foreign_key_check found rows that still reference removed "
            "or changed sentences; reimport rolled back.",
            details={
                "orphan_summary": summary.model_dump(),
                "foreign_key_violations": violations,
            },
        )


class ReadingIntegrityError(DomainError):
    status_code = 409
    code = "reading_integrity"

    def __init__(self, reading_id: str, reason: str) -> None:
        super().__init__(
            f"Reading {reading_id} failed the pre-commit check: {reason}",
            details={"reading_id": reading_id, "reason": reason},
        )
        self.reading_id = reading_id


class ReimportFailedError(DomainError):
    status_code = 500
    code = "reimport_failed"

    def __init__(
        self, message: str, *, backup_path: Path | str | None = None
    ) -> None:
        super().__init__(
            message,
            details=_with_backup_path({"error": message}, backup_path),
        )


def attach_backup_path(exc: DomainError, backup_path: Path | str | None) -> DomainError:
    details = dict(exc.details or {})
    if "backup_path" not in details:
        details["backup_path"] = (
            str(backup_path) if backup_path is not None else None
        )
        exc.details = details
    return exc


__all__ = [
    "BackupFailedError",
    "DispositionsIncompleteError",
    "FixtureHashMismatchError",
    "ForeignKeyViolationError",
    "InvalidDispositionError",
    "OrphansChangedError",
    "OrphansDetectedError",
    "OverlayRangeEmptiedError",
    "RangeReattachConflictError",
    "ReadingIntegrityError",
    "RemapConflictError",
    "ReimportFailedError",
    "RunsActiveError",
    "attach_backup_path",
]

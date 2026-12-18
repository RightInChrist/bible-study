"""``make import`` entry point.

Calls the same service function as ``POST /api/v1/admin/reimport`` with
``force=false``. On orphans it prints the summary, writes nothing and exits
2; there is no CLI disposition path and no bypass flag.
"""
from __future__ import annotations

import asyncio
import sys
from collections import Counter
from pathlib import Path

from api.admin.reimport import run_reimport
from api.admin.reimport_errors import OrphansDetectedError
from api.admin.schemas import OrphanSummary
from api.db.connection import open_connection
from api.errors import DomainError
from api.importer.errors import FixtureImportError
from api.importer.runner import has_loaded_readings
from api.logging import get_logger
from api.settings import get_settings


_logger = get_logger("bible_study.importer.cli")


def _print_orphan_summary(summary: OrphanSummary) -> None:
    reasons: Counter[str] = Counter()
    for orphan in summary.orphan_sentences:
        reasons[str(orphan.reason)] += 1
    for orphan in summary.orphan_ranges:
        reasons[str(orphan.reason)] += 1
    print(f"Orphans detected: {summary.total}")
    for reason, count in sorted(reasons.items()):
        print(f"  {reason}: {count}")
    shown = 0
    for orphan in summary.orphan_sentences:
        if shown >= 20:
            break
        target = orphan.suggested_target or (
            orphan.alternatives[0] if orphan.alternatives else "-"
        )
        print(
            f"  sentence {orphan.sentence_id_old} ({orphan.reason}) "
            f"-> {target}"
        )
        shown += 1
    for orphan in summary.orphan_ranges:
        if shown >= 20:
            break
        print(
            f"  range {orphan.range_key} ({orphan.reason}) "
            f"head_rejected={orphan.head_rejected}"
        )
        shown += 1
    print("resolve at /admin/orphans")


def _readings_loaded(db_path: Path) -> bool:
    if not db_path.is_file():
        return False
    conn = open_connection(db_path)
    try:
        return has_loaded_readings(conn)
    finally:
        conn.close()


def main() -> int:
    settings = get_settings()
    if _readings_loaded(settings.database_path_absolute):
        print(
            "readings_loaded: readings are loaded; use re-import instead of "
            "the plain importer",
            file=sys.stderr,
        )
        return 1
    try:
        result = asyncio.run(
            run_reimport(
                project_root=settings.project_root,
                db_path=settings.database_path_absolute,
                force=False,
            )
        )
    except OrphansDetectedError as exc:
        _print_orphan_summary(exc.summary)
        return 2
    except DomainError as exc:
        _logger.error(
            "import.cli.failed",
            extra={
                "error_code": exc.code,
                "error_message": exc.message,
                "details": exc.details,
            },
        )
        return 1
    except FixtureImportError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 1

    _logger.info(
        "import.cli.completed",
        extra={
            "fixture_version": result.fixture_version,
            "files_imported": result.files_imported,
            "sentences_built": result.sentences_built,
            "words_built": result.words_built,
            "red_letter_source_ranges": result.red_letter_source_ranges,
            "elapsed_ms": result.elapsed_ms,
        },
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

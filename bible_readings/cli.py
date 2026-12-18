"""Command-line entry point for ``python -m bible_readings``."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from api.db.import_lock import ImportInProgressError
from bible_readings.check import check_against_base
from bible_readings.db import ReadingsDbError, UnsupportedUrlError
from bible_readings.export import ExportError, export_legacy
from bible_readings.loader import load_from_url
from bible_readings.validate import validate


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bible_readings",
        description="Check and export reading files.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_parser = subparsers.add_parser(
        "check", help="validate a readings root and optionally a git base"
    )
    check_parser.add_argument(
        "--from", dest="root", required=True, help="readings root directory"
    )
    check_parser.add_argument(
        "--base",
        default=None,
        help="git ref to compare the working tree with",
    )

    export_parser = subparsers.add_parser(
        "export-legacy", help="export claude_candidates rows into readings"
    )
    export_parser.add_argument(
        "--db", required=True, help="path to the SQLite database"
    )
    export_parser.add_argument(
        "--from", dest="root", required=True, help="readings root directory"
    )

    load_parser = subparsers.add_parser(
        "load", help="load readings files into a database"
    )
    load_parser.add_argument(
        "--from", dest="root", required=True, help="readings root directory"
    )
    load_parser.add_argument(
        "--to", dest="target", required=True, help="database URL"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "check":
        problems = validate(Path(args.root))
        if args.base is not None:
            problems.extend(check_against_base(Path(args.root), args.base))
        for problem in problems:
            print(str(problem))
        return 1 if problems else 0

    if args.command == "export-legacy":
        try:
            result = export_legacy(Path(args.db), Path(args.root))
        except ExportError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(
            f"exported {result.exported} reading(s), "
            f"skipped {result.skipped} existing"
        )
        return 0

    if args.command == "load":
        try:
            summary = load_from_url(Path(args.root), args.target)
        except (UnsupportedUrlError, ReadingsDbError, ImportInProgressError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        for problem in summary.general_problems:
            print(f"problem: {problem}")
        for skipped in summary.skipped_readings:
            print(f"skipped reading {skipped.reading_id}: {skipped.message}")
        for reading_id in summary.missing_from_files:
            print(f"reading missing from files: {reading_id}")
        print(f"added: {summary.added}")
        print(f"already present: {summary.already_present}")
        print(f"retried and matched: {summary.retried_matched}")
        print(f"unmatched: {summary.unmatched}")
        print(f"skipped: {summary.skipped}")
        print(f"missing from files: {len(summary.missing_from_files)}")
        return 0

    parser.error(f"unknown command: {args.command}")
    return 2

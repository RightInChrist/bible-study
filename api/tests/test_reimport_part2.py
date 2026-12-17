"""Slice D part 2: dispositions, one transaction, and reimport tests (plan §4D, §6D)."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import api.admin.reimport as reimport_module
import api.importer.runner as importer_runner
from api.admin.orphans import compute_orphan_set
from api.admin.reimport_errors import OrphansDetectedError
from api.admin.remap import apply_remap
from api.admin.transaction import run_reimport_transaction
from api.db.connection import open_connection
from api.db.import_lock import acquire_import_lock, import_lock_path
from api.red_letter.effective import effective_red_letter_set
from api.settings import get_commit_hash
from api.tests.reimport_support import (
    backup_files,
    fetch_all,
    full_db_dump,
    range_id,
    red_letter_fixture_payload,
    remove_sblgnt_verse_line,
    replace_in_sblgnt_line,
    rewrite_red_letter_fixture,
    seed_candidate,
    seed_chapter_bundle_snapshot,
    seed_chapter_summary,
    seed_completed_run_item,
    seed_hidden_combo,
    seed_overlay,
    seed_ranking,
    seed_ranking_entry,
    seed_sentence_text_change,
    seed_source_range,
    seed_tie_break,
    sentence_id_for_verse,
    word_count,
)
from api.tests.support import mutate_verse_terminator


_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def admin_client() -> Iterator[TestClient]:
    get_commit_hash.cache_clear()
    from api.main import create_app

    app = create_app()
    test_client = TestClient(app, base_url="http://127.0.0.1:8000")
    yield test_client
    test_client.close()


def _post(
    client: TestClient, headers: dict[str, str], body: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    response = client.post(
        "/api/v1/admin/reimport", json=body, headers=headers
    )
    return response.status_code, response.json()


def _detect(
    client: TestClient, headers: dict[str, str]
) -> dict[str, Any]:
    status, body = _post(client, headers, {"force": False})
    assert status == 409, body
    assert body["code"] == "orphans_detected"
    return body["details"]["orphan_summary"]


def _apply(
    client: TestClient,
    headers: dict[str, str],
    summary: dict[str, Any],
    *,
    sentence_dispositions: dict[str, dict[str, Any]] | None = None,
    range_dispositions: dict[str, dict[str, Any]] | None = None,
) -> tuple[int, dict[str, Any]]:
    return _post(
        client,
        headers,
        {
            "force": True,
            "orphan_fingerprint": summary["fingerprint"],
            "sentence_dispositions": sentence_dispositions or {},
            "range_dispositions": range_dispositions or {},
        },
    )


def _remap_suggested(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for orphan in summary["orphan_sentences"]:
        target = orphan["suggested_target"]
        assert target is not None, orphan
        out[orphan["sentence_id_old"]] = {"action": "remap", "to": target}
    return out


def _effective_count(db_path: Path) -> int:
    conn = open_connection(db_path)
    try:
        return len(effective_red_letter_set(conn))
    finally:
        conn.close()


def _text_for(db_path: Path, sentence_id: str) -> str:
    rows = fetch_all(
        db_path, "SELECT text_sblgnt FROM sentences WHERE sentence_id = ?", (sentence_id,)
    )
    assert rows
    return str(rows[0][0])


def test_remap_adjacent_shifted_rankings_no_unique_error(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    for sentence_id in ("mat-13-2", "mat-13-3", "mat-13-4"):
        seed_ranking(p12_imported_db, sentence_id)

    summary = _detect(admin_client, writable_headers)
    dispositions = _remap_suggested(summary)
    assert dispositions["mat-13-2"]["to"] == "mat-13-1"
    assert dispositions["mat-13-3"]["to"] == "mat-13-2"
    assert dispositions["mat-13-4"]["to"] == "mat-13-3"

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 200, body
    assert body["remapped"] == 3
    assert body["deleted"] == 0
    rows = fetch_all(
        p12_imported_db, "SELECT sentence_id FROM rankings ORDER BY sentence_id"
    )
    assert [row[0] for row in rows] == ["mat-13-1", "mat-13-2", "mat-13-3"]


def test_delete_child_first_removes_completed_run_item_and_dependents(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=500)
    seed_ranking(p12_imported_db, "mat-13-2")
    seed_ranking_entry(
        p12_imported_db,
        sentence_id="mat-13-2",
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=500,
    )
    seed_tie_break(
        p12_imported_db,
        sentence_id="mat-13-2",
        resolved_at="2026-05-06T00:00:00Z",
        winner_kind="claude",
        winner_claude_candidate_id=500,
    )
    seed_hidden_combo(p12_imported_db, sentence_id="mat-13-2")
    seed_completed_run_item(
        p12_imported_db, run_id="run-delete", sentence_id="mat-13-2", candidate_id=500
    )

    summary = _detect(admin_client, writable_headers)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={"mat-13-2": {"action": "delete"}},
    )
    assert status == 200, body
    assert body["deleted"] == 1
    assert body["remapped"] == 0

    assert fetch_all(
        p12_imported_db, "SELECT * FROM claude_candidates WHERE candidate_id = 500"
    ) == []
    assert fetch_all(
        p12_imported_db, "SELECT * FROM rankings WHERE sentence_id = 'mat-13-2'"
    ) == []
    assert fetch_all(
        p12_imported_db,
        "SELECT * FROM ranking_entries WHERE sentence_id = 'mat-13-2'",
    ) == []
    assert fetch_all(p12_imported_db, "SELECT * FROM tie_break_decisions") == []
    assert fetch_all(p12_imported_db, "SELECT * FROM hidden_combos") == []
    assert fetch_all(p12_imported_db, "SELECT * FROM generation_run_items") == []
    assert fetch_all(
        p12_imported_db, "SELECT snapshot_hash FROM source_snapshots WHERE snapshot_hash = 'snap-500'"
    ) == []
    # The run itself survives; only its item is gone.
    assert fetch_all(
        p12_imported_db,
        "SELECT status FROM generation_runs WHERE run_id = 'run-delete'",
    ) == [("completed",)]


def test_chapter_bundle_snapshot_on_chapter_first_and_summary_survive(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_chapter_bundle_snapshot(
        p12_imported_db, sentence_id="mat-13-1", snapshot_hash="cb-13"
    )
    summary_id = seed_chapter_summary(p12_imported_db, snapshot_hash="cb-13")

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert fetch_all(
        p12_imported_db,
        "SELECT sentence_id FROM source_snapshots WHERE snapshot_hash = 'cb-13'",
    ) == [("mat-13-1",)]
    assert fetch_all(
        p12_imported_db,
        "SELECT summary_id FROM chapter_summaries WHERE summary_id = ?",
        (summary_id,),
    ) == [(summary_id,)]


def test_chained_overlay_remaps_and_range_one_chain_untouched(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    old_13_79 = word_count(p12_imported_db, "mat-13-79")
    seed_overlay(
        p12_imported_db,
        overlay_id=7,
        parent_overlay_id=None,
        source_range_id=None,
        operation="create",
        bounds=("mat-13-3", 1, "mat-13-79", old_13_79),
        rejected=False,
        version=1,
    )
    sermon_id = range_id(p12_imported_db, "sermon-on-the-mount")
    old_7_36 = word_count(p12_imported_db, "mat-7-36")
    seed_overlay(
        p12_imported_db,
        overlay_id=3,
        parent_overlay_id=None,
        source_range_id=sermon_id,
        operation="reject",
        bounds=None,
        rejected=True,
        version=1,
    )
    seed_overlay(
        p12_imported_db,
        overlay_id=5,
        parent_overlay_id=3,
        source_range_id=sermon_id,
        operation="create",
        bounds=("mat-5-3", 1, "mat-7-36", old_7_36),
        rejected=False,
        version=2,
    )
    before_effective = _effective_count(p12_imported_db)

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["red_letter_effective_before"] == before_effective
    assert body["red_letter_effective_after"] == before_effective

    rows = fetch_all(
        p12_imported_db,
        """
        SELECT start_sentence_id, start_word_offset, end_sentence_id,
               end_word_offset
        FROM red_letter_overlays WHERE overlay_id = 7
        """,
    )
    assert rows == [
        (
            "mat-13-2",
            1,
            "mat-13-78",
            word_count(p12_imported_db, "mat-13-78"),
        )
    ]
    # Range 1's chain (3 -> 5) is untouched.
    chain = fetch_all(
        p12_imported_db,
        """
        SELECT overlay_id, parent_overlay_id, source_range_id, operation,
               start_sentence_id, start_word_offset, end_sentence_id,
               end_word_offset, rejected
        FROM red_letter_overlays WHERE overlay_id IN (3, 5)
        ORDER BY overlay_id
        """,
    )
    assert chain == [
        (3, None, sermon_id, "reject", None, None, None, None, 1),
        (5, 3, sermon_id, "create", "mat-5-3", 1, "mat-7-36", old_7_36, 0),
    ]


def test_remap_conflict_both_to_same_target_writes_nothing(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_ranking(p12_imported_db, "mat-13-1")
    seed_ranking(p12_imported_db, "mat-13-2")
    summary = _detect(admin_client, writable_headers)
    before = full_db_dump(p12_imported_db)

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-1": {"action": "remap", "to": "mat-13-1"},
            "mat-13-2": {"action": "remap", "to": "mat-13-1"},
        },
    )
    assert status == 409, body
    assert body["code"] == "remap_conflict"
    assert full_db_dump(p12_imported_db) == before
    assert backup_files(p12_imported_db) == []


def test_remap_conflict_target_keeps_own_ranking_writes_nothing(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_ranking(p12_imported_db, "mat-13-2")
    seed_ranking(p12_imported_db, "mat-7-2")
    summary = _detect(admin_client, writable_headers)
    assert [o["sentence_id_old"] for o in summary["orphan_sentences"]] == [
        "mat-13-2"
    ]
    before = full_db_dump(p12_imported_db)

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-2": {"action": "remap", "to": "mat-7-2"},
        },
    )
    assert status == 409, body
    assert body["code"] == "remap_conflict"
    assert full_db_dump(p12_imported_db) == before
    assert backup_files(p12_imported_db) == []


def test_cosmetic_change_on_ranked_sentence_records_row(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    sentence_id = sentence_id_for_verse(imported_db, 5, 3)
    seed_ranking(imported_db, sentence_id)
    old_text = _text_for(imported_db, sentence_id)
    mutate_verse_terminator(project_root, "5:3 ", ";")

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["cosmetic_changes"]
    change = body["cosmetic_changes"][0]
    assert change["sentence_id"] == sentence_id
    assert change["sentence_id_old"] == sentence_id
    assert change["old_text"] == old_text
    assert change["new_text"] == old_text[:-1] + ";"
    assert body["remap_text_changes"] == []

    rows = fetch_all(
        imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [(sentence_id, "cosmetic", old_text, old_text[:-1] + ";")]


def test_remap_resegmented_records_sentence_text_change(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_ranking(p12_imported_db, "mat-13-2")
    old_text = _text_for(p12_imported_db, "mat-13-2")
    summary = _detect(admin_client, writable_headers)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-2": {"action": "remap", "to": "mat-13-1"},
        },
    )
    assert status == 200, body
    new_text = _text_for(p12_imported_db, "mat-13-1")
    assert body["remap_text_changes"]
    change = body["remap_text_changes"][0]
    assert change["sentence_id"] == "mat-13-1"
    assert change["sentence_id_old"] == "mat-13-2"
    assert change["kind"] == "remap_resegmented"
    assert change["old_text"] == old_text
    assert change["new_text"] == new_text
    rows = fetch_all(
        p12_imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [("mat-13-1", "remap_resegmented", old_text, new_text)]


def test_remap_text_changed_records_remap_text_changed_row(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    replace_in_sblgnt_line(project_root, "5:3 ", "Μακάριοι", "Μακάριος")
    sentence_id = sentence_id_for_verse(imported_db, 5, 3)
    seed_ranking(imported_db, sentence_id)
    old_text = _text_for(imported_db, sentence_id)
    summary = _detect(admin_client, writable_headers)
    orphan = summary["orphan_sentences"][0]
    assert orphan["sentence_id_old"] == sentence_id
    assert orphan["reason"] == "sentence_text_changed"
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            sentence_id: {"action": "remap", "to": orphan["suggested_target"]},
        },
    )
    assert status == 200, body
    new_text = _text_for(imported_db, sentence_id)
    assert old_text != new_text
    assert body["remap_text_changes"][0]["kind"] == "remap_text_changed"
    rows = fetch_all(
        imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [(sentence_id, "remap_text_changed", old_text, new_text)]


def test_remapped_id_with_punctuation_change_gets_cosmetic_not_remap_row(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    replace_in_sblgnt_line(project_root, "13:3 ", "λέγων·", "λέγων;")
    seed_ranking(p12_imported_db, "mat-13-3")
    summary = _detect(admin_client, writable_headers)
    orphan = summary["orphan_sentences"][0]
    assert orphan["sentence_id_old"] == "mat-13-3"
    assert orphan["reason"] == "sentence_id_remapped"
    assert orphan["suggested_target"] == "mat-13-2"
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-3": {"action": "remap", "to": "mat-13-2"},
        },
    )
    assert status == 200, body
    assert body["cosmetic_changes"]
    assert body["cosmetic_changes"][0]["sentence_id"] == "mat-13-2"
    assert body["cosmetic_changes"][0]["sentence_id_old"] == "mat-13-3"
    assert body["remap_text_changes"] == []
    rows = fetch_all(
        p12_imported_db,
        "SELECT sentence_id, kind FROM sentence_text_changes",
    )
    assert rows == [("mat-13-2", "cosmetic")]


def test_range_prepended_keeps_overlay_3_on_sermon(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    sermon_id = range_id(imported_db, "sermon-on-the-mount")
    seed_overlay(
        imported_db,
        overlay_id=3,
        parent_overlay_id=None,
        source_range_id=sermon_id,
        operation="reject",
        bounds=None,
        rejected=True,
        version=1,
    )
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"].insert(
        0,
        {
            "key": "chapter-1-test",
            "start_chapter": 1,
            "start_verse": 1,
            "end_chapter": 1,
            "end_verse": 1,
            "origin": "manual",
            "note": "test prepended range",
        },
    )
    rewrite_red_letter_fixture(project_root, payload)

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert range_id(imported_db, "sermon-on-the-mount") == sermon_id
    assert fetch_all(
        imported_db,
        "SELECT source_range_id FROM red_letter_overlays WHERE overlay_id = 3",
    ) == [(sermon_id,)]
    assert fetch_all(
        imported_db,
        "SELECT source_range_id FROM red_letter_source_ranges WHERE range_key = 'chapter-1-test'",
    ) != []


def test_source_range_changed_follow_source_makes_7_37_red(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    sermon_id = range_id(imported_db, "sermon-on-the-mount")
    seed_overlay(
        imported_db,
        overlay_id=101,
        parent_overlay_id=None,
        source_range_id=sermon_id,
        operation="create",
        bounds=("mat-5-3", 1, "mat-7-36", word_count(imported_db, "mat-7-36")),
        rejected=False,
        version=1,
    )
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"][0]["end_verse"] = 28
    rewrite_red_letter_fixture(project_root, payload)
    summary = _detect(admin_client, writable_headers)
    assert [
        (r["range_key"], r["reason"]) for r in summary["orphan_ranges"]
    ] == [("sermon-on-the-mount", "source_range_changed")]

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={
            "sermon-on-the-mount": {"action": "follow_source"},
        },
    )
    assert status == 200, body
    conn = open_connection(imported_db)
    try:
        assert "mat-7-37" in effective_red_letter_set(conn)
    finally:
        conn.close()
    leaf = fetch_all(
        imported_db,
        """
        SELECT parent_overlay_id, operation, end_sentence_id, rejected, origin
        FROM red_letter_overlays
        WHERE parent_overlay_id = 101
        """,
    )
    assert leaf == [(101, "create", "mat-7-37", 0, "manual")]


def test_source_range_changed_keep_overlay_keeps_7_37_not_red(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    sermon_id = range_id(imported_db, "sermon-on-the-mount")
    old_end = word_count(imported_db, "mat-7-36")
    seed_overlay(
        imported_db,
        overlay_id=102,
        parent_overlay_id=None,
        source_range_id=sermon_id,
        operation="create",
        bounds=("mat-5-3", 1, "mat-7-36", old_end),
        rejected=False,
        version=1,
    )
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"][0]["end_verse"] = 28
    rewrite_red_letter_fixture(project_root, payload)
    summary = _detect(admin_client, writable_headers)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={
            "sermon-on-the-mount": {"action": "keep_overlay"},
        },
    )
    assert status == 200, body
    conn = open_connection(imported_db)
    try:
        assert "mat-7-37" not in effective_red_letter_set(conn)
    finally:
        conn.close()
    assert fetch_all(
        imported_db,
        "SELECT end_sentence_id FROM red_letter_overlays WHERE overlay_id = 102",
    ) == [("mat-7-36",)]
    assert fetch_all(
        imported_db,
        "SELECT overlay_id FROM red_letter_overlays WHERE parent_overlay_id = 102",
    ) == []


def test_removed_key_with_chain_reject_retires_and_is_not_orphan_again(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    come_id = range_id(imported_db, "come-to-me")
    start_sid, end_sid = fetch_all(
        imported_db,
        """
        SELECT start_sentence_id, end_sentence_id
        FROM red_letter_source_ranges WHERE source_range_id = ?
        """,
        (come_id,),
    )[0]
    seed_overlay(
        imported_db,
        overlay_id=201,
        parent_overlay_id=None,
        source_range_id=come_id,
        operation="create",
        bounds=(str(start_sid), 1, str(end_sid), word_count(imported_db, str(end_sid))),
        rejected=False,
        version=1,
        origin="manual",
    )
    original_payload = red_letter_fixture_payload(project_root)
    payload = json.loads(json.dumps(original_payload))
    payload["ranges"] = [payload["ranges"][0]]
    rewrite_red_letter_fixture(project_root, payload)
    summary = _detect(admin_client, writable_headers)
    assert [
        (r["range_key"], r["reason"]) for r in summary["orphan_ranges"]
    ] == [("come-to-me", "source_range_removed")]

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={"come-to-me": {"action": "reject"}},
    )
    assert status == 200, body
    assert fetch_all(
        imported_db,
        "SELECT retired_at IS NOT NULL FROM red_letter_source_ranges WHERE source_range_id = ?",
        (come_id,),
    ) == [(1,)]
    # Original overlay row is untouched; a reject leaf was appended.
    assert fetch_all(
        imported_db,
        "SELECT overlay_id, parent_overlay_id, rejected FROM red_letter_overlays ORDER BY overlay_id",
    ) == [(201, None, 0), (202, 201, 1)]
    assert fetch_all(
        imported_db,
        "SELECT source_range_id, origin FROM red_letter_overlays WHERE overlay_id = 202",
    ) == [(come_id, "manual")]

    # A later reimport with the same removed key must not report it again.
    conn = open_connection(imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert orphan_set.orphan_ranges == ()
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body

    # If the key returns to the fixture, it is live again and retired_at clears.
    rewrite_red_letter_fixture(project_root, original_payload)
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert fetch_all(
        imported_db,
        "SELECT retired_at FROM red_letter_source_ranges WHERE source_range_id = ?",
        (come_id,),
    ) == [(None,)]


def test_removed_key_without_chain_deletes_row(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"] = [payload["ranges"][0]]
    rewrite_red_letter_fixture(project_root, payload)
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert fetch_all(
        imported_db,
        "SELECT range_key FROM red_letter_source_ranges ORDER BY range_key",
    ) == [("sermon-on-the-mount",)]


def test_removed_key_reattach_moves_chain_to_target_range(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    come_id = range_id(imported_db, "come-to-me")
    sermon_id = range_id(imported_db, "sermon-on-the-mount")
    start_sid, end_sid = fetch_all(
        imported_db,
        """
        SELECT start_sentence_id, end_sentence_id
        FROM red_letter_source_ranges WHERE source_range_id = ?
        """,
        (come_id,),
    )[0]
    seed_overlay(
        imported_db,
        overlay_id=301,
        parent_overlay_id=None,
        source_range_id=come_id,
        operation="create",
        bounds=(str(start_sid), 1, str(end_sid), word_count(imported_db, str(end_sid))),
        rejected=False,
        version=1,
    )
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"] = [payload["ranges"][0]]
    rewrite_red_letter_fixture(project_root, payload)
    summary = _detect(admin_client, writable_headers)

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={
            "come-to-me": {
                "action": "reattach",
                "to_range_key": "sermon-on-the-mount",
            },
        },
    )
    assert status == 200, body
    assert fetch_all(
        imported_db,
        "SELECT source_range_id FROM red_letter_overlays WHERE overlay_id = 301",
    ) == [(sermon_id,)]
    assert fetch_all(
        imported_db,
        "SELECT source_range_id FROM red_letter_source_ranges WHERE range_key = 'come-to-me'",
    ) == []
    assert fetch_all(
        imported_db,
        "SELECT source_range_id FROM red_letter_source_ranges WHERE range_key = 'sermon-on-the-mount'",
    ) == [(sermon_id,)]


def test_make_import_on_p12_with_dependent_work_exits_2_and_writes_nothing(
    p12_imported_db: Path,
    project_root: Path,
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=600)
    before = full_db_dump(p12_imported_db)
    env = os.environ.copy()
    env.update(
        {
            "ENV": "development",
            "BIND_HOST": "127.0.0.1",
            "DATABASE_PATH": str(p12_imported_db),
            "PROJECT_ROOT_OVERRIDE": str(project_root),
            "PYTHONPATH": str(_PROJECT_ROOT),
        }
    )
    completed = subprocess.run(
        [sys.executable, "-m", "scripts.import_fixtures"],
        cwd=str(_PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 2, (completed.stdout, completed.stderr)
    assert "resolve at /admin/orphans" in completed.stdout
    assert full_db_dump(p12_imported_db) == before
    assert backup_files(p12_imported_db) == []


def test_orphan_added_between_409_and_apply_returns_orphans_changed(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=701)
    summary = _detect(admin_client, writable_headers)
    dispositions = _remap_suggested(summary)
    seed_candidate(p12_imported_db, sentence_id="mat-13-3", candidate_id=702)
    before = full_db_dump(p12_imported_db)

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 409, body
    assert body["code"] == "orphans_changed"
    fresh = body["details"]["orphan_summary"]
    assert {o["sentence_id_old"] for o in fresh["orphan_sentences"]} == {
        "mat-13-2",
        "mat-13-3",
    }
    assert full_db_dump(p12_imported_db) == before


def test_exception_after_dispositions_rolls_back_and_reports_backup_path(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=801)
    seed_ranking(p12_imported_db, "mat-13-2")
    summary = _detect(admin_client, writable_headers)
    before = full_db_dump(p12_imported_db)

    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("simulated failure after dispositions")

    monkeypatch.setattr(importer_runner, "import_fixtures", boom)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-2": {"action": "delete"},
        },
    )
    assert status == 500, body
    assert body["code"] == "reimport_failed"
    backup_path = Path(body["details"]["backup_path"])
    assert backup_path.exists()
    assert full_db_dump(p12_imported_db) == before
    assert fetch_all(
        p12_imported_db, "SELECT sentence_id FROM rankings ORDER BY sentence_id"
    ) == [("mat-13-2",)]


def test_force_without_complete_dispositions_is_422(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=901)
    summary = _detect(admin_client, writable_headers)
    status, body = _apply(
        admin_client, writable_headers, summary, sentence_dispositions={}
    )
    assert status == 422, body
    assert body["code"] == "dispositions_incomplete"


def test_old_shape_request_is_422(
    admin_client: TestClient,
    writable_headers: dict[str, str],
) -> None:
    status, body = _post(
        admin_client,
        writable_headers,
        {"force": True, "dispositions": {"candidate:1": "keep"}},
    )
    assert status == 422, body
    assert body["code"] == "validation_error"


def test_runs_active_is_rechecked_inside_transaction(
    admin_client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_compute = reimport_module.compute_orphan_set
    calls = {"n": 0}

    def compute_then_start_run(conn: sqlite3.Connection, project_root: Path) -> Any:
        calls["n"] += 1
        result = real_compute(conn, project_root)
        if calls["n"] == 1:
            seed = open_connection(imported_db)
            try:
                seed.execute(
                    """
                    INSERT INTO generation_runs (
                        run_id, status, scope_json, style_prompt_version,
                        source_set_id, model, estimated_worktree_count, created_at
                    ) VALUES ('mid-reimport-run', 'pending', '{}', 'literal-v1',
                              'BOTH_GREEK', 'test-model', 1, '2026-05-03T00:00:00Z')
                    """
                )
            finally:
                seed.close()
        return result

    monkeypatch.setattr(reimport_module, "compute_orphan_set", compute_then_start_run)
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 409, body
    assert body["code"] == "runs_active"
    assert body["details"]["run_ids"] == ["mid-reimport-run"]
    assert calls["n"] == 1


def test_overlay_range_emptied_is_409_and_writes_nothing(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_overlay(
        imported_db,
        overlay_id=401,
        parent_overlay_id=None,
        source_range_id=None,
        operation="create",
        bounds=("mat-1-1", 1, "mat-1-1", word_count(imported_db, "mat-1-1")),
        rejected=False,
        version=1,
    )
    before = full_db_dump(imported_db)
    remove_sblgnt_verse_line(project_root, "1:1 ")
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 409, body
    assert body["code"] == "overlay_range_emptied"
    assert full_db_dump(imported_db) == before
    assert backup_files(imported_db) == []


def test_backup_is_exact_preimage_before_dispositions(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=1001)
    summary = _detect(admin_client, writable_headers)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={"mat-13-2": {"action": "delete"}},
    )
    assert status == 200, body
    backup_path = Path(body["backup_path"])
    assert backup_path.exists()
    assert fetch_all(
        backup_path,
        "SELECT candidate_id FROM claude_candidates WHERE candidate_id = 1001",
    ) == [(1001,)]
    assert fetch_all(
        p12_imported_db,
        "SELECT candidate_id FROM claude_candidates WHERE candidate_id = 1001",
    ) == []


def test_two_sentence_swap_through_remap(
    imported_db: Path,
) -> None:
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            """
            INSERT INTO rankings (sentence_id, notes, status, version, updated_at)
            VALUES ('mat-13-3', 'A', 'partial', 1, '2026-05-05T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO rankings (sentence_id, notes, status, version, updated_at)
            VALUES ('mat-13-4', 'B', 'partial', 1, '2026-05-05T00:00:00Z')
            """
        )
        conn.commit()
    finally:
        conn.close()

    opened = open_connection(imported_db)
    try:
        opened.execute("BEGIN IMMEDIATE")
        opened.execute("PRAGMA defer_foreign_keys = ON")
        apply_remap(opened, {"mat-13-3": "mat-13-4", "mat-13-4": "mat-13-3"})
        opened.execute("COMMIT")
    finally:
        opened.close()

    rows = fetch_all(
        imported_db, "SELECT sentence_id, notes FROM rankings ORDER BY sentence_id"
    )
    assert rows == [("mat-13-3", "B"), ("mat-13-4", "A")]


def test_hidden_combo_collision_deduped_keeping_earliest_hidden_at(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_hidden_combo(
        p12_imported_db,
        sentence_id="mat-13-2",
        hidden_at="2026-05-07T00:00:00Z",
    )
    seed_hidden_combo(
        p12_imported_db,
        sentence_id="mat-13-1",
        hidden_at="2026-05-06T00:00:00Z",
    )
    summary = _detect(admin_client, writable_headers)
    # Only mat-13-2 has dependent hidden-combo work? mat-13-1 also has one.
    dispositions = _remap_suggested(summary)
    assert set(dispositions) == {"mat-13-1", "mat-13-2"}
    # Both remap to the same target -> hidden_combos dedupe (not a conflict).
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 200, body
    rows = fetch_all(
        p12_imported_db,
        "SELECT sentence_id, hidden_at FROM hidden_combos",
    )
    assert rows == [("mat-13-1", "2026-05-06T00:00:00Z")]


def test_raw_import_fixtures_refuses_dependent_work(db_path: Path, project_root: Path) -> None:
    from api.tests.conftest import _apply_0001_init

    _apply_0001_init(db_path)
    importer_runner.import_fixtures(project_root=project_root, db_path=db_path)
    seed_candidate(db_path, sentence_id="mat-5-3", candidate_id=1101)
    with pytest.raises(importer_runner.FixtureImportError) as excinfo:
        importer_runner.import_fixtures(project_root=project_root, db_path=db_path)
    assert excinfo.value.code == "dependent_work_present"



def test_reattach_renamed_key_with_shifted_chain_moves_to_new_range(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    old_range_id = range_id(p12_imported_db, "come-to-me")
    old_end_offset = word_count(p12_imported_db, "mat-13-9")
    seed_overlay(
        p12_imported_db,
        overlay_id=1101,
        parent_overlay_id=None,
        source_range_id=old_range_id,
        operation="create",
        bounds=("mat-13-3", 1, "mat-13-9", old_end_offset),
        rejected=False,
        version=1,
    )
    effective_before = _effective_count(p12_imported_db)

    payload = red_letter_fixture_payload(project_root)
    for entry in payload["ranges"]:
        if entry["key"] == "come-to-me":
            entry["key"] = "come-to-me-renamed"
    rewrite_red_letter_fixture(project_root, payload)

    summary = _detect(admin_client, writable_headers)
    assert [
        (r["range_key"], r["reason"]) for r in summary["orphan_ranges"]
    ] == [("come-to-me", "source_range_removed")]

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={
            "come-to-me": {
                "action": "reattach",
                "to_range_key": "come-to-me-renamed",
            },
        },
    )
    assert status == 200, body
    assert body["red_letter_effective_before"] == effective_before
    assert body["red_letter_effective_after"] == effective_before

    new_range_id = range_id(p12_imported_db, "come-to-me-renamed")
    assert fetch_all(
        p12_imported_db,
        "SELECT range_key FROM red_letter_source_ranges WHERE range_key = 'come-to-me'",
    ) == []
    assert fetch_all(
        p12_imported_db,
        """
        SELECT o.source_range_id, r.range_key, o.start_sentence_id,
               o.start_word_offset, o.end_sentence_id, o.end_word_offset
        FROM red_letter_overlays o
        JOIN red_letter_source_ranges r
          ON r.source_range_id = o.source_range_id
        WHERE o.overlay_id = 1101
        """,
    ) == [
        (
            new_range_id,
            "come-to-me-renamed",
            "mat-13-2",
            1,
            "mat-13-8",
            word_count(p12_imported_db, "mat-13-8"),
        )
    ]
    assert _effective_count(p12_imported_db) == effective_before

    conn = open_connection(p12_imported_db)
    try:
        second_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert second_set.total == 0
    assert second_set.orphan_ranges == ()
    assert second_set.overlay_bounds_rewritten == ()
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["overlay_bounds_rewritten"] == []


def test_reattach_refuses_target_not_in_new_fixture(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    come_id = range_id(p12_imported_db, "come-to-me")
    start_sid, end_sid = fetch_all(
        p12_imported_db,
        """
        SELECT start_sentence_id, end_sentence_id
        FROM red_letter_source_ranges WHERE source_range_id = ?
        """,
        (come_id,),
    )[0]
    seed_overlay(
        p12_imported_db,
        overlay_id=1201,
        parent_overlay_id=None,
        source_range_id=come_id,
        operation="create",
        bounds=(
            str(start_sid),
            1,
            str(end_sid),
            word_count(p12_imported_db, str(end_sid)),
        ),
        rejected=False,
        version=1,
    )
    seed_ranking(p12_imported_db, "mat-5-3")
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"] = []
    rewrite_red_letter_fixture(project_root, payload)

    summary = _detect(admin_client, writable_headers)
    before = full_db_dump(p12_imported_db)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={
            "come-to-me": {
                "action": "reattach",
                "to_range_key": "sermon-on-the-mount",
            },
        },
    )
    assert status == 409, body
    assert body["code"] == "reattach_conflict"
    assert body["details"]["to_range_key"] == "sermon-on-the-mount"
    assert full_db_dump(p12_imported_db) == before
    assert backup_files(p12_imported_db) == []


def test_reattach_refuses_two_ranges_to_same_target(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    come_id = range_id(p12_imported_db, "come-to-me")
    start_sid, end_sid = fetch_all(
        p12_imported_db,
        """
        SELECT start_sentence_id, end_sentence_id
        FROM red_letter_source_ranges WHERE source_range_id = ?
        """,
        (come_id,),
    )[0]
    seed_overlay(
        p12_imported_db,
        overlay_id=1202,
        parent_overlay_id=None,
        source_range_id=come_id,
        operation="create",
        bounds=(
            str(start_sid),
            1,
            str(end_sid),
            word_count(p12_imported_db, str(end_sid)),
        ),
        rejected=False,
        version=1,
    )
    extra_id = seed_source_range(
        p12_imported_db,
        range_key="extra-old",
        start_sentence_id="mat-13-3",
        start_word_offset=1,
        end_sentence_id="mat-13-4",
        end_word_offset=word_count(p12_imported_db, "mat-13-4"),
    )
    seed_overlay(
        p12_imported_db,
        overlay_id=1203,
        parent_overlay_id=None,
        source_range_id=extra_id,
        operation="create",
        bounds=(
            "mat-13-3",
            1,
            "mat-13-4",
            word_count(p12_imported_db, "mat-13-4"),
        ),
        rejected=False,
        version=1,
    )
    seed_ranking(p12_imported_db, "mat-5-3")
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"] = [payload["ranges"][0]]
    rewrite_red_letter_fixture(project_root, payload)

    summary = _detect(admin_client, writable_headers)
    assert {r["range_key"] for r in summary["orphan_ranges"]} == {
        "come-to-me",
        "extra-old",
    }
    before = full_db_dump(p12_imported_db)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={
            "come-to-me": {
                "action": "reattach",
                "to_range_key": "sermon-on-the-mount",
            },
            "extra-old": {
                "action": "reattach",
                "to_range_key": "sermon-on-the-mount",
            },
        },
    )
    assert status == 409, body
    assert body["code"] == "reattach_conflict"
    assert body["details"]["to_range_key"] == "sermon-on-the-mount"
    assert body["details"]["range_keys"] == ["come-to-me", "extra-old"]
    assert full_db_dump(p12_imported_db) == before
    assert backup_files(p12_imported_db) == []


def test_removed_key_reject_maps_shifted_bounds_including_last_sentence(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    old_end_offset = word_count(p12_imported_db, "mat-13-90")
    source_range_id = seed_source_range(
        p12_imported_db,
        range_key="chapter-13-range",
        start_sentence_id="mat-13-3",
        start_word_offset=1,
        end_sentence_id="mat-13-90",
        end_word_offset=old_end_offset,
    )
    seed_overlay(
        p12_imported_db,
        overlay_id=1501,
        parent_overlay_id=None,
        source_range_id=source_range_id,
        operation="create",
        bounds=("mat-13-3", 1, "mat-13-90", old_end_offset),
        rejected=False,
        version=1,
    )
    summary = _detect(admin_client, writable_headers)
    assert [
        (r["range_key"], r["reason"]) for r in summary["orphan_ranges"]
    ] == [("chapter-13-range", "source_range_removed")]

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        range_dispositions={"chapter-13-range": {"action": "reject"}},
    )
    assert status == 200, body
    assert word_count(p12_imported_db, "mat-13-89") == old_end_offset
    rewrites = [
        r
        for r in body["overlay_bounds_rewritten"]
        if r["row_kind"] == "source_range"
        and r["source_range_id"] == source_range_id
    ]
    assert rewrites == [
        {
            "row_kind": "source_range",
            "overlay_id": None,
            "source_range_id": source_range_id,
            "range_key": "chapter-13-range",
            "old_bounds": {
                "start_sentence_id": "mat-13-3",
                "start_word_offset": 1,
                "end_sentence_id": "mat-13-90",
                "end_word_offset": old_end_offset,
            },
            "new_bounds": {
                "start_sentence_id": "mat-13-2",
                "start_word_offset": 1,
                "end_sentence_id": "mat-13-89",
                "end_word_offset": old_end_offset,
            },
        }
    ]
    assert fetch_all(
        p12_imported_db,
        """
        SELECT start_sentence_id, start_word_offset, end_sentence_id,
               end_word_offset, retired_at IS NOT NULL
        FROM red_letter_source_ranges WHERE source_range_id = ?
        """,
        (source_range_id,),
    ) == [("mat-13-2", 1, "mat-13-89", old_end_offset, 1)]
    assert fetch_all(
        p12_imported_db,
        "SELECT rejected FROM red_letter_overlays WHERE parent_overlay_id = 1501",
    ) == [(1,)]


def test_unattached_text_change_rows_move_with_alignment(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    change_remapped = seed_sentence_text_change(
        p12_imported_db,
        sentence_id="mat-13-79",
        kind="remap_text_changed",
        old_text="old79",
        new_text="new79",
    )
    change_resegmented = seed_sentence_text_change(
        p12_imported_db,
        sentence_id="mat-13-2",
        kind="remap_resegmented",
        old_text="old2",
        new_text="new2",
    )
    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert orphan_set.orphan_sentences == ()
    assert orphan_set.total == 0

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert fetch_all(
        p12_imported_db,
        """
        SELECT change_id, sentence_id, kind, old_text, new_text
        FROM sentence_text_changes ORDER BY change_id
        """,
    ) == [
        (change_remapped, "mat-13-78", "remap_text_changed", "old79", "new79"),
        (change_resegmented, "mat-13-1", "remap_resegmented", "old2", "new2"),
    ]


def test_unattached_text_change_rows_deleted_when_sentence_has_no_target(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    old_sentence_id = sentence_id_for_verse(p12_imported_db, 8, 1)
    seed_sentence_text_change(
        p12_imported_db,
        sentence_id=old_sentence_id,
        kind="cosmetic",
        old_text="old8",
        new_text="new8",
    )
    conn = open_connection(p12_imported_db)
    try:
        before_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert before_set.total == 0

    remove_sblgnt_verse_line(project_root, "8:1 ")
    conn = open_connection(p12_imported_db)
    try:
        after_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert after_set.orphan_sentences == ()
    assert after_set.total == 0

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert fetch_all(
        p12_imported_db, "SELECT change_id FROM sentence_text_changes"
    ) == []



def _gsv_sentence(
    client: TestClient, chapter: int, sentence_id: str
) -> dict[str, Any]:
    response = client.get(f"/api/v1/gsv/{chapter}?format=json")
    assert response.status_code == 200, response.text
    body = response.json()
    by_id = {s["sentence_id"]: s for s in body["sentences"]}
    return by_id[sentence_id]


def test_removed_sentence_remapped_records_remap_row_and_gsv_warning(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    old_sentence_id = sentence_id_for_verse(imported_db, 5, 48)
    target_sentence_id = sentence_id_for_verse(imported_db, 5, 3)
    seed_candidate(
        imported_db, sentence_id=old_sentence_id, candidate_id=1301
    )
    seed_ranking(imported_db, old_sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=old_sentence_id,
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=1301,
    )
    old_text = _text_for(imported_db, old_sentence_id)
    remove_sblgnt_verse_line(project_root, "5:48 ")

    summary = _detect(admin_client, writable_headers)
    orphan = next(
        o for o in summary["orphan_sentences"]
        if o["sentence_id_old"] == old_sentence_id
    )
    assert orphan["reason"] == "sentence_removed"

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            old_sentence_id: {"action": "remap", "to": target_sentence_id},
        },
    )
    assert status == 200, body
    new_text = _text_for(imported_db, target_sentence_id)
    assert body["cosmetic_changes"] == []
    assert body["remap_text_changes"] == [
        {
            "sentence_id": target_sentence_id,
            "sentence_id_old": old_sentence_id,
            "kind": "remap_text_changed",
            "old_text": old_text,
            "new_text": new_text,
        }
    ]
    rows = fetch_all(
        imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [
        (target_sentence_id, "remap_text_changed", old_text, new_text)
    ]

    sentence = _gsv_sentence(admin_client, 5, target_sentence_id)
    provenance = sentence["provenance"]
    assert provenance["kind"] == "claude"
    changes = provenance["greek_changes"]
    assert len(changes) == 1
    assert changes[0]["kind"] == "remap_text_changed"
    assert changes[0]["old_text"] == old_text
    assert changes[0]["new_text"] == new_text
    assert changes[0]["warning"] is True
    markdown = admin_client.get("/api/v1/gsv/5?format=markdown").text
    footnote = next(
        line for line in markdown.splitlines()
        if line.startswith(f"[^{target_sentence_id}]:")
    )
    assert "warning" in footnote.lower()


def test_id_remapped_sentence_moved_to_other_target_records_remap_and_warning(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    old_sentence_id = "mat-13-3"
    target_sentence_id = sentence_id_for_verse(p12_imported_db, 11, 28)
    seed_candidate(
        p12_imported_db, sentence_id=old_sentence_id, candidate_id=1302
    )
    seed_ranking(p12_imported_db, old_sentence_id)
    seed_ranking_entry(
        p12_imported_db,
        sentence_id=old_sentence_id,
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=1302,
    )
    old_text = _text_for(p12_imported_db, old_sentence_id)

    summary = _detect(admin_client, writable_headers)
    orphan = next(
        o for o in summary["orphan_sentences"]
        if o["sentence_id_old"] == old_sentence_id
    )
    assert orphan["reason"] == "sentence_id_remapped"
    assert orphan["suggested_target"] == "mat-13-2"

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            old_sentence_id: {"action": "remap", "to": target_sentence_id},
        },
    )
    assert status == 200, body
    new_text = _text_for(p12_imported_db, target_sentence_id)
    assert body["cosmetic_changes"] == []
    assert body["remap_text_changes"] == [
        {
            "sentence_id": target_sentence_id,
            "sentence_id_old": old_sentence_id,
            "kind": "remap_text_changed",
            "old_text": old_text,
            "new_text": new_text,
        }
    ]
    rows = fetch_all(
        p12_imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [
        (target_sentence_id, "remap_text_changed", old_text, new_text)
    ]

    sentence = _gsv_sentence(admin_client, 11, target_sentence_id)
    provenance = sentence["provenance"]
    assert provenance["kind"] == "claude"
    changes = provenance["greek_changes"]
    assert len(changes) == 1
    assert changes[0]["kind"] == "remap_text_changed"
    assert changes[0]["old_text"] == old_text
    assert changes[0]["new_text"] == new_text
    assert changes[0]["warning"] is True
    markdown = admin_client.get("/api/v1/gsv/11?format=markdown").text
    footnote = next(
        line for line in markdown.splitlines()
        if line.startswith(f"[^{target_sentence_id}]:")
    )
    assert "warning" in footnote.lower()


def _punctuation_id_remap(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> tuple[dict[str, Any], str, str]:
    replace_in_sblgnt_line(project_root, "13:3 ", "λέγων·", "λέγων;")
    seed_ranking(p12_imported_db, "mat-13-3")
    old_text = _text_for(p12_imported_db, "mat-13-3")
    summary = _detect(admin_client, writable_headers)
    orphan = next(
        o for o in summary["orphan_sentences"]
        if o["sentence_id_old"] == "mat-13-3"
    )
    assert orphan["reason"] == "sentence_id_remapped"
    assert orphan["suggested_target"] == "mat-13-2"
    return summary, old_text, old_text[:-1] + ";"


def test_id_remapped_punctuation_moved_to_suggested_keeps_cosmetic_only(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    summary, old_text, new_text = _punctuation_id_remap(
        admin_client, p12_imported_db, project_root, writable_headers
    )
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-3": {"action": "remap", "to": "mat-13-2"},
        },
    )
    assert status == 200, body
    assert body["cosmetic_changes"] == [
        {
            "sentence_id": "mat-13-2",
            "sentence_id_old": "mat-13-3",
            "old_text": old_text,
            "new_text": new_text,
            "kind": "cosmetic",
        }
    ]
    assert body["remap_text_changes"] == []
    rows = fetch_all(
        p12_imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [("mat-13-2", "cosmetic", old_text, new_text)]


def test_id_remapped_punctuation_moved_elsewhere_records_remap_no_cosmetic(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    summary, old_text, _ = _punctuation_id_remap(
        admin_client, p12_imported_db, project_root, writable_headers
    )
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={
            "mat-13-3": {"action": "remap", "to": "mat-13-5"},
        },
    )
    assert status == 200, body
    new_text = _text_for(p12_imported_db, "mat-13-5")
    assert body["cosmetic_changes"] == []
    assert body["remap_text_changes"] == [
        {
            "sentence_id": "mat-13-5",
            "sentence_id_old": "mat-13-3",
            "kind": "remap_text_changed",
            "old_text": old_text,
            "new_text": new_text,
        }
    ]
    rows = fetch_all(
        p12_imported_db,
        """
        SELECT sentence_id, kind, old_text, new_text
        FROM sentence_text_changes
        """,
    )
    assert rows == [("mat-13-5", "remap_text_changed", old_text, new_text)]


def test_id_remapped_punctuation_deleted_writes_no_row(
    admin_client: TestClient,
    p12_imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    summary, _, _ = _punctuation_id_remap(
        admin_client, p12_imported_db, project_root, writable_headers
    )
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={"mat-13-3": {"action": "delete"}},
    )
    assert status == 200, body
    assert body["cosmetic_changes"] == []
    assert body["remap_text_changes"] == []
    assert fetch_all(
        p12_imported_db,
        "SELECT sentence_id, kind FROM sentence_text_changes",
    ) == []


def test_force_without_fingerprint_returns_orphans_detected_and_writes_nothing(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=1501)
    before = full_db_dump(p12_imported_db)
    status, body = _post(admin_client, writable_headers, {"force": True})
    assert status == 409, body
    assert body["code"] == "orphans_detected"
    assert body["details"]["orphan_summary"]["total"] > 0
    assert full_db_dump(p12_imported_db) == before
    assert backup_files(p12_imported_db) == []


def test_transaction_without_fingerprint_raises_orphans_detected_and_writes_nothing(
    imported_db: Path,
    project_root: Path,
) -> None:
    come_id = range_id(imported_db, "come-to-me")
    start_sid, end_sid = fetch_all(
        imported_db,
        """
        SELECT start_sentence_id, end_sentence_id
        FROM red_letter_source_ranges WHERE source_range_id = ?
        """,
        (come_id,),
    )[0]
    seed_overlay(
        imported_db,
        overlay_id=2101,
        parent_overlay_id=None,
        source_range_id=come_id,
        operation="create",
        bounds=(
            str(start_sid),
            1,
            str(end_sid),
            word_count(imported_db, str(end_sid)),
        ),
        rejected=False,
        version=1,
        origin="manual",
    )
    payload = red_letter_fixture_payload(project_root)
    payload["ranges"] = [payload["ranges"][0]]
    rewrite_red_letter_fixture(project_root, payload)
    before = full_db_dump(imported_db)

    with pytest.raises(OrphansDetectedError) as excinfo:
        run_reimport_transaction(
            project_root=project_root,
            db_path=imported_db,
            initial_fingerprint=None,
            sentence_dispositions=None,
            range_dispositions=None,
        )
    assert excinfo.value.code == "orphans_detected"
    assert full_db_dump(imported_db) == before
    assert backup_files(imported_db) == []

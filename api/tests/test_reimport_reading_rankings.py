"""Re-import with a ranked reading (plan §4 and slice 3a)."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.settings import get_commit_hash
from api.tests.readings_support import add_reading
from api.tests.reimport_support import (
    full_db_dump,
    replace_in_sblgnt_line,
    seed_tie_break,
)
from api.tests.support import mutate_verse_terminator
from api.tests.test_bible_readings_loader import _run_load


@pytest.fixture
def admin_client(imported_db: Path) -> Iterator[TestClient]:
    get_commit_hash.cache_clear()
    from api.main import create_app

    app = create_app()
    test_client = TestClient(app, base_url="http://127.0.0.1:8000")
    yield test_client
    test_client.close()


def _sentence_row(db_path: Path, sentence_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM sentences WHERE sentence_id = ?", (sentence_id,)
        ).fetchone()
        assert row is not None, sentence_id
        return dict(row)
    finally:
        conn.close()


def _fixture_version(db_path: Path) -> str:
    conn = sqlite3.connect(db_path)
    try:
        return str(
            conn.execute(
                "SELECT manifest_hash FROM fixture_version WHERE id = 1"
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _load_reading(
    root: Path,
    db_path: Path,
    capsys: pytest.CaptureFixture[str],
    sentence_id: str,
    *,
    reading_id: str,
    english: str = "Blessed are the poor in spirit.",
) -> str:
    sentence = _sentence_row(db_path, sentence_id)
    add_reading(
        root,
        reading_id=reading_id,
        sentence_id=sentence_id,
        chapter=int(sentence["start_chapter"]),
        start_chapter=int(sentence["start_chapter"]),
        start_verse=int(sentence["start_verse"]),
        end_chapter=int(sentence["end_chapter"]),
        end_verse=int(sentence["end_verse"]),
        text_sblgnt=str(sentence["text_sblgnt"]),
        fixture_version=_fixture_version(db_path),
        english=english,
    )
    code, output = _run_load(root, db_path, capsys)
    assert code == 0, output
    return reading_id


def _post(
    client: TestClient, headers: dict[str, str], body: dict[str, Any]
) -> tuple[int, dict[str, Any]]:
    response = client.post("/api/v1/admin/reimport", json=body, headers=headers)
    return response.status_code, response.json()


def _detect(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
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
) -> tuple[int, dict[str, Any]]:
    return _post(
        client,
        headers,
        {
            "force": True,
            "orphan_fingerprint": summary["fingerprint"],
            "sentence_dispositions": sentence_dispositions or {},
            "range_dispositions": {},
        },
    )


def _remap_suggested(summary: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for orphan in summary["orphan_sentences"]:
        target = orphan["suggested_target"]
        assert target is not None, orphan
        out[orphan["sentence_id_old"]] = {"action": "remap", "to": target}
    return out


def _rank_reading(
    client: TestClient,
    headers: dict[str, str],
    sentence_id: str,
    reading_id: str,
    *,
    if_match: str = "0",
) -> None:
    response = client.put(
        f"/api/v1/sentences/{sentence_id}/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {"kind": "reading", "reading_id": reading_id},
                }
            ],
            "notes": None,
        },
        headers={**headers, "If-Match": if_match},
    )
    assert response.status_code == 200, response.text


def _reading_row(db_path: Path, reading_id: str) -> tuple[Any, ...] | None:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT id, sentence_id, match_state, recipe_id, english,
                   generated_at, match_key_json
            FROM readings WHERE id = ?
            """,
            (reading_id,),
        ).fetchone()
        return row
    finally:
        conn.close()


def _ranking_rows(db_path: Path) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    conn = sqlite3.connect(db_path)
    try:
        rankings = conn.execute(
            "SELECT sentence_id, notes, status, version, updated_at "
            "FROM rankings ORDER BY sentence_id"
        ).fetchall()
        entries = conn.execute(
            """
            SELECT sentence_id, position, rank, tied_with_above, candidate_kind,
                   translation_name, translation_verse_range,
                   claude_candidate_id, reading_id
            FROM ranking_entries
            ORDER BY sentence_id, position
            """
        ).fetchall()
        return rankings, entries
    finally:
        conn.close()


def test_punctuation_change_under_ranked_reading_changes_nothing(
    admin_client: TestClient,
    client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000011"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
    )
    _rank_reading(client, writable_headers, "mat-5-4", rid)
    reading_before = _reading_row(imported_db, rid)
    rankings_before = _ranking_rows(imported_db)

    mutate_verse_terminator(project_root, "5:3 ", "·")
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_moved"] == 0
    assert body["readings_placed"] == 0
    assert body["readings_unmatched"] == 0
    assert _reading_row(imported_db, rid) == reading_before
    assert _ranking_rows(imported_db) == rankings_before


def test_remap_onto_changed_greek_keeps_ranking_and_marks_reading_placed(
    admin_client: TestClient,
    client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000012"
    _load_reading(
        tmp_path / "readings",
        p12_imported_db,
        capsys,
        "mat-13-2",
        reading_id=rid,
        english="The crowds gathered.",
    )
    _rank_reading(client, writable_headers, "mat-13-2", rid)

    summary = _detect(admin_client, writable_headers)
    assert "mat-13-2" in {
        orphan["sentence_id_old"] for orphan in summary["orphan_sentences"]
    }
    dispositions = _remap_suggested(summary)
    target = dispositions["mat-13-2"]["to"]
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 200, body
    assert body["readings_placed"] == 1
    row = _reading_row(p12_imported_db, rid)
    assert row is not None
    assert row[1:3] == (target, "placed")
    rankings, entries = _ranking_rows(p12_imported_db)
    assert [r[0] for r in rankings] == [target]
    assert entries == [
        (target, 1, 1, 0, "reading", None, None, None, rid)
    ]


def test_delete_disposition_removes_ranking_and_tie_break_and_unmatches_reading(
    admin_client: TestClient,
    client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000013"
    _load_reading(
        tmp_path / "readings",
        p12_imported_db,
        capsys,
        "mat-13-2",
        reading_id=rid,
        english="The crowds gathered.",
    )
    _rank_reading(client, writable_headers, "mat-13-2", rid)
    seed_tie_break(
        p12_imported_db,
        sentence_id="mat-13-2",
        resolved_at="2026-05-05T00:00:00Z",
        winner_kind="reading",
        winner_reading_id=rid,
        tied_against_json="[]",
    )

    summary = _detect(admin_client, writable_headers)
    assert "mat-13-2" in {
        orphan["sentence_id_old"] for orphan in summary["orphan_sentences"]
    }
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={"mat-13-2": {"action": "delete"}},
    )
    assert status == 200, body
    rankings, entries = _ranking_rows(p12_imported_db)
    assert rankings == []
    assert entries == []
    conn = sqlite3.connect(p12_imported_db)
    try:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM tie_break_decisions WHERE sentence_id = ?",
                ("mat-13-2",),
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()
    row = _reading_row(p12_imported_db, rid)
    assert row is not None
    assert row[1:3] == (None, "unmatched")


def test_corrupted_reading_entry_makes_precommit_roll_back_naming_the_reading(
    admin_client: TestClient,
    client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000014"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
    )
    _rank_reading(client, writable_headers, "mat-5-4", rid)
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            """
            INSERT INTO rankings (sentence_id, notes, status, version, updated_at)
            VALUES ('mat-5-5', NULL, 'partial', 1, '2026-05-05T00:00:00Z')
            """
        )
        conn.execute(
            "UPDATE ranking_entries SET sentence_id = 'mat-5-5' "
            "WHERE sentence_id = 'mat-5-4'"
        )
        conn.commit()
    finally:
        conn.close()
    before = full_db_dump(imported_db)

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 409, body
    assert body["code"] == "reading_integrity"
    assert rid in body["message"]
    assert full_db_dump(imported_db) == before


def test_tie_break_naming_reading_is_saved_work_for_orphan_detection(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000015"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-5",
        reading_id=rid,
    )
    seed_tie_break(
        imported_db,
        sentence_id="mat-5-5",
        resolved_at="2026-05-05T00:00:00Z",
        winner_kind="reading",
        winner_reading_id=rid,
        tied_against_json="[]",
    )
    replace_in_sblgnt_line(project_root, "5:4 ", "πενθοῦντες", "πεινῶντες")
    summary = _detect(admin_client, writable_headers)
    assert "mat-5-5" in {
        orphan["sentence_id_old"] for orphan in summary["orphan_sentences"]
    }

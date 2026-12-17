"""GSV Greek-change provenance tests (plan §4D-ii, §6D)."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.settings import get_commit_hash
from api.tests.reimport_support import (
    fetch_all,
    seed_ranking,
    seed_ranking_entry,
    sentence_id_for_verse,
)
from api.tests.support import mutate_verse_terminator


@pytest.fixture
def admin_client() -> Iterator[TestClient]:
    get_commit_hash.cache_clear()
    from api.main import create_app

    app = create_app()
    test_client = TestClient(app, base_url="http://127.0.0.1:8000")
    yield test_client
    test_client.close()


def _post_reimport(
    client: TestClient,
    headers: dict[str, str],
    body: dict[str, object],
) -> tuple[int, dict[str, object]]:
    response = client.post("/api/v1/admin/reimport", json=body, headers=headers)
    return response.status_code, response.json()


def _seed_claude_candidate(
    db_path: Path,
    *,
    sentence_id: str,
    candidate_id: int,
    snapshot_created_at: str,
) -> None:
    snapshot_hash = f"snap-greek-change-{candidate_id}"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, 'BOTH_GREEK', 'test', 'literal-v1', '{}', 2,
                      'v1', ?)
            """,
            (snapshot_hash, sentence_id, snapshot_created_at),
        )
        conn.execute(
            """
            INSERT INTO claude_candidates (
                candidate_id, sentence_id, style_prompt_version, source_set_id,
                model, generated_at, candidate_text, source_snapshot_hash,
                hidden_bool
            ) VALUES (?, ?, 'literal-v1', 'BOTH_GREEK', 'test+model',
                      ?, 'A readable English line.', ?, 0)
            """,
            (
                candidate_id,
                sentence_id,
                snapshot_created_at,
                snapshot_hash,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _insert_greek_change(
    db_path: Path,
    *,
    sentence_id: str,
    kind: str,
    old_text: str,
    new_text: str,
    recorded_at: str,
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO sentence_text_changes (
                sentence_id, kind, old_text, new_text, fixture_version,
                recorded_at
            ) VALUES (?, ?, ?, ?, 'test-fv', ?)
            """,
            (sentence_id, kind, old_text, new_text, recorded_at),
        )
        conn.commit()
    finally:
        conn.close()


def _chapter_gsv(client: TestClient, chapter: int) -> dict[str, object]:
    response = client.get(f"/api/v1/gsv/{chapter}?format=json")
    assert response.status_code == 200, response.text
    return response.json()


def _sentence_json(body: dict[str, object], sentence_id: str) -> dict[str, object]:
    sentences = body["sentences"]
    assert isinstance(sentences, list)
    by_id = {s["sentence_id"]: s for s in sentences if isinstance(s, dict)}
    return by_id[sentence_id]


def _footnote_line(markdown: str, sentence_id: str) -> str:
    prefix = f"[^{sentence_id}]:"
    return next(line for line in markdown.splitlines() if line.startswith(prefix))


def test_cosmetic_change_on_ranked_sentence_appears_in_gsv(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
) -> None:
    sentence_id = sentence_id_for_verse(imported_db, 5, 3)
    seed_ranking(imported_db, sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=sentence_id,
        position=1,
        rank=1,
        candidate_kind="translation",
        translation_name="BSB",
        translation_verse_range="5:3",
    )
    old_text = fetch_all(
        imported_db,
        "SELECT text_sblgnt FROM sentences WHERE sentence_id = ?",
        (sentence_id,),
    )[0][0]
    mutate_verse_terminator(project_root, "5:3 ", ";")

    status, body = _post_reimport(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["cosmetic_changes"]
    change = body["cosmetic_changes"][0]
    assert change["sentence_id"] == sentence_id
    assert change["old_text"] == old_text
    assert change["new_text"] == old_text[:-1] + ";"
    rows = fetch_all(
        imported_db,
        "SELECT sentence_id, kind, old_text, new_text FROM sentence_text_changes",
    )
    assert rows == [
        (sentence_id, "cosmetic", old_text, old_text[:-1] + ";")
    ]

    gsv = _chapter_gsv(admin_client, 5)
    sentence = _sentence_json(gsv, sentence_id)
    provenance = sentence["provenance"]
    assert provenance["kind"] == "translation"
    changes = provenance["greek_changes"]
    assert len(changes) == 1
    assert changes[0]["kind"] == "cosmetic"
    assert changes[0]["old_text"] == old_text
    assert changes[0]["new_text"] == old_text[:-1] + ";"
    assert changes[0]["recorded_at"]
    assert changes[0]["warning"] is False

    markdown = admin_client.get("/api/v1/gsv/5?format=markdown").text
    footnote = _footnote_line(markdown, sentence_id)
    assert "cosmetic" in footnote
    assert old_text in footnote
    assert old_text[:-1] + ";" in footnote
    assert "warning" not in footnote.lower()


def test_remap_resegmented_appears_in_gsv(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_ranking(p12_imported_db, "mat-13-2")
    seed_ranking_entry(
        p12_imported_db,
        sentence_id="mat-13-2",
        position=1,
        rank=1,
        candidate_kind="translation",
        translation_name="BSB",
        translation_verse_range="13:1-2",
    )
    old_text = fetch_all(
        p12_imported_db,
        "SELECT text_sblgnt FROM sentences WHERE sentence_id = 'mat-13-2'",
    )[0][0]
    status, detected = _post_reimport(
        admin_client, writable_headers, {"force": False}
    )
    assert status == 409, detected
    summary = detected["details"]["orphan_summary"]
    assert summary["orphan_sentences"]

    status, body = _post_reimport(
        admin_client,
        writable_headers,
        {
            "force": True,
            "orphan_fingerprint": summary["fingerprint"],
            "sentence_dispositions": {
                "mat-13-2": {"action": "remap", "to": "mat-13-1"},
            },
            "range_dispositions": {},
        },
    )
    assert status == 200, body
    assert body["remap_text_changes"]
    record = body["remap_text_changes"][0]
    assert record["sentence_id"] == "mat-13-1"
    assert record["kind"] == "remap_resegmented"
    new_text = fetch_all(
        p12_imported_db,
        "SELECT text_sblgnt FROM sentences WHERE sentence_id = 'mat-13-1'",
    )[0][0]

    gsv = _chapter_gsv(admin_client, 13)
    sentence = _sentence_json(gsv, "mat-13-1")
    provenance = sentence["provenance"]
    changes = provenance["greek_changes"]
    assert len(changes) == 1
    assert changes[0]["kind"] == "remap_resegmented"
    assert changes[0]["old_text"] == old_text
    assert changes[0]["new_text"] == new_text
    assert changes[0]["recorded_at"]

    markdown = admin_client.get("/api/v1/gsv/13?format=markdown").text
    footnote = _footnote_line(markdown, "mat-13-1")
    assert "remap_resegmented" in footnote
    assert old_text in footnote
    assert new_text in footnote


def test_remap_warns_when_claude_winner_snapshot_predates_change(
    admin_client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    sentence_id = "mat-5-4"
    _seed_claude_candidate(
        imported_db,
        sentence_id=sentence_id,
        candidate_id=901,
        snapshot_created_at="2026-05-01T00:00:00Z",
    )
    seed_ranking(imported_db, sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=sentence_id,
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=901,
    )
    _insert_greek_change(
        imported_db,
        sentence_id=sentence_id,
        kind="remap_resegmented",
        old_text="old greek",
        new_text="new greek",
        recorded_at="2026-05-02T00:00:00Z",
    )

    gsv = _chapter_gsv(admin_client, 5)
    provenance = _sentence_json(gsv, sentence_id)["provenance"]
    assert provenance["kind"] == "claude"
    assert provenance["greek_changes"][0]["warning"] is True

    markdown = admin_client.get("/api/v1/gsv/5?format=markdown").text
    footnote = _footnote_line(markdown, sentence_id)
    assert "warning" in footnote.lower()
    assert "remap_resegmented" in footnote
    assert "old greek" in footnote and "new greek" in footnote


def test_remap_is_informational_for_newer_claude_winner(
    admin_client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    sentence_id = "mat-5-4"
    _seed_claude_candidate(
        imported_db,
        sentence_id=sentence_id,
        candidate_id=902,
        snapshot_created_at="2026-05-03T00:00:00Z",
    )
    seed_ranking(imported_db, sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=sentence_id,
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=902,
    )
    _insert_greek_change(
        imported_db,
        sentence_id=sentence_id,
        kind="remap_text_changed",
        old_text="old greek",
        new_text="new greek",
        recorded_at="2026-05-02T00:00:00Z",
    )

    gsv = _chapter_gsv(admin_client, 5)
    provenance = _sentence_json(gsv, sentence_id)["provenance"]
    assert provenance["kind"] == "claude"
    assert provenance["greek_changes"][0]["warning"] is False

    markdown = admin_client.get("/api/v1/gsv/5?format=markdown").text
    footnote = _footnote_line(markdown, sentence_id)
    assert "warning" not in footnote.lower()
    assert "remap_text_changed" in footnote
    assert "old greek" in footnote and "new greek" in footnote


def test_remap_is_informational_for_published_translation_winner(
    admin_client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    sentence_id = "mat-5-4"
    seed_ranking(imported_db, sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=sentence_id,
        position=1,
        rank=1,
        candidate_kind="translation",
        translation_name="BSB",
        translation_verse_range="5:3",
    )
    _insert_greek_change(
        imported_db,
        sentence_id=sentence_id,
        kind="remap_resegmented",
        old_text="old greek",
        new_text="new greek",
        recorded_at="2026-05-02T00:00:00Z",
    )

    gsv = _chapter_gsv(admin_client, 5)
    provenance = _sentence_json(gsv, sentence_id)["provenance"]
    assert provenance["kind"] == "translation"
    assert provenance["greek_changes"][0]["warning"] is False

    markdown = admin_client.get("/api/v1/gsv/5?format=markdown").text
    footnote = _footnote_line(markdown, sentence_id)
    assert "warning" not in footnote.lower()
    assert "remap_resegmented" in footnote
    assert "old greek" in footnote and "new greek" in footnote


def test_cosmetic_is_informational_for_older_claude_winner(
    admin_client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    sentence_id = "mat-5-4"
    _seed_claude_candidate(
        imported_db,
        sentence_id=sentence_id,
        candidate_id=903,
        snapshot_created_at="2026-05-01T00:00:00Z",
    )
    seed_ranking(imported_db, sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=sentence_id,
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=903,
    )
    _insert_greek_change(
        imported_db,
        sentence_id=sentence_id,
        kind="cosmetic",
        old_text="old, greek.",
        new_text="old, greek;",
        recorded_at="2026-05-02T00:00:00Z",
    )

    gsv = _chapter_gsv(admin_client, 5)
    provenance = _sentence_json(gsv, sentence_id)["provenance"]
    assert provenance["greek_changes"][0]["warning"] is False

    markdown = admin_client.get("/api/v1/gsv/5?format=markdown").text
    footnote = _footnote_line(markdown, sentence_id)
    assert "warning" not in footnote.lower()
    assert "cosmetic" in footnote


def test_gsv_json_includes_empty_greek_changes_list(
    admin_client: TestClient,
    imported_db: Path,
) -> None:
    gsv = _chapter_gsv(admin_client, 5)
    sentence = _sentence_json(gsv, "mat-5-4")
    assert sentence["provenance"]["greek_changes"] == []

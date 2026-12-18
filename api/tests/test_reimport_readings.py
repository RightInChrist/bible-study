"""Re-import carries loaded readings (plan §4 slice 2b)."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import api.admin.transaction as transaction_module
from api.admin.readings_reimport import verify_readings_precommit
from api.admin.reimport_errors import ReadingIntegrityError
from api.db.import_lock import acquire_import_lock
from api.db.connection import open_connection
from api.settings import get_commit_hash
from api.tests.reimport_support import (
    backup_files,
    fetch_all,
    full_db_dump,
    remove_sblgnt_verse_line,
    replace_in_sblgnt_line,
)
from api.tests.support import mutate_verse_terminator
from api.tests.test_bible_readings_loader import (
    _add_reading_for_sentence,
    _run_load,
)


_PROJECT_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def admin_client(imported_db: Path) -> Iterator[TestClient]:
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


def _sentence_text(db_path: Path, sentence_id: str) -> str:
    rows = fetch_all(
        db_path,
        "SELECT text_sblgnt FROM sentences WHERE sentence_id = ?",
        (sentence_id,),
    )
    assert rows, sentence_id
    return str(rows[0][0])


def _fixture_version(db_path: Path) -> str:
    rows = fetch_all(db_path, "SELECT manifest_hash FROM fixture_version WHERE id = 1")
    return str(rows[0][0])


def _reading_row(db_path: Path, reading_id: str) -> tuple[Any, ...] | None:
    rows = fetch_all(
        db_path,
        """
        SELECT id, sentence_id, match_state, recipe_id, english,
               generated_at, match_key_json
        FROM readings WHERE id = ?
        """,
        (reading_id,),
    )
    return rows[0] if rows else None


def _seed_hidden_recipe(
    db_path: Path,
    *,
    sentence_id: str,
    recipe_id: str,
    hidden_at: str = "2026-05-05T00:00:00Z",
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO hidden_recipes (sentence_id, recipe_id, hidden_at)
            VALUES (?, ?, ?)
            """,
            (sentence_id, recipe_id, hidden_at),
        )
        conn.commit()
    finally:
        conn.close()


def _load_one(
    root: Path,
    db_path: Path,
    capsys: pytest.CaptureFixture[str],
    sentence_id: str,
    *,
    reading_id: str,
    english: str = "Blessed are the poor in spirit.",
    **kwargs: Any,
) -> None:
    _add_reading_for_sentence(
        root,
        db_path,
        sentence_id,
        reading_id=reading_id,
        english=english,
        **kwargs,
    )
    code, output = _run_load(root, db_path, capsys)
    assert code == 0, output


def test_punctuation_only_change_changes_nothing_about_a_reading(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000001"
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=reading_id,
    )
    before = _reading_row(imported_db, reading_id)
    assert before is not None

    mutate_verse_terminator(project_root, "5:3 ", "·")
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_moved"] == 0
    assert body["readings_placed"] == 0
    assert body["readings_unmatched"] == 0
    assert _reading_row(imported_db, reading_id) == before


def test_shifted_sentence_reading_follows_new_id_and_keeps_state(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000002"
    old_text = _sentence_text(imported_db, "mat-5-5")
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-5",
        reading_id=reading_id,
    )
    replace_in_sblgnt_line(project_root, "5:3 ", "πνεύματι,", "πνεύματι·")

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_moved"] == 1
    row = _reading_row(imported_db, reading_id)
    assert row is not None
    assert row[1:3] == ("mat-5-6", "matched")
    assert _sentence_text(imported_db, "mat-5-6") == old_text


def test_two_copies_of_one_saying_both_shifted_keep_their_own_readings(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    first_id = "20261217T102030Z-00000003"
    second_id = "20261217T102030Z-00000004"
    _load_one(
        root,
        imported_db,
        capsys,
        "mat-5-39",
        reading_id=first_id,
        english="First copy reading.",
    )
    _load_one(
        root,
        imported_db,
        capsys,
        "mat-5-56",
        reading_id=second_id,
        english="Second copy reading.",
    )
    replace_in_sblgnt_line(project_root, "5:3 ", "πνεύματι,", "πνεύματι·")

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_moved"] == 2
    first = _reading_row(imported_db, first_id)
    second = _reading_row(imported_db, second_id)
    assert first is not None and second is not None
    assert first[1:5] == ("mat-5-40", "matched", first[3], "First copy reading.")
    assert second[1:5] == ("mat-5-57", "matched", second[3], "Second copy reading.")


def test_remap_onto_different_greek_carries_reading_and_marks_placed(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000005"
    _load_one(
        tmp_path / "readings",
        p12_imported_db,
        capsys,
        "mat-13-2",
        reading_id=reading_id,
        english="The crowds gathered.",
    )
    _seed_hidden_recipe(
        p12_imported_db,
        sentence_id="mat-13-2",
        recipe_id="test-recipe",
    )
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
    row = _reading_row(p12_imported_db, reading_id)
    assert row is not None
    assert row[1:3] == (target, "placed")


def test_remap_onto_same_greek_keeps_reading_matched(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000006"
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-5",
        reading_id=reading_id,
    )
    _seed_hidden_recipe(
        imported_db,
        sentence_id="mat-5-5",
        recipe_id="test-recipe",
    )
    replace_in_sblgnt_line(project_root, "5:3 ", "πνεύματι,", "πνεύματι·")
    summary = _detect(admin_client, writable_headers)
    dispositions = _remap_suggested(summary)
    assert dispositions["mat-5-5"]["to"] == "mat-5-6"

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 200, body
    assert body["readings_placed"] == 0
    row = _reading_row(imported_db, reading_id)
    assert row is not None
    assert row[1:3] == ("mat-5-6", "matched")


def test_remapped_reading_sentence_id_survives_delete_from_sentences(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000007"
    _load_one(
        tmp_path / "readings",
        p12_imported_db,
        capsys,
        "mat-13-2",
        reading_id=reading_id,
    )
    _seed_hidden_recipe(
        p12_imported_db,
        sentence_id="mat-13-2",
        recipe_id="test-recipe",
    )
    summary = _detect(admin_client, writable_headers)
    dispositions = _remap_suggested(summary)
    target = dispositions["mat-13-2"]["to"]

    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 200, body
    row = _reading_row(p12_imported_db, reading_id)
    assert row is not None
    assert row[1] == target
    assert _fixture_version(p12_imported_db) == body["fixture_version"]


def test_deleted_sentence_reading_is_unmatched_and_listed(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000008"
    old_key_text = _sentence_text(p12_imported_db, "mat-13-2")
    old_fixture_version = _fixture_version(p12_imported_db)
    _load_one(
        tmp_path / "readings",
        p12_imported_db,
        capsys,
        "mat-13-2",
        reading_id=reading_id,
        english="The crowds gathered.",
    )
    _seed_hidden_recipe(
        p12_imported_db,
        sentence_id="mat-13-2",
        recipe_id="test-recipe",
    )
    summary = _detect(admin_client, writable_headers)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions={"mat-13-2": {"action": "delete"}},
    )
    assert status == 200, body
    assert body["readings_unmatched"] == 1
    row = _reading_row(p12_imported_db, reading_id)
    assert row is not None
    assert row[1:3] == (None, "unmatched")

    response = admin_client.get("/api/v1/admin/readings/unmatched")
    assert response.status_code == 200, response.text
    items = response.json()["readings"]
    item = next(entry for entry in items if entry["id"] == reading_id)
    assert item["recipe_id"] == row[3]
    assert item["english"] == "The crowds gathered."
    assert item["generated_at"] == row[5]
    assert item["match_key"]["sentence_id"] == "mat-13-2"
    assert item["match_key"]["text_sblgnt"] == old_key_text
    assert item["match_key"]["fixture_version"] == old_fixture_version
    assert item["match_key"]["verse_range"] == {
        "start_chapter": 13,
        "start_verse": 2,
        "end_chapter": 13,
        "end_verse": 2,
    }


def test_readings_only_sentence_disappearing_does_not_stop_reimport(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-00000009"
    old_text = _sentence_text(imported_db, "mat-1-1")
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-1-1",
        reading_id=reading_id,
    )
    remove_sblgnt_verse_line(project_root, "1:1 ")

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_unmatched"] == 1
    assert fetch_all(
        imported_db,
        "SELECT 1 FROM sentences WHERE text_sblgnt = ?",
        (old_text,),
    ) == []
    row = _reading_row(imported_db, reading_id)
    assert row is not None
    assert row[1:3] == (None, "unmatched")


def test_reading_whose_sentence_greek_changed_is_unmatched(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-0000000a"
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-5",
        reading_id=reading_id,
    )
    replace_in_sblgnt_line(project_root, "5:4 ", "πενθοῦντες", "πεινῶντες")

    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_unmatched"] == 1
    row = _reading_row(imported_db, reading_id)
    assert row is not None
    assert row[1:3] == (None, "unmatched")
    assert "πεινῶντες" in _sentence_text(imported_db, "mat-5-5")


def test_already_unmatched_reading_rematches_when_new_fixture_has_its_greek(
    admin_client: TestClient,
    imported_db: Path,
    project_root: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    reading_id = "20261217T102030Z-0000000b"
    old_text = _sentence_text(imported_db, "mat-5-5")
    new_text = old_text.replace("πενθοῦντες", "πεινῶντες")
    assert new_text != old_text
    _load_one(
        root,
        imported_db,
        capsys,
        "mat-5-5",
        reading_id=reading_id,
        text_sblgnt=new_text,
    )
    row = _reading_row(imported_db, reading_id)
    assert row is not None
    assert row[1:3] == (None, "unmatched")

    replace_in_sblgnt_line(project_root, "5:4 ", "πενθοῦντες", "πεινῶντες")
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 200, body
    assert body["readings_rematched"] == 1
    row = _reading_row(imported_db, reading_id)
    assert row is not None
    assert row[1:3] == ("mat-5-5", "matched")


def test_hidden_recipe_is_saved_work_takes_backup_and_dedupes_on_remap(
    admin_client: TestClient,
    p12_imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    reading_id = "20261217T102030Z-0000000c"
    _load_one(
        tmp_path / "readings",
        p12_imported_db,
        capsys,
        "mat-13-2",
        reading_id=reading_id,
    )
    _seed_hidden_recipe(
        p12_imported_db,
        sentence_id="mat-13-2",
        recipe_id="shared-recipe",
        hidden_at="2026-05-07T00:00:00Z",
    )
    _seed_hidden_recipe(
        p12_imported_db,
        sentence_id="mat-13-1",
        recipe_id="shared-recipe",
        hidden_at="2026-05-06T00:00:00Z",
    )
    summary = _detect(admin_client, writable_headers)
    orphan_ids = {
        orphan["sentence_id_old"] for orphan in summary["orphan_sentences"]
    }
    assert {"mat-13-1", "mat-13-2"} <= orphan_ids
    assert backup_files(p12_imported_db) == []

    dispositions = _remap_suggested(summary)
    status, body = _apply(
        admin_client,
        writable_headers,
        summary,
        sentence_dispositions=dispositions,
    )
    assert status == 200, body
    assert body["backup_path"] is not None
    assert Path(body["backup_path"]).exists()
    assert backup_files(p12_imported_db)
    rows = fetch_all(
        p12_imported_db,
        "SELECT sentence_id, recipe_id, hidden_at FROM hidden_recipes",
    )
    assert rows == [("mat-13-1", "shared-recipe", "2026-05-06T00:00:00Z")]


def test_cli_refuses_loaded_readings_and_check_runs_under_lock(
    imported_db: Path,
    project_root: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-3",
        reading_id="20261217T102030Z-0000000d",
    )
    env = os.environ.copy()
    env.update(
        {
            "ENV": "development",
            "BIND_HOST": "127.0.0.1",
            "DATABASE_PATH": str(imported_db),
            "PROJECT_ROOT_OVERRIDE": str(project_root),
            "PYTHONPATH": str(_PROJECT_ROOT),
        }
    )
    with acquire_import_lock(imported_db):
        completed = subprocess.run(
            [sys.executable, "-m", "scripts.import_fixtures"],
            cwd=str(_PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    assert completed.returncode == 1
    combined = completed.stdout + completed.stderr
    assert "import_in_progress" in combined
    assert "readings_loaded" not in combined

    unlocked = subprocess.run(
        [sys.executable, "-m", "scripts.import_fixtures"],
        cwd=str(_PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert unlocked.returncode == 1
    unlocked_output = unlocked.stdout + unlocked.stderr
    assert "readings_loaded" in unlocked_output
    assert "re-import" in unlocked_output


def test_precommit_hook_names_bad_reading_and_rolls_back(
    admin_client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reading_id = "20261217T102030Z-0000000e"
    _load_one(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-3",
        reading_id=reading_id,
    )
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "UPDATE readings SET sentence_id = 'mat-999-999' WHERE id = ?",
            (reading_id,),
        )
        conn.commit()
    finally:
        conn.close()
    check_conn = open_connection(imported_db)
    try:
        with pytest.raises(ReadingIntegrityError) as excinfo:
            verify_readings_precommit(check_conn)
        assert reading_id in excinfo.value.message
    finally:
        check_conn.close()

    conn = sqlite3.connect(imported_db)
    try:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "UPDATE readings SET sentence_id = 'mat-5-3', "
            "match_state = 'matched' WHERE id = ?",
            (reading_id,),
        )
        conn.commit()
    finally:
        conn.close()
    before = full_db_dump(imported_db)

    def fail_hook(conn: sqlite3.Connection) -> None:
        raise ReadingIntegrityError(reading_id, "simulated inconsistency")

    monkeypatch.setattr(
        transaction_module, "verify_readings_precommit", fail_hook
    )
    status, body = _post(admin_client, writable_headers, {"force": False})
    assert status == 409, body
    assert body["code"] == "reading_integrity"
    assert reading_id in body["message"]
    assert full_db_dump(imported_db) == before

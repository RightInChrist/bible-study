"""D1 + snapshot-canon tests for bundle provenance (plan §4B).

  - The adjacent context carries English only when the source set
    includes that translation (BSB for GREEK_PLUS_BSB / ENGLISH_ONLY_BSB,
    BLB for GREEK_PLUS_BLB, none for the others).
  - AdjacentSentence exposes ``english_text`` / ``english_source``.
  - A context-window prompt rejects source sets that exclude SBLGNT.
  - SNAPSHOT_CANON_VERSION is ``v2`` and the runner records it.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.claude.schemas import AdjacentSentence, StylePrompt
from api.claude.sources import (
    IncompatibleSourceSetError,
    canonicalize_bundle,
    resolve_source_bundle,
    validate_compatibility,
)
from api.db.connection import open_connection
from api.tests.fakes import FakeWorktreeSpawner


def _resolve(
    db_path: Path,
    *,
    sentence_id: str,
    source_set_id: str,
    before: int = 3,
    after: int = 3,
):
    conn = open_connection(db_path)
    try:
        return resolve_source_bundle(
            conn,
            sentence_id=sentence_id,
            source_set_id=source_set_id,  # type: ignore[arg-type]
            prompt_version="first-century-jewish-v2",
            wants_context_window=True,
            context_window_before=before,
            context_window_after=after,
        )
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("source_set_id", "expected_source"),
    [
        ("SBLGNT_ONLY", None),
        ("BYZ_ONLY", None),
        ("BOTH_GREEK", None),
        ("GREEK_PLUS_BIB", None),
        ("GREEK_PLUS_BLB", "BLB"),
        ("GREEK_PLUS_BSB", "BSB"),
        ("ENGLISH_ONLY_BSB", "BSB"),
    ],
)
def test_context_english_only_when_source_set_contains_it(
    imported_db: Path, source_set_id: str, expected_source: str | None
) -> None:
    bundle = _resolve(
        imported_db, sentence_id="mat-5-31", source_set_id=source_set_id
    )
    assert bundle.adjacent_context is not None
    adjacent = bundle.adjacent_context.before + bundle.adjacent_context.after
    assert adjacent, "expected neighbours for a mid-chapter sentence"
    for entry in adjacent:
        assert isinstance(entry, AdjacentSentence)
        assert "bsb_text" not in entry.model_dump()
        if expected_source is None:
            assert entry.english_text is None
            assert entry.english_source is None
        else:
            assert entry.english_source == expected_source
            assert entry.english_text


def test_both_greek_bundle_has_no_english_anywhere_in_context(
    imported_db: Path,
) -> None:
    bundle = _resolve(
        imported_db, sentence_id="mat-5-31", source_set_id="BOTH_GREEK"
    )
    assert bundle.adjacent_context is not None
    payload = json.loads(canonicalize_bundle(bundle))
    assert "adjacent_context" in payload
    encoded = json.dumps(payload["adjacent_context"], ensure_ascii=False)
    assert "bsb_text" not in encoded
    assert "english_text" not in encoded
    assert "english_source" not in encoded
    for entry in (
        bundle.adjacent_context.before + bundle.adjacent_context.after
    ):
        assert entry.english_text is None
        assert entry.english_source is None


def test_greek_plus_bsb_bundle_has_english_in_context(imported_db: Path) -> None:
    bundle = _resolve(
        imported_db, sentence_id="mat-5-31", source_set_id="GREEK_PLUS_BSB"
    )
    assert bundle.adjacent_context is not None
    with_english = [
        entry
        for entry in (
            bundle.adjacent_context.before + bundle.adjacent_context.after
        )
        if entry.english_text
    ]
    assert with_english
    assert all(entry.english_source == "BSB" for entry in with_english)
    payload = json.loads(canonicalize_bundle(bundle))
    context = payload["adjacent_context"]
    entries = context["before"] + context["after"]
    assert any(
        entry.get("english_source") == "BSB" and entry.get("english_text")
        for entry in entries
    )


@pytest.mark.parametrize("source_set_id", ["BYZ_ONLY", "ENGLISH_ONLY_BSB"])
def test_context_window_prompt_rejects_source_sets_without_sblgnt(
    source_set_id: str,
) -> None:
    prompt = StylePrompt(
        name="context-test",
        version="context-test-v1",
        description="test prompt",
        requires_greek=True,
        compatible_source_sets=[source_set_id, "BOTH_GREEK"],  # type: ignore[list-item]
        body="",
        wants_context_window=True,
    )
    with pytest.raises(IncompatibleSourceSetError) as exc_info:
        validate_compatibility(prompt, source_set_id)
    assert exc_info.value.status_code == 400
    assert exc_info.value.code == "incompatible_source_set"
    assert "this prompt needs the neighbouring sentences" in str(exc_info.value.message)
    assert "leaves SBLGNT out" in str(exc_info.value.message)


def test_context_window_accepts_sblgnt_source_set() -> None:
    prompt = StylePrompt(
        name="context-test",
        version="context-test-v1",
        description="test prompt",
        requires_greek=True,
        compatible_source_sets=["SBLGNT_ONLY"],
        body="",
        wants_context_window=True,
    )
    validate_compatibility(prompt, "SBLGNT_ONLY")


def test_snapshot_canon_version_constant_is_v2() -> None:
    from api.claude.sources import SNAPSHOT_CANON_VERSION

    assert SNAPSHOT_CANON_VERSION == "v2"


def _wait_for_run(
    client: TestClient, run_id: str, *, target: str = "completed", timeout: float = 5.0
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/runs/{run_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] == target:
            return last
        time.sleep(0.05)
    raise AssertionError(
        f"run {run_id!r} never reached {target!r}; last={last}"
    )


def test_runner_records_v2_snapshot_canon_version(
    runs_client: tuple[TestClient, FakeWorktreeSpawner],
    writable_headers: dict[str, str],
    imported_db: Path,
) -> None:
    client, fake = runs_client
    sentence_id = "mat-5-4"
    response = client.post(
        "/api/v1/runs",
        json={
            "scope": {"kind": "one_sentence", "sentence_id": sentence_id},
            "style_prompt_version": "literal-v1",
            "source_set_id": "BOTH_GREEK",
            "model": "claude-opus-4-7",
        },
        headers=writable_headers,
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["run_id"]
    final = _wait_for_run(client, run_id)
    assert final["items_completed"] == 1
    assert len(fake.calls) == 1

    conn = sqlite3.connect(str(imported_db))
    try:
        row = conn.execute(
            """
            SELECT source_snapshot_canon_version
            FROM source_snapshots
            WHERE prompt_version = 'literal-v1'
            ORDER BY created_at DESC LIMIT 1
            """
        ).fetchone()
    finally:
        conn.close()
    assert row is not None
    assert row[0] == "v2"

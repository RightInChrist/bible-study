"""Readings for the Compare tab: GET /api/v1/sentences/{id}/readings."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.tests.reimport_support import seed_candidate
from api.tests.test_reading_rankings import (
    _load_reading,
    _recipe_id,
    _sentence_row,
)


def _readings(
    client: TestClient,
    sentence_id: str = "mat-5-4",
    params: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    response = client.get(
        f"/api/v1/sentences/{sentence_id}/readings",
        params=params or [],
    )
    assert response.status_code == 200, response.text
    return response.json()


def _by_id(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {r["id"]: r for r in body["readings"]}


def test_matched_reading_carries_recipe_and_body_fields(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-10000001"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        english="Blessed are the poor in spirit, a reading.",
        listener="a Galilean villager",
        recipe={"name": "galilean", "model": "deepseek-v4.1-flash"},
    )
    conn = sqlite3.connect(imported_db)
    try:
        import json

        body_json = json.loads(
            conn.execute(
                "SELECT body_json FROM readings WHERE id = ?", (rid,)
            ).fetchone()[0]
        )
        body_json["maybe_more_than_the_sentence"] = True
        conn.execute(
            "UPDATE readings SET body_json = ? WHERE id = ?",
            (json.dumps(body_json), rid),
        )
        conn.commit()
    finally:
        conn.close()

    body = _readings(client)
    sentence = _sentence_row(imported_db, "mat-5-4")
    assert body["sentence_id"] == "mat-5-4"
    assert body["text_sblgnt"] == sentence["text_sblgnt"]
    assert body["verse_label"]
    reading = _by_id(body)[rid]
    assert reading["id"] == rid
    assert reading["english"] == "Blessed are the poor in spirit, a reading."
    assert reading["heard_as"]
    assert reading["grounds"]
    assert reading["unsure"]
    assert reading["flags"] == ["maybe_more_than_the_sentence"]
    assert reading["generated_at"] == "2026-12-17T10:20:30Z"
    assert reading["model_ran"] == "deepseek-v4.1-flash"
    assert reading["hidden"] is False
    assert reading["legacy_candidate_id"] is None
    assert reading["legacy_candidate_present"] is False
    assert reading["match_state"] == "matched"
    recipe = reading["recipe"]
    assert recipe["id"] == _recipe_id(imported_db, rid)
    assert recipe["name"] == "galilean"
    assert recipe["harness"] == "opencode"
    assert recipe["model"] == "deepseek-v4.1-flash"
    assert recipe["effort"] == "high"
    assert recipe["listener"] == "a Galilean villager"
    assert recipe["prompt_id"] == "test-v1"


def test_unmatched_reading_never_appears(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-10000002"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        text_sblgnt="Τοῦτο τὸ κείμενον οὐκ ἔστιν ἐν τῷ βιβλίῳ.",
    )
    body = _readings(client)
    assert _by_id(body) == {}


def test_reading_with_legacy_candidate_is_returned_with_its_id(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-10000003"
    seed_candidate(imported_db, sentence_id="mat-5-4", candidate_id=777)
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        legacy_candidate_id=777,
    )
    body = _readings(client)
    reading = _by_id(body)[rid]
    assert reading["legacy_candidate_id"] == 777
    assert reading["legacy_candidate_present"] is True


def test_legacy_candidate_present_is_false_when_the_candidate_row_is_gone(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-10000009"
    seed_candidate(imported_db, sentence_id="mat-5-4", candidate_id=778)
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        legacy_candidate_id=778,
    )
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute("DELETE FROM claude_candidates WHERE candidate_id = 778")
        conn.commit()
    finally:
        conn.close()

    body = _readings(client)
    reading = _by_id(body)[rid]
    assert reading["legacy_candidate_id"] == 778
    assert reading["legacy_candidate_present"] is False


def test_hidden_recipe_reading_is_returned_marked_hidden(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    hidden_id = "20261217T102030Z-10000004"
    shown_id = "20261217T102030Z-10000005"
    root = tmp_path / "readings"
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=hidden_id,
        recipe={"name": "to-hide"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=shown_id,
        recipe={"name": "to-show"},
    )
    recipe_id = _recipe_id(imported_db, hidden_id)
    hide = client.post(
        "/api/v1/sentences/mat-5-4/hidden-recipes",
        json={"recipe_id": recipe_id},
        headers={**writable_headers, "If-Match": "0"},
    )
    assert hide.status_code == 200, hide.text

    readings = _by_id(_readings(client))
    assert readings[hidden_id]["hidden"] is True
    assert readings[shown_id]["hidden"] is False


def test_filters_narrow_readings_but_leave_the_lists_whole(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    rid_a = "20261217T102030Z-10000006"
    rid_b = "20261217T102030Z-10000007"
    rid_c = "20261217T102030Z-10000008"
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid_a,
        listener="a Galilean villager",
        recipe={"name": "recipe-a", "model": "model-a"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid_b,
        listener="a Pharisee",
        recipe={"name": "recipe-b", "model": "model-b"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid_c,
        recipe={"name": "recipe-c", "model": "model-a"},
    )

    full = _readings(client)
    assert set(_by_id(full)) == {rid_a, rid_b, rid_c}
    assert [r["id"] for r in full["recipes"]]
    assert {r["name"] for r in full["recipes"]} == {
        "recipe-a",
        "recipe-b",
        "recipe-c",
    }
    assert full["models"] == ["model-a", "model-b"]
    assert full["listeners"] == ["", "a Galilean villager", "a Pharisee"]

    recipe_a_id = _recipe_id(imported_db, rid_a)
    by_recipe = _readings(client, params=[("recipe_id", recipe_a_id)])
    assert set(_by_id(by_recipe)) == {rid_a}
    assert by_recipe["recipes"] == full["recipes"]
    assert by_recipe["models"] == full["models"]
    assert by_recipe["listeners"] == full["listeners"]

    by_model = _readings(client, params=[("model", "model-a")])
    assert set(_by_id(by_model)) == {rid_a, rid_c}
    assert by_model["recipes"] == full["recipes"]
    assert by_model["models"] == full["models"]
    assert by_model["listeners"] == full["listeners"]

    by_listeners = _readings(
        client,
        params=[("listener", "a Pharisee"), ("listener", "")],
    )
    assert set(_by_id(by_listeners)) == {rid_b, rid_c}
    assert by_listeners["recipes"] == full["recipes"]
    assert by_listeners["models"] == full["models"]
    assert by_listeners["listeners"] == full["listeners"]

    combined = _readings(
        client,
        params=[("model", "model-a"), ("listener", "")],
    )
    assert set(_by_id(combined)) == {rid_c}


def test_ordering_is_stable_by_recipe_listener_model_time_then_id(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    ids = {
        "z": "20261217T102030Z-1000000a",
        "a_b": "20261217T102030Z-1000000b",
        "a_a": "20261217T102030Z-1000000c",
        "dup_old": "20261217T102030Z-1000000d",
        "dup_new": "20261217T102030Z-1000000e",
    }
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=ids["z"],
        listener="a listener",
        recipe={"name": "zeta-recipe", "model": "model-z"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=ids["a_b"],
        listener="z listener",
        recipe={"name": "alpha-recipe", "model": "model-a"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=ids["a_a"],
        listener="a listener",
        recipe={"name": "alpha-recipe", "model": "model-a"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=ids["dup_new"],
        recipe={"name": "alpha-recipe", "model": "model-b"},
    )
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=ids["dup_old"],
        recipe={"name": "alpha-recipe", "model": "model-b"},
    )
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            "UPDATE readings SET generated_at = ? WHERE id = ?",
            ("2026-12-17T09:00:00Z", ids["dup_new"]),
        )
        conn.execute(
            "UPDATE readings SET generated_at = ? WHERE id = ?",
            ("2026-12-17T11:00:00Z", ids["dup_old"]),
        )
        conn.commit()
    finally:
        conn.close()

    order = [r["id"] for r in _readings(client)["readings"]]
    assert order == [
        ids["dup_new"],
        ids["dup_old"],
        ids["a_a"],
        ids["a_b"],
        ids["z"],
    ]
    assert [r["id"] for r in _readings(client)["readings"]] == order


def test_unknown_sentence_is_404(client: TestClient) -> None:
    response = client.get("/api/v1/sentences/mat-99-99/readings")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "sentence_not_found"
    assert body["details"]["sentence_id"] == "mat-99-99"


def test_route_has_a_response_model_in_openapi(client: TestClient) -> None:
    spec = client.get("/openapi.json").json()
    operation = spec["paths"]["/api/v1/sentences/{sentence_id}/readings"]["get"]
    schema_ref = operation["responses"]["200"]["content"]["application/json"][
        "schema"
    ]["$ref"]
    assert schema_ref == "#/components/schemas/SentenceReadingsResponse"
    schema = spec["components"]["schemas"]["SentenceReadingsResponse"]
    for key in (
        "sentence_id",
        "verse_label",
        "text_sblgnt",
        "readings",
        "recipes",
        "models",
        "listeners",
    ):
        assert key in schema["properties"]

"""Readings in rankings, tie-breaks, hiding and the GSV (slice 3a)."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from api.tests.readings_support import add_reading
from api.tests.reimport_support import seed_candidate
from api.tests.test_bible_readings_loader import _run_load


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
    text_sblgnt: str | None = None,
    legacy_candidate_id: int | None = None,
    listener: str | None = None,
    recipe: dict[str, object] | None = None,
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
        text_sblgnt=(
            str(sentence["text_sblgnt"]) if text_sblgnt is None else text_sblgnt
        ),
        fixture_version=_fixture_version(db_path),
        english=english,
        legacy_candidate_id=legacy_candidate_id,
        listener=listener,
        **(recipe or {}),
    )
    code, output = _run_load(root, db_path, capsys)
    assert code == 0, output
    return reading_id


def _reading_card(
    body: dict[str, Any], reading_id: str
) -> dict[str, Any] | None:
    for card in body["available_candidates"]:
        if card.get("kind") == "reading" and card.get("reading_id") == reading_id:
            return card
    return None


def _recipe_id(db_path: Path, reading_id: str) -> str:
    conn = sqlite3.connect(db_path)
    try:
        return str(
            conn.execute(
                "SELECT recipe_id FROM readings WHERE id = ?", (reading_id,)
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _put_reading_ranking(
    client: TestClient,
    headers: dict[str, str],
    sentence_id: str,
    reading_id: str,
    *,
    if_match: str = "0",
) -> Any:
    return client.put(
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


def test_candidates_include_matched_reading_with_recipe_fields(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000001"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        english="Blessed are the poor in spirit, reading.",
        recipe={"name": "listener-a", "model": "deepseek-v4.1-flash"},
        listener="a Galilean villager",
    )
    body = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    card = _reading_card(body, rid)
    assert card is not None
    assert card["kind"] == "reading"
    assert card["id"] == rid
    assert card["reading_id"] == rid
    assert card["recipe_id"] == _recipe_id(imported_db, rid)
    assert card["recipe"]["name"] == "listener-a"
    assert card["recipe_name"] == "listener-a"
    assert card["harness"] == "opencode"
    assert card["model"] == "deepseek-v4.1-flash"
    assert card["effort"] == "high"
    assert card["listener"] == "a Galilean villager"
    assert card["english"] == "Blessed are the poor in spirit, reading."
    assert isinstance(card["body"], dict)
    assert card["body"]["english"] == "Blessed are the poor in spirit, reading."
    assert card["generated_at"] == "2026-12-17T10:20:30Z"
    assert card["model_ran"] == "deepseek-v4.1-flash"


def test_unmatched_reading_is_not_a_candidate(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000002"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        text_sblgnt="Τοῦτο τὸ κείμενον οὐκ ἔστιν ἐν τῷ βιβλίῳ.",
    )
    body = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    assert _reading_card(body, rid) is None


def test_reading_shadowed_by_legacy_candidate_is_dropped_until_candidate_is_gone(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000003"
    seed_candidate(imported_db, sentence_id="mat-5-4", candidate_id=777)
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        legacy_candidate_id=777,
    )
    body = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    assert _reading_card(body, rid) is None

    conn = sqlite3.connect(imported_db)
    try:
        conn.execute("DELETE FROM claude_candidates WHERE candidate_id = 777")
        conn.commit()
    finally:
        conn.close()
    body = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    assert _reading_card(body, rid) is not None


def test_rank_a_reading_read_it_back_and_see_it_in_the_gsv(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000004"
    english = "Blessed are the poor in spirit — a reading."
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        english=english,
        recipe={"name": "reader", "harness": "claude", "model": "other-model"},
        listener="a Pharisee there to judge him",
    )
    response = _put_reading_ranking(client, writable_headers, "mat-5-4", rid)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version"] == 1
    entry = body["entries"][0]
    assert entry["candidate_ref"]["kind"] == "reading"
    assert entry["candidate_ref"]["reading_id"] == rid
    assert entry["candidate_ref"]["english"] == english
    assert entry["candidate_ref"]["recipe"]["name"] == "reader"

    read_back = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    assert read_back["entries"][0]["candidate_ref"]["reading_id"] == rid
    assert read_back["entries"][0]["candidate_ref"]["model_ran"] == "other-model"

    gsv = client.get("/api/v1/gsv/5?format=json").json()
    sentence = next(s for s in gsv["sentences"] if s["sentence_id"] == "mat-5-4")
    assert sentence["text"] == english
    prov = sentence["provenance"]
    assert prov["kind"] == "reading"
    assert prov["reading_id"] == rid
    assert prov["recipe"]["name"] == "reader"
    assert prov["recipe"]["harness"] == "claude"
    assert prov["recipe"]["model"] == "other-model"
    assert prov["recipe"]["effort"] == "high"
    assert prov["recipe"]["listener"] == "a Pharisee there to judge him"
    assert prov["recipe_name"] == "reader"
    assert prov["harness"] == "claude"
    assert prov["model"] == "other-model"
    assert prov["effort"] == "high"
    assert prov["listener"] == "a Pharisee there to judge him"
    assert prov["model_ran"] == "other-model"
    assert prov["generated_at"] == "2026-12-17T10:20:30Z"

    text = client.get("/api/v1/gsv/5?format=text").text
    assert english in text
    markdown = client.get("/api/v1/gsv/5?format=markdown").text
    assert "reader" in markdown
    assert "other-model" in markdown


def test_reading_tied_at_rank_one_broken_for_the_reading_prints_the_reading(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000005"
    english = "Reading wins the tie."
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        english=english,
    )
    response = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert response.status_code == 200, response.text
    version = response.json()["version"]

    pre_gsv = client.get("/api/v1/gsv/5?format=json").json()
    pre_sentence = next(
        s for s in pre_gsv["sentences"] if s["sentence_id"] == "mat-5-4"
    )
    assert pre_sentence["provenance"]["kind"] == "tie"
    assert any(
        e.get("kind") == "reading" and e.get("reading_id") == rid
        for e in pre_sentence["provenance"]["entries"]
    )

    tb = client.post(
        "/api/v1/sentences/mat-5-4/tie-break",
        json={
            "winner": {"kind": "reading", "reading_id": rid},
            "tied_against": [
                {"kind": "translation", "name": "BSB", "verse_range": "5:3"}
            ],
        },
        headers={**writable_headers, "If-Match": str(version)},
    )
    assert tb.status_code == 200, tb.text
    assert tb.json()["winner"]["kind"] == "reading"
    assert tb.json()["winner"]["reading_id"] == rid

    gsv = client.get("/api/v1/gsv/5?format=json").json()
    sentence = next(s for s in gsv["sentences"] if s["sentence_id"] == "mat-5-4")
    assert sentence["provenance"]["kind"] == "tie-broken"
    assert sentence["provenance"]["winner"]["kind"] == "reading"
    assert sentence["provenance"]["winner"]["reading_id"] == rid
    assert sentence["text"] == english
    text = client.get("/api/v1/gsv/5?format=text").text
    assert english in text


def test_reading_tied_at_rank_one_broken_for_translation_prints_translation(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000006"
    english = "Reading loses the tie."
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-5",
        reading_id=rid,
        english=english,
    )
    response = client.put(
        "/api/v1/sentences/mat-5-5/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:4",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert response.status_code == 200, response.text
    version = response.json()["version"]
    tb = client.post(
        "/api/v1/sentences/mat-5-5/tie-break",
        json={
            "winner": {
                "kind": "translation",
                "name": "BSB",
                "verse_range": "5:4",
            },
            "tied_against": [{"kind": "reading", "reading_id": rid}],
        },
        headers={**writable_headers, "If-Match": str(version)},
    )
    assert tb.status_code == 200, tb.text

    gsv = client.get("/api/v1/gsv/5?format=json").json()
    sentence = next(s for s in gsv["sentences"] if s["sentence_id"] == "mat-5-5")
    assert sentence["provenance"]["kind"] == "tie-broken"
    assert sentence["provenance"]["winner"]["kind"] == "translation"
    assert sentence["provenance"]["winner"]["name"] == "BSB"
    assert sentence["text"] != english
    assert sentence["text"]
    text = client.get("/api/v1/gsv/5?format=text").text
    assert english not in text


def test_hide_recipe_drops_its_readings_from_candidates_and_ranking_until_unhidden(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000007"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
    )
    recipe_id = _recipe_id(imported_db, rid)
    ranked = _put_reading_ranking(client, writable_headers, "mat-5-4", rid)
    assert ranked.status_code == 200, ranked.text
    version = ranked.json()["version"]
    assert _reading_card(ranked.json(), rid) is not None

    hide = client.post(
        "/api/v1/sentences/mat-5-4/hidden-recipes",
        json={"recipe_id": recipe_id},
        headers={**writable_headers, "If-Match": str(version)},
    )
    assert hide.status_code == 200, hide.text
    hidden_body = hide.json()
    assert hidden_body["version"] == version + 1
    assert hidden_body["entries"] == []
    assert _reading_card(hidden_body, rid) is None
    assert any(
        r["recipe_id"] == recipe_id for r in hidden_body["hidden_recipes"]
    )
    assert hidden_body["hidden_recipes"][0]["sentence_id"] == "mat-5-4"
    assert hidden_body["hidden_recipes"][0]["hidden_at"]

    after_get = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    assert after_get["entries"] == []
    assert _reading_card(after_get, rid) is None

    unhide = client.delete(
        f"/api/v1/sentences/mat-5-4/hidden-recipes/{recipe_id}",
        headers={**writable_headers, "If-Match": str(hidden_body["version"])},
    )
    assert unhide.status_code == 200, unhide.text
    unhidden_body = unhide.json()
    assert unhidden_body["hidden_recipes"] == []
    assert _reading_card(unhidden_body, rid) is not None
    assert unhidden_body["entries"] == []


def test_rejects_ineligible_reading_references(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    eligible = "20261217T102030Z-00000008"
    other_sentence = "20261217T102030Z-00000009"
    hidden_reading = "20261217T102030Z-0000000a"
    shadowed = "20261217T102030Z-0000000b"
    _load_reading(root, imported_db, capsys, "mat-5-4", reading_id=eligible)
    _load_reading(root, imported_db, capsys, "mat-5-5", reading_id=other_sentence)
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=hidden_reading,
        recipe={"name": "hidden-recipe", "model": "hidden-model"},
    )
    seed_candidate(imported_db, sentence_id="mat-5-4", candidate_id=778)
    _load_reading(
        root,
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=shadowed,
        legacy_candidate_id=778,
    )

    hidden_recipe_id = _recipe_id(imported_db, hidden_reading)
    hide = client.post(
        "/api/v1/sentences/mat-5-4/hidden-recipes",
        json={"recipe_id": hidden_recipe_id},
        headers={**writable_headers, "If-Match": "0"},
    )
    assert hide.status_code == 200, hide.text
    version = str(hide.json()["version"])

    for reading_id in (
        other_sentence,
        "20261217T102030Z-deadbeef",
        hidden_reading,
        shadowed,
    ):
        response = _put_reading_ranking(
            client,
            writable_headers,
            "mat-5-4",
            reading_id,
            if_match=version,
        )
        assert response.status_code == 422, (reading_id, response.text)
        body = response.json()
        assert body["code"]
        assert reading_id in body["message"]

    duplicate = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {"kind": "reading", "reading_id": eligible},
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": eligible},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": version},
    )
    assert duplicate.status_code == 422, duplicate.text
    assert eligible in duplicate.json()["message"]


def test_tie_break_winner_must_be_one_of_the_tied_entries_and_valid_reading(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    rid = "20261217T102030Z-0000000c"
    other = "20261217T102030Z-0000000d"
    _load_reading(root, imported_db, capsys, "mat-5-4", reading_id=rid)
    _load_reading(root, imported_db, capsys, "mat-5-5", reading_id=other)
    response = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert response.status_code == 200, response.text
    version = str(response.json()["version"])

    for winner in (
        {"kind": "reading", "reading_id": other},
        {"kind": "translation", "name": "BLB", "verse_range": "5:3"},
        {"kind": "reading", "reading_id": "20261217T102030Z-deadbeef"},
    ):
        bad = client.post(
            "/api/v1/sentences/mat-5-4/tie-break",
            json={
                "winner": winner,
                "tied_against": [
                    {"kind": "translation", "name": "BSB", "verse_range": "5:3"}
                ],
            },
            headers={**writable_headers, "If-Match": version},
        )
        assert bad.status_code == 422, (winner, bad.text)

    good = client.post(
        "/api/v1/sentences/mat-5-4/tie-break",
        json={
            "winner": {"kind": "reading", "reading_id": rid},
            "tied_against": [
                {"kind": "translation", "name": "BSB", "verse_range": "5:3"}
            ],
        },
        headers={**writable_headers, "If-Match": version},
    )
    assert good.status_code == 200, good.text


def _ranking_status(db_path: Path, sentence_id: str) -> str:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT status FROM rankings WHERE sentence_id = ?", (sentence_id,)
        ).fetchone()
        assert row is not None, sentence_id
        return str(row[0])
    finally:
        conn.close()


def _tie_break_count(db_path: Path, sentence_id: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(
            conn.execute(
                "SELECT COUNT(*) FROM tie_break_decisions WHERE sentence_id = ?",
                (sentence_id,),
            ).fetchone()[0]
        )
    finally:
        conn.close()


def test_hiding_the_recipe_of_a_tie_winner_leaves_an_unresolved_tie(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000021"
    english = "The hidden reading must not reach the GSV."
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
        english=english,
    )
    recipe_id = _recipe_id(imported_db, rid)
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BLB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 3,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    version = ranked.json()["version"]
    tb = client.post(
        "/api/v1/sentences/mat-5-4/tie-break",
        json={
            "winner": {"kind": "reading", "reading_id": rid},
            "tied_against": [
                {"kind": "translation", "name": "BSB", "verse_range": "5:3"},
                {"kind": "translation", "name": "BLB", "verse_range": "5:3"},
            ],
        },
        headers={**writable_headers, "If-Match": str(version)},
    )
    assert tb.status_code == 200, tb.text
    before = client.get("/api/v1/gsv/5?format=json").json()
    before_sentence = next(
        s for s in before["sentences"] if s["sentence_id"] == "mat-5-4"
    )
    assert before_sentence["provenance"]["kind"] == "tie-broken"
    assert before_sentence["text"] == english

    hide = client.post(
        "/api/v1/sentences/mat-5-4/hidden-recipes",
        json={"recipe_id": recipe_id},
        headers={**writable_headers, "If-Match": str(tb.json()["version"])},
    )
    assert hide.status_code == 200, hide.text

    gsv = client.get("/api/v1/gsv/5?format=json").json()
    sentence = next(
        s for s in gsv["sentences"] if s["sentence_id"] == "mat-5-4"
    )
    assert sentence["provenance"]["kind"] == "tie"
    assert sentence["text"] == ""
    assert gsv["coverage"]["unresolved_ties"] >= 1
    markdown = client.get("/api/v1/gsv/5?format=markdown").text
    assert "[TIE: see provenance]" in markdown
    assert english not in markdown
    plain = client.get("/api/v1/gsv/5?format=text")
    assert plain.status_code == 409, plain.text
    assert plain.json()["code"] == "unresolved_ties"
    assert "mat-5-4" in plain.json()["details"]["offending_sentences"]
    coverage = client.get("/api/v1/gsv/coverage").json()
    assert coverage["ch5_ranked"] == 0
    assert any(
        c["chapter"] == 5 and c["unresolved_ties"] >= 1
        for c in coverage["per_chapter"]
    )


def test_put_ranking_that_drops_tie_break_translation_winner_leaves_a_tie(
    client: TestClient,
    writable_headers: dict[str, str],
) -> None:
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "WEB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 3,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BLB",
                        "verse_range": "5:3",
                    },
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    tb = client.post(
        "/api/v1/sentences/mat-5-4/tie-break",
        json={
            "winner": {
                "kind": "translation",
                "name": "WEB",
                "verse_range": "5:3",
            },
            "tied_against": [
                {"kind": "translation", "name": "BSB", "verse_range": "5:3"},
                {"kind": "translation", "name": "BLB", "verse_range": "5:3"},
            ],
        },
        headers={
            **writable_headers,
            "If-Match": str(ranked.json()["version"]),
        },
    )
    assert tb.status_code == 200, tb.text
    updated = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BLB",
                        "verse_range": "5:3",
                    },
                },
            ],
            "notes": None,
        },
        headers={
            **writable_headers,
            "If-Match": str(tb.json()["version"]),
        },
    )
    assert updated.status_code == 200, updated.text

    gsv = client.get("/api/v1/gsv/5?format=json").json()
    sentence = next(
        s for s in gsv["sentences"] if s["sentence_id"] == "mat-5-4"
    )
    assert sentence["provenance"]["kind"] == "tie"
    assert sentence["text"] == ""
    assert gsv["coverage"]["unresolved_ties"] >= 1
    markdown = client.get("/api/v1/gsv/5?format=markdown").text
    assert "[TIE: see provenance]" in markdown
    plain = client.get("/api/v1/gsv/5?format=text")
    assert plain.status_code == 409, plain.text
    assert plain.json()["code"] == "unresolved_ties"
    coverage = client.get("/api/v1/gsv/coverage").json()
    assert coverage["ch5_ranked"] == 0
    assert any(
        c["chapter"] == 5 and c["unresolved_ties"] >= 1
        for c in coverage["per_chapter"]
    )


def test_put_ranking_that_drops_tie_break_claude_winner_leaves_a_tie(
    client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    seed_candidate(imported_db, sentence_id="mat-5-4", candidate_id=901)
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "claude", "candidate_id": 901},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    tb = client.post(
        "/api/v1/sentences/mat-5-4/tie-break",
        json={
            "winner": {"kind": "claude", "candidate_id": 901},
            "tied_against": [
                {"kind": "translation", "name": "BSB", "verse_range": "5:3"}
            ],
        },
        headers={
            **writable_headers,
            "If-Match": str(ranked.json()["version"]),
        },
    )
    assert tb.status_code == 200, tb.text
    updated = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BLB",
                        "verse_range": "5:3",
                    },
                },
            ],
            "notes": None,
        },
        headers={
            **writable_headers,
            "If-Match": str(tb.json()["version"]),
        },
    )
    assert updated.status_code == 200, updated.text

    gsv = client.get("/api/v1/gsv/5?format=json").json()
    sentence = next(
        s for s in gsv["sentences"] if s["sentence_id"] == "mat-5-4"
    )
    assert sentence["provenance"]["kind"] == "tie"
    assert sentence["text"] == ""
    assert gsv["coverage"]["unresolved_ties"] >= 1


def test_tie_break_rejects_bad_reading_in_tied_against_and_stores_nothing(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    rid = "20261217T102030Z-00000022"
    other = "20261217T102030Z-00000023"
    _load_reading(root, imported_db, capsys, "mat-5-4", reading_id=rid)
    _load_reading(root, imported_db, capsys, "mat-5-5", reading_id=other)
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    version = ranked.json()["version"]

    for bad_id in (other, "20261217T102030Z-deadbeef"):
        bad = client.post(
            "/api/v1/sentences/mat-5-4/tie-break",
            json={
                "winner": {
                    "kind": "translation",
                    "name": "BSB",
                    "verse_range": "5:3",
                },
                "tied_against": [
                    {"kind": "reading", "reading_id": bad_id}
                ],
            },
            headers={**writable_headers, "If-Match": str(version)},
        )
        assert bad.status_code == 422, (bad_id, bad.text)
        body = bad.json()
        assert body["code"]
        assert bad_id in body["message"]
        assert _tie_break_count(imported_db, "mat-5-4") == 0
        current = client.get("/api/v1/sentences/mat-5-4/ranking").json()
        assert current["version"] == version


def test_tie_break_rejects_bad_reading_in_tied_against_when_nothing_is_ranked(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    other = "20261217T102030Z-00000033"
    _load_reading(root, imported_db, capsys, "mat-5-5", reading_id=other)

    for bad_id in (other, "20261217T102030Z-deadbeef"):
        bad = client.post(
            "/api/v1/sentences/mat-5-4/tie-break",
            json={
                "winner": {
                    "kind": "translation",
                    "name": "BSB",
                    "verse_range": "5:3",
                },
                "tied_against": [
                    {"kind": "reading", "reading_id": bad_id}
                ],
            },
            headers={**writable_headers, "If-Match": "0"},
        )
        assert bad.status_code == 422, (bad_id, bad.text)
        assert _tie_break_count(imported_db, "mat-5-4") == 0


def test_tie_break_accepts_tied_reading_in_tied_against_and_reimport_succeeds(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000024"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
    )
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
                {
                    "position": 2,
                    "rank": 1,
                    "tied_with_above": True,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    tb = client.post(
        "/api/v1/sentences/mat-5-4/tie-break",
        json={
            "winner": {
                "kind": "translation",
                "name": "BSB",
                "verse_range": "5:3",
            },
            "tied_against": [{"kind": "reading", "reading_id": rid}],
        },
        headers={
            **writable_headers,
            "If-Match": str(ranked.json()["version"]),
        },
    )
    assert tb.status_code == 200, tb.text
    assert tb.json()["winner"]["name"] == "BSB"
    assert tb.json()["tied_against"][0]["reading_id"] == rid

    reimport = client.post(
        "/api/v1/admin/reimport",
        json={"force": False},
        headers=writable_headers,
    )
    assert reimport.status_code == 200, reimport.text
    assert _tie_break_count(imported_db, "mat-5-4") == 1


def test_hide_recipe_renumbers_remaining_entries_and_recomputes_status(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    rid = "20261217T102030Z-00000025"
    only = "20261217T102030Z-00000026"
    _load_reading(root, imported_db, capsys, "mat-5-4", reading_id=rid)
    _load_reading(root, imported_db, capsys, "mat-5-5", reading_id=only)
    recipe_id = _recipe_id(imported_db, rid)
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {"kind": "reading", "reading_id": rid},
                },
                {
                    "position": 2,
                    "rank": 2,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "translation",
                        "name": "BSB",
                        "verse_range": "5:3",
                    },
                },
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    hide = client.post(
        "/api/v1/sentences/mat-5-4/hidden-recipes",
        json={"recipe_id": recipe_id},
        headers={
            **writable_headers,
            "If-Match": str(ranked.json()["version"]),
        },
    )
    assert hide.status_code == 200, hide.text
    entries = hide.json()["entries"]
    assert len(entries) == 1
    assert entries[0]["position"] == 1
    assert entries[0]["rank"] == 1
    assert entries[0]["tied_with_above"] is False
    assert entries[0]["candidate_ref"]["kind"] == "translation"
    assert entries[0]["candidate_ref"]["name"] == "BSB"
    assert _ranking_status(imported_db, "mat-5-4") == "ranked"

    only_recipe_id = _recipe_id(imported_db, only)
    only_ranked = _put_reading_ranking(
        client, writable_headers, "mat-5-5", only
    )
    assert only_ranked.status_code == 200, only_ranked.text
    assert _ranking_status(imported_db, "mat-5-5") == "ranked"
    only_hide = client.post(
        "/api/v1/sentences/mat-5-5/hidden-recipes",
        json={"recipe_id": only_recipe_id},
        headers={
            **writable_headers,
            "If-Match": str(only_ranked.json()["version"]),
        },
    )
    assert only_hide.status_code == 200, only_hide.text
    assert only_hide.json()["entries"] == []
    assert _ranking_status(imported_db, "mat-5-5") == "partial"


@pytest.mark.parametrize(
    ("ranks", "expected"),
    [
        # BSB 1st, reading and BLB tied 2nd: BLB stays behind BSB.
        ((1, 2, 2), [("BSB", 1, False), ("BLB", 2, False)]),
        # All three tied, the reading in the middle: BSB and BLB stay tied.
        ((1, 1, 1), [("BSB", 1, False), ("BLB", 1, True)]),
        # BSB and the reading tied 1st, BLB after them: BLB stays behind BSB.
        ((1, 1, 3), [("BSB", 1, False), ("BLB", 2, False)]),
    ],
)
def test_hide_recipe_keeps_how_the_other_entries_rank_against_each_other(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
    ranks: tuple[int, int, int],
    expected: list[tuple[str, int, bool]],
) -> None:
    root = tmp_path / "readings"
    rid = "20261217T102030Z-00000041"
    _load_reading(root, imported_db, capsys, "mat-5-4", reading_id=rid)
    recipe_id = _recipe_id(imported_db, rid)
    refs = [
        {"kind": "translation", "name": "BSB", "verse_range": "5:3"},
        {"kind": "reading", "reading_id": rid},
        {"kind": "translation", "name": "BLB", "verse_range": "5:3"},
    ]
    ranked = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": i + 1,
                    "rank": ranks[i],
                    "tied_with_above": i > 0 and ranks[i] == ranks[i - 1],
                    "candidate_ref": refs[i],
                }
                for i in range(3)
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert ranked.status_code == 200, ranked.text
    assert [e["rank"] for e in ranked.json()["entries"]] == list(ranks)
    hide = client.post(
        "/api/v1/sentences/mat-5-4/hidden-recipes",
        json={"recipe_id": recipe_id},
        headers={
            **writable_headers,
            "If-Match": str(ranked.json()["version"]),
        },
    )
    assert hide.status_code == 200, hide.text
    got = [
        (e["candidate_ref"]["name"], e["rank"], e["tied_with_above"])
        for e in hide.json()["entries"]
    ]
    assert got == expected


def test_put_ranking_forbids_card_fields_in_reading_request_ref(
    client: TestClient,
    imported_db: Path,
    tmp_path: Path,
    writable_headers: dict[str, str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    rid = "20261217T102030Z-00000027"
    _load_reading(
        tmp_path / "readings",
        imported_db,
        capsys,
        "mat-5-4",
        reading_id=rid,
    )
    response = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {
                        "kind": "reading",
                        "reading_id": rid,
                        "english": "smuggled card text",
                    },
                }
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert response.status_code == 422, response.text
    current = client.get("/api/v1/sentences/mat-5-4/ranking").json()
    assert current["version"] == 0
    assert current["entries"] == []

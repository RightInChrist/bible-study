"""A model's answer is data: strict JSON, size-capped, nothing taken from it."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from api.tests.readings_support import make_recipe
from bible_readings.run.answer import (
    ANSWER_NAME,
    AnswerError,
    collect_answer,
    more_than_the_sentence,
    parse_answer,
)

PLAIN = make_recipe(prompt_sha256="0" * 64)
LISTENER = make_recipe(prompt_sha256="0" * 64, listener="a disciple")
GOOD: dict[str, object] = {
    "schema": 1, "english": "Seek first the kingdom.", "heard_as": "He means me.",
    "notes": [{"label": "Audience", "text": "disciples"}], "intertexts": [],
    "grounds": "ζητεῖτε is a plural command.", "unsure": "The tone.",
}


def answer(**changes: object) -> bytes:
    merged = {**GOOD, **changes}
    return json.dumps(
        {k: v for k, v in merged.items() if v is not None}
    ).encode()


def test_a_valid_answer_becomes_a_reading() -> None:
    reading = parse_answer(answer(), LISTENER)
    assert reading.english == "Seek first the kingdom."
    assert reading.heard_as == "He means me."
    assert reading.maybe_more_than_the_sentence is None


@pytest.mark.parametrize("raw", [
    b"", b"not json", b"[]", b'"x"', b"\xff\xfe{}", b"\xef\xbb\xbf" + answer(),
    b"```json\n" + answer() + b"\n```", answer() + b"{}",
    b'{"schema": 1, "english": "a", "english": "b"}',
    b'{"schema": 1, "english": "a", "intertexts": [{"n": NaN}]}',
    b'{"schema": 1, "english": "a", "intertexts": [{"n": 1e999}]}',
    b'{"schema": 1, "english": "a", "intertexts": [{"n": ' + b"9" * 5000 + b"}]}",
    b'{"schema": 1, "english": "\\ud800"}',
    b'{"schema": 1, "english": "a", "intertexts": [{"n": ' + b"[" * 30000 + b"]" * 30000 + b"}]}",
    b'{"schema": 1, "english": "a", "intertexts": [{"n": ' + b"[" * 150 + b"1," * 900 + b"1" + b"]" * 150 + b"}]}",
    answer(schema=2), answer(schema=None), answer(english=None),
    answer(english=7), answer(path="../../x"), answer(reading_id="x"),
    # Fields the runner or the exporter owns are not the model's to set.
    answer(legacy_candidate_id=5), answer(maybe_more_than_the_sentence=True),
])
def test_anything_else_is_invalid(raw: bytes) -> None:
    with pytest.raises(AnswerError) as caught:
        parse_answer(raw, PLAIN)
    assert caught.value.code == "invalid_answer"


@pytest.mark.parametrize("english", ["", "  \n "])
def test_empty_english_has_its_own_code(english: str) -> None:
    with pytest.raises(AnswerError) as caught:
        parse_answer(answer(english=english), PLAIN)
    assert caught.value.code == "empty_english"


@pytest.mark.parametrize("field", ["heard_as", "grounds", "unsure"])
@pytest.mark.parametrize("value", [None, " "])
def test_a_listener_answer_needs_its_fields(
    field: str, value: str | None
) -> None:
    raw = answer(**{field: value})
    with pytest.raises(AnswerError) as caught:
        parse_answer(raw, LISTENER)
    assert caught.value.code == "invalid_answer"
    assert field in caught.value.detail
    parse_answer(raw, PLAIN)


def test_error_details_are_short_printable_ascii() -> None:
    raw = answer(**{"\u001b[31m" + "é" * 5000: 1})
    with pytest.raises(AnswerError) as caught:
        parse_answer(raw, PLAIN)
    detail = caught.value.detail
    assert len(detail) <= 300 and detail.isascii() and detail.isprintable()


def test_the_length_check_is_the_plans() -> None:
    greek = "ζητεῖτε δὲ πρῶτον, τὴν — βασιλείαν"  # five words: 2.5 x 5 + 8 = 20.5
    assert not more_than_the_sentence("word " * 20, greek)
    assert more_than_the_sentence("word " * 21, greek)
    assert not more_than_the_sentence("word " * 20 + "— …", greek)


def test_collects_one_answer_and_names_the_rest(tmp_path: Path) -> None:
    (tmp_path / ANSWER_NAME).write_bytes(b"{}")
    (tmp_path / "second\n.json").write_text("x")
    (tmp_path / "folder").mkdir()
    collected = collect_answer(tmp_path)
    assert collected.raw == b"{}"
    assert collected.extra_files == ("folder", "second\\n.json")


def test_many_extra_files_are_counted_not_listed(tmp_path: Path) -> None:
    for number in range(50):
        (tmp_path / f"{number:03}").touch()
    extra = collect_answer(tmp_path).extra_files
    assert len(extra) == 21
    assert extra[-1] == "and 30 more"


def test_an_answer_that_is_not_a_plain_small_file_is_not_read(
    tmp_path: Path,
) -> None:
    secret = tmp_path / "host-file"
    secret.write_text(json.dumps(GOOD))
    linked = tmp_path / "hard-linked-file"
    linked.write_text(json.dumps(GOOD))

    def refused(name: str) -> str:
        with pytest.raises(AnswerError) as caught:
            collect_answer(tmp_path / name).require()
        return caught.value.code

    for name in ("missing", "symlink", "fifo", "folder", "big", "hardlink"):
        (tmp_path / name).mkdir()
    (tmp_path / "symlink" / ANSWER_NAME).symlink_to(secret)
    os.mkfifo(tmp_path / "fifo" / ANSWER_NAME)
    (tmp_path / "folder" / ANSWER_NAME).mkdir()
    (tmp_path / "big" / ANSWER_NAME).write_bytes(b" " * (64 * 1024 + 1))
    os.link(linked, tmp_path / "hardlink" / ANSWER_NAME)
    assert refused("missing") == "no_answer"
    for name in ("symlink", "fifo", "folder", "big", "hardlink"):
        assert refused(name) == "invalid_answer", name

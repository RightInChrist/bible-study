"""Prompt versioning tests for bundle provenance (plan §4B item 6).

``first-century-jewish-v1`` describes the removed ``bsb_text`` field and
must stay byte-identical because existing candidates point at it. The
v2 prompt is a copy whose only changes are the version line and the two
passages that describe the adjacent-context English field.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from api.claude.prompts import load_prompt

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS_DIR = _PROJECT_ROOT / "fixtures" / "prompts"
_V1_PATH = _PROMPTS_DIR / "first-century-jewish-v1.md"
_V2_PATH = _PROMPTS_DIR / "first-century-jewish-v2.md"

_V1_SHA256 = "95f34464eeddb2a2ce8bd00b9dfab2f770b7e9a3b22d7ec9a2be9e65f40150e2"

_V1_PASSAGE_1 = """`is_red_letter`, plus a readable English line under `bsb_text` (the BSB
translation for the verse range that adjacent sentence covers — `null` if
no BSB rows match). Their smaller shape signals clearly that they are NOT
the translation target."""

_V2_PASSAGE_1 = """`is_red_letter`, and — only when the run's source set includes that
translation — a readable English line under `english_text`, with its
translation named in `english_source`. Otherwise there is no English in
the context entry, and you work from the neighbours' Greek. Their smaller
shape signals clearly that they are NOT the translation target."""

_V1_PASSAGE_2 = """- Identify the immediate scene cues — narrator-introduced settings,
  audience-shifts, response cues — when the surrounding text gives them. The
  `bsb_text` field on each adjacent entry is there to spare you re-translating
  context just to get pericope orientation; lean on it."""

_V2_PASSAGE_2 = """- Identify the immediate scene cues — narrator-introduced settings,
  audience-shifts, response cues — when the surrounding text gives them. When
  an adjacent entry carries `english_text`, you may use that English line to
  spare you re-translating context just to get pericope orientation; when it
  does not, work from the neighbours' Greek."""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_v1_prompt_stays_byte_identical() -> None:
    assert _sha256(_V1_PATH) == _V1_SHA256


def test_v2_differs_from_v1_only_in_version_line_and_two_passages() -> None:
    v1 = _V1_PATH.read_text(encoding="utf-8")
    v2 = _V2_PATH.read_text(encoding="utf-8")
    expected = v1.replace(
        "version: first-century-jewish-v1",
        "version: first-century-jewish-v2",
        1,
    )
    assert expected != v1, "v1 must still carry its v1 version line"
    assert _V1_PASSAGE_1 in expected
    assert _V1_PASSAGE_2 in expected
    expected = expected.replace(_V1_PASSAGE_1, _V2_PASSAGE_1, 1)
    expected = expected.replace(_V1_PASSAGE_2, _V2_PASSAGE_2, 1)
    assert v2 == expected


def test_no_prompt_other_than_v1_names_bsb_text() -> None:
    prompt_files = sorted(_PROMPTS_DIR.glob("*.md"))
    assert _V1_PATH in prompt_files
    assert _V2_PATH in prompt_files
    for prompt_file in prompt_files:
        if prompt_file == _V1_PATH:
            continue
        text = prompt_file.read_text(encoding="utf-8")
        assert "bsb_text" not in text, f"{prompt_file.name} still names bsb_text"


def test_manifest_registers_v2_with_real_sha256() -> None:
    manifest = json.loads(
        (_PROJECT_ROOT / "fixtures" / "manifest.json").read_text(encoding="utf-8")
    )
    by_version = {entry["version"]: entry for entry in manifest["prompts"]}
    assert "first-century-jewish-v1" in by_version
    assert by_version["first-century-jewish-v1"]["sha256"] == _sha256(_V1_PATH)
    v2_entry = by_version.get("first-century-jewish-v2")
    assert v2_entry is not None
    assert v2_entry == {
        "name": "first-century-jewish",
        "version": "first-century-jewish-v2",
        "path": "fixtures/prompts/first-century-jewish-v2.md",
        "sha256": _sha256(_V2_PATH),
    }


def test_v2_loads_with_v1_shape_and_new_version() -> None:
    v1 = load_prompt(_V1_PATH)
    v2 = load_prompt(_V2_PATH)
    assert v2.version == "first-century-jewish-v2"
    assert v2.name == v1.name
    assert v2.description == v1.description
    assert v2.requires_greek == v1.requires_greek
    assert v2.output_format == v1.output_format == "json"
    assert v2.wants_context_window == v1.wants_context_window is True
    assert v2.compatible_source_sets == v1.compatible_source_sets
    assert "english_text" in v2.body
    assert "english_source" in v2.body
    assert "bsb_text" not in v2.body

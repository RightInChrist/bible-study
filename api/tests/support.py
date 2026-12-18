"""Reusable helpers for the data-integrity fix tests (slice D).

The P12 fixture is the repository's real SBLGNT fixture with Matthew 13:1's
final ``·`` changed to ``,`` so 13:1-2 segment as one sentence. The manifest
hash is updated so the importer accepts the copy.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from api.admin.alignment import RangeBounds, SentenceRef
from api.importer.manifest import find_file, load_manifest
from api.importer.red_letter import parse_red_letter_fixture_ranges
from api.importer.segmenter import segment_sblgnt, tokenize_greek


def _update_manifest_sblgnt_sha(project_root: Path, text: str) -> None:
    new_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    manifest_path = project_root / "fixtures" / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in payload["files"]:
        if entry["name"] == "sblgnt-matthew":
            entry["sha256"] = new_sha
            break
    else:
        raise AssertionError("sblgnt-matthew not in manifest")
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def merge_matthew_13_1_2(project_root: Path) -> Path:
    """Mutate a copied fixtures tree so Matthew 13:1-2 is one sentence.

    Idempotent so a test may request both a P12 disk tree and a P12 DB
    fixture without copying an already-merged tree failing.
    """
    sblgnt = project_root / "fixtures" / "sblgnt" / "matthew.txt"
    original = sblgnt.read_text(encoding="utf-8")
    lines = original.split("\n")
    for idx, line in enumerate(lines):
        stripped = line.rstrip()
        if stripped.startswith("13:1 ") and (
            stripped.endswith("·") or stripped.endswith(",")
        ):
            if stripped.endswith("·"):
                lines[idx] = stripped[:-1] + ","
                new_text = "\n".join(lines)
                assert new_text != original
                sblgnt.write_text(new_text, encoding="utf-8")
                _update_manifest_sblgnt_sha(project_root, new_text)
            else:
                _update_manifest_sblgnt_sha(project_root, original)
            break
    else:
        raise AssertionError("13:1 line ending with · not found in SBLGNT fixture")
    return project_root


def mutate_verse_terminator(
    project_root: Path, verse_prefix: str, new_terminator: str
) -> None:
    """Change a verse line's final punctuation and re-pin the manifest hash."""
    sblgnt = project_root / "fixtures" / "sblgnt" / "matthew.txt"
    original = sblgnt.read_text(encoding="utf-8")
    lines = original.split("\n")
    for idx, line in enumerate(lines):
        stripped = line.rstrip()
        if stripped.startswith(verse_prefix) and stripped:
            lines[idx] = stripped[:-1] + new_terminator
            break
    else:
        raise AssertionError(f"verse line {verse_prefix!r} not found")
    new_text = "\n".join(lines)
    assert new_text != original
    sblgnt.write_text(new_text, encoding="utf-8")
    _update_manifest_sblgnt_sha(project_root, new_text)


def sentence_refs_from_project(project_root: Path) -> list[SentenceRef]:
    manifest = load_manifest(project_root / "fixtures" / "manifest.json")
    sblgnt_path = project_root / find_file(manifest, "sblgnt-matthew").path
    sentences = segment_sblgnt(sblgnt_path.read_text(encoding="utf-8"))
    return [
        SentenceRef(
            sentence_id=f"mat-{s.chapter}-{s.ordinal_in_chapter}",
            text=s.text,
            word_count=len(tokenize_greek(s.text)),
        )
        for s in sentences
    ]


def fixture_ranges_from_project(project_root: Path) -> dict[str, RangeBounds]:
    manifest = load_manifest(project_root / "fixtures" / "manifest.json")
    sblgnt_path = project_root / find_file(manifest, "sblgnt-matthew").path
    red_letters_path = project_root / find_file(manifest, "red-letters-matthew").path
    sentences = segment_sblgnt(sblgnt_path.read_text(encoding="utf-8"))
    sentence_index: dict[tuple[int, int], list[tuple[str, int]]] = {}
    for s in sentences:
        sentence_id = f"mat-{s.chapter}-{s.ordinal_in_chapter}"
        word_count = len(tokenize_greek(s.text))
        for verse_num in range(s.start_verse, s.end_verse + 1):
            sentence_index.setdefault((s.start_chapter, verse_num), []).append(
                (sentence_id, word_count)
            )
    entries = parse_red_letter_fixture_ranges(
        red_letters_path.read_text(encoding="utf-8"), sentence_index
    )
    return {
        entry.key: RangeBounds(
            start_sentence_id=entry.start_sentence_id,
            start_word_offset=entry.start_word_offset,
            end_sentence_id=entry.end_sentence_id,
            end_word_offset=entry.end_word_offset,
        )
        for entry in entries
    }

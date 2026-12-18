from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from api.tests.readings_support import (
    add_reading,
    git,
    init_git_repo,
    make_entry,
    make_recipe,
    make_valid_root,
    read_json,
    write_prompt,
)
from bible_readings.check import check_against_base
from bible_readings.ids import recipe_id
from bible_readings.schema import json_file_bytes
from bible_readings.store import ReadingStore
from bible_readings.validate import validate


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_READING_DIR = Path("data") / "5" / "mat-5-4" / "20261217T102030Z-0000abcd"


def _bad_case_mutation(root: Path, case: str) -> None:
    reading_dir = root / _READING_DIR
    if case == "malformed_json":
        (reading_dir / "reading.json").write_bytes(b"{not json")
    elif case == "wrong_source_hash":
        (reading_dir / "source.json").write_bytes(
            b'{"sentence_id":"mat-5-4","changed":true}'
        )
    elif case == "wrong_prompt_hash":
        prompt_path = root / "prompts" / "test-v1.md"
        prompt_path.write_bytes(prompt_path.read_bytes() + b"\nextra\n")
    elif case == "recipe_id_disagrees":
        recipe_path = next((root / "recipes").glob("*.json"))
        payload = read_json(recipe_path)
        payload["effort"] = "changed-effort"
        recipe_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    elif case == "bad_reading_id":
        reading_dir.rename(reading_dir.parent / "not-a-reading-id")
    elif case == "file_over_64kb":
        (reading_dir / "source.json").write_bytes(
            b'{"pad":"' + (b"a" * 70000) + b'"}'
        )
    elif case == "invalid_utf8":
        (reading_dir / "reading.json").write_bytes(b"\xff\xfe\x00")
    elif case == "extra_file":
        (reading_dir / "extra.txt").write_text("not allowed", encoding="utf-8")
    elif case == "symlink":
        (reading_dir / "link.txt").symlink_to(reading_dir / "reading.json")
    elif case == "missing_file":
        (reading_dir / "run.json").unlink()
    else:  # pragma: no cover
        raise AssertionError(f"unknown case {case}")


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("malformed_json", "malformed json"),
        ("wrong_source_hash", "hash mismatch"),
        ("wrong_prompt_hash", "prompt hash mismatch"),
        ("recipe_id_disagrees", "does not match content"),
        ("bad_reading_id", "reading id"),
        ("file_over_64kb", "64 kb"),
        ("invalid_utf8", "invalid utf-8"),
        ("extra_file", "unexpected file"),
        ("symlink", "symlink"),
        ("missing_file", "missing run.json"),
    ],
)
def test_validate_fails_for_bad_files(
    tmp_path: Path, case: str, expected: str
) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)

    _bad_case_mutation(root, case)

    problems = validate(root)
    assert problems, f"expected a problem for {case}"
    text = "\n".join(str(problem) for problem in problems).lower()
    assert expected in text, text


def test_validate_checks_who_named_the_model(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)
    run_path = root / _READING_DIR / "run.json"
    payload = read_json(run_path)
    # Files written before the field existed stay valid: absent is unknown.
    assert "model_reported_by" not in payload
    assert validate(root) == []
    for value, valid in (
        ("provider", True), ("harness_config", True), ("model", False), ("", False),
    ):
        run_path.write_text(
            json.dumps({**payload, "model_reported_by": value}), encoding="utf-8"
        )
        problems = validate(root)
        assert (problems == []) == valid, value
        assert valid or "model_reported_by" in str(problems[0])


def test_validate_requires_grounds_for_listener_recipe(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    make_valid_root(root, listener="disciple")
    assert validate(root) == []

    reading_path = root / _READING_DIR / "reading.json"
    payload = read_json(reading_path)
    payload.pop("grounds", None)
    reading_path.write_text(json.dumps(payload), encoding="utf-8")

    problems = validate(root)
    assert any("listener recipe requires grounds" in str(p).lower() for p in problems)


def test_validate_allows_the_repo_readme_and_workflows_only(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)
    (root / "README.md").write_text("# readings\n", encoding="utf-8")
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "check.yml").write_text("on: {}\n", encoding="utf-8")
    assert validate(root) == []

    (root / "notes.txt").write_text("stray", encoding="utf-8")
    assert any("unexpected entry" in str(p) for p in validate(root))


def test_cli_check_prints_problems_and_exits_one(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)
    result = subprocess.run(
        [sys.executable, "-m", "bible_readings", "check", "--from", str(root)],
        cwd=str(_PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""

    (root / _READING_DIR / "reading.json").write_bytes(b"{not json")
    failed = subprocess.run(
        [sys.executable, "-m", "bible_readings", "check", "--from", str(root)],
        cwd=str(_PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert failed.returncode == 1
    assert "malformed json" in failed.stdout.lower()


def _base_repo(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "repo"
    root.mkdir()
    make_valid_root(root)
    base = init_git_repo(root)
    return root, base


def test_check_base_fails_for_edited_existing_reading(tmp_path: Path) -> None:
    root, base = _base_repo(tmp_path)
    reading_path = root / _READING_DIR / "reading.json"
    payload = read_json(reading_path)
    payload["english"] = "An edited sentence."
    reading_path.write_text(json.dumps(payload), encoding="utf-8")

    problems = check_against_base(root, base)
    text = "\n".join(str(p) for p in problems).lower()
    assert problems
    assert "modified" in text
    assert "reading.json" in text


def test_check_base_fails_for_deleted_existing_reading(tmp_path: Path) -> None:
    root, base = _base_repo(tmp_path)
    (root / _READING_DIR / "reading.json").unlink()

    problems = check_against_base(root, base)
    text = "\n".join(str(p) for p in problems).lower()
    assert problems
    assert "deleted" in text
    assert "reading.json" in text


def test_check_base_fails_for_changed_path_outside_data(tmp_path: Path) -> None:
    root, base = _base_repo(tmp_path)
    extra_prompt = root / "prompts" / "new-prompt.md"
    extra_prompt.write_text("a new prompt\n", encoding="utf-8")

    problems = check_against_base(root, base)
    text = "\n".join(str(p) for p in problems).lower()
    assert problems
    assert "outside data/" in text
    assert "prompts/new-prompt.md" in text


def test_check_base_fails_for_changed_tracked_recipe(tmp_path: Path) -> None:
    root, base = _base_repo(tmp_path)
    recipe_path = next((root / "recipes").glob("*.json"))
    recipe_path.write_text(
        recipe_path.read_text(encoding="utf-8") + "\n", encoding="utf-8"
    )

    problems = check_against_base(root, base)
    text = "\n".join(str(p) for p in problems).lower()
    assert problems
    assert "outside data/" in text
    assert "recipes/" in text


def test_check_base_fails_for_half_added_reading(tmp_path: Path) -> None:
    root, base = _base_repo(tmp_path)
    half_dir = root / "data" / "5" / "mat-5-4" / "20261217T102031Z-0000beef"
    half_dir.mkdir(parents=True)
    (half_dir / "reading.json").write_text("{}", encoding="utf-8")
    (half_dir / "source.json").write_text("{}", encoding="utf-8")

    problems = check_against_base(root, base)
    text = "\n".join(str(p) for p in problems).lower()
    assert problems
    assert "complete new reading directory" in text


def test_check_base_passes_for_clean_addition(tmp_path: Path) -> None:
    root, base = _base_repo(tmp_path)
    add_reading(root, reading_id="20261217T102031Z-0000beef")

    problems = check_against_base(root, base)
    assert problems == []
    assert validate(root) == []


def test_twenty_branches_merge_in_two_orders_to_the_same_tree(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    prompt_sha = write_prompt(root)
    recipe = make_recipe(prompt_sha256=prompt_sha)
    recipes_dir = root / "recipes"
    recipes_dir.mkdir()
    (recipes_dir / f"{recipe_id(recipe)}.json").write_bytes(
        json_file_bytes(recipe, exclude_none=False)
    )
    base = init_git_repo(root)

    sentence_specs = [("mat-5-4", 5), ("mat-6-9", 6)]
    store = ReadingStore(root)
    for branch_index in range(20):
        git(root, "checkout", "-q", "-b", f"branch-{branch_index:02d}", base)
        for offset, (sentence_id, chapter) in enumerate(sentence_specs):
            reading_id = (
                f"20260101T000000Z-{branch_index * 2 + offset:08x}"
            )
            entry = make_entry(
                root,
                recipe=recipe,
                reading_id=reading_id,
                sentence_id=sentence_id,
                chapter=chapter,
                english=f"Branch {branch_index} reading {offset}.",
            )
            store.add(entry)
        git(root, "add", "data")
        git(root, "commit", "-q", "-m", f"add readings for branch {branch_index}")

    git(root, "checkout", "-q", "main")
    trees: list[str] = []
    for order in (list(range(20)), list(reversed(range(20)))):
        git(root, "reset", "--hard", "-q", base)
        for branch_index in order:
            merged = git(
                root,
                "merge",
                "--no-ff",
                "--no-edit",
                f"branch-{branch_index:02d}",
            )
            assert merged.returncode == 0
        trees.append(git(root, "rev-parse", "HEAD^{tree}").stdout.strip())
        assert validate(root) == []
        assert check_against_base(root, base) == []

    assert trees[0] == trees[1]
    reading_dirs = [
        path
        for path in (root / "data").glob("*/*/*")
        if path.is_dir()
    ]
    assert len(reading_dirs) == 40


def test_validate_fails_for_reading_id_reused_under_another_sentence(
    tmp_path: Path,
) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)

    copy_dir = root / "data" / "5" / "mat-5-5" / _READING_DIR.name
    shutil.copytree(root / _READING_DIR, copy_dir)
    run_path = copy_dir / "run.json"
    payload = read_json(run_path)
    payload["match_key"]["sentence_id"] = "mat-5-5"
    run_path.write_bytes(json_file_bytes(payload))

    problems = validate(root)
    text = "\n".join(str(p) for p in problems).lower()
    assert "duplicate reading id" in text, text
    assert str(copy_dir).lower() in text
    assert str(root / _READING_DIR).lower() in text


def test_validate_fails_for_zero_padded_chapter_directory(tmp_path: Path) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)
    (root / "data" / "5").rename(root / "data" / "05")

    problems = validate(root)
    text = "\n".join(str(p) for p in problems).lower()
    assert "no leading zero" in text, text


def test_validate_skips_readme_only_when_it_is_a_regular_file(
    tmp_path: Path,
) -> None:
    root = tmp_path / "readings"
    make_valid_root(root)
    (root / "README.md").mkdir()

    assert any("unexpected entry" in str(p) for p in validate(root))


def test_check_base_ignores_newer_readings_on_the_base(tmp_path: Path) -> None:
    root, _base = _base_repo(tmp_path)
    git(root, "checkout", "-q", "-b", "pr")
    git(root, "checkout", "-q", "main")
    add_reading(root, reading_id="20261217T102031Z-0000abce")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "newer reading on main")
    git(root, "checkout", "-q", "pr")

    assert check_against_base(root, "main") == []

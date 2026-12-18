"""Prompt delivery on stdin for the worktree spawner (plan §4A P10, P11).

The prompt can exceed the per-argv limit once red letters are correct
(chapter 5 is ~295 KB). These tests spawn a real fake CLI executable, so
the OS argv limits are real, and assert the prompt arrives on stdin and
never in argv.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from api.claude.schemas import (
    ChapterBundle,
    ChapterMeta,
    ChapterNarrativeSentence,
    ChapterRedLetterCandidate,
    ChapterRedLetterSentence,
    SentenceMeta,
    SourceBundle,
    StylePrompt,
)
from api.claude.worktree import (
    ClaudeCodeWorktreeSpawner,
    WorktreeGenerationError,
    _build_chapter_input_text,
    _build_input_text,
)


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "README").write_text("initial", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(
        ["git", "commit", "-q", "-m", "init", "--no-gpg-sign"],
        cwd=repo,
        check=True,
        env={**os.environ, "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"},
    )
    return repo


def _write_cli(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    path.chmod(0o755)
    return path


def _chapter_prompt() -> StylePrompt:
    return StylePrompt(
        name="chapter-summary",
        version="chapter-summary-v1",
        description="stub chapter summary prompt",
        requires_greek=False,
        compatible_source_sets=[],
        body="Summarise the chapter from the bundle.",
        output_format="json",
        wants_chapter_input=True,
        compatible_run_scopes=["chapter_summary"],
    )


def _sentence_prompt() -> StylePrompt:
    return StylePrompt(
        name="literal",
        version="literal-v1",
        description="stub literal prompt",
        requires_greek=True,
        compatible_source_sets=["BOTH_GREEK"],
        body="Translate the sentence.",
        output_format="text",
    )


def _large_chapter_bundle() -> ChapterBundle:
    padding = "x" * 220_000
    return ChapterBundle(
        chapter=5,
        fixture_version="fv",
        prompt_version="chapter-summary-v1",
        narrative_text=[
            ChapterNarrativeSentence(
                sentence_id="mat-5-4",
                verse_range="5:3",
                text_sblgnt="μακάριοι οἱ πτωχοὶ",
                text_bsb="Blessed are the poor",
                is_red_letter=True,
            )
        ],
        red_letter_candidates=[
            ChapterRedLetterSentence(
                sentence_id="mat-5-4",
                verse_range="5:3",
                candidates=[
                    ChapterRedLetterCandidate(
                        candidate_id=7,
                        style_prompt_version="first-century-jewish-v1",
                        model="claude-opus-4-7+xhigh",
                        is_top_ranked=False,
                        english=padding,
                    )
                ],
            )
        ],
    )


def _sentence_bundle() -> SourceBundle:
    return SourceBundle(
        sentence_id="mat-5-4",
        source_set_id="BOTH_GREEK",
        fixture_version="fv",
        prompt_version="literal-v1",
        sblgnt="μακάριοι οἱ πτωχοί",
        verse_range="5:3",
    )


def _sentence_meta() -> SentenceMeta:
    return SentenceMeta(
        sentence_id="mat-5-4",
        chapter=5,
        start_verse=3,
        end_verse=3,
        verse_range="5:3",
    )


def _recording_cli(path: Path, record_dir: Path) -> Path:
    record_dir.mkdir(parents=True, exist_ok=True)
    return _write_cli(
        path,
        f"""
import json, pathlib, sys
if "--version" in sys.argv:
    print("2.1.126 (Claude Code)")
    sys.exit(0)
record = pathlib.Path({str(record_dir)!r})
(record / "argv.json").write_text(json.dumps(sys.argv[1:]))
data = sys.stdin.buffer.read()
(record / "stdin.bin").write_bytes(data)
sys.stdout.write(json.dumps({{
    "summary": "ok",
    "candidate_ids_consulted": [],
    "entrypoint": "fake-cli",
}}))
""",
    )


def test_large_chapter_bundle_is_delivered_on_stdin_not_argv(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    record_dir = tmp_path / "record"
    cli = _recording_cli(tmp_path / "fake-claude", record_dir)
    spawner = ClaudeCodeWorktreeSpawner(
        repo_root=repo,
        worktree_base_dir=repo / "data" / "worktrees",
        claude_cli_path=str(cli),
    )
    prompt = _chapter_prompt()
    bundle = _large_chapter_bundle()
    chapter_meta = ChapterMeta(chapter=5)
    expected_input = _build_chapter_input_text(
        prompt=prompt, bundle=bundle, chapter_meta=chapter_meta
    )
    assert len(expected_input.encode("utf-8")) > 200_000

    result = asyncio.run(
        spawner.generate_chapter(
            run_id="run-stdin-large",
            ordinal=1,
            prompt=prompt,
            bundle=bundle,
            chapter_meta=chapter_meta,
            timeout_seconds=30,
            model="claude-opus-4-7",
            effort="xhigh",
        )
    )
    assert result.parsed_candidate["entrypoint"] == "fake-cli"

    argv = json.loads((record_dir / "argv.json").read_text(encoding="utf-8"))
    delivered = (record_dir / "stdin.bin").read_bytes().decode("utf-8")
    assert delivered == expected_input
    assert len(delivered.encode("utf-8")) > 200_000
    assert all(len(arg) < 10_000 for arg in argv), "prompt must not be in argv"
    assert all("x" * 1000 not in arg for arg in argv)
    assert "-p" in argv
    assert "--model" in argv and argv[argv.index("--model") + 1] == "claude-opus-4-7"
    assert "--effort" in argv and argv[argv.index("--effort") + 1] == "xhigh"


def test_per_sentence_prompt_is_delivered_on_stdin(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    record_dir = tmp_path / "record"
    cli = _recording_cli(tmp_path / "fake-claude", record_dir)
    spawner = ClaudeCodeWorktreeSpawner(
        repo_root=repo,
        worktree_base_dir=repo / "data" / "worktrees",
        claude_cli_path=str(cli),
    )
    prompt = _sentence_prompt()
    bundle = _sentence_bundle()
    meta = _sentence_meta()
    expected_input = _build_input_text(
        prompt=prompt, bundle=bundle, sentence_meta=meta
    )

    result = asyncio.run(
        spawner.generate(
            run_id="run-stdin-sentence",
            ordinal=1,
            prompt=prompt,
            bundle=bundle,
            sentence_meta=meta,
            timeout_seconds=30,
            model="claude-opus-4-7",
            effort="xhigh",
        )
    )
    assert result.raw_output is not None
    argv = json.loads((record_dir / "argv.json").read_text(encoding="utf-8"))
    assert (record_dir / "stdin.bin").read_bytes().decode("utf-8") == expected_input
    assert all("Translate the sentence." not in arg for arg in argv)


def test_cli_rejecting_stdin_fails_internal_with_stderr(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    cli = _write_cli(
        tmp_path / "reject-claude",
        """
import sys
sys.stderr.write("stdin rejected: prompt not accepted\\n")
sys.exit(2)
""",
    )
    spawner = ClaudeCodeWorktreeSpawner(
        repo_root=repo,
        worktree_base_dir=repo / "data" / "worktrees",
        claude_cli_path=str(cli),
    )
    prompt = _chapter_prompt()
    bundle = _large_chapter_bundle()

    with pytest.raises(WorktreeGenerationError) as exc_info:
        asyncio.run(
            spawner.generate_chapter(
                run_id="run-stdin-reject",
                ordinal=1,
                prompt=prompt,
                bundle=bundle,
                chapter_meta=ChapterMeta(chapter=5),
                timeout_seconds=30,
                model="claude-opus-4-7",
                effort="xhigh",
            )
        )
    assert exc_info.value.code == "internal"
    assert "stdin rejected: prompt not accepted" in exc_info.value.message

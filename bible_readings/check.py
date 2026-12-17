"""Git working-tree check for additions-only reading changes."""
from __future__ import annotations

import subprocess
from pathlib import Path

from bible_readings.store import READING_FILES
from bible_readings.validate import Problem


def _git(root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _changed_paths(root: Path, base: str) -> tuple[dict[str, str], list[Problem]]:
    problems: list[Problem] = []
    diff = _git(root, ["diff", "--name-status", "--no-renames", base])
    if diff.returncode != 0:
        problems.append(
            Problem(
                root,
                f"git diff against {base!r} failed: {diff.stderr.strip()}",
            )
        )
        return {}, problems
    statuses: dict[str, str] = {}
    for line in diff.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\t", 1)
        if len(parts) != 2:
            problems.append(
                Problem(root, f"unparseable git diff line: {line!r}")
            )
            continue
        status, path = parts[0].strip(), parts[1].strip()
        statuses[path] = status

    untracked = _git(root, ["ls-files", "--others", "--exclude-standard"])
    if untracked.returncode != 0:
        problems.append(
            Problem(
                root,
                "git ls-files for untracked files failed: "
                f"{untracked.stderr.strip()}",
            )
        )
        return statuses, problems
    for line in untracked.stdout.splitlines():
        path = line.strip()
        if path and path not in statuses:
            statuses[path] = "A"
    return statuses, problems


def check_against_base(root: Path | str, base: str) -> list[Problem]:
    root_path = Path(root)
    problems: list[Problem] = []
    if not root_path.exists() or not root_path.is_dir():
        return [Problem(root_path, "root directory does not exist")]

    # Compare with the fork point, so a branch behind its base doesn't see the
    # base's newer readings as deletions.
    merge_base = _git(root_path, ["merge-base", base, "HEAD"])
    if merge_base.returncode != 0:
        return [
            Problem(
                root_path,
                f"git merge-base {base!r} HEAD failed: "
                f"{merge_base.stderr.strip()}",
            )
        ]
    base = merge_base.stdout.strip()

    statuses, git_problems = _changed_paths(root_path, base)
    problems.extend(git_problems)

    added_by_dir: dict[str, set[str]] = {}
    for path, status in sorted(statuses.items()):
        if not path.startswith("data/"):
            problems.append(
                Problem(
                    root_path,
                    f"changed path outside data/: {path} ({status})",
                )
            )
            continue
        if status != "A":
            action = "deleted" if status.startswith("D") else "modified"
            problems.append(
                Problem(
                    root_path,
                    f"{action} existing file under data/: {path} ({status})",
                )
            )
            continue
        parts = path.split("/")
        if len(parts) != 5:
            problems.append(
                Problem(
                    root_path,
                    "added file is not part of a complete new reading "
                    f"directory: {path}",
                )
            )
            continue
        _data, _chapter, _sentence_id, _reading_id, filename = parts
        if filename not in READING_FILES:
            problems.append(
                Problem(
                    root_path,
                    "added file is not part of a reading directory: "
                    f"{path}",
                )
            )
            continue
        reading_dir = "/".join(parts[:4])
        added_by_dir.setdefault(reading_dir, set()).add(filename)

    for reading_dir, files in sorted(added_by_dir.items()):
        missing = set(READING_FILES) - files
        if missing:
            problems.append(
                Problem(
                    root_path,
                    "added files do not form a complete new reading "
                    f"directory: {reading_dir} (missing "
                    f"{', '.join(sorted(missing))})",
                )
            )
            continue
        base_tree = _git(
            root_path, ["ls-tree", "-r", "--name-only", base, "--", reading_dir]
        )
        if base_tree.returncode != 0:
            problems.append(
                Problem(
                    root_path,
                    f"git ls-tree against {base!r} failed: "
                    f"{base_tree.stderr.strip()}",
                )
            )
            continue
        if base_tree.stdout.strip():
            problems.append(
                Problem(
                    root_path,
                    "added file inside existing reading directory: "
                    f"{reading_dir}",
                )
            )
    return problems

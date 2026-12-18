"""Copy the listener prompts and recipes into a readings root."""
from __future__ import annotations

from pathlib import Path

from bible_readings.run.errors import SetupError
from bible_readings.store import ReadingStoreError, ensure_immutable_file

SEED_DIR = Path(__file__).resolve().parent / "seed"


def seed_root(root: Path) -> list[str]:
    """Add the files that are missing; refuse if any differs. Returns them."""
    if not root.is_dir():
        raise SetupError(f"{root} is not a directory")
    # Prompts first: a recipe names its prompt.
    sources = [
        *sorted((SEED_DIR / "prompts").glob("*.md")),
        *sorted((SEED_DIR / "recipes").glob("*.json")),
    ]
    targets = {
        source: root / source.relative_to(SEED_DIR) for source in sources
    }
    # Look at all of them before writing any.
    for source, target in targets.items():
        if (target.exists() or target.is_symlink()) and (
            target.is_symlink()
            or not target.is_file()
            or target.read_bytes() != source.read_bytes()
        ):
            raise SetupError(f"{target} exists and differs; nothing was written")
    try:
        return [
            str(target.relative_to(root))
            for source, target in targets.items()
            if ensure_immutable_file(target, source.read_bytes())
        ]
    except ReadingStoreError as exc:
        raise SetupError(str(exc)) from exc

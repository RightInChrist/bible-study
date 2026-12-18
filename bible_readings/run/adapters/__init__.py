"""The harnesses the runner can start, by the name a recipe gives them."""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable, Mapping

from bible_readings.run.adapters.base import HarnessAdapter
from bible_readings.run.adapters.claude_code import ClaudeCodeAdapter
from bible_readings.run.adapters.opencode import OpenCodeAdapter
from bible_readings.run.errors import SetupError

# The key's entry in the harness auth file. Both harnesses use the Go plan.
KEY_PROVIDER = "opencode-go"


def _binary(environ: Mapping[str, str], variable: str, program: str) -> Path:
    found = environ.get(variable) or shutil.which(program)
    if not found:
        raise SetupError(f"{program} is not on the PATH: set {variable}")
    return Path(found).resolve()


def real_adapters(
    environ: Mapping[str, str],
) -> dict[str, Callable[[], HarnessAdapter]]:
    """READINGS_OPENCODE_BIN and READINGS_CLAUDE_BIN override the PATH."""
    return {
        "opencode": lambda: OpenCodeAdapter(
            _binary(environ, "READINGS_OPENCODE_BIN", "opencode")
        ),
        "claude-code": lambda: ClaudeCodeAdapter(
            _binary(environ, "READINGS_CLAUDE_BIN", "claude")
        ),
    }

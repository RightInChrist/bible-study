"""The provider key: loaded from configuration, hidden everywhere else."""
from __future__ import annotations

import json
import traceback
from pathlib import Path

import pytest

from api.tests.run_support import SENTINEL
from bible_readings.run.credential import (
    Credential,
    CredentialError,
    load_credential,
)


def test_reads_only_the_named_providers_key(tmp_path: Path) -> None:
    auth = tmp_path / "auth.json"
    auth.write_text(json.dumps({
        "other": {"type": "api", "key": "sk-other-key"},
        "opencode-go": {"type": "api", "key": SENTINEL},
    }))
    assert load_credential("opencode-go", auth, None).reveal() == SENTINEL


def test_reads_the_named_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MY_PROVIDER_KEY", SENTINEL)
    credential = load_credential("opencode-go", None, "MY_PROVIDER_KEY")
    assert credential.reveal() == SENTINEL


def test_never_shows_the_key() -> None:
    credential = Credential(SENTINEL)
    assert SENTINEL not in f"{credential!r} {credential!s}"
    with pytest.raises(TypeError):
        json.dumps(credential)


def test_finds_and_redacts_the_key() -> None:
    credential = Credential(SENTINEL)
    data = f"before {SENTINEL} after".encode()
    assert credential.appears_in(data)
    assert credential.redact(data) == b"before [redacted key] after"
    assert not credential.appears_in(b"nothing here")


@pytest.mark.parametrize("content", [
    SENTINEL, f'{{"opencode-go": "{SENTINEL}"', f'["{SENTINEL}"]',
    f'{{"opencode-go": "{SENTINEL}"}}', f'{{"other": {{"key": "{SENTINEL}"}}}}',
    '{"opencode-go": {"key": ""}}', '{"opencode-go": {"key": "a\\nb-long-enough"}}',
])
def test_a_bad_auth_file_is_refused_without_quoting_it(
    tmp_path: Path, content: str
) -> None:
    auth = tmp_path / "auth.json"
    auth.write_text(content)
    with pytest.raises(CredentialError) as caught:
        load_credential("opencode-go", auth, None)
    shown = "".join(traceback.format_exception(caught.value))
    assert SENTINEL not in shown


def test_needs_exactly_one_source(tmp_path: Path) -> None:
    with pytest.raises(CredentialError, match="READINGS_AUTH_FILE"):
        load_credential("opencode-go", None, None)
    with pytest.raises(CredentialError, match="one"):
        load_credential("opencode-go", tmp_path / "a.json", "NAME")
    with pytest.raises(CredentialError, match="UNSET_NAME"):
        load_credential("opencode-go", None, "UNSET_NAME")

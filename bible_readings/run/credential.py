"""The provider key: where it comes from, and keeping it out of everything."""
from __future__ import annotations

import json
import os
from pathlib import Path

_MIN_LENGTH = 8
_REDACTED = b"[redacted key]"


class CredentialError(Exception):
    """No usable key. Messages name the source, never its contents."""


class Credential:
    """Holds the key. Nothing but :meth:`reveal` gives it back."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def __repr__(self) -> str:
        return "Credential(<hidden>)"

    def reveal(self) -> str:
        """For the sandbox's environment only."""
        return self._value

    def appears_in(self, data: bytes) -> bool:
        return self._value.encode("utf-8") in data

    def redact(self, data: bytes) -> bytes:
        return data.replace(self._value.encode("utf-8"), _REDACTED)


def _key_from_file(path: Path, provider: str) -> object:
    # `from None` throughout: a JSON error carries the whole document.
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise CredentialError(
            f"cannot read the auth file {path}: {exc.strerror}"
        ) from None
    except ValueError:
        raise CredentialError(f"the auth file {path} is not JSON") from None
    entry = parsed.get(provider) if isinstance(parsed, dict) else None
    return entry.get("key") if isinstance(entry, dict) else None


def load_credential(
    provider: str, auth_file: Path | None, auth_env: str | None
) -> Credential:
    """Read ``provider``'s key from a harness auth file or a named variable."""
    if auth_file is not None and auth_env is not None:
        raise CredentialError("give one of an auth file and an auth variable")
    if auth_file is not None:
        value = _key_from_file(auth_file, provider)
        source = f"{provider!r} in the auth file {auth_file}"
    elif auth_env is not None:
        value = os.environ.get(auth_env)
        source = f"the environment variable {auth_env}"
    else:
        raise CredentialError(
            "no provider key is configured: set READINGS_AUTH_FILE to the "
            "harness's auth file, or READINGS_AUTH_ENV to a variable's name"
        )
    if (
        not isinstance(value, str)
        or len(value) < _MIN_LENGTH
        or not value.isascii()
        or not value.isprintable()
    ):
        raise CredentialError(f"no usable key at {source}")
    return Credential(value)

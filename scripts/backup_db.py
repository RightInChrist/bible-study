"""``make backup`` entry point — write a manual backup of the live DB."""
from __future__ import annotations

from api.db.backup import backup_now
from api.settings import get_settings


def main() -> int:
    settings = get_settings()
    path = backup_now(settings.database_path_absolute, "manual")
    print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

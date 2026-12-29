"""Keep 14 successful daily snapshots. Never remove the only copy or pre-import backups."""

from datetime import UTC, datetime
from .db import Store
from .settings import Settings


def main():
    s = Store(Settings.env().data)
    s.init()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    target = s.data / "backups"
    s.backup(target / ("daily-" + stamp + ".sqlite3"))
    for old in sorted(target.glob("daily-*.sqlite3"), reverse=True)[14:]:
        if old.is_file() and not old.is_symlink():
            old.unlink()


if __name__ == "__main__":
    main()

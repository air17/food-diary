#!/usr/bin/env python3
"""Restore ONLY during gated rollback, as portion, while its web process is stopped."""

import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from datetime import datetime, UTC


def restore_into(base, backup, gate):
    base = Path(base).resolve()
    backup = Path(backup).resolve()
    if not backup.is_relative_to(base / "backups") or not backup.is_file():
        raise RuntimeError("Backup is outside backup directory")
    if not Path(gate).exists():
        raise RuntimeError("Maintenance gate missing")
    fd, dst = tempfile.mkstemp(dir=base, prefix=".restored-", suffix=".sqlite3")
    os.close(fd)
    os.chmod(dst, 0o600)
    with sqlite3.connect(f"{backup.as_uri()}?mode=ro", uri=True) as src, sqlite3.connect(dst) as target:
        if src.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity failure")
        src.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Restore integrity failure")
    old = base / "failed-upgrades" / datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    old.mkdir(parents=True, mode=0o700)
    for name in ("diary.sqlite3", "diary.sqlite3-wal", "diary.sqlite3-shm"):
        cur = base / name
        if cur.exists():
            os.replace(cur, old / name)
    os.replace(dst, base / "diary.sqlite3")
    print("Previous database restored")


if __name__ == "__main__":
    restore_into("/var/lib/portion", sys.argv[1], "/run/portion-maintenance")

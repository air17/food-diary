"""Local-only administration. No public import, reset or account-claim endpoint."""

import argparse
import getpass
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from .db import Conflict, Missing, Store, export_pack, import_pack
from .models import Transfer
from .security import password_set, invite
from .settings import Settings


def parser():
    p = argparse.ArgumentParser(prog="python -m portion.admin")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("password")
    sub.add_parser("invite")
    sub.add_parser("revoke-all")
    i = sub.add_parser("import")
    i.add_argument("path", type=Path)
    i.add_argument("--apply", action="store_true")
    e = sub.add_parser("export")
    e.add_argument("path", type=Path)
    b = sub.add_parser("backup")
    b.add_argument("path", type=Path, nargs="?")
    sub.add_parser("check")
    return p


def main(argv=None):
    a = parser().parse_args(argv)
    s = Store(Settings.env().data)
    s.init()
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    if a.cmd == "invite":
        with s.open(write=True) as c:
            code = invite(c)
        print(Settings.env().origin + "/#device=" + code)
    elif a.cmd == "revoke-all":
        with s.open(write=True) as c:
            c.execute("DELETE FROM invites")
            c.execute("DELETE FROM sessions")
    elif a.cmd == "password":
        first = getpass.getpass("Новый пароль (от 12 символов): ")
        if first != getpass.getpass("Повтори пароль: "):
            raise ValueError("Пароли не совпали")
        with s.open(write=True) as c:
            password_set(c, first)
        print("Пароль сохранён. Другие сеансы завершены.")
    elif a.cmd == "import":
        if a.path.stat().st_size > 128 * 1024 * 1024:
            raise ValueError("Файл слишком большой; разбей на сверенные части.")
        try:
            pack = Transfer.model_validate_json(a.path.read_bytes())
        except ValidationError as e:
            # ValidationError text can include private source values.
            first = e.errors(include_input=False, include_url=False)[0]
            raise ValueError(f"Недопустимый формат: {first['loc']}: {first['type']}") from None
        if a.apply:
            s.backup(s.data / "backups" / f"pre-import-{stamp}.sqlite3")
        print(
            json.dumps(
                {"applied": bool(a.apply), "counts": import_pack(s, pack, a.apply)}, ensure_ascii=False
            )
        )
    elif a.cmd == "export":
        with s.open() as c:
            v = export_pack(c)
        f = os.open(a.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(f, "w", encoding="utf-8") as out:
            json.dump(v, out, ensure_ascii=False, indent=2)
        print("Экспорт создан, не загружай его в репозиторий.")
    elif a.cmd == "backup":
        print(s.backup(a.path or s.data / "backups" / f"portion-{stamp}.sqlite3"))
    elif a.cmd == "check":
        with s.open() as c:
            ok = (
                c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                and not c.execute("PRAGMA foreign_key_check").fetchone()
            )
            if not ok:
                raise ValueError("Целостность базы не подтверждена")
            print("ok; entries:", c.execute("SELECT COUNT(*) FROM entries WHERE removed=0").fetchone()[0])
    else:
        print("База готова.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, Conflict, Missing, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

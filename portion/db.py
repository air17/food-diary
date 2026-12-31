"""One local SQLite database. Immutable nutrient snapshots; totals are derived, never written twice."""

from collections import defaultdict
import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import fiber
from .totals import backfill_bases, effective, write_summary_base
from .daytime import actual_date, verify_occurrence
from .models import (
    ARCHIVE_ONLY,
    CORE_NUTRIENTS,
    NAMES,
    TRACKED,
    Entry,
    Food,
    Profile,
    Transfer,
    tracked_view,
)


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def enc(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def dec(x):
    return json.loads(x)


def dto(x):
    return x.model_dump(mode="json")


def scalar(v):
    return round(float(v), 5)


def ratio(vals, qty, base):
    return {
        k: None
        if vals.get(k) is None
        else scalar(Decimal(str(vals[k])) * Decimal(str(qty)) / Decimal(str(base)))
        for k in NAMES
    }


def tokenhash(v):
    return hashlib.sha256(v.encode()).hexdigest()


class Conflict(ValueError):
    pass


class Missing(ValueError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS foods(id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS plan_items(id TEXT PRIMARY KEY, day TEXT NOT NULL, doc TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS plan_day ON plan_items(day);
CREATE TABLE IF NOT EXISTS entries(id TEXT PRIMARY KEY, day TEXT NOT NULL, food TEXT NOT NULL REFERENCES foods(id), doc TEXT NOT NULL,
 rev INTEGER NOT NULL DEFAULT 1, removed INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS entries_day ON entries(day,removed);
CREATE TABLE IF NOT EXISTS summaries(day TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS summary_bases(day TEXT PRIMARY KEY REFERENCES summaries(day), doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS review(id TEXT PRIMARY KEY, doc TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS review_flags(id TEXT PRIMARY KEY REFERENCES review(id), checked INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS invites(digest TEXT PRIMARY KEY, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, csrf TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, req_key TEXT NOT NULL UNIQUE, day TEXT NOT NULL, text TEXT NOT NULL, reply_to TEXT, state TEXT NOT NULL,
 plan TEXT, ctx TEXT, result TEXT, error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS jobs_state ON jobs(state,created);
CREATE INDEX IF NOT EXISTS jobs_reply ON jobs(reply_to);
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, at TEXT NOT NULL, action TEXT NOT NULL, entry TEXT, before TEXT, after TEXT, job TEXT);
PRAGMA user_version=1;
"""


class Store:
    def __init__(self, data):
        self.data = Path(data)
        self.path = self.data / "diary.sqlite3"

    def init(self):
        self.data.mkdir(parents=True, mode=0o700, exist_ok=True)
        with self.open() as c:
            ver = c.execute("PRAGMA user_version").fetchone()[0]
            if ver > 1:
                raise RuntimeError("Database is newer than this app. Restore compatible release.")
            c.execute("PRAGMA journal_mode=WAL")
            from .reminders import SCHEMA as reminder_schema

            c.executescript(SCHEMA + fiber.SCHEMA + reminder_schema)
            c.execute("BEGIN IMMEDIATE")
            backfill_bases(c)
            c.execute("INSERT OR IGNORE INTO meta VALUES('profile',?)", (enc(dto(Profile())),))
            c.execute("INSERT OR IGNORE INTO meta VALUES('instance',?)", (uuid4().hex,))
        os.chmod(self.path, 0o600)

    @contextmanager
    def open(self, write=False):
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        try:
            c.execute("PRAGMA foreign_keys=ON")
            # A single read transaction also gives exports a consistent snapshot.
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
            if c.in_transaction:
                c.commit()
        except BaseException:
            if c.in_transaction:
                c.rollback()
            raise
        finally:
            c.close()

    def backup(self, dest):
        p = Path(dest)
        if p.exists():
            raise ValueError("Резервная копия с таким именем уже есть")
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(fd)
        try:
            with self.open() as c:
                b = sqlite3.connect(p)
                try:
                    c.backup(b)
                    if b.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                        raise ValueError("Backup integrity failed")
                finally:
                    b.close()
        except BaseException:
            p.unlink(missing_ok=True)
            raise
        return p


def read_profile(c):
    # Apply new optional-goal defaults to a v1 profile without overwriting explicit nulls.
    return dto(Profile.model_validate_json(c.execute("SELECT v FROM meta WHERE k='profile'").fetchone()[0]))


def getfood(c, fid):
    row = c.execute("SELECT doc FROM foods WHERE id=?", (fid,)).fetchone()
    if not row:
        raise Missing("Продукт не найден")
    return dec(row[0])


def food_doc(food):
    # v1 stores had no archive field. Preserve their exact representation/ETag when active.
    doc = dto(food)
    if not doc["archived"]:
        del doc["archived"]
    return doc


def food_needs_review(f):
    return bool(
        f.get("archived")
        or any(f["nutrients"].get(k) is None for k in CORE_NUTRIENTS)
        or any(f["nutrients"].get(k) is not None for k in f.get("estimated", []) if k in TRACKED)
    )


def active_food(c, fid):
    f = getfood(c, fid)
    if f.get("archived"):
        raise Conflict("Карточка в архиве. Сначала уточни её и верни в каталог.")
    return f


def foods(c, *, include_archived=True):
    match = "" if include_archived else "WHERE COALESCE(json_extract(doc, '$.archived'),0)=0"
    return [
        dec(r[0])
        for r in c.execute(
            f"SELECT doc FROM foods {match} ORDER BY json_extract(doc,'$.name') COLLATE NOCASE"
        )
    ]


def raw_entry(c, e):
    return render_entry(e, getfood(c, e.food_id), e.timezone or read_profile(c)["timezone"])


def render_entry(e, f, timezone):
    """Freeze a portion using its source catalog and timezone, not later edits."""
    payload = dto(e)
    payload["name"] = f["name"]
    payload["unit"] = f["unit"]
    payload["timezone"] = e.timezone or timezone
    try:
        ZoneInfo(payload["timezone"])
        verify_occurrence(e.day, e.calendar_day, e.local_time, payload["timezone"], e.occurred_at)
    except (ValueError, OverflowError, ZoneInfoNotFoundError) as err:
        raise Conflict("Проверь день, время и часовой пояс записи") from err
    payload["nutrients"] = (
        dto(e.nutrients) if e.nutrients else ratio(f["nutrients"], e.quantity, f["base_qty"])
    )
    payload["estimated"] = list(dict.fromkeys(e.estimated if e.estimated is not None else f["estimated"]))
    return payload


def getentry(c, eid, allow_removed=False):
    row = c.execute("SELECT doc,rev,removed FROM entries WHERE id=?", (eid,)).fetchone()
    if not row or (row["removed"] and not allow_removed):
        raise Missing("Запись не найдена")
    return {**dec(row["doc"]), "revision": row["rev"], "removed": bool(row["removed"])}


def audit(c, action, eid, prior, after, job=None):
    c.execute(
        "INSERT INTO audit(at,action,entry,before,after,job) VALUES(?,?,?,?,?,?)",
        (now(), action, eid, enc(prior) if prior else None, enc(after) if after else None, job),
    )


def learn_serving(c, fid, quantity):
    """Remember confirmed custom gram/millilitre amounts, not hypothetical meals."""
    food = getfood(c, fid)
    if food.get("archived") or food["unit"] not in ("g", "ml"):
        return
    amount = scalar(quantity)
    if amount <= 0:
        return
    servings = food.setdefault("servings", [])
    if (not servings and scalar(food["base_qty"]) == amount) or any(
        scalar(s["quantity"]) == amount for s in servings
    ):
        return
    # Keep manual portions unconditionally. Only learned history may rotate
    # when the existing 30-option bound is reached.
    if len(servings) >= 30:
        oldest = next((i for i, s in enumerate(servings) if s.get("learned")), None)
        if oldest is None:
            return
        servings.pop(oldest)
    unit = {"g": "г", "ml": "мл"}[food["unit"]]
    servings.append({"name": f"{amount:g} {unit}", "quantity": amount, "learned": True})
    c.execute("UPDATE foods SET doc=? WHERE id=?", (enc(food), fid))


def add_entry(c, e, job=None, *, from_archive=False):
    obj = raw_entry(c, e)
    eid = e.external_id
    row = c.execute("SELECT doc,removed FROM entries WHERE id=?", (eid,)).fetchone()
    # New servings no longer infer retired metrics from old cards. Import and
    # explicitly supplied legacy snapshots keep the original historical basis.
    deriving = not from_archive and e.nutrients is None
    if row:
        prior = dec(row["doc"])
        same = tracked_view(prior) == tracked_view(obj) if deriving else prior == obj
        if not row["removed"] and same:
            return False
        raise Conflict(f"Конфликт существующей записи: {eid}")
    if deriving:
        obj["nutrients"].update(dict.fromkeys(ARCHIVE_ONLY))
        obj["estimated"] = [k for k in obj["estimated"] if k in TRACKED]
    c.execute(
        "INSERT INTO entries(id,day,food,doc) VALUES(?,?,?,?)", (eid, obj["day"], e.food_id, enc(obj))
    )
    audit(c, "add", eid, None, obj, job)
    if not from_archive and e.status == "confirmed":
        learn_serving(c, e.food_id, e.quantity)
    return True


def edit_entry(c, eid, edit, job=None):
    prev = getentry(c, eid)
    if prev["revision"] != edit.revision:
        raise Conflict("Запись уже изменилась. Обнови страницу.")
    obj = {k: v for k, v in prev.items() if k not in ("revision", "removed")}
    obj.update(
        quantity=edit.quantity,
        day=edit.day.isoformat(),
        meal=edit.meal,
        status=edit.status,
        note=edit.note,
        local_time=edit.local_time,
    )
    changed_clock = prev["day"] != obj["day"] or prev.get("local_time") != edit.local_time
    if "calendar_day" in edit.model_fields_set or "occurred_at" in edit.model_fields_set or changed_clock:
        # Existing v1 items stay byte-for-byte unchanged on unrelated edits. New
        # clients send explicit occurrence data; old clients updating a new row
        # can still change its day/time without retaining an obsolete instant.
        civil = edit.calendar_day
        if civil is None and "calendar_day" not in edit.model_fields_set and prev.get("calendar_day"):
            civil = actual_date(edit.day, edit.local_time)
        if civil:
            obj["calendar_day"] = civil.isoformat()
        else:
            obj.pop("calendar_day", None)
        # Stating the same civil date explicitly (e.g. correcting quantity) is
        # not a new moment, especially during the second occurrence of a DST hour.
        if (
            changed_clock
            or prev.get("calendar_day") != obj.get("calendar_day")
            or "occurred_at" in edit.model_fields_set
        ):
            obj.pop("occurred_at", None)
            if edit.occurred_at:
                obj["occurred_at"] = dto(edit)["occurred_at"]
        stamp = datetime.fromisoformat(obj["occurred_at"]) if obj.get("occurred_at") else None
        try:
            verify_occurrence(edit.day, civil, edit.local_time, obj["timezone"], stamp)
        except (ValueError, OverflowError) as err:
            raise Conflict("Проверь день и время записи") from err
    obj["nutrients"] = ratio(prev["nutrients"], edit.quantity, prev["quantity"])
    c.execute("UPDATE entries SET doc=?,day=?,rev=rev+1 WHERE id=?", (enc(obj), obj["day"], eid))
    audit(c, "edit", eid, prev, obj, job)
    if edit.status == "confirmed" and (prev["quantity"] != edit.quantity or prev["status"] != "confirmed"):
        learn_serving(c, prev["food_id"], edit.quantity)


def remove_entry(c, eid, rev, job=None):
    prev = getentry(c, eid)
    if prev["revision"] != rev:
        raise Conflict("Запись уже изменилась. Обнови страницу.")
    c.execute("UPDATE entries SET removed=1,rev=rev+1 WHERE id=?", (eid,))
    audit(c, "remove", eid, prev, None, job)


def day(c, day_key, with_entries=True, *, extra_rows=()):
    rows = [
        {**dec(r[0]), "revision": r[1]}
        for r in c.execute(
            "SELECT doc,rev FROM entries WHERE day=? AND removed=0 ORDER BY rowid", (day_key,)
        )
    ]

    rows.extend(extra_rows)

    def total_items(confirmed):
        items = [r for r in rows if (r["status"] == "confirmed") == confirmed]
        ans = {}
        for k in NAMES:
            vals = [r["nutrients"].get(k) for r in items]
            known = [v for v in vals if v is not None]
            ans[k] = {
                "value": scalar(sum(Decimal(str(v)) for v in known)) if known else None,
                "estimated": any(k in r.get("estimated", []) for r in items),
                "missing": sum(v is None for v in vals),
            }
        return ans

    rs = c.execute(
        "SELECT s.doc,b.doc FROM summaries s LEFT JOIN summary_bases b USING(day) WHERE day=?", (day_key,)
    ).fetchone()
    ref = dec(rs[0]) if rs else None
    confirmed = total_items(True)
    initial = dec(rs[1]) if rs and rs[1] else None
    totals = effective(confirmed, rows, ref, initial)
    correction = fiber.adjust(c, day_key, rows, ref, initial, totals)
    return {
        "day": day_key,
        "entries": rows if with_entries else [],
        "count": len(rows),
        "confirmed": confirmed,
        "fiber_adjustment": correction,
        "totals": totals,
        "assumed": total_items(False),
        "reference": ref,
    }


def series(c, end, days):
    stop = date.fromisoformat(end)
    return [day(c, (stop - timedelta(days=i)).isoformat(), False) for i in reversed(range(days))]


def put_unique(c, table, key, col, obj):
    row = c.execute(f"SELECT doc FROM {table} WHERE {key}=?", (col,)).fetchone()
    if row and dec(row[0]) != obj:
        raise Conflict(f"Конфликт {table}: {col}")
    if row:
        return False
    c.execute(f"INSERT INTO {table}({key},doc) VALUES(?,?)", (col, enc(obj)))
    return True


def import_pack(store: Store, pack: Transfer, apply=False):
    counts = {k: {"new": 0, "same": 0} for k in ("foods", "entries", "summaries", "review")}
    with store.open(write=True) as c:
        if pack.profile:
            prev = read_profile(c)
            pro = dto(pack.profile)
            defaults = dto(Profile())
            if "goal_review_time" not in pack.profile.model_fields_set:
                # A legacy archive says nothing about the owner's chosen review time.
                defaults["goal_review_time"] = pro["goal_review_time"] = prev["goal_review_time"]
            if prev != defaults and prev != pro:
                raise Conflict("Профиль отличается; сначала сверь правила и цели")
            c.execute("UPDATE meta SET v=? WHERE k='profile'", (enc(pro),))
        if pack.fiber_settings is not None:
            counts["fiber_settings"] = fiber.imported(c, pack.fiber_settings, Conflict)
        for f in pack.foods:
            o = food_doc(f)
            ins = put_unique(c, "foods", "id", f.id, o)
            counts["foods"]["new" if ins else "same"] += 1
        grouped = defaultdict(list)
        summary_dates = {s.day.isoformat() for s in pack.summaries}
        for e in pack.entries:
            ins = add_entry(c, e, from_archive=True)
            counts["entries"]["new" if ins else "same"] += 1
            if (dt := e.day.isoformat()) in summary_dates:
                grouped[dt].append(getentry(c, e.external_id))
        for s in pack.summaries:
            dt = s.day.isoformat()
            doc = dto(s)
            baseline = doc.pop("entry_baseline")
            if doc["completeness"] == "unknown":
                doc.pop("completeness")  # Canonical v1 representation.
            ins = put_unique(c, "summaries", "day", dt, doc)
            if ins:
                write_summary_base(c, dt, grouped[dt], supplied=baseline)
            elif baseline:
                prior = c.execute("SELECT doc FROM summary_bases WHERE day=?", (dt,)).fetchone()
                if not prior or dec(prior[0]) != baseline:
                    raise Conflict(f"Конфликт основы архивного итога: {dt}")
            counts["summaries"]["new" if ins else "same"] += 1
        for r in pack.review:
            o = dto(r)
            ins = put_unique(c, "review", "id", tokenhash(enc(o)), o)
            counts["review"]["new" if ins else "same"] += 1
        if not apply:
            c.rollback()
    return counts


def export_pack(c):
    c.execute("BEGIN")
    entries = []
    for row in c.execute("SELECT doc FROM entries WHERE removed=0 ORDER BY day,rowid"):
        obj = dec(row[0])
        entries.append({k: v for k, v in obj.items() if k in Entry.model_fields})
    return {
        "version": 1,
        "profile": read_profile(c),
        "fiber_settings": fiber.exported(c),
        "foods": foods(c),
        "entries": entries,
        "summaries": [
            {**dec(r[0]), "entry_baseline": dec(r[1]) if r[1] else None}
            for r in c.execute(
                "SELECT s.doc,b.doc FROM summaries s LEFT JOIN summary_bases b USING(day) ORDER BY s.day"
            )
        ],
        "review": [dec(r[0]) for r in c.execute("SELECT doc FROM review ORDER BY id")],
    }


def key_new(prefix):
    return prefix + uuid4().hex


def food_save(c, food: Food):
    put_unique(c, "foods", "id", food.id, food_doc(food))

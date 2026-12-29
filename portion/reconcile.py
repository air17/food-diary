"""Conservative three-way repair for two verified, private, complete transfer files."""

from collections import defaultdict

from .db import Conflict, audit, dec, dto, enc, render_entry, tokenhash
from .models import Food, Profile, Summary
from .totals import basis, write_summary_base


def _index(values, key):
    result = {}
    for value in values:
        k = key(value)
        if k in result:
            raise ValueError("Повторяющийся идентификатор в одном пакете; сверка отменена")
        result[k] = value
    return result


class Archive:
    """Materialize historical snapshots from the input, never from the live catalog."""

    def __init__(self, pack):
        self.foods = _index(map(dto, pack.foods), lambda f: f["id"])
        self.summaries = _index(map(dto, pack.summaries), lambda s: s["day"])
        self.review = _index(map(dto, pack.review), lambda r: tokenhash(enc(r)))
        self.entries = {}
        self.raw_entries = {}
        self.rows_by_day = defaultdict(list)
        tz = (pack.profile or Profile()).timezone
        for e in pack.entries:
            if e.external_id in self.entries or e.food_id not in self.foods:
                raise ValueError("Пакет должен содержать уникальные записи и их продукты")
            row = render_entry(e, self.foods[e.food_id], tz)
            self.entries[e.external_id] = row
            self.raw_entries[e.external_id] = dto(e)
            self.rows_by_day[row["day"]].append(row)

    def preserve_snapshots(self, old):
        # Cleaning the catalog alone must not rewrite the snapshot of food already eaten.
        for eid, row in self.entries.items():
            if self.raw_entries[eid] == old.raw_entries.get(eid):
                row.update(old.entries[eid])


def _decision(old, new, current):
    if current == new:
        return "same"
    if old is not None and current is None:
        return "preserved"
    if new == old:
        return "preserved"
    if old == current:
        return "added" if old is None else "updated"
    return "conflicts"


def _food_document(doc):
    value = dto(Food.model_validate(doc))
    if not value.get("archived"):
        value.pop("archived", None)
    return value


def _summary_document(doc):
    value = dto(Summary.model_validate(doc))
    value.pop("entry_baseline", None)
    if value.get("completeness") == "unknown":
        value.pop("completeness")
    return value


def _documents(c, counts, table, column, old, new, normalize, *, check_unit=False, skip=()):
    """IDs not in NEW are deliberately left in place, not interpreted as deletions."""
    accepted = set()
    for key, source in new.items():
        if key in skip:
            counts[table]["conflicts"] += 1
            continue
        row = c.execute(f"SELECT doc FROM {table} WHERE {column}=?", (key,)).fetchone()
        before = normalize(old[key]) if key in old else None
        after = normalize(source)
        current = normalize(dec(row["doc"])) if row else None
        action = _decision(before, after, current)
        if (
            check_unit
            and action == "updated"
            and current["unit"] != after["unit"]
            and c.execute("SELECT 1 FROM entries WHERE food=? LIMIT 1", (key,)).fetchone()
        ):
            action = "conflicts"
        if action == "updated":
            c.execute(f"UPDATE {table} SET doc=? WHERE {column}=?", (enc(after), key))
        elif action == "added":
            c.execute(f"INSERT INTO {table}({column},doc) VALUES(?,?)", (key, enc(after)))
        if action in ("same", "updated", "added"):
            accepted.add(key)
        counts[table][action] += 1
    counts[table]["omitted"] = len(old.keys() - new.keys())
    return accepted


def _entries(c, counts, old, new, accepted_foods):
    # If a *new* source item cannot be safely added (e.g. live ID collision),
    # do not recalibrate its day as if we had applied the correction.
    blocked_days = {old.entries[k]["day"] for k in old.entries.keys() - new.entries.keys()}
    for eid, after in new.entries.items():
        prior = old.entries.get(eid)
        row = c.execute("SELECT doc,rev,removed FROM entries WHERE id=?", (eid,)).fetchone()
        current = dec(row["doc"]) if row else None
        action = _decision(prior, after, current)
        if row and row["removed"]:
            action = "preserved"  # Never revive a tombstone.
        elif action == "updated" and row["rev"] != 1:
            # Even edit-then-undo is an owner action. Previously reconciled snapshots
            # may, however, be repaired again against the next source baseline.
            last = c.execute(
                "SELECT action FROM audit WHERE entry=? ORDER BY seq DESC LIMIT 1", (eid,)
            ).fetchone()
            if not last or last["action"] != "reconcile":
                action = "conflicts"
        if action in ("added", "updated") and after["food_id"] not in accepted_foods:
            # An owner's catalog edits do not prevent source-backed exact nutrient
            # updates if this entry already referenced that *same* product/unit.
            if not (row and current["food_id"] == after["food_id"] and current["unit"] == after["unit"]):
                action = "conflicts"
        if action == "added":
            c.execute(
                "INSERT INTO entries(id,day,food,doc) VALUES(?,?,?,?)",
                (eid, after["day"], after["food_id"], enc(after)),
            )
            audit(c, "reconcile", eid, None, after)
        elif action == "updated":
            c.execute(
                "UPDATE entries SET day=?,food=?,doc=?,rev=rev+1 WHERE id=?",
                (after["day"], after["food_id"], enc(after), eid),
            )
            audit(c, "reconcile", eid, {**current, "revision": row["rev"], "removed": False}, after)
        counts["entries"][action] += 1
        if prior is None and action in ("conflicts", "preserved"):
            blocked_days.add(after["day"])
    counts["entries"]["omitted"] = len(old.entries.keys() - new.entries.keys())
    return blocked_days


def _summary_repairs(c, counts, old, new, blocked_days):
    # A baseline belongs to its source total. Do not mix a verified correction
    # with a separately restored/exported baseline or overwrite a custom one.
    locked = set(blocked_days)
    corrected_bases = {}
    for key, summary in new.summaries.items():
        revised = summary.get("entry_baseline") or basis(new.rows_by_day[key])
        existing = c.execute("SELECT doc FROM summary_bases WHERE day=?", (key,)).fetchone()
        if existing:
            current = dec(existing["doc"])
            prior = old.summaries.get(key)
            before = (prior.get("entry_baseline") or basis(old.rows_by_day[key])) if prior else None
            if current != revised and current != before and not current.get("ambiguous"):
                locked.add(key)
            if current == revised:
                continue
        corrected_bases[key] = revised
    accepted_days = _documents(
        c, counts, "summaries", "day", old.summaries, new.summaries, _summary_document, skip=locked
    )
    for key in accepted_days & corrected_bases.keys():
        write_summary_base(c, key, [], supplied=corrected_bases[key])
    counts["summary_bases"] = {"written": len(accepted_days & corrected_bases.keys())}


def _check_anchor(c, old):
    # Reconciliation is for an existing import; avoid adding diary data to
    # an unrelated/empty database by accidentally selecting the wrong service.
    for eid, old_entry in old.entries.items():
        row = c.execute("SELECT doc FROM entries WHERE id=?", (eid,)).fetchone()
        if row and dec(row[0]) == old_entry:
            return
    if old.entries:
        # Even if the owner edited every row, the first-add history is still an
        # anchor. One scan (audit is indexed by sequence, not by entry).
        for eid, raw in c.execute("SELECT entry,after FROM audit WHERE after IS NOT NULL"):
            if eid in old.entries and dec(raw) == old.entries[eid]:
                return
    if not old.entries:
        for fid, food in old.foods.items():
            row = c.execute("SELECT doc FROM foods WHERE id=?", (fid,)).fetchone()
            if row and _food_document(dec(row[0])) == _food_document(food):
                return
    raise Conflict("Не подтверждён исходный импорт в этой базе. Для новой базы используй import.")


def reconcile_pack(store, original, corrected, apply=False):
    """Add and correct only source-backed rows. No profile/auth/bridge writes."""
    old, new = Archive(original), Archive(corrected)
    new.preserve_snapshots(old)
    labels = ("added", "updated", "same", "preserved", "conflicts", "omitted")
    counts = {k: dict.fromkeys(labels, 0) for k in ("foods", "entries", "summaries", "review")}
    with store.open(write=True) as c:
        _check_anchor(c, old)
        accepted_foods = _documents(
            c,
            counts,
            "foods",
            "id",
            old.foods,
            new.foods,
            _food_document,
            check_unit=True,
        )
        blocked_days = _entries(c, counts, old, new, accepted_foods)
        _summary_repairs(c, counts, old, new, blocked_days)
        _documents(c, counts, "review", "id", old.review, new.review, lambda v: v)
        if not apply:
            c.rollback()
    return counts

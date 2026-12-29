"""Reconcile source totals with changes to the recorded portions, nutrient by nutrient."""

from collections import defaultdict
from decimal import Decimal
import hashlib
import json

from .models import NAMES


def basis(rows):
    rows = [r for r in rows if r["status"] == "confirmed"]
    by_field = {}
    for key in NAMES:
        unknown = []
        val = Decimal(0)
        for row in rows:
            n = row["nutrients"].get(key)
            if n is None:
                unknown.append((row["external_id"], float(row["quantity"])))
            else:
                val += Decimal(str(n))
        by_field[key] = {
            "value": round(float(val), 5),
            "missing": len(unknown),
            "estimated": any(key in r.get("estimated", []) for r in rows),
            "unknown_signature": hashlib.sha256(json.dumps(sorted(unknown)).encode()).hexdigest()
            if unknown
            else "",
        }
    return {"fields": by_field, "ambiguous": False}


def write_summary_base(c, day_key, rows, *, supplied=None):
    doc = json.dumps(
        supplied if supplied is not None else basis(rows), sort_keys=True, separators=(",", ":")
    )
    c.execute(
        """INSERT INTO summary_bases(day,doc) VALUES(?,?)
           ON CONFLICT(day) DO UPDATE SET doc=excluded.doc WHERE excluded.doc != summary_bases.doc""",
        (day_key, doc),
    )


def backfill_bases(c):
    # v1 did not persist an import boundary. Its chat importer used a distinct ID namespace.
    # Recover original snapshots from the audit trail, not from already edited live portions.
    missing_days = {
        row[0] for row in c.execute("SELECT day FROM summaries EXCEPT SELECT day FROM summary_bases")
    }
    if not missing_days:
        return
    by_day, ambiguous = defaultdict(list), set()
    for doc, job in c.execute("SELECT after,job FROM audit WHERE action='add' AND after IS NOT NULL"):
        row = json.loads(doc)
        d = row["day"]
        if d not in missing_days:
            continue
        if row["external_id"].startswith("chat:"):
            by_day[d].append(row)
        elif job is None and row.get("source") != "Ручной ввод":
            ambiguous.add(d)
    for d in missing_days:
        b = basis(by_day[d])
        b["ambiguous"] = d in ambiguous
        write_summary_base(c, d, [], supplied=b)


def effective(confirmed, rows, ref, initial):
    # Fallback to known items when there is no recorded total for a particular nutrient.
    result = {k: {**v, "source": "entries", "uncertain": False} for k, v in confirmed.items()}
    if not ref:
        return result
    current = basis(rows)["fields"]
    for k in NAMES:
        archive = ref["nutrients"].get(k)
        if archive is None:
            continue
        detail = current[k]["value"]
        anchor = initial["fields"][k] if initial else None
        ambiguous = not anchor or initial["ambiguous"]
        delta = 0 if ambiguous else round(detail - anchor["value"], 5)
        unresolved = ambiguous or anchor["unknown_signature"] != current[k]["unknown_signature"]
        if ref.get("completeness") == "partial" and not ambiguous and anchor["value"] > archive:
            # The source predates already known meals. Never demote a fuller ledger to a partial subtotal.
            result[k]["uncertain"] = True
            continue
        value = round(archive + delta, 5)
        if value < 0:
            # Inconsistent archive and evidence after large corrections. No invented negative meal.
            result[k]["uncertain"] = True
            continue
        result[k] = {
            "value": value,
            "estimated": k in ref.get("estimated", [])
            or (delta != 0 and (confirmed[k]["estimated"] or anchor["estimated"])),
            "missing": 0,  # Source totals can include nutrients not itemised below.
            "source": "archive",
            "adjustment": delta if not ambiguous else None,
            "uncertain": unresolved,
        }
    # Where reference energy is not fully itemised, other item-only nutrients might be subtotals.
    ref_kcal = ref["nutrients"].get("kcal")
    if ref_kcal is not None and (
        not initial or initial["ambiguous"] or abs(ref_kcal - initial["fields"]["kcal"]["value"]) > 1
    ):
        for k, t in result.items():
            if k != "kcal" and t["source"] == "entries" and t["value"] is not None:
                t["uncertain"] = True
    return result

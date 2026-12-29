"""A daily fiber allowance is not a meal or a Health Connect event.

Dated defaults keep completed days stable when the owner changes their routine.
Only a deliberate per-day override may augment an unitemised archived total.
"""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

DEFAULT_GRAMS = 1.0  # Dietary fiber per 2 NOW Psyllium Husk 700 mg capsules, not husk weight.
Grams = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]


class Amount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grams: Grams


class DayAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    grams: Grams | None  # null restores the dated automatic setting; 0 means skipped.


class FiberSetting(Amount):
    kind: Literal["default", "day"]
    day: date


class FiberSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    changes: list[FiberSetting] = Field(default_factory=list, max_length=40000)

    @model_validator(mode="after")
    def unique_keys(self):
        if len({(r.kind, r.day) for r in self.changes}) != len(self.changes):
            raise ValueError("Повторяющаяся настройка клетчатки")
        return self


SCHEMA = """
CREATE TABLE IF NOT EXISTS fiber_settings(
 kind TEXT NOT NULL CHECK(kind IN ('default','day')), day TEXT NOT NULL,
 grams REAL NOT NULL CHECK(grams BETWEEN 0 AND 100), PRIMARY KEY(kind,day));
"""


def start(c, today):
    if not c.execute("SELECT 1 FROM fiber_settings WHERE kind='default' LIMIT 1").fetchone():
        write(c, "default", today, DEFAULT_GRAMS)
    return routine(c, today)


def routine(c, day):
    r = c.execute(
        "SELECT day,grams FROM fiber_settings WHERE kind='default' AND day<=? ORDER BY day DESC LIMIT 1",
        (day,),
    ).fetchone()
    return {"since": r[0], "grams": r[1]} if r else {"since": None, "grams": 0.0}


def write(c, kind, day, value):
    if value is None:
        c.execute("DELETE FROM fiber_settings WHERE kind='day' AND day=?", (day,))
    else:
        c.execute(
            "INSERT INTO fiber_settings(kind,day,grams) VALUES(?,?,?) ON CONFLICT(kind,day) DO UPDATE "
            "SET grams=excluded.grams WHERE grams!=excluded.grams",
            (kind, day, value),
        )


def exported(c):
    return {
        "changes": [
            dict(r) for r in c.execute("SELECT kind,day,grams FROM fiber_settings ORDER BY day,kind")
        ]
    }


def imported(c, settings, conflict):
    counts = {"new": 0, "same": 0}
    for r in settings.changes:
        day = r.day.isoformat()
        old = c.execute("SELECT grams FROM fiber_settings WHERE kind=? AND day=?", (r.kind, day)).fetchone()
        if old is not None and old[0] != r.grams:
            raise conflict(f"Корректировка клетчатки за {day} отличается; настройки не изменены")
        counts["same" if old else "new"] += 1
        if old is None:
            write(c, r.kind, day, r.grams)
    return counts


# Recognise labelled supplement capsules rather than every food containing husk.
# Use the immutable entry name, not a mutable catalogue ID or the food's ingredients.
_HUSK = re.compile(r"(?<!\w)(?:псил+иум(?:а|ом)?|psyllium|zaragatona|испагула?|isp[aá]gul)\b", re.I)
_CAPS = re.compile(r"капсул|caps(?:ul|\b)|cápsul|veggie caps", re.I)


def is_supplement(row):
    name = row.get("name", "").casefold()
    if not _HUSK.search(name):
        return False
    standalone = re.sub(r"^now(?:\s+foods)?[®\s,.:–-]+", "", name)
    return bool(_CAPS.search(name) or _HUSK.match(standalone))


def adjust(c, day, rows, ref, initial, totals):
    """Keep the source nutrient subtotal and its uncertainty; attach only one separate allowance."""
    rule = routine(c, day)
    override = c.execute("SELECT grams FROM fiber_settings WHERE kind='day' AND day=?", (day,)).fetchone()
    manual = override is not None
    amount = override[0] if manual else rule["grams"]
    t = totals["fiber"]
    base = t["value"]
    reason = "manual" if manual else "routine"
    if not manual and any(is_supplement(row) for row in rows):
        amount, reason = 0.0, "recorded"
    elif not amount:
        reason = "skipped" if manual else "disabled" if rule["since"] else "before_start"
    elif not manual:
        if not any(row["status"] == "confirmed" for row in rows) and not ref:
            amount, reason = 0.0, "empty"
        elif ref and ref["nutrients"].get("fiber") is not None and t.get("source") == "archive":
            # Independently itemised source totals may be adjusted like ordinary days.
            # An opaque difference could already include the routine supplement.
            anchor = initial.get("fields", {}).get("fiber") if initial else None
            if (
                not anchor
                or initial.get("ambiguous")
                or anchor["missing"]
                or t.get("uncertain")
                or abs(anchor["value"] - ref["nutrients"]["fiber"]) > 0.00001
            ):
                amount, reason = 0.0, "archive"
    if amount:
        t["value"] = round(float(Decimal(str(base or 0)) + Decimal(str(amount))), 5)
        t["estimated"] = t["estimated"] or not manual
        if ref and base is None and not t.get("missing"):
            t["uncertain"] = True  # A known supplement cannot complete an unknown source total.
    return {
        "food_grams": base,
        "added_grams": amount,
        "default_grams": rule["grams"],
        "override_grams": override[0] if manual else None,
        "reason": reason,
    }

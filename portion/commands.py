"""Private normal-language commands: deterministic context + validated/idempotent local writes."""

import asyncio
import hashlib
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pydantic import Field, ValidationError
from typing import Literal

from . import archive_match, codex
from .daytime import actual_date, diary_date, local_day
from .db import (
    Conflict,
    Missing,
    add_entry,
    day,
    dec,
    dto,
    edit_entry,
    enc,
    food_save,
    foods,
    getentry,
    getfood,
    key_new,
    now,
    read_profile,
    remove_entry,
)
from .models import Entry, EntryEdit, Food, Key, Model, Nutrition, Qty, Short, State, Unit, tracked_view


class SuggestedFood(Model):
    name: Short
    unit: Unit
    base_qty: Qty
    nutrients: Nutrition


class Action(Model):
    calendar_day: date | None = None
    kind: Literal["add", "update", "remove"]
    entry_id: Key | None = None
    food_id: Key | None = None
    restore_food_id: Key | None = None
    new_food: SuggestedFood | None = None
    day: date
    local_time: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
    quantity: Qty | None = None
    meal: str = Field(default="Без приёма", max_length=100)
    status: State = "confirmed"
    note: str = Field(default="", max_length=1000)


class Plan(Model):
    mode: Literal["record", "answer", "clarify"]
    message: str = Field(max_length=1800)
    actions: list[Action] = Field(max_length=20)


FOLLOW_UP_STATES = frozenset(("clarify", "answer", "review", "failed"))
RESETTABLE_STATES = FOLLOW_UP_STATES | {"queued", "working", "discarded"}
MAX_DIALOGUE_TURNS = 64


def conversation(c, row):
    """Walk only the linked private dialogue, in chronological order."""
    parent = row["reply_to"]
    if not parent:
        return []
    previous = []
    seen = {row["id"]}
    day = row["day"]
    while parent:
        if parent in seen or len(previous) >= MAX_DIALOGUE_TURNS:
            raise Conflict("Диалог слишком длинный или повреждён. Начни новый вопрос.")
        seen.add(parent)
        item = c.execute("SELECT * FROM jobs WHERE id=?", (parent,)).fetchone()
        if item is None or item["day"] != day:
            raise Conflict("Не удалось восстановить историю вопроса.")
        previous.append(item)
        parent = item["reply_to"]
    return list(reversed(previous))


def dialogue_turn(row):
    plan = dec(row["plan"]) if row["plan"] else {}
    frozen = dec(row["ctx"]) if row["ctx"] else {}
    turn = {
        "request": row["text"],
        "day": row["day"],
        "submitted_local": frozen.get("submitted_local", row["created"]),
        "response": plan.get("message", "") or row["error"] or "",
        "mode": plan.get("mode", row["state"]),
    }
    # An uncommitted proposal is context, not a completed diary change.
    if plan.get("mode") == "record":
        turn["draft_actions"] = plan.get("actions", [])
    return turn


def safe_job(c, id, *, include_history=False):
    row = c.execute("SELECT * FROM jobs WHERE id=?", (id,)).fetchone()
    if not row:
        raise Missing("Запрос не найден")
    state = row["state"]
    # Older installs left clarification parents open after a follow-up.
    if (
        state in FOLLOW_UP_STATES
        and c.execute("SELECT 1 FROM jobs WHERE reply_to=? LIMIT 1", (id,)).fetchone()
    ):
        state = "continued"
    result = {
        "id": id,
        "day": row["day"],
        "state": state,
        "message": (dec(row["plan"]).get("message") if row["plan"] else ""),
        "actions": (dec(row["result"]) if row["result"] else []),
        "error": row["error"],
        "created": row["created"],
        "text": row["text"],
        "reply_to": row["reply_to"],
    }
    if include_history:
        result["conversation"] = [
            {k: v for k, v in dialogue_turn(item).items() if k != "draft_actions"}
            for item in conversation(c, row)
        ]
    return result


def submit(c, cmd, timezone=None):
    row = c.execute("SELECT id,text,day,reply_to FROM jobs WHERE req_key=?", (cmd.key,)).fetchone()
    if row:
        if row["text"] != cmd.text or row["day"] != cmd.day.isoformat() or row["reply_to"] != cmd.reply_to:
            raise Conflict("Идентификатор уже использован для другого запроса")
        return safe_job(c, row["id"], include_history=True)
    if c.execute("SELECT COUNT(*) FROM jobs WHERE state IN ('queued','working')").fetchone()[0] >= 4:
        raise Conflict("Уже есть запросы в очереди. Подожди немного.")
    since = (datetime.fromisoformat(now()) - timedelta(hours=1)).isoformat(timespec="seconds")
    if c.execute("SELECT COUNT(*) FROM jobs WHERE created>=?", (since,)).fetchone()[0] >= 60:
        raise Conflict("Достигнут лимит запросов на час. Ручной ввод доступен.")
    if cmd.reply_to:
        parent = c.execute("SELECT * FROM jobs WHERE id=?", (cmd.reply_to,)).fetchone()
        if (
            not parent
            or parent["state"] not in FOLLOW_UP_STATES
            or parent["day"] != cmd.day.isoformat()
            or c.execute("SELECT 1 FROM jobs WHERE reply_to=? LIMIT 1", (cmd.reply_to,)).fetchone()
        ):
            raise Conflict("Диалог уже продолжен или завершён. Открой актуальный вопрос.")
        if len(conversation(c, parent)) >= MAX_DIALOGUE_TURNS - 1:
            raise Conflict("Диалог слишком длинный. Начни новый вопрос.")
        # Continue atomically: a stale draft can no longer be applied, but its
        # complete plan and messages stay in the dialogue and history.
        c.execute("UPDATE jobs SET state='continued',updated=? WHERE id=?", (now(), cmd.reply_to))
    id = key_new("cmd-")
    t = now()
    c.execute(
        "INSERT INTO jobs(id,req_key,day,text,reply_to,state,created,updated,ctx) VALUES(?,?,?,?,?,?,?,?,?)",
        (
            id,
            cmd.key,
            cmd.day.isoformat(),
            cmd.text,
            cmd.reply_to,
            "queued",
            t,
            t,
            enc(
                {
                    "zone": timezone or read_profile(c)["timezone"],
                    "instant": cmd.submitted_at.isoformat() if cmd.submitted_at else t,
                }
            ),
        ),
    )
    return safe_job(c, id, include_history=True)


def tokens(s):
    return {x[:5] for x in re.findall(r"[\w]+", s.casefold()) if len(x) > 1}


def context(c, row):
    previous = conversation(c, row)
    history = [dialogue_turn(item) for item in previous]
    requests = "\n".join([*(item["text"] for item in previous), row["text"]])
    profile = read_profile(c)
    frozen = dec(row["ctx"]) if "ctx" in row.keys() and row["ctx"] else {}
    zone = frozen.get("zone", profile["timezone"])
    profile["timezone"] = zone
    submitted = datetime.fromisoformat(frozen.get("instant", row["created"])).astimezone(ZoneInfo(zone))
    today = local_day(submitted)
    selected = date.fromisoformat(row["day"])
    ds = {
        selected.isoformat(),
        (selected - timedelta(days=1)).isoformat(),
        today.isoformat(),
        (today - timedelta(days=1)).isoformat(),
        (today - timedelta(days=2)).isoformat(),
    }
    for txt in re.findall(r"\b\d{4}-\d{2}-\d{2}\b", requests)[:24]:
        try:
            ds.add(date.fromisoformat(txt).isoformat())
        except ValueError:
            pass
    months = (
        "январ",
        "феврал",
        "март",
        "апрел",
        "мая",
        "июн",
        "июл",
        "август",
        "сентябр",
        "октябр",
        "ноябр",
        "декабр",
    )
    for dd, mm, year in re.findall(r"(?<!\d)([0-3]?\d)[.]([01]?\d)(?:[.](\d{4}))?(?!\d)", requests)[:24]:
        try:
            ds.add(date(int(year or selected.year), int(mm), int(dd)).isoformat())
        except ValueError:
            pass
    for dd, word, year in re.findall(r"(?<!\d)([0-3]?\d)\s+([а-яё]+)(?:\s+(\d{4}))?", requests.casefold())[
        :24
    ]:
        num = next((i + 1 for i, m in enumerate(months) if word.startswith(m)), None)
        if num:
            try:
                ds.add(date(int(year or selected.year), num, int(dd)).isoformat())
            except ValueError:
                pass
    for turn in history:
        for action in turn.get("draft_actions", []):
            ds.add(action["day"])
            if action.get("calendar_day"):
                ds.add(action["calendar_day"])
    # Explicit civil dates at 00:00–02:59 can refer to the preceding diary page.
    calendar_dates = set(ds) | {submitted.date().isoformat(), (selected + timedelta(days=1)).isoformat()}
    ds.update(
        (date.fromisoformat(x) - timedelta(days=1)).isoformat() for x in calendar_dates if x > "0001-01-01"
    )
    diary = {}
    revs = {}
    for dd in sorted(ds):
        result = day(c, dd)
        items = result.pop("entries")[-70:]
        diary[dd] = {
            **result,
            "entries": [
                {
                    k: e[k]
                    for k in (
                        "external_id",
                        "name",
                        "food_id",
                        "quantity",
                        "unit",
                        "meal",
                        "status",
                        "revision",
                        "local_time",
                    )
                    if k in e
                }
                for e in items
            ],
        }
        revs.update({e["external_id"]: e["revision"] for e in items})
    words = tokens(requests)
    used = {
        x[0]: x[1] for x in c.execute("SELECT food,COUNT(*) FROM entries WHERE removed=0 GROUP BY food")
    }
    all_foods = foods(c)
    archived = archive_match.rank_archived((f for f in all_foods if f.get("archived")), requests)
    fs = sorted(
        (f for f in all_foods if not f.get("archived")),
        key=lambda f: (
            -len(words & tokens(" ".join([f["name"], *f["aliases"]]))),
            -used.get(f["id"], 0),
            f["id"],
        ),
    )[:60]
    # Source labels and notes aren't needed to parse a serving and may contain private links.
    catalogue = [{k: v for k, v in f.items() if k not in ("source",)} for f in fs]
    ctx = {
        "request": row["text"],
        "selected_day": row["day"],
        "today": today.isoformat(),
        "calendar_today": submitted.date().isoformat(),
        "local_clock": submitted.strftime("%H:%M"),
        "profile": profile,
        "catalog": catalogue,
        "archived_candidates": [
            {
                k: f[k]
                for k in ("id", "name", "aliases", "unit", "base_qty", "nutrients", "estimated", "servings")
            }
            for f in archived
        ],
        "days": diary,
    }
    if history:
        ctx["conversation_history"] = history
        ctx["clarification"] = {
            "original_request": history[0]["request"],
            "question": history[-1]["response"],
        }
    ctx["last_week"] = [
        {
            key: v
            for key, v in day(c, (selected - timedelta(days=i)).isoformat(), False).items()
            if key not in ("entries", "assumed")
        }
        for i in reversed(range(7))
    ]
    return tracked_view(ctx), {
        "entry_revisions": revs,
        "food_ids": {f["id"]: hashlib.sha256(enc(f).encode()).hexdigest() for f in [*fs, *archived]},
        "dates": list(ds),
        "submitted_local": submitted.isoformat(timespec="minutes"),
        "submitted_timezone": zone,
        "calendar_dates": sorted(calendar_dates),
    }


def archive_matches(c, proposal):
    """Check all identities, not just the model's bounded context. Prefer exact names to fuzzy."""
    matches = [
        (max(archive_match.match_level(proposal.name, name) for name in archive_match.names(f)), f)
        for f in foods(c)
    ]
    best = max((score for score, _ in matches), default=0)
    return [f for score, f in matches if best and score == best]


def resolve_foods(c, p, cr):
    for a in p.actions:
        if a.kind != "add":
            if a.restore_food_id:
                raise ValueError("Нельзя менять архив в исправлении записи")
            continue
        if not a.new_food:
            if a.restore_food_id or (
                a.food_id and a.food_id in cr["food_ids"] and getfood(c, a.food_id).get("archived")
            ):
                raise archive_match.Clarification(
                    "Карточка в архиве. Уточни разновидность и недостающие показатели для возврата."
                )
            continue
        if a.food_id:
            raise ValueError("Неоднозначный продукт")
        matches = archive_matches(c, a.new_food)
        if a.restore_food_id:
            # Semantic matches (e.g. translated names) require a surfaced archived candidate,
            # the same measurement unit and an explicit, named owner review. Never override an exact match.
            if a.restore_food_id not in cr["food_ids"]:
                raise ValueError("Архивная карточка вне контекста")
            target = getfood(c, a.restore_food_id)
            if archive_match.incompatible_variant(a.new_food.name, target):
                raise archive_match.Clarification(
                    "В названиях различаются бренд, состав, вкус или размер. Уточни, какой именно вариант съеден."
                )
            if not target.get("archived") or (matches and target["id"] not in {f["id"] for f in matches}):
                raise archive_match.Clarification(
                    "Название совпадает с другой карточкой. Уточни бренд и разновидность."
                )
        elif not matches:
            continue
        elif len(matches) > 1:
            raise archive_match.Clarification(
                "Нашлось несколько похожих карточек: "
                + ", ".join(f["name"] for f in matches[:4])
                + ". Какой именно продукт?"
            )
        else:
            target = matches[0]
            if target["id"] not in cr["food_ids"]:
                raise archive_match.Clarification(
                    "В каталоге есть похожая карточка: " + target["name"] + ". Уточни название и порцию."
                )
            if not target.get("archived"):
                # Only silently substitute truly identical active names; never fuzzy-auto-record.
                if target["unit"] != a.new_food.unit or not any(
                    archive_match.match_level(a.new_food.name, n) == 2 for n in archive_match.names(target)
                ):
                    raise archive_match.Clarification(
                        "В каталоге есть похожий вариант: "
                        + target["name"]
                        + ". Уточни название или единицу порции."
                    )
                a.food_id, a.new_food = target["id"], None
                continue
            a.restore_food_id = target["id"]
        archive_match.enrichment(target, a.new_food)
    return p


def validate_plan(c, p, cr):
    if (p.mode == "record") != bool(p.actions):
        raise ValueError("Несогласованный план")
    seen = set()
    restored = set()
    for a in p.actions:
        if a.calendar_day and a.calendar_day.isoformat() not in cr.get("calendar_dates", ()):
            raise ValueError("Модель выбрала календарную дату вне контекста")
        if a.day.isoformat() not in cr["dates"]:
            raise ValueError("Модель выбрала день вне контекста")
        if a.kind == "add":
            if a.entry_id or a.quantity is None or bool(a.new_food) == bool(a.food_id):
                raise ValueError("Нет однозначной порции")
            if a.restore_food_id:
                fid = a.restore_food_id
                if not a.new_food or fid not in cr["food_ids"] or fid in restored:
                    raise Conflict("Неоднозначная архивная карточка в черновике")
                archived = getfood(c, fid)
                if (
                    not archived.get("archived")
                    or hashlib.sha256(enc(archived).encode()).hexdigest() != cr["food_ids"][fid]
                ):
                    raise Conflict("Архивная карточка изменилась. Уточни запись заново.")
                if any(f["id"] != fid and not f.get("archived") for f in archive_matches(c, a.new_food)):
                    raise Conflict("Уже есть похожая активная карточка. Уточни запись заново.")
                restored.add(fid)
            elif a.new_food and archive_matches(c, a.new_food):
                raise Conflict("Похожая карточка появилась в каталоге. Уточни запись заново.")
            elif a.new_food and a.new_food.nutrients.kcal is None:
                raise ValueError("У нового блюда нет калорийности")
        else:
            if (
                not a.entry_id
                or a.entry_id in seen
                or a.entry_id not in cr["entry_revisions"]
                or a.new_food
                or a.restore_food_id
            ):
                raise ValueError("Нет однозначной исходной записи")
            seen.add(a.entry_id)
            e = getentry(c, a.entry_id)
            if e["revision"] != cr["entry_revisions"][a.entry_id]:
                raise Conflict("Запись изменилась во время разбора")
            if a.food_id and a.food_id != e["food_id"]:
                raise ValueError("Подмена продукта требует отдельной записи")
            if a.kind == "update" and a.quantity is None:
                raise ValueError("Не указано количество")
        if (
            a.kind == "add"
            and a.food_id
            and (
                a.food_id not in cr["food_ids"]
                or getfood(c, a.food_id).get("archived")
                or hashlib.sha256(enc(getfood(c, a.food_id)).encode()).hexdigest()
                != cr["food_ids"][a.food_id]
            )
        ):
            raise Conflict("Каталог изменился во время разбора")
    return p


def descriptions(c, p):
    out = []
    for a in p.actions:
        restore = {}
        if a.restore_food_id:
            card = getfood(c, a.restore_food_id)
            _, added = archive_match.enrichment(card, a.new_food)
            restore = {
                "archive_name": card["name"],
                "archive_added": added,
                "archive_base": card["base_qty"],
            }
        if a.new_food:
            n, u = a.new_food.name, a.new_food.unit
        elif a.entry_id:
            e = getentry(c, a.entry_id)
            n, u = e["name"], e["unit"]
        else:
            f = getfood(c, a.food_id)
            n, u = f["name"], f["unit"]
        out.append(
            {
                "kind": a.kind,
                "name": n,
                "quantity": a.quantity,
                "unit": u,
                "day": a.day.isoformat(),
                "estimated_new": a.new_food is not None and not a.restore_food_id,
                **restore,
            }
        )
    return out


def commit(c, jid):
    j = c.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
    if not j:
        raise Missing("Запрос не найден")
    if j["state"] == "applied":
        return safe_job(c, jid)
    if j["state"] != "review":
        raise Conflict("Запрос не ожидает применения")
    p = Plan.model_validate(dec(j["plan"]))
    cr = dec(j["ctx"])
    validate_plan(c, p, cr)
    hist = dec(j["result"])
    for idx, a in enumerate(p.actions):
        eid = a.entry_id or f"{jid}:{idx}"
        if a.kind == "remove":
            remove_entry(c, eid, cr["entry_revisions"][eid], jid)
        elif a.kind == "update":
            e = getentry(c, eid)
            edit_entry(
                c,
                eid,
                EntryEdit(
                    revision=cr["entry_revisions"][eid],
                    **({"calendar_day": a.calendar_day} if a.calendar_day else {}),
                    quantity=a.quantity,
                    day=a.day,
                    local_time=a.local_time or e.get("local_time"),
                    meal=a.meal,
                    status=a.status,
                    note=a.note or e.get("note", ""),
                ),
                jid,
            )
        else:
            fid = a.food_id
            if a.restore_food_id:
                fid = a.restore_food_id
                doc, _ = archive_match.enrichment(getfood(c, fid), a.new_food)
                c.execute("UPDATE foods SET doc=? WHERE id=?", (enc(doc), fid))
            elif a.new_food:
                f = a.new_food
                fid = f"food-{jid}:{idx}"
                food_save(
                    c,
                    Food(
                        id=fid,
                        name=f.name,
                        unit=f.unit,
                        base_qty=f.base_qty,
                        nutrients=f.nutrients,
                        estimated=[k for k, v in dto(f.nutrients).items() if v is not None],
                        source="Оценка Codex, подтверждённая владельцем",
                    ),
                )
            civil = actual_date(a.day, a.local_time) if a.local_time else a.calendar_day
            stamp = datetime.fromisoformat(cr["submitted_local"]) if cr.get("submitted_timezone") else None
            if not (stamp and stamp.date() == civil and stamp.strftime("%H:%M") == a.local_time):
                stamp = None
            add_entry(
                c,
                Entry(
                    external_id=eid,
                    food_id=fid,
                    day=a.day,
                    timezone=cr.get("submitted_timezone"),
                    calendar_day=civil if cr.get("submitted_timezone") else None,
                    occurred_at=stamp,
                    quantity=a.quantity,
                    local_time=a.local_time,
                    meal=a.meal,
                    status=a.status,
                    note=a.note,
                    source="Ввод через Codex",
                ),
                jid,
            )
        hist[idx]["entry_id"] = eid
    c.execute("UPDATE jobs SET state='applied',result=?,updated=? WHERE id=?", (enc(hist), now(), jid))
    return safe_job(c, jid)


async def process_one(store, settings, ask=codex.via_socket):
    with store.open(write=True) as c:
        row = c.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
        if row is None:
            return False
        jid = row["id"]
        c.execute("UPDATE jobs SET state='working',updated=? WHERE id=?", (now(), jid))
    try:
        with store.open() as c:
            ctx, refs = context(c, row)
        out = await ask(settings, ctx)
        p = Plan.model_validate(tracked_view(out))
        # Capture the default at submission, not after queue/review delays. A
        # backdated meal or an existing entry with unknown time stays unknown.
        submitted = datetime.fromisoformat(refs["submitted_local"])
        earlier_clocks = {
            entry["external_id"]: entry.get("local_time")
            for sample in ctx["days"].values()
            for entry in sample["entries"]
        }
        for action in p.actions:
            if action.calendar_day:
                # A date-only move retains the entry's original wall time. Use that time
                # to place 00:00–02:59 on the correct diary page, even after travel.
                clock = action.local_time or (
                    earlier_clocks.get(action.entry_id) if action.kind == "update" else None
                )
                action.day = diary_date(action.calendar_day, clock)
            if (
                action.kind == "add"
                and action.status == "confirmed"
                and action.day == local_day(submitted)
                and (action.calendar_day is None or action.calendar_day == submitted.date())
                and action.local_time is None
            ):
                action.local_time = submitted.strftime("%H:%M")
        with store.open(write=True) as c:
            if c.execute("SELECT state FROM jobs WHERE id=?", (jid,)).fetchone()[0] != "working":
                return True
            try:
                resolve_foods(c, p, refs)
            except archive_match.Clarification as err:
                p = Plan(mode="clarify", message=str(err), actions=[])
            validate_plan(c, p, refs)
            desc = descriptions(c, p)
            state = {"record": "review", "clarify": "clarify", "answer": "answer"}[p.mode]
            c.execute(
                "UPDATE jobs SET state=?,plan=?,ctx=?,result=?,updated=? WHERE id=?",
                (state, enc(dto(p)), enc(refs), enc(desc), now(), jid),
            )
            # All corrections, estimates, ambiguous dates, and destructive operations need a preview.
            if p.actions and all(
                a.kind == "add"
                and a.food_id
                and a.day.isoformat() == row["day"]
                and a.status == "confirmed"
                for a in p.actions
            ):
                commit(c, jid)
    except (codex.ModelError, Conflict, Missing, ValueError, ValidationError) as exc:
        msg = (
            str(exc)
            if isinstance(exc, (codex.ModelError, Conflict, Missing))
            else "Не удалось безопасно разобрать запись. Уточни блюдо и порцию."
        )
        with store.open(write=True) as c:
            c.execute(
                "UPDATE jobs SET state='failed',error=?,updated=? WHERE id=? AND state='working'",
                (msg, now(), jid),
            )
    except Exception:
        with store.open(write=True) as c:
            c.execute(
                "UPDATE jobs SET state='failed',error=?,updated=? WHERE id=? AND state='working'",
                ("Обработка прервана. Дневник не изменён.", now(), jid),
            )
    return True


async def loop(store, settings, ask):
    while True:
        if settings.maintenance.exists() or not await process_one(store, settings, ask):
            await asyncio.sleep(0.35)

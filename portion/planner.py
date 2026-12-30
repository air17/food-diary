"""Day-scoped what-if portions. Only the explicit consume transaction touches the diary."""

import asyncio
from datetime import date
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, Request
from pydantic import AwareDatetime, Field, ValidationError

from . import codex
from .daytime import local_day
from .db import (
    Conflict,
    Missing,
    active_food,
    add_entry,
    day,
    dec,
    dto,
    enc,
    food_save,
    foods,
    ratio,
    read_profile,
)
from .models import TRACKED, Entry, Food, Key, Model, Nutrition, Qty, Short, Unit, tracked_view
from .security import RateLimit


class Idea(Model):
    name: Short
    base_qty: Qty
    unit: Unit
    nutrients: Nutrition


class Suggestion(Model):
    message: str = Field(min_length=1, max_length=1800)
    options: list[Idea] = Field(max_length=4)


class Advice(Model):
    question: str = Field(max_length=1000)


class Candidate(Model):
    id: UUID
    quantity: Qty
    food_id: Key | None = None
    custom: Idea | None = None


class Amount(Model):
    quantity: Qty


class Eaten(Model):
    instant: AwareDatetime
    expected_quantity: Qty


def listed(c, dt):
    return [
        dec(r[0]) for r in c.execute("SELECT doc FROM plan_items WHERE day=? ORDER BY rowid", (str(dt),))
    ]


def state(c, dt):
    items = listed(c, dt)
    virtual = [
        dict(
            external_id="plan:" + i["id"],
            name=i["name"],
            status="confirmed",
            quantity=i["quantity"],
            nutrients=ratio(i["nutrients"], i["quantity"], i["base_qty"]),
            estimated=i["estimated"],
        )
        for i in items
    ]
    return tracked_view(
        {
            "day": str(dt),
            "items": items,
            "actual": day(c, str(dt), False),
            "projected": day(c, str(dt), False, extra_rows=virtual),
        }
    )


def register(app, store, private, cfg, ask, current_zone):
    base = "/api/planner/{dt}"
    gate = asyncio.Lock()
    limit = RateLimit()

    @app.get(base, dependencies=private)
    def get(dt: date):
        with store.open() as c:
            c.execute("BEGIN")
            return state(c, dt)

    @app.post(base + "/items", dependencies=private)
    def add(dt: date, item: Candidate):
        if bool(item.food_id) == bool(item.custom):
            raise HTTPException(422, "Выбери продукт или укажи своё блюдо.")
        with store.open(write=True) as c:
            if item.food_id:
                f = active_food(c, item.food_id)
            else:
                f = tracked_view(dto(item.custom))
                f["estimated"] = [k for k in TRACKED if f["nutrients"][k] is not None]
            i = {k: f[k] for k in ("name", "unit", "base_qty", "nutrients", "estimated")}
            i.update(id=str(item.id), food_id=item.food_id, quantity=item.quantity)
            doc = enc(tracked_view(i))
            old = c.execute("SELECT day, doc FROM plan_items WHERE id=?", (str(item.id),)).fetchone()
            if old:
                if tuple(old) != (str(dt), doc):
                    raise Conflict("Этот вариант уже изменился.")
            else:
                if len(listed(c, dt)) >= 40:
                    raise Conflict("До 40 вариантов на день.")
                if c.execute("SELECT 1 FROM entries WHERE id=?", ("plan:" + str(item.id),)).fetchone():
                    raise Conflict("Порция уже была перенесена в дневник.")
                c.execute("INSERT INTO plan_items VALUES(?,?,?)", (str(item.id), str(dt), doc))
            return state(c, dt)

    def find(c, dt, item_id):
        row = c.execute(
            "SELECT doc FROM plan_items WHERE id=? AND day=?", (str(item_id), str(dt))
        ).fetchone()
        if not row:
            raise Missing("Вариант уже убран из плана.")
        return dec(row[0])

    @app.put(base + "/items/{item_id}", dependencies=private)
    def resize(dt: date, item_id: UUID, body: Amount):
        with store.open(write=True) as c:
            i = find(c, dt, item_id)
            i["quantity"] = body.quantity
            c.execute("UPDATE plan_items SET doc=? WHERE id=?", (enc(i), str(item_id)))
            return state(c, dt)

    @app.delete(base + "/items/{item_id}", dependencies=private)
    def drop(dt: date, item_id: UUID):
        with store.open(write=True) as c:
            c.execute("DELETE FROM plan_items WHERE id=? AND day=?", (str(item_id), str(dt)))
            return state(c, dt)

    @app.post(base + "/items/{item_id}/consume", dependencies=private)
    def consume(dt: date, item_id: UUID, body: Eaten, req: Request):
        with store.open(write=True) as c:
            eid = "plan:" + str(item_id)
            if c.execute("SELECT 1 FROM entries WHERE id=? AND day=?", (eid, str(dt))).fetchone():
                return state(c, dt)
            i = find(c, dt, item_id)
            if i["quantity"] != body.expected_quantity:
                raise Conflict("Количество изменилось на другом устройстве. Открой план заново.")
            zone = current_zone(req, read_profile(c))
            wall = body.instant.astimezone(ZoneInfo(zone))
            if local_day(wall) != dt:
                raise Conflict("Начался другой день. Обнови план.")
            fid = i["food_id"] or "planned-food:" + str(item_id)
            if i["food_id"]:
                if active_food(c, fid)["unit"] != i["unit"]:
                    raise Conflict("Единицы продукта изменились. Добавь его в план заново.")
            else:
                food_save(
                    c,
                    Food(
                        id=fid,
                        **{k: i[k] for k in ("name", "unit", "base_qty", "nutrients", "estimated")},
                        source="Из планировщика",
                    ),
                )
            e = Entry(
                external_id=eid,
                food_id=fid,
                quantity=i["quantity"],
                day=dt,
                timezone=zone,
                calendar_day=wall.date(),
                occurred_at=body.instant,
                local_time=wall.strftime("%H:%M"),
                nutrients=Nutrition(**ratio(i["nutrients"], i["quantity"], i["base_qty"])),
                estimated=i["estimated"],
                source="Из планировщика",
            )
            add_entry(c, e)
            c.execute("DELETE FROM plan_items WHERE id=?", (str(item_id),))
            return state(c, dt)

    @app.post(base + "/advice", dependencies=private)
    async def advice(dt: date, body: Advice):
        if gate.locked() or not limit.allow("owner"):
            raise HTTPException(429, "Советы временно недоступны. Попробуй чуть позже.")
        async with gate:
            with store.open() as c:
                c.execute("BEGIN")
                view = state(c, dt)
                p = read_profile(c)
                context = {
                    "__portion_planner": 1,
                    "question": body.question,
                    "day": str(dt),
                    "profile": {k: v for k, v in p.items() if k.endswith(("_min", "_max", "_goal"))},
                    "preferences": [r[:350] for r in p["rules"][:60]],
                    "actual": view["actual"]["totals"],
                    "projected": view["projected"]["totals"],
                    "partial": (view["actual"].get("reference") or {}).get("completeness"),
                    "plan": [{k: i[k] for k in ("name", "quantity", "unit")} for i in view["items"]],
                    "catalog": [
                        tracked_view(
                            {k: f[k] for k in ("name", "unit", "base_qty", "nutrients", "estimated")}
                        )
                        for f in foods(c, include_archived=False)[:100]
                    ],
                }
            try:
                result = await ask(cfg, context)
                return tracked_view(dto(Suggestion.model_validate(result)))
            except codex.ModelError as err:
                raise HTTPException(503, str(err)) from err
            except ValidationError as err:
                raise HTTPException(422, "Не удалось разобрать совет Codex. План не изменён.") from err

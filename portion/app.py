import asyncio
import hmac
import secrets
import time
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.staticfiles import StaticFiles

from . import codex, fiber_routes, labels, planner
from .daytime import bridge_dates, checked_zone, local_day
from .pwa import pwa_routes
from .commands import RESETTABLE_STATES, commit, loop, safe_job, submit
from .db import (
    Conflict,
    Missing,
    Store,
    active_food,
    add_entry,
    audit,
    day,
    dec,
    dto,
    edit_entry,
    enc,
    export_pack,
    food_doc,
    food_needs_review,
    food_save,
    foods,
    getentry,
    getfood,
    now,
    read_profile,
    remove_entry,
    series,
    tokenhash,
)
from .models import (
    CORE_NUTRIENTS,
    ARCHIVE_ONLY,
    Command,
    Entry,
    EntryEdit,
    Food,
    FoodEntry,
    Login,
    Model,
    Profile,
    Recipe,
    Nutrition,
    TRACKED,
)
from .db import ratio, scalar
from .security import COOKIE, DEVICE_TTL, SESSION_TTL, RateLimit, password_ok, session_new
from .settings import Settings
from . import reminders

ASSETS = Path(__file__).resolve().parent / "web"


class Claim(Model):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class Revision(Model):
    revision: int = Field(ge=1)


class EditedFood(Model):
    previous: str = Field(max_length=128)
    food: Food


class MaxBody:
    def __init__(self, app, limit=96 * 1024):
        self.app = app
        self.limit = limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH", "DELETE"):
            return await self.app(scope, receive, send)
        # Auth/CSRF and a one-at-a-time gate run before buffering the larger photo route.
        if scope["path"] == labels.PATH and scope["method"] == "POST":
            return await self.app(scope, receive, send)
        size = 0
        buf = bytearray()
        while True:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            b = msg.get("body", b"")
            size += len(b)
            if size > self.limit:
                return await JSONResponse({"detail": "Запрос слишком велик."}, 413)(scope, receive, send)
            buf.extend(b)
            if not msg.get("more_body"):
                break
        sent = False

        async def replay():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": bytes(buf), "more_body": False}

        return await self.app(scope, replay, send)


def make_app(settings=None, ask=codex.via_socket, worker=True, push_sender=reminders.deliver):
    cfg = settings or Settings.env()
    store = Store(cfg.data)
    limiter = RateLimit()
    cookie = "__Host-" + COOKIE if cfg.origin.startswith("https:") else COOKIE
    login_lock = asyncio.Lock()
    photo_lock = asyncio.Lock()
    photo_limit = RateLimit()

    @asynccontextmanager
    async def lifespan(app):
        store.init()
        with store.open(write=True) as c:
            c.execute(
                "UPDATE jobs SET state='failed',error='Сервис был перезапущен до завершения запроса. Запись не добавлена.',updated=? WHERE state='working'",
                (now(),),
            )
        task = asyncio.create_task(loop(store, cfg, ask)) if worker else None
        reminder_task = asyncio.create_task(reminders.loop(store, cfg, push_sender)) if worker else None
        try:
            yield
        finally:
            if reminder_task:
                reminder_task.cancel()
                with suppress(asyncio.CancelledError):
                    await reminder_task
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="Порция", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.store = store
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[urlsplit(cfg.origin).hostname])
    app.add_middleware(MaxBody)

    @app.middleware("http")
    async def headers(req, call_next):
        if cfg.maintenance.exists() and req.url.path != "/healthz":
            return JSONResponse(
                {"detail": "Дневник обновляется. Повтори через несколько секунд."},
                503,
                headers={"Retry-After": "10", "Cache-Control": "no-store"},
            )
        origin = req.headers.get("origin")
        if req.method not in ("GET", "HEAD", "OPTIONS") and origin and origin != cfg.origin:
            return JSONResponse({"detail": "Источник запроса не совпадает с адресом дневника."}, 403)
        result = await call_next(req)
        for k, v in {
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        }.items():
            result.headers[k] = v
        return result

    @app.exception_handler(Conflict)
    async def on_conflict(req, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    @app.exception_handler(Missing)
    async def on_missing(req, exc):
        return JSONResponse({"detail": str(exc)}, 404)

    @app.exception_handler(RequestValidationError)
    async def on_invalid(req, exc):
        return JSONResponse({"detail": "Проверь поля, дату, количество и единицы измерения."}, 422)

    def session(req: Request):
        raw = req.cookies.get(cookie, "")
        with store.open() as c:
            row = c.execute(
                "SELECT csrf FROM sessions WHERE token=? AND expires>?", (tokenhash(raw), int(time.time()))
            ).fetchone()
        if not row:
            raise HTTPException(401, "Войди в дневник")
        if req.method not in ("GET", "HEAD") and not hmac.compare_digest(
            row[0], req.headers.get("x-csrf-token", "")
        ):
            raise HTTPException(403, "Обнови страницу и повтори ввод")
        return row[0]

    private = [Depends(session)]
    reminders.routes(app, store, private, cookie)

    @app.get("/healthz")
    def health():
        with store.open() as c:
            c.execute("SELECT 1 FROM meta LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get("/")
    def index():
        return FileResponse(ASSETS / "index.html")

    pwa_routes(app, ASSETS)

    @app.get("/api/session")
    def sess(req: Request):
        with store.open() as c:
            enabled = c.execute("SELECT 1 FROM meta WHERE k='pw'").fetchone() is not None
        try:
            value = session(req)
        except HTTPException:
            return {"authenticated": False, "password_enabled": enabled}
        return {"authenticated": True, "csrf": value, "password_enabled": enabled}

    @app.post("/api/login")
    async def login(data: Login, req: Request):
        host = req.client.host if req.client else "unknown"
        if not limiter.allow(host):
            raise HTTPException(429, "Слишком много попыток. Попробуй через 15 минут.")

        def verify():
            with store.open() as c:
                return password_ok(c, data.password)

        async with login_lock:
            if not await asyncio.to_thread(verify):
                raise HTTPException(401, "Неверный пароль")
        with store.open(write=True) as c:
            token, csrf = session_new(c)
        return signed_in(token, csrf, SESSION_TTL)

    @app.post("/api/device")
    def device(data: Claim, req: Request):
        if req.headers.get("origin") != cfg.origin:
            raise HTTPException(403, "Открой ссылку в браузере")
        with store.open(write=True) as c:
            used = c.execute(
                "DELETE FROM invites WHERE digest=? AND expires>?", (tokenhash(data.code), int(time.time()))
            )
            if not used.rowcount:
                raise HTTPException(401, "Ссылка уже использована или истекла. Запроси новую.")
            token, csrf = session_new(c, DEVICE_TTL)
        return signed_in(token, csrf, DEVICE_TTL)

    def signed_in(token, csrf, ttl):
        res = JSONResponse({"authenticated": True, "csrf": csrf})
        res.set_cookie(
            cookie,
            token,
            max_age=ttl,
            httponly=True,
            secure=cfg.origin.startswith("https:"),
            samesite="strict",
            path="/",
        )
        return res

    @app.post("/api/logout", dependencies=private)
    def logout(req: Request):
        with store.open(write=True) as c:
            c.execute("DELETE FROM sessions WHERE token=?", (tokenhash(req.cookies[cookie]),))
        res = JSONResponse({"ok": True})
        res.delete_cookie(cookie, path="/", secure=cfg.origin.startswith("https:"))
        return res

    def current_zone(req: Request, profile):
        # Per-request, never a global setting write: concurrent devices do not
        # race, and travel cannot change a prior entry (or a queued command).
        name = req.headers.get("x-device-timezone", profile["timezone"])
        try:
            return checked_zone(name)
        except ValueError as err:
            raise HTTPException(422, "Неизвестный часовой пояс устройства") from err

    def fiber_today(req, c):
        return local_day(datetime.now(ZoneInfo(current_zone(req, read_profile(c))))).isoformat()

    planner.register(app, store, private, cfg, ask, current_zone)
    fiber_routes.register(app, store, private, fiber_today)

    @app.get("/api/profile", dependencies=private)
    def profile(req: Request):
        with store.open() as c:
            p = read_profile(c)
            p["timezone"] = current_zone(req, p)
            token = c.execute("SELECT 1 FROM meta WHERE k='bridge'").fetchone()
        return {
            **p,
            "today": local_day(datetime.now(ZoneInfo(p["timezone"]))).isoformat(),
            "bridge_enabled": bool(token),
        }

    @app.put("/api/profile", dependencies=private)
    def profile_save(p: Profile, req: Request):
        with store.open(write=True) as c:
            current_zone(req, read_profile(c))  # Validate the request before committing edits.
            # An older tab doesn't send fields introduced by a newer release.
            # Merge only explicitly submitted preferences; null still clears a goal.
            try:
                merged = Profile.model_validate({**read_profile(c), **p.model_dump(exclude_unset=True)})
            except ValidationError:
                raise HTTPException(422, "Проверь границы дневных ориентиров.") from None
            c.execute("UPDATE meta SET v=? WHERE k='profile'", (enc(dto(merged)),))
        return {"ok": True, "profile": profile(req)}

    @app.get("/api/foods", dependencies=private)
    def catalog(
        q: str = "",
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
        scope: Literal["active", "archived", "review"] = "active",
    ):
        with store.open() as c:
            items = foods(c, include_archived=scope != "active")
            freq = {
                x[0]: x[1]
                for x in c.execute("SELECT food,COUNT(*) FROM entries WHERE removed=0 GROUP BY food")
            }
        q = q.casefold().strip()
        match = [
            {**f, "etag": tokenhash(enc(f)), "uses": freq.get(f["id"], 0)}
            for f in items
            if (scope != "archived" or f.get("archived"))
            and (scope != "review" or food_needs_review(f))
            and q in " ".join([f["name"], *f["aliases"]]).casefold()
        ]
        match.sort(key=lambda f: (-f["uses"], f["name"].casefold()))
        return {"total": len(match), "items": match[offset : offset + limit]}

    @app.post(labels.PATH, dependencies=private)
    async def photo_draft(req: Request):
        if req.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Ожидается изображение в формате дневника.")
        if photo_lock.locked():
            raise HTTPException(429, "Уже разбираю этикетку. Подожди немного.")
        if not photo_limit.allow("owner"):
            raise HTTPException(429, "Слишком много попыток. Попробуй через 15 минут.")
        async with photo_lock:
            payload = bytearray()
            try:
                async with asyncio.timeout(30):
                    async for piece in req.stream():
                        if len(payload) + len(piece) > labels.MAX_JSON:
                            raise HTTPException(413, "Фото больше 12 МБ.")
                        payload.extend(piece)
                ctx = await asyncio.to_thread(labels.prepare, payload)
                del payload
                return labels.verified(await ask(cfg, ctx))
            except TimeoutError as e:
                raise HTTPException(408, "Не удалось загрузить фото вовремя.") from e
            except labels.LabelError as e:
                raise HTTPException(422, str(e)) from e
            except codex.ModelError as e:
                raise HTTPException(503, str(e)) from e

    @app.get("/api/food/{fid}", dependencies=private)
    def single_food(fid: str):
        with store.open() as c:
            f = getfood(c, fid)
            return {**f, "etag": tokenhash(enc(f))}

    @app.post("/api/recipes", dependencies=private)
    def recipe(data: Recipe):
        with store.open(write=True) as c:
            vals = []
            est = set()
            for ing in data.recipe:
                f = active_food(c, ing.food_id)
                if f["id"] == data.id:
                    raise Conflict("Блюдо не может включать само себя")
                vals.append(ratio(f["nutrients"], ing.quantity, f["base_qty"]))
                est.update(f["estimated"])
            total = {
                k: (scalar(sum(v[k] for v in vals)) if all(v[k] is not None for v in vals) else None)
                for k in TRACKED
            }
            out = Food(
                id=data.id,
                name=data.name,
                unit=data.unit,
                base_qty=data.base_qty,
                nutrients=Nutrition(**total),
                estimated=sorted(est.intersection(TRACKED)),
                recipe=data.recipe,
                source="Рассчитано из ингредиентов; значения за весь готовый выход",
            )
            food_save(c, out)
            return {"id": out.id, "nutrients": total}

    @app.post("/api/foods", dependencies=private)
    def new_food(f: Food):
        with store.open(write=True) as c:
            food_save(c, f)
        return {"id": f.id}

    @app.post("/api/foods/with-entry", dependencies=private)
    def food_with_entry(data: FoodEntry, req: Request):
        # The label review and serving selection precede this single transaction.
        # If either write fails, neither a dangling card nor a diary entry remains.
        with store.open(write=True) as c:
            e = data.entry
            if "x-device-timezone" in req.headers and not e.timezone:
                e = e.model_copy(update={"timezone": current_zone(req, read_profile(c))})
            if not c.execute("SELECT 1 FROM entries WHERE id=?", (e.external_id,)).fetchone():
                food_save(c, data.food)
                active_food(c, e.food_id)
            elif getentry(c, e.external_id)["food_id"] != data.food.id:
                raise Conflict("Запись уже существует для другой карточки.")
            added = add_entry(c, e)
            return {"added": added, "id": data.food.id, "entry": getentry(c, e.external_id)}

    @app.put("/api/foods/{fid}", dependencies=private)
    def edit_food(fid: str, data: EditedFood):
        with store.open(write=True) as c:
            old = getfood(c, fid)
            if fid != data.food.id or data.previous != tokenhash(enc(old)):
                raise Conflict("Продукт изменился. Обнови каталог.")
            if (
                old["unit"] != data.food.unit
                and c.execute("SELECT 1 FROM entries WHERE food=? LIMIT 1", (fid,)).fetchone()
            ):
                raise Conflict("Единицу продукта с историей менять нельзя. Создай отдельную карточку.")
            if old.get("archived") and not data.food.archived:
                if any(getattr(data.food.nutrients, k) is None for k in CORE_NUTRIENTS):
                    raise Conflict("Для возврата заполни ккал, белки, жиры, углеводы и насыщенные жиры.")
            # New editors omit retired measurements. Never erase archived values
            # or provenance just because the corresponding fields are not shown.
            stored = food_doc(data.food)
            for k in ARCHIVE_ONLY:
                if k not in data.food.nutrients.model_fields_set:
                    stored["nutrients"][k] = old["nutrients"].get(k)
                    if k in old.get("estimated", []) and k not in stored["estimated"]:
                        stored["estimated"].append(k)
            c.execute("UPDATE foods SET doc=? WHERE id=?", (enc(stored), fid))
        return {"id": fid}

    @app.get("/api/days/{dt}", dependencies=private)
    def day_get(dt: date):
        with store.open() as c:
            return day(c, dt.isoformat())

    @app.get("/api/history", dependencies=private)
    def history(before: date | None = None, limit: int = Query(35, ge=1, le=100)):
        with store.open() as c:
            key = before.isoformat() if before else "9999-12-31"
            ds = [
                r[0]
                for r in c.execute(
                    "SELECT day FROM (SELECT day FROM entries WHERE removed=0 UNION SELECT day FROM summaries UNION SELECT day FROM fiber_settings WHERE kind='day' AND grams>0) WHERE day<? ORDER BY day DESC LIMIT ?",
                    (key, limit + 1),
                )
            ]
            return {
                "items": [day(c, x, False) for x in ds[:limit]],
                "next": ds[limit - 1] if len(ds) > limit else None,
            }

    @app.get("/api/import-review", dependencies=private)
    def import_review():
        with store.open() as c:
            return {
                "items": [
                    {**dec(r[1]), "id": r[0], "checked": bool(r[2])}
                    for r in c.execute(
                        "SELECT r.id,r.doc,f.checked FROM review r LEFT JOIN review_flags f ON r.id=f.id ORDER BY COALESCE(f.checked,0),r.rowid LIMIT 500"
                    )
                ]
            }

    @app.post("/api/import-review/{id}/check", dependencies=private)
    def review_check(id: str):
        with store.open(write=True) as c:
            if not c.execute("SELECT 1 FROM review WHERE id=?", (id,)).fetchone():
                raise Missing("Пункт не найден")
            c.execute("INSERT OR REPLACE INTO review_flags VALUES(?,1)", (id,))
        return {"checked": True}

    @app.get("/api/series", dependencies=private)
    def weeks(end: date, days: int = Query(7, ge=1, le=93)):
        with store.open() as c:
            return {"items": series(c, end.isoformat(), days)}

    @app.post("/api/entries", dependencies=private)
    def create_entry(e: Entry, req: Request):
        with store.open(write=True) as c:
            if "x-device-timezone" in req.headers and not e.timezone:
                e = e.model_copy(update={"timezone": current_zone(req, read_profile(c))})
            if not c.execute("SELECT 1 FROM entries WHERE id=?", (e.external_id,)).fetchone():
                active_food(c, e.food_id)
            new = add_entry(c, e)
            return {"added": new, "entry": getentry(c, e.external_id)}

    @app.put("/api/entries/{eid}", dependencies=private)
    def update_entry(eid: str, form: EntryEdit):
        with store.open(write=True) as c:
            edit_entry(c, eid, form)
            return getentry(c, eid)

    @app.post("/api/entries/{eid}/remove", dependencies=private)
    def delete_entry(eid: str, form: Revision):
        with store.open(write=True) as c:
            remove_entry(c, eid, form.revision)
        return {"removed": True}

    @app.post("/api/commands", dependencies=private)
    def command(cmd: Command, req: Request):
        with store.open(write=True) as c:
            return submit(c, cmd, current_zone(req, read_profile(c)))

    @app.get("/api/commands", dependencies=private)
    def cmds(limit: int = Query(12, ge=1, le=60), day: date | None = None):
        with store.open() as c:
            rows = (
                c.execute("SELECT id FROM jobs WHERE day=? ORDER BY rowid DESC LIMIT ?", (str(day), limit))
                if day is not None
                else c.execute("SELECT id FROM jobs ORDER BY rowid DESC LIMIT ?", (limit,))
            )
            return {
                "items": [safe_job(c, r[0], include_history=day is not None and limit == 1) for r in rows]
            }

    @app.get("/api/commands/{jid}", dependencies=private)
    def cmd_get(jid: str):
        with store.open() as c:
            return safe_job(c, jid, include_history=True)

    @app.post("/api/commands/{jid}/apply", dependencies=private)
    def cmd_apply(jid: str):
        with store.open(write=True) as c:
            return commit(c, jid)

    @app.post("/api/commands/{jid}/discard", dependencies=private)
    def cmd_discard(jid: str):
        with store.open(write=True) as c:
            j = safe_job(c, jid)
            if j["state"] not in RESETTABLE_STATES:
                raise Conflict("Запрос уже обработан")
            c.execute("UPDATE jobs SET state='discarded',updated=? WHERE id=?", (now(), jid))
            return safe_job(c, jid)

    @app.post("/api/commands/{jid}/undo", dependencies=private)
    def undo(jid: str):
        with store.open(write=True) as c:
            j = safe_job(c, jid)
            if j["state"] == "undone":
                return j
            if j["state"] != "applied":
                raise Conflict("Нечего отменять")
            changes = c.execute("SELECT * FROM audit WHERE job=? ORDER BY seq DESC", (jid,)).fetchall()
            for row in changes:
                eid = row["entry"]
                last = c.execute(
                    "SELECT seq FROM audit WHERE entry=? ORDER BY seq DESC LIMIT 1", (eid,)
                ).fetchone()
                if not last or last[0] != row["seq"]:
                    raise Conflict("После этого запроса запись изменилась. Отредактируй её вручную.")
                cur = getentry(c, eid, True)
                if row["action"] == "add":
                    remove_entry(c, eid, cur["revision"], "undo:" + jid)
                else:
                    prev = dec(row["before"])
                    p = {k: v for k, v in prev.items() if k not in ("revision", "removed")}
                    c.execute(
                        "UPDATE entries SET doc=?,day=?,food=?,rev=rev+1,removed=0 WHERE id=?",
                        (enc(p), p["day"], p["food_id"], eid),
                    )
                    audit(c, "restore", eid, cur, p, "undo:" + jid)
            c.execute("UPDATE jobs SET state='undone',updated=? WHERE id=?", (now(), jid))
            return safe_job(c, jid)

    @app.get("/api/export", dependencies=private)
    def export():
        with store.open() as c:
            obj = export_pack(c)
        return Response(
            enc(obj),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="portion-private.json"'},
        )

    @app.post("/api/settings/bridge-token", dependencies=private)
    def bridge_make():
        new = secrets.token_urlsafe(36)
        with store.open(write=True) as c:
            c.execute("INSERT OR REPLACE INTO meta VALUES('bridge',?)", (tokenhash(new),))
        return {"token": new}

    @app.delete("/api/settings/bridge-token", dependencies=private)
    def bridge_revoke():
        with store.open(write=True) as c:
            c.execute("DELETE FROM meta WHERE k='bridge'")
        return {"ok": True}

    @app.get("/api/v1/nutrition/changes")
    def bridge(req: Request, after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)):
        auth = req.headers.get("authorization", "")
        scheme, sep, key = auth.partition(" ")
        with store.open() as c:
            c.execute("BEGIN")
            saved = c.execute("SELECT v FROM meta WHERE k='bridge'").fetchone()
            if (
                scheme.casefold() != "bearer"
                or not sep
                or not saved
                or not hmac.compare_digest(saved[0], tokenhash(key))
            ):
                raise HTTPException(401, "Неверный ключ экспорта питания")
            max_id = c.execute("SELECT COALESCE(MAX(seq),0) FROM audit").fetchone()[0]
            if after > max_id:
                raise Conflict("База восстановлена или заменена. Нужна повторная сверка экспорта.")
            rows = c.execute(
                "SELECT seq,entry FROM audit WHERE seq>? AND entry IS NOT NULL ORDER BY seq LIMIT ?",
                (after, limit + 1),
            ).fetchall()
            out = []
            tz = read_profile(c)["timezone"]
            for row in rows[:limit]:
                e = getentry(c, row["entry"], True)
                ch = {
                    "cursor": row["seq"],
                    "id": e["external_id"],
                    "revision": e["revision"],
                    "state": "delete",
                }
                if not e["removed"] and e["status"] == "confirmed":
                    ch.update(
                        state="upsert",
                        **bridge_dates(e, tz),
                        name=e["name"],
                        meal=e["meal"],
                        nutrients=e["nutrients"],
                        estimated=e["estimated"],
                    )
                out.append(ch)
            return {
                "instance_id": c.execute("SELECT v FROM meta WHERE k='instance'").fetchone()[0],
                "changes": out,
                "next_cursor": out[-1]["cursor"] if out else after,
                "has_more": len(rows) > limit,
            }

    app.mount("/assets", StaticFiles(directory=ASSETS), name="assets")
    return app


app = make_app()

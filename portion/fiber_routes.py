"""Private authenticated preferences; never writes health events or a synthetic meal."""

from datetime import date

from fastapi import Request

from . import fiber
from .db import day


def register(app, store, private, today_for_request):
    @app.post("/api/fiber/routine/start", dependencies=private)
    def start_fiber(req: Request):
        with store.open(write=True) as c:
            return fiber.start(c, today_for_request(req, c))

    @app.put("/api/fiber/routine", dependencies=private)
    def save_routine(req: Request, body: fiber.Amount):
        with store.open(write=True) as c:
            today = today_for_request(req, c)
            fiber.write(c, "default", today, body.grams)
            return fiber.routine(c, today)

    @app.put("/api/fiber/day/{dt}", dependencies=private)
    def save_fiber_day(dt: date, body: fiber.DayAmount):
        key = dt.isoformat()
        with store.open(write=True) as c:
            fiber.write(c, "day", key, body.grams)
            return day(c, key)

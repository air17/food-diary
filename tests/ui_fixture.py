"""Demo-only process for isolated browser tests. Never point it at a real diary."""

import argparse
import os
import tempfile
from pathlib import Path
import uvicorn

from portion.app import make_app
from portion.db import Store, import_pack
from portion.models import Transfer
from portion.security import password_set
from portion.settings import Settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8766")))
    parser.add_argument("--ui-origin", default=None)
    args, _ = parser.parse_known_args()
    with tempfile.TemporaryDirectory(prefix="portion-ui-demo-") as tmp:
        store = Store(tmp)
        store.init()
        with store.open(write=True) as db:
            password_set(db, "demo-browser-test-only")
        base = {
            "id": "demo-oats",
            "name": "Овсяные хлопья",
            "unit": "g",
            "base_qty": 100,
            "nutrients": {"kcal": 300, "protein": 10, "fat": 5, "carbs": 50, "sat_fat": 1, "fiber": 4},
            "estimated": ["fiber"],
            "servings": [{"name": "Миска", "quantity": 50}],
            "source": "Синтетический пример",
        }
        # Synthetic reference days cover the same UI branch as imported diary totals.
        demo_totals = {"kcal": 1935, "protein": 78, "fat": 64, "carbs": 210, "sat_fat": 26, "fiber": 31}
        goal_days = [
            {
                # Today can have an incomplete imported snapshot even after new entries.
                "day": "2031-07-01",  # Browser clock is fixed to this local date in the goal journey.
                "nutrients": {"kcal": 1941.5, "protein": 111.5, "sat_fat": 21.1, "fiber": 23.5},
                "completeness": "partial",
                "estimated": ["protein", "sat_fat", "fiber"],
            },
            {
                "day": "2022-10-08",
                "nutrients": {"protein": 105, "sat_fat": 17, "fiber": 19},
                "completeness": "unknown",
                "estimated": ["protein", "sat_fat"],
            },
            {
                "day": "2022-10-09",
                "nutrients": {"kcal": 1900, "protein": 126, "sat_fat": 21, "fiber": 23.75},
                "completeness": "final",
            },
            {
                "day": "2022-10-10",
                "nutrients": {"kcal": 2100.1, "protein": 94.9, "sat_fat": 21.1, "fiber": 23.74},
                "completeness": "final",
            },
            {
                "day": "2022-10-11",
                "nutrients": {"kcal": 2200, "protein": 90, "sat_fat": 22, "fiber": 22.5},
                "completeness": "final",
            },
            {
                "day": "2022-10-12",
                "nutrients": {"kcal": 2200.1, "protein": 89.99, "sat_fat": 22.01, "fiber": 22.49},
                "completeness": "final",
            },
            {
                "day": "2022-10-13",
                "nutrients": {
                    "kcal": 2140,
                    "protein": 157,
                    "fat": 80,
                    "carbs": 300,
                    "sat_fat": 21.3,
                    "fiber": 32,
                },
                "completeness": "final",
            },
            *[
                {"day": day, "nutrients": {"kcal": value}, "completeness": "final"}
                for day, value in (
                    ("2022-10-14", 1820),
                    ("2022-10-15", 1819.9),
                    ("2022-10-16", 1800),
                    ("2022-10-17", 1799.9),
                )
            ],
            {
                "day": "2022-10-04",
                "nutrients": demo_totals,
                "completeness": "final",
                "estimated": list(demo_totals),
            },
            {
                "day": "2022-10-05",
                "nutrients": {**demo_totals, "kcal": 1320, "fiber": 30, "fat": None},
                "completeness": "partial",
                "estimated": ["protein"],
            },
            {
                "day": "2022-10-06",
                "nutrients": {"kcal": 2000, "protein": 102, "fat": 57, "sat_fat": 19, "fiber": 25},
                "completeness": "final",
                "estimated": ["protein", "fiber"],
            },
        ]
        import_pack(
            store,
            Transfer.model_validate(
                {
                    "version": 1,
                    "foods": [base],
                    "entries": [
                        {
                            "external_id": "archive-example",
                            "day": "2030-01-01",
                            "food_id": "demo-oats",
                            "quantity": 100,
                        }
                    ],
                    "summaries": [
                        *goal_days,
                        {
                            "day": "2030-01-01",
                            "nutrients": {"kcal": 1875},
                            "completeness": "final",
                            "estimated": ["kcal"],
                        },
                    ],
                    "profile": {
                        "timezone": "UTC",
                        "kcal_goal": 2100,
                        "protein_min": 90,
                        "protein_max": 105,
                        "rules": [],
                    },
                }
            ),
            True,
        )

        async def mock(cfg, ctx):
            if "__portion_planner" in ctx:
                return {
                    "message": "Можно добавить овощи.",
                    "options": [
                        {
                            "name": "Демо-блюдо",
                            "unit": "g",
                            "base_qty": 100,
                            "nutrients": {"kcal": 100, "fiber": 3},
                        }
                    ],
                }

            if "_portion_label" in ctx:
                assert ctx["image"].startswith("/9j/")
                return {
                    "name": "Тестовая этикетка",
                    "base_qty": 100,
                    "unit": "g",
                    "nutrients": {"kcal": 235, "fat": 3.2},
                    "estimated": ["fat"],
                    "ingredients": "Тестовый состав",
                    "servings": [{"name": "Упаковка", "quantity": 200, "unit": "g"}],
                    "message": "Сверь основу и цифры",
                }
            history = ctx.get("conversation_history", [])
            root = history[0]["request"] if history else ctx["request"]
            if root.startswith("Тест диалога"):
                match len(history):
                    case 0:
                        return {"mode": "clarify", "message": "Сколько порций?", "actions": []}
                    case 1:
                        assert ctx["request"] == "две"
                        assert history[0]["response"] == "Сколько порций?"
                        return {"mode": "clarify", "message": "С молоком?", "actions": []}
                    case 2:
                        assert [x["request"] for x in history] == [root, "две"]
                        assert ctx["request"] == "без молока"
                        status, amount = "assumed", 100
                    case 3:
                        assert [x["request"] for x in history] == [root, "две", "без молока"]
                        assert history[-1]["draft_actions"][0]["quantity"] == 100
                        assert ctx["request"] == "нет, 75 г"
                        status, amount = "confirmed", 75
                    case _:
                        raise AssertionError("Unexpected dialogue")
                return {
                    "mode": "record",
                    "message": "Проверка порции",
                    "actions": [
                        {
                            "kind": "add",
                            "food_id": "demo-oats",
                            "day": ctx["selected_day"],
                            "quantity": amount,
                            "meal": "Завтрак",
                            "status": status,
                            "note": "",
                        }
                    ],
                }
            if ctx["request"].startswith("Тест восстановления: "):
                name = ctx["request"].split(": ", 1)[1]
                target = next(c for c in ctx["archived_candidates"] if c["name"] == name)
                return {
                    "mode": "record",
                    "message": "Проверь карточку.",
                    "actions": [
                        {
                            "kind": "add",
                            "day": ctx["selected_day"],
                            "quantity": 25,
                            "restore_food_id": target["id"],
                            "new_food": {
                                "name": name,
                                "unit": "g",
                                "base_qty": 100,
                                "nutrients": {"sat_fat": 2, "fiber": 4},
                            },
                        }
                    ],
                }
            if ctx["request"] == "Тест нового вопроса":
                assert not history
                return {"mode": "answer", "message": "Независимый вопрос", "actions": []}
            if ctx["request"] == "Тест позднего ответа":
                assert not history
                import asyncio

                await asyncio.sleep(2)
                return {
                    "mode": "record",
                    "message": "Поздний ответ",
                    "actions": [
                        {
                            "kind": "add",
                            "food_id": "demo-oats",
                            "day": ctx["selected_day"],
                            "quantity": 50,
                            "meal": "Завтрак",
                            "status": "confirmed",
                            "note": "",
                        }
                    ],
                }
            if "сколько" in ctx["request"].lower():
                return {
                    "mode": "answer",
                    "message": "Демонстрационный ответ о зарегистированных приёмах пищи.",
                    "actions": [],
                }
            return {
                "mode": "record",
                "message": "Одна порция",
                "actions": [
                    {
                        "kind": "add",
                        "food_id": "demo-oats",
                        "day": ctx["selected_day"],
                        "quantity": 50,
                        "meal": "Завтрак",
                        "local_time": None if "ночной тест" in ctx["request"] else "08:45",
                        "status": "confirmed",
                        "note": "",
                    }
                ],
            }

        origin = args.ui_origin or f"http://127.0.0.1:{args.port}"
        app = make_app(
            Settings(Path(tmp), origin, Path(tmp) / "never.sock"), ask=mock, push_sender=lambda *_: 201
        )
        # A QA-only narrow same-origin viewport; this fixture never ships in the Ubuntu runtime.
        from fastapi.responses import HTMLResponse

        @app.get("/test-device-phone")
        def phone():
            return HTMLResponse(
                '<!doctype html><meta charset=utf-8><title>Порция · тест 390 px</title><style>body{margin:0;background:#e4e9e3;display:grid;place-items:start center}iframe{display:block;width:390px;max-width:100%;height:844px;border:0}</style><iframe src="/" title="Дневник на 390 пикселей"></iframe>'
            )

        @app.middleware("http")
        async def fixture_device(req, call_next):
            r = await call_next(req)
            if req.url.path == "/":
                r.headers["X-Frame-Options"] = "SAMEORIGIN"
                r.headers["Content-Security-Policy"] = r.headers["Content-Security-Policy"].replace(
                    "frame-ancestors 'none'", "frame-ancestors 'self'"
                )
            elif req.url.path == "/test-device-phone":
                r.headers["Content-Security-Policy"] = (
                    "default-src 'self'; style-src 'unsafe-inline'; frame-src 'self'"
                )
            return r

        uvicorn.run(app, host=args.host, port=args.port, access_log=False, log_level="error")


if __name__ == "__main__":
    main()

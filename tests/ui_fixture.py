"""Demo-only process for isolated browser tests. Never point it at a real diary."""

import argparse
import os
import tempfile
from datetime import UTC, datetime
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
                "day": datetime.now(UTC).date().isoformat(),
                "nutrients": {"kcal": 1941.5, "protein": 111.5, "sat_fat": 22.5, "fiber": 23.5},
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
            if "_portion_label" in ctx:
                assert ctx["image"].startswith("/9j/")
                return {
                    "name": "Тестовая этикетка",
                    "base_qty": 100,
                    "unit": "g",
                    "nutrients": {"kcal": 235, "fat": 3.2},
                    "estimated": ["fat"],
                    "ingredients": "Тестовый состав",
                    "message": "Сверь основу и цифры",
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
                        "local_time": "08:45",
                        "status": "confirmed",
                        "note": "",
                    }
                ],
            }

        origin = args.ui_origin or f"http://127.0.0.1:{args.port}"
        app = make_app(Settings(Path(tmp), origin, Path(tmp) / "never.sock"), ask=mock)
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

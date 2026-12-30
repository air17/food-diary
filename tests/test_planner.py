"""Projection is not an entry, even across reopen, repeated submissions or a stale recommendation."""

import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from portion.app import make_app
from portion.db import import_pack
from portion.models import Transfer
from portion.settings import Settings
from tests.test_diary import DT, FOOD, PAY, store_at


class PlannerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        store = store_at(self.tmp.name)
        import_pack(
            store,
            Transfer.model_validate(
                {
                    "version": 1,
                    "foods": [FOOD],
                    "entries": [PAY],
                    "summaries": [{"day": DT, "nutrients": {"kcal": 1700}, "completeness": "partial"}],
                }
            ),
            True,
        )
        self.result = {"message": "Попробуй порцию.", "options": []}
        self.context = None

        async def ask(cfg, ctx):
            self.context = ctx
            return self.result

        self.http = TestClient(
            make_app(
                Settings(Path(self.tmp.name), "http://localhost", Path(self.tmp.name) / "sock"),
                ask=ask,
                worker=False,
            ),
            base_url="http://localhost",
        )
        self.http.__enter__()
        self.addCleanup(self.http.__exit__, None, None, None)
        self.url = "/api/planner/" + DT
        self.assertEqual(self.http.get(self.url).status_code, 401)
        self.http.headers["x-csrf-token"] = self.http.post(
            "/api/login", json={"password": "not-a-real-password"}
        ).json()["csrf"]
        self.http.headers["x-device-timezone"] = "Europe/Madrid"

    def test_simulation_and_confirm_are_separate_and_idempotent(self):
        before = self.http.get("/api/export").json()
        id = str(uuid4())
        payload = {"id": id, "quantity": 25, "food_id": FOOD["id"]}
        r = self.http.post(self.url + "/items", json=payload)
        r.raise_for_status()
        self.assertEqual(r.json()["actual"]["totals"]["kcal"]["value"], 1700)
        self.assertEqual(r.json()["projected"]["totals"]["kcal"]["value"], 1775)
        self.assertEqual(r.json()["projected"]["totals"]["sat_fat"]["missing"], 2)
        self.http.post(self.url + "/items", json=payload).raise_for_status()
        self.assertEqual(len(self.http.get(self.url).json()["items"]), 1)
        p = self.url + "/items/" + id
        r = self.http.put(p, json={"quantity": 50})
        r.raise_for_status()
        self.assertEqual(r.json()["projected"]["totals"]["kcal"]["value"], 1850)
        self.http.post(self.url + "/advice", json={"question": "Идея ужина?"}).raise_for_status()
        self.assertEqual(self.context["projected"]["kcal"]["value"], 1850)
        self.assertEqual(self.http.get("/api/export").json(), before)
        for _ in range(2):
            r = self.http.post(
                p + "/consume", json={"instant": "2030-01-03T00:50:00Z", "expected_quantity": 50}
            )
            r.raise_for_status()
            self.assertEqual(r.json()["items"], [])
            self.assertEqual(r.json()["actual"]["totals"]["kcal"]["value"], 1850)
        eaten = self.http.get("/api/days/" + DT).json()["entries"][-1]
        self.assertEqual((eaten["local_time"], eaten["calendar_day"]), ("01:50", "2030-01-03"))
        self.assertEqual(self.http.post(self.url + "/items", json=payload).status_code, 409)

    def test_custom_missing_data_and_bad_advice_never_touch_actuals(self):
        before = self.http.get("/api/export").json()
        id = str(uuid4())
        candidate = {
            "id": id,
            "quantity": 1,
            "custom": {"name": "Блюдо", "unit": "pc", "base_qty": 1, "nutrients": {"kcal": 210}},
        }
        state = self.http.post(self.url + "/items", json=candidate).json()
        self.assertEqual(state["projected"]["totals"]["kcal"]["value"], 1910)
        self.assertTrue(state["projected"]["totals"]["kcal"]["estimated"])
        self.result = {"mode": "record", "message": "Сохранено", "actions": []}
        self.assertEqual(self.http.post(self.url + "/advice", json={"question": ""}).status_code, 422)
        self.assertEqual(
            self.http.post(
                self.url + "/items/" + id + "/consume",
                json={"instant": "2030-01-03T02:00:00Z", "expected_quantity": 1},
            ).status_code,
            409,
        )
        self.assertEqual(self.http.get("/api/export").json(), before)
        self.http.delete(self.url + "/items/" + id).raise_for_status()
        self.assertEqual(self.http.get(self.url).json()["items"], [])
        self.assertEqual(self.http.get("/api/export").json(), before)

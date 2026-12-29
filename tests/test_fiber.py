"""Dietary allowance is a separately labelled correction, never a food or health event."""

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from portion import fiber
from portion.app import make_app
from portion.commands import context
from portion.db import Conflict, Store, day, export_pack, import_pack, remove_entry, series
from portion.models import Transfer
from portion.reconcile import reconcile_pack
from portion.settings import Settings
from tests.test_diary import store_at

D1, D2, D3 = "2030-01-02", "2030-01-03", "2030-01-04"
FOOD = {"id": "fi", "name": "Хлопья", "unit": "g", "base_qty": 100, "nutrients": {"kcal": 130, "fiber": 6}}
ITEM = {"external_id": "fiber-source", "day": D2, "food_id": "fi", "quantity": 100}
CAP = {"id": "fc", "name": "Псиллиум в капсулах", "unit": "pc", "base_qty": 2, "nutrients": {"fiber": 1.3}}
CAP_ITEM = {"external_id": "fc-one", "day": D2, "food_id": "fc", "quantity": 2}


class FiberTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = store_at(self.tmp.name)

    def imp(self, **kw):
        return import_pack(self.store, Transfer.model_validate({"version": 1, **kw}), True)

    def test_change_points_keep_past_stable_empty_day_unknown(self):
        self.imp(foods=[FOOD], entries=[{**ITEM, "external_id": x, "day": x} for x in (D1, D2, D3)])
        with self.store.open(write=True) as db:
            fiber.start(db, D2)
            self.assertEqual(
                fiber.start(db, D1)["grams"], 0
            )  # reopening in another zone doesn't backdate it
            self.assertEqual(day(db, D1)["totals"]["fiber"]["value"], 6)
            d = day(db, D2)
            self.assertEqual(d["totals"]["fiber"]["value"], 7)
            self.assertTrue(d["totals"]["fiber"]["estimated"])
            self.assertEqual(d["confirmed"]["fiber"]["value"], 6)
            self.assertEqual(
                d["fiber_adjustment"],
                {
                    "reason": "routine",
                    "food_grams": 6,
                    "added_grams": 1,
                    "default_grams": 1,
                    "override_grams": None,
                },
            )
            fiber.write(db, "default", D3, 0)
            self.assertEqual(day(db, D3)["totals"]["fiber"]["value"], 6)
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 7)
            fiber.write(db, "default", D3, 2.5)
            self.assertEqual(series(db, D3, 2)[-1]["totals"]["fiber"]["value"], 8.5)
            self.assertEqual(day(db, "2030-01-05")["totals"]["fiber"]["value"], None)
            self.assertEqual(day(db, "2030-01-05")["fiber_adjustment"]["reason"], "empty")
            ctx, _ = context(
                db,
                {
                    "day": D2,
                    "text": "Сколько клетчатки?",
                    "created": D2 + "T13:00:00+00:00",
                    "reply_to": None,
                },
            )
            self.assertEqual(ctx["days"][D2]["totals"]["fiber"]["value"], 7)
            self.assertEqual(ctx["days"][D2]["fiber_adjustment"]["added_grams"], 1)

    def test_manual_extra_overrides_archives_and_explicit_capsules(self):
        self.imp(foods=[FOOD, CAP], entries=[ITEM, CAP_ITEM])
        with self.store.open(write=True) as db:
            fiber.start(db, D2)
            d = day(db, D2)
            self.assertEqual(d["fiber_adjustment"]["reason"], "recorded")
            self.assertEqual(d["totals"]["fiber"]["value"], 7.3)
            fiber.write(db, "day", D2, 2)
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 9.3)
            self.assertEqual(day(db, D2)["fiber_adjustment"]["reason"], "manual")
            fiber.write(db, "day", D2, 0)
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 7.3)
            fiber.write(db, "day", D2, None)
            remove_entry(db, CAP_ITEM["external_id"], 1)
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 7)
            self.assertFalse(fiber.is_supplement({"unit": "pc", "name": "Хлебец с псиллиумом"}))
        self.imp(entries=[ITEM], summaries=[{"day": D2, "nutrients": {"fiber": 15}}])
        with self.store.open(write=True) as db:
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 15)
            self.assertEqual(day(db, D2)["fiber_adjustment"]["reason"], "archive")
            fiber.write(db, "day", D2, 1.5)
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 16.5)

    def test_unknown_stays_partial_and_supported_archive_gets_one_extra(self):
        self.imp(
            foods=[FOOD],
            entries=[ITEM],
            summaries=[{"day": D2, "nutrients": {"fiber": 6}, "completeness": "partial"}],
        )
        with self.store.open(write=True) as db:
            fiber.start(db, D2)
            self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 7)
        self.imp(
            foods=[{**FOOD, "id": "unknown", "nutrients": {"kcal": 10}}],
            entries=[{**ITEM, "external_id": "u", "day": D3, "food_id": "unknown"}],
        )
        with self.store.open() as db:
            t = day(db, D3)["totals"]["fiber"]
            self.assertEqual((t["value"], t["missing"], t["estimated"]), (1, 1, True))
            self.assertIsNone(day(db, D3)["confirmed"]["fiber"]["value"])

    def test_transfer_round_trip_and_reconcile_preserve_manual_state(self):
        pack = Transfer.model_validate({"version": 1, "foods": [FOOD], "entries": [ITEM]})
        import_pack(self.store, pack, True)
        with self.store.open(write=True) as db:
            fiber.start(db, D2)
            fiber.write(db, "day", D2, 0)
            fiber.write(db, "default", D3, 2)
        with self.store.open() as db:
            exported = Transfer.model_validate(export_pack(db))
        with tempfile.TemporaryDirectory() as dst:
            restored = Store(dst)
            restored.init()
            for _ in range(2):
                import_pack(restored, exported, True)
            with restored.open() as db:
                self.assertEqual(day(db, D2)["totals"]["fiber"]["value"], 6)
                self.assertEqual(fiber.routine(db, D3)["grams"], 2)
            with restored.open(write=True) as db:
                fiber.write(db, "day", D2, 2)
            with self.assertRaises(Conflict):
                import_pack(restored, exported, True)
        reconcile_pack(self.store, pack, exported, apply=True)
        with self.store.open() as db:
            self.assertEqual(fiber.exported(db), exported.fiber_settings.model_dump(mode="json"))

    def test_api_security_timezone_and_health_contract(self):
        cfg = Settings(Path(self.tmp.name), "http://localhost", Path(self.tmp.name) / "no.sock")
        self.imp(foods=[FOOD], entries=[ITEM])
        http = TestClient(make_app(cfg, worker=False), base_url="http://localhost")
        with http:
            self.assertEqual(http.post("/api/fiber/routine/start").status_code, 401)
            csrf = http.post("/api/login", json={"password": "not-a-real-password"}).json()["csrf"]
            self.assertEqual(http.put("/api/fiber/day/" + D2, json={"grams": 1}).status_code, 403)
            http.headers["X-CSRF-Token"] = csrf
            http.headers["X-Device-Timezone"] = "Europe/Madrid"
            with patch("portion.app.datetime", wraps=datetime) as clock:
                # 03:00 in Madrid is 02:00 UTC in January.
                clock.now.side_effect = lambda z: datetime(2030, 1, 4, 1, 59, tzinfo=UTC).astimezone(z)
                self.assertEqual(http.post("/api/fiber/routine/start").json(), {"since": D2, "grams": 1})
                http.put("/api/fiber/routine", json={"grams": 0}).raise_for_status()
                clock.now.side_effect = lambda z: datetime(2030, 1, 4, 2, 0, tzinfo=UTC).astimezone(z)
                self.assertEqual(
                    http.put("/api/fiber/routine", json={"grams": 2}).json(), {"since": D3, "grams": 2}
                )
            for bad in (-1, 101, None):
                self.assertEqual(http.put("/api/fiber/routine", json={"grams": bad}).status_code, 422)
            key = http.post("/api/settings/bridge-token").json()["token"]

            def get():
                return http.get(
                    "/api/v1/nutrition/changes", headers={"Authorization": "Bearer " + key}
                ).json()

            prev = get()
            self.assertEqual(prev["changes"][0]["nutrients"]["fiber"], 6)
            self.assertEqual(
                http.put("/api/fiber/day/" + D2, json={"grams": 1.5}).json()["totals"]["fiber"]["value"],
                7.5,
            )
            self.assertEqual(get(), prev)
            self.assertEqual(
                http.put("/api/fiber/day/" + D2, json={"grams": None}).json()["totals"]["fiber"]["value"], 6
            )

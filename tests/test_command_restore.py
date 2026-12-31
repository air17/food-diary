"""Authenticated command workflow and immutable snapshots, no private diet data."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from portion import archive_match
from portion.app import make_app
from portion.commands import process_one
from portion.db import food_save, getfood, food_doc, enc, import_pack
from portion.models import Food, Transfer
from portion.settings import Settings
from tests.test_diary import DT, plan, store_at


class CommandRestoreTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Settings(Path(tmp.name), "http://localhost", Path(tmp.name) / "none.sock")
        self.s = store_at(tmp.name)
        self.f = dict(
            id="sample-mango",
            name="Пудинг Марка манго",
            aliases=["Манговый крем Марка"],
            unit="g",
            base_qty=100,
            nutrients={"kcal": 130, "protein": 5, "carbs": 6, "fat": 4, "salt": 0.2},
            estimated=["salt"],
            servings=[dict(name="Баночка", quantity=200)],
            source="Тестовая этикетка",
            archived=True,
        )
        import_pack(
            self.s,
            Transfer.model_validate(
                dict(
                    version=1,
                    foods=[self.f],
                    entries=[dict(external_id="old", day=DT, food_id=self.f["id"], quantity=100)],
                )
            ),
            True,
        )
        self.http = self.enterContext(
            TestClient(make_app(self.cfg, worker=False), base_url="http://localhost")
        )
        self.http.headers["x-csrf-token"] = self.http.post(
            "/api/login", json={"password": "not-a-real-password"}
        ).json()["csrf"]
        self.seq = 0

    def ask(self, name, *, restore=None, unit="g", data=None, request=None):
        self.seq += 1
        jid = self.http.post(
            "/api/commands", json=dict(day=DT, key="test-archive-" + str(self.seq), text=request or name)
        ).json()["id"]

        async def mock(cfg, ctx):
            self.ctx = ctx
            return plan(
                food_id=None,
                restore_food_id=restore,
                quantity=75,
                new_food=dict(
                    name=name,
                    unit=unit,
                    base_qty=200,
                    nutrients=dict(kcal=999, protein=999, fiber=8, sat_fat=1) if data is None else data,
                ),
            )

        asyncio.run(process_one(self.s, self.cfg, mock))
        return self.http.get("/api/commands/" + jid).json()

    def apply(self, j):
        return self.http.post("/api/commands/" + j["id"] + "/apply")

    def snapshot(self):
        return self.http.get("/api/days/" + DT).json()["entries"]

    def test_exact_alias_confirms_once_preserving_card_and_history(self):
        previous = self.snapshot()
        j = self.ask("манговый  крем-марка")
        self.assertEqual(self.ctx["archived_candidates"][0]["id"], self.f["id"])
        self.assertNotIn("source", self.ctx["archived_candidates"][0])
        self.assertEqual(j["state"], "review")
        self.assertEqual(j["actions"][0]["archive_added"], dict(fiber=4, sat_fat=0.5))
        self.assertEqual(self.snapshot(), previous)
        self.assertEqual(self.apply(j).json()["state"], "applied")
        self.assertEqual(self.apply(j).json()["state"], "applied")
        entries = self.snapshot()
        self.assertIn(previous[0], entries)
        self.assertEqual(len(entries), 2)
        new = next(e for e in entries if e["external_id"] != "old")
        self.assertEqual(
            (new["food_id"], new["quantity"], new["nutrients"]["fiber"]), ("sample-mango", 75, 3)
        )
        with self.s.open() as c:
            f = getfood(c, "sample-mango")
            self.assertFalse(f.get("archived"))
            for k in ("aliases", "source", "base_qty", "unit", "name"):
                self.assertEqual(f[k], self.f[k])
            self.assertEqual(f["servings"][:-1], self.f["servings"])
            self.assertEqual(f["servings"][-1], {"name": "75 г", "quantity": 75, "learned": True})
            self.assertEqual((f["nutrients"]["protein"], f["nutrients"]["salt"]), (5, 0.2))
            self.assertEqual(set(f["estimated"]), {"salt", "sat_fat", "fiber"})
            self.assertEqual(c.execute("select count(*) from foods").fetchone()[0], 1)

    def test_fuzzy_typo_review_and_reset(self):
        j = self.ask("Пудинг Марка мангго")
        self.assertEqual(j["state"], "review")
        self.assertEqual(j["actions"][0]["archive_name"], self.f["name"])
        self.http.post("/api/commands/" + j["id"] + "/discard").raise_for_status()
        self.assertEqual(self.apply(j).status_code, 409)
        self.assertEqual(len(self.snapshot()), 1)
        with self.s.open() as c:
            self.assertTrue(getfood(c, self.f["id"])["archived"])

    def test_model_semantic_choice_and_conflicting_brand_flavour(self):
        j = self.ask("Крем из манго", restore=self.f["id"], request=self.f["name"])
        self.assertEqual(j["state"], "review")
        for name in ("Пудинг Марка клубника", "Пудинг Другой манго"):
            j = self.ask(name, restore=self.f["id"])
            self.assertEqual(j["state"], "clarify")
        j = self.ask("Пудинг Марка клубника")
        self.assertEqual(j["state"], "review")
        self.assertNotIn("archive_name", j["actions"][0])
        self.assertEqual(len(self.snapshot()), 1)

    def test_partial_data_units_ambiguity_and_concurrent_edit(self):
        self.assertEqual(self.ask(self.f["name"], data={"kcal": 200})["state"], "clarify")
        self.assertEqual(self.ask(self.f["name"], unit="pc")["state"], "clarify")
        j = self.ask(self.f["name"])
        with self.s.open(write=True) as c:
            f = Food.model_validate({**getfood(c, self.f["id"]), "source": "Исправлено владельцем"})
            c.execute("UPDATE foods SET doc=? WHERE id=?", (enc(food_doc(f)), f.id))
        self.assertEqual(self.apply(j).status_code, 409)
        with self.s.open(write=True) as c:
            food_save(c, Food.model_validate({**self.f, "id": "second", "name": "Второй продукт"}))
        self.assertEqual(self.ask("Манговый крем Марка")["state"], "clarify")
        self.assertEqual(len(self.snapshot()), 1)

    def test_identity_markers(self):
        self.assertEqual(archive_match.match_level("Продукт 1,5%", "продукт 1.5%"), 2)
        self.assertEqual(archive_match.match_level("Продукт 1,5%", "продукт 15%"), 0)

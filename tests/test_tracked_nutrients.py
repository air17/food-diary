"""Old measurements are archival; the current UI/AI use only the six named metrics."""

import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from portion import codex, labels
from portion.app import make_app
from portion.commands import context
from portion.db import export_pack, import_pack
from portion.models import TRACKED, Transfer
from portion.settings import Settings
from tests.test_diary import FOOD, PAY, store_at


class TrackedNutrientsTest(unittest.TestCase):
    def test_schemas_and_photo_ignore_retired_fields(self):
        for schema in (codex.NUTRIENTS, codex.LABEL_OUTPUT["properties"]["nutrients"]):
            self.assertEqual(set(schema["required"]), set(TRACKED))
            self.assertEqual(set(schema["properties"]), set(TRACKED))
        draft = labels.verified(
            {
                "name": "Fixture",
                "unit": "g",
                "base_qty": 100,
                "ingredients": None,
                "message": "Fixture",
                "nutrients": {"sugar": 6, "salt": 1, "fiber": 2},
                "estimated": ["sugar", "fiber"],
            }
        )
        self.assertEqual(set(draft["nutrients"]), set(TRACKED))
        self.assertEqual(draft["estimated"], ["fiber"])

    def test_legacy_snapshot_edit_and_new_serving(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = store_at(tmp)
            old = {
                **FOOD,
                "nutrients": {**FOOD["nutrients"], "sugar": 8, "salt": 1},
                "estimated": ["salt", "fiber"],
            }
            import_pack(
                store, Transfer.model_validate({"version": 1, "foods": [old], "entries": [PAY]}), True
            )
            with TestClient(
                make_app(Settings(Path(tmp), "http://localhost", Path(tmp) / "absent"), worker=False),
                base_url="http://localhost",
            ) as http:
                http.headers["X-CSRF-Token"] = http.post(
                    "/api/login", json={"password": "not-a-real-password"}
                ).json()["csrf"]
                url = "/api/foods/" + FOOD["id"]
                card = http.get("/api/food/" + FOOD["id"]).json()
                etag = card.pop("etag")
                self.assertEqual(card["nutrients"]["sugar"], 8)
                for k in ("sugar", "salt"):
                    del card["nutrients"][k]
                card.update(name="New name", estimated=["fiber"])
                http.put(url, json={"food": card, "previous": etag}).raise_for_status()
                card = http.get("/api/food/" + FOOD["id"]).json()
                self.assertEqual([card["nutrients"][k] for k in ("sugar", "salt")], [8, 1])
                self.assertIn("salt", card["estimated"])
                fresh = http.post("/api/entries", json={**PAY, "external_id": "fresh"}).json()["entry"]
                self.assertIsNone(fresh["nutrients"]["sugar"])
                self.assertIsNone(fresh["nutrients"]["salt"])
                self.assertNotIn("salt", fresh["estimated"])
                recipe = http.post(
                    "/api/recipes",
                    json={
                        "id": "recipe-6",
                        "name": "Fixture",
                        "unit": "g",
                        "base_qty": 100,
                        "recipe": [{"food_id": FOOD["id"], "quantity": 100}],
                    },
                ).json()
                self.assertEqual(set(recipe["nutrients"]), set(TRACKED))
            with store.open() as db:
                ctx, _ = context(
                    db,
                    {
                        "day": PAY["day"],
                        "reply_to": None,
                        "created": PAY["day"] + "T13:00:00+00:00",
                        "text": "итог",
                    },
                )
                for k in ('"sugar"', '"salt"'):
                    self.assertNotIn(k, json.dumps(ctx))
            with store.open() as db:
                data = export_pack(db)
                old_entry = next(r for r in data["entries"] if r["external_id"] == PAY["external_id"])
                self.assertEqual(
                    (old_entry["nutrients"]["sugar"], old_entry["nutrients"]["salt"]), (4, 0.5)
                )

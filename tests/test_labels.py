import asyncio
import base64
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from portion import codex, labels
from portion.app import make_app
from portion.settings import Settings
from tests.test_diary import FIXTURE, store_at


def photo(fmt="JPEG", meta=False):
    buf = io.BytesIO()
    im = Image.new("RGB", (70, 42), "#62bdb5")
    args = {}
    if meta:
        ex = Image.Exif()
        ex[270] = "test-only-private-metadata"
        ex[274] = 6
        args["exif"] = ex
    im.save(buf, format=fmt, **args)
    return {
        "mime": "image/" + fmt.lower(),
        "image": base64.b64encode(buf.getvalue()).decode(),
        "note": "Синтетический пример",
    }


class Labels(unittest.TestCase):
    def test_strip_metadata_reorient_and_resize(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            payload = labels.prepare(json.dumps(photo(fmt, meta=True)).encode())
            raw = base64.b64decode(payload["image"])
            self.assertNotIn(b"test-only-private-metadata", raw)
            with Image.open(io.BytesIO(raw)) as im:
                self.assertEqual(im.format, "JPEG")
                self.assertEqual(im.getexif(), {})
                self.assertEqual(im.size, (42, 70))

    def test_invalid_images_and_bounds(self):
        cases = [
            {**photo(), "mime": "image/png"},
            {**photo(), "image": "not-base64"},
            {**photo(), "image": base64.b64encode(b"arbitrary text").decode()},
            {**photo(), "mime": "image/svg+xml"},
            {**photo(), "note": "x" * 1001},
        ]
        for body in cases:
            with self.assertRaises(labels.LabelError):
                labels.prepare(json.dumps(body).encode())
        with patch.object(labels, "MAX_BYTES", 100), self.assertRaises(labels.LabelError):
            labels.prepare(json.dumps(photo()).encode())
        with self.assertRaises(labels.LabelError):
            labels.turn_input({labels.TAG: 1, "image": "https://example.invalid", "note": ""})

    def test_protocol_and_basis(self):
        with tempfile.TemporaryDirectory() as td:
            fixture = Path(td) / "mock.py"
            shutil.copyfile(FIXTURE, fixture)
            fixture.chmod(0o700)
            ctx = labels.prepare(json.dumps(photo()).encode())
            out = asyncio.run(codex.run(ctx, str(fixture), timeout=5))
            draft = labels.verified(out)
            self.assertEqual(draft["nutrients"]["kcal"], 300)
            self.assertNotIn("salt", draft["nutrients"])
            self.assertNotIn("sugar", draft["nutrients"])
            self.assertIsNone(labels.verified({**out, "base_qty": None})["nutrients"]["kcal"])
            fixture.with_suffix(".mode").write_text("mcp")
            with self.assertRaisesRegex(codex.ModelError, "инструменты"):
                asyncio.run(codex.run(ctx, str(fixture), timeout=5))

    def test_recognized_serving_is_not_the_nutrition_basis(self):
        draft = labels.verified(
            {
                "name": "Тестовая упаковка",
                "unit": "g",
                "base_qty": 100,
                "nutrients": {"kcal": 83},
                "ingredients": None,
                "estimated": [],
                "message": "Проверь",
                "servings": [
                    {"name": "Порция по этикетке", "quantity": 40, "unit": "g"},
                    {"name": "Упаковка", "quantity": 200, "unit": "g"},
                    {"name": "Повтор", "quantity": 200, "unit": "g"},
                    {"name": "Несовместимая единица", "quantity": 90, "unit": "ml"},
                ],
            }
        )
        self.assertEqual(draft["base_qty"], 100)
        self.assertEqual(draft["nutrients"]["kcal"], 83)
        self.assertEqual([s["quantity"] for s in draft["servings"]], [40, 200])
        self.assertIn("servings", codex.LABEL_OUTPUT["properties"])

    def test_label_food_and_entry_are_atomic_and_new_serving_is_learned_once(self):
        with tempfile.TemporaryDirectory() as td:
            store = store_at(td)
            cfg = Settings(Path(td), "http://localhost", Path(td) / "offline.sock")
            with TestClient(make_app(cfg, worker=False), base_url=cfg.origin) as c:
                c.headers["x-csrf-token"] = c.post(
                    "/api/login", json={"password": "not-a-real-password"}
                ).json()["csrf"]
                food = {
                    "id": "food-label",
                    "name": "Молочный продукт",
                    "base_qty": 100,
                    "unit": "g",
                    "nutrients": {"kcal": 83, "protein": 10},
                    "servings": [{"name": "Упаковка", "quantity": 200}],
                }
                entry = {
                    "external_id": "label-meal",
                    "food_id": food["id"],
                    "day": "2030-01-02",
                    "quantity": 150,
                    "timezone": "invalid/timezone",
                    "status": "confirmed",
                }
                self.assertEqual(
                    c.post("/api/foods/with-entry", json={"food": food, "entry": entry}).status_code, 409
                )
                with store.open() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM foods").fetchone()[0], 0)
                    self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 0)
                entry["timezone"] = "Europe/Madrid"
                payload = {"food": food, "entry": entry}
                result = c.post("/api/foods/with-entry", json=payload)
                result.raise_for_status()
                self.assertEqual(result.json()["entry"]["nutrients"]["kcal"], 124.5)
                self.assertTrue(result.json()["added"])
                self.assertFalse(c.post("/api/foods/with-entry", json=payload).json()["added"])
                saved = c.get("/api/food/food-label").json()
                self.assertEqual(
                    saved["servings"],
                    [
                        {"name": "Упаковка", "quantity": 200.0},
                        {"name": "150 г", "quantity": 150.0, "learned": True},
                    ],
                )
                assumed = {**entry, "external_id": "assumed-label", "quantity": 125, "status": "assumed"}
                c.post("/api/entries", json=assumed).raise_for_status()
                self.assertEqual(c.get("/api/food/food-label").json()["servings"], saved["servings"])
                c.post(
                    "/api/entries", json={**entry, "external_id": "another-label", "quantity": 150}
                ).raise_for_status()
                self.assertEqual(c.get("/api/food/food-label").json()["servings"], saved["servings"])
                edit = {"revision": 1, "quantity": 175, "day": entry["day"], "status": "confirmed"}
                c.put("/api/entries/label-meal", json=edit).raise_for_status()
                self.assertEqual(
                    [s["quantity"] for s in c.get("/api/food/food-label").json()["servings"]],
                    [200, 150, 175],
                )

    def test_endpoint_scoping_draft_no_autosave(self):
        seen = []

        async def fake(cfg, ctx):
            seen.append(ctx)
            return {
                "name": None,
                "unit": "g",
                "base_qty": 100,
                "nutrients": {"kcal": 83},
                "ingredients": None,
                "estimated": [],
                "message": "Укажи название.",
            }

        with tempfile.TemporaryDirectory() as td:
            store = store_at(td)
            cfg = Settings(Path(td), "http://localhost", Path(td) / "offline.sock")
            with TestClient(make_app(cfg, ask=fake, worker=False), base_url=cfg.origin) as c:
                self.assertEqual(c.post(labels.PATH, json=photo()).status_code, 401)
                token = c.post("/api/login", json={"password": "not-a-real-password"}).json()["csrf"]
                self.assertEqual(c.post(labels.PATH, json=photo()).status_code, 403)
                c.headers["x-csrf-token"] = token
                self.assertEqual(
                    c.post(
                        labels.PATH, json=photo(), headers={"origin": "https://other.invalid"}
                    ).status_code,
                    403,
                )
                with patch.object(labels, "MAX_JSON", 80):
                    self.assertEqual(c.post(labels.PATH, json=photo()).status_code, 413)
                self.assertEqual(c.post(labels.PATH, content="{}").status_code, 415)
                self.assertEqual(c.post(labels.PATH, json={}).status_code, 422)
                result = c.post(labels.PATH, json=photo())
                result.raise_for_status()
                self.assertIsNone(result.json()["name"])
                self.assertEqual(set(seen[0]), {labels.TAG, "note", "image"})
                self.assertTrue(seen[0]["image"].startswith("/9j/"))
                with store.open() as db:
                    for table in ("foods", "entries", "jobs"):
                        self.assertEqual(db.execute("SELECT count(*) FROM " + table).fetchone()[0], 0)

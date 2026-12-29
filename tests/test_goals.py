import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

from portion.app import make_app
from portion.db import enc, export_pack, import_pack, read_profile
from portion.models import Profile, Transfer
from portion.settings import Settings
from tests.test_diary import store_at


class GoalTest(unittest.TestCase):
    def test_all_optional_independent_and_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = store_at(tmp)
            cfg = Settings(Path(tmp), "http://localhost", Path(tmp) / "offline.sock")
            with TestClient(make_app(cfg, worker=False), base_url="http://localhost") as http:
                r = http.post("/api/login", json={"password": "not-a-real-password"})
                http.headers["x-csrf-token"] = r.json()["csrf"]
                previous = http.get("/api/profile").json()
                self.assertEqual(previous["kcal_goal"], 2000)
                self.assertEqual(previous["fiber_min"], 25)
                self.assertEqual(previous["sat_fat_max"], 22)
                goals = dict.fromkeys(
                    (
                        "kcal_goal",
                        "protein_min",
                        "protein_max",
                        "fat_min",
                        "fat_max",
                        "carbs_min",
                        "carbs_max",
                        "sat_fat_max",
                        "fiber_min",
                    )
                )
                http.put("/api/profile", json=goals).raise_for_status()
                after = http.get("/api/profile").json()
                self.assertTrue(all(after[k] is None for k in goals))
                with store.open() as c:
                    payload = Transfer.model_validate(export_pack(c))
                with tempfile.TemporaryDirectory() as backup:
                    fresh = store_at(backup)
                    import_pack(fresh, payload, True)
                    with fresh.open() as c:
                        self.assertTrue(all(read_profile(c)[k] is None for k in goals))
                for k, v in {"protein_min": 80, "fat_max": 50, "carbs_min": 100}.items():
                    goals[k] = v
                http.put("/api/profile", json=goals).raise_for_status()
                self.assertEqual(http.get("/api/profile").json()["fat_max"], 50)
                self.assertEqual(
                    http.put("/api/profile", json={**goals, "protein_max": 75}).status_code, 422
                )

    def test_old_profile_does_not_replace_ranges_or_enable_empty_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = store_at(tmp)
            with store.open(write=True) as db:
                db.execute(
                    "UPDATE meta SET v=? WHERE k='profile'",
                    (
                        enc(
                            {
                                "timezone": "UTC",
                                "rules": [],
                                "protein_min": 81,
                                "protein_max": 95,
                                "kcal_goal": 1800,
                            }
                        ),
                    ),
                )
                a = read_profile(db)
                self.assertEqual((a["kcal_goal"], a["protein_min"], a["protein_max"]), (1800, 81, 95))
                self.assertIsNone(a["carbs_max"])
                self.assertEqual(a["sat_fat_max"], 22)
            self.assertIsNone(Profile(protein_min=0, protein_max=0).protein_min)
            with self.assertRaises(ValidationError):
                Profile(fat_min=30, fat_max=25)

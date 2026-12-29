"""Synthetic overnight intake and travel. No real health data or API keys."""

import asyncio
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from portion.app import make_app
from portion.commands import process_one
from portion.daytime import local_day
from portion.db import export_pack, import_pack, read_profile
from portion.models import Transfer
from portion.settings import Settings
from tests.test_diary import FOOD, plan, store_at


class ClockContract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = store_at(self.tmp.name)
        self.cfg = Settings(Path(self.tmp.name), "http://localhost", Path(self.tmp.name) / "not-used.sock")
        self.http = self.enterContext(
            TestClient(make_app(self.cfg, worker=False), base_url="http://localhost")
        )
        csrf = self.http.post("/api/login", json={"password": "not-a-real-password"}).json()["csrf"]
        self.http.headers["x-csrf-token"] = csrf
        self.http.post("/api/foods", json=FOOD).raise_for_status()
        self.token = self.http.post("/api/settings/bridge-token").json()["token"]

    def submit(self, key, day, instant, zone):
        res = self.http.post(
            "/api/commands",
            json={"key": key, "text": "каша", "day": day, "submitted_at": instant},
            headers={"x-device-timezone": zone},
        )
        res.raise_for_status()
        return res.json()["id"]

    def run_job(self, jid, build):
        async def fake(cfg, ctx):
            return build(ctx)

        asyncio.run(process_one(self.store, self.cfg, fake))
        return self.http.get("/api/commands/" + jid).json()

    def feed(self):
        return self.http.get(
            "/api/v1/nutrition/changes", headers={"authorization": "Bearer " + self.token}
        ).json()["changes"]

    def test_api_picks_device_zone_and_three_local_not_three_elapsed_utc_hours(self):
        cases = {
            "2026-03-28T22:59:00Z": "2026-03-28",  # 23:59
            "2026-03-28T23:00:00Z": "2026-03-28",  # 00:00
            "2026-03-29T00:59:00Z": "2026-03-28",  # 01:59, then jumps to 03
            "2026-03-29T01:00:00Z": "2026-03-29",
            "2026-10-25T00:59:00Z": "2026-10-24",  # both occurrences of 02:59
            "2026-10-25T01:59:00Z": "2026-10-24",
            "2026-10-25T02:00:00Z": "2026-10-25",
            "2026-12-31T23:30:00Z": "2026-12-31",  # Jan 1 00:30, previous year
        }
        for iso, expected in cases.items():
            instant = datetime.fromisoformat(iso)
            self.assertEqual(local_day(instant.astimezone(ZoneInfo("Europe/Madrid"))).isoformat(), expected)
            with patch("portion.app.datetime", wraps=datetime) as dt:
                dt.now.side_effect = lambda z: instant.astimezone(z)
                response = self.http.get(
                    "/api/profile", headers={"x-device-timezone": "Europe/Madrid"}
                ).json()
                self.assertEqual((response["today"], response["timezone"]), (expected, "Europe/Madrid"))
        with self.store.open() as db:
            self.assertEqual(read_profile(db)["timezone"], "UTC")  # no cross-device preference writes
        self.assertEqual(
            self.http.get("/api/profile", headers={"x-device-timezone": "Not/AZone"}).status_code, 422
        )

    def test_grain_of_old_entries_and_new_calendar_edits(self):
        civil, diary = "2026-12-31", "2026-12-30"
        legacy = {
            "external_id": "legacy",
            "food_id": "demo-oats",
            "day": civil,
            "quantity": 100,
            "local_time": "01:30",
        }
        self.http.post("/api/entries", json=legacy).raise_for_status()
        current = {
            **legacy,
            "external_id": "new",
            "day": diary,
            "calendar_day": civil,
            "occurred_at": "2026-12-31T00:30:00Z",
        }
        self.http.post(
            "/api/entries", json=current, headers={"x-device-timezone": "Europe/Madrid"}
        ).raise_for_status()
        d = self.http.get("/api/days/" + diary).json()
        self.assertEqual((d["count"], d["totals"]["kcal"]["value"]), (1, 300))
        self.assertEqual(self.http.get("/api/days/" + civil).json()["entries"][0]["external_id"], "legacy")
        p = self.http.get("/api/series", params={"end": civil, "days": 2}).json()["items"]
        self.assertEqual([x["totals"]["kcal"]["value"] for x in p], [300, 300])
        self.assertEqual([x["day"] for x in self.http.get("/api/history").json()["items"]], [civil, diary])
        old, new = self.feed()
        self.assertEqual((old["day"], old["timezone"]), (civil, "UTC"))
        self.assertNotIn("diary_day", old)
        self.assertEqual(
            (new["day"], new["diary_day"], new["timezone"], new["local_time"]),
            (civil, diary, "Europe/Madrid", "01:30"),
        )
        self.http.put(
            "/api/entries/legacy",
            json={"revision": 1, "day": civil, "quantity": 120, "local_time": "01:30"},
        ).raise_for_status()
        self.assertNotIn("calendar_day", self.http.get("/api/days/" + civil).json()["entries"][0])
        self.http.put(
            "/api/entries/new",
            json={"revision": 1, "day": diary, "quantity": 120, "local_time": "01:30"},
            headers={"x-device-timezone": "Asia/Tokyo"},
        ).raise_for_status()
        self.assertEqual(self.feed()[-1]["timezone"], "Europe/Madrid")
        with self.store.open() as db:
            payload = export_pack(db)
        with tempfile.TemporaryDirectory() as dest:
            fresh = store_at(dest)
            import_pack(fresh, Transfer.model_validate(payload), True)
            self.assertEqual(
                import_pack(fresh, Transfer.model_validate(payload), False)["entries"]["same"], 2
            )
            with fresh.open() as db:
                self.assertEqual(export_pack(db)["entries"], payload["entries"])
        cleared = self.http.put(
            "/api/entries/new",
            json={"revision": 2, "day": diary, "quantity": 120, "local_time": None, "calendar_day": civil},
        ).json()
        self.assertIsNone(cleared["local_time"])
        self.assertNotIn("occurred_at", cleared)
        self.assertEqual(self.feed()[-1]["day"], civil)

    def test_codex_saves_device_instant_and_zone_before_queue_or_confirmation(self):
        old = self.submit("overnight-one", "2026-10-24", "2026-10-25T01:30:27Z", "Europe/Madrid")
        # A profile change after submitting must not reinterpret this queued request.
        self.http.put("/api/profile", json={"timezone": "Pacific/Honolulu"}).raise_for_status()

        def madrid(ctx):
            self.assertEqual(
                (ctx["today"], ctx["calendar_today"], ctx["local_clock"], ctx["profile"]["timezone"]),
                ("2026-10-24", "2026-10-25", "02:30", "Europe/Madrid"),
            )
            return plan(
                day=ctx["selected_day"],
                food_id=None,
                new_food={"name": "Тестовый суп", "unit": "g", "base_qty": 100, "nutrients": {"kcal": 50}},
            )

        self.assertEqual(self.run_job(old, madrid)["state"], "review")
        self.http.post(
            "/api/commands/" + old + "/apply", headers={"x-device-timezone": "Asia/Tokyo"}
        ).raise_for_status()
        item = self.http.get("/api/days/2026-10-24").json()["entries"][0]
        self.assertEqual(
            (item["local_time"], item["calendar_day"], item["timezone"]),
            ("02:30", "2026-10-25", "Europe/Madrid"),
        )
        change = self.feed()[-1]
        self.assertEqual(
            (change["day"], change["local_time"], change["timezone"], change["recorded_timezone"]),
            ("2026-10-25", "02:30", "+01:00", "Europe/Madrid"),
        )
        self.assertEqual(
            datetime.fromisoformat(change["occurred_at"]), datetime.fromisoformat("2026-10-25T01:30:00Z")
        )
        # Repeating the same physical date during a quantity correction must not
        # erase which of the two 02:30 instants was actually recorded.
        self.http.put(
            "/api/entries/" + item["external_id"],
            json={
                "day": item["day"],
                "calendar_day": item["calendar_day"],
                "local_time": item["local_time"],
                "revision": item["revision"],
                "quantity": 60,
            },
        ).raise_for_status()
        edited = self.feed()[-1]
        self.assertEqual(
            (edited["timezone"], edited["occurred_at"]), (change["timezone"], change["occurred_at"])
        )
        later = self.submit("overnight-two", "2026-10-25", "2026-10-25T01:31:00Z", "Asia/Tokyo")
        self.assertEqual(self.run_job(later, lambda ctx: plan(day=ctx["today"]))["state"], "applied")
        ch = self.feed()[-1]
        self.assertEqual(
            (ch["day"], ch["timezone"], ch["local_time"]), ("2026-10-25", "Asia/Tokyo", "10:31")
        )
        # Explicit civil date + clock wins over the page, and goes to preview.
        explicit = self.submit("overnight-explicit", "2026-10-25", "2026-10-25T14:00:00Z", "Asia/Tokyo")
        self.assertEqual(
            self.run_job(
                explicit, lambda _: plan(day="2026-10-25", calendar_day="2026-10-25", local_time="01:05")
            )["state"],
            "review",
        )
        self.http.post("/api/commands/" + explicit + "/apply").raise_for_status()
        ch = self.feed()[-1]
        self.assertEqual(
            (ch["day"], ch["diary_day"], ch["local_time"]), ("2026-10-25", "2026-10-24", "01:05")
        )

        move = self.submit("overnight-reschedule", "2026-10-25", "2026-10-25T14:15:00Z", "Asia/Tokyo")
        result = self.run_job(
            move,
            lambda _: plan(
                "update",
                entry_id=explicit + ":0",
                calendar_day="2026-10-26",
                day="2026-10-26",
                local_time=None,
            ),
        )
        self.assertEqual(result["state"], "review", result)
        self.http.post("/api/commands/" + move + "/apply").raise_for_status()
        changed = self.feed()[-1]
        self.assertEqual(
            (changed["day"], changed["diary_day"], changed["local_time"]),
            ("2026-10-26", "2026-10-25", "01:05"),
        )

    def test_nonexistent_civil_time_or_conflicting_instant_not_saved(self):
        base = {
            "external_id": "bad",
            "food_id": "demo-oats",
            "day": "2026-03-28",
            "calendar_day": "2026-03-29",
            "quantity": 100,
            "local_time": "02:17",
            "timezone": "Europe/Madrid",
        }
        self.assertEqual(self.http.post("/api/entries", json=base).status_code, 409)
        self.assertEqual(
            self.http.post(
                "/api/entries", json={**base, "local_time": "01:17", "occurred_at": "2026-03-30T12:15:00Z"}
            ).status_code,
            409,
        )
        self.assertEqual(self.feed(), [])

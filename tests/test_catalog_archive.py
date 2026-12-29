"""Archive and data quality checks (synthetic ingredients only)."""

import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from portion.app import make_app
from portion.commands import context
from portion.db import Store, export_pack, import_pack
from portion.models import Transfer
from portion.security import password_set
from portion.settings import Settings

DAY = "2030-07-17"
ACTIVE = dict(
    id="sample-ready",
    name="Образец А",
    base_qty=100,
    unit="g",
    nutrients=dict(kcal=130, fat=2, protein=5, carbs=23, sat_fat=1),
)
HIDDEN = dict(
    id="sample-old",
    name="Образец Б",
    base_qty=100,
    unit="g",
    archived=True,
    nutrients=dict(kcal=200, protein=4, carbs=36, fat=4),
)
ENT = dict(day=DAY, external_id="sample-log", food_id=HIDDEN["id"], quantity=100)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        s = self.store = Store(d)
        s.init()
        with s.open(write=True) as c:
            password_set(c, "long-fake-only-password")
        self.pack = Transfer.model_validate(dict(version=1, foods=[ACTIVE, HIDDEN], entries=[ENT]))
        import_pack(s, self.pack, True)
        http = self.http = self.enterContext(
            TestClient(
                make_app(Settings(d, "http://localhost", d / "none.sock"), worker=False),
                base_url="http://localhost",
            )
        )
        http.headers["x-csrf-token"] = http.post(
            "/api/login", json={"password": "long-fake-only-password"}
        ).json()["csrf"]

    def test_scopes_and_immutable_history(self):
        http = self.http

        def ids(url):
            return [x["id"] for x in http.get(url).json()["items"]]

        self.assertEqual(ids("/api/foods"), [ACTIVE["id"]])
        self.assertEqual(ids("/api/foods?scope=archived"), [HIDDEN["id"]])
        self.assertEqual(ids("/api/foods?scope=review"), [HIDDEN["id"]])
        self.assertEqual(
            http.post("/api/entries", json={**ENT, "external_id": "fresh-log"}).status_code, 409
        )
        self.assertFalse(http.post("/api/entries", json=ENT).json()["added"])
        self.assertEqual(http.get("/api/days/" + DAY).json()["confirmed"]["kcal"]["value"], 200)
        with self.store.open() as c:
            ctx, _ = context(
                c, {"text": "Образец Б", "day": DAY, "created": DAY + "T12:00:00+00:00", "reply_to": None}
            )
            self.assertNotIn(HIDDEN["id"], [x["id"] for x in ctx["catalog"]])
            self.assertEqual(ctx["days"][DAY]["entries"][0]["food_id"], HIDDEN["id"])
            full = export_pack(c)
        self.assertEqual(len(full["foods"]), 2)
        self.assertEqual(
            import_pack(self.store, Transfer.model_validate(full), True)["foods"], {"new": 0, "same": 2}
        )

    def test_archive_roundtrip_restore_after_clarification(self):
        http = self.http
        u = "/api/foods/" + HIDDEN["id"]
        f = http.get("/api/food/" + HIDDEN["id"]).json()
        tag = f.pop("etag")
        new = dict(f, archived=False)
        self.assertEqual(http.put(u, json={"food": new, "previous": tag}).status_code, 409)
        new["nutrients"] = {**f["nutrients"], "sat_fat": 0.0}
        new["estimated"] = ["sat_fat"]
        http.put(u, json={"food": new, "previous": tag}).raise_for_status()
        listing = http.get("/api/foods?scope=review").json()
        self.assertEqual(len(listing["items"]), 1)
        self.assertEqual(listing["items"][0]["estimated"], ["sat_fat"])
        self.assertEqual(http.get("/api/foods").json()["total"], 2)
        self.assertEqual(http.get("/api/foods?scope=archived").json()["total"], 0)
        self.assertIsNone(http.get("/api/days/" + DAY).json()["entries"][0]["nutrients"]["sat_fat"])

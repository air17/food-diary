from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
import jwt

from portion import reminders
from portion.app import make_app
from portion.db import export_pack
from portion.security import invite
from portion.settings import Settings

ORIGIN = "https://food.test"
EP = "https://fcm.googleapis.com/fcm/send/fixture-only"


class Reminders(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = make_app(Settings(Path(tmp.name), ORIGIN, Path(tmp.name) / "absent"), worker=False)
        self.store = app.state.store
        self.http = self.enterContext(TestClient(app, base_url=ORIGIN))
        self.login(self.http)
        self.profile = {"endpoint": EP, "times": ["02:20"], "zone": "Europe/Madrid"}

    def login(self, http):
        with self.store.open(write=True) as c:
            key = invite(c)
        r = http.post("/api/device", headers={"Origin": ORIGIN}, json={"code": key})
        http.headers["X-CSRF-Token"] = r.json()["csrf"]

    def test_schedule_dst_persistence_and_device_scoped_snooze(self):
        t = int(datetime.fromisoformat("2027-10-31T02:20:00+02:00").timestamp())
        self.assertFalse(self.http.get("/api/reminders").json()["enabled"])
        self.http.put("/api/reminders", json=self.profile).raise_for_status()
        with self.store.open(write=True) as c:
            c.execute("UPDATE sessions SET expires=?", (t + 86400,))
            c.execute("UPDATE reminders SET since=?", (t - 3600,))
        calls = []

        def dispatch(ep, key, origin):
            calls.append(ep)
            return 201

        for stamp in (t, t + 10, t + 60):
            reminders.enqueue(self.store, stamp)
            reminders.send_due(self.store, ORIGIN, stamp, dispatch)
        self.assertEqual(calls, [EP])
        with patch("portion.reminders.time.time", return_value=t + 10):
            eid = self.http.get("/api/reminders/current").json()["id"]
            self.assertTrue(eid)
            url = f"/api/reminders/{eid}/snooze"
            for _ in range(2):
                self.http.post(url).raise_for_status()
            other = self.enterContext(TestClient(self.http.app, base_url=ORIGIN))
            self.login(other)
            self.assertEqual(other.post(url).status_code, 410)
            self.assertIsNone(other.get("/api/reminders/current").json()["id"])
        self.store.init()  # A restart during a snooze must not lose or duplicate it.
        for stamp in (t + 1809, t + 1810, t + 1820, t + 3600):
            reminders.enqueue(self.store, stamp)
            reminders.send_due(self.store, ORIGIN, stamp, dispatch)
        self.assertEqual(calls, [EP, EP])
        self.assertTrue(self.http.get("/api/reminders").json()["enabled"])
        self.http.delete("/api/reminders").raise_for_status()
        with self.store.open() as c:
            self.assertEqual(c.execute("select count(*) from reminder_events").fetchone()[0], 0)

    def test_validation_auth_expiration_and_private_export(self):
        for endpoint in (
            "http://fcm.googleapis.com/a",
            "https://127.0.0.1/a",
            "https://fcm.googleapis.com.other.test/a",
            "https://fcm.googleapis.com:4443/a",
            "https://a@fcm.googleapis.com/a",
        ):
            self.assertEqual(
                self.http.put("/api/reminders", json={**self.profile, "endpoint": endpoint}).status_code,
                422,
            )
        for override in (
            {"times": []},
            {"times": ["25:11"]},
            {"times": ["09:00", "09:00"]},
            {"zone": "No/Such"},
        ):
            self.assertEqual(
                self.http.put("/api/reminders", json={**self.profile, **override}).status_code, 422
            )
        self.assertEqual(
            self.http.put(
                "/api/reminders", headers={"X-CSRF-Token": "wrong"}, json=self.profile
            ).status_code,
            403,
        )
        self.http.put("/api/reminders", json=self.profile).raise_for_status()
        self.http.post("/api/reminders/zone", json={"zone": "Asia/Tbilisi"}).raise_for_status()
        self.assertEqual(self.http.get("/api/reminders").json()["zone"], "Asia/Tbilisi")
        for _ in range(2):
            self.http.post("/api/reminders/test").raise_for_status()
        with self.store.open() as c:
            archive = json.dumps(export_pack(c))
            self.assertNotIn(EP, archive)
            self.assertNotIn("PRIVATE KEY", archive)
            self.assertEqual(c.execute("select count(*) from reminder_events").fetchone()[0], 1)
        reminders.send_due(self.store, ORIGIN, int(reminders.time.time()), lambda *_: 410)
        self.assertFalse(self.http.get("/api/reminders").json()["enabled"])
        self.http.put("/api/reminders", json=self.profile).raise_for_status()
        self.http.post("/api/logout").raise_for_status()
        with self.store.open() as c:
            self.assertEqual(c.execute("select count(*) from reminders").fetchone()[0], 0)

    def test_vapid_empty_signal_no_redirect_or_diary(self):
        with self.store.open(write=True) as c:
            key = reminders.signing_key(c)
        fake = Mock()
        fake.getresponse.return_value.status = 307
        with patch("portion.reminders.http.client.HTTPSConnection", return_value=fake) as connect:
            self.assertEqual(reminders.deliver(EP, key, ORIGIN), 307)
            connect.assert_called_once_with("fcm.googleapis.com", timeout=5)
        args, kw = fake.request.call_args
        self.assertEqual(args, ("POST", "/fcm/send/fixture-only"))
        self.assertEqual(kw["body"], b"")
        token, public = kw["headers"]["Authorization"].removeprefix("vapid t=").split(", k=")
        self.assertEqual(public, reminders.public_key(key))
        claims = jwt.decode(
            token, key.public_key(), algorithms=["ES256"], audience="https://fcm.googleapis.com"
        )
        self.assertEqual(claims["sub"], ORIGIN)

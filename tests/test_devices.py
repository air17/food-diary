import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from portion.app import make_app
from portion.settings import Settings
from portion import security


class Devices(unittest.TestCase):
    def test_device(self):
        origin = "https://food.test"
        with (
            tempfile.TemporaryDirectory() as t,
            TestClient(
                make_app(Settings(Path(t), origin, Path(t) / "sock"), worker=False), base_url=origin
            ) as client,
        ):
            self.assertFalse(client.get("/api/session").json()["password_enabled"])
            with client.app.state.store.open(write=True) as db:
                code = security.invite(db)
                expired = security.invite(db, -1)

            def claim(key, source=origin):
                return client.post("/api/device", json={"code": key}, headers={"Origin": source})

            self.assertEqual(claim(expired).status_code, 401)
            self.assertEqual(claim(code, "https://other.test").status_code, 403)
            r = claim(code)
            self.assertEqual(r.status_code, 200)
            cookie = r.headers["set-cookie"]
            for attr in ["__Host-", "Secure", "HttpOnly", "SameSite=strict", "Max-Age=31536000"]:
                self.assertIn(attr, cookie)
            self.assertNotIn(code, cookie)
            self.assertEqual(claim(code).status_code, 401)
            self.assertEqual(client.get("/api/history").status_code, 200)
            self.assertEqual(
                client.post("/api/logout", headers={"x-csrf-token": r.json()["csrf"]}).status_code, 200
            )
            self.assertEqual(client.get("/api/history").status_code, 401)

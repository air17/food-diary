"""Public manifest and artwork must work on a fresh install and with the old updater."""

import struct
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from portion.app import make_app
from portion.settings import Settings
from tests.test_release import mod


class PwaTest(unittest.TestCase):
    def test_public_launch_and_artwork(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = make_app(Settings(Path(tmp), "http://localhost", Path(tmp) / "none.sock"), worker=False)
            with TestClient(app, base_url="http://localhost") as client:
                self.assertIn('href="/manifest.webmanifest"', client.get("/").text)
                resp = client.get("/manifest.webmanifest")
                self.assertTrue(resp.headers["content-type"].startswith("application/manifest+json"))
                manifest = resp.json()
                self.assertEqual(
                    (manifest["id"], manifest["start_url"], manifest["scope"]), ("/", "/", "/")
                )
                self.assertEqual(manifest["display"], "standalone")
                self.assertEqual({i["sizes"] for i in manifest["icons"]}, {"192x192", "512x512"})
                self.assertIn("maskable", {i["purpose"] for i in manifest["icons"]})
                for item in [*manifest["icons"], {"src": "/pwa/icon-180.png", "sizes": "180x180"}]:
                    resp = client.get(item["src"])
                    self.assertEqual(resp.headers["content-type"], "image/png")
                    self.assertEqual(resp.content[:8], b"\x89PNG\r\n\x1a\n")
                    self.assertEqual(
                        tuple(map(int, item["sizes"].split("x"))), struct.unpack(">II", resp.content[16:24])
                    )
                self.assertEqual(client.get("/pwa/other.png").status_code, 404)
                self.assertEqual(client.get("/sw.js").headers["cache-control"], "no-store")
                self.assertEqual(client.get("/api/export").status_code, 401)
                self.assertEqual(
                    client.get("/api/session").json(), {"authenticated": False, "password_enabled": False}
                )

    def test_old_release_asset_compatibility(self):
        allow = mod("fetch-release.py").safe_runtime
        for path in [
            "portion/pwa.py",
            "portion/pwa_icons.py",
            "portion/web/pwa/worker.js",
            "portion/web/pwa/install.js",
        ]:
            self.assertEqual(allow(f"release/{path}"), path)

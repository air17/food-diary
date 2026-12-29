import importlib.util
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portion import codex
from portion.db import Store, import_pack
from portion.models import Transfer
from tests.test_diary import FOOD, PAY


def mod(file):
    path = Path(__file__).resolve().parents[1] / "deploy" / file
    s = importlib.util.spec_from_file_location("release_module", path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


class ReleaseTest(unittest.TestCase):
    def test_pull_ci_gates(self):
        module = mod("fetch-release.py")
        ok = {
            "head_sha": "a" * 40,
            "head_branch": "main",
            "event": "push",
            "status": "completed",
            "conclusion": "success",
        }
        self.assertTrue(module.green([ok], ok["head_sha"]))
        for k, bad in [
            ("head_sha", "b" * 40),
            ("head_branch", "feature"),
            ("event", "pull_request"),
            ("status", "queued"),
            ("conclusion", "failure"),
        ]:
            self.assertFalse(module.green([{**ok, k: bad}], ok["head_sha"]))
        self.assertFalse(module.green([], ok["head_sha"]))
        self.assertFalse(module.green([{**ok, "conclusion": "failure"}, ok], ok["head_sha"]))

    def test_deploy_allowlist(self):
        allow = mod("fetch-release.py").safe_runtime
        for path in (
            "project/.env",
            "project/private/diary.json",
            "project/portion/../private.py",
            "../data",
            "/project/portion/web/app.js",
            "project/android/build/key.jks",
        ):
            self.assertIsNone(allow(path), path)
        self.assertEqual(allow("one/portion/web/app.js"), "portion/web/app.js")
        self.assertEqual(allow("one/requirements.txt"), "requirements.txt")

    def test_gated_rollback_keeps_failed_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            s = Store(root)
            s.init()
            import_pack(s, Transfer.model_validate({"version": 1, "foods": [FOOD], "entries": [PAY]}), True)
            cp = s.backup(root / "backups" / "stable.sqlite3")
            import_pack(
                s,
                Transfer.model_validate({"version": 1, "entries": [{**PAY, "external_id": "later"}]}),
                True,
            )
            module = mod("recover.py")
            with self.assertRaises(RuntimeError):
                module.restore_into(root, cp, root / "gate")
            (root / "gate").touch()
            module.restore_into(root, cp, root / "gate")
            with s.open() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 1)
            saved = next((root / "failed-upgrades").glob("*/diary.sqlite3"))
            with sqlite3.connect(saved) as old:
                self.assertEqual(old.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 2)


class FullBridgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_real_socket_and_child_fixture(self):
        import asyncio
        import shutil
        import socket
        from portion.settings import Settings
        from tests.test_diary import FIXTURE

        try:
            probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            probe.close()
        except PermissionError:
            if os.environ.get("PORTION_ALLOW_LOCAL_SOCKET_SKIP") == "1" and not os.environ.get(
                "GITHUB_ACTIONS"
            ):
                self.skipTest("Local sandbox denied AF_UNIX; mandatory in GitHub CI and Ubuntu smoke check")
            raise

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "codex"
            shutil.copyfile(FIXTURE, exe)
            exe.chmod(0o700)
            sock = root / "worker.sock"
            s = Settings(root, "http://localhost", sock)
            with patch.dict(os.environ, {"PORTION_SOCKET": str(sock), "PORTION_CODEX_BIN": str(exe)}):
                task = asyncio.create_task(codex.serve())
                try:
                    for _ in range(100):
                        if sock.exists():
                            break
                        await asyncio.sleep(0.01)
                    self.assertTrue(sock.is_socket())
                    self.assertEqual(
                        (await codex.via_socket(s, {"__portion_probe": "isolation"}))["message"], "isolated"
                    )
                    self.assertEqual(
                        (await codex.via_socket(s, {"request": "test-only"}))["message"], "Демо: test-only"
                    )
                finally:
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass


if __name__ == "__main__":
    unittest.main()

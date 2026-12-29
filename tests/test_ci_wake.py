"""No production identities or endpoints. A wake is a hint, never a deployment command."""

import contextlib
import io
import json
import os
import runpy
import subprocess
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
GATE = runpy.run_path(str(ROOT / "deploy/ci-wake-shell.py"))
FLOW = yaml.load((ROOT / ".github/workflows/wake.yml").read_text(), Loader=yaml.BaseLoader)
JOB = FLOW["jobs"]["notify"]


class WakeTest(unittest.TestCase):
    def test_exact_push_workflow_no_circular_gate(self):
        ci = yaml.load((ROOT / ".github/workflows/ci.yml").read_text(), Loader=yaml.BaseLoader)
        self.assertEqual(
            FLOW["on"],
            {"workflow_run": {"workflows": [ci["name"]], "types": ["completed"], "branches": ["main"]}},
        )
        self.assertEqual(FLOW["permissions"], {})
        self.assertEqual(JOB["permissions"], {"contents": "read"})
        self.assertNotIn("concurrency", FLOW)  # A skipped fork event cannot evict a pending production job.
        self.assertTrue(all("uses" not in step for step in JOB["steps"]))  # No PR code/artifact here.
        for guard in (
            "vars.PORTION_WAKE_ENABLED == 'true'",
            "github.repository == 'air17/food-diary'",
            "github.event.workflow_run.head_repository.full_name == github.repository",
            "github.event.workflow_run.path == '.github/workflows/ci.yml'",
            "github.event.workflow_run.event == 'push'",
            "github.event.workflow_run.head_branch == 'main'",
            "github.event.workflow_run.conclusion == 'success'",
            "github.event.workflow_run.head_sha == github.sha",
        ):
            self.assertIn(guard, JOB["if"].split(" && "))
        self.assertEqual(JOB["steps"][1]["if"], "steps.gate.outputs.current == 'true'")
        self.assertNotIn("PORTION_WAKE_PRIVATE_KEY", (ROOT / ".github/workflows/ci.yml").read_text())
        self.assertIn("Unit=portion-update.service", (ROOT / "deploy/portion-ci-wake.path").read_text())

    def test_gate_in_shell_checks_live_branch_and_rejects_bad_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "gh").write_text('#!/bin/sh\nprintf "%s\\n" "$CURRENT"\n')
            (d / "gh").chmod(0o700)
            output = d / "out"
            sha = "1" * 40
            base = {
                "PATH": f"{d}:/usr/bin:/bin",
                "RUNNER_TEMP": tmp,
                "GITHUB_OUTPUT": str(output),
                "GITHUB_REPOSITORY": "example/fixture",
                "TESTED_SHA": sha,
            }
            for current, expected in ((sha, "current=true"), ("2" * 40, "")):
                output.write_text("")
                subprocess.run(
                    ["bash", "-c", JOB["steps"][0]["run"]],
                    env={**base, "CURRENT": current},
                    check=True,
                    capture_output=True,
                )
                self.assertEqual(output.read_text().strip(), expected)
            # Missing pin/key or an invalid port cannot reach SSH.
            for env in (
                {"WAKE_HOST": "fixture.invalid"},
                {"WAKE_HOST": "fixture.invalid", "WAKE_PORT": "70000", "HOST_KEY": "", "PRIVATE_KEY": ""},
            ):
                r = subprocess.run(
                    ["bash", "-c", JOB["steps"][1]["run"]], env={**base, **env}, capture_output=True
                )
                self.assertNotEqual(r.returncode, 0)
            self.assertEqual(list(d.glob("portion-wake.*")), [])

    def test_signal_is_fixed_and_never_creates_a_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            m = Path(tmp) / "request"
            with self.assertRaises(FileNotFoundError):
                GATE["signal"](m)
            m.touch()
            GATE["signal"](m)
            self.assertEqual(m.read_bytes(), b"wake\n")
            link = m.with_name("link")
            link.symlink_to(m)
            with self.assertRaises(OSError):
                GATE["signal"](link)
            for args, original in (
                ([], "wake"),
                (["-c", "anything"], "wake"),
                (["-c", "portion-ci-gate"], None),
                (["-c", "portion-ci-gate"], "wake extra"),
            ):
                self.assertNotEqual(GATE["main"](args, original), 0)

    def test_receipt_requires_verified_current_path_health_and_no_switch(self):
        class Health(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(
                    200 if self.path == "/healthz" and self.headers["Host"] == "fixture.invalid" else 404
                )
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

            def log_message(self, *_):
                pass

        with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Health) as httpd:
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            self.addCleanup(httpd.shutdown)
            d = Path(tmp)
            sha = "a" * 40
            releases = d / "releases"
            target = releases / sha
            target.mkdir(parents=True)
            (target / ".ready").touch()
            current, maintenance = d / "current", d / "maintenance"
            current.symlink_to(target)
            config = {"host": "fixture.invalid", "port": httpd.server_port}

            def read(cfg=config):
                return GATE["receipt"](current, releases, maintenance, cfg)

            self.assertEqual(read(), sha)
            self.assertEqual(read({**config, "host": "other.invalid"}), "pending")
            maintenance.touch()
            self.assertEqual(read(), "pending")
            maintenance.unlink()
            with patch.dict(GATE["receipt"].__globals__, healthy=lambda _: maintenance.touch() or True):
                self.assertEqual(read(), "pending")
            maintenance.unlink()
            (target / ".ready").unlink()
            self.assertEqual(read(), "pending")
            current.unlink()
            outside = d / sha
            outside.mkdir()
            (outside / ".ready").touch()
            current.symlink_to(outside)
            self.assertEqual(read(), "pending")

    def test_valid_shell_has_only_two_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "request").touch()
            (root / "health.json").write_text(json.dumps({}))
            with patch.dict(
                GATE["main"].__globals__, STATE=root, CURRENT=root / "missing", MAINTENANCE=root / "none"
            ):
                with (
                    patch("os.getuid", return_value=os.stat(root).st_uid or 999),
                    patch("pwd.getpwnam") as user,
                ):
                    user.return_value.pw_uid = os.getuid()
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        for command in ("wake", "status"):
                            self.assertEqual(GATE["main"](["-c", "portion-ci-gate"], command), 0)
                    self.assertEqual(buf.getvalue().splitlines(), ["queued", "pending"])

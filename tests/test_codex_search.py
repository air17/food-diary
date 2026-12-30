import asyncio
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portion import codex
from tests.test_diary import FIXTURE
from tests.test_labels import photo
from portion import labels
import json


class WebSearch(unittest.TestCase):
    def run_mock(self, mode, context=None, enabled="live"):
        with tempfile.TemporaryDirectory() as td:
            fixture = Path(td) / "mock.py"
            shutil.copyfile(FIXTURE, fixture)
            fixture.chmod(0o700)
            fixture.with_suffix(".mode").write_text(mode)
            with patch.dict("os.environ", {"PORTION_CODEX_WEB_SEARCH": enabled}):
                return asyncio.run(
                    codex.run(
                        context
                        or {"request": "Synthetic product", "profile": {"private": "private diary"}},
                        str(fixture),
                        timeout=30,
                    )
                )

    def test_search_isolated_then_private_answer(self):
        result = self.run_mock("search_ok")
        self.assertIn("Source found", result["message"])
        self.assertNotIn("public_food_lookup", result)
        self.assertEqual(result["actions"], [])

    def test_search_photo_only_public_name_and_original_unchanged(self):
        result = self.run_mock("search_ok", labels.prepare(json.dumps(photo()).encode()))
        self.assertIn("Source found", result["message"])
        labels.verified(result)

    def test_planner_stays_advice_only(self):
        result = self.run_mock(
            "search_ok",
            {
                "__portion_planner": 1,
                "question": "Synthetic product",
                "profile": {"private": "private values"},
            },
        )
        self.assertEqual(set(result), {"message", "options"})
        self.assertIn("Source found", result["message"])

    def test_catalog_match_uses_only_private_turn(self):
        result = self.run_mock("ok")
        self.assertEqual(result["mode"], "answer")
        self.assertNotIn("public_food_lookup", result)
        self.assertNotIn("Веб-поиск", result["message"])

    def test_no_web_event_or_mode_mismatch_falls_back_to_estimate(self):
        for mode in ("search_missing", "search_config"):
            with self.subTest(mode=mode):
                result = self.run_mock(mode)
                self.assertIn("Веб-поиск не завершён", result["message"])
                self.assertNotIn("Source found", result["message"])

    def test_other_tools_denied_even_in_web_mode(self):
        with self.assertRaises(codex.IsolationError):
            self.run_mock("search_shell")
        with self.assertRaises(codex.IsolationError):
            self.run_mock("private_search")

    def test_probe_and_disabled_switch(self):
        self.assertEqual(self.run_mock("search_ok", codex.LOOKUP_PROBE)["message"], "web search verified")
        with self.assertRaises(codex.ModelError):
            self.run_mock("ok", codex.LOOKUP_PROBE, enabled="disabled")
        self.assertEqual(self.run_mock("ok", enabled="disabled")["mode"], "answer")

    def test_terms_are_bounded_and_obvious_private_identifiers_rejected(self):
        self.assertEqual(
            codex.public_terms(["name@example.com", "https://example.com", "Plain yoghurt 100 g"]),
            ["Plain yoghurt 100 g"],
        )
        self.assertEqual(codex.public_terms(["a" * 121, "2026-12-30", "A product"]), ["A product"])
        self.assertEqual(
            codex.public_terms(["plain yoghurt", "plain yoghurt", "other", "ignored"]),
            ["plain yoghurt", "other"],
        )

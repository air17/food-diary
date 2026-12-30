import asyncio
import os
import shutil
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from portion import codex
from portion.app import make_app
from portion.commands import process_one
from portion.db import Conflict, Missing, Store, export_pack, import_pack
from portion.models import Transfer
from portion.security import password_set
from portion.settings import Settings

FIXTURE = Path(__file__).with_name("mock_codex.py")
DT = "2030-01-02"
FOOD = {
    "id": "demo-oats",
    "name": "Тестовые хлопья",
    "unit": "g",
    "base_qty": 100,
    "nutrients": {"kcal": 300, "protein": 10, "fat": 5, "carbs": 50, "fiber": 4, "sat_fat": None},
    "estimated": ["fiber"],
    "aliases": ["каша"],
    "source": "Синтетический тест",
    "servings": [{"name": "миска", "quantity": 50}],
}
PAY = {
    "external_id": "demo-one",
    "day": DT,
    "local_time": "08:45",
    "food_id": "demo-oats",
    "quantity": 50,
    "meal": "Завтрак",
    "source": "Синтетический тест",
}


def plan(kind="add", **kwargs):
    a = {
        "kind": kind,
        "entry_id": None,
        "food_id": "demo-oats",
        "day": DT,
        "quantity": 50,
        "meal": "Завтрак",
        "status": "confirmed",
        "note": "",
        "new_food": None,
        "local_time": None,
    }
    a.update(kwargs)
    return {"mode": "record", "message": "Одна порция", "actions": [a]}


def store_at(tmp):
    s = Store(tmp)
    s.init()
    with s.open(write=True) as db:
        password_set(db, "not-a-real-password")
    return s


class DiaryTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.s = store_at(self.temp.name)
        self.cfg = Settings(Path(self.temp.name), "http://localhost", Path(self.temp.name) / "offline.sock")
        self.http = TestClient(make_app(self.cfg, worker=False), base_url="http://localhost")
        self.http.__enter__()
        res = self.http.post("/api/login", json={"password": "not-a-real-password"})
        self.assertEqual(res.status_code, 200)
        self.http.headers["x-csrf-token"] = res.json()["csrf"]
        self.http.post("/api/foods", json=FOOD).raise_for_status()

    def tearDown(self):
        self.http.__exit__(None, None, None)
        self.temp.cleanup()

    def add(self, p=None):
        r = self.http.post("/api/entries", json=p or PAY)
        r.raise_for_status()
        return r.json()

    def get(self):
        return self.http.get("/api/days/" + DT).json()

    def create_job(self, key="unique-111", body="каша", **kwargs):
        r = self.http.post("/api/commands", json={"key": key, "day": DT, "text": body, **kwargs})
        r.raise_for_status()
        return r.json()

    def run_job(self, jid, resp):
        async def fake(cfg, ctx):
            return resp(ctx) if callable(resp) else resp

        asyncio.run(process_one(self.s, self.cfg, fake))
        return self.http.get("/api/commands/" + jid).json()

    def test_auth_csrf_origin_and_logout(self):
        bad = self.http.post("/api/entries", json=PAY, headers={"origin": "https://other.invalid"})
        self.assertEqual(bad.status_code, 403)
        self.assertEqual(
            self.http.post("/api/entries", json=PAY, headers={"x-csrf-token": "no"}).status_code, 403
        )
        self.assertEqual(self.http.get("/api/foods", headers={"host": "other.invalid"}).status_code, 400)
        self.http.post("/api/logout").raise_for_status()
        self.assertEqual(self.http.get("/api/foods").status_code, 401)
        self.assertEqual(self.http.get("/api/session").json()["authenticated"], False)

    def test_status_security_headers_body_limit(self):
        self.assertEqual(self.http.get("/healthz").json(), {"status": "ok"})
        self.assertIn("frame-ancestors", self.http.get("/").headers["content-security-policy"])
        self.assertEqual(self.http.post("/api/login", content=b"x" * 110000).status_code, 413)

    def test_manual_unknown_estimated_assumed(self):
        self.add()
        self.assertFalse(self.add()["added"])
        self.add({**PAY, "external_id": "demo-two", "quantity": 100, "status": "assumed"})
        d = self.get()
        self.assertEqual(d["count"], 2)
        self.assertEqual(d["confirmed"]["kcal"]["value"], 150)
        self.assertEqual(d["assumed"]["kcal"]["value"], 300)
        self.assertTrue(d["confirmed"]["fiber"]["estimated"])
        self.assertIsNone(d["confirmed"]["sat_fat"]["value"])
        self.assertEqual(d["confirmed"]["sat_fat"]["missing"], 1)
        self.assertEqual(self.http.post("/api/entries", json={**PAY, "quantity": 150}).status_code, 409)

    def test_portions_round_after_sum(self):
        for i in range(3):
            self.add({**PAY, "quantity": 0.11, "external_id": f"demo-mini{i}"})
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 0.99)

    def test_catalog_update_preserves_history_and_provenance(self):
        self.add()
        f = self.http.get("/api/food/demo-oats").json()
        etag = f.pop("etag")
        f["nutrients"]["kcal"] = 280
        self.http.put("/api/foods/demo-oats", json={"previous": etag, "food": f}).raise_for_status()
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 150)
        self.http.put(
            "/api/entries/demo-one",
            json={"revision": 1, "day": DT, "quantity": 100, "meal": "Обед", "local_time": "13:00"},
        ).raise_for_status()
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 300)
        self.assertEqual(
            self.http.post("/api/entries/demo-one/remove", json={"revision": 1}).status_code, 409
        )
        self.http.post("/api/entries/demo-one/remove", json={"revision": 2}).raise_for_status()
        self.assertEqual(self.get()["count"], 0)

    def test_composite_recipe(self):
        r = self.http.post(
            "/api/recipes",
            json={
                "id": "bowl",
                "name": "Каша на воде",
                "unit": "g",
                "base_qty": 180,
                "recipe": [{"food_id": "demo-oats", "quantity": 50}],
            },
        )
        r.raise_for_status()
        self.assertEqual(r.json()["nutrients"]["kcal"], 150)
        self.add({**PAY, "food_id": "bowl", "quantity": 90})
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 75)
        self.assertIsNone(self.get()["confirmed"]["sat_fat"]["value"])

    def test_codex_defaults_only_new_same_day_entries_to_local_submission_time(self):
        self.http.put("/api/profile", json={"timezone": "Europe/Madrid"}).raise_for_status()
        # In Madrid it is 00:17 on Jan 2, still Jan 1 of the diary.
        d = "2030-01-01"
        with patch("portion.commands.now", return_value="2030-01-01T23:17:09+00:00"):
            j = self.create_job(key="time-default", day=d)

        def model(ctx):
            self.assertEqual((ctx["today"], ctx["calendar_today"]), (d, DT))
            return plan(day=d)

        self.assertEqual(self.run_job(j["id"], model)["state"], "applied")
        entry = self.http.get("/api/days/" + d).json()["entries"][0]
        self.assertEqual(
            (entry["local_time"], entry["timezone"], entry["calendar_day"]), ("00:17", "Europe/Madrid", DT)
        )
        with patch("portion.commands.now", return_value="2030-01-01T23:18:00+00:00"):
            explicit = self.create_job(key="time-explicit", day=d)
            past = self.create_job(key="time-previous", day=d)
        self.assertEqual(self.run_job(explicit["id"], plan(day=d, local_time="08:05"))["state"], "applied")
        self.assertEqual(self.run_job(past["id"], plan(day="2029-12-31"))["state"], "review")
        self.http.post("/api/commands/" + past["id"] + "/apply").raise_for_status()
        older = self.http.get("/api/days/2029-12-31").json()["entries"][0]
        self.assertIsNone(older["local_time"])

    def test_auto_apply_dedupe_and_undo(self):
        j = self.create_job()
        self.assertEqual(j["id"], self.create_job()["id"])
        r = self.run_job(j["id"], plan())
        self.assertEqual(r["state"], "applied", r)
        self.http.post("/api/commands/" + j["id"] + "/apply").raise_for_status()
        self.assertEqual(self.get()["count"], 1)
        self.http.post("/api/commands/" + j["id"] + "/undo").raise_for_status()
        self.assertEqual(self.get()["count"], 0)
        self.create_job("new-intent-key")
        self.assertNotEqual(self.create_job("new-intent-key")["id"], j["id"])

    def test_edits_review_then_apply_then_undo(self):
        self.add()
        j = self.create_job()
        r = self.run_job(j["id"], plan("update", entry_id="demo-one", quantity=100))
        self.assertEqual(r["state"], "review", r)
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 150)
        self.http.post("/api/commands/" + j["id"] + "/apply").raise_for_status()
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 300)
        self.http.post("/api/commands/" + j["id"] + "/undo").raise_for_status()
        self.assertEqual(self.get()["confirmed"]["kcal"]["value"], 150)

    def test_review_stale_revision(self):
        self.add()
        j = self.create_job()
        r = self.run_job(j["id"], plan("remove", entry_id="demo-one"))
        self.assertEqual(r["state"], "review")
        self.http.put(
            "/api/entries/demo-one", json={"revision": 1, "quantity": 40, "day": DT, "meal": "Обед"}
        ).raise_for_status()
        self.assertEqual(self.http.post("/api/commands/" + j["id"] + "/apply").status_code, 409)
        self.assertEqual(self.get()["count"], 1)

    def test_unknown_food_review_and_fibres(self):
        j = self.create_job()
        r = self.run_job(
            j["id"],
            plan(
                food_id=None,
                new_food={
                    "name": "Тестовый суп",
                    "unit": "ml",
                    "base_qty": 100,
                    "nutrients": {"kcal": 20, "fiber": 1},
                },
            ),
        )
        self.assertEqual(r["state"], "review")
        self.assertEqual(self.get()["count"], 0)
        self.http.post("/api/commands/" + j["id"] + "/apply").raise_for_status()
        self.assertTrue(self.get()["confirmed"]["kcal"]["estimated"])

    def test_clarify_followup_and_question(self):
        j = self.create_job()
        r = self.run_job(j["id"], {"mode": "clarify", "message": "Сколько граммов?", "actions": []})
        self.assertEqual(r["state"], "clarify")
        j2 = self.create_job("follow-up-key", "50 г", reply_to=j["id"])

        def fake(ctx):
            self.assertEqual(ctx["clarification"]["question"], "Сколько граммов?")
            return plan()

        self.assertEqual(self.run_job(j2["id"], fake)["state"], "applied")
        j3 = self.create_job("question-key", "Сколько записано?")
        self.assertEqual(
            self.run_job(j3["id"], {"mode": "answer", "message": "150 ккал", "actions": []})["state"],
            "answer",
        )
        self.assertEqual(self.get()["count"], 1)

    def test_full_dialogue_from_original_question_through_review_and_record(self):
        j = self.create_job("chain-start", "Запиши тестовые хлопья за 2030-01-02")
        self.run_job(j["id"], {"mode": "clarify", "message": "Сколько?", "actions": []})
        j2 = self.create_job("chain-second", "две порции", reply_to=j["id"])
        self.assertEqual(self.http.get("/api/commands/" + j["id"]).json()["state"], "continued")
        self.run_job(j2["id"], {"mode": "clarify", "message": "С молоком?", "actions": []})
        j3 = self.create_job("chain-third", "без молока", reply_to=j2["id"])

        def third(ctx):
            self.assertEqual(
                [x["request"] for x in ctx["conversation_history"]],
                ["Запиши тестовые хлопья за 2030-01-02", "две порции"],
            )
            self.assertEqual(
                [x["response"] for x in ctx["conversation_history"]], ["Сколько?", "С молоком?"]
            )
            self.assertEqual(
                ctx["clarification"]["original_request"], "Запиши тестовые хлопья за 2030-01-02"
            )
            self.assertIn("demo-oats", [x["id"] for x in ctx["catalog"]])
            return plan(quantity=100, status="assumed")

        review = self.run_job(j3["id"], third)
        self.assertEqual(review["state"], "review")
        self.assertEqual(len(review["conversation"]), 2)
        j4 = self.create_job("chain-fourth", "точно, 100 г", reply_to=j3["id"])
        self.assertEqual(self.http.post("/api/commands/" + j3["id"] + "/apply").status_code, 409)

        def fourth(ctx):
            self.assertEqual(len(ctx["conversation_history"]), 3)
            self.assertEqual(ctx["conversation_history"][-1]["draft_actions"][0]["quantity"], 100)
            return plan(quantity=100)

        self.assertEqual(self.run_job(j4["id"], fourth)["state"], "applied")
        self.assertEqual(self.get()["count"], 1)
        self.assertEqual(self.get()["entries"][0]["quantity"], 100)
        bad = self.http.post(
            "/api/commands", json={"key": "chain-fifth", "day": DT, "text": "ещё", "reply_to": j4["id"]}
        )
        self.assertEqual(bad.status_code, 409)
        fresh = self.create_job("chain-new", "Свежий вопрос")
        self.assertEqual(fresh["conversation"], [])

    def test_answer_can_continue_and_reset_is_persistent(self):
        j = self.create_job("answer-root", "Что в каталоге?")
        self.run_job(j["id"], {"mode": "answer", "message": "Хлопья", "actions": []})
        j2 = self.create_job("answer-next", "А сколько?", reply_to=j["id"])

        def answer(ctx):
            self.assertEqual(ctx["conversation_history"][0]["response"], "Хлопья")
            return {"mode": "answer", "message": "300 ккал", "actions": []}

        self.run_job(j2["id"], answer)
        self.http.post("/api/commands/" + j2["id"] + "/discard").raise_for_status()
        r = self.http.get("/api/commands?limit=1&day=" + DT).json()["items"][0]
        self.assertEqual(r["state"], "discarded")
        self.assertEqual(len(r["conversation"]), 1)
        j3 = self.create_job("answer-fresh", "Другое")

        def fresh(ctx):
            self.assertNotIn("conversation_history", ctx)
            return {"mode": "answer", "message": "Отдельный вопрос", "actions": []}

        self.run_job(j3["id"], fresh)
        self.assertEqual(self.get()["count"], 0)

    def test_reset_during_inference_prevents_late_write(self):
        j = self.create_job("working-reset", "Добавь хлопья")

        async def late(cfg, ctx):
            self.http.post("/api/commands/" + j["id"] + "/discard").raise_for_status()
            return plan()

        asyncio.run(process_one(self.s, self.cfg, late))
        self.assertEqual(self.http.get("/api/commands/" + j["id"]).json()["state"], "discarded")
        self.assertEqual(self.get()["count"], 0)

    def test_no_branching_or_cross_day_followup(self):
        j = self.create_job("branch-root", "Хлопья")
        self.run_job(j["id"], {"mode": "clarify", "message": "Сколько?", "actions": []})
        payload = {"key": "branch-wrong-day", "day": "2030-01-03", "text": "50", "reply_to": j["id"]}
        self.assertEqual(self.http.post("/api/commands", json=payload).status_code, 409)
        self.create_job("branch-child", "50", reply_to=j["id"])
        self.assertEqual(
            self.http.post("/api/commands", json={**payload, "day": DT, "key": "branch-stale"}).status_code,
            409,
        )

    def test_invalid_multi_action_is_atomic(self):
        j = self.create_job()
        bad = plan()
        bad["actions"].append({**bad["actions"][0], "food_id": "not-found"})
        self.assertEqual(self.run_job(j["id"], bad)["state"], "failed")
        self.assertEqual(self.get()["count"], 0)

    def test_offline_codex_leaves_manual_available(self):
        j = self.create_job()
        asyncio.run(process_one(self.s, self.cfg))
        self.assertEqual(self.http.get("/api/commands/" + j["id"]).json()["state"], "failed")
        self.add()

    def test_history_days_and_chart_no_zero(self):
        self.add()
        self.assertEqual(self.http.get("/api/history").json()["items"][0]["day"], DT)
        days = self.http.get("/api/series?end=" + DT + "&days=7").json()["items"]
        self.assertIsNone(days[0]["confirmed"]["kcal"]["value"])
        self.assertEqual(days[-1]["confirmed"]["kcal"]["value"], 150)

    def test_login_limit(self):
        statuses = [self.http.post("/api/login", json={"password": "bad"}).status_code for _ in range(11)]
        self.assertIn(429, statuses)

    def test_health_bridge_limits_and_replay(self):
        token = self.http.post("/api/settings/bridge-token").json()["token"]
        headers = {"Authorization": "Bearer " + token}
        self.add()
        self.add({**PAY, "external_id": "suggestion", "status": "assumed"})
        feed = self.http.get("/api/v1/nutrition/changes?limit=1", headers=headers).json()
        self.assertTrue(feed["has_more"])
        item = feed["changes"][0]
        self.assertEqual(item["state"], "upsert")
        self.assertEqual(item["local_time"], "08:45")
        self.assertNotIn("source", item)
        self.assertNotIn("note", item)
        page2 = self.http.get(
            "/api/v1/nutrition/changes?after=" + str(feed["next_cursor"]), headers=headers
        ).json()
        self.assertEqual(page2["changes"][0]["state"], "delete")
        self.http.delete("/api/settings/bridge-token").raise_for_status()
        self.assertEqual(self.http.get("/api/v1/nutrition/changes", headers=headers).status_code, 401)


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Store(self.tmp.name)
        self.s.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_idempotence_snapshot_and_standalone_summary(self):
        pack = Transfer.model_validate(
            {
                "version": 1,
                "foods": [FOOD],
                "entries": [PAY],
                "summaries": [{"day": DT, "nutrients": {"kcal": 200}, "source": "fixture"}],
                "review": [{"source": "example", "text": "quantity unknown"}],
            }
        )
        first = import_pack(self.s, pack)
        self.assertEqual(first["entries"]["new"], 1)
        with self.s.open() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 0)
        import_pack(self.s, pack, True)
        second = import_pack(self.s, pack, True)
        self.assertEqual(second["entries"]["same"], 1)
        with self.s.open() as c:
            data = export_pack(c)
        self.assertEqual(data["entries"][0]["nutrients"]["kcal"], 150)
        self.assertEqual(data["summaries"][0]["nutrients"]["kcal"], 200)
        self.assertEqual(import_pack(self.s, Transfer.model_validate(data), True)["entries"]["same"], 1)
        other = Store(Path(self.tmp.name) / "other")
        other.init()
        import_pack(other, Transfer.model_validate(data), True)
        with other.open() as c:
            self.assertEqual(export_pack(c), data)

    def test_conflict_rolls_back_whole_batch(self):
        import_pack(self.s, Transfer.model_validate({"version": 1, "foods": [FOOD]}), True)
        broken = Transfer.model_validate(
            {
                "version": 1,
                "foods": [{**FOOD, "id": "new-food"}],
                "entries": [{**PAY, "food_id": "missing"}],
            }
        )
        with self.assertRaises((Conflict, Missing)):
            import_pack(self.s, broken, True)
        with self.s.open() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM foods").fetchone()[0], 1)

    def test_backup_restore_preserves_known_data(self):
        import_pack(
            self.s, Transfer.model_validate({"version": 1, "foods": [FOOD], "entries": [PAY]}), True
        )
        p = self.s.backup(Path(self.tmp.name) / "copy.sqlite3")
        with sqlite3.connect(p) as c:
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(c.execute("SELECT COUNT(*) FROM entries").fetchone()[0], 1)
        with self.assertRaises(ValueError):
            self.s.backup(p)

    def test_repeated_concurrent_import(self):
        p = Transfer.model_validate({"version": 1, "foods": [FOOD], "entries": [PAY]})
        with ThreadPoolExecutor(2) as pool:
            res = list(pool.map(lambda _: import_pack(self.s, p, True), range(2)))
        self.assertEqual(sum(r["entries"]["new"] for r in res), 1)


class BridgeProtocolTest(unittest.TestCase):
    def run_mock(self, mode, timeout=2):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "mock.py"
            shutil.copyfile(FIXTURE, f)
            f.chmod(0o700)
            f.with_suffix(".mode").write_text(mode)
            with patch.dict(os.environ, {"OPENAI_API_KEY": "must-not-reach-child"}):
                self.assertNotIn("OPENAI_API_KEY", codex.codex_env())
                return asyncio.run(codex.run({"request": "синтетический текст"}, str(f), timeout=timeout))

    def test_happy_protocol(self):
        self.assertEqual(self.run_mock("ok")["mode"], "answer")

    def test_fail_closed_before_private_turn(self):
        for mode in ("env", "hook", "mcp", "apikey"):
            with self.subTest(mode=mode), self.assertRaises(codex.ModelError):
                self.run_mock(mode)

    def test_garbled_and_timeout(self):
        for mode in ("garbled", "timeout"):
            with self.subTest(mode=mode), self.assertRaises(codex.ModelError):
                self.run_mock(mode, timeout=0.4)


if __name__ == "__main__":
    unittest.main()

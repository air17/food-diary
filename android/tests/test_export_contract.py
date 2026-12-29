"""Synthetic contract test between the companion feed and the diary's real HTTP endpoints."""
from pathlib import Path
from fastapi.testclient import TestClient
from portion.app import make_app
from portion.security import password_set
from portion.settings import Settings


def test_mobile_export_contract(tmp_path: Path):
    origin = "https://diary.example"
    app = make_app(Settings(tmp_path, origin, tmp_path / "absent.sock"), worker=False)
    endpoint = "/api/v1/nutrition/changes"
    with TestClient(app, base_url=origin) as owner, TestClient(app, base_url=origin) as phone:
        with app.state.store.open(write=True) as conn:
            password_set(conn, "only-for-local-tests")
        login = owner.post("/api/login", json={"password": "only-for-local-tests"}).json()
        owner.headers.update({"x-csrf-token": login["csrf"]})
        assert phone.get(endpoint).status_code == 401
        token = owner.post("/api/settings/bridge-token").json()["token"]
        phone.headers.update({"authorization": "Bearer " + token})
        assert phone.get("/api/profile").status_code == 401
        assert owner.post("/api/foods", json={"id": "test-item", "name": "Тест", "base_qty": 100,
            "unit": "g", "nutrients": {"kcal": 125, "protein": 3}}).is_success
        entry = {"day": "2026-03-29", "food_id": "test-item", "external_id":"bridge.1",
                 "meal":"Обед", "local_time":"13:15", "quantity":100,"status":"confirmed"}
        assert owner.post("/api/entries", json=entry).is_success
        p = phone.get(endpoint).json()
        a = p["changes"][0]
        assert a["state"] == "upsert" and a["nutrients"]["kcal"] == 125
        assert a["nutrients"]["fiber"] is None and a["local_time"] == "13:15"
        assert a["cursor"] == p["next_cursor"] and p["has_more"] is False
        after = a["cursor"]
        patch = {k: entry[k] for k in ("day", "meal", "local_time", "quantity", "status")}
        patch.update(quantity=200, revision=a["revision"])
        assert owner.put("/api/entries/bridge.1", json=patch).is_success
        b = phone.get(endpoint, params={"after": after}).json()["changes"][0]
        assert b["revision"] > a["revision"] and b["nutrients"]["kcal"] == 250
        assert b["id"] == a["id"] and b["cursor"] > after
        replay = phone.get(endpoint, params={"after": 0}).json()["changes"]
        assert all(x["id"] == a["id"] for x in replay)
        assert [x["cursor"] for x in replay] == sorted(set(x["cursor"] for x in replay))
        assert owner.post("/api/entries/bridge.1/remove", json={"revision":b["revision"]}).is_success
        d = phone.get(endpoint, params={"after": b["cursor"]}).json()["changes"][0]
        assert d["state"]=="delete" and "nutrients" not in d and "name" not in d
        assert d["id"] == b["id"] and d["revision"] > b["revision"]
        assert phone.get(endpoint, params={"after": d["cursor"]}).json()["changes"] == []
        assert owner.delete("/api/settings/bridge-token").is_success
        assert phone.get(endpoint).status_code == 401

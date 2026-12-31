"""Fully isolated mobile/desktop journeys, starting with a normal diary login."""

import os
import socket
import tempfile
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from portion.app import make_app
from portion.db import Store, import_pack
from portion.models import Transfer
from portion.security import password_set
from portion.settings import Settings


def journey(browser, mobile):
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        store = Store(tmp)
        store.init()
        with store.open(write=True) as db:
            password_set(db, "fixture-not-a-secret")
        now = datetime.now(UTC)
        today = (now.date() - timedelta(days=now.hour < 3)).isoformat()
        packet = {
            "version": 1,
            "foods": [
                {
                    "id": "fruit-fixture",
                    "name": "Тестовый фрукт",
                    "unit": "pc",
                    "base_qty": 1,
                    "nutrients": {"kcal": 65, "fiber": 5, "sugar": 3.5, "salt": 0.1},
                    "estimated": ["salt"],
                },
                {
                    "id": "capsule-fixture",
                    "name": "Тестовые капсулы псиллиума",
                    "unit": "pc",
                    "base_qty": 2,
                    "nutrients": {"fiber": 1.2, "kcal": 0},
                },
            ],
            "entries": [{"external_id": "a", "day": today, "food_id": "fruit-fixture", "quantity": 1}],
        }
        import_pack(store, Transfer.model_validate(packet), True)
        server = uvicorn.Server(
            uvicorn.Config(
                make_app(Settings(Path(tmp), origin, Path(tmp) / "absent.sock"), worker=False),
                access_log=False,
                log_level="error",
            )
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        ctx = browser.new_context(
            viewport={"width": 390 if mobile else 1280, "height": 850},
            timezone_id="UTC",
            locale="ru-RU",
            is_mobile=mobile,
            has_touch=mobile,
        )
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(0.025)
            p = ctx.new_page()
            p.goto(origin)
            p.get_by_label("Пароль").fill("fixture-not-a-secret")
            p.get_by_role("button", name="Войти", exact=True).click()
            expect(p.locator("#selectdate")).to_be_visible()
            if p.locator("#selectdate").input_value() != today:
                p.locator("#selectdate").fill(today)
            info = p.locator(".fiber-allowance")
            expect(info).to_contain_text("5 г до поправки · +1 г по умолчанию")
            val = p.locator(".nutrient-row").filter(has=p.locator('[data-goal="fiber"]')).locator("strong")
            expect(val).to_have_text("≈6 г")
            p.locator("#phrase").fill("Не терять черновик")
            info.get_by_role("button").click()
            modal = p.locator("#fiberDay")
            modal.get_by_label("Прибавка, г").fill("0")
            modal.get_by_role("button", name="Сохранить", exact=True).click()
            expect(info).to_contain_text("Без прибавки в этот день.")
            expect(val).to_have_text("5 г")
            expect(p.locator("#phrase")).to_have_value("Не терять черновик")
            info.get_by_role("button").click()
            modal.get_by_role("button", name="По умолчанию").click()
            expect(val).to_have_text("≈6 г")
            nav = p.locator(".bottomnav" if mobile else ".side")
            nav.get_by_role("button", name="Настройки").click()
            routine = p.locator("#fiberRoutine")
            expect(routine.get_by_label("Прибавка, г")).to_have_value("1")
            routine.get_by_label("Прибавка, г").fill("2,5")
            routine.get_by_role("button", name="Сохранить прибавку").click()
            nav.get_by_role("button", name="Дневник", exact=True).click()
            expect(val).to_have_text("≈7,5 г")
            nav.get_by_role("button", name="Обзор").click()
            choices = p.get_by_label("Показатель графика")
            expect(choices.locator('option[value="sugar"], option[value="salt"]')).to_have_count(0)
            choices.select_option("fiber")
            p.locator(f'.trend-day[data-day="{today}"]').click()
            expect(p.locator(".trend-reading")).to_contain_text("≈7,5")
            expect(p.locator("#trend-detail")).to_contain_text("+2,5 г по умолчанию")
            nav.get_by_role("button", name="Дневник", exact=True).click()
            p.get_by_role("button", name="Из списка", exact=True).click()
            p.locator("#picksearch").fill("Тестовые капсулы")
            p.locator("#pickerList button").filter(has_text="Тестовые капсулы").click()
            form = p.locator("#portionForm")
            form.locator("[name=quantity]").fill("2")
            form.locator("[name=day]").fill(today)
            form.locator("button[type=submit]").click()
            expect(info).to_contain_text("Псиллиум уже записан")
            expect(val).to_have_text("6,2 г")
            info.get_by_role("button").click()
            modal.get_by_label("Прибавка, г").fill("0,5")
            modal.get_by_role("button", name="Сохранить", exact=True).click()
            expect(val).to_have_text("6,7 г")
            expect(info).to_contain_text("+0,5 г вручную")
            # A renamed legacy card keeps hidden historical values/flags, but
            # they no longer appear in the diary, catalogue, forms or trend selector.
            row = p.locator(".entryline").filter(has_text="Тестовый фрукт")
            row.locator("summary").click()
            expect(row.locator("dt", has_text="Сахар")).to_have_count(0)
            expect(row.locator("dt", has_text="Соль")).to_have_count(0)
            nav.get_by_role("button", name="Каталог").click()
            card = p.locator(".catalog-card").filter(has_text="Тестовый фрукт")
            card.locator("details summary").click()
            expect(card.get_by_text("Сахар", exact=True)).to_have_count(0)
            expect(card.get_by_text("Соль", exact=True)).to_have_count(0)
            card.get_by_role("button", name="Изменить карточку").click()
            form = p.locator("#foodForm")
            expect(
                form.locator(
                    '[name="sugar"], [name="salt"], [name="est"][value="salt"], [name="est"][value="sugar"]'
                )
            ).to_have_count(0)
            form.locator('[name="name"]').fill("Тестовый фрукт после правки")
            form.locator('button[type="submit"]').click()
            expect(p.get_by_text("Тестовый фрукт после правки", exact=True)).to_be_visible()
            old_card = ctx.request.get(origin + "/api/food/fruit-fixture").json()
            assert old_card["nutrients"]["sugar"] == 3.5 and old_card["nutrients"]["salt"] == 0.1
            assert "salt" in old_card["estimated"]
            assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            print(
                "Fiber correction, skip/reset, defaults, overview and deduplication OK",
                "mobile" if mobile else "desktop",
            )
        finally:
            ctx.close()
            server.should_exit = True
            thread.join(timeout=5)


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None, headless=True)
        for mobile in (True, False):
            journey(browser, mobile)
        browser.close()

"""Exercises actual UI via same-origin HTTP. Usage after running tests.ui_fixture."""

import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect


def run(origin):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None, headless=True)
        for label, width, height in [("desktop", 1366, 900), ("mobile", 390, 844)]:
            ctx = browser.new_context(
                viewport={"width": width, "height": height},
                is_mobile=label == "mobile",
                has_touch=label == "mobile",
            )
            page = ctx.new_page()
            failures = []
            page.on("pageerror", lambda e: failures.append(str(e)))
            page.goto(origin)
            page.get_by_label("Пароль").fill("demo-browser-test-only")
            page.get_by_role("button", name="Войти", exact=True).click()
            expect(page.get_by_role("heading", name="Сегодня")).to_be_visible()
            # Each viewport uses a distinct testing date and empty, synthetic dataset.
            day = "2030-01-02" if label == "desktop" else "2030-01-03"
            page.locator("#selectdate").fill(day)
            expect(page.locator("#selectdate")).to_have_value(day)
            expect(page.get_by_role("heading", name="Дневник", exact=True)).to_be_visible()
            page.locator("#phrase").fill("Овсяные хлопья, 50 г")
            page.get_by_role("button", name="Отправить").click()
            expect(page.locator("#jobarea")).to_contain_text("Записано", timeout=15000)
            expect(page.locator(".hero .value b")).to_have_text("150")
            expect(page.locator(".entryline")).to_have_count(1)
            page.locator(".entryline summary").click()
            expect(page.locator(".entryline[open]")).to_contain_text("Клетчатка")
            page.get_by_role("button", name="Исправить", exact=True).click()
            page.locator("#editForm input[name=quantity]").fill("100")
            page.locator("#editForm button[type=submit]").click()
            expect(page.locator(".hero .value b")).to_have_text("300")
            cap = os.getenv("PORTION_CAPTURES")
            if cap:
                Path(cap).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(cap) / f"portion-{label}.png"), full_page=False)
            nav = page.locator(".side" if label == "desktop" else ".bottomnav")
            nav.get_by_role("button", name="Каталог").click()
            page.locator("#searchfood").fill("овсян")
            expect(page.locator(".catalog-card")).to_have_count(1)
            page.locator("#searchfood").fill("нет-такой-еды")
            expect(page.locator(".catalog-card")).to_have_count(0)
            page.locator("#searchfood").fill("")
            expect(page.locator(".catalog-card")).to_have_count(1)
            page.locator(".catalog-card").get_by_role("button", name="Добавить порцию").click()
            expect(page.get_by_role("dialog")).to_be_visible()
            page.locator("#portionForm input[name=quantity]").fill("25")
            page.locator("#portionForm button[type=submit]").click()
            expect(page.locator(".hero .value b")).to_have_text("375")
            nav.get_by_role("button", name="История").click()
            expect(page.locator('[data-action=date][data-day="' + day + '"]')).to_be_visible()
            page.locator('[data-action=date][data-day="' + day + '"]').click()
            expect(page.locator(".hero .value b")).to_have_text("375")
            nav.get_by_role("button", name="Обзор").click()
            expect(page.locator(".bars")).to_be_visible()
            page.get_by_role("button", name="30 дней").click()
            expect(page.locator(".bars")).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1"), (
                "horizontal overflow"
            )
            nav.get_by_role("button", name="Настройки").click()
            expect(page.get_by_role("heading", name="Android · Health Connect")).to_be_visible()
            page.get_by_role("button", name="Выйти", exact=True).click()
            expect(page.locator("#loginForm")).to_be_visible()
            assert not failures, failures
            ctx.close()
            print(
                f"{label}: login, Codex, edit, manual entry, catalog search, history, overview, settings, logout OK"
            )
        browser.close()


if __name__ == "__main__":
    run(os.environ.get("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))

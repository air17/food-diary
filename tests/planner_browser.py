"""Full planner journey against an isolated authenticated server with a deterministic Codex boundary."""

import os
from pathlib import Path
from playwright.sync_api import sync_playwright, expect


def run():
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None)
        for width in (390, 1280):
            ctx = browser.new_context(viewport={"width": width, "height": 844}, timezone_id="Europe/Madrid")
            page = ctx.new_page()
            page.clock.install(time="2031-07-02T00:15:00+02:00")
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(os.environ.get("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))
            page.get_by_label("Пароль").fill("demo-browser-test-only")
            page.get_by_role("button", name="Войти", exact=True).click()
            nav = page.locator(".bottomnav" if width == 390 else ".side")
            nav.get_by_role("button", name="План", exact=True).click()
            expect(page.get_by_role("heading", name="План на сегодня")).to_be_visible()

            def read(url):
                return page.evaluate("url => fetch(url).then(r=>r.json())", url)

            before = read("/api/export")
            url = "/api/planner/2031-07-01"
            start = read(url)["actual"]["totals"]["kcal"]["value"]
            page.get_by_role("button", name="Из каталога").click()
            page.get_by_role("searchbox", name="Найти блюдо").fill("овсян")
            expect(page.locator("#plan-foods button").first).to_contain_text("Порция: 50 г · 150 ккал")
            page.locator("#plan-foods button").first.click()
            expect(page.get_by_label("Количество, г")).to_have_value("50")
            expect(page.locator(".portion-preview")).to_have_text("Выбрано: 50 г · 150 ккал")
            page.get_by_label("Количество, г").fill("25")
            expect(page.locator(".portion-preview")).to_have_text("Выбрано: 25 г · 75 ккал")
            page.get_by_role("button", name="Миска · 50 г").click()
            expect(page.get_by_label("Количество, г")).to_have_value("50")
            page.get_by_label("Количество, г").fill("25")
            page.get_by_role("button", name="Добавить в план").click()
            expect(page.locator("[data-plan-item]")).to_have_count(1)
            assert read(url)["projected"]["totals"]["kcal"]["value"] == start + 75
            page.get_by_role("button", name="Спросить Codex").click()
            page.get_by_role("button", name="В план", exact=True).click()
            page.get_by_role("button", name="Добавить в план").click()
            expect(page.locator("[data-plan-item]")).to_have_count(2)
            assert read("/api/export") == before
            page.reload()
            nav.get_by_role("button", name="План", exact=True).click()
            expect(page.locator("[data-plan-item]")).to_have_count(2)
            row = page.locator("[data-plan-item]").last
            row.get_by_role("button", name="Порция").click()
            page.get_by_label("Количество, г").fill("50")
            page.get_by_role("button", name="Изменить порцию").click()
            expect(row).to_contain_text("50 г")
            row.get_by_role("button", name="Съедено").click()
            page.get_by_role("button", name="Отмена").click()
            assert read("/api/export") == before
            assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth+1")
            if out := os.getenv("PORTION_SCREENSHOTS"):
                page.screenshot(path=str(Path(out) / f"plan-{width}.png"), full_page=True)
            page.locator("[data-plan-item]").first.get_by_role("button", name="Убрать").click()
            expect(page.locator("[data-plan-item]")).to_have_count(1)
            row.get_by_role("button", name="Съедено").click()
            page.get_by_role("button", name="Записать", exact=True).click()
            expect(page.locator("[data-plan-item]")).to_have_count(0)
            assert read(url)["actual"]["totals"]["kcal"]["value"] == start + 50
            nav.get_by_role("button", name="Обзор").click()
            page.locator("#trend-end").fill("2031-07-01")
            page.locator('.trend-day[data-day="2031-07-01"]').click()
            expect(page.locator("#overview-meals")).to_contain_text("Демо-блюдо")
            assert not errors, errors
            ctx.close()
        browser.close()


if __name__ == "__main__":
    run()

"""Exercises actual UI via same-origin HTTP. Usage after running tests.ui_fixture."""

import io
import os
from PIL import Image
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

from tests.entry_form_journey import check_entry_form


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
            page.locator("#searchfood").fill("овсян")
            expect(page.locator(".catalog-card")).to_have_count(1)
            card = page.locator(".catalog-card")
            expect(card.locator(".catalog-portion")).to_have_text("Порция: 50 г · 150 ккал")
            expect(card.locator(".secondary")).to_contain_text("Б 5")
            expect(card.locator(".catalog-details summary")).to_have_text("Все показатели за 100 г")
            card.get_by_role("button", name="Добавить порцию").click()
            expect(page.get_by_role("dialog")).to_be_visible()
            form = page.locator("#portionForm")
            expect(form.locator("input[name=quantity]")).to_have_value("50")
            expect(form.locator(".portion-preview")).to_have_text("Выбрано: 50 г · 150 ккал")
            expect(form.locator('[data-nutrient="protein"] b')).to_have_text("5 г")
            expect(form.locator('[data-nutrient="fiber"] b')).to_have_text("≈2 г")
            expect(form.get_by_role("button", name="Миска · 50 г")).to_have_attribute(
                "aria-pressed", "true"
            )
            form.locator("input[name=quantity]").fill("")
            expect(form.locator(".portion-preview")).to_have_text("Укажи количество")
            form.locator("input[name=quantity]").fill("25")
            expect(form.locator(".portion-preview")).to_have_text("Выбрано: 25 г · 75 ккал")
            expect(form.locator('[data-nutrient="protein"] b')).to_have_text("2,5 г")
            expect(form.locator('[data-nutrient="fat"] b')).to_have_text("1,25 г")
            expect(form.get_by_role("button", name="Миска · 50 г")).to_have_attribute(
                "aria-pressed", "false"
            )
            page.locator("#portionForm button[type=submit]").click()
            expect(page.locator(".hero .value b")).to_have_text("375")
            # Archiving only hides the reusable card; its diary entry and edits survive.
            nav.get_by_role("button", name="Каталог").click()
            oats = page.locator(".catalog-card").filter(has_text="Овсяные хлопья")
            expect(oats.locator(".catalog-portion")).to_have_text("Порция: 50 г · 150 ккал")
            expect(oats.locator(".portion-other")).to_contain_text("25 г")
            oats.get_by_role("button", name="Изменить карточку").click()
            page.locator("#foodForm [name=archived]").check()
            page.locator("#foodForm button[type=submit]").click()
            expect(oats).to_have_count(0)
            page.locator("#catalogscope").select_option("archived")
            card = oats
            expect(card).to_contain_text("Карточка в архиве")
            expect(card).to_contain_text("Оценка: клетчатка")
            expect(card.get_by_role("button", name="Добавить порцию")).to_have_count(0)
            card.get_by_role("button", name="Изменить карточку").click()
            page.locator("#foodForm [name=archived]").uncheck()
            page.locator("#foodForm button[type=submit]").click()
            expect(card).to_have_count(0)
            page.locator("#catalogscope").select_option("active")
            expect(card).to_have_count(1)
            nav.get_by_role("button", name="Обзор").click()
            page.get_by_text("Все записанные дни", exact=True).click()
            page.locator('[data-action=archive-day][data-day="' + day + '"]').click()
            expect(page.locator("#overview-meals")).to_contain_text("Овсяные хлопья")
            page.locator("#trend-detail [data-action=date]").click()
            expect(page.locator(".hero .value b")).to_have_text("375")
            nav.get_by_role("button", name="Обзор").click()
            expect(page.locator(".bars")).to_be_visible()
            page.get_by_role("button", name="30 дней").click()
            expect(page.locator(".bars")).to_be_visible()
            expect(page.locator(".trend-day")).to_have_count(30)
            archived = page.locator('.trend-day[data-day="2030-01-01"]')
            (archived.tap if label == "mobile" else archived.click)()
            detail = page.locator("#trend-detail")
            expect(detail.locator(".trend-reading")).to_contain_text("1 875")
            expect(detail).to_contain_text("По отдельным записям: 300")
            archived.focus()
            page.keyboard.press("ArrowRight")
            expect(page.locator(".trend-day[aria-pressed=true]")).to_have_attribute(
                "data-day", "2030-01-02"
            )
            await_archive = page.locator('.trend-day[data-day="2030-01-01"]')
            await_archive.click()
            page.get_by_label("Показатель графика").select_option("protein")
            expect(detail.locator(".trend-reading")).to_contain_text("(?)")
            page.get_by_role("button", name="90 дней").click()
            expect(page.locator(".trend-day")).to_have_count(90)
            expect(page.locator(".trend-day[aria-pressed=true]")).to_have_attribute(
                "data-day", "2030-01-01"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1"), (
                "horizontal overflow"
            )
            detail.get_by_role("button", name="Открыть записи за день →").click()
            expect(page.locator("#selectdate")).to_have_value("2030-01-01")
            expect(page.locator(".hero .value b")).to_have_text("≈1 875")
            # Genuine saved settings: an unset goal removes its scale; uncertain values are never green.
            expect(page.locator('[data-goal="kcal"]')).to_contain_text("Приблизительно")
            nav.get_by_role("button", name="Настройки").click()
            for k in [
                "kcal_goal",
                "protein_min",
                "protein_max",
                "fat_min",
                "fat_max",
                "carbs_min",
                "carbs_max",
                "fiber_min",
                "sat_fat_max",
            ]:
                page.locator('#profile [name="' + k + '"]').fill("")
            page.locator("#profile button[type=submit]").click()
            expect(page.locator("#toast")).to_have_text("Сохранено")
            nav.get_by_role("button", name="Дневник", exact=True).click()
            expect(page.locator(".hero .value b")).to_have_text("≈1 875")
            expect(page.locator(".goal-line")).to_have_count(0)
            nav.get_by_role("button", name="Настройки").click()
            page.locator('#profile [name="kcal_goal"]').fill("375")
            page.locator('#profile [name="fat_max"]').fill("3")
            page.locator('#profile [name="protein_min"]').fill("40")
            page.locator('#profile [name="fiber_min"]').fill("3")
            # The server receives and saves a real PUT. Pause only the JS caller's
            # consumption of its response, so navigation and save completion interleave.
            # Do not toggle network request interception during the diary's parallel GETs.
            page.evaluate("""() => {
                const nativeFetch = window.fetch;
                const gate = new Promise(resolve => { window.releaseProfileSave = resolve; });
                window.fetch = async (...args) => {
                    if (args[0] !== '/api/profile' || args[1]?.method !== 'PUT')
                        return nativeFetch.apply(window, args);
                    window.fetch = nativeFetch;
                    const response = await nativeFetch.apply(window, args);
                    await gate;
                    return response;
                };
            }""")
            with page.expect_response(
                lambda r: r.url.endswith("/api/profile") and r.request.method == "PUT"
            ) as saved:
                page.locator("#profile button[type=submit]").click()
            assert saved.value.ok
            nav.get_by_role("button", name="Дневник", exact=True).click()
            page.evaluate("window.releaseProfileSave()")
            expect(page.locator("#selectdate")).to_be_visible()
            page.locator("#selectdate").fill(day)
            expect(page.locator('[data-goal="kcal"]')).to_have_class("goal-line goal-met")
            expect(page.locator('[data-goal="fat"]')).to_contain_text("Выше")
            expect(page.locator('[data-goal="protein"]')).to_contain_text("До цели")
            expect(page.locator('[data-goal="fiber"]')).to_contain_text("Приблизительно")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
            page.locator("#selectdate").fill(day)
            expect(page.locator(".hero .value b")).to_have_text("375")
            nav.get_by_role("button", name="Дневник").click()
            page.get_by_role("button", name="Фото этикетки", exact=True).click()
            photo = io.BytesIO()
            Image.new("RGB", (18, 12), "white").save(photo, format="PNG")
            image = {"name": "synthetic.png", "mimeType": "image/png", "buffer": photo.getvalue()}
            page.locator("#labelFile").set_input_files(image)
            expect(page.locator("#labelPreview img")).to_be_visible()
            page.get_by_role("button", name="Убрать фото").click()
            expect(page.get_by_role("button", name="Распознать")).to_be_disabled()
            page.locator("#labelFile").set_input_files(image)
            page.locator("#labelPhoto [name=note]").fill("Синтетическое фото")
            page.get_by_role("button", name="Распознать").click()
            expect(page.locator("#foodForm [name=kcal]")).to_have_value("235")
            expect(page.locator("#foodForm [name=protein]")).to_have_value("")
            expect(page.locator("#foodForm [name=est][value=fat]")).to_be_checked()
            expect(page.locator("#foodForm [name=ingredients]")).to_have_value("Тестовый состав")
            # Photo recognition is read-only. Confirm the label, then the actually eaten portion.
            expect(page.locator("#foodForm [name=servings]")).to_have_value("Упаковка = 200")
            name = "Этикетка " + label
            page.locator("#foodForm [name=name]").fill(name)
            page.locator("#foodForm button[type=submit]").click()
            form = page.locator("#portionForm")
            expect(form.locator("[name=quantity]")).to_have_value("200")
            expect(form.locator(".portion-preview")).to_have_text("Выбрано: 200 г · 470 ккал")
            expect(form.locator('[data-nutrient="protein"] b')).to_have_text("Нет данных")
            expect(form.locator('[data-nutrient="fat"] b')).to_have_text("≈6,4 г")
            expect(page.locator(".hero .value b")).to_have_text("375")
            form.locator("[name=quantity]").fill("150")
            expect(form.locator(".portion-preview")).to_have_text("Выбрано: 150 г · 352,5 ккал")
            form.locator("button[type=submit]").click()
            expect(page.locator(".hero .value b")).to_have_text("727,5")
            expect(page.locator(".entryline").filter(has_text=name)).to_have_count(1)
            nav.get_by_role("button", name="Каталог").click()
            page.locator("#searchfood").fill(name)
            card = page.locator(".catalog-card").filter(has_text=name)
            expect(card).to_have_count(1)
            expect(card.locator(".catalog-portion")).to_have_text("Порция: 200 г · 470 ккал")
            expect(card.locator(".portion-other")).to_contain_text("150 г")
            nav.get_by_role("button", name="Дневник").click()
            expect(page.locator(".hero .value b")).to_have_text("727,5")
            nav.get_by_role("button", name="Настройки").click()
            expect(page.get_by_role("heading", name="Android · Health Connect")).to_be_visible()
            page.get_by_role("button", name="Выйти", exact=True).click()
            expect(page.locator("#loginForm")).to_be_visible()
            assert not failures, failures
            ctx.close()
            print(
                f"{label}: login, Codex, edit, manual entry, catalog search, history, overview, settings, logout OK"
            )
        check_entry_form(browser, origin)
        browser.close()


if __name__ == "__main__":
    run(os.environ.get("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))

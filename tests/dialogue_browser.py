"""Full dialogue continuation, reload and explicit reset on both viewports."""

import os

from playwright.sync_api import expect, sync_playwright


def run(origin):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None, headless=True)
        for mobile in (True, False):
            day = "2035-01-07" if mobile else "2035-01-14"
            ctx = browser.new_context(
                viewport={"width": 390 if mobile else 1366, "height": 844 if mobile else 900},
                is_mobile=mobile,
                has_touch=mobile,
                timezone_id="Europe/Madrid",
            )
            p = ctx.new_page()
            errors = []
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.clock.install(time=day + "T12:00:00+01:00")
            p.goto(origin)
            p.get_by_label("Пароль").fill("demo-browser-test-only")
            p.get_by_role("button", name="Войти", exact=True).click()
            expect(p.locator("#selectdate")).to_have_value(day)
            area = p.locator("#jobarea")
            send = p.get_by_role("button", name="Отправить", exact=True)
            reset = p.get_by_role("button", name="Новый вопрос", exact=True)

            def ask(message, result):
                p.locator("#phrase").fill(message)
                send.click()
                expect(area.locator(".notice > strong")).to_have_text(result, timeout=15000)

            ask("Тест диалога: овсяные хлопья", "Нужно уточнение")
            expect(area).to_contain_text("Сколько порций?")
            # Directly type a reply. The previous manual "Ответить" action is not needed.
            ask("две", "Нужно уточнение")
            expect(area).to_contain_text("С молоком?")
            expect(area.locator("summary")).to_have_text("Предыдущие сообщения (1)")
            p.reload()
            expect(area).to_contain_text("С молоком?")
            ask("без молока", "Проверь перед записью")
            expect(area.locator("summary")).to_have_text("Предыдущие сообщения (2)")
            area.locator("summary").click()
            expect(area).to_contain_text("Тест диалога: овсяные хлопья")
            expect(p.locator(".entryline")).to_have_count(0)
            ask("нет, 75 г", "Записано")
            expect(p.locator(".entryline")).to_have_count(1)
            expect(p.locator(".hero .value b")).to_have_text("225")

            # A committed meal is resolved automatically. Plain answers remain
            # active until the user deliberately starts a new question.
            ask("Тест нового вопроса", "Ответ")
            reset.click()
            expect(area).to_be_empty()
            p.reload()
            expect(area).to_be_empty()
            ask("Тест нового вопроса", "Ответ")
            reset.click()
            expect(area).to_be_empty()
            p.locator("#phrase").fill("Тест позднего ответа")
            send.click()
            expect(area.locator(".notice > strong")).to_contain_text("Codex", timeout=10000)
            reset.click()
            expect(area).to_be_empty()
            # Late result must not add anything and must not overwrite new UI.
            p.wait_for_timeout(2400)
            expect(p.locator(".entryline")).to_have_count(1)
            expect(area).to_be_empty()
            ask("Тест нового вопроса", "Ответ")
            assert not errors, errors
            ctx.close()
        browser.close()


if __name__ == "__main__":
    run(os.getenv("PORTION_UI_ORIGIN", "http://127.0.0.1:8767"))

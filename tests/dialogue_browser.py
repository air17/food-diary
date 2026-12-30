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
            # Keep the accepted job pending through 61 seconds of browser time;
            # only the status transport is stubbed. Submission and final response
            # use the real API and throwaway diary.
            reset.click()
            expect(area).to_be_empty()
            checks, posts = [], []
            phase = ["working"]

            def status(route):
                checks.append(phase[0])
                if phase[0] == "working":
                    route.fulfill(json={"id": route.request.url.rsplit("/", 1)[-1], "state": "working"})
                elif phase[0] == "503":
                    route.fulfill(status=503, content_type="text/html", body="Busy")
                else:
                    route.continue_()

            def track_post(req):
                if req.method == "POST" and req.url.endswith("/api/commands"):
                    posts.append(req.url)

            p.route("**/api/commands/*", status)
            p.on("request", track_post)
            p.locator("#phrase").fill("Тест нового вопроса")
            send.click()
            expect(area).to_contain_text("Codex разбирает")
            p.clock.fast_forward(61000)
            phase[0] = "503"
            expect(area).to_contain_text("Повторю автоматически")
            expect(send).to_be_disabled()
            expect(reset).to_be_enabled()
            phase[0] = "ready"
            if mobile:
                # A PWA returning from offline/background checks immediately.
                p.evaluate("window.dispatchEvent(new Event('online'))")
                p.evaluate("window.dispatchEvent(new Event('focus'))")
            # Desktop uses the automatic retry without any focus or reload.
            expect(area).to_contain_text("Независимый вопрос", timeout=10000)
            expect(send).to_be_enabled()
            assert "503" in checks and "ready" in checks
            assert len(posts) == 1
            expect(p.locator(".entryline")).to_have_count(1)
            # Exercise the actual archive review, cancel and apply controls from the diary.
            p.unroute("**/api/commands/*")
            reset.click()
            name = "Тестовые крекеры " + day
            fid = "archived-" + day
            assert p.evaluate(
                """async ([name,id])=>{
              const {csrf}=await fetch('/api/session').then(r=>r.json());
              return (await fetch('/api/foods',{method:'POST',
                headers:{'Content-Type':'application/json','x-csrf-token':csrf},
                body:JSON.stringify({name,id,archived:true,unit:'g',base_qty:100,
                  nutrients:{kcal:380,protein:7,fat:10,carbs:64}})})).ok;
            }""",
                [name, fid],
            )
            ask("Тест восстановления: " + name, "Проверь перед записью")
            expect(area).to_contain_text("Вернуть из архива: " + name)
            expect(area).to_contain_text("Насыщенные жиры ≈2 г")
            expect(area).to_contain_text("Клетчатка ≈4 г")
            reset.click()
            expect(area).to_be_empty()
            expect(p.locator(".entryline")).to_have_count(1)
            ask("Тест восстановления: " + name, "Проверь перед записью")
            area.get_by_role("button", name="Записать", exact=True).click()
            expect(area).to_contain_text("Возвращена: " + name)
            expect(p.locator(".entryline")).to_have_count(2)
            assert not errors, errors
            ctx.close()
        browser.close()


if __name__ == "__main__":
    run(os.getenv("PORTION_UI_ORIGIN", "http://127.0.0.1:8767"))

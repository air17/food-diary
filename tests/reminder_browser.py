"""Real settings/HTTP/service worker on both widths; replace only external push delivery/enrollment."""

import os
from playwright.sync_api import expect, sync_playwright


def run(origin):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None)
        for mobile in [True, False]:
            ctx = browser.new_context(
                is_mobile=mobile,
                has_touch=mobile,
                viewport={"width": 390 if mobile else 1280, "height": 844},
                permissions=["notifications"],
            )
            ctx.add_init_script("""(() => {
              const endpoint="https://fcm.googleapis.com/fcm/send/settings-browser-fixture";
              function subscription(){return {endpoint,unsubscribe:async()=>{sessionStorage.removeItem("fixture-push");return true}}}
              Object.defineProperties(PushManager.prototype,{
                subscribe:{value:async()=>{sessionStorage.setItem("fixture-push","1");return subscription()}},
                getSubscription:{value:async()=>sessionStorage.getItem("fixture-push")?subscription():null}
              });
            })()""")
            page = ctx.new_page()
            page.goto(origin)
            page.get_by_label("Пароль").fill("demo-browser-test-only")
            page.get_by_role("button", name="Войти", exact=True).click()
            expect(page.get_by_role("heading", name="Сегодня")).to_be_visible()
            nav = page.locator(".bottomnav" if mobile else ".side")
            nav.get_by_role("button", name="Настройки").click()
            section = page.locator("#reminder-settings")
            expect(section.get_by_text("Выключены на этом устройстве")).to_be_visible()
            section.get_by_label("Время напоминания 1").fill("12:45")
            section.get_by_role("button", name="Включить уведомления").click()
            expect(section.get_by_text("Настройки сохранены.")).to_be_visible()
            page.reload()
            nav.get_by_role("button", name="Настройки").click()
            expect(section.get_by_label("Время напоминания 1")).to_have_value("12:45")
            section.get_by_role("button", name="Добавить время").click()
            section.get_by_label("Время напоминания 3").fill("16:00")
            section.get_by_role("button", name="Сохранить время").click()
            expect(section.get_by_text("Настройки сохранены.")).to_be_visible()
            section.get_by_role("button", name="Проверить").click()
            expect(section.get_by_text("Проверочное уведомление поставлено в очередь.")).to_be_visible()
            # Real browser and root-scope service worker; simulate only vendor push transport.
            cdp = ctx.new_cdp_session(page)
            registrations = []
            cdp.on(
                "ServiceWorker.workerRegistrationUpdated",
                lambda ev: registrations.extend(ev["registrations"]),
            )
            cdp.send("ServiceWorker.enable")
            page.wait_for_function(
                "async()=>Boolean((await (await fetch('/api/reminders/current')).json()).id)", timeout=45000
            )
            eid = page.evaluate("async()=>(await (await fetch('/api/reminders/current')).json()).id")
            reg = next(
                r
                for r in reversed(registrations)
                if not r.get("isDeleted") and r["scopeURL"] == origin + "/"
            )
            cdp.send(
                "ServiceWorker.deliverPushMessage",
                {"origin": origin, "registrationId": reg["registrationId"], "data": ""},
            )
            page.wait_for_function(
                "async()=>Boolean((await (await navigator.serviceWorker.ready).getNotifications()).some(n=>n.body==='Время записать еду.'))"
            )
            page.goto(origin + "/#reminder=" + eid)
            later = page.get_by_role("button", name="Отложить на 30 минут")
            expect(later).to_be_visible()
            later.click()
            expect(page.locator("#toast")).to_have_text("Отложено на 30 минут.")
            nav.get_by_role("button", name="Настройки").click()
            section.get_by_role("button", name="Выключить").click()
            expect(section.get_by_text("Выключены на этом устройстве")).to_be_visible()
            ctx.close()
        browser.close()


if __name__ == "__main__":
    run(os.environ.get("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))

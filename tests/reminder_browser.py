"""Real UI, HTTP and registered worker; emulate OS permission/display and push transport in CI."""

import os
import subprocess
import sys
import time
from urllib.request import urlopen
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
              // Headless Chromium may have no platform notification centre.
              Object.defineProperty(Notification,"permission",{get:()=>window.fixturePermission || "granted"});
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
            # No real vendor subscription or OS tray is available on a disposable runner.
            # Exercise the actual registered worker's event listeners and the private server.
            # wait_for_function does not poll the resolved value of an async predicate.
            for _ in range(100):
                eid = page.evaluate("async()=>(await (await fetch('/api/reminders/current')).json()).id")
                if eid:
                    break
                page.wait_for_timeout(450)
            assert eid, "The fixture's actual scheduler did not send the test reminder"
            worker = next(w for w in ctx.service_workers if w.url == origin + "/sw.js")
            notice = worker.evaluate("""async() => {
                let shown, complete;
                Object.defineProperty(ServiceWorkerRegistration.prototype,"showNotification",{value:async(title,opts)=>{shown={title,...opts}}});
                const resp = await fetch("/api/reminders/current", {credentials:"same-origin"});
                if (!resp.ok) throw Error("worker current: "+resp.status);
                const e=new Event("push");
                e.waitUntil=p=>complete=p; self.dispatchEvent(e); await complete; return shown;
            }""")
            assert notice["data"]["id"] == eid and notice["body"] == "Время записать еду."
            assert notice["actions"][0]["action"] == "snooze"
            # Capture only the response status while forwarding the real authenticated snooze request.
            assert (
                worker.evaluate(
                    """async(id) => {
              let complete, status=0; const real=self.fetch.bind(self);
              self.fetch=async(...args)=>{const r=await real(...args);if(String(args[0]).endsWith("/snooze"))status=r.status;return r;};
              try{
                const e=new Event("notificationclick"); e.action="snooze";
                e.notification={data:{id},close(){}};e.waitUntil=p=>complete=p;
                self.dispatchEvent(e);await complete;return status;
              }finally{self.fetch=real}
            }""",
                    eid,
                )
                == 200
            )
            page.goto(origin + "/#reminder=" + eid)
            later = page.get_by_role("button", name="Отложить на 30 минут")
            expect(later).to_be_visible()
            later.click()
            expect(page.locator("#toast")).to_have_text("Отложено на 30 минут.")
            nav.get_by_role("button", name="Настройки").click()
            section.get_by_role("button", name="Выключить").click()
            expect(section.get_by_text("Выключены на этом устройстве")).to_be_visible()
            page.evaluate("window.fixturePermission='denied'")
            nav.get_by_role("button", name="Дневник", exact=True).click()
            nav.get_by_role("button", name="Настройки").click()
            expect(section.get_by_role("button", name="Включить уведомления")).to_be_disabled()
            ctx.close()
        browser.close()


def run_isolated():
    # Keep these two additional logins away from the real login limiter exercised
    # by the shared smoke/goal journeys. The fixture creates a throwaway database.
    port = 8769
    origin = f"http://127.0.0.1:{port}"
    proc = subprocess.Popen([sys.executable, "-m", "tests.ui_fixture", "--port", str(port)])
    try:
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError("Reminder fixture failed to start")
            try:
                with urlopen(origin + "/healthz", timeout=1) as r:
                    if r.status == 200:
                        break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("Reminder fixture did not become ready")
        run(origin)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


if __name__ == "__main__":
    run_isolated()

"""Exercise the actual worker and manifest with a throwaway authenticated fixture."""

import os
from playwright.sync_api import expect, sync_playwright


def run(origin):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None)
        for mobile in [False, True]:
            ctx = browser.new_context(
                is_mobile=mobile,
                has_touch=mobile,
                viewport={"width": 390 if mobile else 1200, "height": 844},
            )
            page = ctx.new_page()
            page.goto(origin)
            page.wait_for_function("Boolean(navigator.serviceWorker.controller)")
            manifest = ctx.new_cdp_session(page).send("Page.getAppManifest")
            assert not manifest["errors"], manifest["errors"]
            # The worker must not handle private APIs, online or offline.
            page.get_by_label("Пароль").fill("demo-browser-test-only")
            page.get_by_role("button", name="Войти", exact=True).click()
            expect(page.get_by_role("heading", name="Сегодня")).to_be_visible()
            nav = page.locator(".bottomnav" if mobile else ".side")
            nav.get_by_role("button", name="Настройки").click()
            expect(page.get_by_role("heading", name="Приложение «Порция»")).to_be_visible()
            resp = ctx.request.get(origin + "/api/export")
            assert resp.ok and resp.headers["cache-control"] == "no-store"
            assert page.evaluate("async () => (await fetch('/api/export')).ok")
            assert page.evaluate("async () => (await caches.keys()).length") == 0
            ctx.set_offline(True)
            assert page.evaluate("async () => fetch('/api/export').then(()=>false,()=>true)")
            resp = page.goto(origin + "/")
            assert resp and resp.status == 503
            expect(page.get_by_role("heading", name="Нет связи с дневником")).to_be_visible()
            assert "Овсяные" not in page.content()
            ctx.set_offline(False)
            page.get_by_role("link", name="Попробовать снова").click()
            expect(page.get_by_role("heading", name="Сегодня")).to_be_visible()
            assert page.evaluate("async () => (await caches.keys()).length") == 0
            ctx.close()
        browser.close()


if __name__ == "__main__":
    from tests.reminder_browser import run as reminders

    origin = os.environ.get("PORTION_UI_ORIGIN", "http://127.0.0.1:8766")
    run(origin)
    reminders(origin)

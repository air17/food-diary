"""Run against an isolated loopback diary; no production data."""

import os
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from playwright.sync_api import sync_playwright, expect
from portion.db import Store
from portion.security import invite


def run():
    origin = "http://127.0.0.1:18767"
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        db = Store(tmp)
        db.init()
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None)
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "portion.app:app", "--port", "18767", "--log-level", "error"],
            env=dict(os.environ, PORTION_DATA=tmp, PORTION_ORIGIN=origin),
        )
        try:
            for _ in range(60):
                assert proc.poll() is None
                try:
                    with urlopen(origin + "/healthz"):
                        break
                except OSError:
                    time.sleep(0.1)
            for width in [390, 1366]:
                with db.open(write=True) as c:
                    link = origin + "/#device=" + invite(c)
                page = browser.new_page(viewport={"width": width, "height": 844})
                page.goto(link)
                page.get_by_role("button", name="Сохранить ключ").click(timeout=4000)
                expect(page.locator("#phrase")).to_be_visible()
                assert "#" not in page.url
                page.reload()
                expect(page.locator("#phrase")).to_be_visible()
                # Installing the PWA must not create another copy of a trusted-device
                # key or make authenticated exports available without the network.
                page.wait_for_function("Boolean(navigator.serviceWorker.controller)")
                assert page.evaluate("async () => (await fetch('/api/export')).ok")
                assert page.evaluate("async () => (await caches.keys()).length") == 0
                assert page.evaluate("localStorage.length + sessionStorage.length") == 0
                page.context.set_offline(True)
                assert page.evaluate("async () => fetch('/api/export').then(()=>false,()=>true)")
                offline = page.goto(origin + "/")
                assert offline and offline.status == 503
                expect(page.get_by_role("heading", name="Нет связи с дневником")).to_be_visible()
                expect(page.locator("#phrase")).to_have_count(0)
                page.context.set_offline(False)
                page.get_by_role("link", name="Попробовать снова").click()
                expect(page.locator("#phrase")).to_be_visible()
                nav = page.locator(".bottomnav" if width == 390 else ".side")
                nav.get_by_role("button", name="Настройки").click()
                logout = page.get_by_role("button", name="Выйти", exact=True)
                page.once("dialog", lambda dialog: dialog.dismiss())
                logout.click()
                expect(logout).to_be_visible()
                page.once("dialog", lambda dialog: dialog.accept())
                logout.click()
                expect(page.get_by_text("Для входа открой одноразовую ссылку", exact=False)).to_be_visible()
                assert page.context.request.get(origin + "/api/export").status == 401
                assert page.evaluate("async () => (await caches.keys()).length") == 0
                page.close()
                other = browser.new_page()
                other.goto(link)
                other.get_by_role("button", name="Сохранить ключ").click()
                expect(other.get_by_text("Ссылка уже использована", exact=False)).to_be_visible()
                other.close()
                print(width, "ok")
        finally:
            proc.terminate()
            proc.wait()
            browser.close()


if __name__ == "__main__":
    run()

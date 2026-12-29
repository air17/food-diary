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

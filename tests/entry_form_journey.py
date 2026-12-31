"""Public synthetic fixture: exercise the editable quantity/time flow with touch input."""

import os
from datetime import UTC, datetime
from pathlib import Path

from playwright.sync_api import expect


def check_entry_form(browser, origin):
    ctx = browser.new_context(
        viewport={"width": 390, "height": 844},
        has_touch=True,
        is_mobile=True,
        timezone_id="America/New_York",  # Browser and diary may use different local zones.
        locale="ru-RU",
    )
    try:
        page = ctx.new_page()
        page.clock.set_fixed_time(datetime(2030, 7, 1, 16, 7, tzinfo=UTC))
        page.goto(origin)
        page.get_by_label("Пароль").fill("demo-browser-test-only")
        page.get_by_role("button", name="Войти", exact=True).tap()
        expect(page.get_by_role("heading", name="Сегодня")).to_be_visible()
        auth = {"x-csrf-token": ctx.request.get(origin + "/api/session").json()["csrf"]}
        profile = ctx.request.get(origin + "/api/profile").json()
        for field in ("today", "bridge_enabled"):
            profile.pop(field)
        assert ctx.request.put(
            origin + "/api/profile", headers=auth, data={**profile, "timezone": "Europe/Madrid"}
        ).ok
        fruit = {
            "id": "test-form-fruit",
            "name": "Тестовая хурма",
            "unit": "pc",
            "base_qty": 1,
            "nutrients": {"kcal": 70},
            "servings": [
                {"name": "Пара", "quantity": 2},
                {"name": "Три штуки", "quantity": 3},
                {"name": "Четверть", "quantity": 0.25},
            ],
        }
        try:
            assert ctx.request.post(origin + "/api/foods", headers=auth, data=fruit).ok
            page.reload()  # Fresh app bootstrap must pick up the configured timezone.
            day = "2030-07-01"
            date = page.locator("#selectdate")
            date.fill(day)
            expect(page.get_by_role("heading", name="Сегодня", exact=True)).to_be_visible()
            page.get_by_role("button", name="Из списка", exact=True).tap()
            page.locator("#picksearch").fill(fruit["name"])
            choice = page.locator("#pickerList button").filter(has_text=fruit["name"])
            expect(choice).to_contain_text("Порция: 1 шт. · 70 ккал")
            expect(choice.locator('.portion-readings [data-nutrient="protein"] b')).to_have_text(
                "Нет данных"
            )
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth+1")
            choice.tap()
            form = page.locator("#portionForm")
            amount, clock = form.locator("[name=quantity]"), form.locator("[name=local_time]")
            expect(amount).to_have_value("1")
            expect(amount).to_be_focused()
            expect(clock).to_have_value("12:07")
            if captures := os.getenv("PORTION_CAPTURES"):
                Path(captures).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(captures) / "portion-mobile-new-entry.png"))
            # Deliberately tap BEFORE the digit, as on Android. Backspace must clear it
            # and typing must replace it, not prepend to it or restore a forced '1'.
            amount.tap(position={"x": 3, "y": 12})
            amount.press("Backspace")
            expect(amount).to_have_value("")
            expect(form.locator("button[type=submit]")).to_be_visible()
            form.locator("button[type=submit]").tap()
            expect(form).to_be_visible()
            amount.press_sequentially("0,25")
            expect(amount).to_have_value("0,25")
            amount.press("End")
            amount.press("Backspace")
            amount.press_sequentially("5")
            expect(amount).to_have_value("0,25")
            amount.fill("-2")
            form.locator("button[type=submit]").tap()
            expect(form.locator(".errorline")).to_contain_text("больше нуля")
            expect(form).to_be_visible()
            form.get_by_role("button", name="Пара · 2 шт.", exact=True).tap()
            expect(amount).to_have_value("2")
            amount.tap()
            amount.press_sequentially("1,5")
            expect(amount).to_have_value("1,5")
            # An intentional later tap/edit must keep normal in-place caret behavior.
            amount.press("Home")
            amount.press("Delete")
            amount.press_sequentially("0")
            expect(amount).to_have_value("0,5")
            clock.fill("07:42")
            form.locator("button[type=submit]").tap()
            expect(form).to_have_count(0)
            row = page.locator(".entryline").filter(has_text=fruit["name"])
            expect(row).to_contain_text("07:42")
            expect(row).to_contain_text("0,5 шт.")
            data = ctx.request.get(origin + "/api/days/" + day).json()["entries"]
            entry = next(e for e in data if e["food_id"] == fruit["id"])
            assert (entry["quantity"], entry["local_time"], entry["timezone"]) == (
                0.5,
                "07:42",
                "America/New_York",
            )
            row.locator("summary").tap()
            row.get_by_role("button", name="Исправить", exact=True).tap()
            edit = page.locator("#editForm")
            expect(edit.locator("[name=local_time]")).to_have_value("07:42")
            edit.locator("[name=local_time]").fill("")
            edit.locator("[name=quantity]").fill("1.25")
            edit.locator("button[type=submit]").tap()
            expect(edit).to_have_count(0)
            row.locator("summary").tap()
            row.get_by_role("button", name="Исправить", exact=True).tap()
            expect(edit.locator("[name=local_time]")).to_have_value("")
            expect(edit.locator("[name=quantity]")).to_have_value("1.25")
        finally:
            assert ctx.request.put(origin + "/api/profile", headers=auth, data=profile).ok
        print("Touch: first quantity=1, replace/delete/decimal edits, timezone default, override/clear OK")
    finally:
        ctx.close()

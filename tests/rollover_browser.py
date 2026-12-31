"""Use the actual diary, command worker and test-only database; exercise a travelling device."""

import os
from datetime import date, timedelta

from playwright.sync_api import expect, sync_playwright


def run(origin):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None, headless=True)
        for mobile in (True, False):
            d = date(2034, 1, 7 if mobile else 14)
            old, new = d.isoformat(), (d + timedelta(days=1)).isoformat()
            c = browser.new_context(
                viewport={"width": 390 if mobile else 1366, "height": 844 if mobile else 900},
                is_mobile=mobile,
                has_touch=mobile,
            )
            p = c.new_page()
            travel = c.new_cdp_session(p)
            travel.send("Emulation.setTimezoneOverride", {"timezoneId": "Europe/Madrid"})
            errors = []
            p.on("pageerror", lambda e: errors.append(str(e)))
            p.clock.install(time=old + "T23:58:00+01:00")
            p.goto(origin)
            p.get_by_label("Пароль").fill("demo-browser-test-only")
            p.get_by_role("button", name="Войти", exact=True).click()
            expect(p.get_by_role("heading", name="Сегодня")).to_be_visible()
            auth = {"x-csrf-token": c.request.get(origin + "/api/session").json()["csrf"]}
            previous = c.request.get(origin + "/api/profile").json()
            for field in ("today", "bridge_enabled"):
                previous.pop(field)
            nav = p.locator(".bottomnav" if mobile else ".side")

            def manual():
                p.get_by_role("button", name="Из списка", exact=True).click()
                p.locator("#picksearch").fill("овсян")
                p.locator("#pickerList button").filter(has_text="Овсяные хлопья").click()
                return p.locator("#portionForm")

            try:
                # The device wins over this stale saved fallback. No user has to type a zone.
                assert c.request.put(
                    origin + "/api/profile",
                    headers=auth,
                    data={
                        **previous,
                        "timezone": "Asia/Tokyo",
                        "goal_review_time": "21:00",
                        "protein_min": 100,
                        "protein_max": 120,
                    },
                ).ok
                p.reload()
                expect(p.locator("#selectdate")).to_have_value(old)
                nav.get_by_role("button", name="Настройки").click()
                expect(p.locator("input[name=timezone]")).to_have_count(0)
                nav.get_by_role("button", name="Дневник", exact=True).click()
                p.clock.pause_at(old + "T23:59:59+01:00")
                p.clock.fast_forward(1000)
                expect(p.locator("#selectdate")).to_have_value(old)
                expect(p.locator("#overnight-note")).to_contain_text("До 03:00")
                p.clock.fast_forward(15 * 60000)
                form = manual()
                expect(form.locator("[name=day]")).to_have_value(old)
                expect(form.locator("[name=local_time]")).to_have_value("00:15")
                expect(form.locator(".actual-day")).not_to_have_text("")
                form.locator("[name=quantity]").fill("35")
                form.locator("button[type=submit]").click()
                expect(form).to_have_count(0)
                expect(p.locator(".entryline").filter(has_text="00:15 (+1 день)")).to_have_count(1)
                expect(p.locator("[data-goal=protein]")).to_have_class("goal-line goal-low")
                # A nonstandard review time in the night belongs to the end of this diary day.
                nav.get_by_role("button", name="Настройки").click()
                p.get_by_label("Оценивать недобор после").fill("01:00")
                p.locator("#profile button[type=submit]").click()
                nav.get_by_role("button", name="Дневник", exact=True).click()
                p.clock.fast_forward(15 * 60000)  # 00:30
                expect(p.locator("[data-goal=protein]")).to_have_class("goal-line goal-progress")
                p.locator("#phrase").fill("ночной тест")
                p.get_by_role("button", name="Отправить").click()
                # Advance mocked polling timers while actual test worker handles the request.
                for _ in range(12):
                    p.clock.fast_forward(1000)
                    if "Записано" in p.locator("#jobarea").inner_text():
                        break
                    p.wait_for_timeout(120)
                expect(p.locator("#jobarea")).to_contain_text("Записано")
                stored = c.request.get(origin + "/api/days/" + old).json()["entries"]
                assert all(
                    x["day"] == old and x["calendar_day"] == new and x["timezone"] == "Europe/Madrid"
                    for x in stored
                )
                assert {x["local_time"] for x in stored} == {"00:15", "00:30"}
                p.clock.pause_at(new + "T01:00:00+01:00")
                expect(p.locator("[data-goal=protein]")).to_have_class("goal-line goal-low")
                p.clock.pause_at(new + "T02:59:59+01:00")
                editor = p.locator("#phrase")
                if mobile:
                    editor.fill("Незаконченная запись")
                    editor.focus()
                else:
                    form = manual()
                    form.locator("[name=quantity]").fill("17")
                    form.locator("[name=local_time]").fill("02:48")
                p.clock.fast_forward(1000)
                expect(p.get_by_role("heading", name="Дневник", exact=True)).to_be_visible()
                expect(p.locator("#selectdate")).to_have_value(old)  # draft/form target is pinned
                if mobile:
                    expect(editor).to_have_value("Незаконченная запись")
                    expect(editor).to_be_focused()
                    editor.fill("")
                else:
                    expect(form.locator("[name=day]")).to_have_value(old)
                    expect(form.locator("[name=local_time]")).to_have_value("02:48")
                    form.locator("button[type=submit]").click()
                    expect(form).to_have_count(0)
                expect(p.locator("#selectdate")).to_have_value(new)
                expect(p.get_by_role("heading", name="Сегодня")).to_be_visible()
                expect(p.locator(".entryline")).to_have_count(0)
                expect(p.locator("#overnight-note")).to_be_empty()
                # Switch timezones on an already-open device. On a phone an open
                # default form keeps its instant; on desktop the minute tick detects
                # the new zone without a focus or navigation event.
                if mobile:
                    form = manual()
                    expect(form.locator("[name=local_time]")).to_have_value("03:00")
                travel.send("Emulation.setTimezoneOverride", {"timezoneId": ""})
                travel.send("Emulation.setTimezoneOverride", {"timezoneId": "America/New_York"})
                if mobile:
                    p.evaluate("window.dispatchEvent(new Event('focus'))")
                    expect(form.locator("[name=day]")).to_have_value(old)
                else:
                    p.clock.fast_forward(60000)
                    expect(p.locator("#selectdate")).to_have_value(old)
                    form = manual()
                expect(form.locator("[name=local_time]")).to_have_value("21:00" if mobile else "21:01")
                form.locator("[name=quantity]").fill("25")
                form.locator("button[type=submit]").click()
                expect(form).to_have_count(0)
                stored = c.request.get(origin + "/api/days/" + old).json()["entries"]
                assert stored[-1]["timezone"] == "America/New_York" and stored[-1]["calendar_day"] == old
                assert all(e["timezone"] == "Europe/Madrid" for e in stored[:-1])
                p.clock.pause_at(new + "T02:59:59-05:00")
                if mobile:
                    editor.focus()  # empty input is not a dirty draft
                    p.clock.fast_forward(1000)
                    expect(p.locator("#selectdate")).to_have_value(new)
                    expect(p.locator(".entryline")).to_have_count(0)
                    expect(editor).to_be_focused()
                else:
                    nav.get_by_role("button", name="Обзор").click()
                    expect(p.locator("#trend-end")).to_have_value(old)
                    picked = (d - timedelta(days=1)).isoformat()
                    p.locator(f'.trend-day[data-day="{picked}"]').click()
                    p.clock.fast_forward(1000)
                    expect(p.locator("#trend-end")).to_have_value(old)
                    expect(p.locator(".trend-day[aria-pressed=true]")).to_have_attribute("data-day", picked)
                    nav.get_by_role("button", name="Дневник", exact=True).click()
                # A deliberately selected older page stays selected, including an editable unknown time.
                p.locator("#selectdate").fill("2022-10-04")
                expect(p.get_by_role("heading", name="Дневник", exact=True)).to_be_visible()
                p.clock.fast_forward(8 * 3600 * 1000)
                expect(p.locator("#selectdate")).to_have_value("2022-10-04")
                form = manual()
                expect(form.locator("[name=local_time]")).to_have_value("")
                form.get_by_role("button", name="Отмена").click()
                assert not errors, errors
            finally:
                assert c.request.put(origin + "/api/profile", headers=auth, data=previous).ok
                c.close()
            print(
                ("mobile" if mobile else "desktop")
                + ": midnight, 01:00 review, 03:00, drafts, entries, history and travel OK"
            )
        browser.close()


if __name__ == "__main__":
    run(os.getenv("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))

"""Rendered goal feedback with synthetic final and partial archive totals, no production data."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def contrast(fg, bg):
    def luminance(rgb):
        srgb = [
            int(component.strip()) / 255
            for component in rgb.removeprefix("rgb(").removesuffix(")").split(",")
        ]
        linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in srgb]
        return sum(a * b for a, b in zip(linear, [0.2126, 0.7152, 0.0722], strict=True))

    light, dark = sorted([luminance(fg), luminance(bg)], reverse=True)
    return (light + 0.05) / (dark + 0.05)


def run(origin):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_BIN") or None, headless=True)
        for label, width, height in [("mobile", 390, 844), ("compact", 360, 740), ("desktop", 1366, 900)]:
            ctx = browser.new_context(
                viewport={"width": width, "height": height},
                is_mobile=label != "desktop",
                has_touch=label != "desktop",
                timezone_id="America/New_York",  # Diary fixture uses UTC, local warning uses the device.
            )
            p = ctx.new_page()
            p.clock.install(time="2031-07-01T12:00:00-04:00")
            p.goto(origin)
            p.get_by_label("Пароль").fill("demo-browser-test-only")
            p.get_by_role("button", name="Войти", exact=True).click()
            nav = p.locator(".side" if label == "desktop" else ".bottomnav")
            nav.get_by_role("button", name="Настройки").click()
            settings = {
                "kcal_goal": "2000",
                "goal_review_time": "21:00",
                "protein_min": "100",
                "protein_max": "120",
                "fat_min": "",
                "fat_max": "",
                "carbs_min": "",
                "carbs_max": "",
                "sat_fat_max": "20",
                "fiber_min": "25",
            }
            for key, value in settings.items():
                p.locator(f'#profile [name="{key}"]').fill(value)
            p.locator("#profile button[type=submit]").click()
            expect(p.locator("#toast")).to_have_text("Сохранено")
            nav.get_by_role("button", name="Дневник", exact=True).click()

            def choose_day(day):
                p.locator("#selectdate").fill(day)
                # The input changes before the async diary fetch finishes. Wait for the
                # new heading, not just a state that might also exist on the previous day.
                heading = p.evaluate(
                    """day => new Intl.DateTimeFormat("ru-RU", {
                    weekday: "long", day: "numeric", month: "long", timeZone: "UTC"
                }).format(new Date(day + "T12:00:00Z"))""",
                    day,
                )
                expect(p.locator(".heading .date")).to_have_text(heading)

            today = p.locator("#selectdate").input_value()
            choose_day("2022-10-04")
            balance = p.locator(".balance-card")
            expect(balance.locator(".hero .value b")).to_have_text("≈1 935")
            expect(balance.locator(".balance-score")).to_have_text("В норме: 2 из 4")
            expect(balance.locator('[data-goal="fat"]')).to_have_count(0)
            expect(balance.locator(".untargeted")).to_contain_text("64 г")
            expect(p.get_by_text("Как работает ввод", exact=True)).to_have_count(0)

            def state(key, tone, note, parent=balance):
                line = parent.locator(f'[data-goal="{key}"]')
                expect(line).to_have_class(f"goal-line goal-{tone}")
                expect(line.locator(".goal-caption")).to_contain_text(note)
                colors = line.evaluate("""el => {
                    const surface = el.closest(".goal-surface");
                    return [getComputedStyle(el.querySelector(".goal-caption")).color,
                            getComputedStyle(surface).backgroundColor];
                }""")
                assert contrast(*colors) >= 4.5, (key, colors)
                return colors

            near = state("kcal", "met", "До цели 65 ккал · в пределах 9%")
            red = state("protein", "low", "Ниже цели на 22 г")
            assert state("sat_fat", "over", "Выше на 6 г") == red
            green = state("fiber", "met", "Минимум набран")
            assert near == green and red != green
            # Pixel-visible states, not class names alone. These RGB values are the
            # computed solid foregrounds used by the status and amount on each row.
            assert red[0] == "rgb(159, 50, 65)" and green[0] == "rgb(33, 99, 70)"
            assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            if capture := os.getenv("PORTION_GOAL_CAPTURES"):
                out = Path(capture)
                out.mkdir(parents=True, exist_ok=True)
                expect(p.locator("#toast")).to_have_text("", timeout=6500)
                p.evaluate("scrollTo(0,0)")
                p.screenshot(path=str(out / f"balance-{label}.png"))

            p.evaluate("scrollTo(0,0)")
            add = p.get_by_role("button", name="Записать еду", exact=True)
            assert add.bounding_box()["y"] < height / 3
            add.click()
            expect(p.locator("#phrase")).to_be_focused()

            # With explicitly incomplete evidence, do not erase amounts, or declare a
            # missed floor / safe capped range as a final result. Proven excess remains red.
            choose_day("2022-10-05")
            amber = state("kcal", "working", "До цели 680 ккал")
            assert state("protein", "working", "До цели 22 г") == amber
            assert amber[0] == "rgb(121, 71, 7)"
            state("sat_fat", "over", "Уже выше на 6 г")
            state("fiber", "met", "Минимум набран")
            expect(balance.locator('[data-goal="protein"]')).to_contain_text("По части записей")
            choose_day("2022-10-06")
            expect(balance.locator(".balance-score")).to_have_text("✓ Все цели в норме")
            state("protein", "met", "В диапазоне")
            state("sat_fat", "met", "В пределах")
            # Compare what is already recorded, not whether the user finished the day.
            # Saving a minute-level cutoff must re-arm the timer, without a reload.
            p.clock.pause_at("2031-07-01T19:29:59-04:00")
            nav.get_by_role("button", name="Настройки").click()
            cutoff = p.get_by_label("Оценивать недобор после")
            expect(cutoff).to_have_value("21:00")
            expect(p.locator("#review-time-help")).to_have_text("По местному времени устройства")
            cutoff.fill("19:30")
            with p.expect_response(
                lambda r: r.url.endswith("/api/profile") and r.request.method == "PUT"
            ) as saved:
                p.locator("#profile button[type=submit]").click()
            assert saved.value.json()["profile"]["goal_review_time"] == "19:30"
            nav.get_by_role("button", name="Дневник", exact=True).click()
            choose_day(today)
            expect(p.get_by_role("heading", name="Сегодня")).to_be_visible()
            assert state("protein", "met", "В диапазоне") == green
            assert state("kcal", "met", "До цели 58,5 ккал · в пределах 9%") == green
            assert state("sat_fat", "working", "Уже выше на 1,1 г") == amber
            progress = state("fiber", "progress", "До цели 1,5 г")
            assert progress[0] == "rgb(54, 90, 114)"
            expect(balance.locator(".balance-score")).to_have_text("В норме: 2 из 4")
            expect(balance.locator(".balance-footnote")).to_contain_text("День записан не полностью")
            draft = p.locator("#phrase")
            draft.fill("Черновик без отправки")
            draft.focus()
            p.clock.fast_forward(1000)
            assert p.evaluate("[new Date().getHours(), new Date().getMinutes()]") == [19, 30]
            assert state("fiber", "working", "Ниже цели на 1,5 г") == amber
            expect(balance.locator(".balance-score")).to_have_text("В норме: 2 из 4")
            expect(draft).to_be_focused()
            expect(draft).to_have_value("Черновик без отправки")
            # Moving the cutoff later must take effect in this same open tab.
            nav.get_by_role("button", name="Настройки").click()
            expect(cutoff).to_have_value("19:30")
            cutoff.fill("21:00")
            p.locator("#profile button[type=submit]").click()
            nav.get_by_role("button", name="Дневник", exact=True).click()
            assert state("fiber", "progress", "До цели 1,5 г") == progress
            p.clock.fast_forward(90 * 60 * 1000)
            assert state("fiber", "working", "Ниже цели на 1,5 г") == amber
            # An upper limit can be green on a non-final day too. A missing measurement cannot.
            choose_day("2022-10-08")
            state("kcal", "unknown", "Нет данных")
            assert state("sat_fat", "met", "В пределах") == green
            assert state("protein", "met", "В диапазоне") == green
            expect(balance.locator(".balance-score")).to_have_text("В норме: 2 из 3 с данными")
            # Exactly 95% or 105% of the corresponding boundary is still green;
            # keep the exact difference visible instead of claiming an exact hit.
            choose_day("2022-10-09")
            expect(balance.locator(".balance-score")).to_have_text("✓ Все цели в норме")
            for key, delta in (
                ("kcal", "До цели 100 ккал"),
                ("sat_fat", "Выше на 1 г"),
                ("fiber", "До цели 1,25 г"),
            ):
                pct = 9 if key == "kcal" else 5
                assert state(key, "met", delta + f" · в пределах {pct}%") == green
            assert state("protein", "met", "Выше ориентира на 6 г") == green
            choose_day("2022-10-10")
            state("kcal", "working", "Выше на 100,1 ккал")
            state("protein", "working", "Ниже цели на 5,1 г")
            state("sat_fat", "working", "Выше на 1,1 г")
            state("fiber", "working", "Ниже цели на 1,26 г")
            choose_day("2022-10-11")
            for key in ("kcal", "protein", "sat_fat", "fiber"):
                expect(balance.locator(f'[data-goal="{key}"]')).to_have_class("goal-line goal-working")
            choose_day("2022-10-12")
            state("kcal", "over", "Выше на 200,1 ккал")
            state("protein", "low", "Ниже цели на 10,01 г")
            state("sat_fat", "over", "Выше на 2,01 г")
            state("fiber", "low", "Ниже цели на 2,51 г")
            expect(balance.locator(".balance-score")).to_have_text("В норме: 0 из 4")
            for day, tone in (
                ("2022-10-14", "met"),
                ("2022-10-15", "working"),
                ("2022-10-16", "working"),
                ("2022-10-17", "low"),
            ):
                choose_day(day)
                expect(balance.locator('[data-goal="kcal"]')).to_have_class("goal-line goal-" + tone)
            choose_day("2022-10-07")
            state("kcal", "unknown", "Нет данных")
            expect(balance.locator(".balance-score")).to_have_count(0)
            expect(balance.locator("progress")).to_have_count(0)

            nav.get_by_role("button", name="Обзор").click()
            p.get_by_label("Показатель графика").select_option("protein")
            early = p.locator('.trend-day[data-day="2022-10-04"]')
            (early.click if label == "desktop" else early.tap)()
            detail = p.locator("#trend-detail")
            average = p.locator("#trend-average")
            expect(average.get_by_role("heading", name="Среднее за день")).to_be_visible()
            assert detail.locator(".trend-reading").bounding_box()["y"] < average.bounding_box()["y"]
            assert p.evaluate(
                "!!(document.querySelector('#trend-detail').compareDocumentPosition(document.querySelector('#trend-average')) & Node.DOCUMENT_POSITION_FOLLOWING)"
            )
            state("protein", "low", "Ниже цели на 22 г", detail)
            assert early.locator("rect").evaluate("el => getComputedStyle(el).fill") == "rgb(198, 74, 84)"
            assert (
                p.locator('.trend-day[data-day="2022-10-06"] rect').evaluate(
                    "el => getComputedStyle(el).fill"
                )
                == "rgb(51, 130, 87)"
            )
            expect(detail).to_contain_text("Минимум набран")
            expect(detail).to_contain_text("Выше на 6 г")
            assert p.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            nav.get_by_role("button", name="Настройки").click()
            p.locator('#profile [name="fat_max"]').fill("70")
            p.locator('#profile [name="carbs_max"]').fill("180")
            p.locator("#profile button[type=submit]").click()
            nav.get_by_role("button", name="Дневник", exact=True).click()
            choose_day("2022-10-13")
            assert state("protein", "met", "Выше ориентира на 37 г") == green
            assert state("carbs", "met", "Выше ориентира на 120 г") == green
            assert state("fiber", "met", "Минимум набран") == green
            assert state("fat", "over", "Выше на 10 г") == red
            assert state("kcal", "working", "Выше на 140 ккал") == amber
            assert state("sat_fat", "working", "Выше на 1,3 г") == amber
            expect(balance.locator(".balance-score")).to_have_text("В норме: 3 из 6")
            print(
                f"{label}: counted goals, measured red/amber/green, contrast, archive, missing and chart OK"
            )
            ctx.close()
        browser.close()


if __name__ == "__main__":
    run(os.getenv("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))

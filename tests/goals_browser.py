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
            )
            p = ctx.new_page()
            p.goto(origin)
            p.get_by_label("Пароль").fill("demo-browser-test-only")
            p.get_by_role("button", name="Войти", exact=True).click()
            nav = p.locator(".side" if label == "desktop" else ".bottomnav")
            nav.get_by_role("button", name="Настройки").click()
            settings = {
                "kcal_goal": "2000",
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
            p.locator("#selectdate").fill("2022-10-04")
            balance = p.locator(".balance-card")
            expect(balance.locator(".hero .value b")).to_have_text("≈1 935")
            expect(balance.locator(".balance-score")).to_have_text("В норме: 1 из 4")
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

            amber = state("kcal", "working", "До цели 65 ккал")
            red = state("protein", "low", "Ниже цели на 22 г")
            assert state("sat_fat", "over", "Выше на 6 г") == red
            green = state("fiber", "met", "Минимум набран")
            assert len({tuple(amber), tuple(red), tuple(green)}) == 3
            # Pixel-visible states, not class names alone. These RGB values are the
            # computed solid foregrounds used by the status and amount on each row.
            assert red[0] == "rgb(159, 50, 65)" and green[0] == "rgb(33, 99, 70)"
            assert amber[0] == "rgb(121, 71, 7)"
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
            p.locator("#selectdate").fill("2022-10-05")
            state("kcal", "working", "До цели 680 ккал")
            state("protein", "working", "До цели 22 г")
            state("sat_fat", "over", "Уже выше на 6 г")
            state("fiber", "met", "Минимум набран")
            expect(balance.locator('[data-goal="protein"]')).to_contain_text("По части записей")
            p.locator("#selectdate").fill("2022-10-06")
            expect(balance.locator(".balance-score")).to_have_text("✓ Все цели в норме")
            state("protein", "met", "В диапазоне")
            state("sat_fat", "met", "В пределах лимита")
            p.locator("#selectdate").fill("2022-10-07")
            state("kcal", "unknown", "Нет данных")
            expect(balance.locator(".balance-score")).to_have_count(0)
            expect(balance.locator("progress")).to_have_count(0)

            nav.get_by_role("button", name="Обзор").click()
            p.get_by_label("Показатель графика").select_option("protein")
            early = p.locator('.trend-day[data-day="2022-10-04"]')
            (early.click if label == "desktop" else early.tap)()
            detail = p.locator("#trend-detail")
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
            print(
                f"{label}: counted goals, measured red/amber/green, contrast, archive, missing and chart OK"
            )
            ctx.close()
        browser.close()


if __name__ == "__main__":
    run(os.getenv("PORTION_UI_ORIGIN", "http://127.0.0.1:8766"))

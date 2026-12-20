"""Layout rendering and overlay regressions. Use generated scans and local browser routes only."""
from itertools import combinations
from math import dist

from ui_helpers import application as application, browser_page as browser_page, open_review, playwright


def repeat_layout(page, count):
    """Reuse the two generated scans and their layout data at larger document sizes."""
    def layout(route):
        data = route.fetch().json()
        data["pages"] = [dict(data["pages"][i % 2], index=i) for i in range(count)]
        route.fulfill(json=data)

    def image(route):
        prefix, path = route.request.url.split("/pages/")
        number, rest = path.split("/", 1)
        route.continue_(url=f"{prefix}/pages/{int(number) % 2}/{rest}")

    page.route("**/layout", layout)
    page.route("**/pages/*/image?*", image)


def test_long_layout_only_mounts_scans_and_overlays_near_the_view(page):
    repeat_layout(page, 240)
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    stage = page.locator(".le-scroller")
    for key, number in [("Home", 1), ("End", 240), ("Home", 1)]:
        stage.press(key)
        scan = stage.get_by_alt_text(f"Strana {number}", exact=True)
        playwright.expect(scan).to_be_in_viewport()
        scan.evaluate("image => image.decode()")
        assert stage.locator("img").count() <= 3
        assert 1 <= stage.locator("svg:has(rect)").count() <= 3
        stage.press("b")
        dialog = page.locator(".area-dialog[open]")
        playwright.expect(dialog).to_have_accessible_name(f"Oblasti na straně {number}")
        dialog.press("Escape")


def test_clean_scan_keeps_the_same_zoom_and_position(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    stage = page.locator(".le-scroller")
    stage.press("End")
    # End animates in Chromium. Wait for it to finish before anchoring the zoom.
    page.wait_for_function("""() => {
        const stage = document.querySelector(".le-scroller");
        return stage.scrollTop + stage.clientHeight >= stage.scrollHeight - 1;
    }""")
    scan = stage.get_by_alt_text("Strana 2", exact=True)
    playwright.expect(scan).to_be_in_viewport()
    scan.evaluate("image => image.decode()")
    stage.press("+")
    before = scan.bounding_box()
    toggle = page.get_by_role("button", name="Čistý sken")
    toggle.press("Enter")
    playwright.expect(toggle).to_have_attribute("aria-pressed", "true")
    playwright.expect(stage.locator("svg:visible")).to_have_count(0)
    assert scan.bounding_box() == before
    toggle.click()
    playwright.expect(toggle).to_have_attribute("aria-pressed", "false")
    playwright.expect(stage.locator("svg:visible").last).to_be_in_viewport()
    assert scan.bounding_box() == before


def test_layout_tools_wait_for_release_and_accept_taps_outside_the_icon(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    canvas = page.locator(".le-canvas").first
    lock = canvas.locator("rect").filter(has_text="Zamčeno – AI").first
    rotate = canvas.locator("rect").filter(has_text="Orientace textu").first
    # The first resize replaces the SVG nodes while the scan is mounting.
    playwright.expect(lock).to_be_in_viewport(ratio=0.99)
    box, turn = lock.bounding_box(), rotate.bounding_box()
    assert box["x"] - turn["x"] >= 24
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    unlocked = canvas.locator("rect").filter(has_text="Odemčeno – AI")
    playwright.expect(unlocked).to_have_count(0)
    page.mouse.move(x, y + 35)
    page.mouse.up()
    playwright.expect(unlocked).to_have_count(0)
    # The target extends past the small painted icon, leaving print visible.
    page.touchscreen.tap(x + 10, y)
    playwright.expect(unlocked).to_have_count(1)
    page.touchscreen.tap(turn["x"] + turn["width"] / 2 - 10, y)
    playwright.expect(rotate).to_contain_text("90°")
    stage = page.locator(".le-scroller")
    stage.press("Control+z")
    stage.press("Control+z")
    playwright.expect(unlocked).to_have_count(0)
    playwright.expect(rotate).to_contain_text("otočit o 0°")


def test_width_fit_keeps_the_first_line_when_a_narrow_window_grows(page):
    open_review(page)
    scan = page.locator(".review-viewer .viewer-image").first
    page.set_viewport_size({"width": 320, "height": 620})
    page.wait_for_function("document.querySelector('.review-viewer .viewer-image').offsetWidth < 300")
    page.set_viewport_size({"width": 1280, "height": 720})
    page.wait_for_function("document.querySelector('.review-viewer .viewer-image').offsetWidth > 450")
    stage = page.locator(".review-viewer .viewer-stage")
    assert scan.bounding_box()["y"] >= stage.bounding_box()["y"]


def test_review_distinguishes_articles_with_the_same_order_colour(page):
    def order(route):
        articles = [{"number": i, "id": f"a{i}", "kind": "article",
                     "blocks": [{"bbox": [40, i * 40, 350, i * 40 + 25]}]} for i in range(1, 10)]
        route.fulfill(json={"articles": articles})

    page.route("**/steps/order/overlay/0", order)
    open_review(page)
    page.locator('[data-mode="order"]').click()
    numbers = page.locator(".review-viewer .order-badge text")
    playwright.expect(numbers).to_have_text([str(i) for i in range(1, 10)])
    playwright.expect(page.locator(".review-viewer .order-badge.order-1 text")).to_have_text(["1", "9"])


def test_review_keeps_dense_order_badges_separate_at_the_top_left_corner(page):
    articles = [{"number": i, "id": f"a{i}", "kind": "article",
                 "blocks": [{"bbox": [2, top, 150, top + 10]}]}
                for i, top in enumerate((1, 13, 25), start=1)]
    page.route("**/steps/order/overlay/0", lambda route: route.fulfill(json={"articles": articles}))
    open_review(page)
    page.locator('[data-mode="order"]').click()
    badges = page.locator(".review-viewer .order-badge")
    playwright.expect(badges.locator("text")).to_have_text(["1", "2", "3"])
    circles = []
    blocks = page.locator(".review-viewer .order-block")
    for index, badge in enumerate(badges.all()):
        playwright.expect(badge).to_be_in_viewport(ratio=0.99)
        box = badge.locator("circle").bounding_box()
        radius = box["width"] / 2
        # A free margin exists to the right. Keep each label alongside its own row.
        row = blocks.nth(index).bounding_box()
        assert box["x"] >= row["x"] + row["width"] - 0.1
        assert row["y"] <= box["y"] + radius <= row["y"] + row["height"]
        circles.append(((box["x"] + radius, box["y"] + radius), radius))
    for (a, r), (b, s) in combinations(circles, 2):
        assert dist(a, b) >= r + s - 0.1  # subpixel rounding

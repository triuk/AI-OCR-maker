"""Layout rendering and overlay regressions. Use generated scans and local browser routes only."""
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

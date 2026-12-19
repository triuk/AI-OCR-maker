"""Optional Chromium regressions on generated scans. See docs/agents/ui-check.md."""
from threading import Thread

import pytest
import uvicorn

from layout_pdfs import CROSSING, printed_pdf
from ocrmaker.api import create_api
from ocrmaker.app import listen_socket
from pdfs import scan_pdf
from test_layout_review import started
from test_reading_order import PROGRAMME
from test_tables import export_programme

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture(scope="module")
def application(tmp_path_factory):
    data = tmp_path_factory.mktemp("ui")
    long_pdf = scan_pdf(data / "Archiv.pdf", pages=240, size=(240, 340), dpi=72)
    archive, _, _ = started(data, long_pdf, steps=("import",))
    archive.close()
    layout, _, _ = started(data, printed_pdf(data / "Rozvrzeni.pdf", [CROSSING, CROSSING]))
    layout.close()
    workflow, _ = export_programme(data, PROGRAMME[:6])
    with listen_socket(0, fallback=False) as listener, playwright.sync_playwright() as pw:
        server = uvicorn.Server(uvicorn.Config(create_api(workflow), log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            browser = pw.chromium.launch(executable_path="/usr/bin/chromium")
            yield browser, f"http://127.0.0.1:{listener.getsockname()[1]}/"
            browser.close()
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            workflow.close()


@pytest.fixture
def page(application):
    browser, url = application
    page = browser.new_page(viewport={"width": 1440, "height": 920}, has_touch=True)
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    page.set_default_timeout(6000)
    page.goto(url)
    yield page
    page.close()
    assert not errors


def open_review(page):
    page.locator(".project-card").filter(has_text="zpravodaj").click()
    page.locator('[data-step="review"]').click()
    page.locator(".review-table").wait_for()


def test_narrow_review_leaves_room_for_the_scan_and_project_switching(page):
    open_review(page)
    page.emulate_media(color_scheme="dark")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.locator(".viewer-stage").bounding_box()["y"] < 600
    assert page.evaluate("document.documentElement.scrollWidth") == 390
    playwright.expect(page.locator(".step.selected")).to_be_in_viewport(ratio=0.99)
    page.get_by_role("button", name="Projekty", exact=True).tap()
    project = page.locator(".project-card").filter(has_text="Rozvrzeni")
    # The library refreshes even during keyboard navigation.
    with page.expect_response("**/api/projects") as refresh:
        project.focus()
    refresh.value.finished()
    playwright.expect(project).to_be_focused()
    project.tap()
    page.locator('[data-step="regions"]').tap()
    page.locator(".le-scroller").wait_for()


def test_long_document_mounts_only_nearby_scans(page):
    page.locator(".project-card").filter(has_text="Archiv").click()
    page.locator('[data-step="import"]').click()
    stage = page.locator(".viewer-stage")
    for key, number in [("End", 240), ("Home", 1)]:
        stage.press(key)
        playwright.expect(page.locator(".viewer-page")).to_have_text(f"Strana {number} z 240")
        scan = page.get_by_alt_text(f"Sken strany {number}", exact=True)
        playwright.expect(scan).to_be_in_viewport()
        scan.evaluate("image => image.decode()")
        assert stage.locator("img").count() <= 3


def test_table_word_keeps_the_keyboard_position_after_cancel_and_save(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    words.first.press("ArrowRight")
    word = words.nth(1)
    playwright.expect(word).to_be_focused()
    word.press("Enter")
    editor = page.locator(".word-input")
    editor.press("Escape")
    playwright.expect(word).to_be_focused()
    word.press("Enter")
    editor.fill("nebo")
    editor.press("Control+Enter")
    playwright.expect(word).to_have_text("nebo")
    playwright.expect(word).to_be_focused()


def test_note_can_be_created_and_moved_without_dragging(page):
    open_review(page)
    page.locator('[data-tab="notes"]').click()
    area = page.locator("[data-area]")
    area.press("Enter")
    x = page.locator('.area-dialog[open] [name="x"]')
    x.fill("24.5")
    x.press("Enter")
    text = page.locator(".note-input")
    text.fill("Ověřit datum")
    text.press("Control+Enter")
    note = page.locator("[data-note]")
    playwright.expect(note).to_be_focused()
    note.press("Enter")
    area.press("Enter")
    playwright.expect(x).to_have_value("24.5")
    x.fill("35")
    x.press("Enter")
    playwright.expect(text).to_have_value("Ověřit datum")
    text.press("Control+Enter")
    playwright.expect(note).to_be_focused()
    note.press("Enter")
    area.press("Enter")
    playwright.expect(x).to_have_value("35")


def test_layout_shares_zoom_and_page_and_accepts_keyboard_bounds(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="import"]').click()
    stage = page.locator(".viewer-stage")
    stage.press("End")
    playwright.expect(page.locator(".viewer-page")).to_have_text("Strana 2 z 2")
    stage.press("+")
    page.locator('[data-step="regions"]').click()
    playwright.expect(page.locator('[data-act="zfit"]')).to_have_text("125 %")
    scroller = page.locator(".le-scroller")
    scroller.press("b")
    dialog = page.locator(".area-dialog[open]")
    playwright.expect(dialog).to_have_accessible_name("Oblasti na straně 2")
    x = dialog.locator('[name="x"]')
    x.fill("98")
    x.press("Enter")
    playwright.expect(dialog.get_by_role("alert")).to_contain_text("přesahuje")
    x.fill("12")
    x.press("Enter")
    playwright.expect(scroller).to_be_focused()
    scroller.press("b")
    playwright.expect(x).to_have_value("12")
    x.fill("15")
    x.press("Enter")
    playwright.expect(scroller).to_be_focused()
    scroller.press("b")
    playwright.expect(x).to_have_value("15")
    x.press("Escape")
    scroller.press("Control+z")
    scroller.press("b")
    playwright.expect(x).to_have_value("12")
    x.press("Escape")
    # On a Czech keyboard the unshifted plus occupies the physical Digit1 key.
    scroller.dispatch_event("keydown", {"code": "Digit1", "key": "+"})
    playwright.expect(page.locator('[data-act="zfit"]')).to_have_text("156 %")
    page.locator('[data-step="import"]').click()
    playwright.expect(page.locator(".viewer-page")).to_have_text("Strana 2 z 2")
    playwright.expect(page.locator(".viewer-zoom")).to_have_text("156 %")


def test_keyboard_can_add_a_column_to_a_specific_visible_page(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    stage = page.locator(".le-scroller")
    for _ in range(6):
        stage.press("-")
    dialog = page.locator(".area-dialog[open]")
    page.get_by_role("button", name="Oblasti na straně 2").press("Enter")
    playwright.expect(dialog).to_have_accessible_name("Oblasti na straně 2")
    page.keyboard.press("Escape")
    first = page.get_by_role("button", name="Oblasti na straně 1")
    first.press("Enter")
    chooser = dialog.get_by_role("combobox")
    chooser.select_option("0")
    dialog.locator("input").first.press("Enter")
    first.press("Enter")
    chooser.select_option(label="Nový sloupec za 1a")
    for field, value in zip(dialog.locator("input").all(), ["10", "80", "20", "10"], strict=True):
        field.fill(value)
    with page.expect_response(lambda response: response.request.method == "PUT") as saved:
        dialog.locator("input").last.press("Enter")
    assert saved.value.ok
    first.press("Enter")
    playwright.expect(chooser.locator("option:checked")).to_contain_text("1b")
    playwright.expect(chooser).to_contain_text("1c")

"""Browser regression checks on generated documents."""
from ui_helpers import application as application, browser_page as browser_page, open_review, playwright


def test_narrow_settings_fields_fit_and_dialog_returns_focus_after_refresh(page):
    page.set_viewport_size({"width": 320, "height": 620})
    page.locator("#toggleProjects").tap()
    settings = page.locator('.selected [data-tool="settings"]')
    settings.press("Enter")
    dialog = page.get_by_role("dialog", name="Nastavení projektu")
    playwright.expect(dialog).to_be_visible()
    fields = dialog.locator(".field-row label")
    assert fields.evaluate_all("labels => labels.every(el => el.scrollWidth <= el.clientWidth)")
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    unreadable = dialog.locator("#settingsUnreadable")
    unreadable.fill("98")
    dialog.locator("#settingsDoubtful").fill("17")
    assert "nečitelného" in unreadable.evaluate("field => field.validationMessage")
    unreadable.fill("10")
    assert unreadable.evaluate("field => field.checkValidity()")
    with page.expect_response("**/api/projects") as refresh:
        pass
    refresh.value.finished()
    page.keyboard.press("Escape")
    playwright.expect(settings).to_be_focused()


def test_invalid_pdf_keeps_the_error_and_name_in_the_open_dialog(page):
    page.locator("#newProject").click()
    dialog = page.get_by_role("dialog", name="Nový projekt")
    dialog.locator("#newName").fill("Pracovní název")
    dialog.locator("#newSource").set_input_files({"name": "bad.pdf", "mimeType": "application/pdf", "buffer": b"bad"})
    dialog.locator("#newSubmit").click()
    playwright.expect(dialog.get_by_role("alert")).to_contain_text("čitelné PDF")
    playwright.expect(dialog.locator("#newName")).to_have_value("Pracovní název")
    page.keyboard.press("Escape")
    page.locator("#newProject").click()
    playwright.expect(dialog.locator('[role="alert"]')).to_be_hidden()


def test_project_opens_at_approval_or_export_and_steps_scroll(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    playwright.expect(page.locator("#projectState")).to_contain_text("Čeká na schválení")
    playwright.expect(page.locator(".le-scroller")).to_be_visible()
    playwright.expect(page.locator("#exportButton")).to_be_disabled()
    playwright.expect(page.locator("#runButton")).to_be_hidden()
    page.locator(".project-card").filter(has_text="zpravodaj").click()
    playwright.expect(page.locator(".outputs")).to_be_visible()
    playwright.expect(page.locator("#exportButton")).to_be_enabled()
    playwright.expect(page.locator("#nextSteps")).to_be_hidden()
    page.set_viewport_size({"width": 390, "height": 844})
    last = page.locator('.step[data-step="export"]')
    playwright.expect(last).to_be_in_viewport(ratio=0.99)
    page.locator("#prevSteps").tap()
    playwright.expect(last).not_to_be_in_viewport()
    page.locator("#nextSteps").tap()
    playwright.expect(last).to_be_in_viewport(ratio=0.99)


def test_escape_cancels_rerun_and_returns_to_the_fresh_read_button(page):
    page.locator(".project-card").filter(has_text="zpravodaj").click()
    page.locator('[data-step="ocr"]').click()
    page.route("**/steps/ocr/rerun", lambda route: route.fulfill(json={"corrections": 1}))
    trigger = page.locator("[data-fresh-rerun]")
    trigger.press("Enter")
    playwright.expect(page.locator("[data-rerun-cancel]")).to_be_focused()
    page.keyboard.press("Escape")
    playwright.expect(page.locator("#rerunConfirm")).to_be_hidden()
    playwright.expect(trigger).to_be_focused()


def test_landscape_review_keeps_the_transcript_usable(page):
    open_review(page)
    page.set_viewport_size({"width": 640, "height": 320})
    playwright.expect(page.locator('.step[aria-current="step"]')).to_have_attribute("data-step", "review")
    word = page.locator(".review-table [data-target]").first
    word.focus()
    playwright.expect(word).to_be_in_viewport(ratio=0.99)
    word.press("Enter")
    playwright.expect(page.locator(".word-input")).to_be_focused()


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
    playwright.expect(dialog.get_by_role("alert")).to_contain_text("nejvýše 2 %")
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


def test_rerun_checks_pending_layout_notes_even_without_text_corrections(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    note = page.locator(".le-note").first
    note.fill("Ověřit také popisky.")
    # Simulate another tab changing the note between the warning and confirmation.
    attempts = []

    def impact(route):
        if route.request.method == "GET":
            route.fulfill(json={"corrections": 0, "layout": {"pages": 1, "notes": 1, "revision": "a"}})
        else:
            attempts.append(route.request.post_data_json)
            route.fulfill(status=409, json={"corrections": 0, "layout": {"pages": 2, "notes": 2, "revision": "b"}})

    page.route("**/steps/regions/rerun", impact)
    page.locator("#rerunStep").click()
    confirm = page.locator("#rerunConfirm")
    playwright.expect(confirm).to_contain_text("1 poznámku")
    playwright.expect(confirm.locator("[data-rerun-cancel]")).to_be_focused()
    assert not attempts
    confirm.locator("[data-rerun-confirm]").click()
    playwright.expect(confirm).to_contain_text("2 poznámky")
    assert attempts[0]["discard_layout"]["revision"] == "a"
    confirm.locator("[data-rerun-cancel]").click()
    playwright.expect(confirm).to_be_hidden()
    playwright.expect(note).to_have_value("Ověřit také popisky.")


def test_layout_detail_agrees_with_waiting_tile(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    tile = page.locator('[data-step="regions"]')
    tile.click()
    playwright.expect(tile).to_contain_text("Čeká na schválení")
    playwright.expect(page.locator(".step-preview .facts")).to_contain_text("Čeká na schválení")


def test_import_legend_exposes_only_available_directions(page):
    page.locator(".project-card").filter(has_text="Archiv").click()
    page.locator('[data-step="import"]').click()
    legend = page.locator(".viewer-legend")
    page.set_viewport_size({"width": 320, "height": 844})
    forward = legend.get_by_role("button", name="Další položky legendy")
    back = legend.get_by_role("button", name="Předchozí položky legendy")
    playwright.expect(back).to_be_hidden()
    forward.press("Enter")
    playwright.expect(legend.get_by_text("umístění skenu")).to_be_in_viewport(ratio=0.99)
    playwright.expect(forward).to_be_hidden()
    back.tap()
    playwright.expect(legend.get_by_text("hranice stránky")).to_be_in_viewport(ratio=0.99)
    page.set_viewport_size({"width": 760, "height": 844})
    playwright.expect(legend.get_by_role("button")).to_have_count(0)


def test_short_screen_opens_review_with_scan_in_view(page):
    page.locator(".project-card").filter(has_text="zpravodaj").click()
    page.set_viewport_size({"width": 720, "height": 460})
    page.locator('[data-step="review"]').click()
    page.locator(".review-table").wait_for()
    playwright.expect(page.locator(".viewer-stage")).to_be_in_viewport(ratio=0.7)


def test_project_poll_cannot_replace_a_word_draft(page):
    open_review(page)
    page.locator(".review-table [data-target]").first.click()
    editor = page.locator(".word-input")
    editor.fill("Neztratit při aktualizaci")

    def another_run(route):
        data = route.fetch().json()
        project = next(p for p in data["projects"] if p["name"].startswith("zpravodaj"))
        project["name"] = "Druhá karta"
        review = next(step for step in project["steps"] if step["id"] == "review")
        review["run_id"] = "updated"
        route.fulfill(json=data)

    page.route("**/api/projects", another_run)
    playwright.expect(page.locator("#projectName")).to_have_text("Druhá karta")
    playwright.expect(editor).to_have_value("Neztratit při aktualizaci")
    editor.press("Escape")
    playwright.expect(page.locator(".review-table [data-target]").first).to_be_visible()


def test_rerun_waits_for_note_started_during_impact_request(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    note = page.locator(".le-note").first
    note.wait_for()
    delayed = []
    calls = []

    def step(route):
        if route.request.method == "GET":
            delayed.append(route)
        else:
            calls.append("rerun")
            route.fulfill(status=409, json={"corrections": 0, "layout": {"pages": 1, "notes": 1, "revision": "b"}})

    page.route("**/steps/regions/rerun", step)
    page.on("response", lambda r: calls.append("saved") if r.url.endswith("/layout/pages/0/note") and r.ok else None)
    with page.expect_request("**/steps/regions/rerun"):
        page.locator("#rerunStep").click()
    note.fill("Nová poznámka během kontroly")
    delayed[0].fulfill(json={"corrections": 0})
    playwright.expect(page.locator("#rerunConfirm")).to_contain_text("1 poznámku")
    assert calls == ["saved", "rerun"]
    page.locator("[data-rerun-cancel]").click()
    with page.expect_response("**/layout/pages/0/note"):
        note.fill("")

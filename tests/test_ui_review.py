"""Keyboard and draft retention in manual review on generated scans."""
from ui_helpers import application as application, browser_page as browser_page, open_review, playwright


def test_word_draft_survives_other_words_and_save_failure(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    editor = page.locator(".word-input")
    words.first.press("Enter")
    editor.fill("Oprava")
    words.nth(1).click()
    words.first.click()
    playwright.expect(editor).to_have_value("Oprava")
    page.locator(".review-word").nth(2).click()
    words.first.click()
    playwright.expect(editor).to_have_value("Oprava")
    page.route("**/corrections", lambda route: route.fulfill(status=503, json={"detail": "Chyba zápisu"}), times=1)
    editor.press("Control+Enter")
    playwright.expect(page.locator("#toast")).to_have_text("Chyba zápisu")
    playwright.expect(editor).to_have_value("Oprava")
    editor.press("Control+Enter")
    playwright.expect(words.first).to_have_text("Oprava")
    playwright.expect(words.first).to_be_focused()
    words.first.press("Enter")
    editor.fill("Jiná oprava")
    editor.press("Escape")
    words.first.press("Enter")
    playwright.expect(editor).to_have_value("Oprava")


def test_review_tabs_have_one_tab_stop_and_arrow_navigation(page):
    open_review(page)
    text = page.get_by_role("tab", name="Text stránky")
    text.press("ArrowRight")
    notes = page.get_by_role("tab", name="Poznámky")
    playwright.expect(notes).to_be_focused()
    playwright.expect(page.get_by_role("tabpanel", name="Poznámky")).to_be_visible()
    notes.press("Home")
    queue = page.get_by_role("tab", name="Fronta")
    playwright.expect(queue).to_be_focused()
    queue.press("End")
    playwright.expect(notes).to_be_focused()
    notes.press("ArrowLeft")
    playwright.expect(text).to_be_focused()
    text.press("Tab")
    playwright.expect(page.locator(".review-table [data-target]").first).to_be_focused()


def test_leaving_review_requires_discarding_word_drafts(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    words.first.click()
    editor = page.locator(".word-input")
    editor.fill("Neztratit")
    words.nth(1).click()
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator('[data-step="import"]').click()
    page.get_by_role("button", name="Neuloženo: 1").click()
    playwright.expect(editor).to_have_value("Neztratit")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator(".project-card").filter(has_text="Archiv").click()
    playwright.expect(page.locator("#projectName")).to_have_text("Archiv")
    open_review(page)
    words.first.click()
    playwright.expect(editor).not_to_have_value("Neztratit")


def test_export_discards_confirmed_words_and_notes_only_on_success(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    words.first.click()
    page.locator(".word-input").fill("Rozepsaná oprava")
    notes = page.get_by_role("tab", name="Poznámky")
    notes.click()
    page.locator("[data-area]").click()
    page.locator('.area-dialog[open] [name="x"]').press("Enter")
    note = page.locator(".note-input")
    note.fill("Rozepsaná poznámka")
    export = page.locator("#exportButton")
    page.route("**/export", lambda route: route.fulfill(status=409, json={"detail": "Export odmítnut"}), times=1)
    page.once("dialog", lambda dialog: dialog.accept())
    export.press("Enter")
    playwright.expect(page.locator("#toast")).to_have_text("Export odmítnut")
    playwright.expect(note).to_have_value("Rozepsaná poznámka")
    playwright.expect(page.locator(".review-drafts")).to_be_visible()

    # Keep the step and its run id identical on refresh.
    page.route("**/export", lambda route: route.fulfill(json={}), times=1)
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_response("**/api/projects"):
        export.click()
    playwright.expect(page.locator(".review-table")).to_be_visible()
    playwright.expect(page.locator(".review-drafts")).to_be_hidden()
    words.first.click()
    playwright.expect(page.locator(".word-input")).not_to_have_value("Rozepsaná oprava")
    notes.click()
    playwright.expect(page.get_by_role("button", name="Nová poznámka")).to_be_visible()


def test_pending_export_discards_only_unchanged_drafts(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    editor = page.locator(".word-input")
    words.first.click()
    editor.fill("První")
    words.nth(1).click()
    editor.fill("Druhá")
    pending = []
    page.route("**/export", lambda route: pending.append(route), times=1)
    page.once("dialog", lambda dialog: dialog.accept())
    with page.expect_request("**/export"):
        page.locator("#exportButton").click()
    editor.fill("Novější")
    editor.press("ArrowLeft")
    with page.expect_response("**/api/projects"):
        pending[0].fulfill(json={})
    playwright.expect(page.locator(".review-drafts")).to_contain_text("Neuloženo: 1")
    page.keyboard.press("x")
    playwright.expect(editor).to_have_value("Novějšxí")
    words.first.click()
    playwright.expect(editor).not_to_have_value("První")


def test_review_legend_restarts_after_overlay_change(page):
    open_review(page)
    page.set_viewport_size({"width": 390, "height": 844})
    advance = page.get_by_role("button", name="Další položky legendy")
    back = page.get_by_role("button", name="Předchozí položky legendy")
    playwright.expect(advance).to_be_visible()
    advance.tap()
    playwright.expect(back).to_be_visible()
    page.get_by_role("button", name="Důvěra", exact=True).tap()
    playwright.expect(back).to_be_hidden()
    playwright.expect(advance).to_be_visible()
    page.set_viewport_size({"width": 1440, "height": 920})
    playwright.expect(advance).to_be_hidden()


def test_order_numbers_match_the_transcript(page):
    open_review(page)
    page.get_by_role("button", name="Pořadí čtení", exact=True).click()
    playwright.expect(page.locator(".order-badge text").first).to_have_text("1")
    playwright.expect(page.locator(".review-article").first).to_contain_text("Článek 1")
    page.get_by_role("button", name="Rozvržení", exact=True).click()
    playwright.expect(page.locator(".order-badge")).to_have_count(0)
    playwright.expect(page.locator(".review-article").first).not_to_contain_text("Článek 1")


def test_small_window_keeps_original_print_next_to_word_editor(page):
    open_review(page)
    page.set_viewport_size({"width": 720, "height": 460})
    page.locator(".review-table [data-target]").first.press("Enter")
    crop = page.get_by_alt_text("Výřez skenu s opravovaným slovem")
    playwright.expect(crop).to_be_in_viewport(ratio=0.99)
    crop.evaluate("image => image.decode()")
    playwright.expect(page.locator(".word-input")).to_be_in_viewport(ratio=0.99)
    page.set_viewport_size({"width": 1440, "height": 920})
    playwright.expect(crop).to_be_hidden()


def test_slow_save_does_not_close_a_newer_draft_of_the_same_word(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    editor = page.locator(".word-input")
    words.first.click()
    editor.fill("První")
    pending = []
    page.route("**/corrections", lambda route: pending.append(route), times=1)
    with page.expect_request("**/corrections"):
        editor.press("Control+Enter")
    words.nth(1).click()
    words.first.click()
    editor.fill("Druhá")
    editor.press("ArrowLeft")
    pending[0].continue_()
    playwright.expect(words.first).to_have_text("První")
    page.keyboard.press("x")
    words.nth(1).click()
    words.first.click()
    playwright.expect(editor).to_have_value("Druhxá")
    editor.press("Escape")
    playwright.expect(words.first).to_be_focused()


def open_queue(page):
    open_review(page)
    words = page.locator(".review-table [data-target]")
    items = [{"id": words.nth(i).get_attribute("data-target"), "kind": "marker", "page": 0,
              "hint": "", "text": "[NEČITELNÉ]", "context": {}, "bbox": [40, 40, 60, 54]} for i in range(2)]
    page.route("**/review/queue*", lambda route: route.fulfill(json={"items": items, "counts": {"markers": 2, "remaining": 2}}))
    page.get_by_role("tab", name="Fronta").click()
    page.locator("[data-reconstructions]").check()
    playwright.expect(page.locator(".queue-chip")).to_have_count(2)
    return items


def test_queue_drafts_survive_navigation_and_protect_unfinished_work(page):
    open_queue(page)
    editor = page.get_by_label("Správný text")
    editor.fill("Rozpracováno")
    page.locator('[data-item="1"]').click()
    playwright.expect(editor).to_have_value("")
    page.locator('[data-item="0"]').click()
    playwright.expect(editor).to_have_value("Rozpracováno")
    page.get_by_role("tab", name="Text stránky").click()
    page.get_by_role("tab", name="Fronta").click()
    playwright.expect(editor).to_have_value("Rozpracováno")
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator('[data-step="import"]').click()
    playwright.expect(editor).to_have_value("Rozpracováno")


def test_failed_filter_restores_the_displayed_queue_and_keeps_the_draft(page):
    open_queue(page)
    editor = page.get_by_label("Správný text")
    editor.fill("Rozpracováno")
    include = page.locator("[data-reconstructions]")
    page.route("**/review/queue", lambda route: route.fulfill(status=503, json={"detail": "Chyba fronty"}), times=1)
    include.click()
    playwright.expect(page.locator("#toast")).to_have_text("Chyba fronty")
    playwright.expect(include).to_be_checked()
    playwright.expect(page.locator(".queue-chip")).to_have_count(2)
    playwright.expect(editor).to_have_value("Rozpracováno")


def test_late_reconstructions_cannot_replace_the_filtered_queue_or_draft(page):
    items = open_queue(page)
    include = page.locator("[data-reconstructions]")
    editor = page.get_by_label("Správný text")
    include.uncheck()
    playwright.expect(editor).to_be_focused()
    editor.fill("Rozpracováno")
    pending = []
    expanded = "**/review/queue?reconstructions=true"
    page.route(expanded, lambda route: pending.append(route))
    with page.expect_request(expanded):
        include.check()
    include.uncheck()
    playwright.expect(editor).to_be_focused()
    editor.press("End")
    editor.press("ArrowLeft")
    extra = {**items[0], "kind": "reconstruction", "text": "Přijato"}
    with page.expect_response(expanded) as delivered:
        pending[0].fulfill(json={"items": [*items, extra], "counts": {"markers": 2, "remaining": 1}})
    delivered.value.finished()
    playwright.expect(include).not_to_be_checked()
    playwright.expect(page.locator(".queue-chip")).to_have_count(2)
    playwright.expect(page.locator(".review-summary")).to_contain_text("2 / 2")
    page.keyboard.press("x")
    playwright.expect(editor).to_have_value("Rozpracovánxo")


def test_long_queue_keeps_current_chip_and_correction_visible(page):
    open_review(page)
    page.set_viewport_size({"width": 1280, "height": 720})
    targets = page.locator(".review-table [data-target]").evaluate_all("words => words.map(w => w.dataset.target)")
    items = [{"id": targets[i % len(targets)], "kind": "marker", "page": 0, "hint": "", "text": "[NEČITELNÉ]",
              "context": {}, "bbox": [40, 40, 60, 54]} for i in range(90)]
    page.route("**/review/queue*", lambda route: route.fulfill(json={"items": items, "counts": {"markers": 90, "remaining": 90}}))
    page.get_by_role("tab", name="Fronta").click()
    page.locator("[data-reconstructions]").check()
    chips = page.locator(".queue-chip")
    chips.first.press("End")
    playwright.expect(chips.last).to_be_focused()
    page.keyboard.press("Enter")
    playwright.expect(chips.last).to_have_attribute("aria-current", "true")
    page.locator(".queue-item img").evaluate("img => img.decode()")
    playwright.expect(chips.last).to_be_in_viewport(ratio=0.99)
    playwright.expect(page.locator(".queue-input")).to_be_in_viewport(ratio=0.99)


def test_review_note_guard_covers_replacement_and_pending_save(page):
    open_review(page)
    page.get_by_role("tab", name="Poznámky").click()
    page.locator("[data-area]").click()
    page.locator('.area-dialog[open] [name="x"]').press("Enter")
    editor = page.locator(".note-input")
    editor.fill("Původní")
    editor.press("Control+Enter")
    note = page.locator("[data-note]").first
    note.click()
    editor.fill("Úprava")
    page.once("dialog", lambda dialog: dialog.dismiss())
    note.click()
    playwright.expect(editor).to_have_value("Úprava")
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator('[data-step="import"]').click()
    playwright.expect(editor).to_have_value("Úprava")
    pending = []
    page.route("**/review/notes/*", lambda route: pending.append(route), times=1)
    with page.expect_request("**/review/notes/*"):
        editor.press("Control+Enter")
    page.locator('[data-step="import"]').click()
    playwright.expect(page.locator("#toast")).to_contain_text("ukládají")
    pending[0].continue_()
    playwright.expect(note).to_have_text("Úprava")

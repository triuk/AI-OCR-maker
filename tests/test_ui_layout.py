"""Layout editing in the browser, including rejected saves."""
from ui_helpers import application as application, browser_page as browser_page, playwright

expect = playwright.expect


def open_layout(page):
    page.locator(".project-card").filter(has_text="Rozvrzeni").click()
    page.locator('[data-step="regions"]').click()
    stage = page.locator(".le-scroller")
    stage.wait_for()
    return stage


def test_layout_shortcuts_stay_in_the_editor_and_work_after_pointer_selection(page):
    stage = open_layout(page)
    page.locator("#newProject").press("b")
    expect(page.locator(".area-dialog[open]")).to_have_count(0)
    stage.locator(".le-canvas").first.click(position={"x": 620, "y": 185})
    page.keyboard.press("b")
    expect(page.get_by_role("dialog", name="Oblasti na straně 1")).to_be_visible()
    page.keyboard.press("Escape")
    expect(stage).to_be_focused()


def test_narrow_order_controls_leave_the_scan_uncovered(page):
    stage = open_layout(page)
    page.set_viewport_size({"width": 320, "height": 620})
    stage.press("o")
    toolbar = page.locator(".le-orderbar")
    expect(toolbar).to_be_visible()
    bar = toolbar.bounding_box()
    scan = stage.bounding_box()
    assert bar["y"] + bar["height"] <= scan["y"]
    assert scan["height"] >= 200
    assert toolbar.evaluate("el => el.scrollWidth <= el.clientWidth")
    toolbar.get_by_role("button", name="Zahodit").tap()
    expect(stage).to_be_focused()


def test_rejected_note_prevents_leaving_until_corrected(page):
    stage = open_layout(page)
    note = stage.locator(".le-note").first
    with page.expect_response("**/layout/pages/0/note") as refused:
        note.fill("a" * 4001)
    assert refused.value.status == 422
    error = page.get_by_role("alert")
    expect(error).to_contain_text("4000")
    page.locator('[data-step="import"]').click()
    expect(note).to_have_value("a" * 4001)
    with page.expect_response("**/layout/pages/0/note") as saved:
        note.fill("a" * 4000)
        page.locator('[data-step="import"]').click()
    assert saved.value.ok
    page.locator(".viewer-stage").wait_for()
    page.locator('[data-step="regions"]').click()
    expect(note).to_have_value("a" * 4000)
    with page.expect_response("**/layout/pages/0/note"):
        note.fill("")


def test_order_escape_cancels_enter_saves_and_undo_restores(page):
    stage = open_layout(page)
    first = stage.locator(".le-canvas").first
    requests = []
    page.on("request", lambda r: requests.append(r) if r.method == "PUT" else None)

    def start_order():
        stage.press("o")
        first.click(position={"x": 620, "y": 185})

    start_order()
    page.keyboard.press("Escape")
    expect(first.get_by_text("1b", exact=True)).to_be_visible()
    assert not requests

    with page.expect_response("**/layout/pages/0") as saved:
        start_order()
        page.keyboard.press("Enter")
    assert saved.value.ok and len(requests) == 1
    expect(first.get_by_text("1b", exact=True)).to_have_count(0)
    with page.expect_response("**/layout/pages/0"):
        stage.press("Control+z")
    expect(first.get_by_text("1b", exact=True)).to_be_visible()


def test_failed_layout_save_can_be_retried_or_discarded(page):
    stage = open_layout(page)
    error = page.get_by_role("alert")
    page.route("**/layout/pages/0", lambda r: r.fulfill(status=503, json={"detail": "Dočasná chyba."}), times=1)
    stage.press("b")
    x = page.locator('.area-dialog [name="x"]')
    chooser = page.locator('.area-dialog [name="area"]')
    chooser.select_option("0")
    original = x.input_value()
    x.fill("12")
    x.press("Enter")
    expect(error).to_contain_text("Dočasná chyba")
    expect(page.locator('[data-act="approve"]')).to_be_disabled()
    page.locator(".project-card").filter(has_text="Archiv").click()
    expect(error).to_be_visible()
    with page.expect_response("**/layout/pages/0") as saved:
        error.get_by_role("button", name="Uložit znovu").click()
    assert saved.value.ok
    expect(error).to_be_hidden()
    page.route("**/layout/pages/0", lambda r: r.fulfill(status=503, json={"detail": "Další chyba."}), times=1)
    stage.press("b")
    x.fill("15")
    x.press("Enter")
    expect(error).to_contain_text("Další chyba")
    page.once("dialog", lambda dialog: dialog.accept())
    error.get_by_role("button", name="Zahodit změnu").click()
    stage.press("b")
    chooser.select_option("0")
    expect(x).to_have_value("12")
    x.fill(original)
    with page.expect_response("**/layout/pages/0"):
        x.press("Enter")


def test_failed_note_blocks_processing_and_approval(page):
    stage = open_layout(page)
    note = stage.locator(".le-note").first
    posts = []
    page.route("**/layout/pages/0/note", lambda r: r.fulfill(status=503, json={"detail": "Chyba spojení."}))

    def stop_run(route):
        posts.append(route.request.url)
        route.fulfill(status=503)

    page.route("**/layout/approve", stop_run)
    page.route("**/layout/process", stop_run)
    note.fill("Doplnit popisek.")
    page.locator('[data-act="approve"]').click()
    expect(page.get_by_role("alert")).to_contain_text("Chyba spojení")
    expect(page.locator('[data-act="process"]')).to_be_disabled()
    expect(page.locator('[data-act="approve"]')).to_be_disabled()
    expect(note).to_have_value("Doplnit popisek.")
    assert not posts


def test_latest_note_wins_when_earlier_save_fails_during_edit(page):
    stage = open_layout(page)
    note = stage.locator(".le-note").first
    delayed = []
    page.route("**/layout/pages/0/note", lambda route: delayed.append(route), times=1)
    with page.expect_request("**/layout/pages/0/note"):
        note.fill("První znění")
        note.press("Tab")
    note.fill("Novější znění")
    with page.expect_response(lambda r: r.request.method == "PUT" and r.ok):
        delayed[0].fulfill(status=503, json={"detail": "Chyba spojení."})
        page.locator('[data-step="import"]').click()
    page.locator(".viewer-stage").wait_for()
    page.locator('[data-step="regions"]').click()
    expect(note).to_have_value("Novější znění")
    with page.expect_response("**/layout/pages/0/note"):
        note.fill("")


def test_process_explains_selection_and_returns_focus(page):
    stage = open_layout(page)
    process = page.get_by_role("button", name="Výběr pro AI")
    expect(page.get_by_role("button", name="Schválit 2 strany a pokračovat")).to_be_visible()
    process.press("Enter")
    panel = page.get_by_role("dialog", name="Výběr pro AI")
    expect(panel).to_contain_text("Odemkněte oblast")
    expect(panel.get_by_role("button", name="Zavřít")).to_be_focused()
    page.keyboard.press("Escape")
    expect(process).to_be_focused()
    note = stage.locator(".le-note").first
    note.fill("Ověřit číslo.")
    process.click()
    expect(panel.get_by_role("button", name="Odeslat vybrané strany")).to_be_visible()
    expect(panel.get_by_role("button", name="Strana 1")).to_be_focused()
    page.keyboard.press("Escape")
    expect(process).to_be_focused()
    with page.expect_response("**/layout/pages/0/note"):
        note.fill("")


def test_declined_confirmation_keeps_the_note_without_retrying_on_blur(page):
    stage = open_layout(page)
    note = stage.locator(".le-note").first
    requests = []

    def conflict(route):
        requests.append(route.request)
        route.fulfill(status=409, json={"corrections": 3})

    page.route("**/layout/pages/0/note", conflict)
    page.once("dialog", lambda dialog: dialog.dismiss())
    note.fill("Zatím neodesílat.")
    error = page.get_by_role("alert")
    expect(error).to_contain_text("Potvrzení bylo zrušeno")
    page.locator('[data-step="import"]').click()
    expect(note).to_have_value("Zatím neodesílat.")
    assert len(requests) == 1
    page.once("dialog", lambda dialog: dialog.accept())
    error.get_by_role("button", name="Zahodit změnu").click()
    expect(error).to_be_hidden()
    expect(note).to_have_value("")


def test_navigation_during_order_edit_keeps_the_uncommitted_selection(page):
    stage = open_layout(page)
    stage.press("o")
    stage.locator(".le-canvas").first.click(position={"x": 620, "y": 185})
    page.locator('[data-step="import"]').click()
    expect(page.locator(".le-orderbar")).to_contain_text("1 z 4")
    page.keyboard.press("Escape")
    page.locator('[data-step="import"]').click()
    expect(page.locator(".viewer-stage")).to_be_visible()


def test_rerun_checks_the_new_revision_after_a_same_count_conflict(page):
    open_layout(page)
    attempts = []

    def impact(route):
        if route.request.method == "GET":
            route.fulfill(json={"corrections": 1, "corrections_revision": "a"})
        else:
            attempts.append(route.request.post_data_json)
            if len(attempts) == 1:
                route.fulfill(status=409, json={"corrections": 1, "corrections_revision": "b"})
            else:
                route.fulfill(status=202, json={})

    page.route("**/steps/regions/rerun", impact)
    page.locator("#rerunStep").click()
    warning = page.locator("#rerunConfirm")
    expect(warning).to_contain_text("1 ruční opravu")
    warning.locator("[data-rerun-confirm]").click()
    expect(warning).to_contain_text("Mezitím")
    expect(warning.locator("[data-rerun-cancel]")).to_be_focused()
    warning.locator("[data-rerun-confirm]").click()
    expect(warning).to_be_hidden()
    assert [attempt["corrections_revision"] for attempt in attempts] == ["a", "b"]


def test_approved_layout_cannot_be_submitted_for_another_round_until_edited(page):
    # Approval can retain notes from the previous round.
    def retained_note(route):
        data = route.fetch().json()
        data.update(discards=1, corrections_revision="a")
        data["pages"][0]["note"] = "Dřívější poznámka"
        route.fulfill(json=data)

    page.route("**/layout", retained_note, times=1)
    page.locator(".project-card").filter(has_text="zpravodaj").click()
    page.locator('[data-step="regions"]').click()
    note = page.locator(".le-note").first
    expect(note).to_have_value("Dřívější poznámka")
    process = page.get_by_role("button", name="Výběr pro AI")
    expect(process).to_be_disabled()
    attempts, warnings = [], []

    def save(route):
        attempts.append(route.request.post_data_json)
        if len(attempts) == 1:
            route.fulfill(status=409, json={"corrections": 1, "corrections_revision": "b"})
        else:
            route.continue_()

    def accept(dialog):
        warnings.append(dialog.message)
        dialog.accept()

    page.route("**/layout/pages/0/note", save)
    page.on("dialog", accept)
    with page.expect_response(lambda r: r.request.method == "PUT" and r.ok):
        note.fill("Nová poznámka")
    assert len(warnings) == 2 and "Mezitím" in warnings[1]
    assert [attempt["corrections_revision"] for attempt in attempts] == ["a", "b"]
    expect(process).to_be_enabled()
    process.click()
    expect(page.get_by_role("dialog")).to_contain_text("Nová poznámka")
    expect(page.get_by_role("button", name="Odeslat vybrané strany")).to_be_enabled()


def test_new_round_arriving_during_order_edit_is_deferred(page):
    stage = open_layout(page)
    pending = []

    def next_round(route):
        data = route.fetch().json()
        data["round"] += 1
        data["state"] = "approved"
        if not pending:
            pending.append((route, data))
        else:
            route.fulfill(json=data)

    def approved_project(route):
        data = route.fetch().json()
        for project in data["projects"]:
            if project["name"] == "Rozvrzeni":
                project["layout"] = "approved"
        route.fulfill(json=data)

    # The user starts ordering after the browser requested the new layout, before it arrives.
    page.route("**/layout", next_round)
    with page.expect_request("**/layout"):
        page.route("**/api/projects", approved_project)
    stage.press("o")
    stage.locator(".le-canvas").first.click(position={"x": 620, "y": 185})
    route, data = pending[0]
    with page.expect_response("**/layout") as delivered:
        route.fulfill(json=data)
    delivered.value.finished()
    with page.expect_response("**/api/projects"):
        pass
    expect(page.locator(".le-orderbar")).to_be_visible()
    expect(page.locator(".le-orderbar")).to_contain_text("1 z 4")
    page.keyboard.press("Escape")
    expect(page.locator(".le-summary")).to_contain_text("kolo 2")

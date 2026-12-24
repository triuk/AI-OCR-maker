"""Browser checks of the workflow strip: the step group, its switches, and what a step offers the user to change."""
import pytest
from ui_helpers import application as application, browser_page as browser_page, open_step, playwright

expect = playwright.expect
GROUP = "Čtení a doplnění textu"
GROUPED = ["Čtení textu", "Bloky", "Pořadí čtení", "Detekce problémů", "AI rekonstrukce", "Dohledání na webu"]


def open_project(page, name="zpravodaj"):
    page.locator(".project-card").filter(has_text=name).click()


def alter_steps(page, changes, **project_changes):
    """Serve the open project with some of its step states replaced, as a run would report them."""
    def altered(route):
        data = route.fetch().json()
        for project in data["projects"]:
            if "zpravodaj" in project["name"]:
                project.update(project_changes)
                for step in project["steps"]:
                    step.update(changes.get(step["id"], {}))
        route.fulfill(json=data)
    page.route("**/api/projects", altered)


def test_strip_shows_the_grouped_steps_as_one_tile_with_switches_in_the_preview(page):
    open_project(page)
    expect(page.locator(".step .label")).to_have_text(
        ["Import", "Příprava obrazu", "Rozvržení", GROUP, "Ruční kontrola", "Export"])
    expect(page.locator(".step .number")).to_have_text(["1", "2", "3", "4", "5", "6"])
    expect(page.locator(".step-switch")).to_have_count(0)
    tile = page.locator(".step").filter(has_text=GROUP)
    tile.click()
    expect(tile).to_have_attribute("aria-current", "step")
    switches = page.get_by_role("navigation", name=GROUP)
    expect(switches.get_by_role("button")).to_have_count(6)
    for label, button in zip(GROUPED, switches.get_by_role("button").all(), strict=True):
        expect(button).to_contain_text(label)
    expect(page.get_by_role("heading", name="Čtení textu", exact=True)).to_be_visible()
    blocks = switches.get_by_role("button", name="Bloky")
    blocks.press("Enter")
    expect(page.get_by_role("heading", name="Bloky", exact=True)).to_be_visible()
    expect(blocks).to_have_attribute("aria-current", "true")
    expect(blocks).to_be_focused()
    expect(tile).to_have_attribute("aria-current", "step")


def test_group_tile_names_the_running_step_and_opens_it(page):
    alter_steps(page, {"order": {"state": "running", "progress": {"done": 3, "total": 12}}, "layout": {"state": "warning"},
                       **{step: {"state": "pending"} for step in ("problems", "reconstruct", "lookup", "review", "export")}},
                running=True)
    page.reload()
    open_project(page)
    page.locator('[data-step="import"]').click()
    tile = page.locator(".step").filter(has_text=GROUP)
    expect(tile.locator(".state")).to_have_text("Pořadí čtení 3/12")
    expect(tile).to_contain_text("Varování: Bloky")
    tile.click()
    expect(page.get_by_role("heading", name="Pořadí čtení", exact=True)).to_be_visible()


@pytest.mark.parametrize("changes, state, opened", [
    ({"layout": {"state": "warning"}, "problems": {"state": "failed", "message": "Chyba."}, "lookup": {"state": "pending"}},
     "Selhalo: Detekce problémů", "Detekce problémů"),
    ({"layout": {"state": "warning"}}, "Hotovo s varováním: Bloky", "Čtení textu"),
    ({"reconstruct": {"state": "pending"}, "lookup": {"state": "pending"}}, "Čeká: AI rekonstrukce", "Čtení textu"),
    ({}, "Hotovo", "Čtení textu"),
])
def test_group_tile_shows_the_worst_state_of_its_steps(page, changes, state, opened):
    done = {step: {"state": "done"} for step in ("ocr", "layout", "order", "problems", "reconstruct", "lookup")}
    alter_steps(page, done | changes)
    page.reload()
    open_project(page)
    page.locator('[data-step="import"]').click()
    tile = page.locator(".step").filter(has_text=GROUP)
    expect(tile.locator(".state")).to_have_text(state)
    tile.click()
    expect(page.get_by_role("heading", name=opened, exact=True)).to_be_visible()
    if "layout" in changes:
        expect(page.locator('.step-switch [data-step="layout"]')).to_contain_text("Hotovo s varováním")


def test_only_the_selected_step_of_the_group_runs_again(page):
    open_project(page)
    open_step(page, "problems")
    page.route("**/steps/*/rerun", lambda route: route.fulfill(json={"corrections": 1}))
    with page.expect_request("**/steps/problems/rerun"):
        page.locator(".preview-head").get_by_role("button", name="Spustit znovu").click()
    expect(page.get_by_role("alertdialog")).to_contain_text("Opakování kroku „Detekce problémů“")
    page.keyboard.press("Escape")


@pytest.mark.parametrize("step, field", [("ocr", "#settingsAiReading"), ("problems", "#settingsUnreadable"),
                                         ("reconstruct", "#settingsReconstruction"), ("lookup", "#settingsWebLookup")])
def test_step_settings_open_the_dialog_at_the_settings_of_the_step(page, step, field):
    page.set_viewport_size({"width": 1440, "height": 500})
    open_project(page)
    open_step(page, step)
    opener = page.get_by_role("button", name="Nastavení kroku")
    opener.click()
    dialog = page.get_by_role("dialog", name="Nastavení projektu")
    expect(dialog.locator(field)).to_be_focused()
    expect(dialog.locator(field)).to_be_in_viewport()
    page.keyboard.press("Escape")
    expect(opener).to_be_focused()


@pytest.mark.parametrize("step", ["layout", "order"])
def test_steps_decided_by_the_layout_lead_to_it(page, step):
    open_project(page)
    open_step(page, step)
    expect(page.get_by_role("button", name="Nastavení kroku")).to_have_count(0)
    page.get_by_role("button", name="Upravit v Rozvržení").click()
    expect(page.get_by_role("heading", name="Rozvržení", exact=True)).to_be_visible()
    expect(page.locator('.step[aria-current="step"]')).to_have_attribute("data-step", "regions")


def test_changed_step_settings_offer_a_rerun_until_they_are_changed_back(page):
    def save(value):
        page.get_by_role("button", name="Nastavení kroku").click()
        page.locator("#settingsUnreadable").fill(value)
        page.get_by_role("dialog", name="Nastavení projektu").get_by_role("button", name="Uložit").click()

    open_project(page)
    open_step(page, "problems")
    notice = page.locator(".settings-changed")
    expect(notice).to_have_count(0)
    page.get_by_role("button", name="Nastavení kroku").click()
    before = page.locator("#settingsUnreadable").input_value()
    page.keyboard.press("Escape")
    save("1")
    expect(notice).to_contain_text("Nastavení se změnilo, projeví se po novém spuštění.")
    open_step(page, "reconstruct")  # its own settings are as they were
    expect(page.get_by_role("heading", name="AI rekonstrukce", exact=True)).to_be_visible()
    expect(notice).to_have_count(0)
    open_step(page, "problems")
    page.route("**/steps/*/rerun", lambda route: route.fulfill(json={"corrections": 1}))
    with page.expect_request("**/steps/problems/rerun"):
        notice.get_by_role("button", name="Spustit znovu").click()
    expect(page.get_by_role("alertdialog")).to_be_visible()
    page.keyboard.press("Escape")
    save(before)
    expect(notice).to_have_count(0)

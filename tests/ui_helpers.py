"""Optional Chromium regressions on generated scans. See docs/agents/ui-check.md."""
from contextlib import closing, contextmanager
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
    with browser_session(workflow) as session:
        yield session


@contextmanager
def browser_session(workflow):
    with closing(workflow), listen_socket(0, fallback=False) as listener, playwright.sync_playwright() as pw:
        server = uvicorn.Server(uvicorn.Config(create_api(workflow), log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            with closing(pw.chromium.launch(executable_path="/usr/bin/chromium")) as browser:
                yield browser, f"http://127.0.0.1:{listener.getsockname()[1]}/"
        finally:
            server.should_exit = True
            thread.join(timeout=10)


@pytest.fixture(name="page")
def browser_page(application):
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


def open_step(page, step):
    """Open a step of the open project; a grouped step is reached through the tile of its group."""
    target = page.locator(f'[data-step="{step}"]')
    if not target.count():
        page.locator("[data-group]").click()
    target.click()

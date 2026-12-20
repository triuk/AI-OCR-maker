"""Reproduce the layout editor measurements. Run from the checkout with PYTHONPATH=tests and Playwright.

The small fixture repeats two generated pages in the HTTP response. --real additionally builds and runs a
240-page generated PDF through Import, Preparation and Layout, with scripted AI and no intercepted data.
--before REV loads the earlier editor script against the same application, data and browser.
"""
import argparse
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

from layout_pdfs import CROSSING, printed_pdf
from pdfs import scan_pdf
from test_layout_review import started
from test_regions import part
from test_ui_scale import repeat_layout
from ui_helpers import browser_session


def measure(browser, url, title, pages, previous):
    page = browser.new_page(viewport={"width": 1440, "height": 920})
    requests = []
    page.on("request", lambda request: requests.append(request.url) if "/image?" in request.url else None)
    if previous:
        page.route("**/previews/regions.js", lambda route: route.fulfill(body=previous, content_type="text/javascript"))
    if title == "Rozvrzeni":
        repeat_layout(page, pages)
    page.goto(url)
    page.locator(".project-card").filter(has_text=title).click()
    start = page.locator('[data-step="regions"]').evaluate("button => {const t = performance.now(); button.click(); return t}")
    scan = page.get_by_alt_text("Strana 1", exact=True)
    opened = scan.evaluate("async image => {await image.decode(); return performance.now()}") - start
    page.wait_for_timeout(700)
    result = page.locator(".le-pages").evaluate("""root => {
        const note = root.querySelector(".le-note");
        function times(action) {
            return Array.from({length: 5}, (_, i) => {
                const start = performance.now();
                action(i);
                root.offsetHeight; // force layout before taking the time
                return performance.now() - start;
            });
        }
        return {
            scans: root.querySelectorAll("img").length, svg: root.querySelectorAll("svg *").length,
            zoom: times(i => document.querySelector(i % 2 ? '[data-act="zin"]' : '[data-act="zout"]').click()),
            edit: times(i => { note.value = "Kontrola " + i; note.dispatchEvent(new Event("input")); })
        };
    }""")
    pending = len(requests)
    # Leave the same starting data for the next measurement.
    with page.expect_response("**/layout/pages/0/note") as saved:
        page.locator(".le-note").first.fill("")
    assert saved.value.ok
    if title != "Rozvrzeni":
        page.locator(".le-scroller").press("End")
        page.get_by_alt_text(f"Strana {pages}", exact=True).evaluate("image => image.decode()")
    page.close()
    print(title, pages, "before" if previous else "current", result["scans"], result["svg"], pending,
          round(opened), round(median(result["zoom"]), 1), round(median(result["edit"]), 1), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--before", help="trusted local revision, e.g. fa45b82")
    parser.add_argument("--real", action="store_true")
    args = parser.parse_args()
    versions = [None]
    if args.before:
        versions.insert(0, subprocess.check_output(["git", "show", f"{args.before}:src/ocrmaker/ui/previews/regions.js"]))
    print("project pages version scans SVG-elements image-requests open-ms zoom-ms edit-ms", flush=True)
    with TemporaryDirectory() as directory:
        data = Path(directory)
        workflow, _, _ = started(data, printed_pdf(data / "Rozvrzeni.pdf", [CROSSING, CROSSING]))
        with browser_session(workflow) as session:
            for pages in (2, 240, 500):
                for script in versions:
                    measure(*session, "Rozvrzeni", pages, script)
        if args.real:
            pdf = scan_pdf(data / "Archiv.pdf", pages=240, size=(240, 340), dpi=72, text="List")
            workflow, _, _ = started(data, pdf, {"parts": [part("List", [0, 0, 1000, 1000])]})
            with browser_session(workflow) as session:
                for script in versions:
                    measure(*session, "Archiv", 240, script)


if __name__ == "__main__":
    main()

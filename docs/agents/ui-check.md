# Checking the WebUI headless

How to see a UI change working in the real application without a desktop browser: a copy of a project in a scratch
library, the server alone, and a Playwright script driving the system Chromium.

## Repeatable regression checks

From the checkout after setup, run the browser suite with the system Chromium and a temporary Playwright dependency.

```bash
~/.local/share/ai-ocr-maker/tools/uv-0.13.6/uv run --with playwright python -m pytest -q -n 0 tests/test_ui.py
```

The tests build a disposable library under pytest's temporary directory. They use generated PDFs, scripted
answers and a loopback server on an allocated port. No existing library or model credentials are needed.
Without Playwright the default Python suite skips the module. The browser suite covers the following paths.

- Switch projects on a narrow touch display in dark mode, keep the selected step visible and retain
  keyboard focus when the project list refreshes.
- Jump to the last and first pages of a 240-page PDF without loading every scan.
- Edit a table word with the arrow keys and Enter, cancel with Esc and save with Ctrl+Enter.
- In **Ruční kontrola → Poznámky**, create a note, change its bounds and reopen it.
- Move between **Import** and **Rozvržení** with the same page and zoom. Press **B** for **Oblasti**,
  select an existing region or **Nová oblast**, then enter the left and top offsets, width and height in
  percent of the displayed page. Enter applies the rectangle and Esc cancels it. Ctrl+Z undoes a layout change.
  A Czech keyboard's unshifted **+** on the top row zooms in. Use the actual digits 1–4 to change the kind.
- Use **Oblasti** beside a page number to target that page at low zoom. To add a column to the same part,
  select an existing region and confirm with Enter. Open **Oblasti** again and choose **Nový sloupec za…**.

For exploratory checks with project copies, use the separate procedure below.

## 1. A scratch library with a copy of a project

Never point a check at the person's library (`~/.local/share/ai-ocr-maker/library`): a check may rerun steps or
record corrections, and one library takes one running application only (`library/.app.lock`). Copy the project
directory into a library of its own; leave `.app.lock` and `.app-runtime.json` behind.

```bash
SCRATCH=/path/to/scratchpad/ui-check
mkdir -p "$SCRATCH/data/library/projects"
cp -r ~/.local/share/ai-ocr-maker/library/projects/<project-id> "$SCRATCH/data/library/projects/"
```

`--data-dir` names the directory that holds `library/`, not the library itself.

## 2. The server alone

```bash
./start.sh --server --data-dir "$SCRATCH/data" --port 8765
```

Run it in the background. `--server` opens no browser; with an explicit `--port` the server does not fall back to a
free port, so a busy port fails at once instead of moving. It prints `AI-OCR-maker: http://127.0.0.1:8765/` once it
listens. Stop it with `kill` on the `pid` in `$SCRATCH/data/library/.app-runtime.json`.

## 3. Playwright with the system Chromium

Every `/api` request needs the session token (header `X-Ocrmaker-Token`, or `?token=` on image URLs). The page reads
it from `/bootstrap.json` and adds it itself, so a plain `curl` on `/api/...` only gets "Neplatné připojení aplikace";
drive a browser instead, which also runs the preview scripts. Playwright comes in for the one command and uses
`/usr/bin/chromium`, so no Playwright browser download is needed:

```bash
~/.local/share/ai-ocr-maker/tools/uv-<version>/uv run --with playwright python "$SCRATCH/check.py" \
  http://127.0.0.1:8765/ "$SCRATCH/blocks.png"
```

```python
import sys
from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path="/usr/bin/chromium")
    page = browser.new_page(viewport={"width": 1600, "height": 1000})
    page.on("pageerror", lambda error: print("pageerror:", error))
    page.on("console", lambda message: message.type == "error" and print("console:", message.text))
    page.goto(url)
    page.get_by_text("Bloky", exact=True).click()   # a step tile opens its preview
    page.wait_for_selector(".block-badge")           # previews draw after their data arrives
    page.screenshot(path=out)
    browser.close()
```

- Write the script outside the checkout (the scratchpad), so it never gets committed.
- Wait for an element of the preview, not for `networkidle`: a preview draws its page view after its requests have
  finished, and a screenshot taken at `networkidle` can show the preview's header with an empty body.
- Look at the screenshot with the Read tool; print `page.inner_text(...)` or `page.inner_html(...)` when text is
  easier to check than pixels.
- A console 404 for the favicon is expected; any `pageerror` is a defect.

## Impeccable on every GUI change

The [Impeccable skill](../../.agents/skills/impeccable/SKILL.md) ships with the checkout (Codex and
Claude Code via a relative symlink). Restart an agent that was running during installation. Use
`$impeccable audit` in Codex or `/impeccable audit` in Claude Code for a human-readable review.
The launcher caches the engine on first use and verifies its checksum. Allow network access for that
first download. No API key is needed for detection.

The project Codex hooks in `.codex/hooks.json` check UI edits and run a final pass on Stop.
Reload the project and review the commands in `/hooks` to trust them. To install or repair local
wiring (including Claude Code), run `.agents/skills/impeccable/scripts/impeccable hooks on`.
Use `.agents/skills/impeccable/scripts/impeccable doctor --json` to verify the configuration.
Local consent stays out of Git. The staged Git check below runs independently.

```bash
.agents/skills/impeccable/scripts/impeccable detect src/ocrmaker/ui
.agents/skills/impeccable/scripts/impeccable detect http://127.0.0.1:8765/
```

Git does not install hooks when cloning. The normal `./setup.sh` installs the managed pre-commit
hook. With a custom hook or an overridden `core.hooksPath`, call `scripts/check.sh` from it. On a staged change under
`src/ocrmaker/ui/`, the hook scans that directory as staged, including local stylesheets.
Findings (exit 2) and scan failures warn only. Ruff and Biome still enforce their usual rules.
Use `scripts/check-ui.sh` to reproduce just the staged check. The hook runs no AI and opens no project.

Upstream [pbakaus/impeccable](https://github.com/pbakaus/impeccable), Apache-2.0, npm 4.13.16.
To update, run `npx impeccable@4.13.16 install --providers=codex --project --no-hooks -y` with
the desired version in a temporary directory, verify the resulting version, review changes to
`.agents/skills/impeccable`, retain the upstream license and run both checks above.

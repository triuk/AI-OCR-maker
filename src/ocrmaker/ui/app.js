"use strict";
// Plain JS WebUI over the loopback API; the session token comes from /bootstrap.json, never from the URL.
const $ = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
const STATE_LABELS = {pending: "Čeká", running: "Probíhá", done: "Hotovo", warning: "Hotovo s varováním", failed: "Selhalo"};
const POLL_INTERVAL = 1500;
// What a stopped step may offer (its state's "action"): the button label and the API operation it posts.
const STEP_ACTIONS = {remove_text_layer: {label: "Odstranit textovou vrstvu a pokračovat", path: "text-layer/remove"},
                      read_failed_regions: {label: "Dočíst chybějící oblasti", path: "run"}};
let token = "", projects = [], steps = [], choices = {}, currentId = null, selectedStep = null;
let refreshBusy = false, toastTimer;

// Step previews of individual steps register here: stepPreviews[stepId] = async (container, project, step) => {}.
// The container is emptied before each call; page images and overlays come from apiUrl()/api().
// A step's preview lives in ui/previews/<step id>.js and is loaded when first needed (the listing's
// `preview` flag says it exists); most use ocrmaker.pageViewer from viewer.js.
const stepPreviews = window.stepPreviews = {};
const previewScripts = {};
function loadPreview(stepId) {
  if (stepPreviews[stepId]) return Promise.resolve(stepPreviews[stepId]);
  if (!steps.some(s => s.id === stepId && s.preview)) return Promise.resolve(null);
  previewScripts[stepId] ??= new Promise(resolve => {
    const script = document.createElement("script");
    script.src = `previews/${encodeURIComponent(stepId)}.js`;
    script.onload = () => resolve(stepPreviews[stepId] || null);
    script.onerror = () => { delete previewScripts[stepId]; script.remove(); resolve(null); };
    document.head.appendChild(script);
  });
  return previewScripts[stepId];
}

function toast(message) {
  $("toast").textContent = message; $("toast").hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => $("toast").hidden = true, 6500);
}
// Czech plural form for a count: one, two to four, five and more.
function plural(n, one, few, many) { return n === 1 ? one : n >= 2 && n <= 4 ? few : many; }
function seconds(value) { return value == null ? "" : value.toLocaleString("cs-CZ", {maximumFractionDigits: 1}) + " s"; }
// A rough "time left" of a running step, from its progress (null until a first unit is done).
function timeLeft(progress) {
  const value = progress && progress.remaining;
  if (value == null) return "";
  if (value < 60) return `zbývá asi ${Math.max(1, Math.round(value / 5) * 5)} s`;
  const minutes = Math.round(value / 60);
  return minutes < 60 ? `zbývá asi ${minutes} min` : `zbývá asi ${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}
function dateTime(value) { return value ? new Date(value).toLocaleString("cs-CZ") : ""; }

// A URL usable in <img src> and similar, where no header can carry the token.
function apiUrl(path) { return "/api" + path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(token); }
async function api(path, method = "GET", body) {
  const headers = {"X-Ocrmaker-Token": token};
  if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  const response = await fetch("/api" + path, {method, headers, body: body instanceof FormData || body === undefined ? body : JSON.stringify(body)});
  if (!response.ok) {
    let error; try { error = await response.json(); } catch { error = {}; }
    const failure = new Error(typeof error.detail === "string" ? error.detail : `Operace selhala (${response.status}).`);
    failure.status = response.status; failure.data = error;
    throw failure;
  }
  return response.json();
}
async function act(fn, dialog) {
  const error = dialog?.querySelector('[role="alert"]');
  if (error) error.hidden = true;
  try { await fn(); } catch (e) {
    if (!dialog?.open || !error) return toast(e.message);
    error.textContent = e.message;
    error.hidden = false;
    error.scrollIntoView({block: "nearest"});
  }
}
// Navigation commits immediately. For a server action, consent only covers drafts
// in this editor and takes effect once the request is accepted.
let livePreview = null;
async function leavePreview(request) {
  const editor = livePreview, key = previewKey;
  const sameEditor = () => previewKey === key && editor === livePreview;
  const consent = editor?.beforeLeave ? await editor.beforeLeave() : true;
  if (!consent || !sameEditor()) return false;
  if (request) {
    await request();
    if (!sameEditor() || !consent.discard) return true;
    consent.discard();
    // Let renderStepPreview remount even if the run id didn't change. It
    // still guards any typing that began while the request was in flight.
  } else disposePreview();
  previewKey = "";
  return true;
}
function disposePreview() {
  const handle = livePreview;
  livePreview = null;
  if (handle) handle.dispose();
}
window.ocrmaker = {api, apiUrl, esc, plural, toast, refresh: () => refresh(),
                   livePreview: handle => { disposePreview(); livePreview = handle; }};

function current() { return projects.find(p => p.id === currentId) || null; }
function projectStatus(p) {
  if (p.running) return {cls: "running", label: "Zpracovává se"};
  if (p.steps.some(s => s.state === "failed")) return {cls: "failed", label: "Selhalo"};
  if (p.steps.some(s => layoutWaiting(p, s))) return {cls: "waiting", label: "Čeká na schválení rozvržení"};
  const exported = p.steps.find(s => s.id === "export");
  if (exported && ["done", "warning"].includes(exported.state)) return {cls: "done", label: "Exportováno"};
  if (p.steps.some(s => s.state !== "pending")) return {cls: "", label: "Rozpracováno"};
  return {cls: "", label: "Nový"};
}
function finishedShare(p) {
  const implemented = p.steps.filter(s => s.implemented);
  return implemented.length ? implemented.filter(s => ["done", "warning"].includes(s.state)).length / implemented.length : 0;
}

// Polling must leave unchanged controls in place, including the opener of a modal.
let projectMarkup = "", stepMarkup = "";
function renderProjects() {
  const focused = $("projects").contains(document.activeElement) ? document.activeElement.dataset : null;
  const term = $("projectSearch").value.trim().toLowerCase();
  const visible = projects.filter(p => p.name.toLowerCase().includes(term));
  $("projectCount").textContent = projects.length;
  const markup = visible.map(p => {
    const status = projectStatus(p);
    return `<div class="project-item ${p.id === currentId ? "selected" : ""}">
      <button class="project-card ${p.id === currentId ? "selected" : ""}" data-project="${esc(p.id)}" aria-current="${p.id === currentId}">
      <span class="name">${esc(p.name)}</span>
      <span class="card-detail"><span>${esc(status.label)}</span><span>${p.source.pages} ${plural(p.source.pages, "strana", "strany", "stran")}</span></span>
      <div class="card-bar"><span style="width:${Math.round(100 * finishedShare(p))}%"></span></div></button>
      <div class="card-tools">
        <button class="card-tool" data-tool="diagnostics" data-for="${esc(p.id)}" title="Diagnostika běhů" aria-label="Diagnostika projektu ${esc(p.name)}">i</button>
        <button class="card-tool" data-tool="settings" data-for="${esc(p.id)}" title="Nastavení projektu" aria-label="Nastavení projektu ${esc(p.name)}">⚙</button>
      </div></div>`;
  }).join("") || `<p class="hint" style="padding:0 7px">${projects.length ? "Žádný projekt neodpovídá hledání." : "Zatím žádné projekty."}</p>`;
  if (projectMarkup === markup) return;
  $("projects").innerHTML = projectMarkup = markup;
  $("projects").querySelectorAll("[data-project]").forEach(card => card.onclick = () => act(async () => {
    if (!await selectProject(card.dataset.project)) return;
    if ($("toggleProjects").offsetWidth) {
      $("toggleProjects").setAttribute("aria-expanded", "false");
      $("toggleProjects").focus();
    }
  }));
  // The project's own settings and diagnostics: the tool opens its project first.
  $("projects").querySelectorAll("[data-tool]").forEach(tool => tool.onclick = () => act(async () => {
    if (!await selectProject(tool.dataset.for)) return;
    if (tool.dataset.tool === "settings") openSettings(); else await showDiagnostics();
  }));
  if (focused) {
    const selector = focused.project ? `[data-project="${CSS.escape(focused.project)}"]`
      : `[data-for="${CSS.escape(focused.for)}"][data-tool="${focused.tool}"]`;
    $("projects").querySelector(selector)?.focus({preventScroll: true});
  }
}

function renderWorkspace() {
  const p = current();
  $("empty").hidden = !!p; $("workspace").hidden = !p;
  if (!p) return;
  const status = projectStatus(p);
  const language = (choices.language || []).find(c => c.id === p.settings.language);
  $("projectName").textContent = p.name;
  if ($("projectState").textContent !== status.label) $("projectState").textContent = status.label;
  $("projectState").className = "badge " + status.cls;
  $("projectMeta").textContent = `${p.source.file_name} · ${p.source.pages} ${plural(p.source.pages, "strana", "strany", "stran")} · ${language ? language.label : p.settings.language}`
    + (p.working_copy ? " · starší textová vrstva odstraněna" : "");
  const manual = p.steps.find(s => s.manual || s.id === "export");
  const ready = manual && reviewReady(p, manual);
  const waiting = p.steps.some(s => layoutWaiting(p, s));
  const canRun = p.steps.some(s => s.implemented) && !waiting && !ready;
  const exportable = p.steps.some(s => s.implemented && (s.manual || s.id === "export"));
  $("runButton").disabled = p.running || !canRun;
  $("runButton").hidden = !canRun;
  $("runButton").title = "Spustí zbývající automatické kroky až po ruční kontrolu";
  $("stopButton").hidden = !p.running;
  $("exportButton").disabled = !ready || !exportable || waiting;
  $("exportButton").classList.toggle("primary", !$("exportButton").disabled);
  $("exportButton").title = waiting ? "Nejprve schvalte rozvržení." : !exportable ? "Export zatím není k dispozici."
    : !ready ? "Nejprve dokončete automatické zpracování." : "Exportovat dokument s uloženými opravami";
  const failed = p.steps.find(s => s.state === "failed");
  $("projectError").hidden = !failed;
  const message = failed ? `${failed.label}: ${failed.message || "krok selhal."}` : "";
  if ($("errorMessage").textContent !== message) $("errorMessage").textContent = message;
  const offer = failed && STEP_ACTIONS[failed.action];
  const button = $("errorAction");
  button.hidden = !offer;
  if (offer) {
    if (button.textContent !== offer.label) button.textContent = offer.label;
    button.disabled = p.running;
    button.onclick = () => act(async () => {
      if (await leavePreview(() => api(`/projects/${p.id}/${offer.path}`, "POST"))) await refresh();
    });
  }
  if (rerunAsked && rerunAsked.project !== p.id) hideRerunConfirm();
  renderSteps(p);
  renderStepPreview(p);
}

// The layout regions are done but wait for the person to approve them (ADR 0006): the Layout tile says so.
const layoutWaiting = (p, s) => s.id === "regions" && p.layout === "waiting" && !p.running && ["done", "warning"].includes(s.state);
const stepStatus = (p, s) => layoutWaiting(p, s) ? "Čeká na schválení" : STATE_LABELS[s.state] || s.state;
const finished = s => ["done", "warning"].includes(s.state);
const statusClass = (p, s) => layoutWaiting(p, s) ? "waiting" : s.state;

// The tiles of the strip: one per step, or one per step group (GLOSSARY), whose steps the preview panel switches between.
function stepTiles(p) {
  const tiles = [];
  for (const s of p.steps) {
    if (s.group && tiles.at(-1)?.group === s.group) tiles.at(-1).steps.push(s);
    else tiles.push({group: s.group, steps: [s]});
  }
  return tiles;
}
// A group shows the worst state of its steps and names the step it comes from.
function groupStatus(steps) {
  const known = steps.filter(s => s.implemented), warned = known.filter(s => s.state === "warning");
  const names = warned.map(s => s.label).join(", ");
  const active = known.find(s => s.state === "failed") || known.find(s => s.state === "running");
  const next = known.find(s => !finished(s));
  const note = names && next ? `Varování: ${names}` : "";
  if (active?.state === "running") {
    const {done, total} = active.progress || {};
    return {cls: "running", text: active.label + (total ? ` ${done}/${total}` : ""), active, note};
  }
  if (active) return {cls: "failed", text: `${STATE_LABELS.failed}: ${active.label}`, active, note};
  if (next) return {cls: "pending", text: STATE_LABELS.pending + (next === known[0] ? "" : `: ${next.label}`), note};
  return names ? {cls: "warning", text: `${STATE_LABELS.warning}: ${names}`, note} : {cls: "done", text: STATE_LABELS.done, note};
}
function tileMarkup(p, {group, steps}, index) {
  const [s] = steps;
  const status = group ? groupStatus(steps) : {cls: statusClass(p, s), text: stepStatus(p, s), active: s, note: ""};
  const running = status.active?.state === "running" ? status.active : null;
  const left = running ? timeLeft(running.progress) : "";
  const progress = running?.progress ? `<progress max="${running.progress.total || 1}" value="${running.progress.done}" title="${esc(left)}"></progress>${left ? `<span class="left">${esc(left)}</span>` : ""}` : "";
  const implemented = steps.some(step => step.implemented), selected = steps.some(step => step.id === selectedStep);
  const messages = steps.filter(step => step.message).map(step => group ? `${step.label}: ${step.message}` : step.message);
  const title = [implemented ? "" : "Krok zatím není k dispozici.", ...messages].filter(Boolean).join("\n");
  return `<li><button class="step ${status.cls} ${implemented ? "" : "unavailable"} ${selected ? "selected" : ""}" ${group ? `data-group="${esc(group)}"` : `data-step="${esc(s.id)}"`} ${selected ? 'aria-current="step"' : ""} title="${esc(title)}">
      <span class="number">${index + 1}</span><span class="label">${esc(group || s.label)}</span>${progress}
      <span class="state">${esc(status.text)}</span>${status.note ? `<span class="note">${esc(status.note)}</span>` : ""}</button></li>`;
}
async function openStep(id) {
  if (id === selectedStep || !await leavePreview()) return;
  hideRerunConfirm();
  selectedStep = id;
  renderWorkspace();
}
function renderSteps(p) {
  const strip = $("steps"), tiles = stepTiles(p);
  const buttons = () => [...strip.querySelectorAll(".step")];
  const focused = buttons().indexOf(document.activeElement);
  const changed = buttons().findIndex(tile => tile.matches(".selected")) !== tiles.findIndex(t => t.steps.some(s => s.id === selectedStep));
  const markup = tiles.map((tile, index) => tileMarkup(p, tile, index)).join("");
  if (stepMarkup === markup) return;
  strip.innerHTML = stepMarkup = markup;
  buttons().forEach((button, index) => button.onclick = () => act(async () => {
    const {steps} = stepTiles(current())[index];
    if (steps.some(s => s.id === selectedStep)) return;
    // A group opens at the step that needs attention or works now, otherwise at its first.
    await openStep((groupStatus(steps).active || steps[0]).id);
  }));
  if (focused >= 0) buttons()[focused]?.focus({preventScroll: true});
  updateStepStrip();
  if (changed) revealStep();
}

// The steps of the open step's group, switched inside the preview panel.
function renderStepSwitch(p, step) {
  const nav = $("stepPreview").querySelector(".step-switch");
  if (!nav) return;
  const markup = p.steps.filter(s => s.group === step.group).map(s => `<button type="button" class="${s.state}" data-step="${esc(s.id)}" ${s.id === step.id ? 'aria-current="true"' : ""}>
      <span class="label">${esc(s.label)}</span><span class="state">${esc(stepStatus(p, s))}</span></button>`).join("");
  if (nav.dataset.markup === markup) return;
  const focused = nav.contains(document.activeElement) && document.activeElement.dataset.step;
  nav.innerHTML = nav.dataset.markup = markup;
  nav.querySelectorAll("button").forEach(button => button.onclick = () => act(() => openStep(button.dataset.step)));
  if (focused) nav.querySelector(`[data-step="${focused}"]`)?.focus({preventScroll: true});
}

function updateStepStrip() {
  const strip = $("steps"), prev = $("prevSteps"), next = $("nextSteps");
  // Measure against all available space, including the buttons when shown.
  const available = strip.clientWidth + prev.offsetWidth + next.offsetWidth;
  prev.hidden = next.hidden = strip.scrollWidth <= available + 1;
  const start = strip.scrollLeft <= 1, end = strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 1;
  if (start && prev.matches(":focus")) strip.querySelector("button")?.focus({preventScroll: true});
  if (end && next.matches(":focus")) strip.querySelector("li:last-child button")?.focus({preventScroll: true});
  prev.disabled = start;
  next.disabled = end;
}

function revealStep() {
  const tile = $("steps").querySelector(".step:focus") || $("steps").querySelector(".selected");
  if (!tile) return;
  const strip = $("steps");
  const item = tile.getBoundingClientRect(), bounds = strip.getBoundingClientRect();
  if (item.left < bounds.left + 4) strip.scrollLeft += item.left - bounds.left - 4;
  else if (item.right > bounds.right - 4) strip.scrollLeft += item.right - bounds.right + 4;
}

// What the person can change about an automatic step: the project settings its result depends on, or the layout.
const STEP_SETTINGS = {ocr: ["ai_reading"], problems: ["problem_unreadable_confidence", "problem_doubtful_confidence", "project_dictionary"],
                       reconstruct: ["reconstruction_accept_confidence"], lookup: ["web_lookup"]};
const LAYOUT_DECIDES = ["layout", "order"];
// The settings each finished step ran with, noted when a save changes them; kept until the page is reloaded.
const usedSettings = new Map();
function noteUsedSettings(p) {
  for (const s of p.steps) {
    const key = `${p.id}/${s.id}`;
    if (STEP_SETTINGS[s.id] && s.state !== "pending" && usedSettings.get(key)?.started !== s.started)
      usedSettings.set(key, {started: s.started, settings: p.settings});
  }
}
function settingsChanged(p, step) {
  const used = usedSettings.get(`${p.id}/${step.id}`);
  return used?.started === step.started && step.state !== "pending"
    && STEP_SETTINGS[step.id].some(name => JSON.stringify(used.settings[name]) !== JSON.stringify(p.settings[name]));
}

let previewKey = "";
function renderStepPreview(p) {
  const container = $("stepPreview");
  const step = p.steps.find(s => s.id === selectedStep);
  updateRerunButton(p, step);
  if (!step) {
    previewKey = "";
    disposePreview();
    container.innerHTML = `<p class="placeholder">Klepnutím na krok pracovního postupu otevřete jeho náhled.</p>`;
    return;
  }
  // Re-render only when the step changed, so a preview being zoomed is not reset by polling.
  const stale = !!STEP_SETTINGS[step.id] && settingsChanged(p, step);
  const key = [p.id, step.id, step.state, step.run_id, step.finished, step.progress && step.progress.done, stale].join("|");
  if (key === previewKey) {
    const status = container.querySelector(".facts .state");
    if (status.textContent !== stepStatus(p, step)) status.textContent = stepStatus(p, step);
    renderStepSwitch(p, step);
    if (livePreview) livePreview.update(p);
    return;
  }
  // A run in another tab can replace the selected step. Keep the editor until the
  // draft is resolved, then the next poll can mount the new preview.
  if (livePreview?.hasPending?.()) return;
  previewKey = key;
  const held = container.contains(document.activeElement) ? document.activeElement : null;
  const focus = held?.id ? `#${held.id}` : held?.dataset.step ? `.step-switch [data-step="${held.dataset.step}"]` : "";
  disposePreview();
  const facts = [step.started && `zahájeno ${dateTime(step.started)}`,
                 step.duration != null && `trvání ${seconds(step.duration)}`,
                 step.progress && `${step.progress.label || ""} ${step.progress.done}/${step.progress.total}`,
                 step.state === "running" && timeLeft(step.progress)].filter(Boolean);
  const rerunnable = step.implemented && step.state !== "pending";
  container.innerHTML = `${step.group ? `<nav class="step-switch" aria-label="${esc(step.group)}"></nav>` : ""}<div class="preview-head"><h2>${esc(step.label)}</h2>${STEP_SETTINGS[step.id] ? `<button id="stepSettings" type="button">Nastavení kroku</button>` : ""}${LAYOUT_DECIDES.includes(step.id) ? `<button id="editLayout" type="button">Upravit v Rozvržení</button>` : ""}${rerunnable ? `<button id="rerunStep" type="button" title="Spustí krok znovu od čistého stavu; jeho výsledky i výsledky všech dalších kroků se nahradí">Spustit znovu</button>` : ""}${rerunnable && step.fresh_rerun ? `<button type="button" data-fresh-rerun title="Spustí krok znovu a nepřevezme nic z dřívějších běhů (např. AI přečte znovu každou oblast, i nezměněnou)">${esc(step.fresh_rerun)}</button>` : ""}</div>
    <div class="facts"><span class="state">${esc(stepStatus(p, step))}</span>${facts.length ? " · " + esc(facts.join(" · ")) : ""}</div>
    ${step.message ? `<div class="notice ${step.state === "failed" ? "error" : ""}">${esc(step.message)}</div>` : ""}${stale ? `<div class="notice settings-changed">Nastavení se změnilo, projeví se po novém spuštění. <button type="button" class="notice-action" data-settings-rerun>Spustit znovu</button></div>` : ""}<div class="preview-body"></div>`;
  renderStepSwitch(p, step);
  if (focus) container.querySelector(focus)?.focus({preventScroll: true});
  const body = container.querySelector(".preview-body");
  if (rerunnable) container.querySelector("#rerunStep").onclick = () => act(() => rerunStep(p.id, step));
  if (stale) container.querySelector("[data-settings-rerun]").onclick = () => act(() => rerunStep(p.id, step));
  if (STEP_SETTINGS[step.id]) $("stepSettings").onclick = () => openSettings(step.id);
  if (LAYOUT_DECIDES.includes(step.id)) $("editLayout").onclick = () => act(() => openStep("regions"));
  const fresh = container.querySelector("[data-fresh-rerun]");
  if (fresh) fresh.onclick = () => act(() => rerunStep(p.id, step, true));
  updateRerunButton(p, step);
  // Manual review opens as soon as automation has done its part, whatever its own state (it runs at export).
  const ready = ["done", "warning"].includes(step.state) || (step.manual && reviewReady(p, step));
  if (!step.implemented) body.innerHTML = `<p class="placeholder">Tento krok zatím není k dispozici.</p>`;
  else if (step.manual && !ready) body.innerHTML = `<p class="placeholder">Ruční kontrola bude k dispozici po dokončení automatického zpracování.</p>`;
  else if (!ready) body.innerHTML = `<p class="placeholder">Náhled bude k dispozici po dokončení kroku.</p>`;
  else act(async () => {
    const preview = await loadPreview(step.id);
    if (key !== previewKey) return;  // another step or state was opened meanwhile
    if (!preview) body.innerHTML = `<p class="placeholder">Tento krok zatím nemá náhled.</p>`;
    else await preview(body, p, step);
  });
}

// Rerun: the step and every later step start again from a clean slate. Rerunning a step before manual review
// can discard both layout edits and manual corrections. Confirm the impact the server reported.
let rerunAsked = null;
function updateRerunButton(p, step) {
  const button = $("rerunStep");
  if (button) button.disabled = p.running;
  document.querySelectorAll("[data-fresh-rerun], [data-settings-rerun]").forEach(other => other.disabled = p.running);
  if (p.running && rerunAsked && rerunAsked.project === p.id) hideRerunConfirm();
}
function hideRerunConfirm() { rerunAsked = null; $("rerunConfirm").hidden = true; $("rerunConfirm").innerHTML = ""; }
function cancelRerun() {
  const trigger = rerunAsked.fresh ? document.querySelector("[data-fresh-rerun]") : $("rerunStep");
  hideRerunConfirm();
  trigger?.focus();
}
function askRerunConfirm(projectId, step, impact, fresh, changed = false) {
  const {corrections, layout} = impact;
  const losses = [];
  if (layout) {
    const {pages, notes} = layout;
    losses.push(`úpravy rozvržení na ${pages} ${plural(pages, "straně", "stranách", "stranách")}`);
    if (notes) losses.push(`${notes} ${plural(notes, "poznámku", "poznámky", "poznámek")} pro AI`);
  }
  if (corrections) losses.push(`${corrections} ${plural(corrections, "ruční opravu", "ruční opravy", "ručních oprav")}`);
  rerunAsked = {project: projectId, fresh};
  const box = $("rerunConfirm");
  box.innerHTML = `<p>${changed ? "Mezitím se změnily uložené úpravy. " : ""}Opakování kroku „${esc(step.label)}“ zahodí <strong>${esc(new Intl.ListFormat("cs").format(losses))}</strong>.
    Krok a všechny další kroky se spustí znovu od čistého stavu.</p>
    <div class="confirm-actions"><button type="button" data-rerun-cancel>Zrušit</button>
    <button type="button" class="danger" data-rerun-confirm>Zahodit změny a spustit znovu</button></div>`;
  box.querySelector("[data-rerun-cancel]").onclick = cancelRerun;
  box.querySelector("[data-rerun-confirm]").onclick = () => act(() => postRerun(projectId, step, impact, fresh));
  box.hidden = false;
  box.querySelector("[data-rerun-cancel]").focus();
}
// fresh: the forced fresh rerun of a step that takes results over from earlier runs (step.fresh_rerun).
async function rerunStep(projectId, step, fresh = false) {
  hideRerunConfirm();
  const editor = livePreview;
  if (editor?.flush && !await editor.flush()) return;
  if (editor !== livePreview) return;
  const impact = await api(`/projects/${projectId}/steps/${encodeURIComponent(step.id)}/rerun`);
  if (currentId !== projectId || selectedStep !== step.id) return;
  if (impact.corrections || impact.layout) askRerunConfirm(projectId, step, impact, fresh);
  else await postRerun(projectId, step, impact, fresh);
}
async function postRerun(projectId, step, impact, fresh) {
  // The user may have edited again while the impact request was in flight.
  try {
    const body = {discard_corrections: impact.corrections, corrections_revision: impact.corrections_revision,
                  discard_layout: impact.layout, fresh};
    if (!await leavePreview(() => api(`/projects/${projectId}/steps/${encodeURIComponent(step.id)}/rerun`, "POST", body))) return;
  } catch (e) {
    if (e.status === 409 && typeof e.data?.corrections === "number" && (e.data.layout || e.data.corrections)
        && currentId === projectId && selectedStep === step.id) return askRerunConfirm(projectId, step, e.data, fresh, true);
    throw e;
  }
  hideRerunConfirm();
  toast(`Krok „${step.label}“ se spouští znovu.`);
  await refresh();
}

// Every implemented step before the manual one has finished and nothing runs: the user can review.
function reviewReady(p, step) {
  const before = p.steps.slice(0, p.steps.indexOf(step));
  return !p.running && before.every(s => !s.implemented || ["done", "warning"].includes(s.state));
}

// When a run of the open project ends at the layout approval or at manual review, that step opens by itself.
let wasRunning = {};
function openReviewAfterRun() {
  const p = current();
  if (!p) return;
  const ended = wasRunning[p.id] && !p.running;
  wasRunning = Object.fromEntries(projects.map(project => [project.id, project.running]));
  if (!ended || livePreview?.hasPending?.()) return;
  const review = p.steps.find(s => s.manual && s.implemented);
  const layout = p.steps.find(s => layoutWaiting(p, s));
  if (layout) {
    // the run stopped at Layout: the editor opens (also after a layout round)
    if (selectedStep !== layout.id) selectedStep = layout.id;
  } else if (review && review.state === "pending" && reviewReady(p, review)
      && selectedStep !== review.id) selectedStep = review.id;
}

async function refresh() {
  if (refreshBusy) return;
  refreshBusy = true;
  try {
    const data = await api("/projects");
    projects = data.projects; steps = data.steps; choices = data.choices;
    if (currentId && !current()) { currentId = null; selectedStep = null; disposePreview(); }
    $("connection").textContent = "Připojeno"; $("connection").className = "connection online";
    openReviewAfterRun();
    renderProjects(); renderWorkspace();
  } catch (e) {
    $("connection").textContent = "Aplikace neodpovídá"; $("connection").className = "connection offline";
  } finally {
    refreshBusy = false;
  }
}

async function selectProject(id) {
  if (id !== currentId) {
    if (!await leavePreview()) return false;
    const p = projects.find(project => project.id === id);
    const start = p?.steps.find(s => layoutWaiting(p, s) || s.state === "failed" || s.state === "running")
      || p?.steps.find(s => s.id === "export" && ["done", "warning"].includes(s.state))
      || p?.steps.find(s => s.manual && s.implemented && reviewReady(p, s));
    selectedStep = start?.id ?? null;
    hideRerunConfirm();
  }
  currentId = id;
  try { localStorage.setItem("ocrmaker.project", id); } catch {}
  renderProjects(); renderWorkspace();
  return true;
}

function fillLanguages(select, value) {
  select.innerHTML = (choices.language || []).map(c => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join("");
  select.value = value;
}

function openNewProject() {
  $("newForm").reset();
  fillLanguages($("newLanguage"), "ces");
  $("newDialog").querySelector('[role="alert"]').hidden = true;
  $("newDialog").showModal();
}

async function createProject(event) {
  event.preventDefault();
  const file = $("newSource").files[0];
  if (!file) return toast("Vyberte zdrojové PDF.");
  const form = new FormData();
  form.append("source", file);
  form.append("name", $("newName").value);
  form.append("language", $("newLanguage").value);
  $("newSubmit").disabled = true;
  try {
    const project = await api("/projects", "POST", form);
    $("newDialog").close();
    await refresh();
    await selectProject(project.id);
    toast(`Projekt „${project.name}“ je vytvořený.`);
  } finally {
    $("newSubmit").disabled = false;
  }
}

// AI provider, model and reasoning effort; an empty model value means the provider's default model.
function fillProviders(provider, model, effort) {
  $("settingsEffort").innerHTML = (choices.ai_effort || []).map(c => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join("");
  $("settingsEffort").value = effort || "medium";
  $("settingsProvider").innerHTML = (choices.ai_provider || []).map(c => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join("");
  $("settingsProvider").value = provider;
  fillModels(model);
}
function fillModels(model) {
  const provider = (choices.ai_provider || []).find(c => c.id === $("settingsProvider").value);
  const models = (choices.ai_model || {})[$("settingsProvider").value] || [];
  const fallback = provider && models.find(m => m.id === provider.default_model);
  $("settingsModel").innerHTML = `<option value="">Výchozí${fallback ? ` (${esc(fallback.label)})` : ""}</option>` +
    models.map(m => `<option value="${esc(m.id)}">${esc(m.label)}</option>`).join("");
  $("settingsModel").value = model || "";
}
function aiChoice() {
  return {ai_provider: $("settingsProvider").value, ai_model: $("settingsModel").value || null, ai_effort: $("settingsEffort").value};
}

// stepId: show the settings of that step first.
function openSettings(stepId) {
  const p = current();
  if (!p) return;
  fillLanguages($("settingsLanguage"), p.settings.language);
  fillProviders(p.settings.ai_provider, p.settings.ai_model, p.settings.ai_effort);
  $("checkAiResult").textContent = ""; $("checkAiResult").className = "check-result";
  $("settingsUnreadable").value = p.settings.problem_unreadable_confidence;
  $("settingsDoubtful").value = p.settings.problem_doubtful_confidence;
  $("settingsDictionary").value = (p.settings.project_dictionary || []).join("\n");
  $("settingsReconstruction").value = p.settings.reconstruction_accept_confidence;
  $("settingsWebLookup").checked = p.settings.web_lookup !== false;
  $("settingsAutoApprove").checked = p.settings.layout_auto_approve === true;
  $("settingsAiReading").checked = p.settings.ai_reading === true;  // a project made before the switch: off
  $("settingsAiParallel").value = p.settings.ai_reading_parallel;
  $("settingsAiReadingModel").textContent = (choices.ai_reading || {}).model || "";
  $("settingsAiParallel").max = (choices.ai_reading || {}).max_parallel || "";
  $("settingsDialog").querySelector('[role="alert"]').hidden = true;
  $("settingsUnreadable").setCustomValidity("");
  $("settingsDialog").showModal();
  const section = stepId && $("settingsDialog").querySelector(`[data-settings="${stepId}"]`);
  if (!section) return;
  section.querySelector("input").focus({preventScroll: true});
  section.scrollIntoView({block: "center"});
}

async function saveSettings(event) {
  event.preventDefault();
  const before = current();
  await api(`/projects/${currentId}/settings`, "PUT", {language: $("settingsLanguage").value, ...aiChoice(),
    problem_unreadable_confidence: Number($("settingsUnreadable").value),
    problem_doubtful_confidence: Number($("settingsDoubtful").value),
    project_dictionary: $("settingsDictionary").value,
    reconstruction_accept_confidence: Number($("settingsReconstruction").value),
    web_lookup: $("settingsWebLookup").checked,
    layout_auto_approve: $("settingsAutoApprove").checked,
    ai_reading: $("settingsAiReading").checked,
    ai_reading_parallel: Number($("settingsAiParallel").value)});
  noteUsedSettings(before);
  $("settingsDialog").close();
  await refresh();
}

// Sends a tiny request with the chosen (possibly unsaved) provider and model.
async function checkAi() {
  const result = $("checkAiResult");
  $("checkAi").disabled = true;
  result.className = "check-result"; result.textContent = "Ověřuji…";
  try {
    const answer = await api(`/projects/${currentId}/ai-check`, "POST", aiChoice());
    result.className = "check-result " + (answer.ok ? "ok" : "failed");
    result.textContent = answer.ok ? `${answer.message} Odpověď za ${seconds(answer.duration)}.` : answer.message;
  } catch (e) {
    result.className = "check-result failed"; result.textContent = e.message;
  } finally {
    $("checkAi").disabled = false;
  }
}

function tokens(usage) {
  if (!usage) return "spotřeba tokenů neznámá";
  const n = value => value.toLocaleString("cs-CZ");
  return `vstup ${n(usage.input)} (z mezipaměti ${n(usage.cached_input)}) · výstup ${n(usage.output)} tokenů`;
}
function recordMessage(r) {
  if (r.kind !== "ai_request") return r.message || "";
  const provider = ((choices.ai_provider || []).find(c => c.id === r.provider) || {}).label || r.provider;
  return [`${provider} · ${r.model || "výchozí model"}${r.effort ? ` (${r.effort})` : ""} · ${r.purpose}`, tokens(r.usage), r.error].filter(Boolean).join(" · ");
}

async function deleteProject() {
  const p = current();
  if (!p || !confirm(`Smazat projekt „${p.name}“ se všemi výsledky? Zdrojové PDF na disku zůstane.`)) return;
  await api(`/projects/${p.id}`, "DELETE");
  $("settingsDialog").close();
  currentId = null;
  await refresh();
  toast("Projekt je smazaný.");
}

async function showDiagnostics() {
  const data = await api(`/projects/${currentId}/diagnostics`);
  const labels = Object.fromEntries(steps.map(s => [s.id, s.label]));
  const rows = data.records.filter(r => r.kind !== "step_started").reverse();
  $("diagnosticsBody").innerHTML = rows.length ? `<table><thead><tr><th>Čas</th><th>Záznam</th><th>Krok</th><th>Výsledek</th><th>Trvání</th><th>Zpráva</th></tr></thead><tbody>${
    rows.map(r => `<tr><td>${esc(dateTime(r.time))}</td><td>${esc(r.kind)}</td><td>${esc(labels[r.step] || r.step || "")}</td><td>${esc(r.outcome || "")}</td><td>${esc(seconds(r.duration))}</td><td>${esc(recordMessage(r))}</td></tr>`).join("")
  }</tbody></table>` : `<p class="hint">Projekt zatím nemá žádný záznam.</p>`;
  $("diagnosticsDialog").showModal();
}

function wireControls() {
  new ResizeObserver(() => { updateStepStrip(); revealStep(); }).observe($("steps").parentElement);
  $("steps").onscroll = updateStepStrip;
  for (const [id, direction] of [["prevSteps", -1], ["nextSteps", 1]]) {
    $(id).onclick = () => $("steps").scrollBy(direction * $("steps").clientWidth * .85, 0);
  }
  $("rerunConfirm").onkeydown = event => {
    if (event.key === "Escape") { event.preventDefault(); cancelRerun(); }
  };
  const toggle = $("toggleProjects");
  toggle.onclick = () => toggle.setAttribute("aria-expanded", String(toggle.getAttribute("aria-expanded") !== "true"));
  for (const tool of ["settings", "diagnostics"]) {
    $(tool + "Dialog").onclose = () => {
      // A project status change while the dialog was open may have replaced its opener.
      if (currentId && document.activeElement === document.body) {
        $("projects").querySelector(`[data-for="${CSS.escape(currentId)}"][data-tool="${tool}"]`)?.focus();
      }
    };
  }
  $("newProject").onclick = openNewProject;
  $("emptyNewProject").onclick = openNewProject;
  $("newForm").onsubmit = event => act(() => createProject(event), $("newDialog"));
  $("settingsForm").onsubmit = event => act(() => saveSettings(event), $("settingsDialog"));
  $("deleteProject").onclick = () => act(deleteProject, $("settingsDialog"));
  $("settingsUnreadable").oninput = $("settingsDoubtful").oninput = () => {
    const low = $("settingsUnreadable");
    low.setCustomValidity(low.valueAsNumber > $("settingsDoubtful").valueAsNumber
      ? "Práh nečitelného slova nesmí být vyšší než práh pochybného čtení." : "");
  };
  $("settingsProvider").onchange = () => fillModels(null);
  $("checkAi").onclick = checkAi;
  for (const action of ["run", "export"]) {
    $(action + "Button").onclick = () => act(async () => {
      if (await leavePreview(() => api(`/projects/${currentId}/${action}`, "POST"))) await refresh();
    });
  }
  $("stopButton").onclick = () => act(async () => { await api(`/projects/${currentId}/stop`, "POST"); toast("Zpracování se zastavuje…"); });
  $("projectSearch").oninput = renderProjects;
  $("shutdown").onclick = () => act(async () => {
    if (!confirm("Vypnout aplikaci? Probíhající zpracování se zastaví, hotové kroky zůstanou uložené.")) return;
    if (!await leavePreview(() => api("/application/shutdown", "POST"))) return;
    $("connection").textContent = "Aplikace je vypnutá"; $("connection").className = "connection offline";
  });
  document.querySelectorAll("[data-close]").forEach(button => button.onclick = () => button.closest("dialog").close());
}

async function bootstrap() {
  wireControls();
  try {
    const boot = await (await fetch("/bootstrap.json")).json();
    token = boot.token;
    window.ocrmaker.marker = boot.marker;  // the illegible marker, as the backend writes it
    document.querySelectorAll("[data-marker]").forEach(node => node.textContent = boot.marker);
  } catch {
    $("connection").textContent = "Aplikace neodpovídá"; $("connection").className = "connection offline";
    return;
  }
  await refresh();
  let remembered = null;
  try { remembered = localStorage.getItem("ocrmaker.project"); } catch {}
  const initial = projects.find(p => p.id === remembered) || projects[0];
  if (initial) await selectProject(initial.id);
  setInterval(refresh, POLL_INTERVAL);
}
document.addEventListener("DOMContentLoaded", bootstrap);

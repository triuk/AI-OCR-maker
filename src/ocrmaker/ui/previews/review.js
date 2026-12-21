"use strict";
// Manual review: the scan with a switchable overlay (layout, reading order, confidence) on one side; the
// queue of illegible markers (then the doubtful readings kept as read) and the page's text on the other. Any word can be clicked, on the scan or in
// the text, and corrected, or deleted in the word editor when it is no text (part of a picture read as
// letters); a deleted word keeps a dashed box that puts it back. A manual correction is saved at once and applied
// at export; it never runs a step (ADR 0004). The queue: type the text and press Ctrl+Enter to save it and move on to the next marker; it
// can optionally continue through the accepted reconstructions for a spot check. A resolved marker's text is
// offered as a one-click suggestion for the markers that match it (propagation). The Poznámky tab lists
// region notes, drawn on the scan or entered as percentages.
(function () {
  const {pageViewer, box, svg, rasterBounds, orderClass, drawOrderBlock, api, apiUrl, esc, plural, toast} = window.ocrmaker;
  const MODES = {layout: "Rozvržení", order: "Pořadí čtení", confidence: "Důvěra"};
  // Which step's overlay each mode draws.
  const MODE_STEPS = {layout: "layout", order: "order", confidence: "ocr"};
  const ORIGINS = {ocr: "lokální OCR", ai_reading: "AI čtení", ai: "AI rekonstrukce",
                   publisher: "chyba v tisku (ponecháno)", web: "dohledáno na webu", get marker() { return window.ocrmaker.marker; },
                   doubtful: "pochybné čtení (ponecháno)", manual: "ruční oprava"};
  const BANDS = [[90, "ocr-high"], [75, "ocr-good"], [50, "ocr-low"], [0, "ocr-poor"]];
  const LEGENDS = {
    layout: [{label: "text", cls: "layout-body"}, {label: "nadpis", cls: "layout-heading"},
             {label: "popisek", cls: "layout-caption"}, {label: "tabulka", cls: "layout-table"}, {label: "záhlaví a zápatí", cls: "layout-header"}],
    order: [{label: "článek (číslo = pořadí)", cls: "order-1"}, {label: "záhlaví", cls: "order-header"},
            {label: "zápatí", cls: "order-footer"}, {label: "inzerát", cls: "order-ad"}],
    confidence: [{label: "důvěra 90–100 %", cls: "ocr-high"}, {label: "75–90 %", cls: "ocr-good"},
                 {label: "50–75 %", cls: "ocr-low"}, {label: "pod 50 %", cls: "ocr-poor"}],
  };
  const WORD_LEGEND = [{get label() { return window.ocrmaker.marker; }, cls: "review-marker"},
                       {label: "pochybné čtení", cls: "review-doubtful"}, {label: "ruční oprava", cls: "review-manual"},
                       {label: "smazáno", cls: "review-deleted"},
                       {label: "poznámka", cls: "review-note"}];
  const MATCHES = {reading: "podobné částečné čtení", context: "stejný kontext"};
  // Why an item of an AI reading was flagged (its problem detection signals).
  const REASONS = {inferred: "AI neviděla jasně"};
  const percent = value => (value == null ? "–" : `${Math.round(value)} %`);
  // A word's confidence for a tooltip; an AI-read word has none (null) and shows nothing.
  const trust = value => (value == null ? "" : ` · důvěra ${percent(value)}`);
  const quoted = text => (text ? `„${text}“` : "(prázdný rámeček)");
  let mode = "layout";  // kept while the app is open

  window.stepPreviews.review = async (container, project) => {
    const base = `/projects/${project.id}`;
    const state = {queue: {items: [], counts: {}}, corrections: [], position: 0, pages: {}, modes: {},
                   selected: null, tab: "queue", viewer: null, reconstructions: false, sketching: false, note: null};
    container.innerHTML = `<div class="review">
      <div class="review-scan">
        <div class="review-modes" role="group" aria-label="Překryv skenu">${Object.entries(MODES).map(([id, label]) =>
          `<button type="button" data-mode="${id}">${esc(label)}</button>`).join("")}
          <button type="button" data-sketch title="Tažením na skenu vyznačte oblast a připojte k ní poznámku">Poznámka k oblasti</button>
          <span class="review-legend"></span></div>
        <div class="review-viewer"></div>
      </div>
      <div class="review-side">
        <div class="review-summary"></div>
        <div class="review-tabs" role="tablist" aria-label="Ruční kontrola">
          <button type="button" role="tab" data-tab="queue">Fronta</button>
          <button type="button" role="tab" data-tab="text">Text stránky</button>
          <button type="button" role="tab" data-tab="notes">Poznámky</button>
        </div>
        <div class="review-panel" data-panel="queue"></div>
        <div class="review-panel" data-panel="text" hidden></div>
        <div class="review-panel" data-panel="notes" hidden></div>
      </div>
    </div>`;
    const $ = selector => container.querySelector(selector);
    // A word can span several boxes. All its occurrences share the same correction target.
    const drafts = new Map();
    const writing = new Set();
    const draftKey = (page, target) => `${page}/${target}`;
    const hasPending = () => Boolean(drafts.size || writing.size || state.note?.dirty);
    function bindDraft(input, page, target) {
      const key = draftKey(page, target);
      input.value = drafts.get(key)?.text ?? input.defaultValue;
      input.oninput = () => {
        const dirty = writing.has(key) || input.value !== input.defaultValue;
        if (dirty) drafts.set(key, {page, target, text: input.value});
        else drafts.delete(key);
        if (state.tab === "text") {
          for (const word of container.querySelectorAll(".rw.selected")) word.classList.toggle("draft", dirty);
        }
        showDraftCount();
      };
    }
    function showDraftCount() {
      const button = $(".review-drafts");
      button.hidden = !drafts.size;
      button.textContent = `Neuloženo: ${drafts.size} · zobrazit`;
    }
    function beforeLeave() {
      if (writing.size) {
        toast("Opravy se ještě ukládají. Počkejte na dokončení zápisu.");
        return false;
      }
      if (!hasPending()) return true;
      if (!confirm("V Ruční kontrole máte rozepsané opravy nebo poznámky. Zahodit je a pokračovat?")) return false;
      // Each keystroke replaces a word draft. The note editor instead mutates its note in place.
      const confirmed = new Map(drafts), note = state.note, revision = note?.revision;
      return {discard() {
        const item = current();
        for (const [key, draft] of confirmed) {
          if (drafts.get(key) !== draft || writing.has(key)) continue;
          drafts.delete(key);
          if (state.selected && draftKey(state.selected.page, state.selected.target) === key) state.selected = null;
          if (state.tab === "queue" && item && draftKey(item.page, item.id) === key) renderQueue();
        }
        if (note?.dirty && note === state.note && note.revision === revision && !writing.has("note")) state.note = null;
        showDraftCount();
        state.viewer.redraw();
      }};
    }

    // Data -----------------------------------------------------------------------------------------
    // A filter change or a completed write supersedes both reads of an older refresh.
    let queueRequest = 0, pendingFilter = null;
    async function loadQueue() {
      const request = ++queueRequest;
      const reconstructions = pendingFilter ?? state.reconstructions;
      const isCurrent = () => request === queueRequest && container.isConnected;
      try {
        const [queue, {corrections}] = await Promise.all([
          api(`${base}/review/queue${reconstructions ? "?reconstructions=true" : ""}`),
          api(`${base}/corrections`)]);
        if (!isCurrent()) return false;
        state.queue = queue;
        state.corrections = corrections;
        state.position = Math.min(state.position, Math.max(queue.items.length - 1, 0));
        renderSummary();
        // The winning refresh also redraws any page invalidated by a concurrent write.
        const followFilter = pendingFilter !== null && state.tab === "queue";
        state.reconstructions = reconstructions;
        pendingFilter = null;
        if (followFilter) await goTo(state.position);
        else if (state.viewer) await state.viewer.redraw();
        return isCurrent();
      } catch (error) {
        if (!isCurrent()) return false;
        if (pendingFilter !== null) {
          pendingFilter = null;
          $("[data-reconstructions]").checked = state.reconstructions;
        }
        throw error;
      }
    }
    async function pageView(index) {
      state.pages[index] ??= api(`${base}/review/pages/${index}`);
      return state.pages[index];
    }
    async function modeOverlay(index) {
      const key = `${mode}|${index}`;
      state.modes[key] ??= api(`${base}/steps/${MODE_STEPS[mode]}/overlay/${index}`).catch(error => {
        if (error.status === 404) return null;
        throw error;
      });
      return state.modes[key];
    }
    const pageWords = view => view.articles.flatMap(article => article.blocks.flatMap(block => block.lines.flat()));
    const correctionOf = (page, target) => state.corrections.find(item => item.kind === "text" && item.page === page
                                                                    && item.ids.includes(target)) || null;
    const current = () => state.queue.items[state.position] || null;

    // Saving ---------------------------------------------------------------------------------------
    function save(page, word, text, source) {
      return change(page, "/corrections", "PUT", {page, word, text, source});
    }
    function revert(page, correction) {
      return change(page, `/corrections/${encodeURIComponent(correction.id)}`, "DELETE");
    }
    async function change(page, path, method, body) {
      const answer = await api(`${base}${path}`, method, body);
      delete state.pages[page];
      return {answer, refreshed: await loadQueue()};
    }

    // Scan -----------------------------------------------------------------------------------------
    // Number only articles, in the same order as the transcript and export.
    const articleNumbers = view => new Map(view.articles.filter(item => item.kind === "article")
      .map((item, index) => [item.id, index + 1]));
    function drawOrder(layer, articles, numbers, page) {
      const {width, height} = page.raster;
      const r = Math.min(Math.max(width, height) / 70, width / 2, height / 2);
      const offset = r * 1.25;  // leave space for the outlines of the block and the badge
      const blocks = new Map(articles.flatMap(item => item.blocks.map(block => [block, rasterBounds(page, block.bbox)])));
      const occupied = [...blocks.values()];
      const placed = [];
      // Try the margins of the first block, sliding along them if a nearby article
      // already uses that space. On full-bleed scans prefer a readable number.
      function position([left, top, right, bottom]) {
        let fallback;
        const middle = Math.min(top + r, (top + bottom) / 2);
        for (let d = 0; d < Math.max(width, height); d += 2 * offset) {
          for (const [cx, cy] of [[left - offset - d, middle], [left + r + d, top - offset],
                                 [right + offset + d, middle], [left + r + d, bottom + offset]]) {
            const x = Math.max(r, Math.min(width - r, cx));
            const y = Math.max(r, Math.min(height - r, cy));
            if (placed.some(([px, py]) => Math.hypot(x - px, y - py) < 2 * r)) continue;
            fallback ??= [x, y];
            if (!occupied.some(([x0, y0, x1, y1]) =>
              x + r > x0 && x - r < x1 && y + r > y0 && y - r < y1)) return [x, y];
          }
          if (fallback && d >= 4 * r) break;
        }
        return fallback || [r, r];
      }
      for (const item of articles) {
        const number = numbers.get(item.id) ?? item.number;
        const cls = orderClass(item, number);
        for (const block of item.blocks) drawOrderBlock(layer, block.bbox, cls);
        if (item.kind !== "article" || !item.blocks.length) continue;
        const [x, y] = position(blocks.get(item.blocks[0]));
        placed.push([x, y]);
        const badge = svg("g", {class: `order-badge ${cls}`, "pointer-events": "none"}, layer.parentNode);
        svg("circle", {cx: x, cy: y, r}, badge);
        svg("text", {x, y, "text-anchor": "middle", "dominant-baseline": "central",
                     "font-size": number < 100 ? r * 1.15 : r * .8}, badge).textContent = number;
      }
    }
    function drawMode(layer, overlay, view, page) {
      if (!overlay) return;
      if (mode === "layout") {
        for (const block of overlay.blocks || []) box(block.bbox, {class: `layout-block layout-${block.kind}`}, layer);
      } else if (mode === "order") {
        drawOrder(layer, overlay.articles || [], articleNumbers(view), page);
      } else {
        for (const word of overlay.words || []) {
          // An AI-read word has no confidence (null): it gets no band.
          if (word.text && word.confidence != null) box(word.bbox, {class: `ocr-word ${BANDS.find(([lowest]) => word.confidence >= lowest)[1]}`}, layer);
        }
      }
    }
    function drawNoteBox(layer, bbox, selected, attrs = {}) {
      const stateClass = selected ? " selected" : "";
      box(bbox, {class: `review-outline-backing review-note-backing${stateClass}`, "aria-hidden": "true"}, layer);
      box(bbox, {class: `review-note${stateClass}`, ...attrs}, layer);
    }

    function draw(layer, overlay, page) {
      drawMode(layer, overlay.mode, overlay.view, page);
      const selected = state.selected && state.selected.page === page.index ? state.selected.target : null;
      for (const word of pageWords(overlay.view)) {
        const cls = ["review-word", word.origin === "marker" ? "review-marker" : "", word.origin === "doubtful" ? "review-doubtful" : "",
                     word.deleted ? "review-deleted" : word.origin === "manual" ? "review-manual" : "",
                     selected === word.target ? "review-selected" : ""];
        const tip = word.deleted ? `Smazáno ručně (původně ${quoted(word.previous)})\nKlepnutím vrátíte nebo opravíte`
          : `${quoted(word.text)}\n${ORIGINS[word.origin] || word.origin}${trust(word.confidence)}\nKlepnutím opravíte`;
        if (word.origin === "doubtful" && selected !== word.target) {
          box(word.bbox, {class: "review-outline-backing review-doubtful-backing", "aria-hidden": "true"}, layer);
        }
        box(word.bbox, {class: cls.join(" "), "data-select": word.target, "data-tip": tip}, layer);
      }
      // Over the words, but only a note's outline takes clicks: the words inside stay clickable.
      for (const note of overlay.view.notes || []) {
        const editing = state.note?.id === note.id;
        drawNoteBox(layer, editing ? state.note.bbox : note.bbox, editing,
                    {"data-select": `note:${note.id}`, "data-tip": `Poznámka: ${note.text}\nKlepnutím upravíte`});
      }
      if (state.note && !state.note.id && state.note.page === page.index) drawNoteBox(layer, state.note.bbox, true);
      const item = current();
      if (item && item.page === page.index && state.tab === "queue") box(item.bbox, {class: "review-current"}, layer);
    }
    async function load(index) {
      const [view, overlay] = await Promise.all([pageView(index), modeOverlay(index)]);
      return {view, mode: overlay};
    }
    function active({view}) {
      // Keep an open editor pinned to its original page while the document scrolls underneath it.
      if (state.tab === "text" && (!state.selected || state.selected.page === view.index)) renderText(view);
      if (state.tab === "notes" && (!state.note || state.note.page === view.index)) renderNotes(view);
    }
    async function closeEditor(editor, tab) {
      const key = tab === "text" ? "selected" : "note";
      if (state[key] !== editor) return false;
      state[key] = null;
      await state.viewer.redraw();
      // A click can open a visible page beside the centre. Keep its transcript without scrolling
      // the scan, unless the user moved to a different page while editing.
      if (editor && editor.page !== state.viewer.page() && editor.centre === state.viewer.page()) {
        const view = await pageView(editor.page);
        if (state[key] || state.tab !== tab || editor.centre !== state.viewer.page()) return false;
        if (tab === "text") renderText(view);
        else renderNotes(view);
      }
      return !state[key] && state.tab === tab;
    }
    async function closeWord(selected) {
      if (selected) {
        drafts.delete(draftKey(selected.page, selected.target));
        showDraftCount();
      }
      if (!await closeEditor(selected, "text")) return;
      // One correction may span multiple displayed words. Prefer the same word within the group.
      const start = $('.review-text [tabindex="0"]');
      const group = selected
        ? container.querySelectorAll(`.review-text [data-target="${CSS.escape(selected.target)}"]`)
        : [];
      const word = group[selected?.offset] || group[0];
      if (word && start) { start.tabIndex = -1; word.tabIndex = 0; }
      (word || start || $('[data-tab="text"]')).focus();
    }
    async function commitWord(selected, apply, complete = () => closeWord(selected)) {
      if (!selected) return;
      const key = draftKey(selected.page, selected.target), draft = drafts.get(key);
      if (writing.has(key)) return toast("Předchozí oprava tohoto slova se ještě ukládá.");
      writing.add(key);
      try {
        const result = await apply();
        // The user may already be typing a second correction for the same word.
        if (drafts.get(key) === draft) await complete(result);
      } catch (error) { toast(error.message); }
      finally { writing.delete(key); }
    }
    function remove(page, target) {
      return commitWord(state.selected, () => save(page, target, "", "word"));
    }
    async function select(element, page) {
      const target = element.getAttribute("data-select");
      if (!target.startsWith("note:")) return openWord(page.index, target);
      const note = (await pageView(page.index)).notes.find(item => `note:${item.id}` === target);
      if (note) openNote({...note});
    }
    function renderLegend() {
      window.ocrmaker.setLegend($(".review-legend"), [...LEGENDS[mode], ...WORD_LEGEND]);
      container.querySelectorAll("[data-mode]").forEach(button => {
        button.classList.toggle("selected", button.dataset.mode === mode);
        button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
      });
      $("[data-sketch]").setAttribute("aria-pressed", String(state.sketching));
      $("[data-sketch]").classList.toggle("selected", state.sketching);
      $(".review-viewer").classList.toggle("sketching", state.sketching);
    }

    // Side panel -----------------------------------------------------------------------------------
    function renderSummary() {
      const {markers = 0, remaining = 0, doubtful = 0} = state.queue.counts;
      const count = state.corrections.length;
      const marker = esc(window.ocrmaker.marker);
      $(".review-summary").innerHTML = `<strong>${markers ? `Neopravené značky ${marker}: ${remaining} / ${markers}` : `Žádná značka ${marker}`}</strong>${doubtful ? ` · ${doubtful} ${plural(doubtful, "pochybné čtení", "pochybná čtení", "pochybných čtení")} ponecháno ke kontrole` : ""} · ${count} ${plural(count, "ruční oprava", "ruční opravy", "ručních oprav")}
        <button type="button" class="link review-drafts" hidden></button>
        <div class="hint">Opravu uložte tlačítkem nebo Ctrl+Enter. Při exportu se použijí uložené opravy. Export je možný i se zbývajícími značkami.</div>`;
      showDraftCount();
      $(".review-drafts").onclick = async () => {
        const {page, target} = drafts.values().next().value;
        if (page !== state.viewer.page()) await state.viewer.show(page);
        openWord(page, target);
      };
      $('[data-tab="queue"]').textContent = markers ? `Fronta (${remaining})` : "Fronta";
    }
    function showTab(tab) {
      state.tab = tab;
      for (const button of tabs) {
        const selected = button.dataset.tab === tab;
        button.setAttribute("aria-selected", String(selected));
        button.tabIndex = selected ? 0 : -1;
      }
      container.querySelectorAll("[data-panel]").forEach(panel => panel.hidden = panel.dataset.panel !== tab);
      if (tab === "queue") renderQueue();
      if (state.viewer) state.viewer.redraw();
    }

    function focusEditor(input, previous) {
      if (document.activeElement?.matches("[data-tab]")) return;
      input.focus({preventScroll: true});
      if (previous) input.setSelectionRange(previous.selectionStart, previous.selectionEnd, previous.selectionDirection);
      else if (input.matches("input")) input.select();
      revealEditor(input);
    }
    function revealEditor(input) {
      const editor = input.closest(".word-editor, .queue-item");
      (editor && editor.offsetHeight <= window.innerHeight ? editor : input).scrollIntoView({block: "nearest"});
    }
    function bindEditor(panel, input, store, cancel) {
      panel.querySelector(".word-editor").addEventListener("keydown", event => {
        if (event.key === "Escape") cancel();
        if (event.target === input && event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
          event.preventDefault();
          if (!event.repeat) store();
        }
      });
      panel.querySelector("[data-save]").onclick = store;
      panel.querySelector("[data-cancel]").onclick = cancel;
    }

    function renderQueue() {
      const panel = $('[data-panel="queue"]');
      const items = state.queue.items;
      const filter = `<label class="check queue-filter"><input type="checkbox" data-reconstructions ${(pendingFilter ?? state.reconstructions) ? "checked" : ""}>
          Pokračovat přijatými rekonstrukcemi (namátková kontrola)</label>`;
      const bindFilter = () => panel.querySelector("[data-reconstructions]").onchange = async event => {
        pendingFilter = event.target.checked;
        try { await loadQueue(); } catch (error) { toast(error.message); }
      };
      if (!items.length) {
        panel.innerHTML = `${filter}<p class="placeholder">Automatické zpracování nenechalo žádné nečitelné místo.<br>
          Klepnutím na slovo ve skenu nebo v textu stránky můžete opravit kterékoli slovo.</p>`;
        bindFilter();
        return;
      }
      const item = current();
      const correction = item.correction;
      const checking = item.kind === "reconstruction";
      const kept = item.kind === "doubtful";  // a doubtful reading kept as read: its text is what is written
      const value = correction ? correction.text : checking || kept ? item.text : item.candidate || item.hint;
      const markers = items.filter(entry => entry.kind === "marker").length;
      const doubtful = items.filter(entry => entry.kind === "doubtful").length;
      const suggestion = item.suggestion;
      const reasons = (item.signals || []).map(signal => REASONS[signal]).filter(Boolean).join(", ");
      panel.innerHTML = `${filter}<div class="queue-nav">${items.map((entry, index) =>
          `<button type="button" class="queue-chip ${entry.kind === "marker" ? "" : esc(entry.kind)} ${entry.correction ? "corrected" : ""} ${entry.suggestion ? "suggested" : ""} ${index === state.position ? "selected" : ""}"
             data-item="${index}" aria-current="${index === state.position}" tabindex="${index === state.position ? 0 : -1}"
             title="Strana ${entry.page + 1}: ${esc(entry.correction || entry.kind === "reconstruction" ? entry.text : quoted(entry.hint))}${entry.suggestion ? ` · návrh ${esc(quoted(entry.suggestion.text))}` : ""}">${index + 1}</button>`).join("")}</div>
        <div class="queue-item">
          <div class="facts">${checking ? `Přijatá rekonstrukce ${state.position - markers - doubtful + 1} z ${items.length - markers - doubtful}` : item.kind === "doubtful" ? `Pochybné čtení ${state.position - markers + 1} z ${doubtful} (ponecháno, jak bylo přečteno)` : `Značka ${state.position + 1} z ${markers}`} · strana ${item.page + 1}${correction ? " · opraveno" : ""}</div>
          <img class="queue-crop" alt="Výřez skenu s vyznačeným místem" src="${esc(apiUrl(`${base}/review/pages/${item.page}/crop/${encodeURIComponent(item.id)}`))}">
          <p class="queue-context">${item.context.before ? `…${esc(item.context.before)} ` : ""}<mark>${esc(item.text || "∅")}</mark>${item.context.after ? ` ${esc(item.context.after)}…` : ""}</p>
          <dl class="queue-facts">
            <dt>${item.method === "ai_reading" ? "AI čtení" : checking || kept ? "Čtení lokálního OCR" : "Částečné čtení"}</dt><dd>${esc(quoted(item.hint))}</dd>
            ${reasons ? `<dt>Důvod</dt><dd>${esc(reasons)}</dd>` : ""}
            ${checking ? `<dt>Zapsáno</dt><dd>${esc(quoted(item.text))} · ${esc(ORIGINS[item.source === "web" ? "web" : item.status === "publisher_error" ? "publisher" : "ai"])} · důvěra ${percent(item.confidence)}</dd>`
              : `<dt>Návrh AI</dt><dd>${item.candidate ? `${esc(quoted(item.candidate))} · důvěra ${percent(item.confidence)}
              <button type="button" class="link" data-use="candidate">Použít</button>` : "bez návrhu"}</dd>`}
          </dl>
          ${suggestion ? `<div class="queue-suggestion">Návrh z jiné opravy: <strong>${esc(quoted(suggestion.text))}</strong>
              <span class="hint">(${esc(MATCHES[suggestion.match] || suggestion.match)})</span>
              <button type="button" class="primary" data-accept title="Alt+Enter">Přijmout <kbd>Alt+Enter</kbd></button></div>` : ""}
          <label>Správný text<input class="queue-input" value="${esc(value)}" spellcheck="false" autocomplete="off"></label>
          <div class="queue-actions">
            <button type="button" data-step="-1" ${state.position === 0 ? "disabled" : ""}>‹ Předchozí</button>
            <button type="button" data-step="1" ${state.position >= items.length - 1 ? "disabled" : ""}>Další ›</button>
            ${correction ? `<button type="button" data-revert>Vrátit opravu</button>` : ""}
            <button type="button" class="primary push-left" data-save title="Ctrl+Enter">Uložit a další <kbd>Ctrl+Enter</kbd></button>
          </div>
        </div>`;
      const input = panel.querySelector(".queue-input");
      bindDraft(input, item.page, item.id);
      function commitQueue(apply, advance) {
        return commitWord({page: item.page, target: item.id}, apply, async ({answer, refreshed}) => {
          drafts.delete(draftKey(item.page, item.id));
          showDraftCount();
          // A delayed response must not advance a different item or steal focus from another tab.
          if (!refreshed || state.tab !== "queue" || !input.isConnected) return;
          if (answer?.suggestions?.length) {
            const offered = answer.suggestions.length;
            toast(`Text „${input.value.trim()}“ je nabídnut i u ${offered} ${plural(offered, "další značky", "dalších značek", "dalších značek")}; přijmete ho jedním klepnutím.`);
          }
          if (advance) {
            const next = state.queue.items.findIndex((entry, index) => index > state.position && !entry.correction);
            if (next >= 0) state.position = next;
            else if (state.position < state.queue.items.length - 1) state.position += 1;
            else toast(state.queue.counts.remaining ? "Konec fronty; některé značky ještě zbývají." : "Všechny značky jsou opravené.");
          }
          await goTo(state.position);
        });
      }
      function saveAndNext() {
        const text = input.value.trim();
        if (!text) return toast("Zadejte správný text, nebo pokračujte na další místo.");
        return commitQueue(() => save(item.page, item.id, text, "queue"), true);
      }
      function accept() {
        return commitQueue(() => change(item.page, "/review/suggestions", "POST", {page: item.page, word: item.id}), true);
      }
      input.addEventListener("keydown", event => {
        if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); saveAndNext(); }
        if (event.key === "Enter" && event.altKey && suggestion) { event.preventDefault(); accept(); }
      });
      panel.querySelector("[data-save]").onclick = saveAndNext;
      if (suggestion) panel.querySelector("[data-accept]").onclick = accept;
      bindFilter();
      panel.querySelectorAll("[data-step]").forEach(button => button.onclick = () => goTo(state.position + Number(button.dataset.step)));
      const nav = panel.querySelector(".queue-nav");
      const chips = nav.querySelectorAll("[data-item]");
      const active = chips[state.position];
      nav.scrollLeft = active.getBoundingClientRect().left - nav.getBoundingClientRect().left
        - (nav.clientWidth - active.offsetWidth) / 2;
      chips.forEach((button, index) => {
        button.onclick = () => goTo(index);
        button.onkeydown = event => {
          const next = {Home: 0, End: chips.length - 1, ArrowLeft: index - 1, ArrowRight: index + 1}[event.key];
          if (!chips[next]) return;
          event.preventDefault();
          chips[next].focus();
        };
      });
      const use = panel.querySelector('[data-use="candidate"]');
      if (use) use.onclick = () => { input.value = item.candidate; input.oninput(); input.focus({preventScroll: true}); };
      const undo = panel.querySelector("[data-revert]");
      if (undo) undo.onclick = () => commitQueue(() => revert(item.page, correction), false);
      focusEditor(input);
      // The crop can acquire its height only after the image has loaded.
      panel.querySelector(".queue-crop").onload = () => {
        if (input.matches(":focus")) revealEditor(input);
      };
    }
    async function goTo(position) {
      state.position = Math.min(Math.max(position, 0), Math.max(state.queue.items.length - 1, 0));
      renderQueue();
      const item = current();
      if (item) await state.viewer.show(item.page, item.bbox);
      else await state.viewer.redraw();
    }

    function renderText(view) {
      const panel = $('[data-panel="text"]');
      const previous = panel.querySelector(".word-input:focus");
      const selected = state.selected && state.selected.page === view.index ? state.selected : null;
      const words = pageWords(view);
      const group = selected ? words.filter(word => word.target === selected.target) : [];
      const correction = selected && correctionOf(view.index, selected.target);
      const deleted = group.some(word => word.deleted);
      const editor = selected ? `<div class="word-editor">
          <div class="facts">${deleted ? "Smazané slovo" : "Oprava slova"} · strana ${view.index + 1} · ${esc(ORIGINS[group[0] ? group[0].origin : "ocr"] || "")}${correction ? ` · původně ${esc(quoted(correction.previous))}` : ""}</div>
          <img class="queue-crop review-crop" loading="lazy" alt="Výřez skenu s opravovaným slovem"
               src="${esc(apiUrl(`${base}/review/pages/${view.index}/crop/${encodeURIComponent(selected.target)}`))}">
          <input class="word-input" aria-label="Opravené slovo" value="${esc(group.map(word => word.text).filter(Boolean).join(" "))}" spellcheck="false" autocomplete="off">
          <div class="queue-actions">
            <button type="button" data-cancel>Zrušit</button>
            ${correction ? `<button type="button" data-revert>${deleted ? "Vrátit slovo" : "Vrátit opravu"}</button>` : ""}
            ${deleted ? "" : `<button type="button" data-delete title="Tady žádný text není (např. část obrázku)">Smazat slovo</button>`}
            <button type="button" class="primary push-left" data-save>Uložit <kbd>Ctrl+Enter</kbd></button>
          </div></div>` : `<p class="hint">Klepněte na slovo nebo ho vyberte šipkami a stiskněte Enter.</p>`;
      const wordsHtml = line => line.map(word =>
        `<span role="button" tabindex="-1" class="rw rw-${esc(word.origin)} ${selected && word.target === selected.target ? "selected" : ""} ${drafts.has(draftKey(view.index, word.target)) ? "draft" : ""}" data-target="${esc(word.target)}"
          title="${esc(word.deleted ? "smazáno ručně" : ORIGINS[word.origin] || word.origin)}${trust(word.confidence)}">${word.deleted ? `<del>${esc(word.previous || "□")}</del>` : esc(word.text || "□")}</span>`).join(" ");
      function blockHtml(block) {
        if (!block.cell_sizes) return `<p class="review-block review-${esc(block.kind)}">${block.lines.map(wordsHtml).join(" ")}</p>`;
        const rows = block.lines.map((line, i) => {
          let start = 0;
          const cells = block.cell_sizes[i].map(count => {
            const cell = wordsHtml(line.slice(start, start + count));
            start += count;
            return `<td>${cell}</td>`;
          });
          return `<tr>${cells.join("")}</tr>`;
        });
        return `<table class="review-block review-table" aria-label="Tabulka na straně ${view.index + 1}"><tbody>${rows.join("")}</tbody></table>`;
      }
      const numbers = mode === "order" ? articleNumbers(view) : null;
      const text = view.articles.map(article => {
        const number = numbers?.get(article.id);
        const label = number ? `<strong>Článek ${number}</strong>` : "";
        return `<article class="review-article">${label}${article.blocks.map(blockHtml).join("")}</article>`;
      }).join("");
      panel.innerHTML = `${editor}<div class="review-text">${text || `<p class="placeholder">Stránka nemá žádný text.</p>`}</div>`;
      // One tab stop for the transcript. Arrow keys move through words in reading order.
      const targets = Array.from(panel.querySelectorAll("[data-target]"));
      const start = panel.querySelector(".rw.selected") || targets[0];
      if (start) start.tabIndex = 0;
      const transcript = panel.querySelector(".review-text");
      transcript.onclick = event => {
        const word = event.target.closest("[data-target]");
        if (word) {
          const group = targets.filter(el => el.dataset.target === word.dataset.target);
          openWord(view.index, word.dataset.target, group.indexOf(word));
        }
      };
      transcript.onkeydown = event => {
        if (event.altKey || event.ctrlKey || event.metaKey) return;
        const word = event.target.closest("[data-target]");
        if (!word) return;
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          word.click();
        } else if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
          event.preventDefault();
          const next = targets[targets.indexOf(word) + (event.key === "ArrowRight" ? 1 : -1)];
          if (!next) return;
          word.tabIndex = -1;
          next.tabIndex = 0;
          next.focus();
        }
      };
      if (!selected) return;
      const input = panel.querySelector(".word-input");
      bindDraft(input, view.index, selected.target);
      const store = () => commitWord(selected, () => save(view.index, selected.target, input.value, "word"));
      bindEditor(panel, input, store, () => closeWord(selected));
      const erase = panel.querySelector("[data-delete]");
      if (erase) erase.onclick = () => remove(view.index, selected.target);
      const undo = panel.querySelector("[data-revert]");
      if (undo) undo.onclick = () => commitWord(selected, () => revert(view.index, correction));
      focusEditor(input, previous);
    }
    async function openWord(page, target, offset = 0) {
      const selected = state.selected = {page, target, offset, centre: state.viewer.page()};
      const view = await pageView(page);
      if (selected !== state.selected) return;
      if (state.tab !== "text") showTab("text");
      else state.viewer.redraw();
      if (page !== state.viewer.page()) renderText(view);
    }

    // Both drawing and entering bounds open a draft. Only saving the note changes the correction layer.
    function renderNotes(view) {
      const panel = $('[data-panel="notes"]');
      const previous = panel.querySelector(".note-input:focus");
      const editing = state.note && state.note.page === view.index ? state.note : null;
      const editor = editing ? `<div class="word-editor">
          <div class="facts">${editing.id ? "Úprava poznámky" : "Nová poznámka k vyznačené oblasti"} · strana ${view.index + 1}</div>
          <textarea class="note-input" aria-label="Poznámka k oblasti" rows="3" placeholder="Co je na tomto místě potřeba ověřit nebo opravit?">${esc(editing.text)}</textarea>
          <div class="queue-actions">
            <button type="button" data-area>Upravit oblast</button>
            <button type="button" data-cancel>Zrušit</button>
            ${editing.id ? `<button type="button" data-delete>Smazat</button>` : ""}
            <button type="button" class="primary push-left" data-save>Uložit <kbd>Ctrl+Enter</kbd></button>
          </div></div>`
        : `<button type="button" data-area>Nová poznámka</button>
           <p class="hint">Oblast zadejte v procentech nebo zapněte „Poznámka k oblasti“ a vyznačte ji tažením na skenu.</p>`;
      panel.innerHTML = `${editor}${view.notes.length ? `<ul class="note-list">${view.notes.map(note =>
          `<li><button type="button" class="link" data-note="${esc(note.id)}">${esc(note.text)}</button></li>`).join("")}</ul>`
        : `<p class="placeholder">Stránka ${view.index + 1} nemá žádnou poznámku.</p>`}`;
      panel.querySelectorAll("[data-note]").forEach(button => button.onclick = () =>
        openNote({...view.notes.find(note => note.id === button.dataset.note)}));
      panel.querySelector("[data-area]").onclick = () => state.viewer.editRegion(view.index, editing?.bbox, bbox => {
        state.sketching = false;
        renderLegend();
        openNote({page: view.index, text: "", ...editing, bbox}, true);
      });
      if (!editing) return;
      const input = panel.querySelector(".note-input");
      input.oninput = () => { editing.text = input.value; editing.dirty = true; editing.revision++; };
      async function close(id) {
        if (!await closeEditor(editing, "notes")) return;
        const button = id && panel.querySelector(`[data-note="${CSS.escape(id)}"]`);
        (button || panel.querySelector("[data-area]"))?.focus();
      }
      async function commitNote(apply) {
        if (writing.has("note")) return;
        writing.add("note");
        panel.inert = true;
        try {
          const {answer} = await apply();
          panel.inert = false;
          await close(answer?.note?.id);
        } catch (error) { toast(error.message); }
        finally { panel.inert = false; writing.delete("note"); }
      }
      function store() {
        const body = {bbox: editing.bbox, text: input.value};
        return commitNote(() => editing.id
          ? change(view.index, `/review/notes/${encodeURIComponent(editing.id)}`, "PUT", body)
          : change(view.index, "/review/notes", "POST", {...body, page: view.index}));
      }
      bindEditor(panel, input, store, () => close(editing.id));
      const remove = panel.querySelector("[data-delete]");
      if (remove) remove.onclick = () => commitNote(() => revert(view.index, editing));
      focusEditor(input, previous);
    }
    async function openNote(note, adjusted = false) {
      if (writing.has("note")) return toast("Poznámka se ještě ukládá.");
      if (!adjusted && state.note?.dirty && !confirm("Zahodit rozepsanou poznámku a otevřít jinou oblast?")) return;
      note.dirty = adjusted || !note.id;
      note.revision = 0;
      note.centre = state.viewer.page();
      state.note = note;
      const view = await pageView(note.page);
      if (note !== state.note) return;
      if (state.tab !== "notes") showTab("notes");
      else state.viewer.redraw();
      if (note.page !== state.viewer.page()) renderNotes(view);
    }
    function region(bbox, page) {
      state.sketching = false;
      renderLegend();
      openNote({page: page.index, bbox, text: ""});
    }

    // Start ----------------------------------------------------------------------------------------
    try {
      if (!await loadQueue()) return;
    } catch (error) {
      container.innerHTML = `<p class="placeholder">${esc(error.message)}</p>`;
      return;
    }
    renderLegend();
    const tabs = [...container.querySelectorAll("[data-tab]")];
    tabs.forEach((button, index) => {
      const tab = button.dataset.tab;
      const panel = $(`[data-panel="${tab}"]`);
      button.id = `review-tab-${tab}`;
      panel.id = `review-panel-${tab}`;
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", button.id);
      button.setAttribute("aria-controls", panel.id);
      button.onclick = () => showTab(tab);
      button.onkeydown = event => {
        if (event.altKey || event.ctrlKey || event.metaKey) return;
        const next = {Home: 0, End: tabs.length - 1, ArrowLeft: (index + tabs.length - 1) % tabs.length,
                      ArrowRight: (index + 1) % tabs.length}[event.key];
        if (next == null) return;
        event.preventDefault();
        tabs[next].focus();
        showTab(tabs[next].dataset.tab);
      };
    });
    container.querySelectorAll("[data-mode]").forEach(button => button.onclick = () => {
      mode = button.dataset.mode;
      renderLegend();
      state.viewer.redraw();
    });
    $("[data-sketch]").onclick = () => { state.sketching = !state.sketching; renderLegend(); };
    state.viewer = await pageViewer($(".review-viewer"), project, {id: "review"},
                                    {draw, load, active, select, region, sketching: () => state.sketching});
    if (!state.viewer || !container.isConnected) return;
    const warnOnClose = event => {
      if (hasPending()) { event.preventDefault(); event.returnValue = true; }
    };
    window.addEventListener("beforeunload", warnOnClose);
    window.ocrmaker.livePreview({beforeLeave, hasPending, update() {}, dispose() {
      window.removeEventListener("beforeunload", warnOnClose);
    }});
    showTab(state.queue.items.length ? "queue" : "text");
    if (current()) await state.viewer.show(current().page, current().bbox);
    // On short windows the project and workflow controls can fill the whole screen.
    const stage = $(".review-viewer .viewer-stage");
    if (container.isConnected && !$(".queue-input:focus") && stage.getBoundingClientRect().top > window.innerHeight - 160) {
      stage.scrollIntoView({block: "nearest"});
      if (document.activeElement?.dataset.step === "review") stage.focus({preventScroll: true});
    }
  };
})();

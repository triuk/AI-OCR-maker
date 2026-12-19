"use strict";
// The step preview viewer every step reuses: the working raster of a page with the step's overlay on top,
// continuous scrolling, zoom (Ctrl+wheel, buttons, keys) and pan (drag). Steps draw in source page coordinates
// (see ocrmaker/pages.py); the viewer maps them onto the raster with the page's to_raster matrix.
//
//   ocrmaker.pageViewer(container, project, step, {
//     draw(layer, overlay, page, svg) {},  // add SVG shapes in source page coordinates to `layer`
//     describe(overlay, page) {},          // optional: a Czech line about the page shown in the toolbar
//     legend: [{label, cls}],              // optional: overlay classes explained under the toolbar
//     load(index) {},                      // optional: the overlay of a page (default: the step's overlay)
//     select(element, page) {},            // optional: a click (not a drag) on an element with data-select
//     active(overlay, page) {},          // optional: update the side panel only for the current page
//     sketching() {},                      // optional: true while a drag should draw a region, not pan
//     region(bbox, page) {},               // optional: a region dragged while sketching, [x0, y0, x1, y1]
//                                          // in source page coordinates
//   });
//
// It resolves to a handle {show(index, bbox), redraw(), page()} for screens that drive the viewer themselves.
// Elements with a data-tip attribute show its text on hover; svg(tag, attrs, parent) creates elements.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const STEP = 1.25;
  // Keep the place in the document across steps, even when the preview pane changes size.
  const remembered = {};

  function svg(tag, attrs = {}, parent = null) {
    const element = document.createElementNS(NS, tag);
    for (const [key, value] of Object.entries(attrs)) if (value != null) element.setAttribute(key, value);
    if (parent) parent.appendChild(element);
    return element;
  }
  // A rectangle [x0, y0, x1, y1] in source page coordinates.
  function box(bbox, attrs = {}, parent = null) {
    const [x0, y0, x1, y1] = bbox;
    return svg("rect", {x: x0, y: y0, width: x1 - x0, height: y1 - y0, ...attrs}, parent);
  }

  async function overlayOf(project, step, index) {
    try {
      return await window.ocrmaker.api(`/projects/${project.id}/steps/${step.id}/overlay/${index}`);
    } catch (error) {
      if (error.status === 404) return null;
      throw error;
    }
  }

  async function pageViewer(container, project, step, options = {}) {
    const {api, apiUrl, esc} = window.ocrmaker;
    const pages = (await api(`/projects/${project.id}/pages`)).pages;
    if (!container.isConnected) return;
    if (!pages.length) {
      container.innerHTML = `<p class="placeholder">Stránky zatím nejsou načtené. Nejprve dokončete Import.</p>`;
      return;
    }
    const legend = (options.legend || []).map(item => `<span class="legend-item"><i class="${esc(item.cls)}"></i>${esc(item.label)}</span>`).join("");
    container.innerHTML = `<div class="viewer">
      <div class="viewer-toolbar">
        <span class="viewer-page"></span>
        <div class="viewer-tools">
          <button data-act="out" title="Oddálit (−)" aria-label="Oddálit">−</button>
          <button data-act="width" class="viewer-zoom" title="Na šířku okna (0)" aria-label="Na šířku okna"></button>
          <button data-act="in" title="Přiblížit (+)" aria-label="Přiblížit">+</button>
        </div>
        <button data-act="fit">Celá stránka</button>
        <button data-act="actual" title="Pixel obrazu na pixel obrazovky">1 : 1</button>
        <span class="viewer-help">Ctrl + kolečko přiblíží ke kurzoru</span>
      </div>
      ${legend ? `<div class="viewer-legend">${legend}</div>` : ""}
      <div class="viewer-info"></div>
      <div class="viewer-window">
        <div class="viewer-stage" tabindex="0" role="region" aria-label="Náhled dokumentu. Kolečkem posunete stránky, Ctrl a kolečkem změníte měřítko.">
          <div class="viewer-pages"></div>
        </div>
        <div class="viewer-tip" hidden></div>
      </div>
    </div>`;
    const $ = selector => container.querySelector(selector);
    const stage = $(".viewer-stage"), stack = $(".viewer-pages"), tip = $(".viewer-tip");
    const slots = pages.map(page => {
      const canvas = document.createElement("div");
      canvas.className = "viewer-canvas";
      canvas.dataset.page = page.index;
      canvas.style.setProperty("--pixels", `${page.raster.width}px`);
      canvas.style.aspectRatio = `${page.raster.width} / ${page.raster.height}`;
      stack.appendChild(canvas);
      return canvas;
    });
    const saved = remembered[project.id];
    let index = Math.min(saved?.index ?? 0, pages.length - 1);
    let zoom = saved?.zoom ?? 1, mode = saved ? saved.mode : "width";
    const mounted = new Map();
    const widest = pages.reduce((w, p) => Math.max(w, p.raster.width), 0);
    const baseWidth = () => Math.max(100, Math.min(1000, stage.clientWidth - 24));
    const clamp = (x, max) => Math.min(Math.max(0, x), max);

    // Empty slots reserve their exact scroll height. Only visible pages and their neighbours own
    // an image and SVG. A late response cannot draw into a recycled slot or update another page's panel.
    function describe(i) {
      if (i !== index || !stage.isConnected) return;
      $(".viewer-page").textContent = `Strana ${i + 1} z ${pages.length}`;
      const entry = mounted.get(i);
      $(".viewer-info").textContent = entry?.error || (entry?.ready ? options.describe?.(entry.data, pages[i]) || "" : "");
      if (entry?.ready) options.active?.(entry.data, pages[i]);
    }
    function mount(i) {
      const slot = slots[i], page = pages[i];
      const image = new Image();
      image.className = "viewer-image";
      image.draggable = false;
      image.alt = `Sken strany ${i + 1}`;
      image.onerror = () => {
        if (slot.firstChild !== image) return;
        const retry = document.createElement("button");
        retry.className = "viewer-retry";
        retry.textContent = `Stranu ${i + 1} nelze načíst. Zkusit znovu`;
        retry.onclick = () => mount(i);
        slot.replaceChildren(retry);
      };
      image.src = apiUrl(`/projects/${project.id}/pages/${i}/image`);
      const root = svg("svg", {class: "viewer-overlay", viewBox: `0 0 ${page.raster.width} ${page.raster.height}`});
      slot.replaceChildren(image, root);
      const entry = {root};
      mounted.set(i, entry);
      entry.loading = paint(i, entry);
    }
    async function paint(i, entry) {
      const ticket = entry.ticket = Symbol();
      try {
        const data = await (options.load ? options.load(i) : overlayOf(project, step, i));
        if (mounted.get(i) !== entry || ticket !== entry.ticket || !stage.isConnected) return;
        const page = pages[i];
        entry.root.replaceChildren();
        const layer = svg("g", {transform: `matrix(${page.raster.to_raster.join(" ")})`, class: "overlay-layer"}, entry.root);
        if (data) options.draw?.(layer, data, page, svg);
        Object.assign(entry, {ready: true, data, error: null});
      } catch (error) {
        if (mounted.get(i) !== entry || ticket !== entry.ticket) return;
        entry.error = `Překryv strany ${i + 1} nelze načíst. ${error.message}`;
        entry.ready = false;
      }
      describe(i);
    }
    function redraw() {
      return Promise.all(Array.from(mounted, ([i, entry]) => paint(i, entry)));
    }
    function at(y) {
      let lo = 0, hi = slots.length - 1;
      while (lo < hi) {
        const mid = Math.floor((lo + hi) / 2);
        if (slots[mid].offsetTop + slots[mid].offsetHeight + 6 < y) lo = mid + 1;
        else hi = mid;
      }
      return lo;
    }
    function point(x, y) {
      const i = at(stage.scrollTop + y), slot = slots[i];
      return {index: i, x: (stage.scrollLeft + x - slot.offsetLeft) / slot.offsetWidth,
              y: (stage.scrollTop + y - slot.offsetTop) / slot.offsetHeight};
    }
    function position(anchor, x, y) {
      const slot = slots[anchor.index];
      stage.scrollLeft = slot.offsetLeft + anchor.x * slot.offsetWidth - x;
      stage.scrollTop = slot.offsetTop + anchor.y * slot.offsetHeight - y;
    }
    function update() {
      if (!stage.isConnected) return;
      const centre = point(stage.clientWidth / 2, stage.clientHeight / 2);
      remembered[project.id] = {...centre, zoom, mode};
      const first = Math.max(0, at(stage.scrollTop) - 1);
      const last = Math.min(slots.length - 1, at(stage.scrollTop + stage.clientHeight) + 1);
      for (const i of mounted.keys()) {
        if (i < first || i > last) {
          mounted.delete(i);
          slots[i].replaceChildren();
        }
      }
      for (let i = first; i <= last; i++) if (!mounted.has(i)) mount(i);
      if (index !== centre.index) {
        index = centre.index;
        describe(index);
      }
    }
    function size() {
      const {width, height} = pages[index].raster;
      const base = baseWidth();
      if (mode === "width") zoom = 1;
      if (mode === "fit") zoom = Math.min(1, (stage.clientHeight - 24) * width / height / base);
      if (mode === "actual") zoom = width / base;
      stack.classList.toggle("actual", mode === "actual");
      stack.style.width = `${(mode === "actual" ? widest : base * zoom) + 24}px`;
      $(".viewer-zoom").textContent = mode === "actual" ? "1 : 1" : `${Math.round(zoom * 100)} %`;
    }
    function zoomAt(factor, x = stage.clientWidth / 2, y = stage.clientHeight / 2, how = null) {
      const anchor = point(x, y);
      if (mode === "actual") zoom = pages[anchor.index].raster.width / baseWidth();
      mode = how;
      zoom = Math.min(8, Math.max(0.3, zoom * factor));
      size();
      if (mode === "fit") position({index, x: .5, y: .5}, stage.clientWidth / 2, stage.clientHeight / 2);
      else position(anchor, x, y);
      update();
    }
    function show(i, bbox) {
      const {width, height, to_raster: [a,b,c,d,e,f]} = pages[i].raster;
      if (bbox) {
        const x = (bbox[0] + bbox[2]) / 2, y = (bbox[1] + bbox[3]) / 2;
        position({index: i, x: (a*x + c*y + e) / width, y: (b*x + d*y + f) / height},
                 stage.clientWidth / 2, stage.clientHeight / 2);
      } else stage.scrollTop = slots[i].offsetTop - 12;
      update();
      return redraw();
    }
    container.querySelectorAll("[data-act]").forEach(button => button.onclick = () => {
      const act = button.dataset.act;
      if (act === "in") zoomAt(STEP);
      else if (act === "out") zoomAt(1 / STEP);
      else zoomAt(1, undefined, undefined, act);
    });
    wheelZoom(stage, (factor, x, y) => {
      const rect = stage.getBoundingClientRect();
      zoomAt(factor, x - rect.left, y - rect.top);
    });
    stage.onkeydown = event => {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "0") zoomAt(1, undefined, undefined, "width");
      else if (["+", "=", "-"].includes(event.key)) zoomAt(event.key === "-" ? 1 / STEP : STEP);
      else return; // native arrows, Space, Home, End, PageUp and PageDown
      event.preventDefault();
    };
    stage.onscroll = () => { tip.hidden = true; update(); };

    // Keep the initiating page throughout a gesture, even if the pointer crosses the page gap.
    let drag;
    function rasterPoint(event, i) {
      const r = slots[i].getBoundingClientRect(), {width, height} = pages[i].raster;
      return [clamp((event.clientX - r.left) * width / r.width, width),
              clamp((event.clientY - r.top) * height / r.height, height)];
    }
    function sourceBox(page, x0, y0, x1, y1) {
      const [a, b, c, d, e, f] = page.raster.to_source;
      const corners = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(([x, y]) => [a*x + c*y + e, b*x + d*y + f]);
      const xs = corners.map(p => p[0]), ys = corners.map(p => p[1]);
      return [clamp(Math.min(...xs), page.width), clamp(Math.min(...ys), page.height),
              clamp(Math.max(...xs), page.width), clamp(Math.max(...ys), page.height)].map(x => Math.round(x * 100) / 100);
    }
    stage.onpointerdown = event => {
      if (!event.isPrimary || event.button > 1 || drag || event.target === stage || event.target.closest("button")) return;
      const slot = event.target.closest(".viewer-canvas");
      const i = slot ? Number(slot.dataset.page) : null;
      const sketch = event.button === 0 && options.sketching?.();
      if (sketch && !mounted.get(i)?.ready) return;
      drag = {id: event.pointerId, i, startX: event.clientX, startY: event.clientY,
              left: stage.scrollLeft, top: stage.scrollTop, target: event.button === 0 && event.target.closest("[data-select]")};
      if (sketch) {
        drag.origin = rasterPoint(event, i);
        drag.rect = svg("rect", {class: "viewer-sketch"}, mounted.get(i).root);
      } else if (event.pointerType !== "touch") {
        stage.classList.add("dragging");
      }
      if (event.button === 1) event.preventDefault();
      stage.setPointerCapture(event.pointerId);
      tip.hidden = true;
    };
    stage.onpointermove = event => {
      if (drag) {
        if (event.pointerId !== drag.id) return;
        if (drag.rect) {
          const [sx, sy] = drag.origin, [x, y] = rasterPoint(event, drag.i);
          const attrs = {x: Math.min(x, sx), y: Math.min(y, sy), width: Math.abs(x - sx), height: Math.abs(y - sy)};
          for (const [k, v] of Object.entries(attrs)) drag.rect.setAttribute(k, v);
        } else if (event.pointerType !== "touch") {
          stage.scrollLeft = drag.left + drag.startX - event.clientX;
          stage.scrollTop = drag.top + drag.startY - event.clientY;
        }
        return;
      }
      const target = event.target.closest("[data-tip]");
      if (!target || event.pointerType === "touch") { tip.hidden = true; return; }
      const r = stage.getBoundingClientRect();
      tip.textContent = target.dataset.tip;
      tip.hidden = false;
      tip.style.left = `${clamp(event.clientX - r.left + 14, r.width - tip.offsetWidth - 4)}px`;
      tip.style.top = `${clamp(event.clientY - r.top + 16, r.height - tip.offsetHeight - 4)}px`;
    };
    stage.onpointerup = stage.onpointercancel = stage.onlostpointercapture = event => {
      if (!drag || drag.id !== event.pointerId) return;
      const action = drag;
      drag = null;
      action.rect?.remove();
      stage.classList.remove("dragging");
      if (event.type !== "pointerup") return;
      const page = pages[action.i];
      if (action.rect) {
        const [sx, sy] = action.origin, [x, y] = rasterPoint(event, action.i);
        const scale = slots[action.i].offsetWidth / page.raster.width;
        if (Math.min(Math.abs(x - sx), Math.abs(y - sy)) * scale >= 6)
          options.region(sourceBox(page, sx, sy, x, y), page);
      } else if (action.target && Math.hypot(event.clientX - action.startX, event.clientY - action.startY) < 5) {
        options.select?.(action.target, page);
      }
    };
    stage.onpointerleave = () => { tip.hidden = true; };
    size();
    if (saved && saved.index === index) position(saved, stage.clientWidth / 2, stage.clientHeight / 2);
    update();
    describe(index);
    const resize = new ResizeObserver(() => {
      if (!stage.isConnected) { resize.disconnect(); return; }
      const anchor = remembered[project.id];
      if (!anchor) return;
      size();
      position(anchor, stage.clientWidth / 2, stage.clientHeight / 2);
      update();
    });
    resize.observe(stage);
    await mounted.get(index)?.loading;
    return {show, redraw, page: () => index};
  }

  function wheelZoom(stage, zoomAt) {
    stage.addEventListener("wheel", event => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      zoomAt(Math.exp(-event.deltaY * (event.deltaMode === 1 ? 0.05 : 0.0016)), event.clientX, event.clientY);
    }, {passive: false});
  }

  window.ocrmaker = Object.assign(window.ocrmaker || {}, {pageViewer, wheelZoom, svg, box});
})();

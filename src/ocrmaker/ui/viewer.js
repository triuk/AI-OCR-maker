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
// It resolves to {show(index, bbox), redraw(), page(), editRegion(index, bbox, apply)}.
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

  // Overlay colours alone vanish on a colour scan. A white edge around the boxes gives every outline a contrast of its
  // own on any print. The mask keeps the edge outside all the boxes, so it never covers the ink they hold; `keep` names
  // more boxes to spare, such as neighbouring words. Boxes of one call share the mask: draw containers and the boxes
  // inside them with separate calls.
  let edges = 0;
  function scanEdgeMarkup(bboxes, {cls = "", keep = []} = {}) {
    if (!bboxes.length) return "";
    const margin = 24, id = `scan-edge-${++edges}`;
    const path = boxes => boxes.map(([x0, y0, x1, y1]) => `M${x0} ${y0}H${x1}V${y1}H${x0}Z`).join("");
    const outline = path(bboxes);
    const [left, top, right, bottom] = bboxes.reduce(([l, t, r, b], [x0, y0, x1, y1]) =>
      [Math.min(l, x0), Math.min(t, y0), Math.max(r, x1), Math.max(b, y1)]);
    const area = `x="${left - margin}" y="${top - margin}" width="${right - left + 2 * margin}" height="${bottom - top + 2 * margin}"`;
    return `<mask id="${id}" maskUnits="userSpaceOnUse" ${area}><rect ${area} fill="#fff"/><path d="${outline}${path(keep)}"/></mask>`
      + `<path class="scan-edge ${cls}" d="${outline}" mask="url(#${id})" aria-hidden="true"/>`;
  }
  const scanEdges = (layer, bboxes, options) => layer.insertAdjacentHTML("beforeend", scanEdgeMarkup(bboxes, options));

  // A count with its Czech noun: count(3, "slovo", "slova", "slov") is "3 slova".
  const count = (n, one, few, many) => `${n} ${window.ocrmaker.plural(n, one, few, many)}`;

  // Badges stay upright on rotated scans. Transform every corner before taking the bounds.
  function toRaster(page, x, y) {
    const [a, b, c, d, e, f] = page.raster.to_raster;
    return [a * x + c * y + e, b * x + d * y + f];
  }
  function rasterBounds(page, [x0, y0, x1, y1]) {
    const points = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(([x, y]) => toRaster(page, x, y));
    const xs = points.map(p => p[0]), ys = points.map(p => p[1]);
    return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  }
  const orderClass = (item, number = item.number) =>
    item.kind === "article" ? `order-${(number - 1) % 8 + 1}` : `order-${item.kind}`;

  // Number badges are sized relative to the raster so they read the same at any resolution.
  const badgeSize = page => Math.max(page.raster.width, page.raster.height) / 70;

  // Finds the centre of a label next to its box, in raster pixels. It tries the margins around the box, sliding along
  // them if other print or an earlier label already uses that space. On full-bleed scans it prefers a readable label.
  function labelPlacer(page, bboxes) {
    const {width, height} = page.raster;
    const occupied = bboxes.map(bbox => rasterBounds(page, bbox)), placed = [];
    const hits = (x, y, w, h, others) => others.some(([x0, y0, x1, y1]) =>
      x + w > x0 && x - w < x1 && y + h > y0 && y - h < y1);
    return (bbox, labelWidth, labelHeight) => {
      const w = Math.min(labelWidth, width) / 2, h = Math.min(labelHeight, height) / 2;
      const gap = h * 0.25;  // leave space for the outlines of the box and the label
      const [left, top, right, bottom] = rasterBounds(page, bbox);
      const middle = Math.min(top + h, (top + bottom) / 2);
      let spot = null, free = false;
      for (let d = 0; d <= 4 * h || !spot && d < Math.max(width, height); d += 2 * (h + gap)) {
        for (const [cx, cy] of [[left - w - gap - d, middle], [left + w + d, top - h - gap],
                                [right + w + gap + d, middle], [left + w + d, bottom + h + gap]]) {
          const x = Math.max(w, Math.min(width - w, cx)), y = Math.max(h, Math.min(height - h, cy));
          if (hits(x, y, w, h, placed)) continue;
          free = !hits(x, y, w, h, occupied);
          if (free || !spot) spot = [x, y];
          if (free) break;
        }
        if (free) break;
      }
      const [x, y] = spot || [w, h];
      placed.push([x - w, y - h, x + w, y + h]);
      return [x, y];
    };
  }

  // Block labels in the margins: [{bbox, text, cls, tip}].
  function blockBadges(root, page, items) {
    const size = badgeSize(page), place = labelPlacer(page, items.map(item => item.bbox));
    for (const {bbox, text, cls, tip} of items) {
      const width = size * (0.55 * String(text).length + 0.6), height = size * 1.15;
      const [x, y] = place(bbox, width, height);
      const group = svg("g", {class: `block-badge ${cls}`, "data-tip": tip}, root);
      svg("rect", {x: x - width / 2, y: y - height / 2, width, height, rx: size * 0.2}, group);
      svg("text", {x, y, "font-size": size, "text-anchor": "middle", "dominant-baseline": "central"}, group).textContent = text;
    }
  }
  function orderBadge(root, page, place, bbox, text, attrs) {
    const r = Math.min(badgeSize(page), page.raster.width / 2, page.raster.height / 2);
    const [x, y] = place(bbox, 2 * r, 2 * r);
    const group = svg("g", attrs, root);
    svg("circle", {cx: x, cy: y, r}, group);
    svg("text", {x, y, "font-size": String(text).length < 3 ? r * 1.15 : r * 0.8, "text-anchor": "middle",
                 "dominant-baseline": "central"}, group).textContent = text;
  }

  async function overlayOf(project, step, index) {
    try {
      return await window.ocrmaker.api(`/projects/${project.id}/steps/${step.id}/overlay/${index}`);
    } catch (error) {
      if (error.status === 404) return null;
      throw error;
    }
  }

  // Both the preview and the layout editor keep the centre in page fractions. Their headers, gaps
  // and viewport sizes differ. Each slot is positioned relative to its own scrolling stage.
  function pageViewport(stage, project, views, layout, {change, margin = 24} = {}) {
    const slots = views.map(view => view.canvas);
    const saved = remembered[project.id];
    let zoom = saved?.zoom ?? 1, mode = saved ? saved.mode : "width";
    const baseWidth = () => Math.max(100, Math.min(1000, stage.clientWidth - margin));
    function at(y) {
      let lo = 0, hi = slots.length - 1;
      while (lo < hi) {
        const mid = Math.floor((lo + hi) / 2);
        const bottom = slots[mid].offsetTop + slots[mid].offsetHeight;
        if ((bottom + slots[mid + 1].offsetTop) / 2 < y) lo = mid + 1;
        else hi = mid;
      }
      return lo;
    }
    function point(x, y) {
      const index = at(stage.scrollTop + y), slot = slots[index];
      return {index, x: (stage.scrollLeft + x - slot.offsetLeft) / slot.offsetWidth,
                     y: (stage.scrollTop + y - slot.offsetTop) / slot.offsetHeight};
    }
    function position(anchor, x = stage.clientWidth / 2, y = stage.clientHeight / 2) {
      const slot = slots[anchor.index];
      stage.scrollLeft = slot.offsetLeft + anchor.x * slot.offsetWidth - x;
      stage.scrollTop = slot.offsetTop + anchor.y * slot.offsetHeight - y;
    }
    function update() {
      if (!stage.isConnected) return;
      const centre = point(stage.clientWidth / 2, stage.clientHeight / 2);
      // The centre can land in a page header or a note. Keep that page when the next step has narrower gaps.
      centre.y = Math.max(0, Math.min(1, centre.y));
      // After the whole page fits in a narrow window, restoring its centre on a
      // wider display would scroll the first lines away without any user scroll.
      remembered[project.id] = {...centre, zoom, mode, atTop: mode === "width" && stage.scrollTop === 0};
      change?.(centre, Math.max(0, at(stage.scrollTop) - 1),
               Math.min(slots.length - 1, at(stage.scrollTop + stage.clientHeight) + 1));
    }
    function size(i) {
      const {width, height} = views[i].raster;
      const base = baseWidth();
      if (mode === "width") zoom = 1;
      if (mode === "fit") zoom = Math.min(1, (stage.clientHeight - 24) * width / height / base);
      if (mode === "actual") zoom = width / base;
      layout(base * zoom, mode === "actual" ? "1 : 1" : `${Math.round(zoom * 100)} %`, mode === "actual");
    }
    function zoomAt(factor, x = stage.clientWidth / 2, y = stage.clientHeight / 2, how = null) {
      const anchor = point(x, y);
      if (mode === "actual") zoom = views[anchor.index].raster.width / baseWidth();
      mode = how;
      zoom = Math.min(8, Math.max(0.3, zoom * factor));
      size(anchor.index);
      if (mode === "fit") position({index: anchor.index, x: .5, y: .5});
      else position(anchor, x, y);
      update();
    }
    function action(act) {
      if (act === "in") zoomAt(STEP);
      else if (act === "out") zoomAt(1 / STEP);
      else zoomAt(1, undefined, undefined, act);
    }
    function zoomKey(event) {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "0") action("width");
      else if (["+", "=", "-"].includes(event.key)) action(event.key === "-" ? "out" : "in");
      else return;
      event.preventDefault();
    }
    function restore() {
      const anchor = remembered[project.id];
      size(Math.min(anchor?.index ?? 0, slots.length - 1));
      if (anchor && slots[anchor.index]) {
        position(anchor);
        if (anchor.atTop) stage.scrollTop = 0;
      }
      update();
    }
    restore();
    const resize = new ResizeObserver(() => {
      if (!stage.isConnected) { resize.disconnect(); return; }
      restore();
    });
    resize.observe(stage);
    stage.onscroll = update;
    const controller = new AbortController();
    wheelZoom(stage, (factor, x, y) => {
      const rect = stage.getBoundingClientRect();
      zoomAt(factor, x - rect.left, y - rect.top);
    }, controller.signal);
    return {zoom: action, zoomKey, position, update, page: () => at(stage.scrollTop + stage.clientHeight / 2),
            dispose() { resize.disconnect(); controller.abort(); stage.onscroll = null; }};
  }

  // Both the preview and manual review can have a single-line legend on small displays.
  function setLegend(root, items) {
    const {esc} = window.ocrmaker;
    let strip = root.querySelector(".legend-strip");
    if (!strip) {
      const arrow = (label, points) => `<button hidden type="button" aria-label="${label}">
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
          <path d="${points}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
        </svg></button>`;
      root.innerHTML = arrow("Předchozí položky legendy", "M10 3L5 8L10 13") +
        '<span class="legend-strip" role="group" aria-label="Legenda"></span>' +
        arrow("Další položky legendy", "M6 3L11 8L6 13");
      strip = root.querySelector(".legend-strip");
      const [back, next] = root.querySelectorAll("button");
      const update = () => {
        const overflow = strip.scrollWidth > root.clientWidth + 1;
        root.classList.toggle("scrollable", overflow);
        const start = strip.scrollLeft <= 1;
        const end = strip.scrollLeft + strip.clientWidth >= strip.scrollWidth - 1;
        if (overflow && ((start && back.matches(":focus")) || (end && next.matches(":focus")))) {
          strip.focus({preventScroll: true});
        }
        back.hidden = !overflow || start;
        next.hidden = !overflow || end;
        strip.tabIndex = overflow ? 0 : -1;
      };
      const resize = new ResizeObserver(() => {
        if (!root.isConnected) resize.disconnect();
        else update();
      });
      resize.observe(root);
      strip.onscroll = update;
      for (const button of [back, next]) {
        button.onclick = () => strip.scrollBy((button === back ? -1 : 1) * strip.clientWidth * .85, 0);
      }
    }
    strip.innerHTML = items.map(item =>
      `<span class="legend-item"><i class="${esc(item.cls)}"></i>${esc(item.label)}</span>`).join("");
    strip.scrollLeft = 0;
    strip.onscroll();
  }

  async function pageViewer(container, project, step, options = {}) {
    const {api, apiUrl, esc} = window.ocrmaker;
    const pages = (await api(`/projects/${project.id}/pages`)).pages;
    if (!container.isConnected) return;
    if (!pages.length) {
      container.innerHTML = `<p class="placeholder">Stránky zatím nejsou načtené. Nejprve dokončete Import.</p>`;
      return;
    }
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
      ${options.legend?.length ? '<div class="viewer-legend"></div>' : ""}
      <div class="viewer-info"></div>
      <div class="viewer-window">
        <div class="viewer-stage" tabindex="0" role="region" aria-label="Náhled dokumentu. Kolečkem posunete stránky, Ctrl a kolečkem změníte měřítko.">
          <div class="viewer-pages"></div>
        </div>
        <div class="viewer-tip" hidden></div>
      </div>
    </div>`;
    const $ = selector => container.querySelector(selector);
    if (options.legend?.length) setLegend($(".viewer-legend"), options.legend);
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
    let index = -1;
    const mounted = new Map();
    const widest = pages.reduce((w, p) => Math.max(w, p.raster.width), 0);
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
    function update(centre, first, last) {
      tip.hidden = true;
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
    function layout(width, label, actual) {
      stack.classList.toggle("actual", actual);
      stack.style.width = `${(actual ? widest : width) + 24}px`;
      $(".viewer-zoom").textContent = label;
    }
    function show(i, bbox) {
      const {width, height, to_raster: [a,b,c,d,e,f]} = pages[i].raster;
      if (bbox) {
        const x = (bbox[0] + bbox[2]) / 2, y = (bbox[1] + bbox[3]) / 2;
        viewport.position({index: i, x: (a*x + c*y + e) / width, y: (b*x + d*y + f) / height});
      } else stage.scrollTop = slots[i].offsetTop - 12;
      viewport.update();
      return redraw();
    }
    const views = pages.map((page, i) => ({canvas: slots[i], raster: page.raster}));
    const viewport = pageViewport(stage, project, views, layout, {change: update});
    container.querySelectorAll("[data-act]").forEach(button => button.onclick = () => viewport.zoom(button.dataset.act));
    stage.onkeydown = viewport.zoomKey;

    // Keep the initiating page throughout a gesture, even if the pointer crosses the page gap.
    let drag;
    function rasterPoint(event, i) {
      const r = slots[i].getBoundingClientRect(), {width, height} = pages[i].raster;
      return [clamp((event.clientX - r.left) * width / r.width, width),
              clamp((event.clientY - r.top) * height / r.height, height)];
    }
    function mappedBox([a, b, c, d, e, f], width, height, x0, y0, x1, y1) {
      const corners = [[x0, y0], [x1, y0], [x0, y1], [x1, y1]].map(([x, y]) => [a*x + c*y + e, b*x + d*y + f]);
      const xs = corners.map(p => p[0]), ys = corners.map(p => p[1]);
      return [clamp(Math.min(...xs), width), clamp(Math.min(...ys), height),
              clamp(Math.max(...xs), width), clamp(Math.max(...ys), height)];
    }
    function sourceBox(page, ...points) {
      return mappedBox(page.raster.to_source, page.width, page.height, ...points).map(x => Math.round(x * 100) / 100);
    }
    // Both input methods work on the displayed raster, including rotated pages.
    function editRegion(index, bbox, apply) {
      const page = pages[index], {width, height, to_raster} = page.raster;
      const scale = [width, height, width, height].map(value => value / 1000);
      const initial = bbox && mappedBox(to_raster, width, height, ...bbox).map((value, i) => value / scale[i]);
      editArea({container, title: `Oblast poznámky na straně ${index + 1}`,
        image: apiUrl(`/projects/${project.id}/pages/${index}/image`), initial,
        apply: grid => apply(grid === initial ? bbox : sourceBox(page, ...grid.map((value, i) => value * scale[i])))});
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
    await mounted.get(index)?.loading;
    return {show, redraw, page: () => index, editRegion};
  }

  function wheelZoom(stage, zoomAt, signal) {
    stage.addEventListener("wheel", event => {
      if (!event.ctrlKey && !event.metaKey) return;
      event.preventDefault();
      zoomAt(Math.exp(-event.deltaY * (event.deltaMode === 1 ? 0.05 : 0.0016)), event.clientX, event.clientY);
    }, {passive: false, signal});
  }

  // The layout editor stores thousandths of the page. Display them as percentages in both editors.
  function editArea({container, title, image, areas = [], selected = -1, min = 1, initial, apply}) {
    const {esc} = window.ocrmaker;
    // The browser dispatches close asynchronously. A shortcut can reopen the editor first.
    container.querySelector(".area-dialog:not([open])")?.remove();
    const dialog = document.createElement("dialog");
    dialog.className = "area-dialog";
    dialog.setAttribute("aria-label", title);
    const fields = [["x", "Zleva"], ["y", "Shora"], ["width", "Šířka"], ["height", "Výška"]];
    dialog.innerHTML = `<form novalidate>
      <h2>${esc(title)}</h2>
      ${areas.length ? `<label>Oblast<select name="area" autofocus><option value="-1">Nová oblast</option>
        ${areas.map((area, i) => `<option value="${i}">${esc(area.label)}</option>`).join("")}</select></label>` : ""}
      <div class="area-preview"><img alt="Náhled oblasti na skenu">
        <svg viewBox="0 0 1000 1000" preserveAspectRatio="none" aria-hidden="true"></svg></div>
      <div class="area-fields">${fields.map(([name, label], i) => `<label>${label} (%)
        <input type="number" name="${name}" required min="${i < 2 ? 0 : min / 10}" max="100" step="0.1"
          ${!i && !areas.length ? "autofocus" : ""} aria-describedby="area-error"></label>`).join("")}</div>
      <div class="area-error" id="area-error" role="alert"></div>
      <div class="dialog-actions"><button type="button">Zrušit</button>
        <button type="submit" class="primary">Použít oblast</button></div></form>`;
    const form = dialog.querySelector("form"), chooser = form.elements.area;
    const inputs = Array.from(form.querySelectorAll("input"));
    const overlay = form.querySelector("svg"), error = form.querySelector(".area-error");
    const img = form.querySelector("img");
    img.onload = () => { img.parentElement.style.width = `min(100%, ${36 * img.naturalWidth / img.naturalHeight}vh)`; };
    img.src = image;
    let original, values;
    function update(confirm = false) {
      const [x, y, w, h] = inputs.map(el => Math.round(el.valueAsNumber * 10));
      let invalid = inputs.find(el => !el.validity.valid);
      let message = `Zadejte procenta od 0 do 100 s nejvýše jedním desetinným místem. Nejmenší rozměr je ${(min / 10).toLocaleString("cs-CZ")} %.`;
      if (!invalid && (x + w > 1000 || y + h > 1000)) {
        const horizontal = x + w > 1000, remaining = 1000 - (horizontal ? x : y);
        const percent = n => (n / 10).toLocaleString("cs-CZ");
        invalid = inputs[(horizontal ? 0 : 1) + (remaining < min ? 0 : 2)];
        message = "Oblast přesahuje stránku. " + (remaining < min
          ? `Posuňte začátek ${horizontal ? "zleva" : "shora"} na nejvýše ${percent(1000 - min)} %.`
          : `${horizontal ? "Šířka" : "Výška"} může být nejvýše ${percent(remaining)} %.`);
      }
      inputs.forEach(input => input.setAttribute("aria-invalid", String(input === invalid)));
      error.textContent = invalid ? message : "";
      overlay.replaceChildren();
      if (invalid) {
        if (confirm) invalid.focus();
        return;
      }
      // Avoid quantising coordinates on unedited axes or expanding an unchanged deskewed note.
      const sameX = x === values[0] && w === values[2], sameY = y === values[1] && h === values[3];
      const bounds = sameX && sameY ? original : [sameX ? original[0] : x, sameY ? original[1] : y,
                                                  sameX ? original[2] : x + w, sameY ? original[3] : y + h];
      box(bounds, {class: "viewer-sketch", "vector-effect": "non-scaling-stroke"}, overlay);
      if (confirm) {
        dialog.close();
        dialog.remove();
        apply(bounds, selected);
      }
    }
    function choose(index) {
      selected = index;
      original = areas[index]?.bbox || initial || [250, 250, 750, 500];
      const [x, y, right, bottom] = original.map(Math.round);
      // A tiny mouse-drawn note may round to zero thousandths at a high zoom.
      values = [Math.min(x, 1000 - min), Math.min(y, 1000 - min), Math.max(min, right - x), Math.max(min, bottom - y)];
      inputs.forEach((input, i) => { input.value = values[i] / 10; });
      update();
    }
    if (chooser) {
      chooser.value = selected;
      chooser.onchange = () => choose(Number(chooser.value));
    }
    inputs.forEach(input => { input.oninput = () => update(); });
    form.onsubmit = event => { event.preventDefault(); update(true); };
    form.querySelector('[type="button"]').onclick = () => dialog.close();
    dialog.onclose = () => dialog.remove();
    choose(selected);
    container.append(dialog);
    dialog.showModal();
  }

  window.ocrmaker = Object.assign(window.ocrmaker || {}, {
    pageViewer, pageViewport, wheelZoom, svg, box, scanEdges, scanEdgeMarkup, editArea, setLegend, toRaster, orderClass, labelPlacer, blockBadges,
    orderBadge, count,
  });
})();

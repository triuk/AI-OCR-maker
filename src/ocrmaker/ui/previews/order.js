"use strict";
// Reading order step preview: the articles numbered in reading order, each in its own colour, with arrows
// leading from block to block in the order the text is read.
(function () {
  const {pageViewer, svg, box, scanEdges, toRaster, orderClass, labelPlacer, orderBadge, count} = window.ocrmaker;
  const GROUPS = {article: "článek", header: "záhlaví", footer: "zápatí", ad: "inzerát"};
  const centre = (page, bbox) => toRaster(page, (bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2);

  function describe(overlay, page) {
    if (!overlay) return `Strana ${page.index + 1}: bez pořadí čtení`;
    const articles = overlay.articles.filter(item => item.kind === "article").length;
    const source = {regions: "pořadí z rozvržení", empty: "bez textu"}[overlay.source] || overlay.source;
    const continued = overlay.articles.filter(item => item.continues).map(item => `${item.number} navazuje na ${item.continues}`);
    return `Strana ${page.index + 1}: ${count(articles, "článek", "články", "článků")}, ${source}` + (continued.length ? ` · ${continued.join(", ")}` : "")
      + (overlay.reason ? ` · nepropojeno: ${overlay.reason}` : "");
  }

  function draw(layer, overlay, page) {
    const root = layer.parentNode;
    const bboxes = overlay.articles.flatMap(item => item.blocks.map(block => block.bbox));
    const place = labelPlacer(page, bboxes);
    scanEdges(layer, bboxes);
    let defs = root.querySelector("defs");
    if (!defs) {
      defs = svg("defs", {}, root);
      const marker = svg("marker", {id: `order-arrow-${page.index}`, viewBox: "-1 -1 12 12", refX: 9, refY: 5, markerWidth: 8.4,
                                    markerHeight: 8.4, orient: "auto-start-reverse", markerUnits: "strokeWidth"}, defs);
      svg("path", {d: "M0,0 L10,5 L0,10 z", class: "order-arrow-head"}, marker);
    }
    for (const item of overlay.articles) {
      const cls = orderClass(item);
      const label = `${GROUPS[item.kind] || item.kind} ${item.number}`;
      const tip = `${label} (${item.id})\nBloky v pořadí: ${item.blocks.map(block => block.number).join(" → ")}`
        + (item.continues ? `\nNavazuje na ${item.continues} z předchozí strany` : "");
      for (const block of item.blocks) {
        const detail = block.rows ? `\nTabulka (${block.rows} × ${block.columns}), čtení po řádcích` : "";
        box(block.bbox, {class: `order-block ${cls}`, "data-tip": tip + detail}, layer);
      }
      // Arrows from each block's centre to the next one's, in raster pixels so they stay upright and sharp.
      for (let i = 1; i < item.blocks.length; i++) {
        const [x1, y1] = centre(page, item.blocks[i - 1].bbox), [x2, y2] = centre(page, item.blocks[i].bbox);
        const points = {x1, y1, x2, y2};
        svg("line", {...points, class: "order-arrow-edge", "aria-hidden": "true"}, root);
        svg("line", {...points, class: `order-arrow ${cls}`, "marker-end": `url(#order-arrow-${page.index})`}, root);
      }
      const text = item.continues ? `${item.number} ↩` : String(item.number);
      orderBadge(root, page, place, item.blocks[0].bbox, text, {class: `order-badge ${cls}`, "data-tip": tip});
    }
  }

  window.stepPreviews.order = (container, project, step) => pageViewer(container, project, step, {
    draw, describe,
    legend: [{label: "článek (číslo = pořadí čtení, šipky mezi bloky)", cls: "order-1"},
             {label: "záhlaví", cls: "order-header"}, {label: "zápatí", cls: "order-footer"},
             {label: "inzerát", cls: "order-ad"}],
  });
})();

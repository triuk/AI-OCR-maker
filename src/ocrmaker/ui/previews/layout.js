"use strict";
// Layout step preview: every block outlined and coloured by its kind, with its number; hovering shows the
// block's kind, size and first words.
(function () {
  const {pageViewer, box, scanEdges, blockBadges, count} = window.ocrmaker;
  // [kind, Czech legend label]; the CSS class is `layout-<kind>`.
  const KINDS = [["body", "text"], ["heading", "nadpis"], ["caption", "popisek"], ["header", "záhlaví"],
                 ["footer", "zápatí"], ["table", "tabulka"], ["ad", "inzerát"]];
  const LABELS = Object.fromEntries(KINDS);

  function describe(overlay, page) {
    if (!overlay) return `Strana ${page.index + 1}: bez rozvržení`;
    if (!overlay.blocks.length) return `Strana ${page.index + 1}: žádný blok`;
    const counts = {};
    for (const block of overlay.blocks) counts[block.kind] = (counts[block.kind] || 0) + 1;
    const parts = KINDS.filter(([kind]) => counts[kind]).map(([kind, label]) => `${label} ${counts[kind]}`);
    return `Strana ${page.index + 1}: ${count(overlay.blocks.length, "blok", "bloky", "bloků")}, `
      + `${count(overlay.columns.length, "sloupec", "sloupce", "sloupců")} · ${parts.join(", ")}`;
  }

  function draw(layer, overlay, page) {
    const badges = [], blocks = overlay.blocks.map(block => block.bbox);
    scanEdges(layer, overlay.columns, {keep: blocks});
    for (const column of overlay.columns) box(column, {class: "layout-column"}, layer);
    scanEdges(layer, blocks);
    for (const block of overlay.blocks) {
      const kind = block.layout_kind ? `${LABELS[block.kind]} (podle pořadí čtení; rozvržení: ${LABELS[block.layout_kind] || block.layout_kind})` : LABELS[block.kind] || block.kind;
      const tip = `Blok ${block.number}: ${kind}\n${count(block.lines, "řádek", "řádky", "řádků")}, ${count(block.words, "slovo", "slova", "slov")}\n„${block.text}…“\n${block.id}`;
      box(block.bbox, {class: `layout-block layout-${block.kind}`, "data-tip": tip}, layer);
      badges.push({bbox: block.bbox, text: block.number, cls: `layout-${block.kind}`, tip});
    }
    blockBadges(layer.parentNode, page, badges);
  }

  window.stepPreviews.layout = (container, project, step) => pageViewer(container, project, step, {
    draw, describe,
    // Ads come from Reading order: they show once it has run.
    legend: KINDS.map(([kind, label]) => ({label, cls: `layout-${kind}`}))
      .concat([{label: "sloupec", cls: "layout-column"}]),
  });
})();

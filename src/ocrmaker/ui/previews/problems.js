"use strict";
// Problem detection step preview: unreadable words and doubtful readings in two colours; hovering shows the
// reading, its confidence (Local OCR only) and why the word was flagged.
(function () {
  const {pageViewer, box, scanEdges, count} = window.ocrmaker;
  const KINDS = {
    unreadable: {cls: "problem-unreadable", label: "nečitelné slovo"},
    doubtful: {cls: "problem-doubtful", label: "pochybné čtení"},
  };
  const SIGNALS = {
    empty: "inkoust bez rozpoznaného textu",
    partial_text: "přečtena jen část slova",
    adjoins_empty: "navazuje na nerozpoznaný inkoust",
    low_confidence: "nízká důvěra",
    damaged_edge: "u poškozeného okraje stránky bez plné důvěry",
    not_in_dictionary: "není ve slovníku",
    digits_in_word: "číslice uvnitř slova",
    implausible_diacritics: "nepravděpodobná diakritika",
    mixed_case: "smíšená velká a malá písmena",
    odd_symbols: "neobvyklé znaky",
    joins_next_line: "pokračuje na dalším řádku bez spojovníku",
    context: "nedává smysl ve větě",
    inferred: "AI neviděla jasně",
  };
  const percent = value => `${Math.round(value)} %`;

  function describe(overlay, page) {
    if (!overlay) return `Strana ${page.index + 1}: bez výsledku detekce`;
    const {unreadable, doubtful} = overlay.counts;
    if (!unreadable && !doubtful) return `Strana ${page.index + 1}: žádné problémové místo`;
    return `Strana ${page.index + 1}: ${count(unreadable, "nečitelné slovo", "nečitelná slova", "nečitelných slov")}, `
      + count(doubtful, "pochybné čtení", "pochybná čtení", "pochybných čtení");
  }

  function draw(layer, overlay) {
    scanEdges(layer, overlay.spots.map(spot => spot.bbox));
    for (const spot of overlay.spots) {
      const kind = KINDS[spot.kind];
      const reading = spot.text ? `„${spot.text}“` : "(bez textu)";
      const why = spot.signals.map(signal => SIGNALS[signal] || signal).join(", ") + (spot.note ? ` (${spot.note})` : "");
      box(spot.bbox, {class: `problem-spot ${kind.cls}`,
                      "data-tip": `${kind.label}: ${reading}\n${spot.confidence == null ? "" : `Důvěra: ${percent(spot.confidence)}\n`}${why}\n${spot.id}`}, layer);
    }
  }

  window.stepPreviews.problems = (container, project, step) => pageViewer(container, project, step, {
    draw, describe, legend: Object.values(KINDS),
  });
})();

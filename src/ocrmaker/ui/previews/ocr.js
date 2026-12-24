"use strict";
// Step "Čtení textu" preview. Local OCR: every word box coloured by Tesseract's confidence; hovering shows text and
// confidence. AI reading: every region outlined with how it was read (model, time, tokens, attempts and why earlier
// answers were refused, whether the reading was taken over from an earlier run), every word box placed on the ink,
// inferred words and estimated boxes marked apart; hovering an estimated box shows why ink placement could not place
// it (ocrmaker/inkplacement.py).
(function () {
  const {pageViewer, box, scanEdges, count} = window.ocrmaker;
  // Confidence bands, best first: [lowest confidence, CSS class, Czech legend label].
  const BANDS = [[90, "ocr-high", "důvěra 90–100 %"], [75, "ocr-good", "75–90 %"], [50, "ocr-low", "50–75 %"],
                 [0, "ocr-poor", "pod 50 %"]];
  const band = confidence => BANDS.find(([lowest]) => confidence >= lowest)[1];
  // An empty word box is ink Tesseract left unread (ocrmaker/inkgaps.py); it has no text and no confidence.
  const EMPTY = ["ocr-empty", "prázdný rámeček slova"];
  // AI reading: a word read clearly, a word the AI did not see clearly, a word whose box is estimated, a region.
  const AI = {read: ["ocr-ai", "slovo přečtené AI"], inferred: ["ocr-inferred", "AI neviděla jasně"],
              estimated: ["ocr-estimated", "odhadnutý rámeček"], region: ["ocr-region", "oblast"]};
  const percent = value => `${Math.round(value)} %`;
  const tokens = value => (value == null ? "neznámo tokenů" : `${value.toLocaleString("cs-CZ")} tokenů`);
  // Why the AI's answer for a region was refused (ocrmaker/steps/ocr_step.py), in Czech.
  const refused = (refusal, local) => (refusal.reason === "incomplete"
    ? `jen ${refusal.words} z ${local} slov, která lokální OCR přečetlo s jistotou`
    : {malformed: "odpověď v chybném tvaru", not_json: "odpověď, která není platný JSON"}[refusal.reason] || refusal.reason);
  // Why a word box is estimated (ocrmaker/inkplacement.py: a reason, with the line's background in parentheses).
  const ESTIMATED = {"no ink along the line": "u řádku není inkoust", "less ink than words": "méně inkoustu než slov",
                     "line on a screen": "řádek na podkladu", "light text on dark": "světlé písmo na tmavém"};
  const estimatedWhy = reason => reason.replace(/[a-z][a-z ]*[a-z]/g, phrase => ESTIMATED[phrase] || phrase);
  const readBy = region => (region.method === "ai_reading" && region.model
    ? `AI čtení (${region.provider} ${region.model}, ${region.effort})` : region.method === "ai_reading" ? "AI čtení"
      : "lokální OCR");

  function describeAi(overlay, page) {
    const regions = overlay.regions || [];
    const estimated = regions.reduce((sum, region) => sum + (region.estimated || 0), 0);
    // What this run's requests cost; a region taken over from an earlier reading cost nothing now.
    const asked = regions.filter(region => region.attempts && !region.reused);
    const seconds = asked.reduce((sum, region) => sum + (region.seconds || 0), 0);
    const known = asked.map(region => region.tokens);
    const total = known.includes(null) ? null : known.reduce((sum, value) => sum + value, 0);
    const reused = regions.filter(region => region.reused).length;
    return `Strana ${page.index + 1}: ${count(overlay.words.length, "slovo", "slova", "slov")} přečetla AI `
      + `${regions.length >= 2 && regions.length <= 4 ? "ve" : "v"} ${count(regions.length, "oblasti", "oblastech", "oblastech")}; požadavky tohoto běhu ${Math.round(seconds)} s `
      + `(součet), ${tokens(total)}`
      + (estimated ? `, ${count(estimated, "odhadnutý rámeček", "odhadnuté rámečky", "odhadnutých rámečků")}` : "")
      + (reused ? `; převzato z dřívějšího čtení: ${count(reused, "oblast", "oblasti", "oblastí")}` : "");
  }

  function describe(overlay, page) {
    if (!overlay) return `Strana ${page.index + 1}: bez výsledku rozpoznávání`;
    if (overlay.method === "ai_reading") return describeAi(overlay, page);
    const words = overlay.words.filter(word => word.text);
    const empty = overlay.words.length - words.length;
    if (!words.length) return `Strana ${page.index + 1}: žádné rozpoznané slovo` + (empty ? `, ${count(empty, "prázdný rámeček", "prázdné rámečky", "prázdných rámečků")}` : "");
    const mean = words.reduce((sum, word) => sum + word.confidence, 0) / words.length;
    const weak = words.filter(word => word.confidence < 75).length;
    return `Strana ${page.index + 1}: ${count(words.length, "slovo", "slova", "slov")}, ${count(overlay.lines.length, "řádek", "řádky", "řádků")}, průměrná důvěra ${percent(mean)}`
      + (weak ? `, ${count(weak, "slovo", "slova", "slov")} pod 75 %` : "") + (empty ? `, ${count(empty, "prázdný rámeček", "prázdné rámečky", "prázdných rámečků")}` : "");
  }

  function drawAi(layer, overlay) {
    const words = overlay.words.map(word => word.bbox);
    scanEdges(layer, (overlay.regions || []).map(region => region.bbox), {keep: words});
    for (const region of overlay.regions || []) {
      box(region.bbox, {class: `ocr-word ${AI.region[0]}`,
                        "data-tip": `Oblast ${region.id}: ${readBy(region)}\n${count(region.words, "slovo", "slova", "slov")}`
                          + `, ${count(region.estimated, "odhadnutý rámeček", "odhadnuté rámečky", "odhadnutých rámečků")}\n${region.seconds} s, ${tokens(region.tokens)}`
                          + (region.attempts > 1 ? `\n${count(region.attempts, "pokus", "pokusy", "pokusů")}, odmítnuto: ${(region.rejected || []).map(refusal => refused(refusal, region.local_words)).join("; ")}`
                             : "")
                          + (region.reused ? "\npřevzato z dřívějšího čtení (beze změny výřezu)" : "")}, layer);
    }
    scanEdges(layer, words);
    for (const word of overlay.words) {
      const kind = word.estimated ? AI.estimated : word.inferred ? AI.inferred : AI.read;
      const notes = [word.inferred ? AI.inferred[1] : "", word.estimated ? `Odhadnutý rámeček: ${estimatedWhy(word.estimated)}` : ""];
      box(word.bbox, {class: `ocr-word ${kind[0]}`,
                      "data-tip": [`„${word.text}“`, ...notes.filter(Boolean), word.id].join("\n")}, layer);
    }
  }

  function draw(layer, overlay) {
    if (overlay.method === "ai_reading") return drawAi(layer, overlay);
    scanEdges(layer, overlay.words.map(word => word.bbox));
    for (const word of overlay.words) {
      if (!word.text) {
        box(word.bbox, {class: `ocr-word ${EMPTY[0]}`, "data-tip": `Inkoust bez rozpoznaného textu\n${word.id}`}, layer);
        continue;
      }
      box(word.bbox, {class: `ocr-word ${band(word.confidence)}`,
                      "data-tip": `„${word.text}“\nDůvěra: ${percent(word.confidence)}\n${word.id}`}, layer);
    }
  }

  // The legend follows the project's switch (a page drawn by the other method keeps its own colours).
  window.stepPreviews.ocr = (container, project, step) => pageViewer(container, project, step, {
    draw, describe, legend: project.settings.ai_reading === true
      ? Object.values(AI).map(([cls, label]) => ({label, cls}))
      : [...BANDS.map(([, cls, label]) => ({label, cls})), {label: EMPTY[1], cls: EMPTY[0]}],
  });
})();

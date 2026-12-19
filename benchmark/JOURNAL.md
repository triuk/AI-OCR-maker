# Optimisation journal

Rounds of `/optimize` (`.claude/skills/optimize/SKILL.md`), newest first. Numbers are trial table columns
(`benchmark/README.md`): correct % / silent / geometry / order (runs-words) / review / unnecessary. The full
text of the rounds before 2026-11-13 is in git history (`git log -p benchmark/JOURNAL.md`).

## Baselines

The latest kept trial of each configuration; every round compares against these. All scored with corrections
digest 9217c522 (16 reference corrections).

| Configuration | Trial | correct % | silent | geometry | order | review | unnecessary |
|---|---|---|---|---|---|---|---|
| claude haiku high | 20261111T191400196517Z | 94.82 | 61 | 248 | 15/87w | 315 | 19 |
| codex gpt-6-luna xhigh (blocks) | 20261104T192635628267Z | 96.50 | 88 | 192 | 51/1188w | 169 | 2 |
| check: claude sonnet medium (blocks) | 20261102T204138707446Z | 95.79 | 74 | 219 | 72/541w | 310 | 35 |
| check: codex gpt-6.1-terra medium (blocks) | 20261102T204138881928Z | 97.52 | 67 | 177 | 64/930w | 136 | 1 |

"(blocks)": measured with the layout method of ADR 0005, removed on 2026-11-13 (tag `layout-blocks-last`); these
configurations have no layout-regions trial yet, so their first one becomes their baseline. The last haiku blocks
trial was 20261106T065848552834Z 95.12 / 59 / 221 / 12-681w / 292 / 17. AI time: haiku ~1800 s, 1.2 M tokens;
luna xhigh ~4750 s, 2.2 M tokens.

Noise: with identical problem spots, untouched pages swing by up to ~25 silent in luna and ~6 in haiku (same code
gave luna 105 and 134); haiku's review and unnecessary swing by ~40 / ~13. One baseline trial is no fixed point:
judge a change on the spots it touches (findings whose ids carry the new signal or lie in the changed spots
files) and, when the total moves against them, rerun main as well as the change. Trials may run in parallel.

## Open ideas

Silent errors by cause, last diagnosis 2026-11-02 (edge-remnants baselines, findings haiku 41 / luna 86, blocks
method): confident misreadings at a faded or shadowed edge without a spot 12 / 12; AI guesses at a damaged edge
2 / 24; confident misreadings away from an edge 8 / 7; reconstruction adopts the read-through note's form 0 / 8;
AI corrects the print's typos 1 / 3; AI confirms a wrong reading away from an edge 0 / 8; bullets, initials and
noise 5 / 10; degenerate split boxes 6 / 4; p4 cut line ends 2 / 4. Layout regions (2026-11-11) changed order and
geometry, not these text causes; their own losses are listed in that round's Next.

22. The user's idea (2026-12-06): with the structure pass (#51) merged and word boxes deletable in manual review
    (a picture read as letters), the user runs about four newsletters through
    the program from start to finish, correcting by hand whatever is wrong; then diff the exported results against
    the uncorrected ones (manual corrections, layout edits, reviewed spots) and pick the next optimisations from what
    the user actually had to change. Needs: a way to list a project's manual changes (corrections.json, layout
    review, review service decisions). Step: all.
23. Structure pass leftovers (round structure-pass, doc1 26 / 4 / 1): the decorative "■ INFORMACE ■" band read as
    a heading twice, bold lead-ins before a list ("Program oslav:") as headings (doc2 2 more), SRDEČNĚ
    BLAHOPŘEJEME missed by every model. Ideas: a lead-in ending with ":" over a list is body; tell the prompt a
    repeated decorative band is no heading. Step: order (structure prompt).
21. Tables without rules (#23): on both documents the worst structure errors come from unruled tables (dates and
    names, a budget with dotted leaders, a programme): their rows become headings, captions or paragraphs. Idea:
    the structure pass (#51) also marks blocks that form one table; rows and cells from the words' geometry. The
    doc2 p2 programme: Layout orders a date between an entry and its second half, the structure answer's join
    over it is ignored (not right before), and the Markdown's own rule joins the date to that half.
    Step: layout / order.
20. AI reading on doc2 (round ai-reading-doc2-full): three lines with word boxes dealt one place off (a gap inside
    "přetr vává", two words in one ink piece in the binding shadow, and an AI text error "přehrávky" for the printed
    "předehrávky", not inferred, Local OCR right at 97), and KULTURNÍ STŘEDISKO on a grey screen measured x-height
    4.32 (boxes tight, size wrong). Ideas: deal words to ink pieces by width per letter, not by count; Local OCR as
    a witness where it is confident (round ai-reading-local). Step: ocr (inkplacement, aireading).
17. `damaged_edge` spots whose OCR text is right become unnecessary review items when the AI will not confirm
    them (sonnet 26, luna 3-6: p6 day numbers "9." "12."; haiku 2: p3 bullets). Ideas: tell reconstruction a
    damaged_edge spot is a clear reading kept in doubt only by its position; or skip the flag for short numbers
    whose column neighbours read the same pattern. Step: reconstruct / problems.
15. Luna takes the read-through note's suggested form against clear print (names, typos, case endings). A
    prompt rule failed (round note-hypothesis). Ideas: send reconstruction only the reason, not the form; or a
    structural check as in idea 14. Step: readthrough / reconstruct.
14. Visual read-through with a checked candidate (user's idea; targets idea 3 and parts of 4 and 13): give the
    read-through each block's image too, return the likely form as a `candidate` field, and let reconstruction
    accept it only when its crop shows or does not contradict it (else unresolved, candidate pre-filled for
    review). Keeps Tesseract the word source (ADR 0005) and AI on problem spots (ADR 0001). Risks: tokens, false
    flags, the same model flagging and confirming. Also covers idea 0. Step: problems (readthrough) + reconstruct.
13. Small bullets "-" at p3's left edge missing or read as "»", decorative vertical initials on p2 (R-O-S-T)
    missing or "„+", noise beside p6's headings read as a letter. Step: ocr.
12. AI guesses at a damaged page edge (faded left edges p1/p5, binding shadow p2): luna drops faint short words
    or substitutes, cuts line-end heads short; the threshold cannot separate right from wrong (80-99 both).
    Crops showing the remnants did not help (round edge-crop-ink): the AI reads by the sentence. Idea: raise
    the contrast of crops in a dark gradient. Step: reconstruct (crops).
0. Letters cut off at p4's edge ("úrovn|", "květn|"): only the sentence decides; haiku proposes the right form
   at 60-75, luna confirms the OCR reading at 99. Idea: take letters the print does not show from the sentence,
   or a lower threshold when the crop's word touches the page edge. Step: reconstruct.
1. Rest of p4's cut line ends: pairs that are words on both sides ("místo"/"starosty") stay unflagged; luna
   writes a whole word into the head's single box. Idea: split a one-id reading of a line-end spot when the word
   ends with the continuation's reading and the head box is far too narrow. Step: reconstruct.
3. Confident wrong Tesseract readings (dictionary or numeric, confidence >= 70, no signal: čárka/Šárka, "135",
   dot vs comma, "17:5."). Step: ocr/problems; needs a new signal.
4. AI accepts a wrong reading at 80-93, errors flat across 80-95. Codex has far more AI/lookup silent errors
   than haiku (letter swaps, cut words, lost spaces). Step: reconstruct.
5. `reconstruction.measure_words` gives one half of a correctly split word a degenerate box (0.4-1.4 pt) when
   the search window reaches foreign ink. Step: reconstruct.
6. Underlined lines on p2 merge with the line below. Step: prepare (remove underlines) or ocr.
7. AI corrects the print's typos against ADR 0001 (`error: recognition` instead of `intended`).
8. Empty word boxes become illegible markers (~134 review findings: table rules, page edges, next to a word).
   Step: ocr (inkgaps) -> problems/reconstruct.
9. Tables read column by column (p6) and unruled tables inside a layout region: issue #23.
10. Scoring: a reference-free box check (does our box wrap the word's ink snugly?).
11. Approach change, needs the user's yes: AI transcribes whole regions or blocks from the image, mapped back to
    word boxes (the next experiment after 2026-11-13).

Notes on the scoring: which article comes first on a page is partly a judgement call, so judge large order runs
on the order preview before chasing them. Where the scan cuts letters off, the reference guessed; our illegible
markers there are honest (`flagged`). The print's own typos ("záležitosmi", "Sololovny") stay as printed
(ADR 0001). Codex writes a hyphen-broken word whole into the second half's box and invents text at cut edges.

## Rounds

<!-- Format of a round: one short line per field; the details belong in the commit or PR. Once a later
round supersedes it, shorten a round to its hypothesis, headline numbers and lesson.
### YYYY-MM-DD <topic> (branch, kept | not kept)
Hypothesis: cause, step, expected effect.
Trials: before -> after per configuration, with trial ids.
Decision: why kept or not (what to avoid retrying); reference corrections added.
Next: what the numbers suggest.
-->

### 2026-12-19 unruled table geometry (main, ADR 0009, kept)
Hypothesis: a price beside a wrapped event, an isolated vertical bar and three parallel prose columns
expose gaps in the geometry checks after the structure pass.
Tests: `.venv/bin/python -m pytest -q -n 0 tests/test_tables.py`, comparing `tables.py` from `86123e7`
with this change on the same fixtures. Of eight tables, one missed → zero and one split into extra
cells → zero. Six → eight had every cell and word in order. Of eight cases that should retain their
original order, one false table → zero. Count the two budget inputs separately, as well as separate
articles and separate regions. Exclude the Markdown-only escape check.
Decision: allow lines continuing the second column only when every other column is empty. Keep bars
with the left cell and require a compact column at every table width.
Next: these are synthetic boxes and two generated scans with scripted AI answers. Measure live table
proposals separately on annotated newsletters before extrapolating these counts.

### 2026-12-06 structure-pass (feat/structure-pass -> main d3b12a6, issue #51, kept)
Hypothesis: the prototype's AI structure pass, built into step `order` with the fixed model the user chose
(codex gpt-6.1-terra medium; ADR 0008), fixes the AI-read article Markdown's headings and captions as measured.
Trials: no benchmark trial (text layer unchanged by construction and test; Local OCR trials never run the pass).
Experiment `structure-pass` (`replay.py`, `NOTES.md`, `compare-doc2.html`): stored prototype answers reproduce
doc1 26 / 5 / 1 and its text exactly; live (12 requests, ~95 k tokens per document, 14-34 s per page): doc1 25 / 2 / 2
-> 26 / 4 / 1; doc2 false 11 -> 0, missing 1 -> 0, captions 25 -> 0, 2 more bold lead-ins than the prototype.
Decision: tests pass (406); doc2 meets the prototype, doc1 misses the issue's "<= 2 false" (4, the prototype terra
had 5); the user judged the live doc2 result good and it was merged.
Next: idea 22 (the user's four newsletters end to end); idea 23 for the leftovers.

### 2026-12-05 ai-reading-doc2-full (feature/ai-reading -> main; experiment, nothing in the program changed)
Hypothesis: AI reading holds over the whole second document (zpravodaj 1998-11, no reference, by eye): boxes (#48
limits) and the article Markdown (#49 rule); then #50.
Trials: no benchmark trial. Whole Workflow with ai_reading, settings as trial 96f291 (project 6f2cf651…, experiment
`ai-reading-doc2-full`, `run.py`): reading terra high 45 requests (no retry), 665 k tokens, 828 s; 6,714 words
(Local OCR 6,754), 263 inferred, 0 estimated; with haiku layout, order, reconstruct, lookup 70 requests, 1.09 M.
Boxes: masthead, dark bands, grey screens and binding shadow good, drawings and emblems unboxed; 3 lines dealt one
place off (idea 20). Markdown: 11 false and 1 missing headings, 25 article blocks as captions (p6: tables in a
larger type set the body; not digit lines, without them 6.48 against 4.68-5.04).
Variants (`variants.py`, `structure.py`, side-by-side `compare*.html`): B, the local #50 rule (body from running-text
lines on table-dominated pages, a label block no heading): doc1 25/2/2 -> 26/2/1, doc2 captions 25 -> 8, +2 false.
C, an AI pass per page (kinds and paragraph joins; haiku high / terra medium / luna xhigh, 84-114 k tokens per
document): doc2 false 11 -> 1 / 0 / 2, missing 1 -> 0, captions 25 -> 4 / 0 / 0; doc1 26 true each, false 2 / 5 / 2.
Decision: the user chose C (#51) and merged feature/ai-reading into main (AI reading as is; tests passed).
Next: #51 (round structure-pass).

### 2026-11-20 ai-reading-false-headings (feature/ai-reading, issue #49, kept)
Hypothesis: the AI-read article Markdown's false headings are lines whose ink core reaches cap height (capitals,
digits, ascenders, bold on a short line); size cannot tell them from true caps headings (1.31-1.43 against 1.32),
their structure can: they end a sentence with a full stop, continue body text in lower case, or run on into the
paragraph under them (hyphen, first line). Step: layout.
Trials: no new trial; the stored AI readings of 20261117T080235119006Z-96f291 replayed and rebuilt into article
Markdown (experiment `ai-reading-headings`, `md_replay.py`, `proto.py`, labels by eye `labels.json`). Article
headings (27 true): AI true 25 -> 25, false 13 -> 2, missing 2 -> 2; Local OCR (20261113T233247347943Z-5e57b4)
true 16 -> 16, false 25 -> 16, missing 11 -> 11. #48's boxes had changed no heading. Score unchanged by design
(kinds touch no box, text or text-layer order).
Decision: kept (72a55fd); the user accepted it and stopped there: what is left would fit this one document (a bold
signature, a bold caps closing line). A cap-height correction of the core made it worse (false 14). AI structure
pass (#49 option 2): ~25-30k tokens per document, deferred. Review page `headings-49.html`.
Next: page 6's body size from digit-heavy table rows (#50: running text becomes captions, 2 headings missed);
evidence from the AI reading run over the second document before changing it.

### 2026-11-20 ai-reading-headings-2 (feature/ai-reading, issue #48, kept)
Hypothesis: p1 "3." (outlined numeral) loses its upper half because `_line_band` takes the numeral's upper bowl
(dense rows split from the lower ones at a thin waist, just over MIN_CORE) for another line's core; counting only
runs mostly outside the line's own hint as other lines fixes it and nothing else.
Trials: no new trial; replay (experiment `ai-reading-headings`, result `waist`): 1 box changed (p1 "3.", top 111.6
-> 104.0 pt), geometry 54 -> 54, silent 74 -> 74, no fired background line changed. Second document (zpravodaj
1998-11, the six stored terra high regions of experiment `ai-reading-doc2`, no reference): d7dcc5b -> 2d4e4cf -> fix
changes 1 of 509 boxes, all in 2d4e4cf: p6-r12 "redakce:" now ends after "c"; the blurred "e:" in the shadow at the
dark band's end is not in F4LP's ink, the old box held it only by joining the band's edge (PIECE_REACH 0.8 and no
`_runs_on` both needed to bring it back).
Decision: kept; the user accepted "3." and judged "redakce:" a little worse but acceptable. Review page
`boxes-round2.html`.
Next: the six doc2 regions hold backgrounds, no display type beside a logo or drawing, so the round-1 limits are
shown harmless there, not shown to work; that needs an AI reading run over the whole second document (new terra high
requests). Faint letters at a dark band's shadowed end (F4LP threshold).

### 2026-11-20 ai-reading-headings (feature/ai-reading, issue #48, kept)
Hypothesis: word boxes on display type go wrong in ink placement, not in the AI's hints (which lie within 1-2 pt of
headings): foreign ink beyond the hint is joined (logo, emblem, drawing, next column), tall stems are erased as
frames, a line's band runs into the next line, and one AI line holds two type sizes. Four generic limits fix them.
Trials: no new trial; replay of the stored AI reading of trial 20261117T080235119006Z-96f291 (experiment
`ai-reading-headings`, `replay.py`): geometry 74 -> 54, silent 83 -> 74, 36 of 5,600 boxes changed, all better on
crops; one ● on p6's dark band changed (tighter); the user accepted pp. 1, 2, 3, 6 by eye.
Decision: kept (PIECE_REACH 0.4, `_runs_on`, RULE_DOWN 4, LEAK 0.4, SIZE_STEP 2.0); each separation measured on
this one document, SIZE_STEP on a single masthead. p5 "11) Účast 1. mužstva": the AI read "1." as "I." (user
checked the print; a silent text error, not a box one, newly visible once the tangled group came apart).
Next: p1 "3." and the second document: round ai-reading-headings-2; then #49 (headings from x_height, now per type
size).

### 2026-11-16 ai-reading-local (experiment, issue #33; nothing in the program changed; F4LP and the sonnet witness pass)
Hypothesis: (1) F4's one background level per line leaves p1-r12's first letters (dark left edge of the grey
screen) outside their boxes; a level measured along the line fixes it; (2) a text reading by another model (claude
sonnet medium) catches terra's silent errors at few needless marks. Throwaway `variants.py`, `checks2.py`,
`read2.py`, `page2.py`, page and notes in `<benchmark dir>/experiments/ai-reading-checks2/`. Stored answers of terra
high with boxes (first document three runs with the reference, second document one run by eye) and of sonnet medium
text (first document); six new sonnet medium text requests on the second document (one attempt each, all answered,
54 s, 22 k tokens).
Cause (measured first): the level varies (-0.24 to -0.28 of the paper-to-darkest contrast at the left edge; limit
JOIN_CONTRAST 0.08), but the letters are lost by F4's per-pixel polarity: a pixel whose local mean is darker than the
page's halfway grey (136) is inverted also on a dark-on-light line, so the screen's dark edge and the bold heading
are inverted away (first fifth of the first word in F4's mask: 0 of 486 to 726 dark pixels; heading 153 of 5998).
A local threshold alone does not reach them.
Fixed before measuring (issue #33; the polarity rule added with the user after the diagnosis on p1-r12): F4L =
threshold halfway between the local level (median of the strip pixels over inkgaps.PAPER_WINDOW 1.5 hint heights;
inverse line: of the line itself) and the line's darkest ink; F4P = no pixel inverted on a line that is not inverse
(inverse lines keep the per-pixel rule); F4LP = both, the candidate; G1 on all. S = ai_reading.witness_flags(terra
run r, sonnet run r): terra's word is marked for review where sonnet reads otherwise; the text is never replaced.
Nothing tuned on a number.
Boxes, first document (runs 1 / 2 / 3): F4LP + G1 equals F4 + G1 in every count (hard 23, control 0 / 0 / 1, p1-r12 0,
p6-r9 4, bad line boxes 0, right words lost by placing 1 / 0 / 0); G1 reverts no line; boxes differ only in p1-r12
and p6-r9, where the first letters now lie inside. F4L alone: p1-r12 1 / 1 / 1 (worse); F4P alone equals F4LP in
counts, but on p1-r12 its first boxes reach 5 to 6 px into the screen's dark edge before the first letter (one level
per line takes the edge for ink); elsewhere the two differ by 1 to 3 px. Second document: p1-r2's two shadow lines are no longer reverted by G1 (F4LP's boxes stay
in line and region, about A's); p6-r10 and p6-r12 keep tight boxes.
Witness, first document (hard; control's one error carries an own mark): silent errors caught beyond own marks
4 / 4 / 6 (left 2 / 1 / 0) against 5 / 5 / 6 for marks or Local OCR; needless added 1 / 2 / 2 (0.09 per 100 words)
against 117 / 114 / 115 (6.9). Criterion (a third of Local OCR's catches, at most one per 100 words): passes (14 of
16; 5 over 5613 words). Missed: "Církví" (sonnet reads the same), "přípra-" in run 1. Needless: "Oldich" for
"Oldřich" (three runs), "Církví" (run 3), a gap "po-". Second document: 9 marks over 509 words, 3 without an own
mark, exactly the two known silent errors ("nezdařila", "list-" + "kem.").
Cost of S: one text request per region beside terra's; sonnet medium text 56 k tokens per ten regions against 157 k
for terra with boxes (first document), 22 k against 78 k (second).
Verdict (user saw `checks2.html`, 2026-11-16): F4LP better than F4 on p1-r12, comparable elsewhere; F4P stretches
its boxes into the dark edge; F4LP kept. S kept as
the second witness.
Next: the experimental switch: a project reads its layout regions by AI (terra high with boxes), word boxes from the
ink (A + background → F4LP + G1), S's disagreements as review marks. First a new ADR on what Local OCR, problem
detection, read-through and reconstruction do under it (ADR 0005); then a thin slice to the export tried by hand on
a real document; then a benchmark run on a whole document with its cost.

### 2026-11-15 ai-reading-checks (experiment, issue #32; nothing in the program changed; guard G1 passes, narrow witness fails)
Hypothesis: (1) a check of F4's result keeps A where background misfires in the binding shadow without losing F4's
gain on screens and dark bands; (2) raw Local OCR as a narrow second witness (only confident dictionary words)
catches the AI's silent errors on clear print at a small share of the whole witness's needless flags. No AI
request: stored answers of terra high with boxes (first document three runs with the reference, second document
one run by eye). Throwaway `checks.py`, `page.py`, page and notes in `<benchmark dir>/experiments/ai-reading-checks/`.
Fixed before (issue #32), each from an existing rule: G1 = on a fired line F4 is kept only when no F4 box crosses the
midpoint towards the nearest horizontally overlapping AI line (none: half a line height) or lies more than
ACCENT_GAP (0.15) line heights outside the region, else the whole line keeps A; W = a disagreement is marked only
where Local OCR's side is one hunspell dictionary word (no digit or symbol; a line-end half joined with the next
line) with confidence >= edgeband.TRUSTED_CONFIDENCE (96); numbers, symbols and punctuation never. G1 was designed
from the description of the p1-r2 failure, the first document only measured; nothing tuned on a number.
G1: first document identical to F4 in every region and run (no line reverted; hard 23 / 23 / 23, control 0 / 0 / 1,
p6-r9 4, p1-r12 0, right words lost by placing 1 / 0 / 0). Second document: p1-r2's two false lines go back to A
(their F4 boxes outgrow both line and region), p6-r10 and p6-r12 keep F4. Passes; the second way (telling a
shadow's gradient from a screen) was not needed.
W (first document, three runs; hard): silent errors caught beyond the AI's own marks 1 / 1 / 0 (only "Církví" for
"Církvi") against 5 / 5 / 6 for marks or Local OCR; needless marks added 1 / 1 / 1 (0.06 per 100 words) against 117 /
114 / 115 (6.9). Control: no silent error; W adds nothing. Criterion (at least a third of the whole witness's catches,
at most one needless mark per 100 words): catches fail, needless pass. Second document: no mark; the two known
silent errors have confidence 92.8 ("nevydařila") and 91.0 ("líst-kem").
Disagreements by kind (hard, three runs; groups / AI wrong / of them unmarked): Local OCR a confident dictionary word
5 / 2 / 2, a dictionary word below 96: 95 / 13 / 2, numbers and symbols 199 / 24 / 1, punctuation only 27 / 2 / 0,
Local OCR no dictionary word 287 / 45 / 9, several words or one side empty 110 / 12 / 2. So only 4 of the 17 silent
errors lie where Local OCR reads a dictionary word; the rest are names and diacritic variants ("Štolička" /
"Gtolička", "Rychvaldě"), a half garbled at the faded edge ("připra-" + "Wnost"), a number (423 / 623) and a
missing word. Post hoc, not the criterion: no threshold catches more than 4; at 90 the second document marks both
known errors and three shadow fragments ("li" of "držiteli", "ní", "Bol"). Every needless W mark is a Local OCR
fragment of a longer word that happens to be a dictionary word.
Verdict (user saw `checks.html`, 2026-11-16): boxes visually acceptable; the left part of p1-r12 (grey screen,
darker towards the left edge) still not ideal. G1 kept with F4; W dropped: Local OCR is no useful text witness
for the AI's silent errors, narrow or whole.
Next: general fixes only, measured on stored answers: F4's threshold from the background measured along the line
instead of once per line (the screen's and the shadow's level vary along it: p1-r12's left part); a reading by
another model (stored sonnet medium text answers) as the witness for systematic errors. Then the experimental
switch and ADR 0005 revisited.

### 2026-11-15 ai-reading-doc2 (experiment; nothing in the program changed; F4 holds on dark bands, the signal misfires in the binding shadow)
Hypothesis: A + background → F4 of the round ink-boxes (terra high with boxes, word boxes from the ink along its
lines, lines on a screen or a dark band measured on a normalised raster) holds on a second document. No reference
transcription: judged by eye; throwaway `doc2.py` (imports the scripts of the round ink-boxes unchanged), page and
answers in `<benchmark dir>/experiments/ai-reading-doc2/`.
Document: zpravodaj-1998-11-c06 (PDFtest; strongest binding shadow of the six, several light-on-dark and screened
bands). Project 8550442c4b994f31af6d925e577220b3 by the program's Workflow (Import .. Local OCR; claude haiku high
layout, auto-approved). Regions (page: box in pt, Local OCR words): p1-r2 (1: 10.2 193.0 178.8 559.2, 209) shadow
at the left edge; p4-r3 (4: 361.0 47.2 615.4 175.6, 102) shadow at the right edge; p5-r6 (5: 7.4 693.4 88.7
811.8, 15) advertisement in the shadow; p6-r10 (6: 359.6 603.0 613.9 635.7, 3) black heading on a grey screen;
p6-r12 (6: 78.5 785.9 613.5 814.3, 32) white on a dark band (footer); control p1-r7 (1: 189.1 592.9 361.3 812.2,
152). One run, six requests, 429 s, 78 k tokens (p1-r7 unsent once for a network outage, nothing stored, sent again).
Seen (AI words / disagreements with raw Local OCR / lines where background fired): p1-r2 205 / 45 / 2, p4-r3 105 / 13
/ 0, p5-r6 14 / 4 / 0, p6-r10 2 / 1 / 1, p6-r12 30 / 8 / 2 (inverse), p1-r7 153 / 2 / 0. Background fired on every
line of the two bands (on p6-r10 with the AI's line; with Local OCR's band-high line it does not) and F4 gave tight
boxes there, where A smears them over the band. In the shadow A boxes every word into the dark (Local OCR garbles
the line starts of p1-r2 and drops the line ends of p4-r3). New failure: background fired falsely on two short
lines in the shadow of p1-r2 ("zajímat:", "stanice.") and F4 made their boxes worse (grown past the edge and into
the next line); on the first document such a false fire came only from a Local OCR line.
Text: most disagreements are Local OCR's errors in the shadow; two are silent AI errors on clearly printed words,
not marked inferred, both read right by Local OCR: p4-r3 "nezdařila" for "nevydařila", p1-r7 "list-" for "líst-"
(continues "kem").
Verdict (user saw `ink2.html`, 2026-11-15): broadly satisfactory; the silent errors on clear print are surprising.
Next: no new AI request needed for either: (1) guard F4 against the shadow's false fire (keep A where F4's boxes
outgrow the line or the region, or tell a shadow's smooth gradient from a screen), measured on the stored answers of
both documents; (2) Local OCR as second witness only where it is confident and a dictionary word, measured on the
first document's reference. Then the experimental switch and ADR 0005 revisited.

### 2026-11-14 ink-boxes (experiment, issue #31; nothing in the program changed; A + background → F4 passes)
Hypothesis: word boxes measured on the ink of the working raster along the lines of an AI reading beat the
export's word boxes on the regions of the round ai-reading, the page 2 binding regions first. Throwaway code
(`ink_boxes.py`), tables and page: `<benchmark dir>/experiments/ai-reading/`. No new AI request: the stored
answers of the round ai-reading (terra high and medium with boxes; terra high, terra medium and sonnet medium
text only; three runs each). Baseline and regions as there (trial 20261113T233247347943Z-5e57b4; hard 1659
words in 203 lines, control 208 in 36).
Method: a line's box is only a hint; the line's rows come from the ink's row profile around it, the ink pieces
along those rows are dealt to the read words (gaps first, the words' lengths second), a word box is the tight
box of its ink. A = hints from the AI's boxes; B = hints from Local OCR's lines; C = no hints, a text-only
reading on row bands found from the ink; D = no ink, Local OCR's word boxes with the AI's text aligned onto
them. Parameters fixed on p1-r16, p5-r6, p5-r2, p4-r3 (three variants tried there); the other six regions held
out. Floor (the reference as a perfect reading, exact hints): 45 bad word boxes on the hard regions, of them
25 in p6-r9 (white text on a dark band); control 0; p2-r7 4, p2-r11 4.
Bad word boxes (missing, extra, split, merged, tangled, far off), runs 1 / 2 / 3:

| | hard (export 140) | control (0) | p2-r7 (53) | p2-r11 (15) | hard without p1-r12, p6-r9, post hoc (123) | hard bad line boxes (15 of 203) | hard correct % by boxes (89.9) | the same reading by alignment |
|---|---|---|---|---|---|---|---|---|
| raw Local OCR | 151 | 1 | 57 | 19 | 135 | 10 | 85.6 | 86.2 |
| terra high's own boxes | 309 / 334 / 254 | 17 / 13 / 13 | 50 / 65 / 26 | 21 / 14 / 23 | 305 / 330 / 250 | 2 / 0 / 0 | 91.9 / 89.5 / 91.6 | 98.0 / 97.0 / 97.0 |
| A, terra high with boxes | 52 / 52 / 52 | 0 / 0 / 1 | 4 / 4 / 4 | 4 / 4 / 4 | 19 / 19 / 19 | 2 / 2 / 2 | 96.6 / 95.8 / 95.8 | 98.0 / 97.0 / 97.0 |
| B, terra high's text | 92 / 92 / 92 | 0 / 0 / 1 | 46 / 46 / 46 | 4 / 4 / 4 | 61 / 61 / 61 | 8 / 8 / 8 | 93.0 / 92.3 / 92.3 | 98.0 / 97.0 / 97.0 |
| C, terra high text only | 96 / 96 / 96 | 0 / 0 / 0 | 9 / 9 / 9 | 3 / 3 / 3 | 29 / 29 / 29 | 8 / 8 / 8 | 93.7 / 93.5 / 94.1 | 97.5 / 97.3 / 97.9 |
| D, terra high text only | 117 / 117 / 117 | 0 / 0 / 0 | 47 / 47 / 47 | 14 / 14 / 14 | 104 / 104 / 104 | 7 / 7 / 7 | 94.8 / 94.5 / 95.1 | 97.5 / 97.3 / 97.9 |

The runs differ little because the boxes come from the ink; the AI's text moves a box only where it reads
another number of words on a line. Not placed (hard regions; never dropped, counted as review items): A none
unplaced, none without a box, 80 words at a doubtful gap; B with the AI's text 19 unplaced; C 43 unplaced and
11 without a box (all in p1-r12 and p6-r9); D 26 with a cut box and 17 without a box. Silent errors by boxes
(a right word in a wrong box counts): A 20 / 20 / 21 against 6 / 5 / 6 by alignment, 15 of them in p1-r12 and p6-r9;
with doubtful words marked for review 7 / 7 / 7 at about 50 more unnecessary marks.
Where it fails: print over a screen. p6-r9 (white on dark): A 28 bad, export 6, the AI's own boxes 4; p1-r12
(grey screen): A 5, export 11, the AI's own boxes 0, C 17. These two regions (59 words) hold 33 of A's 52 bad
boxes and 21 of its 22 right words lost by placing. On the other six hard regions A is at its floor (19 bad of
1600 words, export 123; 1 / 0 / 0 right words lost, the export's own boxes lose 8 against its text).
An AI line helps where Local OCR's lines are wrong (p2-r7: B 46, A 4); on the other plain-paper regions B with the AI's text equals A.
Criterion (fixed before): fewer bad word boxes than the export on the hard regions in all three runs: A, B with
the AI's text, C and D all pass; no worse on the control regions: all inside the spread; text no worse than
the same reading by alignment: read strictly none passes, nor would the export against itself (10 words).
Fallback (second part, after the user's look at the page): a reference-free signal per line, "background":
the grey just above, below and inside the line is ink by inkgaps' own rule against the page's paper (a line
printed on paper has paper around it). It fires on every line of p6-r9 and p1-r12 and on no line of the other
eight regions, in all three runs; ink word count and doubtful gaps also catch them but fire on 47 to 62 and 14
to 19 good lines of plain paper; disagreement with the AI's boxes never fires. Where it fires: F1 the AI's own
boxes, F2 Local OCR's boxes with the AI's text, F3 the AI's boxes snapped to ink, F4 the same ink placement on
a locally normalised raster (inverted under light on dark, halfway threshold between the line's background and
its ink). Bad word boxes, runs 1 / 2 / 3:

| | hard (export 140) | control (0) | p2-r7 (53) | p2-r11 (15) | p6-r9 (6) | p1-r12 (11) | right words lost by placing, hard |
|---|---|---|---|---|---|---|---|
| A alone | 52 / 52 / 52 | 0 / 0 / 1 | 4 | 4 | 28 | 5 | 22 / 21 / 21 |
| A + background → F1 | 23 / 23 / 23 | 0 / 0 / 1 | 4 | 4 | 4 | 0 | 1 / 0 / 0 |
| A + background → F2 | 32 / 32 / 32 | 0 / 0 / 1 | 4 | 4 | 5 | 8 | 3 / 2 / 2 |
| A + background → F3 | 24 / 25 / 25 | 0 / 0 / 1 | 4 | 4 | 4 to 5 | 1 | 1 / 0 / 0 |
| A + background → F4 | 23 / 23 / 23 | 0 / 0 / 1 | 4 | 4 | 4 | 0 | 1 / 0 / 0 |

A + background → F4 (recommended; F1 equal here but needs the AI's boxes): hard 97.9 / 97.0 / 97.0 % by boxes
against 98.0 / 97.0 / 97.0 by alignment, silent 5 / 5 / 6 against 6 / 5 / 6, bad line boxes 0 (export 15), no
review item added. Left: A's floor on plain paper (19) and the four bullets "●" of p6-r9 that the AI reads as
words and the reference does not have. Fitted to two regions (59 words); thresholds reused from inkgaps and
evaluation, 5 signals × 4 fallbacks measured, F4 in two forms. Outside the ten regions (raw Local OCR's lines,
no AI) the signal flags p2-r1 (white on black) and p6-r1 (grey screen), fires on one line of p2-r12 (a white on
black logo bar) and one false line of p2-r7 (one word in the binding shadow), and misses one screened heading
(p6-r5, "KULTURNÍ STŘEDISKO", a grey box tight around it).
Verdict (user saw ink.html, 2026-11-15): A + background → F4 passes: better than the export on the hard
regions in every run, inside the spread on the controls, no right word lost by placing. The user found the
boxes on the grey screen (p1-r12) not quite right (first letters at its dark left edge fall outside their
boxes, still inside the scoring tolerance); left for later: one region of 32 words, and more tuning there
would fit the rule to it. Rows left out above (terra medium A, B with Local OCR's text, C terra medium and
sonnet medium) are in `results/ink.md`.
Next: a second document with a few chosen regions (no reference transcription there: judged on the crops),
screened print and the binding first; then, if it holds, the experimental switch that lets a project use AI
reading with ink-placed boxes instead of Local OCR, and ADR 0005 revisited.

### 2026-11-14 ai-reading (experiment, issues #26 to #30; nothing in the program changed; text passes, boxes need local placement)
Hypothesis: an AI that reads the crop of one layout region gives better text and word boxes than the automatic
workflow's export on the same regions (against ADR 0005). Throwaway script, stored answers and comparison page:
`<benchmark dir>/experiments/ai-reading/`.
Baseline: the project of 20261111T191400196517Z was gone, so a fresh haiku high trial stands in:
20261113T233247347943Z-5e57b4 (commit 8878b62) 95.18 / 59 / 238 / 12-61w / 275 / 15; region ids are its own.
Regions (page: box in pt, reference words), hard: p1-r8 (1: 9.4 511.9 177.1 633.4, 68) faded left edge; p1-r12
(1: 9.1 767.1 360.3 824.9, 32) screened grey background; p2-r7 (2: 266.8 77.8 619.4 364.6, 329) and p2-r11
(2: 449.2 412.5 616.8 646.4, 152) binding shadow; p4-r3 (4: 353.5 109.4 611.0 805.5, 470) cut line ends; p5-r2
(5: 8.3 84.3 177.4 659.7, 401) faded left edge; p6-r6 (6: 362.1 81.4 611.0 328.3, 180) table with day numbers;
p6-r9 (6: 82.1 792.4 616.1 818.2, 27) white on a dark band. Control: p1-r16 (1: 370.5 431.6 542.1 653.2, 138),
p5-r6 (5: 369.4 611.6 542.9 814.1, 70). Hard 1659 words in 203 lines, control 208 in 36.
First pass, one run, hard regions, text-only form (correct % / silent / flagged / unnecessary; text alignment):
export 90.5 / 41 / 114 / 10 (by boxes 89.9 / 35 / 111 / 8), raw Local OCR 85.6 / 209 by boxes; haiku low 96.5 /
49 / 5 / 21, haiku high 96.5 / 13 / 45 / 42, sonnet medium 98.0 / 3 / 30 / 135, sonnet high 97.1 / 5 / 43 / 123,
luna medium 95.4 / 27 / 49 / 104, luna xhigh 96.2 / 18 / 45 / 42, terra medium 98.0 / 2 / 32 / 131, terra high
97.5 / 2 / 40 / 127. Bad word boxes (missing, extra, split, merged, tangled, far off; export 140, Local OCR 151):
terra 309 to 340, every other model 785 to 1911. Read block by block (haiku high, 21 blocks of three regions):
95.1 % / 19 silent against 95.7 % / 11 whole, 2.3 times the tokens.
Repeats (best three by silent, then correct %; runs 1 / 2 / 3; export in brackets):

| | hard % (90.5) | hard silent (41) | hard bad word boxes (140) | hard bad line boxes (15 of 203) | control % (100) | control silent (0) | control bad word / line boxes (0 / 0) |
|---|---|---|---|---|---|---|---|
| terra medium, text | 98.0 / 97.5 / 97.1 | 2 / 2 / 2 | | | 99.5 / 100 / 99.5 | 1 / 0 / 1 | |
| terra medium, boxes | 97.2 / 98.4 / 96.9 | 6 / 3 / 8 | 340 / 312 / 306 | 0 / 0 / 0 | 99.5 / 99.5 / 99.5 | 1 / 1 / 1 | 31 / 28 / 15; 0 / 0 / 0 |
| terra high, text | 97.5 / 97.3 / 97.9 | 2 / 3 / 5 | | | 100 / 99.5 / 99.5 | 0 / 1 / 1 | |
| terra high, boxes | 98.0 / 97.0 / 97.0 | 6 / 5 / 6 | 309 / 334 / 254 | 2 / 0 / 0 | 100 / 100 / 99.5 | 0 / 0 / 0 | 17 / 13 / 13; 0 / 0 / 0 |
| sonnet medium, text | 98.0 / 98.2 / 98.1 | 3 / 5 / 5 | | | 100 / 100 / 100 | 0 / 0 / 0 | |
| sonnet medium, boxes, 6 hard regions (91.5; 16; 71; 8) | 94.1 / 95.7 / 96.2 | 17 / 10 / 9 | 819 / 986 / 773 | 55 / 72 / 46 | 91.3 / 100 / 100 | 18 / 0 / 0 | 236 / 230 / 296; 25 / 17 / 35 |

Spread rule: better (worse) than the export only when all three runs are; otherwise no difference. An answer
with fewer than half of Local OCR's words counts as failed (sonnet medium with boxes broke off on p2-r7 and
p5-r2 in five of six answers; luna medium and sonnet high once each in the first pass); no request failed
otherwise. Flagged / unnecessary of the text-only repeats: 25 to 46 / 116 to 136 (export 114 / 10).
Second witness (text only, hard regions, three runs together; caught / left silent / needless flags):

| | terra medium (124 wrong) | terra high (122) | sonnet medium (94) |
|---|---|---|---|
| own marks | 118 / 6 / 374 | 112 / 10 / 387 | 81 / 13 / 406 |
| disagreement with raw Local OCR | 77 / 47 / 650 | 74 / 48 / 653 | 87 / 7 / 683 |
| disagreement with a second run | 32 / 92 / 15 | 24 / 98 / 17 | 37 / 57 / 23 |
| marks or Local OCR | 124 / 0 / 726 | 119 / 3 / 733 | 89 / 5 / 759 |
| marks or second run | 118 / 6 / 374 | 114 / 8 / 389 | 85 / 9 / 408 |

The silent rest is systematic (the same word in every run: "Církvi" as "Církví", "Stolička" as "Štolička",
"kytic" as "kytice" on a control region), so a second run of the same model catches almost nothing new; Local
OCR catches it at twice the needless flags.
Publisher errors corrected (reference word unknown to the dictionary, replaced by a dictionary word): none by
an AI reading; the two words listed are misread names ("Lipia", "Tonerovi,"). The export corrected one
("Sololovny." to "Sokolovny.").
Cost: 301 requests, 14 955 s of AI time summed, 3.72 M tokens; the repeats 120 requests (none failed or unsent),
5 774 s, 1.45 M. Ten regions, text / boxes: terra ~410 / 790 s and 134 k / 157 k tokens, sonnet medium ~158 /
230 to 365 s and 56 k / 70 to 97 k.
Verdict (user saw the comparison page, 2026-11-14): text passes, boxes need local placement. Text beats the
export in every run of all three configurations and is no worse on the controls by the spread rule; word boxes
fail in every run, also on the clean controls; terra's line boxes pass. Best configuration: codex gpt-6.1-terra
high with boxes, the only one that passes text and line boxes in one answer (medium costs the same and repeats
"kytice" on a control region). For text alone sonnet medium is as good, steadier and 2.5 times faster.
Next: word boxes computed from ink along AI-read lines, measured on the stored terra high answers against the
export and against the same computation along Local OCR's lines, the page 2 binding regions first (follow-up
issue); raw Local OCR as the second witness beside the AI's marks; a second document before any change to
ADR 0005.

### 2026-11-11 layout-regions (branch feat/regions-layout, issue #22, kept; default and only method since 2026-11-13)
Hypothesis: AI layout regions before OCR (ADR 0006) cut the words out of reading order without costing text.
Local OCR also reads the page whole and a region takes over words its own reading missed (`with_page_words`;
without it ~62 more words were missing: the binding shadow, page edges, white-on-black imprint).
Trials (haiku high): blocks 20261106T065848552834Z 95.12 / 59 / 221 / 12-681w / 292 / 17 -> regions with page
words 20261111T191400196517Z 94.82 / 61 / 248 / 15-87w / 315 / 19 (two more runs alike). Local OCR 51 -> ~200 s.
Decision: reading order matters more than 0.3-0.5 points of text accuracy (user, 2026-11-13); silent level,
geometry ~25 higher. Luna not run.
Next: p1 marks and noise in the header region and left edge (`with_page_words` takes low-confidence words and
empty boxes as they are, and no page word with text where the region left an empty box); p2 lines y 198-228 of
the right column as illegible markers with two overlapping readings; p6 "Š" read as "č" in the region reading,
dots as commas in tables; then a luna trial, and tables inside a region (#23).

### 2026-11-04 edge-crop-ink (not kept)
Hypothesis: the AI's crop hid ink past the OCR box at damaged edges. Crops reached further and the outline moved
off ink. Trials: haiku 57 -> 53 / 55 silent, luna 88 -> 96 / 90: within noise; on luna's edge spots 5 fixed, 6
new. Decision: the AI sees the remnants and still reads by the sentence; do not retry crop work for idea 12.

### 2026-11-04 effort-xhigh (measurement only, kept for luna)
Effort xhigh instead of high. haiku: no gain beyond noise at 2.2x time and tokens, stays high. luna: two xhigh
runs 98 / 88 silent against 115 / 118 high, unnecessary 4 / 2 against 10, at 3-6x time: luna's iteration
configuration is xhigh (baseline 20261104T192635628267Z).

### 2026-11-02 edge-band (kept)
Words in a damaged edge band (binding shadow, faded or cut-close edges) below confidence 96 are flagged doubtful
(`edgeband`, signal `damaged_edge`; 136 new spots). On the flagged spots silent fell 14 (haiku) and 17 (luna)
against a rerun of main; unnecessary +4 / +6 (idea 17). Haiku 20261102T193945014376Z 95.57 / 57 / 214.

### 2026-11-02 note-hypothesis (not kept)
A prompt telling reconstruction the read-through note's form is a guess made without the print. Silent worse in
all three trials (haiku 58 -> 66, luna 105 -> 123 / 111): fixed the diagnosed ids but made new note-driven errors
at 94-99 elsewhere, as the noted set varies between runs. Decision: a prompt shifts the failure; needs a
structural check (idea 15).

### 2026-11-02 edge-remnants (kept)
The reconstruction prompt reads letter by letter: a reading agrees with every visible letter, keeps faint short
words, answers a line-start continuation as the rest only. Diagnosed edge ids silent haiku 8 -> 2-3, luna 43 ->
18; luna 127 -> 106 silent; review +21-33 as the AI now leaves edge spots unresolved (the goal).

### 2026-11-02 narrow-spaces (kept)
`inkgaps.split_narrow_spaces` cuts a word at an ink-free gap of >= 0.25 letter heights after "." or "," or
between a digit and a letter (measured on ink: Tesseract's char boxes of dots overlap). Silent -20 haiku, -28
luna, geometry -48 / -61, correct % +2.0 / +2.6. Reference corrections: 3.

### 2026-11-01 context-readthrough (kept)
An AI read-through of each page's text names words that do not fit (signal `context`, `ocrmaker.readthrough`);
`reconstruction.split_dropped_rest` keeps a dropped rest. On the read-through's own spots silent fell 11-12 in
all four trials with none new; problems step +170 s.

### 2026-11-01 cut-line-end-hyphens (kept)
Signal `joins_next_line` for a line end that forms a dictionary word with the next line's first word;
`reconstruction.split_line_break` splits a whole-word answer at the line break. p4 silent fell in all five
trials (luna lost hyphens 26 -> 5).

### 2026-11-01 dropped-regions (kept)
Local OCR reads a cleared page again (`inkgaps.cleared_page`) and adds the lines Tesseract's segmentation had
dropped (grey box, headlines). Silent haiku 150 -> 103, luna 201 -> 159. Reference corrections: 3.

"""Ink placement: the word boxes of an AI reading, found on the printed ink along the reading's lines (ADR 0007).

An AI reading gives a region's lines and words with the AI's own word boxes, which are too imprecise to use; the
union of a line's AI word boxes (its hint) does point at the right printed line. Along each hint the line's rows
are taken from the ink's row profile (`_line_band`), its ink pieces are followed outwards from the hint, and the
line's words are dealt to the pieces by `_partition` (gaps decide, the words' printed widths break ties). Each word
box is the tight box of its ink, accents included and a descender from the line above left out. When there are fewer
ink pieces than words, the widest piece is cut at its thinnest column; a word whose box edge is such a forced cut
still counts as placed, as it lies on its ink.

Display type (headings, mastheads, boxed titles) needs four limits, each generic and measured on one document
(benchmark round 2026-11-20 ai-reading-headings), where the AI's hints lay within a point or two of the words:
beyond the hint a piece joins only across a gap no wider than a word space (PIECE_REACH) and only when its ink does
not run on above or below the line (`_runs_on`: a logo or a drawing beside a heading, not a letter); a line's rows
reaching far past the midpoint towards a neighbouring line's hint are cut there (LEAK: touching ink between lines);
an AI line whose words differ in type size by their hints is placed as lines of one size each (`_by_size`, as a
masthead's small issue date beside its large title); and a vertical run counts as a frame only from RULE_DOWN body
lines up, above the stems of large letters.

A word ink placement cannot place (no ink along its line, or less ink than words) gets an estimated box: its share
of the line's hint along x in proportion to its printed width, over the hint's height, with the reason. No word is
ever dropped.

Ink is measured as `ocrmaker.inkgaps` measures it, on the whole page: the print screen averaged away and the paper
level taken locally, so a shaded gutter is paper; rules and frames are erased. The method was measured on 200 dpi
rasters (benchmark/JOURNAL.md, round 2026-11-14 ink-boxes); every length in pixels here is that measurement scaled
to the raster's real resolution.

Text on a screen or on a dark band defeats that ink: the screen's dots or the band itself count as ink. So each line
has a background signal (`_background`): it fires when the strips just above and below the line's hint and the hint
itself are, by their median, darker than the page's paper by inkgaps' ink rule, and the line is inverse (light
letters on dark) when the hint's median is nearer the page's darkest ink than its paper. A fired line is measured
again on the scanned pixels of a window around it (F4LP, `_normalised`): an inverse line's dark areas inverted, and
ink is what lies darker than halfway between the background level measured along the line, column by column, and
the line's darkest ink. Every line gets its own such window, so neighbouring lines never overwrite each other's.
Guard G1 (`_outgrows`) keeps the plain boxes of a fired line when one of its background-aware boxes outgrows the line
(crosses the midpoint towards the next line's hint above or below) or the region. To the rest of the program this is
one placement rule; an estimated box on a line measured against its background says so in its reason. Lines where
the signal does not fire are placed exactly as without it. F4LP and its polarity rule were fitted on one region of
one document and G1 was designed from one failure on another (benchmark experiments ai-reading-checks and
ai-reading-checks2), so both are weakly evidenced.

Everything runs in raster rows and columns with the text upright: for a turned region the caller turns the page
raster first and gives hints in that frame.
"""
from __future__ import annotations

import math

import numpy

from . import inkgaps

# The resolution the method was measured at; pixel lengths below are at it and scaled to the raster's own.
REFERENCE_DPI = 200
LINE_PT = 10            # the body line height the ink masks are computed for (28 px at 200 dpi)
RULE_ACROSS = 2.0       # an unbroken run of ink this many line heights long is a rule ...
RULE_DOWN = 4.0         # ... and one this many line heights high is a frame, a column rule or a shadow's edge (a
                        # heading's stems reach 3.3)
RULE_PAD = 2            # pixels (at 200 dpi) erased around a rule, what the averaging adds
ROW_REACH = 0.6         # rows searched above and below the hint, in hint heights
LEAK = 0.4              # a band reaching this many hint heights past the midpoint to a neighbouring hint is cut there
SIZE_STEP = 2.0         # words of one AI line whose hints differ this many times in height and in width per letter
                        # are of different type sizes and are placed as lines of their own
MIN_CORE = 0.3          # a run of dense rows at least this many hint heights high is another line's core
CORE = 0.35             # rows with at least this share of the line's densest row are the line's core
EMPTY_ROW = 0.02        # a row with less ink than this share of the densest row separates lines
MIN_PEAK = 2            # a line's densest row holds at least this many ink pixels (at 200 dpi)
MIN_HINT = 4.0          # a hint is taken as at least this many pixels high (at 200 dpi)
COLUMN_REACH = 2.0      # columns searched left and right of the hint, in hint heights
PIECE_REACH = 0.4       # beyond the hint, ink is followed across gaps of up to this many hint heights ...
RUNS_ON = 0.25          # ... to a piece whose ink does not run on this many hint heights above or below the line
AREA_PAD = 0.5          # the search may leave the region's box by this many hint heights
MIN_PIXELS = 6          # an ink piece beyond the hint with fewer ink pixels (at 200 dpi, an area) is a speck
ACCENT_GAP = 0.15       # ink above or below a word's body within this many hint heights belongs to it (accents)
GAP_WEIGHT = 4.0        # partition: a gap left inside a word costs this much per pixel ...
WIDTH_WEIGHT = 1.0      # ... a word's width away from what its letters suggest costs this much per pixel
TIGHTEN = 2             # a box edge moves in by at most this many pixels (at 200 dpi) onto the unaveraged ink
# The background signal and the line measured against its background (F4LP)
STRIP = 0.25            # the strips above and below a line: this many hint heights high (at least 2 px at 200 dpi) ...
STRIP_GAP = 0.1         # ... starting this many hint heights outside the hint (the AI's box may be a little tight)
LOCAL_MEAN = 0.5        # light text on dark: a pixel is in a dark area by its mean over this many line heights ...
MIN_LOCAL_MEAN = 3      # ... a window of at least this many pixels (at 200 dpi)
WINDOW_ROWS = ROW_REACH + 0.5       # the window measured again: this many hint heights above and below the hint ...
WINDOW_COLUMNS = COLUMN_REACH + 1   # ... and this many left and right of it
DARKEST_SHARE = 2       # a line's darkest ink: this percentile of its hint's pixels

# Reasons of an estimated box (English, counted in the report; the step preview shows them in Czech).
NO_INK = "no ink along the line"
LESS_INK = "less ink than words"
# ... added to the reason when the line was measured against its background
SCREENED = "line on a screen"
INVERSE = "light text on dark"

NARROW = set("iíjlItf.,:;!'|()[]1-–­„“”\"·/řr")
WIDE = set("mwMWŠČŘŽĚ") | set("ABCDEFGHKLNOPQRSTUVXYZÁÉÍÓÚÝŮĎŤŇ")


def _weight(text: str) -> float:
    """How wide a word prints, in letters of average width."""
    return max(0.5, sum(0.55 if char in NARROW else 1.35 if char in WIDE else 1.0 for char in text))


class PageInk:
    """The ink of one page raster (grey pixels, text upright) at `dpi`: `mask` as inkgaps sees it (screen averaged,
    local paper level, rules and frames erased) and `raw`, the same threshold on the pixels as scanned."""

    def __init__(self, grey: numpy.ndarray, dpi: float):
        self.scale = dpi / REFERENCE_DPI
        line_px = LINE_PT / 72 * dpi
        raw = grey.astype(numpy.float32)
        size = round(inkgaps.DESCREEN * line_px)
        smooth = inkgaps.square(inkgaps.square(raw, size, numpy.mean), size, numpy.mean)
        size = round(inkgaps.PAPER_WINDOW * line_px) | 1
        paper = inkgaps.square(inkgaps.square(smooth, size, numpy.max), size, numpy.min)
        self.page = inkgaps.InkPage(smooth, paper=paper)
        self.height, self.width = raw.shape
        self.line_px, self.grey = line_px, raw
        # The page's levels as scanned (not averaged): its paper and its darkest ink, for the background signal.
        self.paper, self.darkest = float(numpy.percentile(raw, 95)), float(numpy.percentile(raw, 0.5))
        self.raw = raw < paper - inkgaps.INK_CONTRAST * numpy.maximum(paper - self.page.darkest, 0) - 1
        # Rules, underlines and frames are found on the unaveraged ink (there letters stay apart, so a long unbroken
        # run is a rule and never bold type) and erased from the averaged mask with the pixels the averaging adds.
        mask = self.page.ink(0, self.height, 0)
        pad = max(1, round(RULE_PAD * self.scale))
        for flip, length in ((False, RULE_ACROSS * line_px), (True, RULE_DOWN * line_px)):
            sharp, soft = (self.raw.T, mask.T) if flip else (self.raw, mask)
            for row in numpy.flatnonzero(sharp.sum(axis=1) >= length):
                for start, end in inkgaps.ink_runs(sharp[row]):
                    if end - start >= length:
                        soft[max(0, row - pad):row + pad + 1, max(0, start - pad):end + pad] = False
        self.mask = mask

    def hint_height(self, hint) -> float:
        return max(MIN_HINT * self.scale, hint[3] - hint[1])


def place(ink: PageInk, area, lines: list[list[dict]]) -> list[list[dict]]:
    """The word boxes of a region's reading: `area` is the region's box and each word of `lines` a dict with its
    "text" and the AI's "hint" box, all in the raster pixels of `ink`. Per word, in the same shape:
    {"box": [x0, y0, x1, y1] pixels, "estimated": None or the reason its box is estimated (NO_INK or LESS_INK, on a
    line measured against its background followed by SCREENED or INVERSE in parentheses),
    "x_height": the height of its line's core rows in pixels, None for an estimated box}."""
    parts = [_by_size(line) for line in lines]
    segments = [segment for line in parts for segment in line]
    placed = _place_segments(ink, area, segments)
    joined, start = [], 0
    for line in parts:
        joined.append([word for segment in placed[start:start + len(line)] for word in segment])
        start += len(line)
    return joined


def _by_size(line: list[dict]) -> list[list[dict]]:
    """A line of the reading cut where the type size changes: between two words with letters whose hints differ
    by at least SIZE_STEP in both height and width per letter (`_weight`), the larger word larger in both. Words
    without letters stay with the word before them (the first such words with the word after them)."""
    def size(word: dict) -> tuple[float, float]:
        x0, y0, x1, y1 = word["hint"]
        return max(y1 - y0, 1.0), max(x1 - x0, 0.1) / _weight(word["text"])

    segments: list[list[dict]] = [[]]
    last = None
    for word in line:
        if any(char.isalnum() for char in word["text"]):
            if last is not None:
                (h0, w0), (h1, w1) = size(last), size(word)
                if (min(h0, h1) * SIZE_STEP <= max(h0, h1) and min(w0, w1) * SIZE_STEP <= max(w0, w1)
                        and (h0 > h1) == (w0 > w1)):
                    segments.append([])
            last = word
        segments[-1].append(word)
    return segments


def _place_segments(ink: PageInk, area, lines: list[list[dict]]) -> list[list[dict]]:
    """place on lines of one type size each."""
    hints = [_union(word["hint"] for word in line) for line in lines]
    placed = []
    for position, (line, hint) in enumerate(zip(lines, hints)):
        texts = [word["text"] for word in line]
        others = hints[:position] + hints[position + 1:]
        estimates = _estimated(ink, hint, texts)
        boxes = _boxes(_place_line(ink, hint, texts, area, others), estimates)
        ground = _background(ink, hint, area)
        if ground["fires"]:
            normal = _boxes(_place_line(_normalised(ink, hint, ground, area), hint, texts, area, others), estimates,
                            INVERSE if ground["inverse"] else SCREENED)
            if not _outgrows([word["box"] for word in normal], hints, position, area, ink):
                boxes = normal
        placed.append(boxes)
    return placed


def _boxes(found: dict, estimates: list[list[float]], background: str | None = None) -> list[dict]:
    """place's words of one line from _place_line's result, a word without an ink box on its estimated box; the
    reason names the background the line was measured against, if any."""
    reason = found["reason"] and (f"{found['reason']} ({background})" if background else found["reason"])
    return [{"box": box, "estimated": None, "x_height": found["x_height"]} if box is not None else
            {"box": estimate, "estimated": reason, "x_height": None}
            for box, estimate in zip(found["boxes"], estimates)]


def _union(boxes) -> list[float]:
    boxes = list(boxes)
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _estimated(ink: PageInk, hint, texts: list[str]) -> list[list[float]]:
    """Each word's share of the hint along x by its printed width, over the hint's height, kept on the raster and
    at least a pixel wide and high."""
    x0, x1 = min(max(hint[0], 0.0), ink.width - 1.0), min(max(hint[2], 1.0), float(ink.width))
    y0, y1 = min(max(hint[1], 0.0), ink.height - 1.0), min(max(hint[3], 1.0), float(ink.height))
    x1, y1 = max(x1, x0 + 1), max(y1, y0 + 1)
    weights = [_weight(text) for text in texts]
    total, done, boxes = sum(weights), 0.0, []
    for weight in weights:
        left = x0 + (x1 - x0) * done / total
        done += weight
        boxes.append([left, y0, max(x0 + (x1 - x0) * done / total, left + 1), y1])
    return boxes


def _line_band(ink: PageInk, hint, area) -> tuple[int, int, int, int] | None:
    """The rows of the line a hint box points at: (top, bottom, core top, core bottom), page rows, bottom exclusive.

    The row profile of the ink is taken over the hint's columns and ROW_REACH hint heights above and below it. The
    core is the run of dense rows sharing most with the hint; the line then reaches up and down to the first empty
    row, or to the thinnest row before the next line's core (dense rows mostly outside the hint). None when there is
    no ink at the hint."""
    hx0, hy0, hx1, hy1 = hint
    height = ink.hint_height(hint)
    left, right = max(0, int(max(hx0, area[0]))), min(ink.width, math.ceil(min(hx1, area[2])))
    top = max(0, int(hy0 - ROW_REACH * height))
    bottom = min(ink.height, math.ceil(hy1 + ROW_REACH * height))
    if right - left < 2 or bottom - top < 2:
        return None
    profile = ink.mask[top:bottom, left:right].sum(axis=1)
    a, b = max(0, int(hy0) - top), max(1, min(len(profile), math.ceil(hy1) - top))
    peak = float(profile[a:b].max()) if b > a else 0.0
    if peak < MIN_PEAK * ink.scale:
        return None
    strong = profile >= CORE * peak
    empty = profile < max(1.0, EMPTY_ROW * peak)
    best = max(inkgaps.ink_runs(strong), key=lambda run: (min(run[1], b) - max(run[0], a), -(abs(run[0] - a))))
    if min(best[1], b) - max(best[0], a) <= 0:
        return None
    core_top, core_bottom = best

    # Another line's core: a run of dense rows high enough to be a line (ascenders flicker over the threshold) and
    # lying mostly outside the hint (inside it, it is the upper half of a tall glyph whose middle is thin, as a 3).
    others = numpy.zeros(len(profile), dtype=bool)
    for start, end in inkgaps.ink_runs(strong):
        if ((start, end) != best and end - start >= MIN_CORE * height
                and 2 * max(0, min(end, b) - max(start, a)) < end - start):
            others[start:end] = True

    def reach(start: int, step: int) -> int:
        row, last = start, start - step
        while 0 <= row < len(profile):
            if empty[row]:
                return last
            if others[row]:
                # the border is the thinnest row on the way, the middle one of several
                rows = list(range(min(start, row), max(start, row) + 1))
                least = min(profile[r] for r in rows)
                thin = [r for r in rows if profile[r] == least]
                return thin[len(thin) // 2] - step
            last = row
            row += step
        return last

    up = reach(core_top - 1, -1) if core_top > 0 else 0
    down = reach(core_bottom, 1) if core_bottom < len(profile) else len(profile) - 1
    up, down = min(up, core_top), max(down, core_bottom - 1)
    return top + up, top + down + 1, top + core_top, top + core_bottom


def _partition(runs: list[tuple[int, int]], weights: list[float]) -> list[tuple[int, int]]:
    """Ink pieces (column runs, left to right) dealt to the words: [(first piece, last piece)] per word. Every word
    gets at least one piece (the caller makes sure there are enough).

    The cost of a deal: every gap left inside a word (GAP_WEIGHT per pixel) plus every word's width away from the
    width its letters suggest (WIDTH_WEIGHT per pixel), so gaps decide and letters break ties, as where a narrow
    space "19. 2." is no wider than the gap inside a faded word."""
    n, m = len(weights), len(runs)
    gaps = [runs[k + 1][0] - runs[k][1] for k in range(m - 1)]
    total = runs[-1][1] - runs[0][0]
    spaces = sum(sorted(gaps, reverse=True)[:n - 1])
    unit = max(1.0, (total - spaces) / sum(weights))
    inner = numpy.concatenate([[0.0], numpy.cumsum(gaps)])          # inner[b] - inner[a] = gaps inside pieces a..b
    best = [[math.inf] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    best[0][0] = 0.0
    for i in range(1, n + 1):
        for end in range(i, m - (n - i) + 1):                       # word i takes pieces start..end-1
            for start in range(i - 1, end):
                if best[i - 1][start] == math.inf:
                    continue
                width = runs[end - 1][1] - runs[start][0]
                cost = (best[i - 1][start] + GAP_WEIGHT * (inner[end - 1] - inner[start])
                        + WIDTH_WEIGHT * abs(width - unit * weights[i - 1]))
                if cost < best[i][end]:
                    best[i][end], back[i][end] = cost, start
    deal, end = [], m
    for i in range(n, 0, -1):
        start = back[i][end]
        deal.append((start, end - 1))
        end = start
    deal.reverse()
    return deal


def _split_widest(runs: list[tuple[int, int]], columns: numpy.ndarray) -> list[tuple[int, int]]:
    """One more piece: the widest piece cut at its thinnest column of the middle 60 % (a forced cut, no gap)."""
    k = max(range(len(runs)), key=lambda k: runs[k][1] - runs[k][0])
    start, end = runs[k]
    if end - start < 2:
        return runs
    a, b = start + max(1, round(0.2 * (end - start))), end - max(1, round(0.2 * (end - start)))
    cut = a + int(numpy.argmin(columns[a:b])) if b > a else (start + end) // 2
    cut = min(max(cut, start + 1), end - 1)
    return runs[:k] + [(start, cut), (cut, end)] + runs[k + 1:]


def _word_rows(window: numpy.ndarray, core: tuple[int, int], height: float) -> tuple[int, int] | None:
    """The rows of one word's ink inside its columns of the line's window: the ink sharing rows with the line's
    core, with the ink within ACCENT_GAP above and below it (accents, dots); all the ink when none shares the core
    (a quotation mark). So a descender reaching in from the line above stays out."""
    runs = inkgaps.ink_runs(window.any(axis=1))
    if not runs:
        return None
    kept = [run for run in runs if run[1] > core[0] and run[0] < core[1]]
    if not kept:
        return runs[0][0], runs[-1][1]
    top, bottom = kept[0][0], kept[-1][1]
    reach = max(1.0, ACCENT_GAP * height)
    changed = True
    while changed:
        changed = False
        for start, end in runs:
            if end <= top and top - end <= reach:
                top, changed = start, True
            elif start >= bottom and start - bottom <= reach:
                bottom, changed = end, True
    return top, bottom


def _tight(ink: PageInk, box: list[int]) -> list[int]:
    """The box with every edge moved in by up to TIGHTEN pixels while the unaveraged raster shows no ink there."""
    x0, y0, x1, y1 = box
    raw = ink.raw[y0:y1, x0:x1]
    if not raw.any():
        return box
    columns, rows = raw.any(axis=0), raw.any(axis=1)
    for _ in range(max(1, round(TIGHTEN * ink.scale))):
        if x1 - x0 > 2 and not columns[0]:
            x0, columns = x0 + 1, columns[1:]
        if x1 - x0 > 2 and not columns[-1]:
            x1, columns = x1 - 1, columns[:-1]
        if y1 - y0 > 2 and not rows[0]:
            y0, rows = y0 + 1, rows[1:]
        if y1 - y0 > 2 and not rows[-1]:
            y1, rows = y1 - 1, rows[:-1]
    return [x0, y0, x1, y1]


def _runs_on(ink: PageInk, top: int, bottom: int, x0: int, x1: int, reach: float) -> bool:
    """Whether ink in columns x0..x1 runs on unbroken for `reach` rows beyond the line's rows top..bottom, above or
    below: a drawing or a logo taller than the line, not a letter of it."""
    reach = max(2, round(reach))
    above = ink.mask[max(0, top - reach):top, x0:x1].any(axis=1)
    below = ink.mask[bottom:min(ink.height, bottom + reach), x0:x1].any(axis=1)
    return bool((len(above) == reach and above.all()) or (len(below) == reach and below.all()))


def _place_line(ink: PageInk, hint, texts: list[str], area, blockers) -> dict:
    """Word boxes (page pixels) for the words read on the line a hint points at: {"boxes": one per word or None,
    "reason": why there are none, "x_height": the line's core height}. `blockers` are the hints of the region's
    other lines: the search does not enter one that lies beside this line."""
    n = len(texts)

    def none(reason: str) -> dict:
        return {"boxes": [None] * n, "reason": reason, "x_height": None}

    hx0, hy0, hx1, hy1 = hint
    height = ink.hint_height(hint)
    found = _line_band(ink, hint, area)
    if found is None:
        return none(NO_INK)
    top, bottom, core_top, core_bottom = found
    # A band reaching far past the midpoint towards a neighbouring line's hint has run into that line: cut it there.
    above, below = _midpoints(hint, blockers)
    if above is not None and top < above - LEAK * height:
        top = min(math.ceil(above), core_top)
    if below is not None and bottom > below + LEAK * height:
        bottom = max(int(below), core_bottom)
    reach = COLUMN_REACH * height
    left = max(area[0] - AREA_PAD * height, hx0 - reach, 0)
    right = min(area[2] + AREA_PAD * height, hx1 + reach, ink.width)
    for other in blockers:
        if min(other[3], hy1) - max(other[1], hy0) < 0.5 * min(other[3] - other[1], height):
            continue
        if (other[0] + other[2]) / 2 < hx0 and other[2] < (hx0 + hx1) / 2:
            left = max(left, min(other[2], hx0))
        elif (other[0] + other[2]) / 2 > hx1 and other[0] > (hx0 + hx1) / 2:
            right = min(right, max(other[0], hx1))
    left, right = int(left), math.ceil(right)
    if right - left < 2:
        return none(NO_INK)
    window = ink.mask[top:bottom, left:right]
    columns = window.sum(axis=0)
    runs = inkgaps.ink_runs(columns >= 1)
    first = [k for k, (start, end) in enumerate(runs) if end + left > hx0 and start + left < hx1]
    if not first:
        return none(NO_INK)
    a, b = first[0], first[-1]
    speck = MIN_PIXELS * ink.scale ** 2

    def joins(k: int) -> bool:
        start, end = runs[k]
        if window[:, start:end].sum() < speck:
            return False
        if _runs_on(ink, top, bottom, left + start, left + end, RUNS_ON * height):
            return False
        return not inkgaps.continues_vertically(ink.page, top, bottom, left + start, left + end, height)

    while a > 0 and runs[a][0] - runs[a - 1][1] <= PIECE_REACH * height and joins(a - 1):
        a -= 1
    while b < len(runs) - 1 and runs[b + 1][0] - runs[b][1] <= PIECE_REACH * height and joins(b + 1):
        b += 1
    runs = runs[a:b + 1]
    while len(runs) < n:
        more = _split_widest(runs, columns)
        if len(more) == len(runs):
            break
        runs = more
    if len(runs) < n:
        return none(LESS_INK)
    core = (core_top - top, core_bottom - top)
    boxes = []
    for start, end in _partition(runs, [_weight(text) for text in texts]):
        x0, x1 = runs[start][0], runs[end][1]
        rows = _word_rows(window[:, x0:x1], core, height) or (0, bottom - top)
        boxes.append([float(v) for v in _tight(ink, [left + x0, top + rows[0], left + x1, top + rows[1]])])
    return {"boxes": boxes, "reason": None, "x_height": float(core_bottom - core_top)}


# Lines on a screen or a dark band (F4LP and guard G1) --------------------------------------------------------------

def _strips(ink: PageInk, hint, area, left: int, right: int) -> list[numpy.ndarray]:
    """The scanned pixels of the strips above and below a hint over columns left..right, rows cut to the region's
    box (the paper or the screen the line is printed on, not what lies beyond the region)."""
    height = ink.hint_height(hint)
    strip, gap = max(round(2 * ink.scale), round(STRIP * height)), round(STRIP_GAP * height)
    parts = []
    for top, bottom in ((hint[1] - gap - strip, hint[1] - gap), (hint[3] + gap, hint[3] + gap + strip)):
        top, bottom = max(0, int(top), int(area[1])), min(ink.height, math.ceil(bottom), math.ceil(area[3]))
        if bottom > top and right > left:
            parts.append(ink.grey[top:bottom, left:right])
    return parts


def _background(ink: PageInk, hint, area) -> dict:
    """The background signal of a line: {"fires", "inverse", "strips", "inside"}. It fires when the strips just
    above and below the hint and the hint itself are darker (median) than the page's paper by inkgaps' ink rule: a
    line printed on paper has paper around it, one on a screen or a dark band does not. Inverse: the hint's median
    is nearer the darkest ink than the paper (light letters on dark cover less than half of the line)."""
    left, right = max(0, int(hint[0])), min(ink.width, math.ceil(hint[2]))
    parts = _strips(ink, hint, area, left, right)
    inside = ink.grey[max(0, int(hint[1])):math.ceil(hint[3]), left:right]
    strips = float(numpy.median(numpy.concatenate([part.ravel() for part in parts]))) if parts else ink.paper
    middle = float(numpy.median(inside)) if inside.size else ink.paper
    limit = ink.paper - inkgaps.INK_CONTRAST * (ink.paper - ink.darkest)
    return {"strips": strips, "inside": middle, "fires": strips < limit and middle < limit,
            "inverse": middle < (ink.paper + ink.darkest) / 2}


def _local_median(block: numpy.ndarray, start: int, width: int, left: int, right: int) -> numpy.ndarray:
    """The median of `block` (rows x columns from `start`) over `width` columns centred on each column of
    left..right; a column beyond the block takes the nearest one."""
    half = width // 2
    measured = numpy.array([numpy.median(block[:, max(0, i - half):i + half + 1]) for i in range(block.shape[1])],
                           dtype=numpy.float32)
    return measured[numpy.clip(numpy.arange(left, right) - start, 0, block.shape[1] - 1)]


def _local_level(ink: PageInk, hint, area, ground: dict, left: int, right: int) -> numpy.ndarray | float:
    """The background level of every column left..right along a line: the median of the strips' pixels over
    PAPER_WINDOW hint heights of columns (light text on dark: 255 - the median of the hint's own rows); one level
    where no column is measured, the page's paper where no strip lies inside the region."""
    height = ink.hint_height(hint)
    width = round(inkgaps.PAPER_WINDOW * height) | 1
    c0 = max(0, int(hint[0]), int(math.floor(area[0])))
    c1 = min(ink.width, math.ceil(hint[2]), math.ceil(area[2]))
    if c1 <= c0:
        return 255.0 - ground["inside"] if ground["inverse"] else ground["strips"]
    if ground["inverse"]:
        block = ink.grey[max(0, int(hint[1])):math.ceil(hint[3]), c0:c1]
        return 255.0 - _local_median(block, c0, width, left, right) if block.size else 255.0 - ground["inside"]
    parts = _strips(ink, hint, area, c0, c1)
    return _local_median(numpy.concatenate(parts), c0, width, left, right) if parts else ink.paper


class _LineInk:
    """A page's ink with one line's window measured again against the line's background (what _place_line reads
    of a PageInk). Each line has its own, so the windows of neighbouring lines do not overwrite each other."""

    def __init__(self, ink: PageInk, window: tuple[slice, slice], sharp: numpy.ndarray):
        self.scale, self.height, self.width = ink.scale, ink.height, ink.width
        self.mask, self.raw = ink.mask.copy(), ink.raw.copy()
        self.mask[window] = self.raw[window] = sharp
        self.page = self  # inkgaps.continues_vertically reads the ink through page.ink

    def ink(self, top: int, bottom: int, around: int, contrast: float | None = None) -> numpy.ndarray:
        return self.mask[top:bottom]

    hint_height = PageInk.hint_height


def _normalised(ink: PageInk, hint, ground: dict, area) -> _LineInk:
    """The ink of a line whose background signal fired, measured on the scanned pixels of its window (F4LP): on
    light text on dark the pixels of dark areas inverted and the rest made paper, then ink is what lies darker than
    halfway between the background level along the line and the line's darkest ink. Not averaged: against the
    background's own level the halfway threshold leaves a screen's dots out already."""
    x0, y0, x1, y1 = hint
    height = ink.hint_height(hint)
    top, bottom = max(0, int(y0 - WINDOW_ROWS * height)), min(ink.height, math.ceil(y1 + WINDOW_ROWS * height))
    left = max(0, int(x0 - WINDOW_COLUMNS * height))
    right = min(ink.width, math.ceil(x1 + WINDOW_COLUMNS * height))
    grey = ink.grey[top:bottom, left:right]
    if ground["inverse"]:
        size = max(round(MIN_LOCAL_MEAN * ink.scale), round(LOCAL_MEAN * ink.line_px))
        dark = inkgaps.square(grey, size, numpy.mean) < (ink.paper + ink.darkest) / 2
        grey = numpy.where(dark, 255.0 - grey, 255.0)
    level = _local_level(ink, hint, area, ground, left, right)
    core = grey[max(0, int(y0) - top):max(1, math.ceil(y1) - top)]
    lowest = float(numpy.percentile(core, DARKEST_SHARE)) if core.size else float(grey.min())
    return _LineInk(ink, (slice(top, bottom), slice(left, right)),
                    grey < (numpy.asarray(level, dtype=numpy.float64) + lowest) / 2)


def _line_limits(hints: list, k: int, ink: PageInk) -> tuple[float, float]:
    """The rows line k's boxes must stay within: the midpoints towards the nearest other hint above and below that
    shares columns with it; half the hint's height beyond the hint where there is none."""
    hint = hints[k]
    height = ink.hint_height(hint)
    top, bottom = _midpoints(hint, hints[:k] + hints[k + 1:])
    return (hint[1] - 0.5 * height if top is None else top), (hint[3] + 0.5 * height if bottom is None else bottom)


def _midpoints(hint, others: list) -> tuple[float | None, float | None]:
    """The rows halfway between a line's hint and the nearest other hint above and below that shares columns with
    it; None where there is none."""
    centre = (hint[1] + hint[3]) / 2
    sharing = [other for other in others if min(other[2], hint[2]) - max(other[0], hint[0]) > 0]
    above = [other for other in sharing if (other[1] + other[3]) / 2 < centre]
    below = [other for other in sharing if (other[1] + other[3]) / 2 > centre]
    top = (max(above, key=lambda o: o[1] + o[3])[3] + hint[1]) / 2 if above else None
    bottom = (hint[3] + min(below, key=lambda o: o[1] + o[3])[1]) / 2 if below else None
    return top, bottom


def _outgrows(boxes: list, hints: list, k: int, area, ink: PageInk) -> bool:
    """Guard G1: whether a box of line k measured against its background outgrows the line (_line_limits) or lies
    more than ACCENT_GAP hint heights outside the region's box; the line then keeps its plain boxes."""
    top, bottom = _line_limits(hints, k, ink)
    pad = ACCENT_GAP * ink.hint_height(hints[k])
    return any(box[1] < top or box[3] > bottom or box[0] < area[0] - pad or box[1] < area[1] - pad
               or box[2] > area[2] + pad or box[3] > area[3] + pad for box in boxes)

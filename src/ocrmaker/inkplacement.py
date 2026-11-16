"""Ink placement: the word boxes of an AI reading, found on the printed ink along the reading's lines (ADR 0007).

An AI reading gives a region's lines and words with the AI's own word boxes, which are too imprecise to use; the
union of a line's AI word boxes (its hint) does point at the right printed line. Along each hint the line's rows
are taken from the ink's row profile (`_line_band`), its ink pieces are followed outwards from the hint, and the
line's words are dealt to the pieces by `_partition` (gaps decide, the words' printed widths break ties). Each word
box is the tight box of its ink, accents included and a descender from the line above left out. When there are fewer
ink pieces than words, the widest piece is cut at its thinnest column; a word whose box edge is such a forced cut
still counts as placed, as it lies on its ink.

A word ink placement cannot place (no ink along its line, or less ink than words) gets an estimated box: its share
of the line's hint along x in proportion to its printed width, over the hint's height, with the reason. No word is
ever dropped.

Ink is measured as `ocrmaker.inkgaps` measures it, on the whole page: the print screen averaged away and the paper
level taken locally, so a shaded gutter is paper; rules and frames are erased. The method was measured on 200 dpi
rasters (benchmark/JOURNAL.md, round 2026-11-14 ink-boxes); every length in pixels here is that measurement scaled
to the raster's real resolution.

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
RULE_DOWN = 3.0         # ... and one this many line heights high is a frame, a column rule or a shadow's edge
RULE_PAD = 2            # pixels (at 200 dpi) erased around a rule, what the averaging adds
ROW_REACH = 0.6         # rows searched above and below the hint, in hint heights
MIN_CORE = 0.3          # a run of dense rows at least this many hint heights high is another line's core
CORE = 0.35             # rows with at least this share of the line's densest row are the line's core
EMPTY_ROW = 0.02        # a row with less ink than this share of the densest row separates lines
MIN_PEAK = 2            # a line's densest row holds at least this many ink pixels (at 200 dpi)
MIN_HINT = 4.0          # a hint is taken as at least this many pixels high (at 200 dpi)
COLUMN_REACH = 2.0      # columns searched left and right of the hint, in hint heights
PIECE_REACH = 0.8       # beyond the hint, ink is followed across gaps of up to this many hint heights
AREA_PAD = 0.5          # the search may leave the region's box by this many hint heights
MIN_PIXELS = 6          # an ink piece beyond the hint with fewer ink pixels (at 200 dpi, an area) is a speck
ACCENT_GAP = 0.15       # ink above or below a word's body within this many hint heights belongs to it (accents)
GAP_WEIGHT = 4.0        # partition: a gap left inside a word costs this much per pixel ...
WIDTH_WEIGHT = 1.0      # ... a word's width away from what its letters suggest costs this much per pixel
TIGHTEN = 2             # a box edge moves in by at most this many pixels (at 200 dpi) onto the unaveraged ink

# Reasons of an estimated box (Czech, shown in the step preview and counted in the report).
NO_INK = "u řádku není inkoust"
LESS_INK = "méně inkoustu než slov"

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
        smooth = inkgaps._square(inkgaps._square(raw, size, numpy.mean), size, numpy.mean)
        size = round(inkgaps.PAPER_WINDOW * line_px) | 1
        paper = inkgaps._square(inkgaps._square(smooth, size, numpy.max), size, numpy.min)
        self.page = inkgaps.InkPage(smooth, paper=paper)
        self.height, self.width = raw.shape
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
    {"box": [x0, y0, x1, y1] pixels, "estimated": None or the reason its box is estimated (NO_INK, LESS_INK),
    "x_height": the height of its line's core rows in pixels, None for an estimated box}."""
    hints = [_union(word["hint"] for word in line) for line in lines]
    placed = []
    for position, (line, hint) in enumerate(zip(lines, hints)):
        texts = [word["text"] for word in line]
        found = _place_line(ink, hint, texts, area, hints[:position] + hints[position + 1:])
        estimates = _estimated(ink, hint, texts)
        placed.append([{"box": box, "estimated": None, "x_height": found["x_height"]} if box is not None else
                       {"box": estimate, "estimated": found["reason"], "x_height": None}
                       for box, estimate in zip(found["boxes"], estimates)])
    return placed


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
    row, or to the thinnest row before the next line's core. None when there is no ink at the hint."""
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

    # Another line's core: a run of dense rows high enough to be a line (ascenders flicker over the threshold).
    others = numpy.zeros(len(profile), dtype=bool)
    for start, end in inkgaps.ink_runs(strong):
        if (start, end) != best and end - start >= MIN_CORE * height:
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
        return not inkgaps._continues_vertically(ink.page, top, bottom, left + start, left + end, height)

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

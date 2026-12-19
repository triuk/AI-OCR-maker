"""Verify candidate tables against the ink boxes (ADR 0009).

A table is a run of whole blocks in one article and region. Its rows hold cells of original
word ids. Only a clear vertical gutter shared by the rows can split columns. A wrapped event
can continue under the description, with the date and any trailing columns empty. Never
guess missing cells.
"""
from __future__ import annotations

from bisect import bisect
from collections.abc import Set
from statistics import median

from .pages import apply_rect, display_matrix, multiply, upright
from .regions import region_degrees


def cells(ids: list[str], boxes: dict[str, list[float]], leaders: set[str], *,
          bars: Set[str] = frozenset()) -> list[list[list[str]]] | None:
    """Group upright words by baseline and shared gaps. Reject an ambiguous grid as a whole."""
    if len(ids) < 4 or len(set(ids)) != len(ids) or any(i not in boxes for i in ids):
        return None
    height = median(boxes[i][3] - boxes[i][1] for i in ids)
    if height <= 0 or any(boxes[i][2] <= boxes[i][0] or boxes[i][3] <= boxes[i][1] for i in ids):
        return None

    # A gap between adjacent words on one line is insufficient. No word on any line may cross it.
    leaders = leaders | bars
    cuts = []
    right = edge = None
    narrow = set()
    for i in sorted(ids, key=lambda i: boxes[i][0]):
        left, _, end, _ = boxes[i]
        # A printed bar belongs to the left cell even when there is space on both sides.
        if right is not None and left > right and i not in bars:
            if left - right >= 0.9 * height:
                cuts.append((right + left) / 2)
            elif edge in leaders:
                # Only a bar or dotted leader on every row can justify a narrow gutter.
                narrow.add(len(cuts))
                cuts.append((right + left) / 2)
        if right is None or end > right:
            right, edge = end, i
    if not cuts:
        return None

    def centre(i):
        return (boxes[i][1] + boxes[i][3]) / 2

    lines = []
    for i in sorted(ids, key=centre):
        if not lines or centre(i) - centre(lines[-1][0]) > 0.6 * height:
            lines.append([])
        lines[-1].append(i)

    rows, starts = [], []
    for line in lines:
        row = [[] for _ in range(len(cuts) + 1)]
        for i in sorted(line, key=lambda i: boxes[i][0]):
            row[bisect(cuts, boxes[i][0])].append(i)
        if all(row):
            if any(row[col][-1] not in leaders for col in narrow):
                return None
            rows.append(row)
            starts.append([(boxes[cell[0]][0], boxes[cell[-1]][2]) for cell in row])
        elif (rows and row[1] and not row[0] and not any(row[2:])
              and abs(boxes[row[1][0]][0] - starts[-1][1][0]) <= height
              and centre(row[1][0]) - centre(rows[-1][1][-1]) <= 2 * height):
            rows[-1][1].extend(row[1])
        else:
            return None
    if len(rows) < 2:
        return None
    # Parallel prose columns can share baselines and a gutter too. Require at least one
    # compact key column (dates, names or amounts) before interleaving long texts.
    if all(median(map(len, column)) > 5 for column in zip(*rows)):
        return None
    # Every column must have a consistent left or right edge (amounts are often right-aligned).
    for column in zip(*starts):
        if min(max(edge) - min(edge) for edge in zip(*column)) > height:
            return None
    return rows


def verified(articles, layout, proposals, page, regions, words):
    """AI proposals map a block to its table's first block. Existing Layout tables stand alone."""
    blocks = {block["id"]: block for block in layout["blocks"]}
    frames = {}
    display = display_matrix(page)
    for region in regions:
        turn, _, _ = upright(apply_rect(display, region["bbox"]), region_degrees(region))
        frames[region["id"]] = multiply(display, turn)
    tables = []
    groups = {}
    for member, head in proposals.items():
        groups.setdefault(head, set()).add(member)
    for article in articles:
        if article["kind"] not in ("article", "ad"):
            continue
        sequence = article["blocks"]
        for pos, first in enumerate(sequence):
            block = blocks[first]
            if block["kind"] == "table":
                group = [first]
            elif proposals.get(first) == first:
                group = sequence[pos:pos + len(groups[first])]
                if set(group) != groups[first]:
                    continue
            else:
                continue
            region = block.get("region")
            if region not in frames or any(blocks[i].get("region") != region for i in group):
                continue
            ids = [w for i in group for line in blocks[i]["lines"] for w in line]
            boxes = {i: apply_rect(frames[region], words[i]["bbox"]) for i in ids if i in words}
            leaders = {i for i in boxes if words[i].get("text", "").endswith(("...", "…"))}
            bars = {i for i in boxes if words[i].get("text") == "|"}
            rows = cells(ids, boxes, leaders, bars=bars)
            if rows:
                tables.append({"blocks": group, "rows": rows})
    return tables


def in_reading_order(blocks, tables):
    """Replace verified runs once. Older saved orders have no tables and need no migration."""
    heads = {t["blocks"][0]: t for t in tables}
    tails = {i for t in tables for i in t["blocks"][1:]}
    for block in blocks:
        if block["id"] in heads:
            rows = heads[block["id"]]["rows"]
            yield {"id": block["id"], "kind": "table", "cells": rows,
                   "lines": [[i for cell in row for i in cell] for row in rows]}
        elif block["id"] not in tails:
            yield block

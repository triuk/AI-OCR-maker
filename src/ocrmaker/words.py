"""Recognised words: the format step "Čtení textu" (`ocr`) stores and every later step (layout, problems, export)
reads, whether Local OCR or an AI reading gave the text (project switch `ai_reading`, ADR 0007).

Under Local OCR the result (`steps/ocr/`) holds `ocr.json` ("method" is missing in results made before AI reading):

    {"method": "local_ocr",
     "engine": {"name": "tesseract", "version": "5.5.3", "language": "ces", "model": "tessdata_best e2aad9b98303"},
     "pages": [{"index": 0, "file": "pages/page-0001.json", "words": 85, "mean_confidence": 93.4}]}

and one page file per page, `pages/page-0001.json`:

    {"index": 0,
     "lines": [{                               # Tesseract's lines in its recognition order
        "id": "p1-l1",
        "bbox": [x0, y0, x1, y1],              # source page coordinates (see ocrmaker.pages)
        "baseline": [[x, y], [x, y]],          # start and end point, source page coordinates
        "block": 0, "paragraph": 0,            # Tesseract's block and paragraph numbers on the page (hints)
        "region": "p1-r1",                     # only on a page divided into layout regions (ocrmaker.regions):
                                               # the region the line was read in
        "words": [{
            "id": "p1-w1",                     # unique in the project, stable across later steps
            "text": "Obecní",                  # NFC; never whitespace only; "" only for an empty word box
            "bbox": [x0, y0, x1, y1],          # the word box, source page coordinates
            "confidence": 96.1,                # Tesseract's word confidence, 0-100
            "chars": [{"text": "O", "bbox": [...], "confidence": 99.6}, ...]}]}]}

Word and line boxes describe the page as displayed (text upright), mapped back into source page
coordinates, so on a page with /Rotate a word box is upright only after `pages.display_matrix`. Word order
within a line is left to right as displayed; the order of lines is Tesseract's and carries no meaning
beyond that (reading order is decided later). Whitespace-only boxes are dropped (ADR 0005).

On a page divided into layout regions (ADR 0006) each region is read on its own and every line names its region;
lines follow the regions' order, each region's lines in Tesseract's order, and no word lies outside a region. In
a turned region (orientation other than "0") "upright" and "left to right" refer to the region's text turned by
its orientation; the boxes are still the source page boxes of that text.

Empty word boxes: ink inside a line that no recognised word covers becomes a word with text "", confidence
0.0, no chars and an id `p<page>-e<n>` (ocrmaker.inkgaps), in its line at its place in display order. Every
consumer must accept them; the exporter skips them until a later step gives them text. `ocr.json` counts
them apart: a page's "words" and "mean_confidence" cover only Tesseract's readings, "empty_words" the rest.

AI reading (ocrmaker.aireading): every layout region's text comes from the reading model, its word boxes from ink
placement (ocrmaker.inkplacement); Local OCR still reads every region, and its page files are kept apart as
`local/pages/page-0001.json` (the measure of each region's words, never the text). `ocr.json`:

    {"method": "ai_reading", "reading": {"provider": "codex", "model": "gpt-6.1-terra", "effort": "high"},
     "engine": {...},                          # Local OCR's, as above
     "seconds": 75.3,                          # the step's wall-clock time
     "pages": [{"index": 0, "file": "pages/page-0001.json", "words": 84, "estimated": 1,
                "read": 1, "requests": 1,      # regions read in this run and the requests sent for them, with
                "request_seconds": 61.2, "tokens": 9120,  # their time summed and tokens (null when unknown)
                "reused": {"regions": 0, "requests": 0, "request_seconds": 0, "tokens": 0},  # regions taken over
                                               # without a request, with what their earlier requests had cost
                "local": {...}}]}              # Local OCR's page summary, as above

A page file under AI reading adds how each region was read, in the regions' order:

    {"index": 0, "method": "ai_reading",
     "regions": [{"id": "p1-r1", "bbox": [...], "method": "ai_reading", "crop": "crops/p1-r1.png",
                  "provider": "codex", "model": "gpt-6.1-terra", "effort": "high",
                  "attempts": 2,               # requests until an answer was valid and complete
                  "rejected": [{"attempt": 1, "reason": "incomplete", "words": 3,  # each earlier one, refused:
                                "seconds": 12.4, "usage": {...}}],  # malformed | not_json | incomplete (words:
                                                                    # the answer's, null otherwise)
                  "seconds": 61.2, "usage": {...},  # of every attempt; language.normalized_usage, null when unknown
                  "words": 84, "estimated": 1, "local_words": 83,  # local: Local OCR's confident words
                                                                    # (aireading.confident_words)
                  "key": "3f9a…",              # its stored reading's key (aireading.reading_key), null off the raster
                  "reused": false,             # true: taken from storage or shared with a preceding region
                  "shared_with": null}],       # first region id for the same crop in this run, if any
     "lines": [...]}

A reading taken from storage keeps the "seconds", "usage", "attempts" and "rejected" of the earlier run.
A page's "reused" sums them apart from this run's requests. For identical crops only the first region carries
these costs. Later regions name it in "shared_with" and have zero attempts, time and tokens. Older results
omit "shared_with". A region off the raster has
"attempts" 0, no crop and no words. Lines follow the regions' order, each region's lines the AI's order (top to
bottom as printed), with "block" and "paragraph" -1 and no "baseline". A word differs from Local OCR's:
"confidence" is null (never invented), there are no "chars", and it carries

    "inferred": false,                         # true: the AI did not see the word clearly (an inferred word)
    "x_height": 4.1,                           # its line's x-height (source page units) from the ink; Layout reads
                                               # it for the text size; absent with an estimated box
    "estimated": "no ink along the line",      # only when ink placement found no ink for it: the reason; its box
                                               # is its share of the line along the AI's boxes. No review item.

There are no empty word boxes under AI reading. `ai_read_regions` names a page's AI-read regions, where the local
problem signals and the read-through do not run.
"""
from __future__ import annotations

from collections.abc import Iterator

OCR_STEP = "ocr"
OCR_FILE = "ocr.json"
# How a page's text was read: by an AI per layout region, or by Local OCR.
AI_READING = "ai_reading"
LOCAL_OCR = "local_ocr"


def page_file(index: int) -> str:
    return f"pages/page-{index + 1:04d}.json"


def read_page(result, index: int) -> dict | None:
    """The recognised lines and words of one page (0-based index), or None for a page the result lacks."""
    name = page_file(index)
    return result.read_json(name) if result.exists(name) else None


def ai_read_regions(page: dict) -> set[str]:
    """The ids of a page file's layout regions an AI read."""
    return {region["id"] for region in page.get("regions") or () if region["method"] == AI_READING}


def page_words(page: dict) -> Iterator[dict]:
    """Every word of a page file, line by line."""
    for line in page["lines"]:
        yield from line["words"]

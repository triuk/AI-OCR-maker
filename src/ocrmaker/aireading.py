"""AI reading: an AI model reads one layout region's crop into lines and words, each word marked "inferred" when the
AI did not see it clearly (ADR 0007). The prompt, schema and parsing are the ones measured in the benchmark
(benchmark/JOURNAL.md, rounds 2026-11-14 to 2026-11-16); ADR 0001 (faithful transcription) binds the prompt.

The reading model is fixed here (READING) because only it was measured; it does not follow the project's AI
settings. A region's crop is cut from the working raster at full resolution and turned upright by the region's
orientation (`region_crop`); nothing outside the region is painted over. The answer gives every word an AI box in
crop pixels, which only points at the word's line: ink placement (`ocrmaker.inkplacement`) finds the real box.

An answer is parsed by `parse_reading`: an answer that does not have the schema's shape raises Malformed. A word text
holding spaces becomes several words sharing its box along x by their numbers of characters, an empty one gives no
word, and a line without words is dropped. Swapped box corners are put right; nothing else is repaired.

An answer is incomplete (`incomplete`, the INCOMPLETE rule) when it holds fewer than half as many words as Local OCR
read confidently in the region (`confident_words`: its words holding a letter or digit whose confidence reaches the
project's doubtful threshold `problem_doubtful_confidence`): the AI gave up part way. Local OCR's unsure words are
no measure: an emblem or outline letters in a masthead give it many of them, while the AI rightly reads a few
words there. When Local OCR read nothing confidently, every answer is complete. An invalid answer (not JSON, or
Malformed) and an incomplete one are no reading: the step asks again, up to ATTEMPTS requests for a region in all
(`ocrmaker.steps.ocr_step`).
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path

import numpy
import pymupdf

from .language import LanguageSession, normalized_usage
from .pages import Matrix, apply_rect, invert, multiply, upright
from .regions import region_degrees

# The measured reading: provider, model and reasoning effort, and the request purpose.
READING = {"provider": "codex", "model": "gpt-6.1-terra", "effort": "high"}
PURPOSE = "ai_reading_boxes"
# An answer with fewer words than this share of Local OCR's words in the region is incomplete.
INCOMPLETE = 0.5
# Requests for one region in a run before it counts as failed.
ATTEMPTS = 5

TEXT_INSTRUCTIONS = """\
You transcribe a piece of a scanned Czech printed periodical. The attached image is one layout region of a page \
(a column of an article, a heading, a table, an advertisement), cut from the scan and turned upright.

Transcribe all printed text in the image, faithfully:
- Line by line as printed, top to bottom: one entry of "lines" per printed line, its words from left to right. \
A table row is one line, read across its cells.
- A word is a run of printed characters between spaces, with its punctuation attached as printed ("dívat,", \
"(např.", "19.", "2000", "-"). A word's text never contains a space.
- Keep the line breaks as printed. A word hyphenated at the end of a line stays in two parts: the first part with \
its hyphen ends the line ("ten-"), the rest begins the next line ("tokrát"). Never join the parts.
- Copy exactly what is printed: diacritics, capitals, punctuation, digits and symbols such as & or %. Keep the \
publisher's own spelling and grammar errors, typos, old or unusual forms and missing diacritics. Never correct, \
modernise, complete or improve anything.
- Add nothing that is not printed, skip nothing and do not describe pictures. Text cut off by the image edge is \
transcribed as far as it is visible.
- Set "inferred" to true for every word you could not see clearly (blurred, faded, in a shadow, cut off, covered) \
and whose letters you completed or guessed from the context, even only in part. Set it to false only for a word \
you read from the image itself. When in doubt, mark the word inferred: a wrong word that is not marked is the \
worst outcome.
- A printed word you cannot make out at all still gets your best reading of its visible letters, marked inferred.
- An image without any text gets an empty "lines" list."""

INSTRUCTIONS = TEXT_INSTRUCTIONS + """
- Give every word its "bbox": [x0, y0, x1, y1], the rectangle that tightly encloses the word's printed ink \
together with its attached punctuation. Coordinates are pixels of the attached image at its full size: x from \
the left edge to the right, y from the top edge down, (x0, y0) the top left corner and (x1, y1) the bottom right \
one. The data below give the image's width and height in these pixels; every coordinate lies between 0 and them.
- A word marked inferred gets the box of the place where it is printed. Boxes of neighbouring words do not \
overlap, and the boxes of one line lie side by side at one height."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["lines"], "properties": {
    "lines": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["words"],
                                         "properties": {"words": {"type": "array", "items": {
                                             "type": "object", "additionalProperties": False,
                                             "required": ["text", "inferred", "bbox"],
                                             "properties": {"text": {"type": "string"},
                                                            "inferred": {"type": "boolean"},
                                                            "bbox": {"type": "array", "items": {"type": "number"},
                                                                     "minItems": 4, "maxItems": 4}}}}}}}}}


class Malformed(ValueError):
    """An answer that does not have the schema's shape; `usage` is what its request used (None when unknown)."""

    usage: dict | None = None


@dataclass
class Crop:
    """A region's crop: `pixels` (grey, text upright), `to_source` (crop pixels -> source page coordinates), and
    where it lies in the page raster turned by `degrees`: `box` (pixels of the turned raster) and `to_page`
    (turned raster pixels -> source page coordinates)."""
    pixels: numpy.ndarray
    to_source: Matrix
    degrees: int
    box: tuple[int, int, int, int]
    to_page: Matrix

    @property
    def size(self) -> tuple[int, int]:
        return self.pixels.shape[1], self.pixels.shape[0]

    def png(self) -> bytes:
        rows, columns = self.pixels.shape
        return pymupdf.Pixmap(pymupdf.csGRAY, columns, rows, self.pixels.tobytes(), 0).tobytes("png")


def turned(grey: numpy.ndarray, degrees: int) -> numpy.ndarray:
    """The page raster turned so that text of a region with this orientation is upright."""
    return numpy.rot90(grey, k=-degrees // 90)


def region_crop(grey: numpy.ndarray, raster: dict, region: dict) -> Crop:
    """The crop of a layout region from its page's working raster (`grey`, `raster` the page's raster entry), at
    full resolution and turned upright; an empty pixel array when the region lies off the raster."""
    height, width = grey.shape
    x0, y0, x1, y1 = apply_rect(raster["to_raster"], region["bbox"])
    x0, y0 = max(0, math.floor(x0)), max(0, math.floor(y0))
    x1, y1 = min(width, math.ceil(x1)), min(height, math.ceil(y1))
    x1, y1 = max(x0, x1), max(y0, y1)
    degrees = region_degrees(region)
    turn, _, _ = upright([0, 0, width, height], degrees)
    a, b, c, d = (round(value) for value in apply_rect(turn, [x0, y0, x1, y1]))
    pixels = numpy.ascontiguousarray(turned(grey, degrees)[b:d, a:c])
    # turned raster pixel -> working raster pixel -> source page coordinates
    to_page = multiply(invert(turn), raster["to_source"])
    return Crop(pixels=pixels, to_source=multiply([1, 0, 0, 1, a, b], to_page), degrees=degrees,
                box=(a, b, c, d), to_page=to_page)


# What a stored reading depends on besides the crop's pixels (`reading_key`): each request made on the crop, with its
# prompt, schema and model, and the form of the stored reading. A change to any of them makes every region be read
# again; the witness reading (slice 2) adds its own entry.
REQUESTS = {"reading": {"purpose": PURPOSE, "instructions": INSTRUCTIONS, "schema": SCHEMA, **READING}}
STORED_FORM = 3


def reading_key(crop: Crop, requests: dict | None = None) -> str:
    """The key a region's readings are stored under (`ocrmaker.step.StepCache`): a digest of the crop's pixels and
    the requests made on it (REQUESTS)."""
    digest = hashlib.sha256()
    digest.update(json.dumps({"form": STORED_FORM, "requests": REQUESTS if requests is None else requests,
                              "shape": list(crop.pixels.shape)}, sort_keys=True, ensure_ascii=False).encode())
    digest.update(crop.pixels.tobytes())
    return digest.hexdigest()


# How a layout region came out of this run. An empty crop lies off the raster.
READ, REUSED, FAILED, EMPTY = "read", "reused", "failed", "empty"


class ReadingPlan:
    """Keep layout order while sharing one reading per distinct crop, even if the reading fails.

    Only the first region of a key carries its attempts, including those of a stored reading. Later regions
    point to that region and use the same lines for ink placement. A failed reading fails all its regions.
    """

    def __init__(self):
        self._regions: dict[str, tuple[str | None, int]] = {}
        self._first: dict[str, str] = {}

    def add(self, region_id: str, key: str | None, local_words: int) -> bool:
        """Record a region and tell the reader whether to look up or request its reading."""
        self._regions[region_id] = (key, local_words)
        if key is None or key in self._first:
            return False
        self._first[key] = region_id
        return True

    def outcomes(self, readings: dict[str, dict]) -> dict[str, dict]:
        """Expand the completed readings by key into one outcome per layout region."""
        regions = {}
        for region_id, (key, local_words) in self._regions.items():
            if key is None:
                reading = {"outcome": EMPTY, "attempts": 0, "seconds": 0.0, "usage": None, "rejected": []}
            else:
                reading = readings[key]
                first = self._first[key]
                if first != region_id:
                    outcome = FAILED if reading["outcome"] == FAILED else REUSED
                    reading = {**reading, "shared_with": first, "outcome": outcome,
                               "attempts": 0, "seconds": 0.0, "usage": summed_usage([]), "rejected": []}
            regions[region_id] = {**reading, "local_words": local_words}
        return regions


def parse_reading(data) -> list[list[dict]]:
    """An answer (parsed JSON) as lines of words {"text", "inferred", "crop_box" (crop pixels, as answered)}."""
    try:
        lines = []
        for line in data["lines"]:
            words = []
            for word in line["words"]:
                box = word["bbox"]
                if not isinstance(word["text"], str) or not isinstance(word["inferred"], bool):
                    raise Malformed("a word without text or inferred mark")
                if not isinstance(box, list) or len(box) != 4 \
                        or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and v == v
                                   and abs(v) != math.inf for v in box):
                    raise Malformed(f"a word without a box of four numbers: {box!r}")
                x0, x1 = sorted((float(box[0]), float(box[2])))
                y0, y1 = sorted((float(box[1]), float(box[3])))
                parts = word["text"].split()
                letters, done = sum(len(part) for part in parts), 0
                for part in parts:
                    left = x0 + (x1 - x0) * done / letters
                    done += len(part)
                    words.append({"text": part, "inferred": word["inferred"],
                                  "crop_box": [left, y0, x0 + (x1 - x0) * done / letters, y1]})
            if words:
                lines.append(words)
        return lines
    except Malformed:
        raise
    except (ValueError, KeyError, TypeError) as exc:
        raise Malformed(f"not the answer form: {exc!r}") from exc


def read_region(language: LanguageSession, image: Path, size: tuple[int, int]) -> dict:
    """One region read by the reading model from its crop image (a PNG file of `size` pixels):
    {"lines" (parse_reading), "provider", "model", "effort", "usage", "seconds", "attempts"}.

    Raises LanguageError as the session does (an answer that is not JSON: INVALID_OUTPUT) and Malformed."""
    started = time.monotonic()
    answer = language.ask(INSTRUCTIONS, {"image_width": size[0], "image_height": size[1]}, schema=SCHEMA,
                          images=[image], purpose=PURPOSE, **READING)
    try:
        lines = parse_reading(answer.data)
    except Malformed as exc:
        exc.usage = answer.usage
        raise
    return {"lines": lines, "provider": answer.provider, "model": answer.model, "effort": READING["effort"],
            "usage": answer.usage, "seconds": round(time.monotonic() - started, 3), "attempts": 1}


def word_count(lines: list[list[dict]]) -> int:
    return sum(len(line) for line in lines)


def confident_words(local_lines: list[dict], region_id: str, threshold: float) -> int:
    """How many words Local OCR read confidently in a region: words holding a letter or digit whose confidence
    reaches `threshold` (the measure of the INCOMPLETE rule)."""
    return sum(1 for line in local_lines if line.get("region") == region_id for word in line["words"]
               if any(char.isalnum() for char in word["text"]) and (word.get("confidence") or 0) >= threshold)


def incomplete(lines: list[list[dict]], local_words: int) -> bool:
    """Whether a parsed answer holds fewer than INCOMPLETE of the words Local OCR read confidently in the region."""
    return word_count(lines) < INCOMPLETE * local_words


def summed_usage(usages) -> dict | None:
    """The usage of several requests together (zero for none); unknown (None) when any one's is."""
    usages = list(usages)
    if any(usage is None for usage in usages):
        return None
    summed = {}
    for name in ("input", "cached_input", "output", "reasoning"):
        values = [usage.get(name) for usage in usages]
        summed[name] = None if any(value is None for value in values) else sum(values)
    return normalized_usage(summed)

"""Step "Čtení textu": the text of every layout region of the prepared working rasters, read by an AI (project switch
`ai_reading`, ADR 0007) or by Local OCR (ADR 0006).

Local OCR reads each page first. Under AI reading it is only the measure of each region's words: its page files are kept
under `local/`. Every region's crop is handed to the reading model as soon as its page is read (`plan_page_regions`),
and the RegionReader reads up to the setting `ai_reading_parallel` regions at once (`aireading.read_region`) while
Local OCR goes on with the next pages. A region whose crop, prompt and model are unchanged (`aireading.reading_key`)
is taken over from the step's stored readings (`ctx.cache`, kept across runs) without a request; each new reading is
stored the moment it arrives. Once every region is read, its words are placed on the ink page by page
(`place_page_regions`, `inkplacement.place`). A region is never filled with Local OCR's text. A missing reading CLI
fails the step before any request. An invalid answer, or an incomplete one (fewer than half of Local OCR's words in
the region, `aireading.incomplete`), is asked again, up to `aireading.ATTEMPTS` requests per region; a region that
fails them all does not stop the others, and once they are read and stored the step pauses: it fails with a Czech
message naming each failed region and why, advising to run it again or split the region in Layout, and offers the
action READ_AGAIN (a run, which reads only what is not stored). A usage limit, login error, timeout or stop fails the
step at once, as in other AI steps, after the readings in flight have arrived and been stored. The forced fresh rerun
(`fresh_rerun`) empties the stored readings first. The result format, for both methods, is described in
`ocrmaker.words`.

Local OCR: Tesseract 5 reads every layout region into lines, words and chars.

A region is read like a page of its own (`recognise_page`). Tesseract's automatic page segmentation can drop an
isolated short line, typically a centred page number in the footer. So uncovered line-like ink in the page's top
and bottom bands (`inkgaps.uncovered_edge_lines`) is read again as a single text line, and what Tesseract reads
there with at least RECOVERED_CONFIDENCE becomes a line of its own. It also drops whole regions it takes for
pictures, typically text on a screened grey background and sometimes a headline; so the page is read once more
with every recognised line erased and the paper evened out (`inkgaps.cleared_page`), and the lines read there with
RECOVERED_CONFIDENCE are added too, unless they are much lower than the page's lines: erasing a neighbouring line
cuts off the tops or bottoms of letters Tesseract missed, and what is read in such a sliver is a guess (it stays
an unreadable word instead). Then words Tesseract merged over a narrow space ("19.2.2000" for "19. 2. 2000") are
cut at it (`inkgaps.split_narrow_spaces`), and the ink gap finder adds empty word boxes for ink inside lines no
word covers.

Each region is turned upright by its orientation (`recognise_regions`); ink outside every region is not read. The
page is also read whole, and what only that reading found inside an upright region is taken over (`with_page_words`).

The result format is described in `ocrmaker.words`; all geometry is in source page coordinates.
"""
from __future__ import annotations

import math
from collections import Counter
import tempfile
import threading
import time
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

import numpy
import pymupdf

from .. import aireading, inkgaps, inkplacement, tessdata, tesseract
from ..errors import StepError
from ..language import INVALID_OUTPUT, LanguageError
from ..pages import PREPARED_STEP, apply_rect, invert, multiply, read_pages, union, upright
from ..regions import divided_pages, region_degrees
from ..step import ReportSection, Step, StepContext, StepResult
from ..words import AI_READING, LOCAL_OCR, OCR_FILE, page_file, page_words, read_page
from ..wording import on_pages


# A line read again (in an edge band or on the cleared page) is kept when its words reach this mean confidence and hold a letter or
# digit; anything less is likely an ornament or a smudge, not text.
RECOVERED_CONFIDENCE = 50.0
# A line read on the cleared page is kept only when at least this share of the page's median line height.
RECOVERED_HEIGHT = 0.6
# The paper level of a region: this percentile of its grey values (most of a region is paper).
PAPER_PERCENTILE = 90
# Under AI reading, Local OCR's page files are kept here (the measure of each region's words, benchmark material).
LOCAL_DIR = "local/"
# A word of the whole page's reading is one the regions read too when their words cover this share of its box.
COVERED = 0.5
# A run of page words joins a region's line when the line spans this share of the run's height.
SAME_ROW = 0.5


def _with_lines(recognised: dict, found: list[list[dict]]) -> dict:
    """The page file with each word list in `found` that reads like text added as a line of its own."""
    lines = list(recognised["lines"])
    number = recognised["index"] + 1
    count = sum(len(line["words"]) for line in lines)
    for words in found:
        if not words or sum(word["confidence"] for word in words) / len(words) < RECOVERED_CONFIDENCE \
                or not any(char.isalnum() for word in words for char in word["text"]):
            continue
        words = [{**word, "id": f"p{number}-w{count + n}"} for n, word in enumerate(words, start=1)]
        count += len(words)
        boxes = [word["bbox"] for word in words]
        lines.append({"id": f"p{number}-l{len(lines) + 1}",
                      "bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes),
                               max(b[3] for b in boxes)],
                      "baseline": None, "block": -1, "paragraph": -1, "words": words})
    return {**recognised, "lines": lines}


def _recover_edge_lines(recognizer, recognised: dict, raster_path, raster: dict) -> dict:
    """The page file with the lines Tesseract dropped in the edge bands read again (see the module docstring)."""
    return _with_lines(recognised, [
        recognizer.recognize_line(raster_path, box, index=recognised["index"], dpi=sum(raster["dpi"]) / 2,
                                  to_source=raster["to_source"])
        for box in inkgaps.uncovered_edge_lines(recognised, raster_path, raster["to_raster"])])


def _recover_dropped_regions(recognizer, recognised: dict, raster_path, raster: dict) -> dict:
    """The page file with the lines read on the cleared page added (see the module docstring)."""
    again = recognizer.recognize_pixels(inkgaps.cleared_page(recognised, raster_path, raster["to_raster"]),
                                        index=recognised["index"], dpi=sum(raster["dpi"]) / 2,
                                        to_source=raster["to_source"])
    heights = sorted(line["bbox"][3] - line["bbox"][1] for line in recognised["lines"])
    least = RECOVERED_HEIGHT * heights[len(heights) // 2] if heights else 0
    return _with_lines(recognised, [line["words"] for line in again["lines"]
                                    if line["bbox"][3] - line["bbox"][1] >= least])


def recognise_page(recognizer, page: dict, raster_path) -> dict:
    """The page file of a whole prepared page: Tesseract's reading with the lines it dropped read again, narrow
    spaces split and empty word boxes added (see the module docstring)."""
    raster = page["raster"]
    recognised = recognizer.recognize(raster_path, index=page["index"], dpi=sum(raster["dpi"]) / 2,
                                      to_source=raster["to_source"])
    recognised = _recover_edge_lines(recognizer, recognised, raster_path, raster)
    recognised = _recover_dropped_regions(recognizer, recognised, raster_path, raster)
    recognised = inkgaps.split_narrow_spaces(recognised, raster_path, raster["to_raster"], raster["to_source"])
    return inkgaps.find_empty_words(recognised, raster_path, raster["to_raster"], raster["to_source"])


def recognise_regions(recognizer, page: dict, raster_path, layout_regions: list[dict], workdir: Path) -> dict:
    """The page file of a page divided into layout regions: each region read as a page of its own
    (`recognise_page`) on the working raster with everything outside the region painted over with paper, turned
    so that the region's text is upright, and mapped back to source page coordinates. The whole page stays the
    canvas because Tesseract reads a small crop of it worse (its page analysis depends on the image size). Ink
    that an earlier region already holds is painted over too, so every word is read in exactly one region, and ink
    outside every region is never read. Every line names its region; lines follow the regions' order."""
    raster = page["raster"]
    grey = inkgaps.load_grey(raster_path)
    height, width = grey.shape
    lines, taken = [], []
    for number, region in enumerate(layout_regions, start=1):
        x0, y0, x1, y1 = apply_rect(raster["to_raster"], region["bbox"])
        x0, y0 = max(0, math.floor(x0)), max(0, math.floor(y0))
        x1, y1 = min(width, math.ceil(x1)), min(height, math.ceil(y1))
        if x1 <= x0 or y1 <= y0:
            continue
        own = grey[y0:y1, x0:x1]
        paper = int(numpy.percentile(own, PAPER_PERCENTILE))
        canvas = numpy.full_like(grey, paper)
        canvas[y0:y1, x0:x1] = own
        for a0, b0, a1, b1 in taken:
            canvas[b0:b1, a0:a1] = paper
        taken.append((x0, y0, x1, y1))
        degrees = region_degrees(region)
        turn, _, _ = upright([0, 0, width, height], degrees)
        pixels = numpy.ascontiguousarray(numpy.rot90(canvas, k=-degrees // 90))
        # turned raster pixel -> working raster pixel -> source page coordinates
        to_source = multiply(invert(turn), raster["to_source"])
        path = workdir / f"region-{number}.png"
        rows, columns = pixels.shape
        pymupdf.Pixmap(pymupdf.csGRAY, columns, rows, pixels.tobytes(), 0).save(path)
        turned = {"index": page["index"], "raster": {**raster, "width": columns, "height": rows,
                                                    "to_source": to_source, "to_raster": invert(to_source)}}
        lines += [{**line, "region": region["id"]} for line in recognise_page(recognizer, turned, path)["lines"]]
    lines = with_page_words(lines, recognise_page(recognizer, page, raster_path), layout_regions)
    return {"index": page["index"], "lines": _numbered(page["index"], lines)}


def _overlap(a, b) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def with_page_words(lines: list[dict], whole: dict, layout_regions: list[dict]) -> list[dict]:
    """The regions' lines with the words and empty word boxes only the whole page's reading (`whole`, a page
    file) found: a region alone on its canvas must not read less than the page did. A page word is taken over
    when its centre lies in an upright region (the first in reading order; turned text the page reading cannot
    read) and the regions' words cover less than COVERED of its box. A run of such words from one page line
    joins the region's line on whose row it lies, or becomes a line of its own after the region's lines. The
    regions' empty word boxes count as covering too, so a page word under one is not taken."""
    read = [word["bbox"] for line in lines for word in line["words"]]
    by_region = {region["id"]: [line for line in lines if line["region"] == region["id"]]
                 for region in layout_regions}
    added = {region["id"]: [] for region in layout_regions}

    def home(box) -> str | None:
        x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        region = next((region for region in layout_regions if region["bbox"][0] <= x <= region["bbox"][2]
                       and region["bbox"][1] <= y <= region["bbox"][3]), None)
        return region["id"] if region is not None and region_degrees(region) == 0 else None

    for page_line in whole["lines"]:
        runs: list[tuple[str | None, list[dict]]] = []
        for word in page_line["words"]:
            box = word["bbox"]
            area = (box[2] - box[0]) * (box[3] - box[1])
            region = home(box)
            if region is None or area <= 0 or sum(_overlap(box, other) for other in read) >= COVERED * area:
                runs.append((None, []))  # a word in between ends the run
            elif runs and runs[-1][0] == region:
                runs[-1][1].append(word)
            else:
                runs.append((region, [word]))
        for region, words in runs:
            if region is None:
                continue
            top, bottom = min(w["bbox"][1] for w in words), max(w["bbox"][3] for w in words)
            rows = [(min(bottom, line["bbox"][3]) - max(top, line["bbox"][1]), position)
                    for position, line in enumerate(by_region[region])]
            shared, position = max(rows, default=(0, None))
            if position is not None and shared >= SAME_ROW * (bottom - top):
                line = by_region[region][position]
                joined = sorted(line["words"] + words, key=lambda w: w["bbox"][0])
                by_region[region][position] = {**line, "words": joined, "bbox": union(word["bbox"] for word in joined)}
            else:
                added[region].append({**page_line, "region": region, "words": words, "bbox": union(word["bbox"] for word in words),
                                      "baseline": None})
    return [line for region in layout_regions for line in by_region[region["id"]] + added[region["id"]]]


def _numbered(index: int, lines: list[dict]) -> list[dict]:
    """The lines with line, word and empty word ids numbered anew on the page (regions are read apart)."""
    number, words, empty = index + 1, 0, 0
    numbered = []
    for position, line in enumerate(lines, start=1):
        renamed = []
        for word in line["words"]:
            if word["text"]:
                words += 1
                renamed.append({**word, "id": f"p{number}-w{words}"})
            else:
                empty += 1
                renamed.append({**word, "id": f"p{number}-e{empty}"})
        numbered.append({**line, "id": f"p{number}-l{position}", "words": renamed})
    return numbered


def _local_summary(recognised: dict, name: str) -> dict:
    """Word count and mean confidence of Tesseract's readings on a page; empty word boxes are counted apart."""
    confidences = [word["confidence"] for word in page_words(recognised) if word["text"]]
    return {"index": recognised["index"], "file": name, "words": len(confidences),
            "empty_words": sum(1 for word in page_words(recognised) if not word["text"]),
            "mean_confidence": round(sum(confidences) / len(confidences), 2) if confidences else None}


def _tokens(usage: dict | None) -> int | None:
    """The tokens a request used (input and output; reasoning is part of output), None when unknown."""
    return usage["total"] if usage else None


@dataclass
class PlannedRegion:
    """A layout region under AI reading between its crop and its placement: its region record (see
    `ocrmaker.words`), the key of its stored reading (None for a crop off the raster, which is not read) and where
    its crop lies (`aireading.Crop` without the pixels)."""
    record: dict
    key: str | None
    size: tuple[int, int]
    degrees: int
    box: tuple[int, int, int, int]
    to_page: list[float]


class RegionFailed(Exception):
    """A region the AI did not read in `aireading.ATTEMPTS` requests; `reasons` say why each attempt was refused
    (Czech)."""

    def __init__(self, region_id: str, reasons: list[str]):
        super().__init__(f"{region_id}: {reasons[-1]}")
        self.region_id, self.reasons = region_id, reasons


class _Halted(Exception):
    """A request not sent because another region's request stopped the run (usage limit, login, timeout…)."""


class RegionReader:
    """The AI readings of a run's regions, at most `parallel` requests at once.

    `submit` takes a region over from the step's stored readings (`ctx.cache`, by the key of its crop, prompt and
    model) or hands its crop to the pool; a key already submitted in this run is read once. A worker asks for a
    region's reading again after an invalid or incomplete answer (`aireading.incomplete`), up to
    `aireading.ATTEMPTS` requests; the reading it keeps counts every attempt's time and tokens and why the earlier
    ones were refused. Each reading is stored the moment it is kept, in the worker that read it, so a failure of
    another region, a stop or a failed run loses no reading that arrived.

    `wait` (main thread only, as `ctx.progress` and `ctx.checkpoint` are) returns every key's reading. A region
    that failed every attempt does not stop the others: once all are read, `wait` pauses the step (a StepError
    naming each failed region and why, with the action READ_AGAIN). Any other error (usage limit, login, timeout,
    a stop) stops the run at once: requests not sent yet are dropped, those in flight finish (and are stored),
    and the error is raised as it is. Leaving the `with` block waits for every worker."""

    def __init__(self, ctx: StepContext, parallel: int):
        self.ctx = ctx
        self.stored: dict[str, dict] = {}  # taken over without a request
        self._futures: dict[str, Future] = {}
        self._halted = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=parallel, thread_name_prefix="ai-reading")

    def __enter__(self) -> "RegionReader":
        return self

    def __exit__(self, *exc) -> None:
        self._halted.set()
        self._pool.shutdown(wait=True, cancel_futures=True)

    def submit(self, key: str, region_id: str, image: Path, size: tuple[int, int], local_words: int) -> None:
        """Read a region (`local_words`: Local OCR's words in it, the measure of a complete answer)."""
        if key in self.stored or key in self._futures:
            return
        stored = self.ctx.cache.get(key)
        if stored is not None:
            self.stored[key] = stored
            return
        self._futures[key] = self._pool.submit(self._read, key, region_id, image, size, local_words)

    def _read(self, key: str, region_id: str, image: Path, size: tuple[int, int], local_words: int) -> dict:
        reasons, seconds, usages = [], 0.0, []
        for attempt in range(1, aireading.ATTEMPTS + 1):
            if self._halted.is_set():
                raise _Halted()
            started = time.monotonic()
            try:
                reading = aireading.read_region(self.ctx.language, image, size)
            except (aireading.Malformed, LanguageError) as exc:
                if isinstance(exc, LanguageError) and exc.code != INVALID_OUTPUT:
                    self._halted.set()
                    raise
                seconds += time.monotonic() - started
                usages.append(exc.usage)
                reason = MALFORMED if isinstance(exc, aireading.Malformed) else NOT_JSON
                detail = str(exc)
            except BaseException:
                self._halted.set()
                raise
            else:
                seconds += reading["seconds"]
                usages.append(reading["usage"])
                if not aireading.incomplete(reading["lines"], local_words):
                    reading.update(attempts=attempt, seconds=round(seconds, 3),
                                   usage=aireading.summed_usage(usages), rejected=reasons)
                    self.ctx.cache.put(key, reading)
                    return reading
                words = aireading.word_count(reading["lines"])
                reason = detail = (f"jen {words} z {local_words} {'slova' if local_words == 1 else 'slov'}, "
                                   f"která přečetlo lokální OCR")
            reasons.append(reason)
            self.ctx.record("ai_reading_rejected", region=region_id, attempt=attempt, reason=detail)
        raise RegionFailed(region_id, reasons)

    def wait(self) -> dict[str, dict]:
        total = len(self._futures)
        keys = {future: key for key, future in self._futures.items()}
        waiting, failed = set(keys), {}
        while waiting:
            self.ctx.checkpoint()
            self.ctx.progress(total - len(waiting), total, f"AI přečetla {total - len(waiting)} z {total} oblastí")
            done, waiting = wait(waiting, timeout=WAIT_SECONDS, return_when=FIRST_EXCEPTION)
            for future in done:
                exc = future.exception()
                if isinstance(exc, RegionFailed):
                    failed[keys[future]] = exc
                elif exc is not None and not isinstance(exc, _Halted):
                    for other in waiting:
                        other.cancel()
                    wait(waiting)
                    raise exc
        self.ctx.progress(total, total, f"AI přečetla {total} z {total} oblastí")
        if failed:
            raise _paused([failed[key] for key in self._futures if key in failed])
        return self.stored | {key: future.result() for key, future in self._futures.items()}


# How long the main thread waits for readings between two looks at a stop.
WAIT_SECONDS = 0.5
# Why an answer was refused (Czech, for the pause message).
MALFORMED = "odpověď v chybném tvaru"
NOT_JSON = "odpověď, která není platný JSON"
# The action a paused step offers: run again, which reads only the regions not stored yet.
READ_AGAIN = "read_failed_regions"


def _paused(failures: list[RegionFailed]) -> StepError:
    """The pause after regions the AI did not read: each named with why its last attempt was refused."""
    one = len(failures) == 1
    named = ", ".join(failure.region_id for failure in failures)
    why = (f"naposledy {failures[0].reasons[-1]}" if one else
           "; ".join(f"{failure.region_id} naposledy {failure.reasons[-1]}" for failure in failures))
    return StepError(
        f"AI nepřečetla {'celou oblast' if one else 'celé oblasti'} {named} ani na {aireading.ATTEMPTS} pokusů "
        f"({why}). Ostatní oblasti jsou přečtené a uložené. Spusťte krok znovu (přečte jen to, co chybí), nebo "
        f"{'oblast' if one else 'oblasti'} rozdělte v Rozvržení.", action=READ_AGAIN)


def plan_page_regions(ctx: StepContext, page: dict, grey: numpy.ndarray, layout_regions: list[dict], local: dict,
                      reader: RegionReader) -> list[PlannedRegion]:
    """Each layout region of a page with its crop written to the result (`crops/<region id>.png`) and handed to
    the reader. `local` is Local OCR's page file, the measure of each region's words."""
    planned = []
    for region in layout_regions:
        crop = aireading.region_crop(grey, page["raster"], region)
        name = f"crops/{region['id']}.png"
        local_words = sum(1 for line in local["lines"] if line.get("region") == region["id"]
                          for word in line["words"] if word["text"])
        record = {"id": region["id"], "bbox": region["bbox"], "method": AI_READING, "crop": name,
                  "local_words": local_words}
        key = None
        if crop.pixels.size:  # a crop off the raster has nothing to read
            key = aireading.reading_key(crop)
            ctx.output.write_bytes(name, crop.png())
            reader.submit(key, region["id"], ctx.output.path(name), crop.size, local_words)
        planned.append(PlannedRegion(record, key, crop.size, crop.degrees, crop.box, crop.to_page))
    return planned


def place_page_regions(page: dict, grey: numpy.ndarray, planned: list[PlannedRegion], readings: dict[str, dict],
                       taken: set[str]) -> dict:
    """The page file of a page whose layout regions an AI read: each region's reading (by its key in `readings`)
    with its words placed on the ink (`inkplacement.place`). A region is marked reused when its reading was not
    requested for it in this run: its key is in `taken` (stored before the run, or an earlier region's of the run;
    each region adds its own)."""
    dpi = sum(page["raster"]["dpi"]) / 2
    inks: dict[int, inkplacement.PageInk] = {}
    lines, records = [], []
    for region in planned:
        if region.key is None:
            records.append({**region.record, "crop": None, "words": 0, "estimated": 0, "seconds": 0.0, "usage": None,
                            "attempts": 0, "rejected": [], "provider": None, "model": None, "effort": None,
                            "key": None,
                            "reused": False})
            continue
        reading = readings[region.key]
        if region.degrees not in inks:
            inks[region.degrees] = inkplacement.PageInk(aireading.turned(grey, region.degrees), dpi)
        a, b = region.box[0], region.box[1]
        read = [[{"text": word["text"], "inferred": word["inferred"],
                  "hint": [word["crop_box"][0] + a, word["crop_box"][1] + b, word["crop_box"][2] + a,
                           word["crop_box"][3] + b]} for word in line] for line in reading["lines"]]
        placed = inkplacement.place(inks[region.degrees], list(region.box), read)
        to_page = region.to_page
        scale = math.sqrt(abs(to_page[0] * to_page[3] - to_page[1] * to_page[2]))
        estimated = 0
        for line, boxes in zip(read, placed):
            words = []
            for word, box in zip(line, boxes):
                words.append({"text": word["text"],
                              "bbox": [round(value, 2) for value in apply_rect(to_page, box["box"])],
                              "confidence": None, "inferred": word["inferred"]})
                if box["estimated"]:
                    words[-1]["estimated"] = box["estimated"]
                    estimated += 1
                else:
                    words[-1]["x_height"] = round(box["x_height"] * scale, 2)
            lines.append({"bbox": union(word["bbox"] for word in words), "block": -1, "paragraph": -1,
                          "region": region.record["id"], "words": words})
        reused = region.key in taken
        taken.add(region.key)
        records.append({**region.record, "words": sum(len(line) for line in read), "estimated": estimated,
                        **{key: reading[key] for key in ("provider", "model", "effort", "usage", "seconds",
                                                         "attempts", "rejected")},
                        "key": region.key, "reused": reused})
    return {"index": page["index"], "method": AI_READING, "regions": records,
            "lines": _numbered(page["index"], lines)}


class OcrStep(Step):
    id = "ocr"
    fresh_rerun = "Přečíst vše znovu"

    def run(self, ctx: StepContext) -> None:
        ai = bool(ctx.settings.get("ai_reading"))
        if ai:
            ctx.language.require(aireading.READING["provider"])
        pages = read_pages(ctx.result(PREPARED_STEP))
        language = ctx.settings["language"]
        try:
            model = tessdata.ensure_model(language)
        except tessdata.ModelError as exc:  # already a Czech message
            raise StepError(str(exc)) from exc
        summaries, empty, planned = [], [], []
        divided = divided_pages(ctx)
        with tesseract.Recognizer(model, language) as recognizer, tempfile.TemporaryDirectory() as workdir, \
                RegionReader(ctx, ctx.settings["ai_reading_parallel"]) as reader:
            for page in pages:
                ctx.checkpoint()
                number = page["index"] + 1
                ctx.progress(page["index"], len(pages), f"Stránka {number} z {len(pages)}")
                started = time.monotonic()
                raster = page["raster"]
                raster_path = ctx.result(raster["step"]).path(raster["file"])
                layout_regions = divided.get(page["index"], [])
                recognised = recognise_regions(recognizer, page, raster_path, layout_regions, Path(workdir))
                if ai:
                    # Local OCR is only the measure; the AI reads the regions meanwhile, placed once all are read.
                    ctx.output.write_json(LOCAL_DIR + page_file(page["index"]), recognised)
                    regions = plan_page_regions(ctx, page, aireading.load_raster(raster_path), layout_regions,
                                                recognised, reader)
                    local = _local_summary(recognised, LOCAL_DIR + page_file(page["index"]))
                    planned.append((page, raster_path, regions, local, time.monotonic() - started))
                    continue
                summary = _local_summary(recognised, page_file(page["index"]))
                self._write_page(ctx, recognised, summary, summaries, empty, time.monotonic() - started)
            ctx.progress(len(pages), len(pages), f"Stránka {len(pages)} z {len(pages)}")
            readings = reader.wait() if ai else {}
        taken = set(reader.stored)  # the keys whose reading no region of this run asked for
        for page, raster_path, regions, local, seconds in planned:
            ctx.checkpoint()
            started = time.monotonic()
            recognised = place_page_regions(page, aireading.load_raster(raster_path), regions, readings, taken)
            read = [region for region in recognised["regions"] if region["attempts"]]
            summary = {"index": page["index"], "file": page_file(page["index"]),
                       "words": sum(region["words"] for region in read),
                       "estimated": sum(region["estimated"] for region in read),
                       "reused": sum(1 for region in read if region["reused"]),
                       "reading_seconds": round(sum(region["seconds"] for region in read), 3),
                       "tokens": _sum_known(_tokens(region["usage"]) for region in read),
                       "local": local}
            self._write_page(ctx, recognised, summary, summaries, empty, seconds + time.monotonic() - started)
        engine = {"name": "tesseract", "version": tesseract.version(), "language": language,
                  "model": f"tessdata_best {tessdata.COMMIT[:12]}"}
        if ai:
            ctx.output.write_json(OCR_FILE, {"method": AI_READING, "reading": dict(aireading.READING),
                                             "engine": engine, "pages": summaries})
            if empty:
                ctx.warn(f"AI nepřečetla žádné slovo {on_pages(empty)}.")
            return
        ctx.output.write_json(OCR_FILE, {"method": LOCAL_OCR, "engine": engine, "pages": summaries})
        if empty:
            ctx.warn(f"Lokální OCR nerozpoznalo žádné slovo {on_pages(empty)}.")

    @staticmethod
    def _write_page(ctx: StepContext, recognised: dict, summary: dict, summaries: list, empty: list,
                    seconds: float) -> None:
        ctx.output.write_json(summary["file"], recognised)
        summaries.append(summary)
        if not summary["words"]:
            empty.append(recognised["index"] + 1)
        ctx.record("ocr_page", **summary, lines=len(recognised["lines"]), seconds=round(seconds, 3))

    def overlay(self, result: StepResult, page: int) -> dict | None:
        """Word boxes with text and confidence (None for an AI-read word), whether the AI inferred the word and the
        reason its box is estimated, in source page coordinates; under AI reading also how each region was read."""
        recognised = read_page(result, page)
        if recognised is None:
            return None
        overlay = {"method": recognised.get("method", LOCAL_OCR),
                   "words": [{key: word.get(key) for key in ("id", "text", "bbox", "confidence", "inferred",
                                                             "estimated")}
                             for word in page_words(recognised)],
                   "lines": [line["bbox"] for line in recognised["lines"]]}
        if "regions" in recognised:
            overlay["regions"] = [_region_report(region) for region in recognised["regions"]]
        return overlay

    def report(self, result: StepResult) -> ReportSection:
        """Under AI reading: how each region was read, with its words, estimated boxes, time and tokens, per page
        and for the document. Under Local OCR: word count and mean word confidence per page and for the document
        (weighted by words)."""
        recognised = result.read_json(OCR_FILE)
        if recognised.get("method") == AI_READING:
            return _ai_report(result, recognised)
        pages = [{"index": page["index"], "words": page["words"], "empty_words": page.get("empty_words", 0),
                  "mean_confidence": page["mean_confidence"]} for page in recognised["pages"]]
        words = sum(page["words"] for page in pages)
        mean = round(sum(page["words"] * page["mean_confidence"] for page in pages if page["words"]) / words, 2) \
            if words else None
        engine = recognised["engine"]
        empty = sum(page["empty_words"] for page in pages)
        summary = [f"{words} words on {len(pages)} pages, mean confidence {mean} "
                   f"({engine['name']} {engine['version']}, {engine['language']}); "
                   f"{empty} empty word boxes for ink without a reading.", ""]
        shown = pages
        if len(pages) > REPORTED_PAGES:  # pages without words first, then by rising confidence
            shown = sorted(pages, key=lambda page: (page["mean_confidence"] is not None,
                                                    page["mean_confidence"] or 0, page["index"]))
            shown = shown[:REPORTED_PAGES // 2]
            summary += [f"The {len(shown)} pages with the lowest mean confidence:", ""]
        summary += ["| Page | Words | Mean confidence |", "|---|---|---|"]
        for page in shown:
            confidence = "" if page["mean_confidence"] is None else page["mean_confidence"]
            summary.append(f"| {page['index'] + 1} | {page['words']} | {confidence} |")
        return ReportSection("Local OCR", {"engine": engine, "words": words, "empty_words": empty,
                                           "mean_confidence": mean, "pages": pages}, summary)


# Up to this many pages the summary lists each page; above it only the weakest half of this number.
REPORTED_PAGES = 20

METHODS = {AI_READING: "AI reading", LOCAL_OCR: "Local OCR"}


def _region_report(region: dict) -> dict:
    """How one region was read, as the preview and the report show it."""
    fields = ("id", "bbox", "method", "provider", "model", "effort", "attempts", "rejected", "words", "estimated",
              "local_words", "seconds", "reused")
    return {**{key: region.get(key) for key in fields}, "tokens": _tokens(region.get("usage"))}


def _sum_known(values) -> int | float | None:
    """The sum, None when any value is unknown."""
    values = list(values)
    return None if any(value is None for value in values) else sum(values)


def _ai_report(result: StepResult, recognised: dict) -> ReportSection:
    pages, reasons = [], Counter()
    for page in recognised["pages"]:
        stored = result.read_json(page["file"])
        regions = [_region_report(region) for region in stored["regions"]]
        why = Counter(word["estimated"] for word in page_words(stored) if word.get("estimated"))
        reasons.update(why)
        pages.append({"index": page["index"], "words": page["words"], "estimated": page["estimated"],
                      "reasons": dict(why), "seconds": page["reading_seconds"], "tokens": page["tokens"],
                      "reused": page.get("reused", 0),
                      "attempts": sum(region["attempts"] or 0 for region in regions), "regions": regions})
    reading, engine = recognised["reading"], recognised["engine"]
    words, estimated = sum(page["words"] for page in pages), sum(page["estimated"] for page in pages)
    seconds = round(sum(page["seconds"] for page in pages), 3)
    tokens = _sum_known(page["tokens"] for page in pages)
    reused = sum(page["reused"] for page in pages)
    attempts = sum(page["attempts"] for page in pages)
    again = [region for page in pages for region in page["regions"] if (region["attempts"] or 0) > 1]
    model = f"{reading['provider']} {reading['model']}, {reading['effort']}"
    why = f" ({', '.join(f'{count} {reason}' for reason, count in reasons.most_common())})" if reasons else ""
    summary = [f"{words} words on {len(pages)} pages, every layout region read by AI ({model}) in {seconds} s, "
               f"{'unknown' if tokens is None else tokens} tokens; {estimated} words with an estimated box{why}. "
               f"Local OCR ({engine['name']} {engine['version']}, {engine['language']}) read every region too, as "
               f"the measure of its words."
               + (f" {reused} regions were taken over from an earlier reading without a request (their time and "
                  f"tokens are those of that reading)." if reused else "")
               + (f" {len(again)} regions were asked again after an invalid or incomplete answer ({attempts} "
                  f"requests in all; time and tokens count every attempt)." if again else ""), ""]
    shown = pages
    if len(pages) > REPORTED_PAGES:  # the pages with the most estimated boxes
        shown = sorted(pages, key=lambda page: (-page["estimated"], page["index"]))[:REPORTED_PAGES // 2]
        summary += [f"The {len(shown)} pages with the most estimated boxes:", ""]
    summary += ["| Page | Region | Read by | Words | Estimated boxes | Seconds | Tokens | Attempts |",
                "|---|---|---|---|---|---|---|---|"]
    for page in shown:
        for region in page["regions"]:
            by = (f"{METHODS[region['method']]} ({region['provider']} {region['model']}, {region['effort']})"
                  if region["provider"] else METHODS[region["method"]]) + (", reused" if region["reused"] else "")
            summary.append(f"| {page['index'] + 1} | {region['id']} | {by} | {region['words']} | "
                           f"{region['estimated']} | {region['seconds']} | "
                           f"{'' if region['tokens'] is None else region['tokens']} | {region['attempts']} |")
    return ReportSection("AI reading", {"method": AI_READING, "reading": reading, "engine": engine, "words": words,
                                        "estimated": estimated, "seconds": seconds, "tokens": tokens,
                                        "attempts": attempts, "pages": pages}, summary)

STEP = OcrStep()

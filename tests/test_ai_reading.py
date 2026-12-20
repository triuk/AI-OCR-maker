"""Seam 1 with real Tesseract and printed pages: AI reading of every layout region to the OCR PDF (#37, ADR 0007),
its inferred words as problem spots through AI reconstruction and manual review (#38), regions read concurrently
and reused (#39), retried and paused (#40).

The reading model is scripted (purpose "ai_reading_boxes") by PrintedReading, which answers with the printed ground
truth of the region it is shown, with word boxes as imprecise as an AI's; ink placement has to find the real ones.
"""
from __future__ import annotations

import threading
import time

import numpy
import pymupdf
import pytest
from fastapi.testclient import TestClient

from fakes import SCRIPTED_USAGE, answer_spots, default_provider, run_and_export
from layout_pdfs import CROSSING, CROSSING_READING, printed_layout_words, printed_pdf
from conftest import TOKEN
from ocrmaker import aireading, inkgaps, regions, settings
from ocrmaker.api import create_api
from ocrmaker.codex import MISSING as CODEX_MISSING
from ocrmaker.codex import CodexProvider
from ocrmaker.language import USAGE_LIMIT, LanguageError
from ocrmaker.pages import PREPARED_STEP, apply_rect, invert, read_pages
from ocrmaker.steps import implementations
from ocrmaker.store import ProjectStore
from ocrmaker.workflow import Workflow
from pdfs import BINDING_TEXT, printed_text_pdf, printed_words
from ocrmaker.words import page_file
from test_api import upload
from test_reading_order import extracted_words, similarity, words_of
from test_region_ocr import SIDE
from test_regions import READING, grid, part

PURPOSE = "ai_reading_boxes"


class PrintedReading:
    """The scripted reading model: the printed words of the region it is shown, line by line, as an AI answers.

    Each word box is shifted right by `shift` of its width and made `grow` taller, as the AI's own boxes are too
    imprecise to use. inferred: printed words (texts) the AI marks as not seen clearly. extra: lines of (text, box in
    source page coordinates) read where nothing is printed. slip: a function making the answer into what the AI
    sent instead. The region is told from the crop's pixels.
    """

    def __init__(self, workflow: Workflow, printed, *, inferred=(), extra=(), shift: float = 0.25, grow: float = 0.3,
                 slip=None):
        self.workflow, self.printed = workflow, printed
        self.inferred, self.extra = set(inferred), list(extra)
        self.shift, self.grow = shift, grow
        self.slip = slip or (lambda answer: answer)
        self.project_id = None

    def _region(self, image: bytes):
        """(region, crop to source matrix) of the crop shown."""
        shown = pymupdf.Pixmap(image)
        shown = numpy.frombuffer(shown.samples, dtype=numpy.uint8).reshape(shown.height, shown.width)
        pages = read_pages(self.workflow.result(self.project_id, PREPARED_STEP))
        divided = self.workflow.result(self.project_id, "regions").read_json("regions.json")["pages"]
        for page, page_regions in zip(pages, divided):
            raster = page["raster"]
            grey = inkgaps.load_grey(self.workflow.result(self.project_id, raster["step"]).path(raster["file"]))
            for region in page_regions["regions"]:
                crop = aireading.region_crop(grey, raster, region)
                if crop.pixels.shape == shown.shape and numpy.array_equal(crop.pixels, shown):
                    return region, crop.to_source
        raise AssertionError("The crop shown is no region's crop.")

    def __call__(self, request):
        region, to_source = self._region(request.images[0])
        to_crop = invert(to_source)
        x0, y0, x1, y1 = region["bbox"]
        rows: dict[int, list] = {}  # the region's printed words by their line's bottom in the upright crop
        for text, box in self.printed:
            if x0 <= (box[0] + box[2]) / 2 <= x1 and y0 <= (box[1] + box[3]) / 2 <= y1:
                upright = apply_rect(to_crop, box)
                rows.setdefault(round(upright[3] / 4), []).append((text, box, upright))
        lines = [[(text, box) for text, box, _ in sorted(words, key=lambda word: word[2][0])]
                 for _, words in sorted(rows.items())]
        answer = []
        for words in lines + self.extra:
            answered = []
            for text, box in words:
                a, b, c, d = apply_rect(to_crop, box)
                width, height = c - a, d - b
                answered.append({"text": text, "inferred": text in self.inferred,
                                 "bbox": [round(a + self.shift * width, 1), round(b - self.grow * height / 2, 1),
                                          round(c + self.shift * width, 1), round(d + self.grow * height / 2, 1)]})
            answer.append({"words": answered})
        return self.slip({"lines": answer})


def ai_project(tmp_path, pdf, *, provider=None, printed=None, steps=None, settings=None, answer=None,
               **reading_options):
    """A project with AI reading on, its reading scripted by PrintedReading over `printed` (by default
    printed_words(BINDING_TEXT)); `answer(request, reading)` stands in for the reading when given. `steps` limits
    the workflow to these step ids; `settings` are the project's further settings."""
    provider = provider or default_provider()
    shipped = implementations()
    workflow = Workflow(ProjectStore(tmp_path / "library"), language=provider,
                        steps=None if steps is None else {step_id: shipped[step_id] for step_id in steps})
    project = workflow.create(pdf)
    workflow.update_settings(project["id"], {"ai_reading": True, **(settings or {})})
    reading = PrintedReading(workflow, printed or printed_words(BINDING_TEXT), **reading_options)
    reading.project_id = project["id"]
    provider.on(PURPOSE, reading if answer is None else lambda request: answer(request, reading))
    return workflow, project["id"], provider


@pytest.fixture(scope="module")
def binding_pdf(tmp_path_factory):
    return printed_text_pdf(tmp_path_factory.mktemp("ai-reading") / "zpravodaj-2000-05.pdf", BINDING_TEXT)


def exported_words(workflow, project_id) -> list[tuple[str, tuple]]:
    [output] = [item for item in workflow.outputs(project_id) if item["name"].endswith(".pdf")]
    with pymupdf.open(workflow.output(project_id, output["name"])) as document:
        return [(word[4], tuple(word[:4])) for word in document[0].get_text("words", sort=False)]


def on_ink(box, printed) -> bool:
    """Whether an exported word box lies on its printed word (whose box reaches from the font's ascender to its
    descender): its centre inside the printed box and nearly all of it on the printed box."""
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    shared = (max(0.0, min(box[2], printed[2]) - max(box[0], printed[0]))
              * max(0.0, min(box[3], printed[3]) - max(box[1], printed[1])))
    return (printed[0] <= x <= printed[2] and printed[1] <= y <= printed[3]
            and shared >= 0.85 * (box[2] - box[0]) * (box[3] - box[1]))


def step(project, step_id) -> dict:
    return next(entry for entry in project["steps"] if entry["id"] == step_id)


def test_the_ocr_pdf_holds_the_ai_reading_in_reading_order_with_word_boxes_on_the_printed_ink(tmp_path, binding_pdf):
    workflow, project_id, provider = ai_project(tmp_path, binding_pdf)

    project = run_and_export(workflow, project_id)

    assert step(project, "export")["state"] == "done"
    assert [record["findings"] for record in workflow.diagnostics(project_id, step(project, "export")["run_id"])
            if record["kind"] == "export_verification"] == [[]]
    printed = printed_words(BINDING_TEXT)
    exported = exported_words(workflow, project_id)
    assert [text for text, _ in exported] == [text for text, _ in printed]
    assert [text for (text, box), (_, ink) in zip(exported, printed) if not on_ink(box, ink)] == []
    [request] = provider.requests_for(PURPOSE)
    assert (request.model, request.effort) == ("gpt-6.1-terra", "high")


LOCAL = ("import", "prepare", "regions", "ocr")


def local_steps(tmp_path, provider):
    shipped = implementations()
    return Workflow(ProjectStore(tmp_path / "library"), language=provider,
                    steps={step_id: shipped[step_id] for step_id in LOCAL})


def test_with_the_switch_off_tesseract_reads_the_text_and_no_ai_reads_a_region(tmp_path, binding_pdf):
    provider = default_provider()
    workflow = local_steps(tmp_path, provider)
    project_id = workflow.create(binding_pdf, settings={"ai_reading": False})["id"]

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert provider.requests_for(PURPOSE) == []
    words = workflow.overlay(project_id, "ocr", 0)["words"]
    assert words and all(isinstance(word["confidence"], float) for word in words if word["text"])


def test_new_projects_read_with_ai_and_a_project_made_before_the_switch_keeps_local_ocr(
        tmp_path, binding_pdf, real_ai_reading, monkeypatch):
    monkeypatch.setitem(settings.DEFAULTS, "ai_reading", real_ai_reading)
    provider = default_provider()
    workflow = local_steps(tmp_path, provider)

    assert workflow.create(binding_pdf)["settings"]["ai_reading"] is True
    older = workflow.create(binding_pdf)["id"]
    workflow.store.mutate(older, lambda project: project["settings"].pop("ai_reading"))
    workflow.run(older)
    assert provider.requests_for(PURPOSE) == []


def test_the_switch_is_validated_and_offered_in_the_project_settings(client, source_pdf):
    project = upload(client, source_pdf).json()
    url = f"/api/projects/{project['id']}/settings"

    assert client.put(url, json={"ai_reading": True}).json()["settings"]["ai_reading"] is True
    refused = client.put(url, json={"ai_reading": "ano"})
    assert (refused.status_code, refused.json()["detail"]) == (422, "Přepínač musí být zapnuto, nebo vypnuto.")
    page = client.get("/").text + client.get("/app.js").text
    assert 'id="settingsAiReading"' in page and "ai_reading: $(\"settingsAiReading\").checked" in page


# A line the AI reads where nothing is printed: below the text, in the page's bottom margin.
UNPRINTED = [("Dodatek", (150.0, 566.0, 196.0, 578.0))]


@pytest.fixture(scope="module")
def unprinted(tmp_path_factory, binding_pdf):
    """A project whose AI reading has a word that ink placement cannot place, run and exported."""
    provider = default_provider().on("readthrough", {"words": [{"line": 1, "word": "Obecní", "reason": "Scripted."}]})
    workflow, project_id, provider = ai_project(tmp_path_factory.mktemp("unprinted"), binding_pdf, provider=provider,
                                                extra=[UNPRINTED])
    return workflow, project_id, run_and_export(workflow, project_id), provider


def test_a_word_without_ink_keeps_an_estimated_box_along_its_line_and_is_no_review_item(unprinted):
    workflow, project_id, project, _ = unprinted

    assert step(project, "export")["state"] == "done"
    exported = dict(exported_words(workflow, project_id))
    x0, y0, x1, y1 = UNPRINTED[0][1]
    box = exported["Dodatek"]
    width = x1 - x0  # the AI's own box, shifted by PrintedReading
    assert x0 <= box[0] < box[2] <= x1 + width / 2 and y0 - 10 <= box[1] < box[3] <= y1 + 10
    assert workflow.review_queue(project_id)["items"] == []


def test_no_local_problem_signal_or_read_through_spot_appears_on_an_ai_read_region(unprinted):
    # The page holds the planted doubtful readings "Rych4ald" and "Zbrdlíkov", which the local signals flag.
    workflow, project_id, _, provider = unprinted

    assert workflow.overlay(project_id, "problems", 0)["spots"] == []
    assert provider.requests_for("readthrough") == []


def test_the_preview_shows_how_each_region_was_read_and_which_word_boxes_are_estimated(unprinted):
    workflow, project_id, _, _ = unprinted

    overlay = workflow.overlay(project_id, "ocr", 0)

    assert [(word["text"], word["estimated"]) for word in overlay["words"] if word.get("estimated")] == [
        ("Dodatek", "no ink along the line")]  # English; the preview script shows it in Czech
    assert all(word["confidence"] is None for word in overlay["words"])
    [region] = overlay["regions"]
    assert (region["method"], region["model"], region["estimated"]) == ("ai_reading", "gpt-6.1-terra", 1)
    assert region["words"] == len(printed_words(BINDING_TEXT)) + 1 and region["seconds"] >= 0
    assert region["tokens"] == SCRIPTED_USAGE["input"] + SCRIPTED_USAGE["output"]


def test_the_report_names_how_each_region_was_read_with_its_time_tokens_and_estimated_boxes(unprinted):
    workflow, project_id, _, _ = unprinted

    ocr = workflow.report(project_id)["sections"]["ocr"]

    assert ocr["method"] == "ai_reading"
    [page] = ocr["pages"]
    tokens = SCRIPTED_USAGE["input"] + SCRIPTED_USAGE["output"]
    assert (page["words"], page["estimated"], page["tokens"]) == (len(printed_words(BINDING_TEXT)) + 1, 1, tokens)
    [region] = page["regions"]
    assert (region["id"], region["method"], region["model"], region["estimated"], region["tokens"]) == (
        "p1-r1", "ai_reading", "gpt-6.1-terra", 1, tokens)
    assert (ocr["words"], ocr["estimated"], ocr["tokens"]) == (page["words"], 1, tokens)
    summary = workflow.report_summary(project_id)
    assert "## AI reading" in summary
    assert f"| 1 | p1-r1 | AI reading (codex gpt-6.1-terra, high) | {page['words']} | 1 |" in summary
    assert "1 words with an estimated box (1 no ink along the line)" in summary
    assert "| Page | Regions | Reused | Words | Estimated boxes | Requests | Request seconds | Tokens |" in summary
    assert f"| 1 | 1 | 0 | {page['words']} | 1 | 1 | {page['request_seconds']} | {tokens} |" in summary


def test_a_missing_reading_cli_fails_the_step_with_a_czech_message_before_any_request(tmp_path, binding_pdf,
                                                                                        monkeypatch):
    monkeypatch.setenv("OCRMAKER_CODEX", str(tmp_path / "no-codex-here"))
    provider = default_provider()
    workflow = Workflow(ProjectStore(tmp_path / "library"), language={"claude": provider, "codex": CodexProvider()},
                        steps={step_id: implementations()[step_id] for step_id in LOCAL})
    project_id = workflow.create(binding_pdf, settings={"ai_reading": True})["id"]

    project = workflow.run(project_id)

    ocr = step(project, "ocr")
    assert (ocr["state"], ocr["message"]) == ("failed", CODEX_MISSING)
    assert [record for record in workflow.diagnostics(project_id, ocr["run_id"])
            if record["kind"] == "ai_request" and record["step"] == "ocr"] == []


def test_layout_finds_headings_by_size_and_the_articles_follow_the_regions_on_an_ai_reading(tmp_path):
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-05.pdf", [CROSSING])
    provider = default_provider().on(regions.PURPOSE, READING)
    workflow, project_id, _ = ai_project(tmp_path, pdf, provider=provider, printed=printed_layout_words(CROSSING))

    project = run_and_export(workflow, project_id)

    assert step(project, "export")["state"] == "done"
    page = workflow.result(project_id, "ocr").read_json(page_file(0))
    layout = workflow.result(project_id, "layout").read_json(page_file(0))
    texts = {word["id"]: word["text"] for line in page["lines"] for word in line["words"]}
    kinds = {texts[block["lines"][0][0]]: block["kind"] for block in layout["blocks"]}
    assert kinds == {"Oprava": "heading", "Obecní": "body", "Nové": "heading", "Knihovna": "body",
                     "Stavební": "body", "Čtenáři": "body"}
    words = extracted_words(workflow, project)
    assert similarity(words, words_of(CROSSING, CROSSING_READING)) > 0.95


def test_a_turned_region_is_read_upright_and_its_word_boxes_lie_on_the_printed_ink(tmp_path):
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-06.pdf", [SIDE])
    side = [round(392 * 1000 / 420) - 5, round(120 * 1000 / 595) - 5, round(410 * 1000 / 420) + 5,
            round(470 * 1000 / 595) + 5]
    answer = {"parts": [part("Oprava školy", grid("A-head", "A1")),
                        {"kind": "header", "title": "Zpravodaj", "regions": [{"box": side, "orientation": "90"}]}]}
    provider = default_provider().on(regions.PURPOSE, answer)
    printed = printed_layout_words(SIDE)
    workflow, project_id, _ = ai_project(tmp_path, pdf, provider=provider, printed=printed)

    project = run_and_export(workflow, project_id)

    assert step(project, "export")["state"] == "done"
    page = workflow.result(project_id, "ocr").read_json(page_file(0))
    turned = [word for line in page["lines"] if line["region"] == "p1-r2" for word in line["words"]]
    assert [word["text"] for word in turned] == SIDE[2].words
    ink = dict(printed[-len(SIDE[2].words):])
    assert [word["text"] for word in turned if not on_ink(word["bbox"], ink[word["text"]])] == []


def joined_first_words(answer):
    """The AI's slip: the first two words of the first line given as one word with a space, over both boxes."""
    words = answer["lines"][0]["words"]
    first, second = words[:2]
    joined = {"text": f"{first['text']} {second['text']}", "inferred": False,
              "bbox": [first["bbox"][0], first["bbox"][1], second["bbox"][2], second["bbox"][3]]}
    answer["lines"][0]["words"] = [joined, *words[2:]]
    return answer


def test_a_word_answered_with_a_space_becomes_two_words_each_on_its_ink(tmp_path, binding_pdf):
    workflow, project_id, _ = ai_project(tmp_path, binding_pdf, slip=joined_first_words)

    run_and_export(workflow, project_id)

    printed = printed_words(BINDING_TEXT)
    exported = exported_words(workflow, project_id)
    assert [text for text, _ in exported] == [text for text, _ in printed]
    assert [text for (text, box), (_, ink) in zip(exported[:2], printed) if not on_ink(box, ink)] == []


def test_the_number_of_concurrent_readings_is_validated_and_offered_in_the_project_settings(client, source_pdf):
    project = upload(client, source_pdf).json()
    url = f"/api/projects/{project['id']}/settings"

    assert project["settings"]["ai_reading_parallel"] == 4
    assert client.put(url, json={"ai_reading_parallel": 12}).json()["settings"]["ai_reading_parallel"] == 12
    assert client.put(url, json={"ai_reading_parallel": 1}).json()["settings"]["ai_reading_parallel"] == 1
    for wrong in (0, 13, 2.5, True, "4"):
        refused = client.put(url, json={"ai_reading_parallel": wrong})
        assert (refused.status_code, refused.json()["detail"]) == (
            422, "Souběžná AI čtení musí být celé číslo od 1 do 12."), wrong
    page = client.get("/").text + client.get("/app.js").text
    assert 'id="settingsAiParallel"' in page and 'ai_reading_parallel: Number($("settingsAiParallel").value)' in page
    assert client.get("/api/projects").json()["choices"]["ai_reading"] == {"model": "Codex gpt-6.1-terra",
                                                                           "max_parallel": 12}


def test_the_settings_dialog_of_a_project_made_before_the_ai_reading_settings_shows_their_effective_values(
        client, workflow, source_pdf):
    project_id = upload(client, source_pdf).json()["id"]
    workflow.store.mutate(project_id, lambda project: [project["settings"].pop(key)
                                                       for key in ("ai_reading", "ai_reading_parallel")])

    [shown] = client.get("/api/projects").json()["projects"]

    assert (shown["settings"]["ai_reading"], shown["settings"]["ai_reading_parallel"]) == (False, 4)
    assert client.get(f"/api/projects/{project_id}/settings").json()["ai_reading_parallel"] == 4
    # The dialog sends back what it shows; saving it unchanged succeeds.
    saved = client.put(f"/api/projects/{project_id}/settings", json=shown["settings"])
    assert saved.status_code == 200 and saved.json()["settings"]["ai_reading_parallel"] == 4


class InFlight:
    """A reading model that is slow to answer and counts the requests it answers at once."""

    def __init__(self, seconds: float = 0.4):
        self.seconds = seconds
        self.now = self.most = 0
        self._lock = threading.Lock()

    def __call__(self, request, reading):
        with self._lock:
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            time.sleep(self.seconds)
            return reading(request)
        finally:
            with self._lock:
                self.now -= 1


@pytest.fixture(scope="module")
def crossing_pdf(tmp_path_factory):
    """A page of four layout regions (two articles of two regions each)."""
    return printed_pdf(tmp_path_factory.mktemp("crossing") / "zpravodaj-2000-05.pdf", [CROSSING])


def crossing_project(tmp_path, pdf, **options):
    provider = default_provider().on(regions.PURPOSE, READING)
    return ai_project(tmp_path, pdf, provider=provider, printed=printed_layout_words(CROSSING), steps=LOCAL,
                      **options)


def test_with_the_setting_at_n_at_most_n_regions_are_read_at_once(tmp_path, crossing_pdf):
    in_flight = InFlight()
    workflow, project_id, provider = crossing_project(tmp_path, crossing_pdf, answer=in_flight,
                                                      settings={"ai_reading_parallel": 2})

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert len(provider.requests_for(PURPOSE)) == 4
    assert in_flight.most == 2


def test_the_report_tells_the_steps_wall_clock_time_apart_from_the_request_time_summed_over_parallel_requests(
        tmp_path, crossing_pdf):
    workflow, project_id, provider = crossing_project(tmp_path, crossing_pdf, answer=InFlight(),
                                                      settings={"ai_reading_parallel": 4})

    project = workflow.run(project_id)

    ocr = workflow.report(project_id)["sections"]["ocr"]
    assert ocr["requests"] == 4 and ocr["request_seconds"] >= 4 * 0.4
    assert 0 < ocr["step_seconds"] <= step(project, "ocr")["duration"]
    summary = workflow.report_summary(project_id)
    assert f"{ocr['request_seconds']} s of request time summed over parallel requests" in summary
    assert f"the step took {ocr['step_seconds']} s of wall-clock time" in summary


def read_words(workflow, project_id, page: int = 0) -> list[tuple]:
    """The words of the step's result for a page: text, box, inferred mark and the reason of an estimated box."""
    recognised = workflow.result(project_id, "ocr").read_json(page_file(page))
    return [(word["text"], word["bbox"], word["inferred"], word.get("estimated"))
            for line in recognised["lines"] for word in line["words"]]


def reused(workflow, project_id, page: int = 0) -> dict[str, bool]:
    return {region["id"]: region["reused"] for region in workflow.overlay(project_id, "ocr", page)["regions"]}


def test_a_rerun_with_unchanged_regions_sends_no_reading_request_and_gives_the_same_result(tmp_path, binding_pdf):
    workflow, project_id, provider = ai_project(tmp_path, binding_pdf, steps=LOCAL)
    workflow.run(project_id)
    first = read_words(workflow, project_id)

    project = workflow.rerun(project_id, "ocr")

    assert step(project, "ocr")["state"] == "done"
    assert len(provider.requests_for(PURPOSE)) == 1
    assert first and read_words(workflow, project_id) == first
    assert reused(workflow, project_id) == {"p1-r1": True}
    summary = workflow.report_summary(project_id)
    assert "| 1 | p1-r1 | AI reading (codex gpt-6.1-terra, high), reused |" in summary
    # This run spent nothing; what the reading it took over had spent is told apart.
    ocr = workflow.report(project_id)["sections"]["ocr"]
    tokens = SCRIPTED_USAGE["input"] + SCRIPTED_USAGE["output"]
    assert (ocr["requests"], ocr["request_seconds"], ocr["tokens"]) == (0, 0, 0)
    assert (ocr["reused"]["regions"], ocr["reused"]["requests"], ocr["reused"]["tokens"]) == (1, 1, tokens)
    assert ocr["reused"]["request_seconds"] >= 0
    assert "This run sent 0 reading requests" in summary
    assert "1 regions were taken over from earlier readings without a request" in summary


def test_after_a_change_to_one_pages_layout_only_its_changed_region_is_read_again(tmp_path):
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-05.pdf", [CROSSING, CROSSING])
    workflow, project_id, provider = crossing_project(tmp_path, pdf)
    workflow.run(project_id)
    before = len(provider.requests_for(PURPOSE))
    parts = workflow.layout(project_id)["pages"][1]["parts"]
    parts[1]["regions"][1]["box"] = [value + delta for value, delta in zip(parts[1]["regions"][1]["box"],
                                                                           (-10, -10, 10, 10))]
    workflow.edit_layout(project_id, 1, parts)

    project = workflow.approve_layout(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert len(provider.requests_for(PURPOSE)) == before + 1
    assert reused(workflow, project_id, 0) == {"p1-r1": True, "p1-r2": True, "p1-r3": True, "p1-r4": True}
    assert reused(workflow, project_id, 1) == {"p2-r1": True, "p2-r2": True, "p2-r3": True, "p2-r4": False}
    printed = [text for text, _ in printed_layout_words(CROSSING)]
    assert sorted(text for text, *_ in read_words(workflow, project_id, 1)) == sorted(printed)


def test_the_forced_fresh_reading_from_the_step_preview_reads_every_region_again(tmp_path, crossing_pdf):
    workflow, project_id, provider = crossing_project(tmp_path, crossing_pdf)
    workflow.run(project_id)
    first = read_words(workflow, project_id)
    with TestClient(create_api(workflow, token=TOKEN), headers={"X-Ocrmaker-Token": TOKEN}) as client:
        ocr = next(entry for entry in client.get("/api/projects").json()["projects"][0]["steps"]
                   if entry["id"] == "ocr")
        assert ocr["fresh_rerun"] == "Přečíst vše znovu"
        assert "data-fresh-rerun" in client.get("/app.js").text

        started = client.post(f"/api/projects/{project_id}/steps/ocr/rerun", json={"fresh": True})
        workflow.wait(project_id)

    assert started.status_code == 202
    assert step(workflow.get(project_id), "ocr")["state"] == "done"
    assert len(provider.requests_for(PURPOSE)) == 8
    assert set(reused(workflow, project_id).values()) == {False}
    assert read_words(workflow, project_id) == first
    workflow.rerun(project_id, "ocr")
    assert len(provider.requests_for(PURPOSE)) == 8


def first_line(answer):
    """An answer that broke off early: only its first line."""
    return {"lines": answer["lines"][:1]}


def shouted(answer):
    """The answer with every word in capitals, which tells its text from any other reading's."""
    for line in answer["lines"]:
        for word in line["words"]:
            word["text"] = word["text"].upper()
    return answer


def test_an_incomplete_answer_is_read_again_and_the_complete_one_is_the_reading_after_two_attempts(
        tmp_path, binding_pdf):
    answers = iter([first_line, shouted])
    workflow, project_id, provider = ai_project(tmp_path, binding_pdf, steps=LOCAL,
                                                answer=lambda request, reading: next(answers)(reading(request)))

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert len(provider.requests_for(PURPOSE)) == 2
    assert [text for text, *_ in read_words(workflow, project_id)] == [
        text.upper() for text, _ in printed_words(BINDING_TEXT)]
    [region] = workflow.overlay(project_id, "ocr", 0)["regions"]
    assert region["attempts"] == 2
    assert region["tokens"] == 2 * (SCRIPTED_USAGE["input"] + SCRIPTED_USAGE["output"])
    [row] = [line for line in workflow.report_summary(project_id).splitlines() if line.startswith("| 1 | p1-r1 |")]
    assert row.endswith(" | 2 |")  # the last column: attempts
    assert workflow.report(project_id)["sections"]["ocr"]["pages"][0]["regions"][0]["attempts"] == 2


def test_the_incomplete_rule_counts_only_the_words_local_ocr_read_confidently(tmp_path, binding_pdf):
    # A masthead's emblem and outline letters give Local OCR many words it is unsure of; they are no measure of
    # a complete answer. With the doubtful threshold above every word's confidence, Local OCR read nothing
    # confidently, and the AI's first line is a complete answer.
    workflow, project_id, provider = ai_project(tmp_path, binding_pdf, steps=LOCAL,
                                                settings={"problem_doubtful_confidence": 100.0},
                                                answer=lambda request, reading: first_line(reading(request)))

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert len(provider.requests_for(PURPOSE)) == 1


def test_a_word_of_no_letter_or_digit_is_no_word_local_ocr_read():
    lines = [{"region": "p1-r1", "words": [{"text": "ZPRAVODAJ", "confidence": 96.0},
                                           {"text": "—", "confidence": 86.0},
                                           {"text": "(SFLVAVAD", "confidence": 0.0},
                                           {"text": "2000", "confidence": 88.0}]},
             {"region": "p1-r2", "words": [{"text": "Obecní", "confidence": 95.0}]}]

    assert aireading.confident_words(lines, "p1-r1", 70.0) == 2


@pytest.mark.parametrize("invalid", ["Tady je text oblasti.", {"lines": [{"words": [{"text": "Obecní"}]}]}],
                         ids=["not json", "not the reading form"])
def test_an_invalid_answer_is_read_again(tmp_path, binding_pdf, invalid):
    answers = iter([lambda request, reading: invalid, lambda request, reading: reading(request)])
    workflow, project_id, provider = ai_project(tmp_path, binding_pdf, steps=LOCAL,
                                                answer=lambda request, reading: next(answers)(request, reading))

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert [text for text, *_ in read_words(workflow, project_id)] == [text for text, _ in printed_words(BINDING_TEXT)]
    assert workflow.overlay(project_id, "ocr", 0)["regions"][0]["attempts"] == 2


class Asked:
    """The reading model of the crossing page that records which region each request showed and lets
    `answer(region id, reading of the request)` stand in for the reading."""

    def __init__(self, answer=None):
        self.regions: list[str] = []
        self.answer = answer or (lambda region, reading: reading)
        self._lock = threading.Lock()

    def __call__(self, request, reading):
        region, _ = reading._region(request.images[0])
        with self._lock:
            self.regions.append(region["id"])
        return self.answer(region["id"], reading(request))

    def counts(self) -> dict[str, int]:
        return {region: self.regions.count(region) for region in sorted(set(self.regions))}


def test_five_incomplete_answers_pause_the_step_naming_the_region_and_a_rerun_reads_only_that_region(
        tmp_path, crossing_pdf):
    broken = {"p1-r2"}
    asked = Asked(lambda region, reading: first_line(reading) if region in broken else reading)
    workflow, project_id, provider = crossing_project(tmp_path, crossing_pdf, answer=asked)

    project = workflow.run(project_id)

    ocr = step(project, "ocr")
    assert ocr["state"] == "failed"
    assert asked.counts() == {"p1-r1": 1, "p1-r2": 5, "p1-r3": 1, "p1-r4": 1}
    assert ocr["message"].startswith("AI nepřečetla celou oblast p1-r2 ani na 5 pokusů")
    assert "Rozvržení" in ocr["message"] and "Spusťte krok znovu" in ocr["message"]
    assert ocr["action"] == "read_failed_regions"
    with TestClient(create_api(workflow, token=TOKEN), headers={"X-Ocrmaker-Token": TOKEN}) as client:
        assert "read_failed_regions" in client.get("/app.js").text
    assert workflow.overlay(project_id, "ocr", 0) is None  # neither Local OCR's text nor a partial reading
    assert "p1-r2" in workflow.report_summary(project_id)
    broken.clear()

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert asked.counts() == {"p1-r1": 1, "p1-r2": 6, "p1-r3": 1, "p1-r4": 1}
    assert reused(workflow, project_id) == {"p1-r1": True, "p1-r2": False, "p1-r3": True, "p1-r4": True}
    printed = [text for text, _ in printed_layout_words(CROSSING)]
    assert sorted(text for text, *_ in read_words(workflow, project_id)) == sorted(printed)


def test_identical_pages_share_the_requests_but_keep_every_region_on_pause_and_retry(tmp_path):
    pdf = printed_pdf(tmp_path / "repeated.pdf", [CROSSING, CROSSING])
    broken = {"p1-r2"}
    asked = Asked(lambda region, reading: first_line(reading) if region in broken else reading)
    workflow, project_id, provider = crossing_project(tmp_path, pdf, answer=asked)
    ids = [f"p{page}-r{region}" for page in (1, 2) for region in range(1, 5)]
    tokens = SCRIPTED_USAGE["input"] + SCRIPTED_USAGE["output"]

    project = workflow.run(project_id)

    assert "p1-r2, p2-r2" in step(project, "ocr")["message"]
    paused = workflow.report(project_id)["sections"]["ocr"]
    assert [row["region"] for row in paused["regions"]] == ids
    assert [row["region"] for row in paused["regions"] if row["outcome"] == "failed"] == ["p1-r2", "p2-r2"]
    assert [row["shared_with"] for row in paused["regions"][4:]] == ids[:4]
    assert paused["requests"] == len(provider.requests_for(PURPOSE)) == 8
    assert paused["tokens"] == 8 * tokens
    assert paused["request_seconds"] == round(sum(row["seconds"] for row in paused["regions"][:4]), 3)
    assert sum(len(row["rejected"]) for row in paused["regions"]) == 5

    broken.clear()
    workflow.run(project_id)

    assert asked.counts() == {"p1-r1": 1, "p1-r2": 6, "p1-r3": 1, "p1-r4": 1}
    complete = workflow.report(project_id)["sections"]["ocr"]
    rows = [row for page in complete["pages"] for row in page["regions"]]
    assert [row["id"] for row in rows] == ids
    assert [row["shared_with"] for row in rows[4:]] == ids[:4]
    assert (complete["requests"], complete["tokens"]) == (1, tokens)
    assert (complete["reused"]["requests"], complete["reused"]["tokens"]) == (3, 3 * tokens)
    assert sum(row["attempts"] for row in rows) == 4
    assert read_words(workflow, project_id, 0) == read_words(workflow, project_id, 1)


def test_the_report_of_a_paused_run_shows_the_regions_read_and_every_refused_attempt_of_a_failed_region(
        tmp_path, crossing_pdf):
    asked = Asked(lambda region, reading: first_line(reading) if region == "p1-r2" else reading)
    workflow, project_id, provider = crossing_project(tmp_path, crossing_pdf, answer=asked)

    workflow.run(project_id)

    ocr = workflow.report(project_id)["sections"]["ocr"]
    tokens = SCRIPTED_USAGE["input"] + SCRIPTED_USAGE["output"]
    assert (ocr["method"], ocr["paused"]) == ("ai_reading", True)
    assert {region["region"]: (region["outcome"], region["attempts"], region["tokens"])
            for region in ocr["regions"]} == {"p1-r1": ("read", 1, tokens), "p1-r2": ("failed", 5, 5 * tokens),
                                              "p1-r3": ("read", 1, tokens), "p1-r4": ("read", 1, tokens)}
    [failed] = [region for region in ocr["regions"] if region["outcome"] == "failed"]
    assert [(refusal["attempt"], refusal["reason"], refusal["tokens"]) for refusal in failed["rejected"]] == [
        (attempt, "incomplete", tokens) for attempt in range(1, 6)]
    assert all(refusal["seconds"] >= 0 for refusal in failed["rejected"])
    summary = workflow.report_summary(project_id)
    rows = [line for line in summary.splitlines() if line.startswith("| p1-r2 | ")]
    assert len(rows) == 6  # the region's row and one row per refused attempt
    assert all("words Local OCR read" in row for row in rows[1:])
    run_id = step(workflow.get(project_id), "ocr")["run_id"]
    rejected = [record for record in workflow.diagnostics(project_id, run_id) if record["kind"] == "ai_reading_rejected"]
    assert {(record["region"], record["reason"]) for record in rejected} == {("p1-r2", "incomplete")}
    # English, as the report and diagnostics are; only the step's message to the person is Czech
    assert "jen " not in summary.split("## AI reading")[1] and not any("jen " in str(record) for record in rejected)


def test_a_usage_limit_fails_the_step_at_once_and_a_new_run_does_not_read_the_stored_regions_again(
        tmp_path, crossing_pdf):
    limited = LanguageError("Byl vyčerpán limit použití AI. Zkuste to později.", code=USAGE_LIMIT)
    broken = {"p1-r2"}

    def answer(region, reading):
        if region in broken:
            raise limited
        return reading
    asked = Asked(answer)
    workflow, project_id, provider = crossing_project(tmp_path, crossing_pdf, answer=asked,
                                                      settings={"ai_reading_parallel": 1})

    project = workflow.run(project_id)

    assert (step(project, "ocr")["state"], step(project, "ocr")["message"]) == ("failed", str(limited))
    assert asked.counts() == {"p1-r1": 1, "p1-r2": 1}  # not retried; the regions not asked yet are not sent
    broken.clear()

    project = workflow.run(project_id)

    assert step(project, "ocr")["state"] == "done"
    assert asked.counts() == {"p1-r1": 1, "p1-r2": 2, "p1-r3": 1, "p1-r4": 1}
    assert reused(workflow, project_id) == {"p1-r1": True, "p1-r2": False, "p1-r3": False, "p1-r4": False}


# Inferred words (#38): the AI marks two planted words as not seen clearly. Reconstruction reads the first in the print
# confidently as SETTLED_AS; it is not sure of the second, which stays unresolved.
SETTLED, SETTLED_AS, DOUBTED = "Rych4ald", "Rychvald", "Zbrdlíkov"


def reconstruct_inferred(request):
    """Reconstruction reads SETTLED as SETTLED_AS and DOUBTED unsurely; any other spot as read."""
    readings = {spot["id"]: {"text": SETTLED_AS} if spot["reading"] == SETTLED else {"text": DOUBTED, "confidence": 40}
                for spot in request.data["spots"] if spot["reading"] in (SETTLED, DOUBTED)}
    return answer_spots(readings)(request)


@pytest.fixture(scope="module")
def inferred(tmp_path_factory, binding_pdf):
    """A project whose AI reading marks SETTLED and DOUBTED as inferred, run and exported."""
    provider = default_provider().on("reconstruction", reconstruct_inferred)
    workflow, project_id, provider = ai_project(tmp_path_factory.mktemp("inferred"), binding_pdf, provider=provider,
                                                inferred=(SETTLED, DOUBTED))
    return workflow, project_id, run_and_export(workflow, project_id), provider


def test_every_inferred_word_and_no_other_word_is_a_doubtful_reading_the_ai_did_not_see_clearly(inferred):
    workflow, project_id, _, _ = inferred

    spots = workflow.overlay(project_id, "problems", 0)["spots"]

    assert [(spot["text"], spot["kind"], spot["signals"], spot["confidence"]) for spot in spots] == [
        (SETTLED, "doubtful", ["inferred"], None), (DOUBTED, "doubtful", ["inferred"], None)]


def test_reconstruction_reads_an_inferred_word_in_the_print_and_its_accepted_reading_is_exported(inferred):
    workflow, project_id, project, provider = inferred

    [request] = provider.requests_for("reconstruction")
    assert [(spot["reading"], spot["kind"], spot["signals"], spot["confidence"]) for spot in request.data["spots"]] == [
        (SETTLED, "doubtful", ["inferred"], None), (DOUBTED, "doubtful", ["inferred"], None)]
    assert "local OCR" not in request.instructions and "local reading" not in request.instructions
    assert "AI reading" in request.instructions and "signal inferred" in request.instructions
    assert "Read letter by letter" in request.instructions  # ADR 0001's rules stay
    assert step(project, "export")["state"] == "done"
    exported = [text for text, _ in exported_words(workflow, project_id)]
    assert exported == [SETTLED_AS if text == SETTLED else text for text, _ in printed_words(BINDING_TEXT)]


def test_an_unresolved_inferred_word_keeps_the_ai_reading_in_the_export_and_is_listed_in_manual_review(inferred):
    workflow, project_id, _, _ = inferred

    assert DOUBTED in [text for text, _ in exported_words(workflow, project_id)]
    [markdown] = [item["name"] for item in workflow.outputs(project_id) if item["name"].endswith(".md")]
    article = workflow.output(project_id, markdown).read_text(encoding="utf-8")
    assert f"malíř {DOUBTED} se" in article and f"obci {SETTLED_AS} přijede" in article
    [item] = workflow.review_queue(project_id)["items"]
    assert (item["kind"], item["text"], item["hint"], item["reason"]) == ("doubtful", DOUBTED, DOUBTED,
                                                                          "low_confidence")
    assert (item["signals"], item["method"]) == (["inferred"], "ai_reading")


def test_the_web_lookup_of_an_ai_read_page_names_the_ai_reading_as_the_spots_reading(inferred):
    _, _, _, provider = inferred

    [request] = provider.requests_for("lookup")

    assert "For each spot you get its ids, the AI reading," in request.instructions
    assert "local" not in request.instructions


def test_manual_review_says_an_ai_read_word_comes_from_the_ai_reading(inferred):
    workflow, project_id, _, _ = inferred

    view = workflow.review_page(project_id, 0)

    origins = {word["text"]: word["origin"] for article in view["articles"] for block in article["blocks"]
               for line in block["lines"] for word in line}
    assert (origins["Obecní"], origins[SETTLED_AS], origins[DOUBTED]) == ("ai_reading", "ai", "doubtful")
    assert "ocr" not in origins.values()

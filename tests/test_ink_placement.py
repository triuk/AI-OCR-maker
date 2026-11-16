"""Seam 1 with real Tesseract and printed pages: ink placement of an AI reading on screened and dark backgrounds
(#41, ADR 0007).

The reading model is scripted by test_ai_reading.PrintedReading (the printed ground truth with an AI's imprecise
boxes); the steps run up to the OCR step, whose page file holds the placed word boxes.
"""
from __future__ import annotations

from dataclasses import dataclass

import pytest

from fakes import default_provider
from layout_pdfs import Print, Shadow, printed_layout_words, printed_pdf
from ocrmaker import inkplacement
from ocrmaker.steps import implementations
from ocrmaker.store import ProjectStore
from ocrmaker.words import page_file
from ocrmaker.workflow import Workflow
from test_ai_reading import LOCAL, PURPOSE, PrintedReading, on_ink, step

PLAIN = Print("plain", (36, 40, 384, 110),
              "Obecní zastupitelstvo schválilo na svém zasedání rozpočet na příští rok. Největší část peněz "
              "půjde na opravu školy a chodníků v centru obce.")
# A notice on a screen of grey dots inking two thirds of it (a scan blurs a screen's dots into grey)
NOTICE = Print("notice", (36, 150, 384, 220),
               "Upozornění: sběr nebezpečného odpadu proběhne v sobotu od osmi do dvanácti hodin na parkovišti "
               "u obecního úřadu.", shade=True, dots=(0.45, 0.5))
IMPRINT = Print("imprint", (36, 260, 384, 300),
                "Rychvaldský zpravodaj vydává obec Rychvald, náklad 1200 výtisků.", inverse=True)
# A word the AI reads on the dark band under the imprint's line, where nothing is printed
ON_THE_BAND = [("Dodatek", (250.0, 284.0, 300.0, 296.0))]


@dataclass
class Placed:
    workflow: Workflow
    project_id: str
    words: dict[str, list]  # per printed item key: (text, box, printed box, estimated reason); "extra": the rest


def placed(tmp_path, items, *, provider=None, **reading_options) -> Placed:
    """The steps up to the OCR step on a printed page of `items`, the reading scripted from its ground truth."""
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-07.pdf", [items])
    provider = provider or default_provider()
    workflow = Workflow(ProjectStore(tmp_path / "library"), language=provider,
                        steps={step_id: implementations()[step_id] for step_id in LOCAL})
    project_id = workflow.create(pdf, settings={"ai_reading": True})["id"]
    printed = printed_layout_words(items)
    reading = PrintedReading(workflow, printed, **reading_options)
    reading.project_id = project_id
    provider.on(PURPOSE, reading)
    project = workflow.run(project_id)
    assert step(project, "ocr")["state"] == "done"
    page = workflow.result(project_id, "ocr").read_json(page_file(0))
    found = [word for line in page["lines"] for word in line["words"]]
    assert [word["text"] for word in found[:len(printed)]] == [text for text, _ in printed]
    keys = [item.key for item in items for _ in item.words]
    words: dict[str, list] = {"extra": [(word["text"], word["bbox"], None, word.get("estimated"))
                                        for word in found[len(printed):]]}
    for key, word, (_, ink) in zip(keys, found, printed):
        words.setdefault(key, []).append((word["text"], word["bbox"], ink, word.get("estimated")))
    return Placed(workflow, project_id, words)


def off_ink(words) -> list[str]:
    return [text for text, box, ink, _ in words if not on_ink(box, ink)]


def estimated(words) -> list[str]:
    return [text for text, *_, reason in words if reason]


@pytest.fixture(scope="module")
def backgrounds(tmp_path_factory):
    return placed(tmp_path_factory.mktemp("backgrounds"), [PLAIN, NOTICE, IMPRINT], extra=[ON_THE_BAND])


def test_on_a_screened_background_the_word_boxes_cover_the_words_not_the_screen(backgrounds):
    assert off_ink(backgrounds.words["notice"]) == []
    assert estimated(backgrounds.words["notice"]) == []


def test_on_a_dark_band_the_word_boxes_cover_the_light_letters(backgrounds):
    assert off_ink(backgrounds.words["imprint"]) == []
    assert estimated(backgrounds.words["imprint"]) == []


# PLAIN's word boxes on the backgrounds page as ink placement before the background signal (#37, commit aa4e85e)
# placed them
TRACER_BULLET = [
    [38.4, 43.91, 70.08, 51.58], [72.96, 43.91, 132.96, 53.74], [136.56, 43.67, 175.44, 51.58],
    [178.8, 46.3, 188.88, 51.58], [192.0, 43.91, 214.56, 51.58], [217.68, 43.91, 255.6, 51.58],
    [258.24, 44.15, 295.92, 53.74], [299.04, 46.3, 309.12, 51.58], [312.0, 43.91, 334.56, 53.74],
    [337.44, 43.91, 354.0, 51.58], [38.64, 58.54, 74.88, 68.38], [77.76, 58.54, 94.56, 66.22],
    [97.68, 58.78, 122.88, 68.38], [126.0, 58.3, 150.0, 68.38], [153.36, 60.94, 163.44, 66.22],
    [166.56, 60.94, 196.56, 68.38], [199.92, 58.54, 222.96, 68.38], [226.32, 60.94, 230.88, 66.22],
    [234.0, 58.3, 274.32, 66.22], [277.92, 60.94, 282.48, 65.98], [285.84, 59.74, 312.96, 66.22],
    [316.08, 58.54, 338.64, 66.22]]


def test_lines_on_paper_are_placed_exactly_as_before_the_background_signal(backgrounds):
    assert [box for _, box, _, _ in backgrounds.words["plain"]] == TRACER_BULLET


BAND_REASON = f"{inkplacement.NO_INK} ({inkplacement.INVERSE})"


def test_a_word_read_where_the_dark_band_holds_no_letters_gets_an_estimated_box_saying_why(backgrounds):
    [(text, box, _, reason)] = backgrounds.words["extra"]
    x0, y0, x1, y1 = ON_THE_BAND[0][1]

    assert (text, reason) == ("Dodatek", BAND_REASON)
    assert x0 <= box[0] < box[2] <= x1 + (x1 - x0) / 2 and y0 - 10 <= box[1] < box[3] <= y1 + 10


def test_the_report_and_the_preview_give_the_reason_of_every_estimated_box(backgrounds):
    workflow, project_id = backgrounds.workflow, backgrounds.project_id

    overlay = workflow.overlay(project_id, "ocr", 0)
    ocr = workflow.report(project_id)["sections"]["ocr"]

    assert [(word["text"], word["estimated"]) for word in overlay["words"] if word["estimated"]] == [
        ("Dodatek", BAND_REASON)]
    assert (ocr["estimated"], ocr["pages"][0]["reasons"]) == (1, {BAND_REASON: 1})
    assert f"1 words with an estimated box (1 {BAND_REASON})" in workflow.report_summary(project_id)


# A tinted notice whose last words a fold's shadow crosses below their middle: against the tint the shadow is ink,
# and the line's background-aware boxes would reach down into it, below the line. The tint lies under the shadow,
# the letters on it.
TINTED = Print("tinted", (36, 150, 240, 196), "Sbírka pro hasiče potrvá do neděle.")
FOLDED = [Print("tint", TINTED.rect, "", tint=0.6), Shadow("fold", (130, 159, 245, 186), start=0.6, end=0.05),
          TINTED]


def test_a_line_whose_background_aware_boxes_outgrow_it_keeps_the_plain_boxes(tmp_path):
    result = placed(tmp_path, [PLAIN, *FOLDED])

    assert off_ink(result.words["tinted"]) == []
    assert estimated(result.words["tinted"]) == []

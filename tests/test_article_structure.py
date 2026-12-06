"""Seam 1 with real Tesseract and a printed page: the article structure pass of Reading order (#51, ADR 0008) on an
AI-read page. The structure AI (purpose "structure") is scripted; it never changes a word, so the text layer stays as
it is, and an invalid answer leaves Layout's kinds.
"""
from __future__ import annotations

import pymupdf
import pytest

from fakes import default_provider, run_and_export
from layout_pdfs import CROSSING, printed_layout_words, printed_pdf
from ocrmaker import regions, structure
from ocrmaker.layout import page_file
from ocrmaker.steps import implementations
from ocrmaker.store import ProjectStore
from ocrmaker.workflow import Workflow
from test_ai_reading import ai_project, step
from test_regions import READING

PURPOSE = "structure"


def first_word(item: dict) -> str:
    return item["text"].split()[0]


def answer_with(kinds: dict, joins: dict):
    """A structure answer by each listed block's first word: kinds {word: kind}, joins {word: continued block's
    first word}; every other block keeps the program's kind."""
    def answer(request):
        ids = {first_word(item): item["id"] for item in request.data["blocks"]}
        return {"blocks": [{"id": item["id"], "kind": kinds.get(first_word(item), item["kind"]),
                            "continues": ids.get(joins.get(first_word(item)))}
                           for item in request.data["blocks"] if item["kind"] in structure.DECIDED]}
    return answer


def crossing_project(tmp_path, answer):
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-05.pdf", [CROSSING])
    provider = default_provider().on(regions.PURPOSE, READING).on(PURPOSE, answer)
    workflow, project_id, provider = ai_project(tmp_path, pdf, provider=provider,
                                                printed=printed_layout_words(CROSSING))
    project = run_and_export(workflow, project_id)
    return workflow, project_id, provider, project


def article_text(workflow, project_id) -> str:
    return workflow.output(project_id, "zpravodaj-2000-05-ocr.md").read_text(encoding="utf-8")


def text_layer(workflow, project_id) -> list[str]:
    with pymupdf.open(workflow.output(project_id, "zpravodaj-2000-05-ocr.pdf")) as document:
        return [word[4] for word in document[0].get_text("words", sort=False)]


@pytest.fixture(scope="module")
def structured(tmp_path_factory):
    """The crossing page whose structure answer makes "Knihovna …" a caption and joins "Stavební …" (the second
    column) to the paragraph of "Obecní …" before it."""
    return crossing_project(tmp_path_factory.mktemp("structured"),
                            answer_with({"Knihovna": "caption"}, {"Stavební": "Obecní"}))


@pytest.fixture(scope="module")
def invalid(tmp_path_factory):
    """The crossing page whose structure answer names a kind the schema does not know."""
    return crossing_project(tmp_path_factory.mktemp("invalid"), answer_with({"Knihovna": "poem"}, {}))


def test_the_answers_kinds_and_joins_shape_the_article_text(structured):
    workflow, project_id, _, project = structured

    text = article_text(workflow, project_id)

    assert step(project, "order")["state"] == "done"
    assert "## Oprava školy" in text and "## Nové knihy" in text
    assert "<!-- caption -->\nKnihovna rozšiřuje" in text
    assert "veřejného projednání. Stavební práce" in text


def test_the_request_shows_the_page_image_and_its_blocks_in_reading_order_to_the_fixed_model(structured):
    workflow, project_id, provider, _ = structured

    [request] = provider.requests_for(PURPOSE)

    assert (request.model, request.effort) == ("gpt-6.1-terra", "medium")
    assert len(request.images) == 1 and request.images[0].startswith(b"\x89PNG")
    assert [first_word(item) for item in request.data["blocks"]] == [
        "Oprava", "Obecní", "Stavební", "Nové", "Knihovna", "Čtenáři"]
    assert {item["article"] for item in request.data["blocks"]} == {"article"}
    order = workflow.result(project_id, "order").read_json("order.json")["pages"][0]
    assert order["structure"]["reason"] is None and order["structure"]["request"]["model"] == "gpt-6.1-terra"


def test_the_layout_result_keeps_layouts_kinds_and_its_preview_shows_the_structures(structured):
    workflow, project_id, _, _ = structured
    layout = workflow.result(project_id, "layout").read_json(page_file(0))

    preview = workflow.overlay(project_id, "layout", 0)

    assert sorted(block["kind"] for block in layout["blocks"]) == ["body"] * 4 + ["heading"] * 2
    [shown] = [block for block in preview["blocks"] if block.get("layout_kind")]
    assert (shown["kind"], shown["layout_kind"]) == ("caption", "body")


def test_joins_and_kinds_leave_the_text_layer_as_layout_gave_it(structured, invalid):
    assert text_layer(*structured[:2]) == text_layer(*invalid[:2])


def test_an_invalid_answer_leaves_layouts_kinds_and_no_joins_with_a_warning(invalid):
    workflow, project_id, _, project = invalid

    text = article_text(workflow, project_id)

    assert step(project, "order")["state"] == "warning"
    assert "<!-- caption -->" not in text
    assert "veřejného projednání.\n\nStavební práce" in text
    order = workflow.result(project_id, "order").read_json("order.json")["pages"][0]
    assert order["structure"]["reason"] and order["structure"]["kinds"] == {} == order["structure"]["joins"]


def test_without_ai_reading_no_structure_is_asked(tmp_path):
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-05.pdf", [CROSSING])
    provider = default_provider().on(regions.PURPOSE, READING)
    shipped = implementations()
    workflow = Workflow(ProjectStore(tmp_path / "library"), language=provider,
                        steps={step_id: shipped[step_id] for step_id in
                               ("import", "prepare", "regions", "ocr", "layout", "order")})
    project_id = workflow.create(pdf, settings={"ai_reading": False})["id"]

    project = workflow.run(project_id)

    assert step(project, "order")["state"] == "done"
    assert provider.requests_for(PURPOSE) == []
    assert workflow.result(project_id, "order").read_json("order.json")["pages"][0]["structure"] is None


# The rules of an answer (structure.decide) on a page of two articles: a: heading a1, body a2, body a3, table a4;
# b: body b1.
LAYOUT = {"blocks": [{"id": "a1", "kind": "heading"}, {"id": "a2", "kind": "body"}, {"id": "a3", "kind": "body"},
                     {"id": "a4", "kind": "table"}, {"id": "b1", "kind": "body"}]}
ARTICLES = [{"id": "p1-a1", "kind": "article", "blocks": ["a1", "a2", "a3", "a4"]},
            {"id": "p1-a2", "kind": "article", "blocks": ["b1"]}]


def decided(*items) -> tuple[dict, dict]:
    return structure.decide({"blocks": [{"id": block, "kind": kind, "continues": continues}
                                        for block, kind, continues in items]}, ARTICLES, LAYOUT)


def test_an_answer_sets_kinds_that_differ_from_layouts_and_joins_a_block_to_the_one_right_before_it():
    assert decided(("a1", "heading", None), ("a2", "caption", None), ("a3", "body", "a2"), ("b1", "body", None)) \
        == ({"a2": "caption"}, {})
    assert decided(("a2", "body", None), ("a3", "body", "a2")) == ({}, {"a3": "a2"})


def test_a_join_to_a_block_not_right_before_it_or_of_another_kind_or_article_is_ignored():
    assert decided(("a3", "body", "a1")) == ({}, {})
    assert decided(("a2", "heading", "a1"), ("a3", "body", "a2")) == ({"a2": "heading"}, {"a2": "a1"})
    assert decided(("b1", "body", "a3")) == ({}, {})


def test_an_unknown_block_or_a_block_of_another_kind_is_ignored():
    assert decided(("zz", "heading", None), ("a4", "body", "a3"), ("a2", "heading", None)) == ({"a2": "heading"}, {})


@pytest.mark.parametrize("answer", [None, {"blocks": "a1"}, {"blocks": [{"id": "a1", "kind": "title",
                                                                         "continues": None}]},
                                    {"blocks": [{"id": "a1", "kind": "body"}]}])
def test_an_answer_without_the_schemas_shape_is_invalid(answer):
    with pytest.raises(ValueError):
        structure.decide(answer, ARTICLES, LAYOUT)

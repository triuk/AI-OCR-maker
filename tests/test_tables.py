"""Unruled tables from the structure pass through manual review and both exports (ADR 0009)."""
import pytest

from fakes import default_provider, run_and_export
from layout_pdfs import printed_layout_words, printed_pdf
from ocrmaker import articletext, regions, structure, tables
from test_ai_reading import ai_project
from test_article_structure import text_layer
from test_reading_order import PROGRAMME
from test_regions import part


def test_a_programme_with_wrapped_events_keeps_each_date_with_its_event(tmp_path):
    printed = PROGRAMME[:6]
    pdf = printed_pdf(tmp_path / "zpravodaj-2000-05.pdf", [printed])

    def propose(request):
        candidates = [b for b in request.data["blocks"] if b["kind"] in structure.DECIDED]
        assert len(candidates) >= 2
        return {"blocks": [{"id": b["id"], "kind": "table", "continues": candidates[0]["id"] if i else None}
                           for i, b in enumerate(candidates)]}

    provider = default_provider().on(regions.PURPOSE, {"parts": [part("Program", [0, 0, 1000, 1000])]})
    provider.on("structure", propose)
    workflow, project, _ = ai_project(tmp_path, pdf, provider=provider, printed=printed_layout_words(printed))
    run_and_export(workflow, project)
    order = workflow.result(project, "order").read_json("order.json")["pages"][0]
    [table] = order["tables"]
    assert len(table["rows"]) == 3
    [preview] = workflow.overlay(project, "order", 0)["articles"][0]["blocks"]
    assert (preview["kind"], preview["rows"], preview["columns"]) == ("table", 3, 2)
    assert all(b["kind"] == "table" for b in workflow.overlay(project, "layout", 0)["blocks"])
    text = workflow.output(project, "zpravodaj-2000-05-ocr.md").read_text()
    assert "| --- | --- |" in text
    for date, event in zip(printed[::2], printed[1::2]):
        assert f"| {date.text} | {event.text} |" in text
    expected = [word for item in printed for word in item.words]
    assert text_layer(workflow, project) == expected
    [block] = workflow.review_page(project, 0)["articles"][0]["blocks"]
    assert block["cell_sizes"] == [[len(date.words), len(event.words)] for date, event in zip(printed[::2], printed[1::2])]
    workflow.correct(project, 0, table["rows"][1][1][0], "Oslava")
    workflow.export(project)
    expected[expected.index("Besídka")] = "Oslava"
    assert text_layer(workflow, project) == expected
    assert "| 12. 5. | Oslava základní" in workflow.output(project, "zpravodaj-2000-05-ocr.md").read_text()


PAGE = {"width": 200, "height": 200, "rotation": 0}
REGIONS = [{"id": "r", "bbox": [0, 0, 200, 200], "orientation": "0"}]
BOXES = {"d1": [5, 10, 30, 20], "d2": [5, 36, 30, 46],
         "a": [60, 10, 100, 20], "b": [60, 22, 185, 32], "c": [60, 36, 112, 46]}
WORDS = {w: {"bbox": box} for w, box in BOXES.items()}
BLOCKS = [{"id": "dates", "region": "r", "kind": "body", "lines": [["d1"], ["d2"]]},
          {"id": "events", "region": "r", "kind": "caption", "lines": [["a"], ["b"], ["c"]]}]
ARTICLES = [{"kind": "article", "blocks": ["dates", "events"]}]
ANSWER = {"blocks": [{"id": "dates", "kind": "table", "continues": None},
                     {"id": "events", "kind": "table", "continues": "dates"}]}


def verify(blocks, words):
    layout = {"blocks": blocks}
    assert structure.decide(ANSWER, ARTICLES, layout) == ({}, {})
    return tables.verified(ARTICLES, layout, structure.table_proposals(ANSWER, layout), PAGE, REGIONS, words)


def test_an_ai_group_in_column_order_becomes_rows_without_losing_or_duplicating_words():
    grids = verify(BLOCKS, WORDS)
    [combined] = tables.in_reading_order(BLOCKS, grids)
    assert combined["lines"] == [["d1", "a", "b"], ["d2", "c"]]
    assert combined["cells"] == [[["d1"], ["a", "b"]], [["d2"], ["c"]]]


@pytest.mark.parametrize("change", [{"c": {"bbox": [10, 36, 112, 46]}}, {"d2": {"bbox": [6, 70, 28, 80]}}])
def test_ambiguous_grid_keeps_the_original_order_and_kinds(change):
    assert verify(BLOCKS, {**WORDS, **change}) == []
    assert list(tables.in_reading_order(BLOCKS, [])) == BLOCKS


def test_cannot_join_separate_regions_or_articles():
    assert not verify([BLOCKS[0], {**BLOCKS[1], "region": "other"}], WORDS)
    articles = [{"kind": "article", "blocks": [b["id"]]} for b in BLOCKS]
    assert not tables.verified(articles, {"blocks": BLOCKS}, {"dates": "dates", "events": "dates"},
                               PAGE, REGIONS, WORDS)


def test_markdown_preserves_an_empty_cell_and_escapes_a_corrected_pipe():
    rows = [[[{"text": "a|b"}], []], [[{"text": "c"}], [{"text": "d"}]]]
    assert articletext._table_rows({"cells": rows}) == [
        "|  |  |", "| --- | --- |", r"| a\|b |  |", "| c | d |"]


def test_budget_leaders_must_repeat_to_justify_a_narrow_gutter():
    boxes = {"a": [0, 0, 50, 10], "b": [53, 0, 80, 10], "c": [0, 15, 51, 25], "d": [56, 15, 80, 25]}
    assert tables.cells(list(boxes), boxes, {"a"}) is None
    assert tables.cells(list(boxes), boxes, {"a", "c"}) == [[["a"], ["b"]], [["c"], ["d"]]]


def test_a_three_column_table_is_read_by_row_and_handles_right_aligned_amounts():
    boxes = {"a": [0, 0, 50, 10], "b": [73, 0, 100, 10], "c": [0, 15, 30, 25], "d": [89, 15, 100, 25],
             "e": [135, 0, 150, 10], "f": [138, 15, 150, 25]}
    assert tables.cells(list(boxes), boxes, set()) == [[["a"], ["b"], ["e"]], [["c"], ["d"], ["f"]]]


def test_parallel_prose_with_aligned_baselines_is_not_interleaved():
    boxes = {f"{x}-{y}": [x, y, x + 7, y + 10] for y in (0, 14)
             for column in (0, 100) for x in range(column, column + 60, 10)}
    assert tables.cells(list(boxes), boxes, set()) is None


def test_a_printed_bar_read_as_text_stays_in_the_first_cell():
    boxes = {"d1": [0, 0, 32, 10], "bar1": [37, 0, 39, 10], "a": [42, 0, 80, 10],
             "d2": [0, 15, 32, 25], "bar2": [37, 15, 39, 25], "b": [42, 15, 85, 25]}
    words = {i: {"bbox": box, "text": "|" if i.startswith("bar") else i} for i, box in boxes.items()}
    blocks = [{**BLOCKS[0], "lines": [["d1", "bar1"], ["d2", "bar2"]]},
              {**BLOCKS[1], "lines": [["a"], ["b"]]}]
    [table] = verify(blocks, words)
    assert table["rows"] == [[["d1", "bar1"], ["a"]], [["d2", "bar2"], ["b"]]]

"""Unruled tables from the structure pass through manual review and both exports (ADR 0009)."""
import pytest

from fakes import default_provider, run_and_export
from layout_pdfs import Print, printed_layout_words, printed_pdf
from ocrmaker import articletext, regions, structure, tables
from test_ai_reading import ai_project
from test_article_structure import text_layer
from test_reading_order import PROGRAMME
from test_regions import part


def export_programme(tmp_path, printed):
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
    return workflow, project


def test_a_programme_with_wrapped_events_keeps_each_date_with_its_event(tmp_path):
    printed = PROGRAMME[:6]
    workflow, project = export_programme(tmp_path, printed)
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


def test_prices_follow_the_whole_wrapped_event_in_review_and_both_exports(tmp_path):
    printed = [*PROGRAMME[:2], Print("price1", (350, 40, 390, 54), "200 Kč"),
               *PROGRAMME[2:4], Print("price2", (350, 72, 390, 86), "zdarma"),
               *PROGRAMME[4:6], Print("price3", (350, 90, 390, 104), "80 Kč")]
    workflow, project = export_programme(tmp_path, printed)
    [block] = workflow.review_page(project, 0)["articles"][0]["blocks"]
    rows = [printed[i:i + 3] for i in (0, 3, 6)]
    assert block["cell_sizes"] == [[len(cell.words) for cell in row] for row in rows]
    assert text_layer(workflow, project) == [word for item in printed for word in item.words]
    markdown = workflow.output(project, "zpravodaj-2000-05-ocr.md").read_text()
    assert "\n".join(f"| {date.text} | {event.text} | {price.text} |" for date, event, price in rows) in markdown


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


def test_an_event_with_its_own_price_but_no_date_cannot_continue_the_previous_event():
    boxes = {**BOXES, "price1": [205, 10, 225, 20], "price2": [210, 22, 225, 32], "price3": [205, 36, 225, 46]}
    assert tables.cells(list(boxes), boxes, set()) is None


def test_a_sideways_budget_preserves_leaders_and_reads_each_amount_after_its_item():
    # Printed bottom to top. The currency and amount share the right-aligned cell.
    words = {"a": {"bbox": [10, 100, 20, 190], "text": "Vodovod…"},
             "b": {"bbox": [25, 99, 35, 190], "text": "Kanalizace..."},
             "c": {"bbox": [10, 60, 20, 95], "text": "12000"},
             "d": {"bbox": [25, 60, 35, 79], "text": "500"},
             "e": {"bbox": [10, 43, 20, 57], "text": "Kč"},
             "f": {"bbox": [25, 43, 35, 57], "text": "Kč"}}
    region = {**REGIONS[0], "orientation": "90"}
    block = {"id": "budget", "region": "r", "kind": "table", "lines": [["a"], ["b"], ["c", "e"], ["d", "f"]]}
    articles = [{"kind": "article", "blocks": ["budget"]}]
    [table] = tables.verified(articles, {"blocks": [block]}, {}, PAGE, [region], words)
    assert table["rows"] == [[["a"], ["c", "e"]], [["b"], ["d", "f"]]]


@pytest.mark.parametrize("columns", [2, 3])
def test_parallel_prose_with_aligned_baselines_is_not_interleaved(columns):
    boxes = {f"{x}-{y}": [x, y, x + 7, y + 10] for y in (0, 14)
             for column in range(0, 100 * columns, 100) for x in range(column, column + 60, 10)}
    assert tables.cells(list(boxes), boxes, set()) is None


@pytest.mark.parametrize("gap", [3, 15])
def test_a_printed_bar_read_as_text_stays_in_the_first_cell(gap):
    boxes = {"d1": [0, 0, 37 - gap, 10], "bar1": [37, 0, 39, 10], "a": [39 + gap, 0, 80, 10],
             "d2": [0, 15, 37 - gap, 25], "bar2": [37, 15, 39, 25], "b": [39 + gap, 15, 85, 25]}
    words = {i: {"bbox": box, "text": "|" if i.startswith("bar") else i} for i, box in boxes.items()}
    blocks = [{**BLOCKS[0], "lines": [["d1", "bar1"], ["d2", "bar2"]]},
              {**BLOCKS[1], "lines": [["a"], ["b"]]}]
    [table] = verify(blocks, words)
    assert table["rows"] == [[["d1", "bar1"], ["a"]], [["d2", "bar2"], ["b"]]]

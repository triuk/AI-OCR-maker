"""Reading order: the articles, their kinds and their order are the layout regions' (ADR 0006,
`reading_order.region_articles`); the AI only links articles continued from the previous page, from the text of
both pages and without an image (one request per page with a previous page). It never regroups or reorders the
articles: an invalid answer or no AI leaves the page unlinked with a warning, so no text is ever lost. Any other
AI failure (usage limit, login, timeout) fails the step with its Czech message so it can be rerun.
On a page with an AI-read region, a second request then decides the article structure (block kinds and paragraph
joins, ADR 0008, `ocrmaker.structure`); an invalid answer or no AI leaves Layout's kinds with a warning.
The result format is described in `ocrmaker.reading_order` and `ocrmaker.structure`.
"""
from __future__ import annotations

import time

from .. import reading_order as rules
from .. import structure, tables
from ..language import UNAVAILABLE, PageRequests, request_fields
from ..layout import LAYOUT_STEP, read_layout_page
from ..pages import PREPARED_STEP, read_pages, union
from ..regions import divided_pages
from ..step import Step, StepContext
from ..words import OCR_STEP, ai_read_regions, page_words, read_page
from ..wording import on_pages


class OrderStep(Step):
    id = "order"

    def run(self, ctx: StepContext) -> None:
        pages = read_pages(ctx.result(PREPARED_STEP))
        layout_result, ocr = ctx.result(LAYOUT_STEP), ctx.result(OCR_STEP)
        results, links, unlinked, unstructured, previous = [], [], [], [], None
        divided = divided_pages(ctx)
        ai = PageRequests()
        for page in pages:
            ctx.checkpoint()
            number = page["index"] + 1
            ctx.progress(page["index"], len(pages), f"Stránka {number} z {len(pages)}")
            started = time.monotonic()
            layout = read_layout_page(layout_result, page["index"]) or {"blocks": []}
            recognised = read_page(ocr, page["index"]) or {"lines": []}
            words = {word["id"]: word for word in page_words(recognised)}
            texts = {i: word["text"] for i, word in words.items()}
            entry = {"index": page["index"], "source": "regions" if layout["blocks"] else "empty", "reason": None,
                     "request": None}
            articles = rules.region_articles(layout, divided.get(page["index"], []), number)
            data = rules.continuation_data(page, len(pages), articles, layout, texts, previous)
            if data is not None:
                asked, failure = ai.ask(lambda: self._ask_links(ctx, data))
                if asked is not None:
                    answer, entry["request"], problems = asked
                    articles = articles if problems else rules.link(articles, answer)
                else:
                    problems = [failure] if failure else []
                if problems:
                    entry["reason"] = "; ".join(problems)
                    unlinked.append(number)
                elif ai.unavailable is not None:
                    entry["reason"] = f"{UNAVAILABLE}: {ai.unavailable}"
            entry["articles"] = articles
            entry["structure"] = self._structure(ctx, ai, page, articles, layout, texts) \
                if ai_read_regions(recognised) else None
            if (entry["structure"] or {}).get("reason") and ai.unavailable is None:
                unstructured.append(number)
            decision = entry["structure"]
            proposals = (decision or {}).get("proposals", {})
            grids = tables.verified(articles, layout, proposals, page, divided.get(page["index"], []), words)
            if grids:
                entry["tables"] = grids
                if decision:
                    for grid in grids:
                        decision["kinds"].update({i: "table" for i in grid["blocks"] if i in proposals})
            results.append(entry)
            links += [{"from": article["continues"], "to": article["id"]} for article in articles
                      if article["continues"]]
            if articles:  # a page without text (a picture, a blank scan) does not break a continuation
                previous = {"page": number, "articles": rules.previous_articles(articles, layout, texts)}
            ctx.output.write_overlay(page["index"], self._overlay(entry, layout))
            ctx.record("reading_order", index=page["index"], source=entry["source"], reason=entry["reason"],
                       blocks=len(layout["blocks"]), articles=len(articles),
                       continues=[article["continues"] for article in articles if article["continues"]],
                       **request_fields(entry["request"]), **self._structure_fields(entry["structure"]),
                       seconds=round(time.monotonic() - started, 3))
        ctx.progress(len(pages), len(pages), f"Stránka {len(pages)} z {len(pages)}")
        ctx.output.write_json(rules.ORDER_FILE, {"pages": results, "links": links})
        if ai.unavailable is not None:
            ctx.warn(f"AI není k dispozici ({ai.unavailable}), články proto nejsou propojené přes strany.")
        if unlinked:
            ctx.warn(f"AI vrátila neplatné pokračování článků {on_pages(unlinked)}; tyto strany nejsou propojené "
                     "s předchozí stranou. Žádný text nechybí.")
        if unstructured:
            ctx.warn(f"AI nevrátila použitelnou strukturu článků {on_pages(unstructured)}; nadpisy, popisky a odstavce "
                     "tam zůstaly podle bloků. Žádný text nechybí.")

    @staticmethod
    def _ask_links(ctx: StepContext, data: dict):
        answer = ctx.language.ask(rules.CONTINUATION_INSTRUCTIONS, data, schema=rules.CONTINUATION_SCHEMA,
                                  purpose=rules.CONTINUATION_PURPOSE)
        articles = {item["id"] for item in data["articles"]}
        previous_ids = {item["id"] for item in data["previous_page"]["articles"]}
        problems = rules.validate_links(answer.data, articles, previous_ids)
        return answer.data, answer.request, problems

    @staticmethod
    def _structure(ctx: StepContext, ai: PageRequests, page: dict, articles: list[dict], layout: dict,
                   texts: dict) -> dict | None:
        """The page's structure entry (`ocrmaker.structure`), or None when it has no block to decide."""
        data = structure.request_data(page["index"] + 1, articles, layout, texts)
        if data is None:
            return None
        entry = {"request": None, "reason": None, "kinds": {}, "joins": {}}
        image = structure.page_image(ctx.source_pdf, page["index"],
                                     ctx.output.path(f"structure/page-{page['index'] + 1:04d}.png"))
        answer, failure = ai.ask(lambda: structure.ask(ctx.language, data, image))
        if answer is None:  # an invalid answer, or no AI
            entry["reason"] = failure or f"{UNAVAILABLE}: {ai.unavailable}"
            return entry
        entry["request"] = answer.request
        try:
            entry["kinds"], entry["joins"] = structure.decide(answer.data, articles, layout)
            if proposals := structure.table_proposals(answer.data, layout):
                entry["proposals"] = proposals
        except ValueError as exc:
            entry["reason"] = str(exc)
        return entry

    @staticmethod
    def _structure_fields(entry: dict | None) -> dict:
        if entry is None:
            return {"structure": None}
        return {"structure": {"reason": entry["reason"], "kinds": len(entry["kinds"]), "joins": len(entry["joins"]),
                              **request_fields(entry["request"])}}

    @staticmethod
    def _overlay(entry: dict, layout: dict) -> dict:
        blocks = {block["id"]: structure.structured_block(block, entry["structure"]) for block in layout["blocks"]}
        # Do not draw arrows between the original columns of a table that now reads across.
        tails = set()
        for table in entry.get("tables", []):
            head, *rest = table["blocks"]
            tails.update(rest)
            blocks[head] = {**blocks[head], "bbox": union(blocks[i]["bbox"] for i in table["blocks"]),
                            "rows": len(table["rows"]), "columns": len(table["rows"][0])}
        return {"source": entry["source"], "reason": entry["reason"],
                "articles": [{"id": article["id"], "number": position, "kind": article["kind"],
                              "continues": article["continues"],
                              "blocks": [{key: blocks[i][key] for key in ("id", "number", "kind", "bbox", "rows", "columns")
                                          if key in blocks[i]} for i in article["blocks"] if i not in tails]}
                             for position, article in enumerate(entry["articles"], start=1)]}


STEP = OrderStep()

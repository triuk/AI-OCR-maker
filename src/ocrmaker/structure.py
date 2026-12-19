"""Article structure (ADR 0008): on a page with an AI-read region, an AI decides which of Layout's body, heading and
caption blocks are headings, captions or body text, and which block continues the paragraph or heading of the block
before it. One request per page (purpose PURPOSE) carries the page image (IMAGE_DPI) and the page's blocks in reading
order (`request_data`): id, Layout's kind, the article's kind, the number of lines and the text, shortened in the
middle. The AI only classifies: it never sees or returns words to change (ADR 0001). The prompt and schema extend the
prototype of issue #51 with table proposals (ADR 0009, benchmark/JOURNAL.md, 2026-12-05 ai-reading-doc2-full).
The model is fixed here (STRUCTURE) because only it was measured for this, as AI reading's is.

An answer is checked by `decide`: an answer without the schema's shape is invalid and changes nothing; an item
naming a block that is not one of the page's body, heading or caption blocks is ignored. A join holds only when the
continued block comes directly before the joining one in its article and both end up with the same kind; the two
blocks stay two blocks. Only verified tables may change the sequence of word ids (ocrmaker.tables).

Step `order` stores the outcome in each page entry of its result (`ocrmaker.reading_order`):

    "structure": {
        "request": {"provider": "codex", "model": "gpt-6.1-terra", "usage": {...} | null} | null,
        "reason": null,                     # why the answer was not used (English), else null
        "kinds": {"p1-b4": "heading"},      # blocks whose kind differs from Layout's
        "proposals": {"p1-b9": "p1-b8"},    # optional, table member to first block (ADR 0009)
        "joins": {"p1-b7": "p1-b6"}}        # block: the block right before it, whose paragraph or heading it goes on
    | null                                  # no AI-read region or no block to decide on the page

Readers of the article structure take a block's kind and join through `structured_block`; the Layout result keeps
Layout's kinds.
"""
from __future__ import annotations

from pathlib import Path

import pymupdf

# The measured model: provider, model and reasoning effort.
STRUCTURE = {"provider": "codex", "model": "gpt-6.1-terra", "effort": "medium"}
PURPOSE = "structure"
IMAGE_DPI = 120
DECIDED = ("body", "heading", "caption")  # the kinds the AI decides between
# A block's text in the request: whole up to SHORT_TEXT words, else its first HEAD and last TAIL words.
SHORT_TEXT, HEAD, TAIL = 40, 28, 10

INSTRUCTIONS = """\
You check the structure of one page of a scanned Czech municipal newsletter for its article text. The attached \
image is the whole page. The data list the page's text blocks as a layout program found them, in reading order: \
"id", "kind" (the program's guess), "article" (the article it belongs to; kind "ad" for advertisements), "lines" \
(the number of printed lines) and "text" (its words; long blocks are shortened in the middle with "…").

For every block of kind body, heading or caption, decide from the image and the text:
- "kind": "heading" when the block is printed as the title of an article or of a section within it (set apart, \
larger or bold, not part of a sentence that runs on); "caption" when it is a picture's caption or legend; \
"table" for the blocks forming a table even without printed rules (repeated aligned columns such as dates and \
events, budget items and amounts, including wrapped cell lines). Exclude surrounding titles and signatures, \
ordinary lists and independent newspaper columns. Otherwise "body" (running text, list items, dates, signatures, \
a closing line of a paragraph).
- For "table", set "continues" to null on the first block and to the FIRST block's id on every other block of \
that same table. Group only consecutive whole blocks of one article and region. Do not mix prose into a table.
- For other kinds, "continues": the id of an earlier block of the same article whose paragraph (or heading) this block continues \
because the program split one printed paragraph (or one heading) into two blocks; otherwise null. A new \
paragraph, a list item or a new table row continues nothing.

Return every listed block of kind body, heading or caption once, with its id. You only classify: never change, \
add or drop any text."""

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["blocks"], "properties": {
    "blocks": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "kind", "continues"],
        "properties": {"id": {"type": "string"}, "kind": {"type": "string", "enum": [*DECIDED, "table"]},
                       "continues": {"type": ["string", "null"]}}}}}}


def shortened(text: str) -> str:
    words = text.split()
    return text if len(words) <= SHORT_TEXT else " ".join(words[:HEAD]) + " … " + " ".join(words[-TAIL:])


def request_data(page_number: int, articles: list[dict], layout: dict, texts: dict) -> dict | None:
    """The data of a page's structure request: its blocks in reading order (the articles' order, then each
    article's), lines joined by " / "; None when no block is of a kind the AI decides."""
    blocks = {block["id"]: block for block in layout["blocks"]}
    listed = []
    for article in articles:
        for block_id in article["blocks"]:
            block = blocks[block_id]
            text = " / ".join(" ".join(texts[word] for word in line if texts.get(word)) for line in block["lines"])
            listed.append({"id": block_id, "kind": block["kind"], "article": article["kind"],
                           "region": block.get("region"), "lines": len(block["lines"]), "text": shortened(" ".join(text.split()))})
    if not any(item["kind"] in DECIDED for item in listed):
        return None
    return {"page": page_number, "blocks": listed}


def page_image(source_pdf: Path, index: int, target: Path) -> Path:
    """The page image the AI sees: the source PDF's page rendered at IMAGE_DPI."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open(source_pdf) as document:
        document[index].get_pixmap(dpi=IMAGE_DPI).save(target)
    return target


def ask(language, data: dict, image: Path):
    """The page's structure request (`ocrmaker.language.LanguageSession.ask`), with the fixed model."""
    return language.ask(INSTRUCTIONS, data, schema=SCHEMA, images=[image], purpose=PURPOSE, **STRUCTURE)


def decide(answer, articles: list[dict], layout: dict) -> tuple[dict[str, str], dict[str, str]]:
    """The kinds that differ from Layout's and the joins of an answer, as stored (see the module docstring).

    Raises ValueError (English) when the answer has not the schema's shape."""
    if not isinstance(answer, dict) or not isinstance(answer.get("blocks"), list):
        raise ValueError("the answer has no list of blocks")
    decided = {}
    for position, item in enumerate(answer["blocks"], start=1):
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or item.get("kind") not in (*DECIDED, "table") \
                or "continues" not in item or not (item["continues"] is None or isinstance(item["continues"], str)):
            raise ValueError(f"block {position} is not an id with a kind and a continued block")
        if item["id"] in decided:
            raise ValueError(f"duplicate block {item['id']}")
        decided[item["id"]] = item
    layout_kinds = {block["id"]: block["kind"] for block in layout["blocks"]}
    # Table proposals are applied separately and only after checking the geometry.
    tables = {i for i, item in decided.items() if item["kind"] == "table"}
    kinds = {i: item["kind"] for i, item in decided.items() if i not in tables
             and layout_kinds.get(i) in DECIDED and layout_kinds[i] != item["kind"]}
    final = {**layout_kinds, **kinds}
    joins = {}
    for article in articles:
        for before, block_id in zip(article["blocks"], article["blocks"][1:]):
            if block_id in tables or before in tables:
                continue
            continued = decided.get(block_id, {}).get("continues")
            if continued == before and final[block_id] in DECIDED and final[block_id] == final[before]:
                joins[block_id] = before
    return kinds, joins


def table_proposals(answer: dict, layout: dict) -> dict[str, str]:
    """Only call after decide validated the answer. A proposal alone changes no block kind."""
    eligible = {b["id"] for b in layout["blocks"] if b["kind"] in DECIDED}
    return {item["id"]: item["continues"] if item["continues"] is not None else item["id"]
            for item in answer["blocks"] if item["kind"] == "table" and item["id"] in eligible}


def structured_block(block: dict, structure: dict | None) -> dict:
    """A block {"id", "kind", ...} with the structure's kind, and "joined": True when it continues the paragraph or
    heading of the block before it."""
    if not structure:
        return block
    kind = structure["kinds"].get(block["id"], block["kind"])
    return {**block, "kind": kind, **({"joined": True} if block["id"] in structure["joins"] else {})}

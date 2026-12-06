# An AI decides headings, captions and paragraph joins of AI-read pages in Reading order

Layout decides a block's kind from line sizes. On AI-read lines a line's size is its ink core, and local rules cannot
tell a heading from a line of capitals, digits or bold, nor a page's real body text from a page dominated by tables
in a larger type. So on a page with an AI-read region, step `order` (label "Pořadí čtení") asks an AI once per page,
after the cross-page links: it gets the page image (120 dpi) and the page's blocks in reading order (id, Layout's
kind, the article's kind, the number of lines, the text shortened in the middle) and answers, for every body,
heading or caption block, its kind (body, heading or caption) and the earlier block whose paragraph or heading it
continues, if any. It never sees or returns words to change (ADR 0001).

The answer lives in the Reading order result, beside the articles; the Layout result keeps Layout's kinds. It
applies where the article structure is read: the article Markdown of Export and the step previews. A join holds
only when the continued block comes directly before the joining one in its article and both end up with the same
kind; the two blocks stay two blocks, so the text layer and every word, box and line order stay as they are. An
unknown block id is ignored. An invalid answer, an unavailable AI, or a page without an AI-read region leaves
Layout's kinds and no joins. Like every other AI step, a usage limit or another AI failure fails the step so it can
be rerun. A Layout rerun reruns Reading order, so the answer is always about the blocks it names; the review service
does not touch it.

The model is fixed in the code (codex gpt-6.1-terra, medium effort), as AI reading's is, because only it was
measured for this. We chose it on the prototype of issue #51 (benchmark/JOURNAL.md, round 2026-12-05
ai-reading-doc2-full): on zpravodaj 1998-11 it left 0 false headings (Layout alone 11), 0 missing (1) and 0 article
blocks shown as captions (25), at about 16 k tokens and 24 s per page; on zpravodaj 2000-05 it found 26 of 27
headings with 5 false ones (Layout alone 25 / 2 / 2), most of them a decorative band. haiku high (doc2 1 false, 4
captions) and luna xhigh (2 false, 87 s per page) were measured too.

Rejected: a local rule taking the body size from running-text lines on table-dominated pages (#50; doc2 captions 25
-> 8 with 2 new false headings); a step of its own (one more tile for one request per page that changes nothing but
the article structure); merging joined blocks in the Layout result (it would move lines in the text layer and be lost
on a Layout rerun). Unruled tables (#23) stay out; the answer may later mark blocks that form one table.

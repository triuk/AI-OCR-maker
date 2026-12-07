"""The intervention log: every intervention in a project, in the order made (GLOSSARY: Intervention).

It exists so the person's work on a document can later be compared with what the automation produced; the
workflow never reads it. The project keeps it in `interventions.jsonl` (see ocrmaker.store), one JSON object per
line, appended and never rewritten: neither a revert nor running a step again removes an entry. A duplicated
project starts its own log; deleting a project deletes its log.

Every entry is self-contained: besides what the person set ("after") it carries what the automation had at that
moment ("before"), so the analysis needs nothing but the log even after reruns and later layout rounds. Every
entry has "kind" and "time" (ISO, UTC); entries about a page have "page" (0-based index). The kinds:

    "opened"            the log's starting point when the project is made (not an intervention):
                        "source" (the user's file name), "pages", "settings" (every setting in effect)

    "layout_page"       a page the person changed or wrote a layout note on, recorded when it leaves their hands:
                        "trigger": "round" (sent to another layout round) or "approval"; "round": the page's
                        layout round; "before": the AI's layout of that round, "after": {"parts": the person's
                        layout, "note": the layout note} (parts as in ocrmaker.layout_review, grid units)
                        Saving the editor records nothing: the page's last state counts.
    "layout_approved"   the person approved the layout ("round": the result's round). Automatic approval
                        (setting `layout_auto_approve`) is none.
    "layout_reopened"   a layout edit after approval withdrew it: "discarded", the manual corrections it discarded

    "correction"        a manual correction made, changed or reverted (ocrmaker.corrections):
                        "action": "set" (made or changed; a text equal to the automatic one included) or "revert";
                        "type": "text" or "note"; "correction": its id; "ids": the OCR word ids ([] for a note);
                        "bbox": the group's or the note's box (source page coordinates; None when unknown);
                        "before": what the automatic steps wrote there (None for a note);
                        "after": what is in force afterwards ("" for a deleted word box; the automatic text again
                        after a revert; a note's text, None once reverted);
                        "replaced": [{"correction", "text"}] the person's earlier corrections it replaced or
                        removed; "source": where a text was set ("queue", "word", "suggestion"), else None

    "settings"          "changes": {key: {"before", "after"}} for every setting that changed
    "rerun"             a step run again: "step", "fresh", "discarded" (the manual corrections it discarded)
    "stop"              the person stopped a run: "step", the step running then (None between steps)
    "text_layer_removed"  an earlier OCR's text layer removed: "pages" (the pages that had it, from 1) and "words"

Not interventions, so never logged: viewing, the AI check, downloading outputs, a run or an export.
"""
from __future__ import annotations

from collections.abc import Callable

from . import layout_review

INTERVENTIONS_FILE = "interventions.jsonl"
SET, REVERT = "set", "revert"
ROUND, APPROVAL = "round", "approval"


def opening(project: dict) -> dict:
    source = project.get("source", {})
    return {"kind": "opened", "source": source.get("file_name"), "pages": source.get("pages"),
            "settings": project.get("settings")}


def layout_page(trigger: str, entry: dict, edit: dict, page: dict) -> dict:
    """The entry of a page the person changed (layout_review.changed), as it leaves their hands: the page's entry
    of the Layout regions result, their current edit of it and its geometry (ocrmaker.pages)."""
    return {"kind": "layout_page", "trigger": trigger, "page": entry["index"],
            "round": layout_review.page_round(entry), "before": layout_review.proposal(entry, page),
            "after": {"parts": layout_review.effective(entry, edit, page), "note": edit["note"]}}


def layout_approved(round_: int) -> dict:
    return {"kind": "layout_approved", "round": round_}


def layout_reopened(discarded: int) -> dict:
    return {"kind": "layout_reopened", "discarded": discarded}


def correction(action: str, made: dict | None, replaced: list[dict],
               box: Callable[[int, list[str]], list[float] | None], requested: dict | None = None) -> dict:
    """The entry of a change to the stored manual corrections: the correction stored (made, None when none was),
    the earlier ones it replaced or removed, and for a text set the correction asked for (`requested`, with its
    source; nothing is stored when its text is the automatic one); box(page, ids) gives a text group's box."""
    asked = made or requested
    subject = asked or replaced[0]
    ids = subject.get("ids", [])
    automatic = subject.get("previous")
    return {"kind": "correction", "action": action, "type": subject["kind"],
            "correction": made["id"] if made else replaced[0]["id"],
            "page": subject["page"], "ids": ids, "bbox": subject.get("bbox") or box(subject["page"], ids),
            "before": automatic, "after": asked["text"] if asked else automatic,
            "replaced": [{"correction": item["id"], "text": item["text"]} for item in replaced],
            "source": asked.get("source") if asked else None}


def settings(before: dict, after: dict) -> dict | None:
    """The entry of a settings change, None when no setting changed."""
    changes = {key: {"before": before.get(key), "after": value} for key, value in after.items()
               if before.get(key) != value}
    return {"kind": "settings", "changes": changes} if changes else None


def rerun(step_id: str, fresh: bool, discarded: int) -> dict:
    return {"kind": "rerun", "step": step_id, "fresh": fresh, "discarded": discarded}


def stop(step_id: str | None) -> dict:
    return {"kind": "stop", "step": step_id}


def text_layer_removed(pages: list[int], words: int) -> dict:
    return {"kind": "text_layer_removed", "pages": pages, "words": words}

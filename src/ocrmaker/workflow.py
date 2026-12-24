"""Seam 1, the project workflow interface: projects over a store and the fixed step sequence they go through.

Every operation that executes steps (run, export, rerun) holds the project's run lock for its whole duration,
so one project never has two runs at once, also across application instances. The synchronous methods
return when the work is done; `start` does the same work in a background thread for the WebUI.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from . import corrections as manual
from . import existing_text, interventions, layout_review, providers, report, review
from . import settings as project_settings
from .diagnostics import Diagnostics, new_run_id
from .errors import Conflict, ConfirmationRequired, StepError, StepInterrupted
from .language import LanguageError, LanguageProvider, LanguageProviders, LanguageSession
from .pages import PAGES_STEP, PREPARED_STEP, read_pages
from .regions import REGIONS_FILE, REGIONS_STEP
from .steps.export_step import OUTPUTS
from .pdf import inspect_source
from .step import Step, StepCache, StepContext, StepOutput, StepResult
from .steps import DEFINITIONS, STEP_IDS, STEPS, StepDefinition, implementations
from .store import ProjectStore, now

PENDING, RUNNING, DONE, WARNING, FAILED = "pending", "running", "done", "warning", "failed"
FINISHED = (DONE, WARNING)
REMOVE_ACTION = existing_text.REMOVE_ACTION
# Progress is written to the project file at most this often (seconds).
PROGRESS_INTERVAL = 0.25
# Manual corrections belong to the review; rerunning a step before it discards them (ADR 0004).
FIRST_MANUAL = next(index for index, definition in enumerate(STEPS) if definition.manual)
# The project's "layout" (ADR 0006): the layout regions wait for the person (a run stops after Layout) or are
# approved; None while there are none (Layout not run yet).
WAITING, APPROVED = layout_review.WAITING, layout_review.APPROVED
AFTER_LAYOUT = STEP_IDS[STEP_IDS.index(REGIONS_STEP) + 1:]
# The Check AI request: as small as a request can be, and still a structured one like the steps send.
CHECK_INSTRUCTIONS = "This is a connection check. Answer with the JSON object {\"ok\": true} and nothing else."
CHECK_SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"],
                "additionalProperties": False}


class _Results:
    """Committed step results as a step context offers them (has_result, result), for the review service."""

    def __init__(self, results: Callable[[str], StepResult | None]):
        self._results = results

    def has_result(self, step_id: str) -> bool:
        return self._results(step_id) is not None

    def result(self, step_id: str) -> StepResult:
        result = self._results(step_id)
        if result is None:
            raise KeyError("Výsledek kroku zatím neexistuje.")
        return result


def _pending_step() -> dict:
    return {"state": PENDING, "message": None, "started": None, "finished": None, "duration": None,
            "run_id": None, "progress": None, "action": None}


def _plural(count: int, one: str, few: str, many: str) -> str:
    return one if count == 1 else few if 2 <= count <= 4 else many


def _confirm_discard(action: str, impact: dict, discard_corrections: int | None, corrections_revision: str | None,
                     discard_layout: dict | None = None) -> None:
    """Compare the work at risk under the run lock. Counts alone miss replacements in another tab."""
    count, revision, layout = impact["corrections"], impact.get("corrections_revision"), impact.get("layout")
    corrections_match = not count or (discard_corrections == count and corrections_revision == revision)
    if corrections_match and (not layout or discard_layout == layout):
        return

    losses = []
    if count:
        losses.append(f"{count} {_plural(count, 'ruční opravu', 'ruční opravy', 'ručních oprav')}")
    if layout:
        losses.append("ruční úpravy rozvržení včetně poznámek")
    raise ConfirmationRequired(action + " zahodí " + " a ".join(losses) + ".", count, layout, revision)


class Workflow:
    def __init__(self, store: ProjectStore, *, steps: Mapping[str, Step] | None = None,
                 language: Mapping[str, LanguageProvider] | LanguageProvider | None = None):
        """language: the AI providers by name (the application passes providers.available()), or a single
        provider standing in for every name (a scripted one in tests). None leaves AI unavailable."""
        self.store = store
        self.steps = dict(implementations() if steps is None else steps)
        unknown = set(self.steps) - set(STEP_IDS)
        if unknown:
            raise ValueError(f"Unknown step ids: {sorted(unknown)}")
        # Each step gets a LanguageSession over them as ctx.language, bound to the project's provider and model.
        self.language = LanguageProviders(language)
        self._active: dict[str, tuple[threading.Event, threading.Thread | None]] = {}
        self._active_lock = threading.Lock()
        self._recover()

    # Projects ----------------------------------------------------------------------------------------

    def create(self, source_pdf: Path, *, name: str | None = None, file_name: str | None = None,
               settings: dict | None = None) -> dict:
        """Create a project from a copy of the source PDF; the file itself is only read.

        file_name is the user's name of the file when source_pdf is an upload staged under another name.
        """
        source_pdf = Path(source_pdf)
        file_name = Path(file_name or source_pdf.name).name
        facts = inspect_source(source_pdf)
        name = (name or "").strip() or Path(file_name).stem
        project = {
            "name": name,
            "source": {"file_name": file_name, **facts},
            "settings": project_settings.merged({}, settings or {}),
            "steps": {definition.id: _pending_step() for definition in STEPS},
        }
        return self._view(self.store.create(source_pdf, project))

    def list(self) -> list[dict]:
        return [self._view(project) for project in self.store.list()]

    def get(self, project_id: str) -> dict:
        return self._view(self.store.get(project_id))

    def update_settings(self, project_id: str, changes: dict) -> dict:
        before = []

        def change(project):
            before.append(project_settings.merged(project["settings"], {}))
            project["settings"] = project_settings.merged(project["settings"], changes)
        project = self.store.mutate(project_id, change)
        entry = interventions.settings(before[-1], project["settings"])
        if entry:
            self.store.log_intervention(project_id, entry)
        return self._view(project)

    def delete(self, project_id: str) -> None:
        """Delete a project with all its results; a project in the middle of a run is refused."""
        lock = self._lock(project_id)
        try:
            self.store.delete(project_id)
        finally:
            lock.release()

    # Workflow operations -----------------------------------------------------------------------------

    def run(self, project_id: str) -> dict:
        """Run the automatic steps that are not finished yet, up to the first manual step (manual review)."""
        return self._operate(project_id, lambda: self._plan_run(project_id), operation="run")

    def export(self, project_id: str) -> dict:
        """Run manual review's closing work and every step after it (Export), always anew."""
        return self._operate(project_id, lambda: self._plan_export(project_id), operation="export")

    def rerun(self, project_id: str, step_id: str, *, discard_corrections: int | None = None,
              corrections_revision: str | None = None, discard_layout: dict | None = None, fresh: bool = False) -> dict:
        """Invalidate a step and every later step, then run again from it.

        Pass the correction count, revision and layout impact from rerun_impact as discard_corrections,
        corrections_revision and discard_layout when affected. Otherwise ConfirmationRequired is raised and nothing
        changes. A forced fresh rerun (`Step.fresh_rerun`) also empties the step's cache, so it takes nothing
        over from earlier runs.
        """
        return self._operate(project_id, lambda: self._plan_rerun(project_id, step_id, discard_corrections,
                                                                  corrections_revision, discard_layout, fresh),
                             operation="rerun")

    def remove_text_layer(self, project_id: str) -> dict:
        """Remove an earlier OCR's invisible text layer into a clean working copy and run again from Import.

        The clean copy becomes the base of every step and of the export (base_pdf); the source PDF stays as it
        is. A PDF with visible text, or without any text layer, is refused (ValueError, Czech).
        """
        return self._operate(project_id, lambda: self._plan_remove_text_layer(project_id))

    def process_layout(self, project_id: str) -> dict:
        """A layout round ("Zpracovat"): ask the AI again for the pages whose layout edit has an unlocked region or
        a layout note, keeping their locked regions; the run then stops at Layout again. Refused (ValueError) when
        no page has one, or when the layout does not wait for the person."""
        return self._operate(project_id, lambda: self._plan_layout_round(project_id), operation="layout_round")

    def approve_layout(self, project_id: str) -> dict:
        """Approve the whole document's layout ("Schválit"): Layout takes every page the person changed as drawn,
        and the run goes on with the steps after it."""
        return self._operate(project_id, lambda: self._plan_layout_approval(project_id),
                             operation="layout_approval")

    def start(self, project_id: str, operation: str = "run", **options) -> dict:
        """Start run, export, rerun (see rerun for options), remove_text_layer,
        layout_round or layout_approval in the background.

        Refusals (a run in progress, a needed confirmation, nothing to run) are raised here, synchronously.
        """
        plans = {"run": self._plan_run, "export": self._plan_export, "rerun": self._plan_rerun,
                 REMOVE_ACTION: self._plan_remove_text_layer, "layout_round": self._plan_layout_round,
                 "layout_approval": self._plan_layout_approval}
        if operation not in plans:
            raise ValueError("Neznámá operace pracovního postupu.")
        return self._operate(project_id, lambda: plans[operation](project_id, **options), background=True,
                             operation=operation)

    def stop(self, project_id: str) -> bool:
        """Ask a running operation to stop at the step's next checkpoint; False when nothing runs."""
        with self._active_lock:
            active = self._active.get(project_id)
        if active and not active[0].is_set():  # asking again stops nothing more
            steps = self.store.get(project_id)["steps"]
            self.store.log_intervention(project_id, interventions.stop(
                next((step_id for step_id in STEP_IDS if steps[step_id]["state"] == RUNNING), None)))
        if active:
            active[0].set()
        return bool(active)

    def wait(self, project_id: str, timeout: float | None = None) -> None:
        """Wait for a background operation of the project to finish."""
        with self._active_lock:
            active = self._active.get(project_id)
        if active and active[1]:
            active[1].join(timeout)

    def close(self, timeout: float | None = None) -> None:
        """Stop every running operation and wait for it; finished steps keep their results."""
        with self._active_lock:
            active = list(self._active.values())
        for stop, _ in active:
            stop.set()
        for _, thread in active:
            if thread:
                thread.join(timeout)

    def running(self, project_id: str) -> bool:
        with self._active_lock:
            return project_id in self._active

    def _correction_impact(self, project_id: str) -> dict:
        corrections = self.store.corrections(project_id)
        if not corrections:
            return {"corrections": 0}
        revision = hashlib.sha256(json.dumps(corrections, sort_keys=True).encode()).hexdigest()
        return {"corrections": len(corrections), "corrections_revision": revision}

    def rerun_impact(self, project_id: str, step_id: str) -> dict:
        """Steps to invalidate, manual corrections lost and, if affected, layout edits (pages include note-only)."""
        index = self._step_index(step_id)
        self.store.get(project_id)
        impact = self._correction_impact(project_id) if index < FIRST_MANUAL else {"corrections": 0}
        steps = list(STEP_IDS[index:])
        impact["steps"] = steps
        if REGIONS_STEP in steps:
            edits = self.store.layout_edits(project_id)
            if edits["pages"]:
                layout = layout_review.discard_impact(edits, self._layout_data(project_id)["pages"],
                                                     self._prepared_pages(project_id))
                if layout:
                    impact["layout"] = layout
        return impact

    # Results and diagnostics -------------------------------------------------------------------------

    def base_pdf(self, project_id: str) -> Path:
        """The PDF steps work from (ctx.source_pdf): the project's source copy, or its clean working copy."""
        self.store.get(project_id)
        return self.store.base_pdf(project_id)

    def result(self, project_id: str, step_id: str) -> StepResult | None:
        """The committed result of a finished step, or None."""
        self._step_index(step_id)
        project = self.store.get(project_id)
        directory = self.store.result_dir(project_id, step_id)
        if project["steps"][step_id]["state"] not in FINISHED or not directory.is_dir():
            return None
        return StepResult(directory)

    def overlay(self, project_id: str, step_id: str, page: int) -> dict | None:
        """Step preview overlay data of one page (0-based index), or None when the step has none for it."""
        result = self.result(project_id, step_id)
        step = self.steps.get(step_id)
        if result is None or step is None:
            return None
        later = {other: self.result(project_id, other) for other in step.preview_reads}
        return step.preview(result, page, later)

    def pages(self, project_id: str) -> list[dict]:
        """The page geometry of every page (see ocrmaker.pages), or [] until Import has finished."""
        result = self.result(project_id, PAGES_STEP)
        return read_pages(result) if result else []

    def page_image(self, project_id: str, page: int, *, prepared: bool = False) -> Path:
        """One page's PNG (0-based index), from Import or preparation; KeyError when unavailable."""
        pages = self._prepared_pages(project_id) if prepared else self.pages(project_id)
        if not 0 <= page < len(pages):
            raise KeyError("Obraz stránky zatím není k dispozici.")
        raster = pages[page]["raster"]
        result = self.result(project_id, raster["step"])
        if result is None or not result.exists(raster["file"]):
            raise KeyError("Obraz stránky zatím není k dispozici.")
        return result.path(raster["file"])

    def outputs(self, project_id: str) -> list[dict]:
        """The files the last export wrote (OCR PDF, ...): name and size in bytes; [] before any export."""
        result = self.result(project_id, "export")
        directory = result.path(OUTPUTS) if result else None
        if directory is None or not directory.is_dir():
            return []
        return [{"name": path.name, "size": path.stat().st_size}
                for path in sorted(directory.iterdir()) if path.is_file()]

    def output(self, project_id: str, name: str) -> Path:
        """The path of one exported file; KeyError when there is no such output."""
        if name not in {output["name"] for output in self.outputs(project_id)}:
            raise KeyError("Výstupní soubor neexistuje. Nejprve projekt exportujte.")
        return self.result(project_id, "export").path(f"{OUTPUTS}/{name}")

    def diagnostics(self, project_id: str, run_id: str | None = None) -> list[dict]:
        self.store.get(project_id)
        return Diagnostics(self.store.diagnostics_dir(project_id)).records(run_id)

    def report(self, project_id: str, run_id: str | None = None) -> dict | None:
        """The run report (see ocrmaker.report) of a run, by default the latest one; None when there is none."""
        self.store.get(project_id)
        return report.read(self._reports(project_id).path(run_id, ".json"))

    def report_summary(self, project_id: str, run_id: str | None = None) -> str | None:
        """The human summary (Markdown) of a run report, by default the latest one."""
        self.store.get(project_id)
        path = self._reports(project_id).path(run_id, ".md")
        return path.read_text(encoding="utf-8") if path else None

    def reports(self, project_id: str) -> list[dict]:
        """The project's run reports, oldest first: [{"id": run id}]."""
        self.store.get(project_id)
        return [{"id": run_id} for run_id in self._reports(project_id).run_ids()]

    # Manual review (ocrmaker.review): reading the queue and the text, recording manual corrections ---------

    def review_queue(self, project_id: str, *, reconstructions: bool = False) -> dict:
        """The review queue: every illegible marker in force with its context, hint, candidate, correction and
        propagation suggestion; with reconstructions, the accepted reconstructions follow for a spot check."""
        return review.queue(self._review(project_id), self.store.corrections(project_id), reconstructions)

    def review_page(self, project_id: str, page: int) -> dict:
        """A page's text as Export would write it now, word by word with each word's origin."""
        return review.page_view(self._review(project_id), page, self.store.corrections(project_id))

    def review_crop(self, project_id: str, page: int, word_id: str) -> bytes:
        """A PNG crop of the working raster around a word (a queue item's id, say), the word outlined."""
        return review.crop(self._review(project_id), page, word_id)

    def corrections(self, project_id: str) -> list[dict]:
        """The project's manual corrections (format in ocrmaker.corrections), in the order they were made."""
        self.store.get(project_id)
        return self.store.corrections(project_id)

    def correct(self, project_id: str, page: int, word_id: str, text: str, *, source: str = "word") -> dict | None:
        """Set what is written for a word (any written word of the page, or a queue item's id).

        The correction covers the word's whole group (a reconstruction record's ids) and replaces any earlier
        correction there. It is saved at once and runs no step (ADR 0004); Export applies it. Text equal to
        what the automatic steps wrote removes the correction instead. Returns the stored correction or None.
        """
        if source not in manual.SOURCES:
            raise ValueError("Neznámý původ ruční opravy.")

        requested = {}

        def change(stored: list[dict]) -> dict | None:
            made = review.correction(self._review(project_id), page, word_id, text, stored)
            requested.update(made, source=source)
            return manual.put_text(stored, made, source)
        return self._change_corrections(project_id, change, requested=requested)

    def suggestions(self, project_id: str, correction_id: str | None = None) -> list[dict]:
        """The open markers of the review queue that carry a propagation suggestion (ocrmaker.review), in
        queue order; only those offering the text of one correction when its id is given."""
        return [item for item in self.review_queue(project_id)["items"] if item["suggestion"]
                and correction_id in (None, item["suggestion"]["correction"])]

    def accept_suggestion(self, project_id: str, page: int, word_id: str) -> dict | None:
        """Accept a queue item's propagation suggestion in one action: its text becomes the item's manual
        correction (source "suggestion"). KeyError when the item has no suggestion."""
        item = next((item for item in self.suggestions(project_id)
                     if item["page"] == page and word_id in item["ids"]), None)
        if item is None:
            raise KeyError("Pro toto místo není žádný návrh.")
        return self.correct(project_id, page, item["id"], item["suggestion"]["text"], source="suggestion")

    def add_note(self, project_id: str, page: int, bbox: list[float], text: str) -> dict:
        """Attach a note to a region of a page (source page coordinates); saved at once, it runs no step."""
        return self._change_corrections(project_id, lambda stored: manual.add_note(
            stored, review.note(self._review(project_id), page, bbox, text)))

    def edit_note(self, project_id: str, note_id: str, text: str, *, bbox: list[float] | None = None) -> dict:
        """Change a region note's text and optionally its bounds on the same page; KeyError for an unknown note."""
        def change(stored: list[dict]) -> dict:
            old = manual.find(stored, note_id, manual.NOTE)
            made = review.note(self._review(project_id), old["page"], old["bbox"] if bbox is None else bbox, text)
            return manual.edit_note(stored, note_id, made)
        return self._change_corrections(project_id, change)

    def revert_correction(self, project_id: str, correction_id: str) -> None:
        """Remove one manual correction; the word is exported as the automatic steps wrote it again."""
        self._change_corrections(project_id, lambda stored: manual.remove(stored, correction_id),
                                 action=interventions.REVERT)

    def _change_corrections(self, project_id: str, change: Callable[[list[dict]], Any], *,
                            action: str = interventions.SET, requested: dict | None = None) -> Any:
        """Change the stored manual corrections in place under the run lock (refused during a run), and log the
        change as an intervention. A change stores one correction at most; requested is the text correction
        `change` asked for (filled in by it), see interventions.correction."""
        lock = self._lock(project_id)
        try:
            stored = self.store.corrections(project_id)
            earlier = list(stored)
            outcome = change(stored)
            self.store.write_corrections(project_id, stored)
            made = [item for item in stored if item not in earlier]
            replaced = [item for item in earlier if item not in stored]
            if made or replaced:
                results = _Results(lambda step_id: self.result(project_id, step_id))
                self.store.log_intervention(project_id, interventions.correction(
                    action, made[0] if made else None, replaced,
                    lambda page, ids: review.group_box(results, page, ids), requested or None))
            return outcome
        finally:
            lock.release()

    # Layout review (ocrmaker.layout_review): the person's half of a layout round ---------------------

    def layout(self, project_id: str) -> dict:
        """The layout editor's view of every page's layout regions:
        {"state": the project's "layout", "round", "running", "process": [indices of the pages the next round
         sends], "discards": number of corrections an edit would discard after approval, "corrections_revision":
         their revision, "kept": [pages the last round could not redo, with the reason],
         "pages": [{"index", "width", "height" (source page coordinates), "round", "source", "reason",
         "parts" (as the person sees them), "proposal" (the AI's), "edited", "note",
         "sent_note" (the note of the page's round), "process", "spots" (uncovered ink, grid units)}]}.
        ValueError (Czech) while the project has no layout regions."""
        project = self.store.get(project_id)
        data = self._layout_data(project_id)
        edits = self.store.layout_edits(project_id)
        impact = {"corrections": 0} if project.get("layout") == WAITING else self._correction_impact(project_id)
        return {"state": project.get("layout"), "round": data.get("round", 1), "running": self.running(project_id),
                "process": layout_review.to_process(edits, data["pages"]),
                "discards": impact["corrections"], "corrections_revision": impact.get("corrections_revision"),
                "kept": data.get("kept", []),
                "pages": [layout_review.page_view(entry, layout_review.current(edits, entry), page)
                          for entry, page in zip(data["pages"], self._prepared_pages(project_id))]}

    def edit_layout(self, project_id: str, page: int, parts: list, *, discard_corrections: int | None = None,
                    corrections_revision: str | None = None) -> dict:
        """Save one page's layout as the person left it (the parts of ocrmaker.layout_review) at once, without
        running a step; returns the page's view. After approval it withdraws the approval and makes the steps after
        Layout stale, discarding the manual corrections (ADR 0004). Pass discards and corrections_revision from
        layout as discard_corrections and corrections_revision or ConfirmationRequired leaves them intact."""
        parts = layout_review.validated(parts)
        return self._change_layout(project_id, page, discard_corrections, corrections_revision,
                                   lambda edits, entry: layout_review.put_parts(edits, entry, parts))

    def layout_note(self, project_id: str, page: int, text: str, *, discard_corrections: int | None = None,
                    corrections_revision: str | None = None) -> dict:
        """Save one page's layout note, sent with the page in the next layout round; as edit_layout otherwise."""
        text = layout_review.validated_note(text)
        return self._change_layout(project_id, page, discard_corrections, corrections_revision,
                                   lambda edits, entry: layout_review.put_note(edits, entry, text))

    def _change_layout(self, project_id: str, page: int, discard_corrections: int | None,
                       corrections_revision: str | None, change: Callable[[dict, dict], Any]) -> dict:
        lock = self._lock(project_id)
        try:
            data = self._layout_data(project_id)
            if not 0 <= page < len(data["pages"]):
                raise KeyError("Stránka neexistuje.")
            self._withdraw_approval(project_id, discard_corrections, corrections_revision)
            edits = self.store.layout_edits(project_id)
            entry = data["pages"][page]
            change(edits, entry)
            self.store.write_layout_edits(project_id, edits)
            return layout_review.page_view(entry, layout_review.current(edits, entry),
                                           self._prepared_pages(project_id)[page])
        finally:
            lock.release()

    def _withdraw_approval(self, project_id: str, discard_corrections: int | None,
                           corrections_revision: str | None) -> None:
        """An edit after approval: the layout waits for the person again and every step after it starts anew.
        A project laid out before layout rounds existed (no "layout") went on without approval: the same holds."""
        if self.store.get(project_id).get("layout") == WAITING:
            return
        impact = self._correction_impact(project_id)
        _confirm_discard("Úprava rozvržení po schválení", impact, discard_corrections, corrections_revision)
        self.store.log_intervention(project_id, interventions.layout_reopened(impact["corrections"]))
        self.store.write_corrections(project_id, [])
        self._invalidate(project_id, AFTER_LAYOUT)
        self.store.mutate(project_id, lambda project: project.update(layout=WAITING))

    def _log_layout(self, project_id: str, trigger: str) -> None:
        """Log every page the person changed as it leaves their hands: a round takes the pages it sends again, approval
        every changed page. The editor's saves before are only steps on the way; approval is an intervention too."""
        data = self._layout_data(project_id)
        edits = self.store.layout_edits(project_id)
        for entry, page in zip(data["pages"], self._prepared_pages(project_id)):
            edit = layout_review.current(edits, entry)
            if layout_review.changed(entry, edit, page) and (trigger == interventions.APPROVAL
                                                             or layout_review.wanted(edit)):
                self.store.log_intervention(project_id, interventions.layout_page(trigger, entry, edit, page))
        if trigger == interventions.APPROVAL:
            self.store.log_intervention(project_id, interventions.layout_approved(data.get("round", 1)))

    def _layout_data(self, project_id: str) -> dict:
        """The Layout regions result as the last round left it, also while a round runs or after one failed."""
        result = self._stored_result(project_id, REGIONS_STEP)
        if result is None or not result.exists(REGIONS_FILE):
            raise ValueError("Rozvržení zatím není k dispozici. Spusťte nejprve zpracování.")
        return result.read_json(REGIONS_FILE)

    def _layout_waiting(self, project_id: str) -> dict:
        state = self.store.get(project_id).get("layout")
        if state != WAITING:
            raise ValueError("Rozvržení je už schválené." if state == APPROVED
                             else "Rozvržení zatím není k dispozici. Spusťte nejprve zpracování.")
        return self._layout_data(project_id)

    def _prepared_pages(self, project_id: str) -> list[dict]:
        result = self.result(project_id, PREPARED_STEP)
        return read_pages(result) if result else []

    # AI ----------------------------------------------------------------------------------------------

    def check_ai(self, project_id: str, changes: dict | None = None) -> dict:
        """Send a tiny request with the project's AI provider and model and say, in Czech, how it went.

        changes are unsaved settings (ai_provider, ai_model, ai_effort) to try instead of the saved ones. The request
        is recorded in the project's diagnostics like any other AI request.
        """
        settings = project_settings.merged(self.store.get(project_id)["settings"], changes or {})
        run_id = new_run_id()
        diagnostics = Diagnostics(self.store.diagnostics_dir(project_id))
        session = LanguageSession(self.language, settings,
                                  record=lambda kind, **data: diagnostics.record(run_id, kind, **data))
        clock = time.monotonic()
        result = {"provider": session.provider, "model": session.model}
        try:
            answer = session.ask(CHECK_INSTRUCTIONS, {"check": "connection"}, schema=CHECK_SCHEMA, purpose="check")
        except LanguageError as exc:
            return result | {"ok": False, "code": exc.code, "message": str(exc),
                             "duration": round(time.monotonic() - clock, 3)}
        valid = isinstance(answer.data, dict) and answer.data.get("ok") is True
        label = providers.CATALOG[session.provider].label
        return result | {
            "ok": valid, "code": None if valid else "invalid_output", "usage": answer.usage,
            "duration": round(time.monotonic() - clock, 3),
            "message": f"{label} odpověděl (model {answer.model})." if valid
            else f"{label} odpověděl, ale nečekaně: {answer.text[:200]}"}

    # Planning: checks that run synchronously, before any step starts ---------------------------------

    def _plan_run(self, project_id: str) -> Callable[[str, threading.Event], None]:
        self.store.get(project_id)
        if not self.steps:
            raise ValueError("Pracovní postup zatím neobsahuje žádný proveditelný krok.")
        return lambda run_id, stop: self._run_automatic(project_id, run_id, stop)

    def _plan_export(self, project_id: str) -> Callable[[str, threading.Event], None]:
        project = self.store.get(project_id)
        unfinished = [d.label for d in STEPS[:FIRST_MANUAL]
                      if d.id in self.steps and project["steps"][d.id]["state"] not in FINISHED]
        if unfinished:
            raise ValueError(f"Nejprve dokončete automatické zpracování (chybí: {', '.join(unfinished)}).")
        if not any(d.id in self.steps for d in STEPS[FIRST_MANUAL:]):
            raise ValueError("Export zatím není k dispozici.")
        return lambda run_id, stop: self._run_sequence(project_id, run_id, stop, STEPS[FIRST_MANUAL:])

    def _plan_rerun(self, project_id: str, step_id: str, discard_corrections: int | None = None,
                    corrections_revision: str | None = None, discard_layout: dict | None = None, fresh: bool = False, *,
                    intervention: bool = True) -> Callable[[str, threading.Event], None]:
        """intervention: the person asked for the rerun (logged); False when it is part of another operation."""
        index = self._step_index(step_id)
        impact = self.rerun_impact(project_id, step_id)
        _confirm_discard("Opakování kroku", impact, discard_corrections, corrections_revision, discard_layout)
        if not self.steps:
            raise ValueError("Pracovní postup zatím neobsahuje žádný proveditelný krok.")

        def work(run_id, stop):
            if intervention:
                self.store.log_intervention(project_id, interventions.rerun(step_id, fresh, impact["corrections"]))
            if index < FIRST_MANUAL:
                self.store.write_corrections(project_id, [])
            self._invalidate(project_id, STEP_IDS[index:])
            if fresh:
                self.store.clear_cache(project_id, step_id)
            if index < FIRST_MANUAL:
                self._run_automatic(project_id, run_id, stop)
            else:
                self._run_sequence(project_id, run_id, stop, STEPS[FIRST_MANUAL:])
        return work

    def _plan_layout_round(self, project_id: str) -> Callable[[str, threading.Event], None]:
        data = self._layout_waiting(project_id)
        if not layout_review.to_process(self.store.layout_edits(project_id), data["pages"]):
            raise ValueError("Není co zpracovat: žádná strana nemá odemčenou oblast ani poznámku.")

        def work(run_id, stop):
            self._log_layout(project_id, interventions.ROUND)
            self._run_sequence(project_id, run_id, stop, [DEFINITIONS[REGIONS_STEP]])
        return work

    def _plan_layout_approval(self, project_id: str) -> Callable[[str, threading.Event], None]:
        self._layout_waiting(project_id)

        def work(run_id, stop):
            self._log_layout(project_id, interventions.APPROVAL)
            self.store.mutate(project_id, lambda project: project.update(layout=APPROVED))
            self._run_sequence(project_id, run_id, stop, [DEFINITIONS[REGIONS_STEP]])
            if self.store.get(project_id)["steps"][REGIONS_STEP]["state"] in FINISHED:
                self._run_automatic(project_id, run_id, stop)
        return work

    def _plan_remove_text_layer(self, project_id: str) -> Callable[[str, threading.Event], None]:
        self.store.get(project_id)
        layer = existing_text.survey_file(self.store.base_pdf(project_id))
        if layer is None or layer["visible"]:
            raise ValueError(existing_text.refusal_message(layer))
        rerun = self._plan_rerun(project_id, PAGES_STEP, intervention=False)

        def work(run_id, stop):
            self.store.log_intervention(project_id, interventions.text_layer_removed(layer["pages"], layer["words"]))
            clock = time.monotonic()
            diagnostics = Diagnostics(self.store.diagnostics_dir(project_id))
            source = self.store.source_pdf(project_id)
            facts = {"text_layer_pages": layer["pages"], "text_layer_words": layer["words"]}
            try:
                removed = self.store.write_working_pdf(project_id,
                                                       lambda target: existing_text.remove(source, target))
            except Exception as exc:  # noqa: BLE001 - the stop stays on Import, with the reason
                message = str(exc) if isinstance(exc, ValueError) else \
                    f"Odstranění textové vrstvy skončilo neočekávanou chybou: {exc}"
                diagnostics.record(run_id, "text_layer_removal", outcome=FAILED, message=message,
                                   error=traceback.format_exc(), **facts)
                self.store.mutate(project_id, lambda project: project["steps"][PAGES_STEP].update(
                    state=FAILED, message=message, action=None))
                return
            removal = {"pages": layer["pages"], "words": layer["words"], "created": now()}
            self.store.mutate(project_id, lambda project: project.update(working_copy=removal))
            diagnostics.record(run_id, "text_layer_removal", outcome="removed", images=removed["images"],
                               seconds=round(time.monotonic() - clock, 3), **facts)
            rerun(run_id, stop)
        return work

    # Execution ---------------------------------------------------------------------------------------

    def _operate(self, project_id: str, plan: Callable[[], Callable[[str, threading.Event], None]], *,
                 background: bool = False, operation: str = "run") -> dict:
        """Take the run lock, then plan under it, so its checks (including discard consent) see what the work will find."""
        lock = self._lock(project_id)
        try:
            work = plan()
        except BaseException:
            lock.release()
            raise
        stop = threading.Event()
        run_id = new_run_id()

        def execute():
            started, clock = now(), time.monotonic()
            try:
                work(run_id, stop)
            except Exception:  # noqa: BLE001 - a background thread has nobody else to report to
                if not background:
                    raise
                traceback.print_exc(file=sys.stderr)
            finally:
                self._write_report(project_id, {"id": run_id, "operation": operation, "started": started,
                                                "finished": now(), "duration": round(time.monotonic() - clock, 3)})
                with self._active_lock:
                    self._active.pop(project_id, None)
                lock.release()

        thread = threading.Thread(target=execute, name=f"workflow-{project_id[:8]}", daemon=True) \
            if background else None
        with self._active_lock:
            self._active[project_id] = (stop, thread)
        if thread:
            thread.start()
        else:
            execute()
        return self.get(project_id)

    def _run_automatic(self, project_id: str, run_id: str, stop: threading.Event) -> None:
        sequence = []
        for definition in STEPS:
            if definition.manual and definition.id in self.steps:
                break
            sequence.append(definition)
        self._run_sequence(project_id, run_id, stop, sequence, skip_finished=True)

    def _run_sequence(self, project_id: str, run_id: str, stop: threading.Event, sequence, *,
                      skip_finished: bool = False) -> None:
        for definition in sequence:
            step = self.steps.get(definition.id)
            if step is None:
                continue
            if not (skip_finished and self.store.get(project_id)["steps"][definition.id]["state"] in FINISHED):
                if stop.is_set() or self._execute(project_id, run_id, stop, definition, step) not in FINISHED:
                    return
            # the first stop of a run: layout regions wait for the person (ADR 0006)
            if definition.id == REGIONS_STEP and self.store.get(project_id).get("layout") == WAITING:
                return

    def _execute(self, project_id: str, run_id: str, stop: threading.Event, definition: StepDefinition,
                 step: Step) -> str:
        diagnostics = Diagnostics(self.store.diagnostics_dir(project_id))
        started, clock = now(), time.monotonic()

        def begin(project):
            project["steps"][definition.id] = _pending_step() | {"state": RUNNING, "started": started,
                                                                  "run_id": run_id}
        project = self.store.mutate(project_id, begin)
        diagnostics.record(run_id, "step_started", step=definition.id, started=started)
        staging = self.store.new_result_dir(project_id, definition.id)
        last_progress = [0.0]

        def progress(done: int, total: int, label: str = "") -> None:
            moment = time.monotonic()
            if done < total and moment - last_progress[0] < PROGRESS_INTERVAL:
                return
            last_progress[0] = moment

            # A rough estimate of the time left: the step's pace so far over the units still to do.
            remaining = round((moment - clock) / done * (total - done), 1) if 0 < done < total else None

            def change(project):
                project["steps"][definition.id]["progress"] = {"done": done, "total": total, "label": label,
                                                                "remaining": remaining}
            self.store.mutate(project_id, change)

        settings = project_settings.merged(project["settings"], {})
        context = StepContext(
            step_id=definition.id, project_id=project_id, run_id=run_id, settings=settings,
            source_pdf=self.store.base_pdf(project_id), output=StepOutput(staging),
            language=LanguageSession(self.language, settings, stopped=stop.is_set,
                                     record=lambda kind, **data: diagnostics.record(run_id, kind, step=definition.id,
                                                                                     **data)),
            results=lambda step_id: self.result(project_id, step_id), progress=progress, stopped=stop.is_set,
            record=lambda kind, **data: diagnostics.record(run_id, kind, **data),
            source_name=project["source"]["file_name"],
            corrections=lambda: self.store.corrections(project_id),
            previous=lambda: self._stored_result(project_id, definition.id),
            layout_review=lambda: {"state": self.store.get(project_id).get("layout"),
                                   "edits": self.store.layout_edits(project_id)},
            cache=StepCache(self.store.cache_dir(project_id, definition.id)))
        error = action = None
        try:
            step.run(context)
            context.checkpoint()
        except StepInterrupted:
            outcome, state, message = "interrupted", PENDING, None
        except StepError as exc:
            outcome, state, message, action = FAILED, FAILED, str(exc), exc.action
        except Exception as exc:  # noqa: BLE001 - any defect fails only this step, with a trace in diagnostics
            outcome, state = FAILED, FAILED
            message = f"Krok skončil neočekávanou chybou: {exc}"
            error = traceback.format_exc()
        else:
            self.store.commit_result(project_id, definition.id, staging)
            outcome = state = WARNING if context.warnings else DONE
            message = "\n".join(context.warnings) or None
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        finished, duration = now(), round(time.monotonic() - clock, 3)
        laid_out = definition.id == REGIONS_STEP and state in FINISHED

        def end(project):
            entry = project["steps"][definition.id]
            entry.update(state=state, message=message, progress=None, action=action)
            if state == PENDING:
                entry.update(started=None, run_id=None)
            else:
                entry.update(finished=finished, duration=duration)
            if laid_out:
                # The first round waits for the person unless the setting approves it; later ones keep the state.
                if project.get("layout") is None:
                    project["layout"] = APPROVED if settings["layout_auto_approve"] else WAITING
        self.store.mutate(project_id, end)
        diagnostics.record(run_id, "step", step=definition.id, started=started, finished=finished,
                           duration=duration, outcome=outcome, message=message, warnings=context.warnings,
                           **({"error": error} if error else {}))
        return state

    def _reports(self, project_id: str) -> report.RunReports:
        return report.RunReports(self.store.directory(project_id) / report.REPORTS)

    def _write_report(self, project_id: str, run: dict) -> None:
        """Write the run report of an operation that ended; a failure here never fails the operation."""
        diagnostics = Diagnostics(self.store.diagnostics_dir(project_id))
        try:
            content, summary = report.build(self.store.get(project_id), run, diagnostics, self.steps,
                                            lambda step_id: self.result(project_id, step_id))
            self._reports(project_id).write(content, summary)
        except Exception:  # noqa: BLE001 - the run's results matter more than its report
            diagnostics.record(run["id"], "report_failed", error=traceback.format_exc())
            traceback.print_exc(file=sys.stderr)

    def _invalidate(self, project_id: str, step_ids) -> None:
        """Discard the steps' results; Layout's goes with the person's layout edits and approval."""
        for step_id in step_ids:
            self.store.discard_result(project_id, step_id)
        if REGIONS_STEP in step_ids:
            self.store.write_layout_edits(project_id, layout_review.empty())

        def change(project):
            for step_id in step_ids:
                project["steps"][step_id] = _pending_step()
            if REGIONS_STEP in step_ids:
                project["layout"] = None
        self.store.mutate(project_id, change)

    def _stored_result(self, project_id: str, step_id: str) -> StepResult | None:
        """A step's last committed result whatever its state now (a round that runs or failed keeps the last)."""
        directory = self.store.result_dir(project_id, step_id)
        return StepResult(directory) if directory.is_dir() else None

    # Helpers -----------------------------------------------------------------------------------------

    def _lock(self, project_id: str):
        """Take the project's run lock: one workflow run (or deletion) per project at a time."""
        self.store.get(project_id)  # a missing project is reported as such, not as a lock failure
        lock = self.store.run_lock(project_id)
        try:
            return lock.acquire()
        except BlockingIOError as exc:
            raise Conflict("Projekt se právě zpracovává. Nejprve zpracování zastavte.") from exc

    def _review(self, project_id: str) -> _Results:
        """The results manual review reads, once every automatic step before it has finished."""
        project = self.store.get(project_id)
        if manual.REVIEW_STEP not in self.steps:
            raise ValueError("Ruční kontrola zatím není k dispozici.")
        unfinished = [d.label for d in STEPS[:FIRST_MANUAL]
                      if d.id in self.steps and project["steps"][d.id]["state"] not in FINISHED]
        if unfinished:
            raise ValueError("Ruční kontrola bude k dispozici po dokončení automatického zpracování "
                             f"(chybí: {', '.join(unfinished)}).")
        return _Results(lambda step_id: self.result(project_id, step_id))

    @staticmethod
    def _step_index(step_id: str) -> int:
        if step_id not in DEFINITIONS:
            raise KeyError("Krok neexistuje.")
        return STEP_IDS.index(step_id)

    def _recover(self) -> None:
        """A step left running by a crash returns to pending; projects a live run holds are left alone."""
        for project in self.store.list():
            if not any(entry["state"] == RUNNING for entry in project["steps"].values()):
                continue
            lock = self.store.run_lock(project["id"])
            try:
                lock.acquire()
            except BlockingIOError:
                continue
            try:
                def change(doc):
                    for step_id, entry in doc["steps"].items():
                        if entry["state"] == RUNNING:
                            doc["steps"][step_id] = _pending_step()
                self.store.mutate(project["id"], change)
            finally:
                lock.release()

    def _view(self, project: dict) -> dict:
        """The project as callers see it: step states in workflow order with their Czech labels, and its settings
        in effect (a setting the project was stored without has the value a run uses)."""
        steps = [{"id": d.id, "label": d.label, "group": d.group, "manual": d.manual, "implemented": d.id in self.steps,
                  "fresh_rerun": self.steps[d.id].fresh_rerun if d.id in self.steps else None,
                  **project["steps"].get(d.id, _pending_step())} for d in STEPS]
        return ({key: value for key, value in project.items() if key != "steps"}
                | {"settings": project_settings.merged(project["settings"], {}), "steps": steps, "running": self.running(project["id"]), "layout": project.get("layout")})

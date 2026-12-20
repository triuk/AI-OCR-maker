"""Seam 1: the intervention log, every intervention in a project in the order made (ocrmaker.interventions)."""
from __future__ import annotations

import pytest

from fakes import BlockingStep, RecordingStep
from ocrmaker import regions
from ocrmaker.store import ProjectStore
from ocrmaker.workflow import Workflow
from layout_pdfs import CROSSING, printed_pdf
from test_layout_review import kept, started
from test_review import MARKER, reviewed_project
from test_text_layer_removal import invisible_layer_pdf


@pytest.fixture(scope="module")
def pdf(tmp_path_factory):
    """The two crossing pages of the layout round tests (test_layout_review)."""
    return printed_pdf(tmp_path_factory.mktemp("rounds") / "zpravodaj-2000-05.pdf", [CROSSING, CROSSING])


@pytest.fixture
def reviewed(tmp_path, language_provider):
    """A project run up to manual review, with two illegible markers left (test_review)."""
    return reviewed_project(tmp_path, language_provider)


def kinds(workflow, project_id) -> list[str]:
    return [entry["kind"] for entry in workflow.store.interventions(project_id)]


def test_a_new_project_log_starts_with_the_opening_entry(workflow, source_pdf):
    project = workflow.create(source_pdf, settings={"language": "slk"})

    [opening] = workflow.store.interventions(project["id"])

    assert opening["kind"] == "opened"
    assert opening["source"] == "zpravodaj-2000-05.pdf" and opening["pages"] == 2
    assert opening["settings"]["language"] == "slk"
    assert opening["time"]


def test_a_settings_change_records_the_old_and_new_value_of_each_changed_key(workflow, source_pdf):
    project = workflow.create(source_pdf, settings={"language": "ces"})

    workflow.update_settings(project["id"], {"language": "slk", "ai_reading": False})
    workflow.update_settings(project["id"], {"language": "slk"})

    entries = workflow.store.interventions(project["id"])
    assert [entry["kind"] for entry in entries] == ["opened", "settings"]
    assert entries[1]["changes"] == {"language": {"before": "ces", "after": "slk"}}


def test_a_duplicated_project_starts_with_only_its_opening_entry(workflow, source_pdf):
    project = workflow.create(source_pdf)
    workflow.update_settings(project["id"], {"language": "slk"})

    copy = workflow.store.duplicate(project["id"], {"name": "kopie", "settings": {**project["settings"],
                                                                                  "language": "pol"}})

    [opening] = workflow.store.interventions(copy["id"])
    assert opening["kind"] == "opened" and opening["settings"]["language"] == "pol"
    assert kinds(workflow, project["id"]) == ["opened", "settings"]


def test_every_manual_correction_and_revert_adds_an_entry_with_before_and_after(reviewed):
    workflow, project = reviewed
    pid = project["id"]
    item = workflow.review_queue(pid)["items"][0]
    clean = next(word for line in workflow.review_page(pid, 0)["articles"][0]["blocks"][0]["lines"]
                 for word in line if word["text"] == "Knihovna")

    first = workflow.correct(pid, item["page"], item["id"], "čtvrtka", source="queue")
    workflow.correct(pid, item["page"], item["id"], "čtvrtek")
    deleted = workflow.correct(pid, 0, clean["target"], "", source="word")
    workflow.revert_correction(pid, deleted["id"])

    entries = workflow.store.interventions(pid)[1:]
    assert [(entry["kind"], entry["action"], entry["before"], entry["after"], entry["source"]) for entry in entries] == [
        ("correction", "set", MARKER, "čtvrtka", "queue"),
        ("correction", "set", MARKER, "čtvrtek", "word"),
        ("correction", "set", "Knihovna", "", "word"),
        ("correction", "revert", "Knihovna", "Knihovna", None)]
    assert [entry["replaced"] for entry in entries] == [
        [], [{"correction": first["id"], "text": "čtvrtka"}], [], [{"correction": deleted["id"], "text": ""}]]
    assert {entry["correction"] for entry in entries[:2]} == {first["id"]}
    assert entries[0]["ids"] == item["ids"] and entries[0]["bbox"] == item["bbox"]
    assert entries[2]["ids"] == [clean["target"]] and entries[2]["bbox"] == clean["bbox"]
    assert all(entry["type"] == "text" and entry["page"] == 0 for entry in entries)


def test_typing_the_automatic_text_back_is_a_set_that_removes_the_correction(reviewed):
    workflow, project = reviewed
    pid = project["id"]
    item = workflow.review_queue(pid)["items"][0]
    first = workflow.correct(pid, item["page"], item["id"], "čtvrtek", source="queue")

    assert workflow.correct(pid, item["page"], item["id"], MARKER, source="queue") is None

    entry = workflow.store.interventions(pid)[-1]
    assert (entry["action"], entry["correction"], entry["before"], entry["after"], entry["source"]) == (
        "set", first["id"], MARKER, MARKER, "queue")
    assert entry["ids"] == item["ids"] and entry["replaced"] == [{"correction": first["id"], "text": "čtvrtek"}]


def test_region_notes_and_their_revert_add_entries(reviewed):
    workflow, project = reviewed
    pid = project["id"]

    note = workflow.add_note(pid, 0, [40, 60, 200, 120], "Ověřit jméno.")
    workflow.edit_note(pid, note["id"], "Jméno ověřit v kronice.")
    workflow.revert_correction(pid, note["id"])

    entries = workflow.store.interventions(pid)[1:]
    assert [(entry["action"], entry["type"], entry["after"], entry["replaced"]) for entry in entries] == [
        ("set", "note", "Ověřit jméno.", []),
        ("set", "note", "Jméno ověřit v kronice.", [{"correction": note["id"], "text": "Ověřit jméno."}]),
        ("revert", "note", None, [{"correction": note["id"], "text": "Jméno ověřit v kronice."}])]
    assert all(entry["bbox"] == [40, 60, 200, 120] and entry["ids"] == [] and entry["before"] is None
               for entry in entries)


def test_a_rerun_that_discards_corrections_keeps_every_earlier_entry(reviewed):
    workflow, project = reviewed
    pid = project["id"]
    item = workflow.review_queue(pid)["items"][0]
    workflow.correct(pid, item["page"], item["id"], "čtvrtek", source="queue")
    workflow.add_note(pid, 0, [40, 60, 200, 120], "Ověřit jméno.")

    impact = workflow.rerun_impact(pid, "problems")
    workflow.rerun(pid, "problems", discard_corrections=2, corrections_revision=impact["corrections_revision"])

    assert workflow.corrections(pid) == []
    entries = workflow.store.interventions(pid)
    assert [entry["kind"] for entry in entries] == ["opened", "correction", "correction", "rerun"]
    assert {key: entries[-1][key] for key in ("step", "discarded", "fresh")} == {
        "step": "problems", "discarded": 2, "fresh": False}


def test_stopping_a_run_records_the_step_it_stopped(library, source_pdf):
    blocking = BlockingStep("ocr")
    workflow = Workflow(ProjectStore(library), steps={"import": RecordingStep("import"), "ocr": blocking})
    project = workflow.create(source_pdf)
    workflow.start(project["id"])
    assert blocking.entered.wait(5)

    workflow.stop(project["id"])
    workflow.stop(project["id"])  # asked twice, stopped once
    workflow.wait(project["id"], timeout=5)
    workflow.stop(project["id"])  # nothing runs any more: no intervention

    entries = workflow.store.interventions(project["id"])
    assert [(entry["kind"], entry.get("step")) for entry in entries] == [("opened", None), ("stop", "ocr")]


def test_removing_an_earlier_text_layer_is_one_entry_with_the_layer_it_removed(library, tmp_path):
    workflow = Workflow(ProjectStore(library), steps={"import": RecordingStep("import")})
    project = workflow.create(invisible_layer_pdf(tmp_path / "older-ocr.pdf"))

    workflow.remove_text_layer(project["id"])

    entries = workflow.store.interventions(project["id"])
    assert [entry["kind"] for entry in entries] == ["opened", "text_layer_removed"]
    assert entries[1]["pages"] == [1, 2] and entries[1]["words"] > 0


def layout_entries(workflow, project_id) -> list[dict]:
    return [entry for entry in workflow.store.interventions(project_id) if entry["kind"].startswith("layout")]


def test_a_layout_round_and_the_approval_record_each_changed_page_but_not_the_editor_autosaves(tmp_path, pdf):
    workflow, provider, project = started(tmp_path, pdf)
    pid = project["id"]
    proposal = workflow.layout(pid)["pages"][0]["proposal"]
    parts = workflow.layout(pid)["pages"][0]["parts"]
    parts[1]["regions"][1]["locked"] = False
    workflow.edit_layout(pid, 0, parts)
    workflow.layout_note(pid, 0, "2b")
    workflow.layout_note(pid, 0, "2b je inzerát")
    # page 1 changed with every region locked: no round sends it, approval takes it as drawn
    second = workflow.layout(pid)["pages"][1]["parts"]
    second[0]["kind"] = "ad"
    workflow.edit_layout(pid, 1, second)
    assert layout_entries(workflow, pid) == []
    provider.on(regions.REDO_PURPOSE, {"parts": [
        {"kind": "article", "title": "Oprava školy", "regions": kept("1a", "1b")},
        {"kind": "article", "title": "Nové knihy", "regions": kept("2a")},
        {"kind": "ad", "title": "Čtenáři", "regions": kept("2b")}]})

    workflow.process_layout(pid)

    [sent] = layout_entries(workflow, pid)
    assert (sent["kind"], sent["trigger"], sent["page"], sent["round"]) == ("layout_page", "round", 0, 1)
    assert sent["before"] == proposal and sent["after"] == {"parts": parts, "note": "2b je inzerát"}

    redone = workflow.layout(pid)["pages"][0]["proposal"]
    workflow.approve_layout(pid)

    entries = layout_entries(workflow, pid)[1:]
    assert [(entry["kind"], entry.get("trigger"), entry.get("page"), entry.get("round")) for entry in entries] == [
        ("layout_page", "approval", 1, 1), ("layout_approved", None, None, 2)]
    assert entries[0]["after"] == {"parts": second, "note": ""}
    assert entries[0]["before"] != entries[0]["after"]["parts"]
    assert redone != proposal  # page 0, untouched in round 2, is not recorded again


def test_automatic_approval_is_no_intervention(tmp_path, pdf):
    workflow, _, project = started(tmp_path, pdf, settings={"layout_auto_approve": True})

    assert project["layout"] == "approved"
    assert kinds(workflow, project["id"]) == ["opened"]


def test_a_layout_edit_after_approval_records_the_corrections_it_discards(reviewed):
    workflow, project = reviewed
    pid = project["id"]
    item = workflow.review_queue(pid)["items"][0]
    workflow.correct(pid, item["page"], item["id"], "čtvrtek")

    workflow.layout_note(pid, 0, "Nadpis chybí.", discard_corrections=1,
                         corrections_revision=workflow.layout(pid)["corrections_revision"])

    assert kinds(workflow, pid) == ["opened", "correction", "layout_reopened"]
    assert workflow.store.interventions(pid)[-1]["discarded"] == 1

"""The fixed workflow: eleven steps in order, and discovery of the steps implemented so far.

A step is implemented by adding the module `ocrmaker/steps/<id>_step.py` with a module-level `STEP`,
an instance of `ocrmaker.step.Step` whose `id` matches its definition below. Nothing else needs to change:
`implementations()` finds the module, and a step without a module stays pending and is skipped by a run.
"""
from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass

from ..step import Step


@dataclass(frozen=True)
class StepDefinition:
    id: str
    label: str  # Czech, shown on the workflow tile
    # A manual step is where an automatic run stops and waits for the user.
    manual: bool = False
    # Czech label of the step group (GLOSSARY) whose one workflow tile stands for this step and its neighbours.
    group: str | None = None

    @property
    def module(self) -> str:
        return f"{__name__}.{self.id}_step"


READING_GROUP = "Čtení a doplnění textu"

STEPS = (
    StepDefinition("import", "Import"),
    StepDefinition("prepare", "Příprava obrazu"),
    StepDefinition("regions", "Rozvržení"),
    StepDefinition("ocr", "Čtení textu", group=READING_GROUP),
    StepDefinition("layout", "Bloky", group=READING_GROUP),
    StepDefinition("order", "Pořadí čtení", group=READING_GROUP),
    StepDefinition("problems", "Detekce problémů", group=READING_GROUP),
    StepDefinition("reconstruct", "AI rekonstrukce", group=READING_GROUP),
    StepDefinition("lookup", "Dohledání na webu", group=READING_GROUP),
    StepDefinition("review", "Ruční kontrola", manual=True),
    StepDefinition("export", "Export"),
)
STEP_IDS = tuple(step.id for step in STEPS)
DEFINITIONS = {step.id: step for step in STEPS}


def implementations() -> dict[str, Step]:
    """The step implementations shipped with the application, keyed by step id."""
    found = {}
    for definition in STEPS:
        if importlib.util.find_spec(definition.module) is None:
            continue
        step = importlib.import_module(definition.module).STEP
        if step.id != definition.id:
            raise RuntimeError(f"{definition.module} implements step {step.id!r}, expected {definition.id!r}")
        found[definition.id] = step
    return found

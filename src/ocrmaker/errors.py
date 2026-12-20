"""Domain exceptions; their messages are Czech because the UI shows them as they are."""
from __future__ import annotations


class Conflict(RuntimeError):
    """The request clashes with the project's current state, such as a run already in progress."""


class ConfirmationRequired(Conflict):
    """The person has not confirmed the current manual work an operation would discard."""

    def __init__(self, message: str, corrections: int, layout: dict | None = None,
                 corrections_revision: str | None = None):
        super().__init__(message)
        self.corrections = corrections
        self.layout = layout
        self.corrections_revision = corrections_revision


class StepError(RuntimeError):
    """A step failed for a reason the user can act on; earlier results stay intact.

    action names a workflow operation the stop offers (e.g. "remove_text_layer"); it is kept in the step state.
    """

    def __init__(self, message: str, *, action: str | None = None):
        super().__init__(message)
        self.action = action


class StepInterrupted(RuntimeError):
    """The user stopped the run; the interrupted step returns to pending."""

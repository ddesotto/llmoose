"""Typed reasons a match stopped, and whether a later run may continue it."""

from __future__ import annotations

FAILURE_KINDS = (
    "invalid_output", "truncated", "provider_error", "model_mismatch", "step_limit",
    "interrupted", "outcome_unknown", "not_started", "budget_halt", "other",
)
# Stops caused by the environment rather than play: a rerun may continue them.
PAUSE_KINDS = frozenset({"provider_error", "model_mismatch", "budget_halt", "interrupted"})
# Stops that leave the frozen protocol in doubt: the whole queue must halt.
HALT_KINDS = frozenset({"model_mismatch", "budget_halt"})
PAUSE_EXIT_CODE = 75


class StepLimitExceeded(RuntimeError):
    failure_kind = "step_limit"


class BudgetHalt(RuntimeError):
    """Raised before a request once a local spending or time limit is reached."""

    failure_kind = "budget_halt"

    def __init__(self, reason: str) -> None:
        super().__init__(f"Local limit reached ({reason}); no request was sent")
        self.reason = reason


def classify(exc: BaseException) -> tuple[str, int | None]:
    """Return (failure_kind, failing seat or None) from the exception's own type."""
    if isinstance(exc, KeyboardInterrupt):
        return "interrupted", None
    kind = getattr(exc, "failure_kind", None)
    seat = getattr(exc, "seat", None)
    return (kind if kind in FAILURE_KINDS else "other"), seat

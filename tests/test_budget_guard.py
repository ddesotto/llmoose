"""Spending guard limits and its append-only request ledger."""

from __future__ import annotations

import pytest

from llmoose.benchmark.budget import Limits, SpendingGuard
from llmoose.simulation.failures import BudgetHalt


def _usage_record(cost):
    usage = {"prompt_tokens": 10, "completion_tokens": 2}
    if cost is not None:
        usage["cost"] = cost
    return {"status": "chosen", "seat": 0, "model": "m", "usage": usage}


def test_guard_counts_unreported_cost_as_unknown_and_survives_restart(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    guard = SpendingGuard(ledger, Limits(max_cost_usd=0.05))
    guard.record(_usage_record(0.02))
    guard.record(_usage_record(None))
    guard.record({"status": "forced", "seat": 0})
    guard.check()
    totals = guard.totals()
    assert (totals["requests"], totals["requests_without_cost"]) == (2, 1)
    assert totals["reported_cost_usd"] == 0.02
    with ledger.open("a") as handle:
        handle.write('{"torn":')
    restarted = SpendingGuard(ledger, Limits(max_cost_usd=0.04))
    assert restarted.requests == 2
    restarted.record(_usage_record(0.02))
    with pytest.raises(BudgetHalt) as halt:
        restarted.check()
    assert halt.value.reason == "budget:cost"


def test_wall_clock_limit_spans_one_invocation(tmp_path):
    now = [0.0]
    guard = SpendingGuard(tmp_path / "l.jsonl", Limits(max_wall_seconds=10), clock=lambda: now[0])
    guard.check()
    now[0] = 10.0
    with pytest.raises(BudgetHalt, match="wall_clock"):
        guard.check()


def test_limits_reject_nonpositive_values():
    with pytest.raises(ValueError):
        Limits(max_requests=0)

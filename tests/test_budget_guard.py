"""Spending guard, pause-and-resume under a budget halt, and v2 failure rows."""

from __future__ import annotations

import json
from io import BytesIO

import pytest

from llmoose.agents.providers import Completion
from llmoose.benchmark.budget import Limits, SpendingGuard
from llmoose.benchmark.runner import benchmark_command
from llmoose.simulation.failures import BudgetHalt
from llmoose.simulation.validation import validate_run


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


def _install_transport(monkeypatch, requests):
    class FakeOpener:
        def open(self, request, timeout):
            payload = json.loads(request.data)
            requests.append(payload["model"])
            menu = payload["messages"][1]["content"].split("Legal actions (ID: meaning):\n")[1]
            choices = dict(line.strip().split(": ", 1) for line in menu.splitlines())
            chosen = next(
                (key for kind in ("no mus", "órdago", "call", "bet", "pass", "fold")
                 for key, meaning in choices.items() if meaning.startswith(kind)),
                next(iter(choices)),
            )
            return BytesIO(json.dumps({
                "model": payload["model"] + "-20261201",
                "choices": [{"message": {"content": json.dumps({"action_id": int(chosen)})}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3, "cost": 0.001},
            }).encode())

    monkeypatch.setattr("llmoose.agents.providers.build_opener", lambda *_: FakeOpener())


def _suite_args(output, *limits):
    return [
        "--suite-id", "guarded", "--seeds", "12",
        "--candidate", "llm", "--model", "cand/a", "--base-url", "http://localhost:8001/v1",
        "--participant-id", "a",
        "--opponent", "llm", "--opponent-model", "opp/b",
        "--opponent-base-url", "http://localhost:8002/v1",
        "--target-score", "4", "--max-steps", "200", "--output", str(output), *limits,
    ]


def test_budget_halt_pauses_mid_game_and_resumes_without_double_counting(tmp_path, monkeypatch):
    requests = []
    _install_transport(monkeypatch, requests)
    output = tmp_path / "suite"
    assert benchmark_command(_suite_args(output, "--max-requests", "2")) == 1
    assert len(requests) == 2
    summary = json.loads((output / "summary.json").read_text())
    first, second = summary["jobs"]
    assert (first["validation_status"], first["failure_kind"]) == ("partial", "budget_halt")
    assert (first["stop_reason"], first["failing_side"]) == ("budget:requests", "none")
    assert first["scores"] == [0, 0]
    assert first["candidate_llm_metrics"]["requests"] + first["opponent_llm_metrics"]["requests"] == 2
    assert (second["failure_kind"], second["run_dir"]) == ("not_started", None)
    assert second["stop_reason"] == "budget:requests"
    assert summary["halted"]["stop_reason"] == "budget:requests"
    manifest = json.loads((output / "benchmark.json").read_text())
    assert manifest["schema_version"] == 2
    assert manifest["sides"]["candidate"]["participant_id"] == "a"
    assert manifest["sides"]["opponent"]["participant_id"] == "opp/b"

    # Raising the limit is not a protocol change: the same suite resumes.
    assert benchmark_command(_suite_args(output, "--max-requests", "100000")) == 0
    summary = json.loads((output / "summary.json").read_text())
    assert summary["halted"] is None
    assert all(job["complete"] and job["failure_kind"] is None for job in summary["jobs"])
    assert all(job["assisted_actions"] == {"candidate": 0, "opponent": 0} for job in summary["jobs"])
    job = summary["jobs"][0]
    assert job["candidate_resolved_models"] == ["cand/a-20261201"]
    assert job["opponent_resolved_models"] == ["opp/b-20261201"]
    for row in summary["jobs"]:
        assert validate_run(output / row["run_dir"])["status"] == "finalized"
    ledger = (output / "ledger.jsonl").read_text().splitlines()
    assert len(ledger) == len(requests)
    assert {json.loads(line)["job_id"] for line in ledger} == {r["job_id"] for r in summary["jobs"]}
    assert {json.loads(line)["participant_id"] for line in ledger} == {"a", "opp/b"}


def test_truncated_strict_output_is_a_forfeit_kind_attributed_to_its_side(tmp_path, monkeypatch):
    def truncated(_messages):
        return Completion("", finish_reason="length")

    monkeypatch.setattr("llmoose.cli._build_provider", lambda *_, **__: truncated)
    output = tmp_path / "truncated"
    assert benchmark_command([
        "--suite-id", "trunc", "--seeds", "12", "--candidate", "llm", "--model", "cand/a",
        "--base-url", "http://localhost:8001/v1",
        "--opponent", "conservative", "--target-score", "4", "--output", str(output),
    ]) == 1
    summary = json.loads((output / "summary.json").read_text())
    assert [job["failure_kind"] for job in summary["jobs"]] == ["truncated", "truncated"]
    assert [job["failing_side"] for job in summary["jobs"]] == ["candidate", "candidate"]
    assert summary["failure_kinds"] == {"truncated": 2}

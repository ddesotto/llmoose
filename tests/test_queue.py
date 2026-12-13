"""Round-robin queue: stable layout, resume without duplicates, and halts."""

from __future__ import annotations

import json

import pytest
from test_competition import _fake_openrouter

from llmoose.benchmark.budget import Limits, SpendingGuard
from llmoose.benchmark.competition import load_competition, plan
from llmoose.benchmark.queue import queue_command, run_queue
from llmoose.simulation.validation import validate_run


@pytest.fixture
def manifest():
    return load_competition()


@pytest.fixture
def requests(monkeypatch, manifest):
    sent = []
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    monkeypatch.setattr(
        "llmoose.agents.providers.build_opener", lambda *_: _fake_openrouter(manifest, sent)()
    )
    return sent


def _run(stage, manifest, **limits):
    guard = SpendingGuard(stage / "ledger.jsonl", Limits(**limits))
    return run_queue(stage, manifest, "smoke", guard)


def _summaries(stage):
    return {
        path.parent.name: json.loads(path.read_text())
        for path in sorted((stage / "pairs").glob("*/summary.json"))
    }


def test_smoke_queue_completes_and_rerun_reuses_every_game(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    rows, halted = _run(stage, manifest)
    assert halted is None
    assert [row["status"] for row in rows] == ["completed"] * 3
    queue = json.loads((stage / "queue.json").read_text())
    assert queue["participants"] == [m["name"] for m in manifest["models"]]
    assert queue["planned_games"] == 6 and queue["track"] == "smoke"
    job_ids = {
        job["job_id"] for summary in _summaries(stage).values() for job in summary["jobs"]
    }
    assert job_ids == {job["job_id"] for job in plan(manifest, "smoke")}
    for name, summary in _summaries(stage).items():
        suite = json.loads((stage / "pairs" / name / "benchmark.json").read_text())
        assert [suite["sides"][s]["participant_id"] for s in ("candidate", "opponent")] == name.split("~")
        for job in summary["jobs"]:
            assert job["complete"] and job["failure_kind"] is None
            assert validate_run(stage / "pairs" / name / job["run_dir"])["status"] == "finalized"
    sent = len(requests)
    assert len((stage / "ledger.jsonl").read_text().splitlines()) == sent
    _run(stage, manifest)
    assert len(requests) == sent


def test_budget_halt_spans_pairings_and_resumes_after_raising_the_cap(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    rows, halted = _run(stage, manifest, max_requests=3)
    assert halted["stop_reason"] == "budget:requests"
    assert [row["status"] for row in rows] == ["halted"] * 3
    jobs = [job for s in _summaries(stage).values() for job in s["jobs"]]
    assert sum(job["failure_kind"] == "budget_halt" for job in jobs) == 1
    assert sum(job["failure_kind"] == "not_started" for job in jobs) == 5
    assert len(requests) == 3
    rows, halted = _run(stage, manifest, max_requests=100_000)
    assert halted is None and [row["status"] for row in rows] == ["completed"] * 3
    assert len((stage / "ledger.jsonl").read_text().splitlines()) == len(requests)


def test_model_mismatch_halts_the_whole_queue(tmp_path, monkeypatch, manifest):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    monkeypatch.setattr(
        "llmoose.agents.providers.build_opener",
        lambda *_: _fake_openrouter(manifest, [], wrong_provider=True)(),
    )
    stage = tmp_path / "smoke"
    rows, halted = _run(stage, manifest)
    assert halted["failure_kind"] == "model_mismatch"
    jobs = [job for s in _summaries(stage).values() for job in s["jobs"]]
    assert [job["failure_kind"] for job in jobs].count("model_mismatch") == 1
    assert [job["failure_kind"] for job in jobs].count("not_started") == 5
    paused = next(job for job in jobs if job["failure_kind"] == "model_mismatch")
    assert paused["failing_side"] in {"candidate", "opponent"}


def test_changed_source_refuses_to_continue_a_queue(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest, max_requests=1)
    queue = json.loads((stage / "queue.json").read_text())
    queue["source_sha256"] = "older-source"
    (stage / "queue.json").write_text(json.dumps(queue))
    with pytest.raises(ValueError, match="source_sha256"):
        _run(stage, manifest)


def test_publication_requires_a_cost_cap(tmp_path, capsys):
    with pytest.raises(SystemExit):
        queue_command(["--track", "publication", "--root", str(tmp_path)])
    assert "--max-cost-usd" in capsys.readouterr().err


def test_queue_refuses_to_start_when_the_catalog_preflight_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    monkeypatch.setattr(
        "llmoose.benchmark.queue.check_catalog", lambda manifest: ["x: alias now resolves to 'y'"]
    )
    with pytest.raises(SystemExit) as error:
        queue_command(["--track", "smoke", "--root", str(tmp_path)])
    assert error.value.code == 2
    assert "alias now resolves" in capsys.readouterr().err
    assert not any(tmp_path.iterdir())


def test_unreachable_catalog_fails_closed(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")

    def offline(manifest):
        raise OSError("offline")

    monkeypatch.setattr("llmoose.benchmark.queue.check_catalog", offline)
    with pytest.raises(SystemExit):
        queue_command(["--track", "smoke", "--root", str(tmp_path)])
    assert "Catalog preflight failed" in capsys.readouterr().err

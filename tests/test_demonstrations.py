import json

import pytest
from test_competition import _fake_openrouter

from llmoose.benchmark.competition import load_competition, plan, play_args
from llmoose.cli import play_command
from llmoose.training.demonstrations import run_demonstrations, target


def _play(tmp_path, monkeypatch, seed):
    manifest = load_competition()
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    monkeypatch.setattr("llmoose.agents.providers.build_opener", lambda *_: _fake_openrouter(manifest, [])())
    job = {**plan(manifest, "smoke")[0], "seed": seed}
    run = tmp_path / f"run-{seed}"
    assert play_command(play_args(manifest, job, str(run))) == 0
    return run


def test_training_run_exports_chosen_decisions_with_provenance(tmp_path, monkeypatch):
    run = _play(tmp_path, monkeypatch, seed=7)
    records = run_demonstrations(run)
    decisions = [json.loads(line) for line in (run / "decisions.jsonl").read_text().splitlines()]
    assert len(records) == sum(d["status"] == "chosen" for d in decisions) > 0
    for r in records:
        assert [m["role"] for m in r["messages"]] == ["system", "user"]
        assert r["target"] == target(r["chosen_id"]) and r["chosen_id"] in r["legal_ids"]
        assert r["seed"] == 7 and r["source"]["run_id"]
    assert len({r["id"] for r in records}) == len(records)


def test_evaluation_deals_are_refused(tmp_path, monkeypatch):
    run = _play(tmp_path, monkeypatch, seed=1000)
    with pytest.raises(ValueError, match="not a training deal"):
        run_demonstrations(run)

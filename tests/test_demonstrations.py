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


def test_sft_split_keeps_seeds_together_and_grades_answers():
    from llmoose.training.tinker_sft import grade, split_by_seed

    records = [dict(id=str(i), seed=i % 3, legal_ids=[0, 1], chosen_id=1, prompt_version=5) for i in range(9)]
    train, held = split_by_seed(records, {2})
    assert {r["seed"] for r in train} == {0, 1} and {r["seed"] for r in held} == {2}
    assert grade('{"action_id": 1}', records[0]) == dict(parsed=True, legal=True, agrees=True, chosen=1)
    assert grade('{"action_id": 0}', records[0])["agrees"] is False
    assert grade('{"action_id": 7}', records[0])["legal"] is False
    assert grade("I pick 1", records[0])["parsed"] is False
    assert grade(None, records[0])["parsed"] is False

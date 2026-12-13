import copy
import json
from io import BytesIO

import pytest
from test_artifacts import _cut_after

from llmoose.benchmark.competition import (
    COMPETITIONS,
    FROZEN_SHA256,
    check_catalog,
    load_competition,
    load_competition_by_sha256,
    plan,
    play_args,
    validate,
)
from llmoose.benchmark.contract import fingerprint, load_data
from llmoose.cli import play_command
from llmoose.simulation.failures import PAUSE_EXIT_CODE
from llmoose.simulation.validation import validate_run


@pytest.fixture
def manifest():
    return load_competition()


def test_frozen_manifest_defines_three_models_and_both_tracks(manifest):
    assert fingerprint(load_data("competition_v1.json")) == FROZEN_SHA256
    assert len(manifest["models"]) == 3
    assert len(plan(manifest, "smoke")) == 6
    jobs = plan(manifest, "publication")
    assert len(jobs) == 30
    assert len({job["job_id"] for job in jobs}) == 30
    for seed in manifest["tracks"]["publication"]["seeds"]:
        for pairing in {tuple(job["pairing"]) for job in jobs}:
            mirrored = [j["teams"] for j in jobs if j["seed"] == seed and tuple(j["pairing"]) == pairing]
            assert sorted(mirrored) == sorted([list(pairing), list(reversed(pairing))])


def test_v2_freezes_eight_small_models_on_fresh_seeds(manifest):
    v2 = load_competition("v2")
    filename, frozen = COMPETITIONS["v2"]
    assert fingerprint(load_data(filename)) == frozen
    assert len(v2["models"]) == 8 and "gpt-6.1-terra" not in {m["name"] for m in v2["models"]}
    assert len(plan(v2, "publication")) == 28 * 5 * 2
    assert not set(v2["tracks"]["publication"]["seeds"]) & set(manifest["tracks"]["publication"]["seeds"])
    assert v2["settings"] == {**manifest["settings"], "compute_note": v2["settings"]["compute_note"]}


def test_competitions_are_found_by_hash():
    for version, (_, frozen) in COMPETITIONS.items():
        assert load_competition_by_sha256(frozen) == load_competition(version)
    with pytest.raises(ValueError, match="unknown competition"):
        load_competition_by_sha256("0" * 64)
    with pytest.raises(ValueError, match="Unknown competition"):
        load_competition("v9")


def _broken(manifest, change):
    edited = copy.deepcopy(manifest)
    change(edited)
    return edited


@pytest.mark.parametrize("change,message", [
    (lambda m: m["models"][0].update(model="MODEL"), "real provider model ID"),
    (lambda m: m["models"][1].update(model=m["models"][0]["model"]), "distinct"),
    (lambda m: m["models"][0].update(provider=" "), "provider pin"),
    (lambda m: m["models"][0].pop("temperature_note"), "vendor source"),
    (lambda m: m["settings"].update(reasoning_max_tokens=16384), "reasoning budget"),
    (lambda m: m["tracks"]["publication"].update(seeds=[2000, 2000]), "unique"),
    (lambda m: m["tracks"]["publication"].update(seeds=[5000]), "outside"),
    (lambda m: m["tracks"]["smoke"].update(deal_group="train", seeds=[1]), "training"),
    (lambda m: m["tracks"]["smoke"].update(deal_group="test", seeds=[2000]), "share seeds"),
    (lambda m: m["failure_policy"].update(invalid_output="exclude"), "failure kinds"),
    (lambda m: m["failure_policy"].pop("budget_halt"), "failure kinds"),
])
def test_validator_rejects_ambiguous_competitions(manifest, change, message):
    with pytest.raises(ValueError, match=message):
        validate(_broken(manifest, change))


def test_manifest_drift_is_refused(monkeypatch, manifest):
    edited = _broken(manifest, lambda m: m["settings"].update(max_tokens=1))
    monkeypatch.setattr("llmoose.benchmark.competition.load_data", lambda _: edited)
    with pytest.raises(ValueError, match="drift"):
        load_competition()


def _catalog(manifest, **overrides):
    models = {m["model"]: {
        "id": m["model"], "canonical_slug": m["accepted_response_models"][-1],
        "supported_parameters": ["temperature"] if m["temperature"] is not None else [],
    } for m in manifest["models"]}
    tags = {m["model"]: [m["provider"]] for m in manifest["models"]}
    limits, unreasoning = {}, set()
    for model, change in overrides.items():
        if change.pop("no_reasoning", False):
            unreasoning.add(model)
        if "tags" in change:
            tags[model] = change.pop("tags")
        if "max_out" in change:
            limits[model] = change.pop("max_out")
        models[model].update(change)

    def fetch(url):
        if url.endswith("/models"):
            return {"data": list(models.values())}
        model = next(m for m in tags if url.endswith(f"/models/{m}/endpoints"))
        return {"data": {"endpoints": [
            {"tag": t, "max_completion_tokens": limits.get(model),
             "supported_parameters": ["temperature"] + ([] if model in unreasoning else ["reasoning"])}
            for t in tags[model]
        ]}}
    return fetch


def test_catalog_preflight_detects_alias_and_provider_drift(manifest):
    assert check_catalog(manifest, _catalog(manifest)) == []
    first, second = manifest["models"][0]["model"], manifest["models"][1]["model"]
    problems = check_catalog(manifest, _catalog(
        manifest, **{first: {"canonical_slug": "new-snapshot"}, second: {"tags": ["other"]}}
    ))
    assert len(problems) == 2
    assert "new-snapshot" in problems[0] and "no longer serves" in problems[1]
    capped = check_catalog(manifest, _catalog(manifest, **{first: {"max_out": 4096}}))
    assert capped == [f"{manifest['models'][0]['name']}: provider caps output below max_tokens"]
    no_budget = check_catalog(manifest, _catalog(manifest, **{first: {"no_reasoning": True}}))
    assert no_budget == [f"{manifest['models'][0]['name']}: provider does not accept a reasoning budget"]


def _fake_openrouter(manifest, requests, *, wrong_provider=False):
    by_model = {m["model"]: m for m in manifest["models"]}

    class FakeOpener:
        def open(self, request, timeout):
            payload = json.loads(request.data)
            requests.append(payload)
            lines = payload["messages"][1]["content"].split("Legal actions (ID: meaning):\n")[1]
            menu = dict(line.strip().split(": ", 1) for line in lines.splitlines())
            chosen = int(next((k for kind in ("no mus", "pass", "fold")
                               for k, v in menu.items() if v.split(" — ")[0] == kind), next(iter(menu))))
            pinned = by_model[payload["model"]]
            return BytesIO(json.dumps({
                "model": pinned["model"],
                **({"provider": "Elsewhere"} if wrong_provider else {}),
                "choices": [{"message": {"content": json.dumps({"action_id": chosen})},
                             "finish_reason": "stop"}],
            }).encode())
    return FakeOpener


def _smoke_job(manifest):
    return next(j for j in plan(manifest, "smoke") if "gpt-6.1-terra" in j["teams"])


def test_planned_game_runs_with_pins_and_resumes_with_them(tmp_path, monkeypatch, manifest):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    requests = []
    job = _smoke_job(manifest)
    run = tmp_path / "run"
    monkeypatch.setattr("llmoose.agents.providers.build_opener",
                        lambda *_: _fake_openrouter(manifest, requests)())
    assert play_command(play_args(manifest, job, str(run))) == 0
    _cut_after(run, lambda row: row["record_type"] == "action_applied"
               and row["payload"]["action_index"] == 3, torn=True)
    before = len(requests)
    assert play_command(["--resume-run", str(run)]) == 0
    assert validate_run(run)["status"] == "finalized"
    assert len(requests) > before
    by_model = {m["model"]: m for m in manifest["models"]}
    for body in requests:
        pinned = by_model[body["model"]]
        assert body["provider"]["order"] == [pinned["provider"]]
        assert body["provider"]["allow_fallbacks"] is False
        assert body.get("temperature") == pinned["temperature"]
        assert body["reasoning"] == {"max_tokens": manifest["settings"]["reasoning_max_tokens"]}
    policies = json.loads((run / "manifest.json").read_text())["policies"]
    assert {p["reasoning_max_tokens"] for p in policies.values()} == {8000}
    assert {p["provider_order"] for p in policies.values()} == {
        by_model[m]["provider"] for m in {b["model"] for b in requests}
    }


def test_identity_mismatch_pauses_the_game_as_model_mismatch(tmp_path, monkeypatch, manifest):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    monkeypatch.setattr("llmoose.agents.providers.build_opener",
                        lambda *_: _fake_openrouter(manifest, [], wrong_provider=True)())
    run = tmp_path / "run"
    assert play_command(play_args(manifest, _smoke_job(manifest), str(run))) == PAUSE_EXIT_CODE
    records = [json.loads(line) for line in (run / "decisions.jsonl").read_text().splitlines()]
    assert records[-1]["status"] == "provider_error"
    assert "does not match pin" in records[-1]["error"]
    # The rejected response was billed: its identity and usage are kept.
    assert records[-1]["model"] in {m for x in manifest["models"] for m in x["accepted_response_models"]}
    assert "usage" in records[-1]
    pause = json.loads((run / "pause.json").read_text())
    assert pause["failure_kind"] == "model_mismatch"

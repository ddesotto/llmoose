"""Results table: failure policy, mirrored scores, bounds, bootstrap, ranks, and outputs."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter

import pytest
from test_competition import _fake_openrouter

from llmoose.benchmark.budget import Limits, SpendingGuard
from llmoose.benchmark.competition import load_competition
from llmoose.benchmark.leaderboard import (
    USAGE_FIELDS,
    benchmark_comparison,
    build,
    classify_game,
    leaderboard_command,
    order_ranks,
    pairing_stats,
    rank_ranges,
    render_markdown,
    spearman,
    telemetry,
    tournament_bootstrap,
    write_outputs,
)
from llmoose.benchmark.queue import run_queue

POLICY = load_competition()["failure_policy"]
PAIR = ("a", "b")


def _classify(*, running=False, paused=False, **overrides):
    raw = {
        "validation_status": "finalized", "failure_kind": None, "failing_side": "none",
        "assisted_actions": {"candidate": 0, "opponent": 0}, "complete": True, "candidate_won": True,
        **overrides,
    }
    return classify_game(raw, POLICY, PAIR, running=running, paused=paused)


def _failed(kind, **overrides):
    return _classify(complete=False, candidate_won=None, failure_kind=kind, **overrides)


def test_natural_result_is_scored_for_the_winner():
    assert _classify() == ("scored", "natural", "a", None)
    assert _classify(candidate_won=False)[2] == "b"


@pytest.mark.parametrize("kind", ["invalid_output", "truncated"])
def test_invalid_or_truncated_output_forfeits_to_the_other_side(kind):
    assert _failed(kind, failing_side="candidate") == ("scored", "forfeit", "b", kind)
    assert _failed(kind, failing_side="opponent") == ("scored", "forfeit", "a", kind)


def test_forfeit_without_a_known_side_is_excluded():
    assert _failed("invalid_output", failing_side="unknown") == ("excluded", None, None, "forfeit_unattributable")


def test_substituted_move_excludes_before_forfeit_or_win():
    substituted = {"candidate": 1, "opponent": 0}
    assert _classify(assisted_actions=substituted)[3] == "substituted_action"
    assert _failed("invalid_output", failing_side="opponent", assisted_actions=substituted)[3] == "substituted_action"
    assert _classify(assisted_actions={"candidate": None, "opponent": 0})[3] == "assistance_unknown"


@pytest.mark.parametrize(
    "kind", ["provider_error", "model_mismatch", "step_limit", "interrupted", "outcome_unknown", "other"]
)
def test_environment_failures_are_excluded_with_their_kind(kind):
    assert _failed(kind, validation_status="partial") == ("excluded", None, None, kind)


@pytest.mark.parametrize("kind", ["budget_halt", "not_started"])
def test_unplayed_games_are_not_run(kind):
    assert _failed(kind, validation_status="partial") == ("not_run", None, None, kind)


def test_only_an_unpaused_partial_game_in_a_running_pairing_is_running():
    partial = {"validation_status": "partial"}
    assert _failed("interrupted", running=True, **partial)[0] == "running"
    assert _failed("interrupted", running=True, paused=True, **partial)[0] == "excluded"
    assert _failed("interrupted", **partial)[0] == "excluded"


def test_invalid_evidence_and_unknown_failure_kinds():
    assert _failed("other", validation_status="invalid")[3] == "invalid_evidence"
    with pytest.raises(ValueError, match="does not cover"):
        _failed("mystery")


def _game(seed, team, state, winner=None, *, result=None, margin=None, reason=None):
    return {
        "seed": seed, "candidate_team": team, "state": state, "winner": winner, "reason": reason,
        "result": result or ("natural" if state == "scored" else None),
        "candidate": "a",
        "candidate_stone_margin": margin if margin is not None or state != "scored" else 0,
    }


def test_bounds_can_exclude_the_primary_score_and_flag_it():
    games = [
        _game(1, 0, "scored", "a", margin=3), _game(1, 1, "scored", "a", margin=2),
        _game(2, 0, "scored", "b", margin=-1), _game(2, 1, "excluded", reason="provider_error"),
    ]
    stats = pairing_stats(games, "a", "b", [1, 2])
    assert stats["win_rate"] == 1.0 and stats["complete_pairs"] == 1
    assert stats["bounds"] == [0.5, 0.75] and stats["primary_outside_bounds"]
    assert stats["natural_win_rate"] == pytest.approx(2 / 3)
    assert stats["mean_stone_margin"] == pytest.approx(4 / 3)
    assert stats["exclusions"] == {"provider_error": 1}


def test_unrun_games_stay_out_of_score_and_bounds():
    games = [
        _game(1, 0, "scored", "a"), _game(1, 1, "scored", "b"),
        _game(2, 0, "not_run", reason="budget_halt"), _game(2, 1, "not_run", reason="not_started"),
    ]
    stats = pairing_stats(games, "a", "b", [1, 2])
    assert stats["win_rate"] == 0.5 and stats["bounds"] == [0.5, 0.5] and stats["bounds_pairs"] == 1
    assert not stats["primary_outside_bounds"]
    assert stats["not_run"] == {"budget_halt": 1, "not_started": 1}


def test_forfeits_count_in_score_but_not_in_natural_rate_or_margin():
    games = [_game(1, 0, "scored", "a", result="forfeit"), _game(1, 1, "scored", "b", margin=-4)]
    stats = pairing_stats(games, "a", "b", [1])
    assert stats["win_rate"] == 0.5
    assert stats["natural_games"] == 1 and stats["natural_win_rate"] == 0.0
    assert stats["mean_stone_margin"] == -4


def test_tournament_bootstrap_skips_sparse_resamples():
    seeds = list(range(10))
    full = dict.fromkeys(seeds, 0.5)
    pair_values = {("a", "b"): full, ("a", "c"): full, ("b", "c"): {0: 1.0}}
    models, _ = tournament_bootstrap(pair_values, ["a", "b", "c"], seeds, [])
    assert models["a"] == {"ci": [0.5, 0.5], "note": None, "skipped": 0}
    assert models["b"]["ci"] is None and models["b"]["note"] == "too sparse"
    assert models["b"]["skipped"] > 100
    assert tournament_bootstrap(pair_values, ["a", "b", "c"], seeds, [])[0] == models


def test_rank_ranges_share_ranks_without_forcing_transitivity():
    differences = {
        ("a", "b"): {"ci": [-0.1, 0.3]}, ("a", "c"): {"ci": [0.1, 0.4]}, ("b", "c"): {"ci": [-0.05, 0.2]},
    }
    assert rank_ranges(["a", "b", "c"], differences) == {"a": [1, 2], "b": [1, 3], "c": [2, 3]}
    assert rank_ranges(["a", "b"], {("a", "b"): {"ci": None}}) == {"a": [1, 2], "b": [1, 2]}
    assert rank_ranges(["a", "b"], {("a", "b"): {"ci": [0.1, 0.2]}}) == {"a": [1, 1], "b": [2, 2]}


def _metrics(requests, seconds, **reported):
    usage = {f: {"reported_total": None, "requests_reporting": 0} for f in USAGE_FIELDS}
    usage.update({f: {"reported_total": total, "requests_reporting": n} for f, (total, n) in reported.items()})
    return {"requests": requests, "model_decisions": requests, "request_seconds": seconds, "usage": usage}


def test_unreported_usage_stays_unknown_and_coverage_is_explicit():
    silent = telemetry([_metrics(2, 1.0)])
    assert silent["usage"]["cost"]["reported_total"] is None
    assert silent["usage"]["cost"]["coverage"] == 0.0 and silent["mean_request_seconds"] == 0.5
    mixed = telemetry([_metrics(2, 1.0), _metrics(2, 1.0, cost=(0.01, 1))])
    assert mixed["usage"]["cost"] == {
        "reported_total": 0.01, "requests_reporting": 1, "coverage": 0.25, "mean_per_reporting_request": 0.01,
    }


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
    return run_queue(stage, manifest, "smoke", SpendingGuard(stage / "ledger.jsonl", Limits(**limits)))


def test_smoke_table_traces_every_game_and_ranks_nobody(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest)
    board = build(stage)
    assert board["warnings"] == []
    assert len(board["games"]) == 6
    assert all(g["state"] == "scored" and g["report_sha256"] and g["run_id"] for g in board["games"])
    assert board["banners"][0].startswith("SMOKE")
    by_name = {m["name"]: m for m in manifest["models"]}
    for name, row in board["models"].items():
        assert row["status"] == "provisional" and row["rank"] is None
        assert row["provisional_reasons"] == ["track is not scored"]
        assert row["games"] == {"planned": 4, "scored": 4, "excluded": 0, "not_run": 0, "running": 0}
        assert row["returned_models"]
        assert set(row["returned_models"]) <= set(by_name[name]["accepted_response_models"])
        assert row["telemetry"]["usage"]["cost"]["reported_total"] is None
        for c in row["cells"]:
            other = next(o for o in board["models"][c["opponent"]]["cells"] if o["opponent"] == name)
            assert c["win_rate"] + other["win_rate"] == 1
    assert board["spend"]["ledger"]["requests"] == board["spend"]["reports"]["requests"] == len(requests)
    write_outputs(board, tmp_path / "out")
    assert json.loads((tmp_path / "out" / "leaderboard.json").read_text())["schema"] == "llmoose.leaderboard"
    with (tmp_path / "out" / "games.csv").open() as handle:
        assert len(list(csv.DictReader(handle))) == 6
    with (tmp_path / "out" / "matrix.csv").open() as handle:
        assert len(list(csv.DictReader(handle))) == 6
    markdown = (tmp_path / "out" / "leaderboard.md").read_text()
    assert "not a leaderboard" in markdown and "| unknown |" in markdown


def test_budget_halt_leaves_games_not_run_and_no_scores(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest, max_requests=3)
    board = build(stage)
    assert Counter(g["state"] for g in board["games"]) == {"not_run": 6}
    assert Counter(g["reason"] for g in board["games"]) == {"budget_halt": 1, "not_started": 5}
    assert any(b.startswith("HALTED — budget_halt") for b in board["banners"])
    for row in board["models"].values():
        assert row["overall"] is None and row["bounds"] is None and row["overall_95ci"] is None
        assert any(r.startswith("no complete pair") for r in row["provisional_reasons"])


def test_protocol_difference_refuses_to_combine(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest)
    path = next((stage / "pairs").glob("*/benchmark.json"))
    suite = json.loads(path.read_text())
    suite["sides"]["opponent"]["sampling"]["temperature"] = 0.7
    path.write_text(json.dumps(suite))
    with pytest.raises(ValueError, match="sides.opponent.sampling.temperature"):
        build(stage)


def test_stale_summary_is_reported_and_run_files_win(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest)
    before = build(stage)["games"]
    path = next((stage / "pairs").glob("*/summary.json"))
    summary = json.loads(path.read_text())
    summary["jobs"][0]["candidate_won"] = not summary["jobs"][0]["candidate_won"]
    path.write_text(json.dumps(summary))
    board = build(stage)
    assert any("summary.json differs in candidate_won" in w for w in board["warnings"])
    assert [g["winner"] for g in board["games"]] == [g["winner"] for g in before]


def test_tampered_run_is_excluded_as_invalid_evidence(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest)
    run = sorted((stage / "pairs").glob("*/jobs/*"))[0]
    result = json.loads((run / "result.json").read_text())
    result["winner"] = 1 - result["winner"]
    (run / "result.json").write_text(json.dumps(result))
    board = build(stage)
    tampered = [g for g in board["games"] if g["state"] == "excluded"]
    assert [g["reason"] for g in tampered] == ["invalid_evidence"]
    pairing = next(p for p in board["pairings"] if p["pairing_id"] == tampered[0]["pairing_id"])
    assert pairing["complete_pairs"] == 0 and pairing["bounds"] is not None


def test_cli_writes_every_output(tmp_path, manifest, requests, capsys):
    root = tmp_path / "root"
    stage = root / manifest["competition_id"] / "smoke"
    _run(stage, manifest)
    assert leaderboard_command(["--track", "smoke", "--root", str(root)]) == 0
    for name in ("leaderboard.json", "models.csv", "matrix.csv", "games.csv", "leaderboard.md"):
        assert (stage / "leaderboard" / name).is_file()
    assert "provisional" in capsys.readouterr().out


def test_invalid_output_forfeits_end_to_end(tmp_path, monkeypatch, manifest):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-secret")
    broken = manifest["models"][2]
    fake = _fake_openrouter(manifest, [])

    class Garbled(fake):
        def open(self, request, timeout):
            response = super().open(request, timeout)
            if json.loads(request.data)["model"] != broken["model"]:
                return response
            body = json.loads(response.read())
            body["choices"][0]["message"]["content"] = "I would rather not choose."
            return io.BytesIO(json.dumps(body).encode())
    monkeypatch.setattr("llmoose.agents.providers.build_opener", lambda *_: Garbled())
    stage = tmp_path / "smoke"
    _run(stage, manifest)
    board = build(stage)
    loser = board["models"][broken["name"]]
    assert loser["overall"] == 0.0 and loser["natural_win_rate"] is None
    assert loser["forfeits_lost"] == {"invalid_output": 4} and loser["forfeit_rate"] == 1.0
    for name, row in board["models"].items():
        if name != broken["name"]:
            assert row["overall"] == 0.75 and row["forfeits_lost"] == {}
    forfeits = [g for g in board["games"] if g["result"] == "forfeit"]
    assert len(forfeits) == 4 and all(g["winner"] != broken["name"] for g in forfeits)
    assert "cost unknown" in render_markdown(board)


def test_order_ranks_share_ties_and_spearman_handles_edge_cases():
    assert order_ranks({"a": 38, "b": 31, "c": 31, "d": 29}) == {"a": 1, "b": 2, "c": 2, "d": 4}
    assert spearman([1, 2, 3], [10, 20, 30]) == pytest.approx(1.0)
    assert spearman([1, 2, 3], [30, 20, 10]) == pytest.approx(-1.0)
    assert spearman([1, 2, 2, 3], [1, 2, 3, 4]) == pytest.approx(0.9486833)
    assert spearman([1, 1, 1], [1, 2, 3]) is None


def _board_models(**overrides):
    usage = {f: {"reported_total": None, "requests_reporting": 0, "coverage": 0.0} for f in USAGE_FIELDS}
    base = {"overall": 0.5, "status": "provisional", "rank": None,
            "telemetry": {"games_with_report": 2, "usage": usage}}
    return {name: {**base, **overrides.get(name, {})} for name in ("a", "b", "c")}


def _snapshot(**models):
    return {"schema": "llmoose.intelligence-index-snapshot", "schema_version": 1, "source": "Index",
            "index_version": "v1", "retrieved_on": "2026-12-13", "competition_id": "comp", "models": models}


def _entry(value, reasoning="default"):
    return {"listed": True, "value": value, "effort": "medium", "headline_value": value + 10,
            "headline_effort": "max", "competition_reasoning": reasoning}


def test_benchmark_comparison_flags_gaps_and_never_guesses():
    manifest = {"competition_id": "comp", "models": [{"name": n, "reasoning": "default"} for n in "abc"]}
    priced = {"games_with_report": 2, "usage": {f: {"reported_total": 0.5 if f == "cost" else None,
                                                     "requests_reporting": 1, "coverage": 0.5}
                                                 for f in USAGE_FIELDS}}
    models = _board_models(a={"overall": 0.75, "telemetry": priced}, b={"overall": 0.25})
    snapshot = _snapshot(a=_entry(38), b={**_entry(31, reasoning="declared budget"), "listed": True})
    result = benchmark_comparison(models, manifest, snapshot)
    rows = {r["model"]: r for r in result["rows"]}
    assert rows["a"]["index_value"] == 38 and rows["a"]["cost_per_game"] == 0.25 and rows["a"]["flags"] == []
    assert rows["b"]["flags"] == ["reasoning setting changed since the snapshot; effort may not match"]
    assert rows["c"]["index_value"] is None and rows["c"]["flags"] == ["not in snapshot"]
    assert rows["c"]["cost_per_game"] is None
    assert (rows["a"]["index_order"], rows["b"]["index_order"]) == (1, 2)
    assert (rows["a"]["mus_order"], rows["b"]["mus_order"], rows["c"]["mus_order"]) == (1, 3, 2)
    assert result["spearman"] is None and "fewer than 5" in result["spearman_note"]
    with pytest.raises(ValueError, match="different competition"):
        benchmark_comparison(models, {**manifest, "competition_id": "other"}, snapshot)


def test_smoke_board_carries_the_frozen_index_snapshot(tmp_path, manifest, requests):
    stage = tmp_path / "smoke"
    _run(stage, manifest)
    board = build(stage)
    comparison = board["benchmark_comparison"]
    assert comparison["index_version"] == "v5.0.2" and comparison["retrieved_on"] == "2026-12-13"
    values = {r["model"]: r["index_value"] for r in comparison["rows"]}
    assert values == {"gpt-6.1-terra": 38, "inkling-2-small": 31, "minimax-m3.1-flash": 29}
    changed = "reasoning setting changed since the snapshot; effort may not match"
    assert all(r["flags"] == [changed] for r in comparison["rows"])
    markdown = render_markdown(board)
    assert "Comparison with general benchmarks (descriptive)" in markdown
    assert "headline 51 at max" in markdown

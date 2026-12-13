import json
from pathlib import Path

from llmoose.agents.baselines import ConservativePolicy, HeuristicPolicy
from llmoose.benchmark.public import _notes, game_frames, game_id
from llmoose.game.actions import ActionCodec
from llmoose.game.state import SEATS, Seat
from llmoose.rules.ruleset import Ruleset
from llmoose.simulation.match import run_match
from llmoose.simulation.traces import TRACE_SCHEMA_VERSION, MatchTrace

PILOT = Path(__file__).resolve().parents[1] / "site" / "data" / "pilot-v1"


def _trace(seed=12):
    rules = Ruleset(target_score=8)
    codec = ActionCodec(rules.target_score)
    policies = {s: (HeuristicPolicy if int(s) % 2 == 0 else ConservativePolicy)(codec) for s in SEATS}
    result = run_match(policies, seed, rules)
    return MatchTrace(TRACE_SCHEMA_VERSION, seed, Seat.NORTH, rules, result.actions,
                      tuple(result.scores), result.winner, {})


def test_game_frames_replay_trace_and_attach_notes():
    trace = _trace()
    frames = game_frames(trace, {0: dict(model="a", status="chosen", text="why")})
    assert frames[0]["action"] == "Cards dealt"
    assert frames[1]["note"]["text"] == "why"
    assert frames[-1]["phase"] == "complete"
    assert frames[-1]["scores"] == list(trace.scores)
    assert sum(f["actor"] is not None for f in frames) == len(trace.actions)


def test_notes_keep_final_attempt_and_reasoning_only():
    decisions = [
        dict(action_index=0, seat=1, status="provider_error"),
        dict(action_index=0, seat=1, status="chosen", latency_seconds=1.234, reasoning=" think "),
        dict(action_index=1, seat=2, status="forced"),
    ]
    notes = _notes(decisions, ["ns-model", "ew-model"])
    assert notes[0] == dict(model="ew-model", status="chosen", latency=1.2, text="think")
    assert notes[1] == dict(model="ns-model", status="forced")


def test_committed_pilot_export_is_consistent_and_public():
    results = json.loads((PILOT / "results.json").read_text())
    assert [m["rank"][0] for m in results["models"]] == sorted(m["rank"][0] for m in results["models"])
    files = {p.stem for p in (PILOT / "games").glob("*.json")}
    assert files == {g["id"] for g in results["games"]}
    for g in results["games"]:
        assert g["id"] == game_id(g["seed"], g["names"])
        record = json.loads((PILOT / "games" / f"{g['id']}.json").read_text())
        assert record["frames"][-1]["phase"] == "complete"
        assert record["frames"][-1]["scores"] == g["scores"]
    for path in PILOT.rglob("*.json"):
        text = path.read_text()
        for private in ('"messages"', "provider_request_id", "/Users/", "run_dir", "api_key"):
            assert private not in text, (path.name, private)

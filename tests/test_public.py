import json
from itertools import combinations
from pathlib import Path

import pytest

from llmoose.agents.baselines import ConservativePolicy, HeuristicPolicy
from llmoose.benchmark.public import (
    TAGS,
    _notes,
    _percentile,
    _sizes,
    game_frames,
    game_id,
    game_tags,
    hand_summaries,
    highlights,
    legal_menu,
    model_highlights,
    move,
)
from llmoose.game.actions import Action, ActionCodec, ActionKind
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


def _game(scores, winner, *, names=("a", "b"), result="natural", actions=50, gid="g"):
    return dict(id=gid, seed=1, names=list(names), winner=winner, scores=list(scores), actions=actions,
                result=result, margin=abs(scores[0] - scores[1]), tags=[])


def _hands(*awards):
    return [dict(hand=1, awards=[dict(lance="grande", team=t, points=p, reason=r) for t, p, r in awards])]


def test_legal_menu_groups_stakes_and_discards():
    assert legal_menu([Action(ActionKind.PASS), *(Action(ActionKind.BET, amount=a) for a in range(2, 41)),
                       Action(ActionKind.ORDAGO)]) == [
        dict(kind="pass"), dict(kind="bet", min=2, max=40), dict(kind="ordago")]
    discards = [Action(ActionKind.DISCARD, card_indices=c) for n in range(1, 5) for c in combinations(range(4), n)]
    assert legal_menu(discards) == [dict(kind="discard", options=15)]
    assert move(Action(ActionKind.RAISE, amount=6)) == dict(kind="raise", amount=6)
    assert move(Action(ActionKind.DISCARD, card_indices=(0, 3))) == dict(kind="discard", cards=[0, 3])


def test_game_frames_add_legal_menu_and_choice_checked_against_recorded_ids():
    trace = _trace()
    codec = ActionCodec(trace.ruleset.target_score)
    frames = game_frames(trace)
    acted = [f for f in frames if f["actor"] is not None]
    assert len(acted) == len(trace.actions)
    for f, action in zip(acted, trace.actions):
        assert f["choice"] == move(action)
        assert any(m["kind"] == action.kind.value for m in f["legal"])
    assert all("legal" not in f for f in frames if f["actor"] is None)
    assert game_frames(trace, recorded_legal={0: [codec.encode(Action(ActionKind.MUS)),
                                                  codec.encode(Action(ActionKind.NO_MUS))]})
    with pytest.raises(ValueError, match="legal moves differ"):
        game_frames(trace, recorded_legal={0: [0]})


def test_hand_summaries_add_up_to_final_score():
    trace = _trace()
    frames = game_frames(trace)
    hands = hand_summaries(frames)
    assert [h["hand"] for h in hands] == list(range(1, len(hands) + 1))
    assert hands[0]["first_frame"] == 0 and hands[-1]["last_frame"] == len(frames) - 1
    assert hands[-1]["scores"] == list(trace.scores)
    assert [sum(h["points"][t] for h in hands) for t in (0, 1)] == list(trace.scores)
    for h, nxt in zip(hands, hands[1:]):
        assert nxt["first_frame"] == h["last_frame"] + 1 and nxt["start_scores"] == h["scores"]
        assert frames[h["first_frame"]]["mano"] == h["mano"]


def test_game_tag_rules_and_thresholds():
    ranks = dict(a=[1, 2], b=[1, 2], c=[3, 3])
    called = _hands((1, 40, "called"))
    assert game_tags(_game([36, 40], 1), called, 40, ranks, 99) == ["close"]
    assert game_tags(_game([35, 40], 1), called, 40, ranks, 99) == []
    assert game_tags(_game([10, 40], 1), called, 40, ranks, 99) == ["blowout"]
    assert game_tags(_game([11, 40], 1), called, 40, ranks, 99) == []
    assert game_tags(_game([20, 40], 1), _hands((0, 2, "fold"), (1, 5, "ordago")), 40, ranks, 99) == ["ordago"]
    assert game_tags(_game([20, 40], 1), _hands((1, 5, "ordago"), (1, 2, "called")), 40, ranks, 99) == []
    assert game_tags(_game([20, 40], 1, names=("a", "c")), called, 40, ranks, 99) == ["upset"]
    assert game_tags(_game([40, 20], 0, names=("a", "c")), called, 40, ranks, 99) == []
    assert game_tags(_game([20, 40], 1, names=("a", "b")), called, 40, ranks, 99) == []
    assert game_tags(_game([20, 40], 1, actions=99), called, 40, ranks, 99) == ["longest"]
    assert game_tags(_game([0, 3], 1, result="forfeit"), called, 40, ranks, 99) == []


def test_highlights_pick_one_distinct_game_per_tag():
    games = [_game([37, 40], 1, gid="x"), _game([36, 40], 1, gid="y"), _game([0, 40], 1, gid="z", actions=9)]
    games[0]["tags"] = ["close", "ordago"]
    games[1]["tags"] = ["close", "ordago"]
    games[2]["tags"] = ["blowout", "longest"]
    assert highlights(games) == [dict(tag="close", game="x"), dict(tag="ordago", game="y"),
                                 dict(tag="blowout", game="z")]


def test_model_highlights_and_size_stats():
    def hand(n, start, points, first):
        return dict(hand=n, start_scores=start, points=points, first_frame=first)
    win = _game([40, 30], 0, gid="w")
    loss = _game([5, 40], 1, gid="l")
    played = [
        (win, [hand(1, [0, 0], [0, 30], 0), hand(2, [0, 30], [40, 0], 9)]),
        (loss, [hand(1, [0, 0], [5, 10], 0), hand(2, [5, 10], [0, 30], 7)]),
    ]
    h = model_highlights("a", played)
    assert h["comeback"] == dict(game="w", opponent="b", seed=1, hand=2, frame=9, scores=[0, 30],
                                 final=[40, 30], deficit=30)
    assert (h["worst_loss"]["game"], h["worst_loss"]["hand"], h["worst_loss"]["conceded"]) == ("l", 2, 30)
    assert (h["best_hand"]["game"], h["best_hand"]["points"]) == ("w", 40)
    assert _sizes([2, 4, 4, 10]) == dict(n=4, median=4.0, mean=5.0, counts={"2": 1, "4": 2, "10": 1})
    assert _sizes([])["median"] is None
    assert _percentile([3, 1, 2, 4], 0.5) == 2 and _percentile([3, 1, 2, 4], 0.9) == 4


def test_committed_pilot_export_v2_fields():
    results = json.loads((PILOT / "results.json").read_text())
    assert results["version"] == 2 and set(results["tag_rules"]) == set(TAGS)
    games = {g["id"]: g for g in results["games"]}
    for g in games.values():
        assert set(g["tags"]) <= set(TAGS)
        assert g["margin"] == abs(g["scores"][0] - g["scores"][1])
        assert g["mirror"] is None or games[g["mirror"]]["mirror"] == g["id"]
        record = json.loads((PILOT / "games" / f"{g['id']}.json").read_text())
        assert record["tags"] == g["tags"] and record["hand_count"] == g["hand_count"] == len(record["hands"])
        assert [sum(h["points"][t] for h in record["hands"]) for t in (0, 1)] == g["scores"]
        assert all("legal" in f and "choice" in f for f in record["frames"] if f["actor"] is not None)
    assert all(h["game"] in games and h["tag"] in games[h["game"]]["tags"] for h in results["highlights"])
    for d in results["differences"]:
        assert d["separable"] == (d["ci"][0] > 0 or d["ci"][1] < 0)
    for c in results["matrix"]:
        assert c["games"] == c["wins"] + c["losses"] and abs(c["wins"] / c["games"] - c["win_rate"]) < 1e-9
    assert {p.stem for p in (PILOT / "models").glob("*.json")} == {m["name"] for m in results["models"]}
    for m in results["models"]:
        report = json.loads((PILOT / "models" / f"{m['name']}.json").read_text())
        assert report["wins"] + report["losses"] == report["games"] == m["games"]["scored"]
        assert report["wins"] == m["wins"] and report["cost_per_game_usd"] == m["cost_per_game_usd"]
        mine = [games[i] for i in report["game_ids"]]
        won = sum(g["scores"][g["names"].index(m["name"])] for g in mine)
        assert sum(s["won"] for s in report["scoring"].values()) == won
        book = report["playbook"]
        assert book["betting_decisions"] == sum(book["counts"][k] for k in ("pass", "bet", "call", "fold", "raise", "ordago"))
        assert report["bet_sizes"]["n"] == book["counts"]["bet"]
        for o in report["opponents"]:
            cell = next(c for c in results["matrix"] if c["model"] == m["name"] and c["opponent"] == o["opponent"])
            assert (o["wins"], o["losses"]) == (cell["wins"], cell["losses"])

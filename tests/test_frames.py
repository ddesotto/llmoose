from llmoose.agents.baselines import ConservativePolicy, HeuristicPolicy
from llmoose.game.actions import ActionCodec
from llmoose.game.state import SEATS, new_game
from llmoose.rules.ruleset import Ruleset
from llmoose.simulation.frames import frame, transition_frames
from llmoose.simulation.match import run_match


def test_showdown_frame_precedes_new_deal():
    rules = Ruleset(target_score=8)
    codec = ActionCodec(rules.target_score)
    policies = {s: (HeuristicPolicy if int(s) % 2 == 0 else ConservativePolicy)(codec) for s in SEATS}
    frames = [frame(new_game(seed=12, ruleset=rules))]
    run_match(policies, 12, rules, on_transition=lambda b, a, c: frames.extend(transition_frames(b, a, c)))
    showdowns = [i for i, f in enumerate(frames) if f["phase"] == "showdown"]
    assert showdowns
    for i in showdowns:
        assert frames[i + 1]["action"] == "Cards dealt"
        assert frames[i + 1]["hand"] == frames[i]["hand"] + 1
        assert any(e["kind"] == "cards_revealed" for e in frames[i]["events"])
    assert frames[-1]["phase"] == "complete"
    assert all(len(hand) == 4 for f in frames for hand in f["hands"])

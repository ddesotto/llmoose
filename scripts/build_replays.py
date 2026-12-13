"""Generate public baseline replays with the repository's actual Mus engine."""
import json

from llmoose.agents.baselines import ConservativePolicy, HeuristicPolicy
from llmoose.game.actions import ActionCodec
from llmoose.game.state import SEATS, new_game
from llmoose.rules.ruleset import Ruleset
from llmoose.simulation.frames import frame, transition_frames
from llmoose.simulation.match import run_match


def build_replays():
    rules = Ruleset(target_score=8)
    games = []
    for seed in (12, 23, 34, 45):
        for team in (0, 1):
            codec = ActionCodec(rules.target_score)
            policies = {s: (HeuristicPolicy if int(s) % 2 == team else ConservativePolicy)(codec) for s in SEATS}
            frames = [frame(new_game(seed=seed, ruleset=rules))]
            def transition(before, action, after):
                frames.extend(transition_frames(before, action, after))
            result = run_match(policies, seed, rules, on_transition=transition)
            games.append(dict(id=f'seed-{seed}-team-{team}', seed=seed, candidate_team=team,
                              winner=result.winner, scores=result.scores, frames=frames,
                              actions=len(result.actions)))
    return dict(schema='llmoose.site-replays', version=1, suite='baseline-preview-v1',
                candidate='Heuristic', opponent='Conservative', target=8, ruleset=rules.id,
                description='Actual engine games, generated at build time. Four mirrored seed pairs; demonstration only, not an LLM ranking.', games=games)


if __name__ == '__main__':
    print(json.dumps(build_replays()))

"""Derive SFT demos from teacher demos: heuristic labels and/or an engine-written hand rating.

Replays each demo's source game to its decision point. --labels heuristic replaces the
teacher's move with HeuristicPolicy's; --rationale adds a one-line rating of the hand
that tinker_sft puts before the move.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from llmoose.agents.baselines import HeuristicPolicy, _lance_strength
from llmoose.game.actions import ActionCodec
from llmoose.game.engine import apply_action
from llmoose.game.state import new_game
from llmoose.observations.core import observe
from llmoose.rules.hands import Lance, PairKind, evaluate_hand
from llmoose.simulation.traces import load_trace
from llmoose.training.demonstrations import target

STRENGTH = {0: "none", 1: "weak", 2: "fair", 3: "strong"}


def rationale(observation) -> str:
    """One line rating the hand for every lance, and for the current one."""
    v = evaluate_hand(observation.private_hand)
    pares = "none" if v.pares.kind is PairKind.NONE else f"{v.pares.kind.name.lower()} {'-'.join(map(str, v.pares.ranks))}"
    juego = f"juego {v.total}" if v.has_juego else f"no juego, punto {v.total}"
    parts = [f"grande {'-'.join(map(str, v.grande))} ({STRENGTH[_lance_strength(v, Lance.GRANDE)]})",
             f"chica {'-'.join(map(str, v.chica))} ({STRENGTH[_lance_strength(v, Lance.CHICA)]})",
             f"pares {pares}", juego]
    if observation.current_lance is not None:
        parts.append(f"now {observation.current_lance.value}: {STRENGTH[_lance_strength(v, observation.current_lance)]}")
    return "Hand: " + "; ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("demos", type=Path)
    parser.add_argument("runs", type=Path, help="Directory holding the teacher's run folders")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", choices=("teacher", "heuristic"), default="teacher")
    parser.add_argument("--rationale", action="store_true")
    args = parser.parse_args()

    runs = {json.loads((d / "result.json").read_text())["run_id"]: d
            for d in args.runs.iterdir() if (d / "result.json").exists()}
    traces: dict = {}
    out = []
    for line in args.demos.read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        run_id, index = r["id"].rsplit(":", 1)
        t = traces.setdefault(run_id, load_trace(runs[run_id] / "match.json"))
        state = new_game(seed=t.seed, ruleset=t.ruleset, dealer=t.dealer)
        for action in t.actions[: int(index)]:
            state = apply_action(state, action)
        if int(state.current_seat) != r["seat"]:
            raise ValueError(f"{r['id']}: replay reached seat {int(state.current_seat)}, not {r['seat']}")
        codec = ActionCodec(t.ruleset.target_score)
        obs = observe(state, state.current_seat, codec)
        if args.labels == "heuristic":
            r["chosen_id"] = codec.encode(HeuristicPolicy(codec).act(obs))
            r["target"] = target(r["chosen_id"])
            r["teacher"] = "heuristic"
        if args.rationale:
            r["rationale"] = rationale(obs)
        out.append(json.dumps(r, ensure_ascii=False))
    args.out.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(out)} demos -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

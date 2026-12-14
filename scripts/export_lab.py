"""Export the training-lab view: student checkpoints on development deals, for site/data/lab.

These games are not competition results: development seeds, a rules-bot or base-model
opponent, and non-frozen settings. Checkpoint paths, prompts and raw records are not copied.
Usage: python scripts/export_lab.py [--out site/data/lab]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from llmoose.benchmark.public import (
    _final,
    _jsonl,
    _notes,
    _sha256,
    game_frames,
    game_id,
    hand_summaries,
)
from llmoose.simulation.traces import load_trace
from llmoose.simulation.validation import validate_run

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = "llmoose.lab-results"
RULES_BOT = "rules-bot"
BASE = "inkling-2-mini"

# (public name, run folder, training stage, one-line method)
STUDENTS = (
    ("rated-1", "heur-vs-rated-1", "SFT", "GPT-6.1-terra move labels plus an engine-written hand rating in the prompt."),
    ("full-3", "heur-vs-full-3", "SFT", "Answer-only on GPT-6.1-terra moves, labels balanced within each decision, 250 steps."),
    ("full-1", "h2h-full-1", "SFT", "Answer-only on 552 GPT-6.1-terra moves. Collapsed to always passing; played only its base model."),
    ("rl1-step-10", "heur-vs-rl1-step-10", "RL", "From rated-1. Reward: point difference per hand."),
    ("rl1-step-20", "heur-vs-rl1-step-20", "RL", "From rated-1. Reward: point difference per hand."),
    ("wp1-step-10", "heur-vs-wp1-step-10", "RL", "From rated-1. Reward: change in win probability, table from rules-bot self-play."),
    ("wp2-step-10", "heur-vs-wp2-step-10", "RL", "From rated-1. Reward: change in win probability, table from rated-1's own games."),
    ("wp2-step-20", "heur-vs-wp2-step-20", "RL", "From rated-1. Reward: change in win probability, table from rated-1's own games."),
)



def _student_team(report: dict) -> int:
    """The LLM seat facing the rules bot, or the fine-tuned one in an LLM-vs-LLM run."""
    teams, models = report["teams"], report["requested_models"]
    if "heuristic" in teams:
        return teams.index("llm")
    return next(i for i, m in enumerate(models) if m and m.startswith("tinker://"))


def export(runs: Path, out: Path) -> dict:
    games_dir = out / "games"
    games_dir.mkdir(parents=True, exist_ok=True)
    for stale in games_dir.glob("*.json"):
        stale.unlink()
    students, games, records = [], [], []
    for name, folder, stage, method in STUDENTS:
        opponent = RULES_BOT
        rows = []
        for run in sorted((runs / folder).glob("seed-*")):
            if not (run / "result.json").exists():
                continue
            validate_run(run)
            report = json.loads((run / "report.json").read_text(encoding="utf-8"))
            team = _student_team(report)
            if "heuristic" not in report["teams"]:
                opponent = BASE
            trace = load_trace(run / "match.json")
            names = [name, opponent][:: 1 if team == 0 else -1]
            moves = _jsonl(run / "moves.jsonl")
            ordagos = [sum(m["action"]["kind"] == "ordago" and m["seat"] % 2 == t for m in moves) for t in (0, 1)]
            decisions = _jsonl(run / "decisions.jsonl")
            recorded = {i: d["legal_ids"] for i, d in _final(decisions).items() if "legal_ids" in d}
            frames = game_frames(trace, _notes(decisions, names), recorded)
            hands = hand_summaries(frames, "score_awarded" if trace.ruleset.deferred_scoring else "lance_resolved")
            if [sum(h["points"][t] for h in hands) for t in (0, 1)] != list(trace.scores):
                raise ValueError(f"{run}: awarded points do not add up to the final score")
            gid = game_id(trace.seed, names)
            summary = dict(
                id=gid, seed=trace.seed, names=names, student=name, student_team=team, winner=trace.winner,
                scores=list(trace.scores), actions=len(trace.actions), ordagos=ordagos,
                model_decisions=sum(d.get("status") == "chosen" for d in decisions),
                result="natural", failure_kind=None, hand_count=len(hands),
                margin=abs(trace.scores[0] - trace.scores[1]), tags=[], mirror=None,
            )
            rows.append(summary)
            records.append(dict(
                schema="llmoose.lab-game", version=1, **summary,
                target=trace.ruleset.target_score, ruleset=trace.ruleset.id,
                match_sha256=_sha256(run / "match.json"), hands=hands, frames=frames,
            ))
        won = sum(g["winner"] == g["student_team"] for g in rows)
        margin = sum(g["scores"][g["student_team"]] - g["scores"][1 - g["student_team"]] for g in rows)
        students.append(dict(
            name=name, stage=stage, method=method, opponent=opponent, games=len(rows), wins=won,
            mean_margin=round(margin / len(rows), 1) if rows else None,
            ordagos=sum(g["ordagos"][g["student_team"]] for g in rows),
            opponent_ordagos=sum(g["ordagos"][1 - g["student_team"]] for g in rows),
            seeds=sorted({g["seed"] for g in rows}),
        ))
        games.extend(rows)
    ids = {g["id"] for g in games}
    for summary, record in zip(games, records):
        mirror = game_id(summary["seed"], summary["names"][::-1])
        summary["mirror"] = record["mirror"] = mirror if mirror in ids else None
        (games_dir / f"{record['id']}.json").write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")
    results = dict(
        schema=SCHEMA, version=1,
        base_model=BASE, students=students, games=games,
    )
    (out / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", type=Path, default=ROOT / "runs" / "student")
    parser.add_argument("--out", type=Path, default=ROOT / "site" / "data" / "lab")
    args = parser.parse_args()
    results = export(args.runs, args.out)
    for s in results["students"]:
        print(f"{s['name']:12} vs {s['opponent']:15} {s['wins']:2}/{s['games']}  margin {s['mean_margin']:+}  ordagos {s['ordagos']}")
    print(f"Exported {len(results['games'])} games to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

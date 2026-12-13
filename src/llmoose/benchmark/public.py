"""Export the public view of a finished queue track for the static site.

Reads a private track directory (queue.json, leaderboard/leaderboard.json and the
validated game runs) and writes an allow-listed public copy: the results table,
protocol, and per-game spectator replays with each model's reasoning text. Prompts,
provider request IDs, raw records and local paths are never copied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from llmoose.benchmark.competition import load_competition_by_sha256
from llmoose.game.engine import apply_action
from llmoose.game.state import new_game
from llmoose.simulation.frames import frame, transition_frames
from llmoose.simulation.traces import MatchTrace, load_trace, replay_trace
from llmoose.simulation.validation import validate_run

SCHEMA = "llmoose.public-results"
GAME_SCHEMA = "llmoose.public-game"
VERSION = 1

LIMITATIONS = (
    "Pilot: 5 seeds per pairing (10 games, both seatings). Intervals are wide and the order of close models can change with more games.",
    "Measures partnership strength under the supplied rules and legal-action menu, not internalized rule knowledge or expert Mus play.",
    "Each model uses its vendor temperature and the same declared 8000-token reasoning budget; equal budgets are not equal compute.",
    "The initial dealer is fixed at North and is not rotated in v1.",
    "No señas: partners cannot signal, and each seat sees only its own cards.",
    "Reasoning text is what the provider returned: raw for some models, a provider summary for others, absent for some requests.",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def game_id(seed: int, names: Sequence[str]) -> str:
    """Stable public ID: seed, then the N/S and E/W models."""
    return f"{seed}-{names[0]}-vs-{names[1]}"


def _notes(decisions: Sequence[Mapping[str, Any]], names: Sequence[str]) -> dict[int, dict]:
    """The final attempt of each decision as a frame note, keyed by action index."""
    notes: dict[int, dict] = {}
    for d in decisions:
        if d.get("status") not in ("chosen", "forced"):
            continue
        note: dict[str, Any] = dict(model=names[d["seat"] % 2], status=d["status"])
        if d["status"] == "chosen":
            note["latency"] = round(d["latency_seconds"], 1)
            if isinstance(d.get("reasoning"), str) and d["reasoning"].strip():
                note["text"] = d["reasoning"].strip()
        notes[d["action_index"]] = note
    return notes


def game_frames(trace: MatchTrace, notes: Mapping[int, dict] = {}) -> list[dict]:
    """Spectator frames for a recorded match, replayed through the engine."""
    replay_trace(trace)
    state = new_game(trace.seed, trace.ruleset, trace.dealer)
    frames = [frame(state)]
    for index, action in enumerate(trace.actions):
        after = apply_action(state, action)
        frames.extend(transition_frames(state, action, after, note=notes.get(index)))
        state = after
    return frames


def _model_row(name: str, entry: Mapping[str, Any], pinned: Mapping[str, Any]) -> dict:
    t = entry["telemetry"]
    usage = t["usage"]
    return dict(
        name=name,
        model=pinned["model"],
        provider=pinned["provider"],
        temperature=pinned["temperature"],
        temperature_note=pinned["temperature_note"],
        returned_models=entry["returned_models"],
        status=entry["status"],
        rank=entry["rank"],
        score=entry["overall"],
        score_95ci=entry["overall_95ci"],
        natural_win_rate=entry["natural_win_rate"],
        forfeit_rate=entry["forfeit_rate"],
        provisional_reasons=entry["provisional_reasons"],
        games={k: entry["games"][k] for k in ("scored", "planned", "excluded", "not_run")},
        requests=t["requests"],
        invalid_outputs=t["invalid_outputs"],
        provider_errors=t["provider_errors"],
        fallbacks=t["fallbacks"],
        mean_request_seconds=round(t["mean_request_seconds"], 2),
        tokens={k: usage[f"{k}_tokens"]["reported_total"] for k in ("prompt", "completion", "reasoning")},
        cost_usd=round(usage["cost"]["reported_total"], 4),
        cost_coverage=usage["cost"]["coverage"],
    )


def export_track(track_dir: Path, out_dir: Path, *, source_tag: Optional[str] = None) -> dict:
    """Validate every scored game of a track and write its public view to out_dir."""
    queue = json.loads((track_dir / "queue.json").read_text(encoding="utf-8"))
    board = json.loads((track_dir / "leaderboard" / "leaderboard.json").read_text(encoding="utf-8"))
    competition = load_competition_by_sha256(queue["competition_sha256"])
    if board["competition"]["sha256"] != queue["competition_sha256"]:
        raise ValueError("Leaderboard and queue name different competitions")
    track = competition["tracks"][queue["track"]]
    pinned = {m["name"]: m for m in competition["models"]}

    games_dir = out_dir / "games"
    games_dir.mkdir(parents=True, exist_ok=True)
    for stale in games_dir.glob("*.json"):
        stale.unlink()
    games = []
    for g in sorted(board["games"], key=lambda g: (g["pairing_id"], g["seed"], g["candidate_team"])):
        if g["state"] != "scored":
            continue
        run = track_dir / g["run_dir"]
        validate_run(run)
        if _sha256(run / "report.json") != g["report_sha256"]:
            raise ValueError(f"{run.name}: report changed since the leaderboard was built")
        trace = load_trace(run / "match.json")
        names = [g["candidate"], g["opponent"]][:: 1 if g["candidate_team"] == 0 else -1]
        gid = game_id(g["seed"], names)
        decisions = _jsonl(run / "decisions.jsonl")
        frames = game_frames(trace, _notes(decisions, names))
        summary = dict(
            id=gid, seed=g["seed"], names=names, winner=trace.winner, scores=list(trace.scores),
            actions=len(trace.actions), model_decisions=sum(d.get("status") == "chosen" for d in decisions),
            result=g["result"], failure_kind=g["failure_kind"],
        )
        games.append(summary)
        record = dict(
            schema=GAME_SCHEMA, version=VERSION, **summary, target=trace.ruleset.target_score,
            ruleset=trace.ruleset.id, run_id=g["run_id"], match_sha256=_sha256(run / "match.json"),
            frames=frames,
        )
        (games_dir / f"{gid}.json").write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")

    order = sorted(board["models"], key=lambda n: (board["models"][n]["rank"] or [99])[0])
    matrix = [
        dict(model=n, opponent=c["opponent"], win_rate=c["win_rate"], win_rate_95ci=c["win_rate_95ci"],
             complete_pairs=c["complete_pairs"], planned_pairs=c["planned_pairs"],
             mean_stone_margin=c["mean_stone_margin"])
        for n in order for c in board["models"][n]["cells"]
    ]
    spend = {k: v for k, v in queue["spend"].items() if k not in ("limits", "wall_seconds")}
    results = dict(
        schema=SCHEMA,
        version=VERSION,
        banners=board["banners"],
        generated_at=board["generated_at"],
        competition=dict(
            id=queue["competition_id"], sha256=queue["competition_sha256"], track=queue["track"],
            purpose=track["purpose"], measures=competition["measures"], format=competition["format"],
            settings=competition["settings"], target_score=track["target_score"], seeds=queue["seeds"],
            failure_policy=competition["failure_policy"],
        ),
        source=dict(commit=queue["revision"]["commit"], source_sha256=queue["source_sha256"], tag=source_tag),
        models=[_model_row(n, board["models"][n], pinned[n]) for n in order],
        matrix=matrix,
        differences=[{k: d[k] for k in ("model", "other", "difference", "ci")} for d in board["differences"]],
        spend=spend,
        limitations=list(LIMITATIONS),
        games=games,
    )
    (out_dir / "results.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    return results


def export_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export a finished track's public results and replays")
    parser.add_argument("track_dir", type=Path, help="e.g. runs/competitions/<id>/publication")
    parser.add_argument("out_dir", type=Path, help="e.g. site/data/pilot-v1")
    parser.add_argument("--source-tag", help="Git tag of the frozen source checkout")
    args = parser.parse_args(argv)
    try:
        results = export_track(args.track_dir, args.out_dir, source_tag=args.source_tag)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Cannot export track: {exc}\n")
    print(f"Exported {len(results['games'])} games to {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(export_command())

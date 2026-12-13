"""Teacher demonstrations for supervised fine-tuning, exported from validated LLM runs.

Each record is one model-chosen decision: the exact system and user messages the
teacher saw, the canonical answer as the assistant target, and provenance. Only
games on training deals are accepted; forced moves (one legal action) and any
decision that needed a retry or a fallback are skipped. The game outcome is kept as
metadata, not as a label: a winning action is not necessarily a good one.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

from llmoose.benchmark.contract import development_manifest
from llmoose.simulation.validation import validate_run

SCHEMA = "llmoose.demonstration"
VERSION = 1


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def target(chosen_id: int) -> str:
    """The canonical assistant answer the prompt asks for."""
    return json.dumps({"action_id": chosen_id})


def run_demonstrations(run_dir: Path, *, train_seeds: Iterable[int] | None = None) -> list[dict[str, Any]]:
    """Demonstrations from one completed run on a training deal."""
    validate_run(run_dir)
    train = set(development_manifest()["deal_groups"]["train"] if train_seeds is None else train_seeds)
    match = json.loads((run_dir / "match.json").read_text(encoding="utf-8"))
    result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    if match["seed"] not in train:
        raise ValueError(f"{run_dir.name}: seed {match['seed']} is not a training deal")
    if result["status"] != "completed":
        raise ValueError(f"{run_dir.name}: game is {result['status']}, not completed")
    rows = _jsonl(run_dir / "decisions.jsonl")
    attempts: dict[int, int] = {}
    for d in rows:
        attempts[d["action_index"]] = attempts.get(d["action_index"], 0) + 1
    source = dict(run_id=result["run_id"], decisions_sha256=_sha256(run_dir / "decisions.jsonl"),
                  match_sha256=_sha256(run_dir / "match.json"))
    out = []
    for d in rows:
        if d["status"] != "chosen" or attempts[d["action_index"]] != 1:
            continue
        if d["chosen_id"] not in d["legal_ids"]:
            raise ValueError(f"{run_dir.name}: action {d['action_index']} chose an illegal ID")
        team = d["seat"] % 2
        reasoning = d.get("reasoning")
        out.append(dict(
            schema=SCHEMA, version=VERSION,
            id=f"{result['run_id']}:{d['action_index']}",
            messages=[{"role": m["role"], "content": m["content"]} for m in d["messages"]],
            target=target(d["chosen_id"]),
            reasoning=reasoning if isinstance(reasoning, str) and reasoning.strip() else None,
            teacher=d["model"], seat=d["seat"], team=team, team_won=result["winner"] == team,
            seed=match["seed"], hand_number=d["hand_number"], phase=d["phase"],
            legal_ids=d["legal_ids"], chosen_id=d["chosen_id"],
            prompt_version=d["prompt_version"], ruleset_id=d["ruleset_id"],
            source=source,
        ))
    return out


def find_runs(roots: Sequence[Path]) -> Iterator[Path]:
    """Run directories (those with a decisions log) under the given roots, in a stable order."""
    for root in roots:
        yield from sorted(p.parent for p in root.rglob("decisions.jsonl"))


def demonstrations_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export SFT demonstrations from LLM runs on training deals")
    parser.add_argument("roots", nargs="+", type=Path, help="Run directories or folders containing them")
    parser.add_argument("--output", type=Path, required=True, help="JSONL file to write")
    args = parser.parse_args(argv)
    count = games = 0
    skipped: list[str] = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as handle:
        for run in find_runs(args.roots):
            try:
                records = run_demonstrations(run)
            except (OSError, ValueError, KeyError) as exc:
                skipped.append(f"{run}: {exc}")
                continue
            games += 1
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            count += len(records)
    for line in skipped:
        print(f"skipped {line}")
    print(f"Wrote {count} demonstrations from {games} games to {args.output}")
    return 0 if games else 1


if __name__ == "__main__":
    raise SystemExit(demonstrations_command())

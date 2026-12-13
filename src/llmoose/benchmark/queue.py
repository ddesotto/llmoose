"""Sequential round-robin queue over a frozen competition, resumable game by game."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from dotenv import load_dotenv

from llmoose.benchmark.budget import Limits, SpendingGuard
from llmoose.benchmark.competition import (
    COMPETITIONS,
    DEFAULT_COMPETITION,
    TRACKS,
    check_catalog,
    load_competition,
    plan,
    play_args,
)
from llmoose.benchmark.contract import fingerprint
from llmoose.benchmark.runner import (
    SCHEMA,
    SCHEMA_VERSION,
    _changed_fields,
    _suite_lock,
    run_pair,
)
from llmoose.simulation.artifacts import atomic_json, current_source_digest

QUEUE_SCHEMA = "llmoose.queue"
QUEUE_SCHEMA_VERSION = 1


def _side(manifest: dict[str, Any], name: str) -> dict[str, Any]:
    model = next(m for m in manifest["models"] if m["name"] == name)
    return {
        "participant_id": name,
        "kind": "llm",
        "model": model["model"],
        "base_url": manifest["endpoint"]["base_url"],
        "provider": model["provider"],
        "expected_models": list(model["accepted_response_models"]),
        "sampling": {
            "temperature": model["temperature"],
            "temperature_supported": model["temperature"] is not None,
            "temperature_note": model["temperature_note"],
        },
    }


def pair_manifest(manifest: dict[str, Any], track: str, pairing: list[str], source: str) -> dict[str, Any]:
    """The v2 pair-suite identity for one pairing; the first name is the candidate."""
    settings, spec = manifest["settings"], manifest["tracks"][track]
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "suite_id": f"{manifest['competition_id']}:{track}:{'~'.join(pairing)}",
        "competition": {"id": manifest["competition_id"], "sha256": fingerprint(manifest), "track": track},
        "seeds": list(spec["seeds"]),
        "ruleset": settings["ruleset"],
        "target_score": spec["target_score"],
        "max_steps": spec["max_steps"],
        "sides": {"candidate": _side(manifest, pairing[0]), "opponent": _side(manifest, pairing[1])},
        "model_settings": {
            "prompt_version": settings["prompt_version"],
            "max_tokens": settings["max_tokens"],
            "reasoning_max_tokens": settings.get("reasoning_max_tokens"),
            "timeout": settings["timeout_seconds"],
            "strict": settings["unassisted"],
            "response_mode": settings["llm_response_mode"],
        },
        "pairing": "candidate plays team 0 and team 1 for every seed",
        "initial_dealer": "NORTH",
        "primary_metric": "candidate win fraction over complete seed pairs",
        "incomplete_pair_policy": "exclude from primary metric; retain in coverage and job rows",
        "source_sha256": source,
    }


def _git_revision() -> dict[str, Any]:
    """Best-effort provenance; the source hash is the identity that resume checks."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, check=True,
        ).stdout.strip())
        return {"commit": head, "dirty": dirty}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": None, "dirty": None}


def _write_queue(stage: Path, identity: dict[str, Any], pairings: list[dict[str, Any]], guard, halted) -> None:
    atomic_json(stage / "queue.json", {
        **identity,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "halted": halted,
        "spend": guard.totals(),
        "pairings": pairings,
    })


def run_queue(
    stage: Path, manifest: dict[str, Any], track: str, guard: SpendingGuard
) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
    """Run every pairing of a track in plan order, reusing validated games."""
    source = current_source_digest()
    jobs = plan(manifest, track)
    pairings = list(dict.fromkeys(tuple(job["pairing"]) for job in jobs))
    endpoint = manifest["endpoint"]
    identity = {
        "schema": QUEUE_SCHEMA,
        "schema_version": QUEUE_SCHEMA_VERSION,
        "competition_id": manifest["competition_id"],
        "competition_sha256": fingerprint(manifest),
        "track": track,
        "source_sha256": source,
        "participants": [m["name"] for m in manifest["models"]],
        "seeds": list(manifest["tracks"][track]["seeds"]),
        "planned_games": len(jobs),
    }
    queue_path = stage / "queue.json"
    if queue_path.exists():
        saved = json.loads(queue_path.read_text())
        differences = _changed_fields({k: saved.get(k) for k in identity}, identity)
        if differences:
            raise ValueError(
                f"Queue identity differs in {', '.join(differences)}; "
                "a code or competition change starts a new suite in a new directory"
            )
    stage.mkdir(parents=True, exist_ok=True)
    rows = [
        {
            "pairing_id": "~".join(pair), "participants": list(pair),
            "dir": f"pairs/{'~'.join(pair)}", "status": "planned", "reason": None,
            "planned_games": sum(tuple(job["pairing"]) == pair for job in jobs),
            "completed_games": 0, "not_started_games": 0,
        }
        for pair in pairings
    ]
    identity["revision"] = _git_revision()
    halted = None
    for row, pair in zip(rows, pairings):
        output = stage / row["dir"]
        suite = pair_manifest(manifest, track, list(pair), source)
        suite_path = output / "benchmark.json"
        if suite_path.exists():
            differences = _changed_fields(json.loads(suite_path.read_text()), suite)
            if differences:
                raise ValueError(f"Pair suite {row['pairing_id']} differs in {', '.join(differences)}")
        else:
            output.mkdir(parents=True, exist_ok=True)
            atomic_json(suite_path, suite)
        games = []
        for job in jobs:
            if tuple(job["pairing"]) != pair:
                continue
            path = output / "jobs" / job["job_id"].replace(":", "_")
            games.append({
                "job_id": job["job_id"], "seed": job["seed"],
                "candidate_team": job["teams"].index(pair[0]),
                "path": path,
                "new_argv": play_args(manifest, job, str(path)),
                "resume_extra": [
                    arg for team in (0, 1)
                    for arg in (f"--team-{team}-api-key-env", endpoint["api_key_env"])
                ],
            })
        row["status"] = "running"
        _write_queue(stage, identity, rows, guard, halted)
        try:
            with _suite_lock(output):
                results, halted = run_pair(output, suite, games, guard, halted=halted)
        except KeyboardInterrupt:
            row.update(status="incomplete", reason="interrupted")
            _write_queue(stage, identity, rows, guard, halted)
            raise
        row["completed_games"] = sum(r["complete"] for r in results)
        row["not_started_games"] = sum(r["failure_kind"] == "not_started" for r in results)
        if row["completed_games"] == row["planned_games"]:
            row.update(status="completed", reason=None)
        elif halted is not None:
            row.update(status="halted", reason=halted["stop_reason"])
        else:
            kinds = sorted({r["failure_kind"] for r in results if not r["complete"]})
            row.update(status="incomplete", reason=",".join(kinds))
        _write_queue(stage, identity, rows, guard, halted)
    return rows, halted


def queue_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a frozen competition's round-robin queue")
    parser.add_argument("--competition", choices=sorted(COMPETITIONS), default=DEFAULT_COMPETITION)
    parser.add_argument("--track", required=True, choices=TRACKS)
    parser.add_argument("--root", type=Path, default=Path("runs/competitions"))
    parser.add_argument("--max-cost-usd", type=float, help="Stop before a request once the stage's reported cost reaches this")
    parser.add_argument("--max-requests", type=int, help="Stop before a request once the stage sent this many")
    parser.add_argument("--max-wall-seconds", type=float, help="Stop before a request after this long in this invocation")
    args = parser.parse_args(argv)
    try:
        manifest = load_competition(args.competition)
        limits = Limits(args.max_cost_usd, args.max_requests, args.max_wall_seconds)
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    if args.track == "publication" and args.max_cost_usd is None:
        parser.error("--max-cost-usd is required for the publication track")
    load_dotenv(Path.cwd() / ".env", override=False)
    key_env = manifest["endpoint"]["api_key_env"]
    if not os.environ.get(key_env):
        parser.error(f"Set {key_env} before running the queue")
    # Routing pins guarantee the provider; the catalog guards the alias behind each model ID.
    try:
        problems = check_catalog(manifest)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"Catalog preflight failed ({exc}); refusing to run unverified models")
    if problems:
        parser.exit(2, "".join(f"catalog: {problem}\n" for problem in problems)
                    + f"{parser.prog}: Catalog preflight found problems; queue not started.\n")
    stage = args.root / manifest["competition_id"] / args.track
    guard = SpendingGuard(stage / "ledger.jsonl", limits)
    try:
        rows, halted = run_queue(stage, manifest, args.track, guard)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps({
        "stage": str(stage),
        "pairings": {row["pairing_id"]: f"{row['status']} {row['completed_games']}/{row['planned_games']}" for row in rows},
        "halted": halted,
        "spend": guard.totals(),
    }, indent=2))
    return 0 if all(row["status"] == "completed" for row in rows) else 1

"""Mirrored, fixed-opponent benchmark with durable per-game evidence."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import random
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from dotenv import load_dotenv

from llmoose.agents.factory import POLICY_NAMES
from llmoose.agents.prompt import PROMPT_VERSION, PROMPT_VERSIONS
from llmoose.agents.providers import OPENROUTER_BASE_URL, ChatCompletionProvider
from llmoose.benchmark.budget import Limits, SpendingGuard
from llmoose.cli import play_command
from llmoose.rules.ruleset import FEDERATION_RULESET_ID, RULESET_IDS
from llmoose.simulation.artifacts import atomic_json, current_source_digest
from llmoose.simulation.failures import HALT_KINDS, PAUSE_EXIT_CODE, BudgetHalt
from llmoose.simulation.reporting import LLMMetrics
from llmoose.simulation.runs import PAUSE_FILE
from llmoose.simulation.validation import recover_run, validate_run

SCHEMA = "llmoose.benchmark"
SCHEMA_VERSION = 2
# Stops no side caused; any other unattributed stop is "unknown".
_SIDELESS_KINDS = frozenset({"step_limit", "interrupted", "budget_halt", "not_started"})
_MISSING = object()
_EXAMPLE_MODEL_IDS = {"MODEL", "OTHER_MODEL", "CANDIDATE_MODEL", "OPPONENT_MODEL"}


@contextmanager
def _suite_lock(output: Path):
    with (output / ".benchmark.lock").open("a+b") as handle:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Another process is running this benchmark") from None
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _seeds(value: str) -> list[int]:
    try:
        seeds = [int(item.strip()) for item in value.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError("--seeds must be comma-separated integers") from None
    if not seeds or len(set(seeds)) != len(seeds):
        raise argparse.ArgumentTypeError("--seeds must be nonempty and unique")
    return seeds


def _changed_fields(saved: Any, requested: Any, prefix: str = "") -> list[str]:
    """Name manifest differences without dumping large or private values."""
    if saved is _MISSING or requested is _MISSING:
        return [prefix]
    if isinstance(saved, dict) and isinstance(requested, dict):
        return [
            field
            for key in sorted(saved.keys() | requested.keys())
            for field in _changed_fields(
                saved.get(key, _MISSING), requested.get(key, _MISSING),
                f"{prefix}.{key}" if prefix else key
            )
        ]
    return [prefix] if saved != requested else []


def _side(args: argparse.Namespace, prefix: str) -> dict[str, Any]:
    kind = getattr(args, prefix or "candidate")
    llm = kind == "llm"
    model = getattr(args, f"{prefix}_model" if prefix else "model") if llm else None
    return {
        "participant_id": getattr(args, f"{prefix}_participant_id" if prefix else "participant_id")
        or model or kind,
        "kind": kind,
        "model": model,
        "base_url": getattr(args, f"{prefix}_base_url" if prefix else "base_url") if llm else None,
        "provider": None,
        "expected_models": [],
        "sampling": {"temperature": args.temperature, "temperature_supported": True} if llm else None,
    }


def _manifest(args: argparse.Namespace) -> dict[str, Any]:
    uses_llm = "llm" in (args.candidate, args.opponent)
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "suite_id": args.suite_id,
        "seeds": args.seeds,
        "ruleset": args.ruleset,
        "target_score": args.target_score,
        "max_steps": args.max_steps,
        "sides": {"candidate": _side(args, ""), "opponent": _side(args, "opponent")},
        "model_settings": {
            "prompt_version": args.prompt_version,
            "max_tokens": args.max_tokens,
            "timeout": args.timeout,
            "strict": not args.assisted,
            "response_mode": args.llm_response_mode,
        } if uses_llm else None,
        "pairing": "candidate plays team 0 and team 1 for every seed",
        "initial_dealer": "NORTH",
        "primary_metric": "candidate win fraction over complete seed pairs",
        "incomplete_pair_policy": "exclude from primary metric; retain in coverage and job rows",
        "source_sha256": current_source_digest(),
    }


def _job_path(output: Path, seed: int, candidate_team: int) -> Path:
    return output / "jobs" / f"seed-{seed}-candidate-team-{candidate_team}"


def _play_args(args: argparse.Namespace, seed: int, team: int, path: Path) -> list[str]:
    names = [args.opponent, args.opponent]
    names[team] = args.candidate
    command = [
        "--seed", str(seed), "--ruleset", args.ruleset,
        "--target-score", str(args.target_score), "--max-steps", str(args.max_steps),
        "--team-0", names[0], "--team-1", names[1],
        "--run-dir", str(path),
    ]
    if "llm" in (args.candidate, args.opponent):
        command += [
            "--prompt-version", str(args.prompt_version),
            "--llm-response-mode", args.llm_response_mode,
            "--temperature", str(args.temperature),
            "--max-tokens", str(args.max_tokens), "--timeout", str(args.timeout),
        ]
        if not args.assisted:
            command.append("--llm-strict")
        for assigned_team, kind in enumerate(names):
            if kind != "llm":
                continue
            candidate_side = assigned_team == team
            command += [
                f"--team-{assigned_team}-model",
                args.model if candidate_side else args.opponent_model,
                f"--team-{assigned_team}-base-url",
                args.base_url if candidate_side else args.opponent_base_url,
            ]
            key_env = args.api_key_env if candidate_side else args.opponent_api_key_env
            if key_env:
                command += [f"--team-{assigned_team}-api-key-env", key_env]
    return command


def _play(command: list[str], guard: SpendingGuard | None = None) -> tuple[str | None, bool]:
    """Return (error, paused); artifact integrity is checked by the caller."""
    try:
        code = play_command(command, guard=guard)
    except SystemExit as exc:
        code = exc.code
    if code == 130:
        raise KeyboardInterrupt
    if code == PAUSE_EXIT_CODE:
        return None, True
    if code not in (None, 0):
        return f"Match command exited with status {code}", False
    return None, False


def run_game(
    path: Path, new_argv: list[str], resume_extra: list[str], guard: SpendingGuard | None
) -> tuple[str, str | None]:
    """Start, resume, or finalize one game; return (validation status, error)."""
    error = None
    try:
        if path.exists():
            verdict = validate_run(path, allow_partial=True)
            if verdict["status"] == "needs_finalization":
                recover_run(path)
            elif verdict["status"] == "partial":
                error, _ = _play(["--resume-run", str(path), *resume_extra], guard)
        else:
            error, _ = _play(new_argv, guard)
        return validate_run(path, allow_partial=True)["status"], error
    except (OSError, ValueError, KeyError, TypeError, SystemExit) as exc:
        return "invalid", str(exc)


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text()) if path.exists() else {}


def job_row(
    output: Path, path: Path, *, job_id: str, seed: int, candidate_team: int,
    sides: dict[str, dict[str, Any]], validation_status: str, error: str | None,
) -> dict[str, Any]:
    """One v2 game row; failure facts come from the run's own typed records."""
    result, report, pause = _read(path / "result.json"), _read(path / "report.json"), {}
    complete = (
        validation_status == "finalized" and result.get("status") == "completed"
        and result.get("winner") in (0, 1)
    )
    seat, stop_reason = None, None
    if complete:
        kind = None
    elif validation_status == "invalid":
        kind = "other"
    elif validation_status == "finalized":
        kind, seat = result.get("failure_kind") or "other", result.get("failing_seat")
    else:
        pause = _read(path / PAUSE_FILE)
        if pause:
            kind, seat, stop_reason = pause["failure_kind"], pause["failing_seat"], pause["stop_reason"]
        else:
            try:
                unfinished = validate_run(path, allow_partial=True)["unfinished_attempt_ids"]
            except (OSError, ValueError, KeyError, TypeError):
                unfinished = []
            kind = "outcome_unknown" if unfinished else "interrupted"
    teams = {"candidate": candidate_team, "opponent": 1 - candidate_team}
    if kind is None or kind in _SIDELESS_KINDS:
        failing_side = "none"
    elif seat is None:
        failing_side = "unknown"
    else:
        failing_side = "candidate" if seat % 2 == candidate_team else "opponent"
    llm = report.get("llm", {})
    by_team, models = llm.get("by_team", {}), llm.get("resolved_models_by_team", {})
    assisted = {
        side: 0 if sides[side]["kind"] != "llm"
        else (by_team.get(str(team), {}).get("fallbacks", 0) if report else None)
        for side, team in teams.items()
    }
    game_teams = report.get("game", {}).get("teams", [])
    # Unfinished games keep their partial score from the report.
    scores = result.get("scores") or (
        [team["stones"] for team in game_teams] if len(game_teams) == 2 else None
    )

    def metrics(team: int, side: str) -> dict[str, Any] | None:
        # Null only when the report is missing; a silent LLM side reports zeros.
        if not report or sides[side]["kind"] != "llm":
            return by_team.get(str(team)) if report else None
        return by_team.get(str(team)) or LLMMetrics().to_dict()
    return {
        "job_id": job_id,
        "seed": seed,
        "candidate_team": candidate_team,
        "run_dir": str(path.relative_to(output)),
        "run_id": result.get("run_id") or report.get("run_id"),
        "validation_status": validation_status,
        "status": result.get("status") or report.get("status", "partial"),
        "error": error if validation_status == "invalid"
        else (result.get("error") or report.get("error") or error),
        "complete": complete,
        "failure_kind": kind,
        "failing_side": failing_side,
        "stop_reason": stop_reason,
        "assisted_actions": assisted,
        "used_fallback": None if None in assisted.values() else any(assisted.values()),
        "candidate_won": result["winner"] == candidate_team if complete else None,
        "candidate_stone_margin": scores[candidate_team] - scores[1 - candidate_team] if complete else None,
        "scores": scores,
        "actions": result.get("actions", report.get("game", {}).get("actions")),
        "candidate_game": game_teams[candidate_team] if len(game_teams) == 2 else None,
        "opponent_game": game_teams[1 - candidate_team] if len(game_teams) == 2 else None,
        "candidate_llm_metrics": metrics(candidate_team, "candidate"),
        "opponent_llm_metrics": metrics(1 - candidate_team, "opponent"),
        "candidate_resolved_models": models.get(str(candidate_team), []),
        "opponent_resolved_models": models.get(str(1 - candidate_team), []),
    }


def not_started_row(
    output: Path, path: Path, *, job_id: str, seed: int, candidate_team: int, stop_reason: str,
) -> dict[str, Any]:
    return {
        "job_id": job_id, "seed": seed, "candidate_team": candidate_team,
        "run_dir": str(path.relative_to(output)) if path.exists() else None,
        "run_id": None, "validation_status": None, "status": "not_started", "error": None,
        "complete": False, "failure_kind": "not_started", "failing_side": "none",
        "stop_reason": stop_reason, "assisted_actions": {"candidate": 0, "opponent": 0},
        "used_fallback": False, "candidate_won": None, "candidate_stone_margin": None,
        "scores": None, "actions": None,
    }


def _resume_extra(args: argparse.Namespace, team: int) -> list[str]:
    extra = []
    for assigned_team in (0, 1):
        candidate_side = assigned_team == team
        key_env = args.api_key_env if candidate_side else args.opponent_api_key_env
        if key_env and (args.candidate if candidate_side else args.opponent) == "llm":
            extra += [f"--team-{assigned_team}-api-key-env", key_env]
    return extra


def _status(path: Path) -> str | None:
    try:
        return validate_run(path, allow_partial=True)["status"] if path.exists() else None
    except (OSError, ValueError, KeyError, TypeError):
        return "invalid"


def run_pair(
    output: Path,
    manifest: dict[str, Any],
    games: list[dict[str, Any]],
    guard: SpendingGuard | None,
    *,
    halted: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str] | None]:
    """Run planned games in order; after a halt, unfinished games become not_started rows.

    Each game: job_id, seed, candidate_team, path, new_argv, resume_extra.
    """
    jobs: list[dict[str, Any]] = []
    for game in games:
        keys = {key: game[key] for key in ("job_id", "seed", "candidate_team")}
        path = game["path"]
        status = _status(path)
        error = None
        if status in (None, "partial", "needs_finalization") and halted is None and guard is not None:
            try:
                guard.check()
            except BudgetHalt as exc:
                halted = {"failure_kind": "budget_halt", "stop_reason": exc.reason, "job_id": game["job_id"]}
        if status in (None, "partial", "needs_finalization") and halted is None:
            if guard is not None:
                ids = [manifest["sides"][side]["participant_id"] for side in ("candidate", "opponent")]
                guard.context = {"suite_id": manifest["suite_id"], "job_id": game["job_id"]}
                guard.team_participants = ids if game["candidate_team"] == 0 else ids[::-1]
            status, error = run_game(path, game["new_argv"], game["resume_extra"], guard)
        if status is None:
            row = not_started_row(output, path, stop_reason=halted["stop_reason"], **keys)
        else:
            row = job_row(
                output, path, sides=manifest["sides"], validation_status=status, error=error, **keys
            )
            if halted is None and row["failure_kind"] in HALT_KINDS:
                halted = {
                    "failure_kind": row["failure_kind"],
                    "stop_reason": row["stop_reason"] or row["failure_kind"],
                    "job_id": game["job_id"],
                }
        jobs.append(row)
        atomic_json(output / "summary.json", aggregate(manifest, jobs, halted=halted))
    return jobs, halted


def _interval(values: list[float], *, seed: int = 2026, repetitions: int = 2000) -> list[float] | None:
    if not values:
        return None
    rng = random.Random(seed)
    estimates = sorted(
        sum(rng.choice(values) for _ in values) / len(values)
        for _ in range(repetitions)
    )
    return [estimates[int(0.025 * (repetitions - 1))], estimates[int(0.975 * (repetitions - 1))]]


def aggregate(
    manifest: dict[str, Any], jobs: list[dict[str, Any]], *, halted: dict[str, str] | None = None
) -> dict[str, Any]:
    """Aggregate by seed, never silently treating a failed half-pair as a loss."""
    by_seed = {seed: [] for seed in manifest["seeds"]}
    for job in jobs:
        by_seed[job["seed"]].append(job)
    pairs = []
    for seed, rows in by_seed.items():
        rows = sorted(rows, key=lambda row: row["candidate_team"])
        complete = len(rows) == 2 and {row["candidate_team"] for row in rows} == {0, 1} and all(row["complete"] for row in rows)
        pairs.append({
            "seed": seed,
            "complete": complete,
            "candidate_win_fraction": sum(row["candidate_won"] for row in rows) / 2 if complete else None,
            "candidate_mean_stone_margin": sum(row["candidate_stone_margin"] for row in rows) / 2 if complete else None,
            "jobs": [row["job_id"] for row in rows],
        })
    wins = [pair["candidate_win_fraction"] for pair in pairs if pair["complete"]]
    margins = [pair["candidate_mean_stone_margin"] for pair in pairs if pair["complete"]]
    return {
        "schema": "llmoose.benchmark-report",
        "schema_version": SCHEMA_VERSION,
        "suite_id": manifest["suite_id"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_sha256": manifest["source_sha256"],
        "coverage": {
            "planned_games": len(manifest["seeds"]) * 2,
            "completed_games": sum(job["complete"] for job in jobs),
            "complete_pairs": len(wins),
            "planned_pairs": len(manifest["seeds"]),
        },
        "candidate_win_rate": sum(wins) / len(wins) if wins else None,
        "candidate_win_rate_95pct_bootstrap": _interval(wins),
        "confidence_method": {
            "type": "percentile_bootstrap", "cluster": "seed_pair",
            "repetitions": 2000, "seed": 2026, "confidence_level": 0.95,
        },
        "candidate_mean_stone_margin": sum(margins) / len(margins) if margins else None,
        "scoring_note": "natural results only; failure_policy (forfeits) is applied by the results table",
        "failure_kinds": {
            kind: sum(job.get("failure_kind") == kind for job in jobs)
            for kind in sorted({job.get("failure_kind") for job in jobs} - {None})
        },
        "halted": halted,
        "pairs": pairs,
        "jobs": jobs,
    }


def benchmark_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a mirrored fixed-opponent Mus benchmark")
    parser.add_argument("--suite-id", required=True)
    parser.add_argument("--seeds", required=True, type=_seeds)
    parser.add_argument("--candidate", required=True, choices=POLICY_NAMES)
    parser.add_argument("--opponent", required=True, choices=POLICY_NAMES)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--ruleset", choices=RULESET_IDS, default=FEDERATION_RULESET_ID)
    parser.add_argument("--target-score", type=int, default=40)
    parser.add_argument("--max-steps", type=int, default=10_000)
    parser.add_argument("--model")
    parser.add_argument("--base-url", default=OPENROUTER_BASE_URL)
    parser.add_argument("--api-key-env")
    parser.add_argument("--opponent-model")
    parser.add_argument("--opponent-base-url", default=OPENROUTER_BASE_URL)
    parser.add_argument("--opponent-api-key-env")
    parser.add_argument("--participant-id", help="Candidate label in reports (default: model or policy)")
    parser.add_argument("--opponent-participant-id")
    parser.add_argument("--max-cost-usd", type=float, help="Stop before a request once reported cost reaches this")
    parser.add_argument("--max-requests", type=int, help="Stop before a request once this many were sent")
    parser.add_argument("--max-wall-seconds", type=float, help="Stop before a request after this long")
    parser.add_argument("--prompt-version", type=int, choices=PROMPT_VERSIONS, default=PROMPT_VERSION)
    parser.add_argument(
        "--llm-response-mode", choices=("strict", "compatible"), default="strict",
        help="Response parsing: strict envelope (default) or compatible final envelope with extra wording",
    )
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--assisted", action="store_true", help="Enable retries and conservative fallback for LLM actions")
    args = parser.parse_args(argv)
    if not args.suite_id.strip() or args.target_score < 2 or args.max_steps < 1:
        parser.error("Provide a nonempty suite ID, target score >= 2, and positive max steps")
    if args.candidate == "llm" and not args.model:
        parser.error("--model is required for an LLM candidate")
    if args.opponent == "llm" and not args.opponent_model:
        parser.error("--opponent-model is required for an LLM opponent")
    for option, kind, model in (
        ("--model", args.candidate, args.model),
        ("--opponent-model", args.opponent, args.opponent_model),
    ):
        if kind == "llm" and model in _EXAMPLE_MODEL_IDS:
            parser.error(f"{option}={model} is an example placeholder; use a real provider model ID")
    if args.assisted and "llm" not in (args.candidate, args.opponent):
        parser.error("--assisted requires an LLM policy")
    if args.llm_response_mode != "strict" and "llm" not in (args.candidate, args.opponent):
        parser.error("--llm-response-mode compatible requires an LLM policy")
    if "llm" in (args.candidate, args.opponent):
        load_dotenv(Path.cwd() / ".env", override=False)
        try:
            for kind, model, base_url, requested_key_env in (
                (args.candidate, args.model, args.base_url, args.api_key_env),
                (args.opponent, args.opponent_model, args.opponent_base_url, args.opponent_api_key_env),
            ):
                if kind != "llm":
                    continue
                key_env = requested_key_env
                if key_env is None and base_url.rstrip("/") == OPENROUTER_BASE_URL:
                    key_env = "OPENROUTER_API_KEY"
                if key_env and not os.environ.get(key_env):
                    raise ValueError(f"Set {key_env} before running an LLM policy")
                ChatCompletionProvider(
                    model=model,
                    api_key=os.environ.get(key_env, "") if key_env else "",
                    base_url=base_url,
                    timeout=args.timeout,
                    max_tokens=args.max_tokens,
                    temperature=args.temperature,
                )
        except ValueError as exc:
            parser.error(str(exc))
    manifest = _manifest(args)
    path = args.output / "benchmark.json"
    if path.exists():
        differences = _changed_fields(json.loads(path.read_text()), manifest)
        if differences:
            parser.exit(
                2,
                f"{parser.prog}: Existing benchmark manifest differs in "
                + ", ".join(differences)
                + f". Inspect {path} or use a new output directory.\n",
            )
    else:
        if args.output.exists() and any(args.output.iterdir()):
            parser.error("Output directory is not empty and has no benchmark manifest")
        args.output.mkdir(parents=True, exist_ok=True)
        atomic_json(path, manifest)
    try:
        guard = SpendingGuard(args.output / "ledger.jsonl", Limits(
            args.max_cost_usd, args.max_requests, args.max_wall_seconds
        ))
    except ValueError as exc:
        parser.error(str(exc))
    games = [
        {
            "job_id": f"seed-{seed}-candidate-team-{team}", "seed": seed, "candidate_team": team,
            "path": _job_path(args.output, seed, team),
            "new_argv": _play_args(args, seed, team, _job_path(args.output, seed, team)),
            "resume_extra": _resume_extra(args, team),
        }
        for seed in args.seeds for team in (0, 1)
    ]
    try:
        with _suite_lock(args.output):
            jobs, halted = run_pair(args.output, manifest, games, guard)
    except ValueError as exc:
        parser.error(str(exc))
    report = aggregate(manifest, jobs, halted=halted)
    print(json.dumps({
        "coverage": report["coverage"], "candidate_win_rate": report["candidate_win_rate"],
        "confidence_interval": report["candidate_win_rate_95pct_bootstrap"],
        "failure_kinds": report["failure_kinds"], "halted": halted, "spend": guard.totals(),
    }, indent=2))
    return 0 if report["coverage"]["complete_pairs"] == report["coverage"]["planned_pairs"] else 1

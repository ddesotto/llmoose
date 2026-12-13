"""Mirrored games: a challenger model against a competition model on development deals.

The challenger is a tinker:// checkpoint or an OpenRouter model ID pinned to one provider.
The opponent keeps its frozen competition settings (looked up in any competition); the
challenger gets the same prompt, limits and strict mode. Each seed is played twice with
the teams swapped. Games run one at a time and stop once the reported cost reaches the cap.
Usage: python scripts/play_student.py --student tinker://.../sampler_weights/final --opponent inkling-2-mini --seeds 1000-1002 --max-cost-usd 1
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from llmoose.benchmark.competition import COMPETITIONS, load_competition, play_args
from llmoose.benchmark.contract import development_manifest
from llmoose.cli import play_command

TEAM_OPTIONS = ("model", "base-url", "api-key-env", "provider", "expected-model", "temperature")


def student_argv(argv: list[str], team: int, student: str, temperature: float) -> list[str]:
    """Replace one team's API settings with the Tinker checkpoint."""
    drop = {f"--team-{team}-{name}" for name in TEAM_OPTIONS}
    out, skip = [], False
    for arg in argv:
        if skip:
            skip = False
        elif arg in drop:
            skip = True
        elif arg != f"--team-{team}-no-temperature":
            out.append(arg)
    return out + [f"--team-{team}-model", student, f"--team-{team}-temperature", str(temperature)]


def _seeds(text: str) -> list[int]:
    lo, _, hi = text.partition("-")
    return list(range(int(lo), int(hi or lo) + 1))


def _cost(run: Path) -> float:
    path = run / "decisions.jsonl"
    if not path.exists():
        return 0.0
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return sum(_request_cost(r.get("usage") or {}) for r in rows)


def _request_cost(usage: dict) -> float:
    """Total spend, including what a bring-your-own key bills upstream (reported cost is then 0)."""
    upstream = (usage.get("cost_details") or {}).get("upstream_inference_cost") or 0.0
    return max(usage.get("cost") or 0.0, upstream if usage.get("is_byok") else 0.0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--competition", choices=sorted(COMPETITIONS), default="v2")
    parser.add_argument("--student", required=True, help="tinker:// checkpoint or OpenRouter model ID")
    parser.add_argument("--student-provider", default="anthropic", help="OpenRouter provider slug for an OpenRouter challenger")
    parser.add_argument("--opponent", required=True, help="Competition model name, e.g. inkling-2-mini")
    parser.add_argument("--seeds", required=True, help="Development seed range, e.g. 1000-1002")
    parser.add_argument("--track", choices=("smoke", "publication"), default="publication")
    parser.add_argument("--student-temperature", type=float, default=0.0)
    parser.add_argument("--max-cost-usd", type=float, required=True)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    load_dotenv(Path.cwd() / ".env", override=False)
    manifest = load_competition(args.competition)
    if args.opponent not in {m["name"] for m in manifest["models"]}:
        others = [m for c in COMPETITIONS for m in load_competition(c)["models"] if m["name"] == args.opponent]
        if not others:
            parser.error(f"unknown opponent {args.opponent}")
        manifest = {**manifest, "models": [*manifest["models"], others[0]]}
    tinker = args.student.startswith("tinker://")
    if not tinker:
        manifest = {**manifest, "models": [*manifest["models"], {
            "name": args.student, "model": args.student, "accepted_response_models": [args.student],
            "provider": args.student_provider, "temperature": None}]}
    seeds = _seeds(args.seeds)
    if not set(seeds) <= set(development_manifest()["deal_groups"]["development"]):
        parser.error("student games must use development deals only")

    def spent() -> float:
        return sum(_cost(p) for p in args.root.glob("seed-*"))

    for seed in seeds:
        for team in (0, 1):
            if spent() >= args.max_cost_usd:
                print(f"Stopping: ${spent():.2f} reached the ${args.max_cost_usd:.2f} cap")
                return 1
            run = args.root / f"seed-{seed}-student-team-{team}"
            if (run / "result.json").exists():
                continue
            job = {"track": args.track, "seed": seed, "teams": [args.opponent, args.opponent]}
            if run.exists():
                argv = ["--resume-run", str(run)]
            elif tinker:
                argv = student_argv(play_args(manifest, job, str(run)), team, args.student, args.student_temperature)
            else:
                job["teams"][team] = args.student
                argv = play_args(manifest, job, str(run))
            code = play_command(argv)
            print(f"seed {seed} student team {team}: exit {code}, total ${spent():.2f}", flush=True)
            if code != 0:
                return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

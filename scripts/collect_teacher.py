"""Collect teacher self-play games on training deals for SFT demonstrations.

One competition model plays both partnerships under that competition's frozen
settings. Games run one at a time and stop once the reported cost reaches the cap.
Usage: python scripts/collect_teacher.py --model gpt-6.1-terra --seeds 0-9 --max-cost-usd 3
(or --model anthropic/claude-opus-5.5, an OpenRouter ID pinned to --provider)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from llmoose.benchmark.competition import COMPETITIONS, load_competition, play_args
from llmoose.benchmark.contract import development_manifest
from llmoose.cli import play_command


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
    parser.add_argument("--competition", choices=sorted(COMPETITIONS), default="v1")
    parser.add_argument("--model", required=True, help="Competition model name, or an OpenRouter model ID")
    parser.add_argument("--provider", default="anthropic", help="OpenRouter provider slug for a model ID outside the competition")
    parser.add_argument("--seeds", required=True, help="Training seed range, e.g. 0-9")
    parser.add_argument("--max-cost-usd", type=float, required=True)
    parser.add_argument("--root", type=Path, default=Path("runs/teacher"))
    args = parser.parse_args()
    load_dotenv(Path.cwd() / ".env", override=False)
    manifest = load_competition(args.competition)
    if args.model not in {m["name"] for m in manifest["models"]}:
        manifest = {**manifest, "models": [*manifest["models"], {
            "name": args.model, "model": args.model, "accepted_response_models": [args.model],
            "provider": args.provider, "temperature": None}]}
    train = set(development_manifest()["deal_groups"]["train"])
    seeds = _seeds(args.seeds)
    if not set(seeds) <= train:
        parser.error("teacher games must use training deals only")
    def spent() -> float:
        return sum(_cost(p) for p in (args.root / args.model).glob("seed-*"))

    for seed in seeds:
        if spent() >= args.max_cost_usd:
            print(f"Stopping: ${spent():.2f} reached the ${args.max_cost_usd:.2f} cap")
            return 1
        run = args.root / args.model / f"seed-{seed}"
        if (run / "result.json").exists():
            continue
        job = {"track": "publication", "seed": seed, "teams": [args.model, args.model]}
        argv = ["--resume-run", str(run)] if run.exists() else play_args(manifest, job, str(run))
        code = play_command(argv)
        print(f"seed {seed}: exit {code}, total ${spent():.2f}")
        if code != 0:
            return code
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

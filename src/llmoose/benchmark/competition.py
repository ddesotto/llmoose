"""Frozen competition manifests, job plan, and catalog preflight."""

from __future__ import annotations

import argparse
import itertools
import json
import math
from typing import Any, Sequence
from urllib.parse import quote
from urllib.request import Request, urlopen

from llmoose.agents.prompt import PROMPT_VERSIONS
from llmoose.benchmark.contract import development_manifest, fingerprint, load_data
from llmoose.rules.ruleset import RULESET_IDS

# Each published competition is frozen: a version maps to its manifest and hash.
COMPETITIONS = {
    "v1": ("competition_v1.json", "6f410e4ccb58a213804194ea37f46de30f38ecd08de34ff9f335d54887569374"),
    "v2": ("competition_v2.json", "7e83176331f08b4b0c611e867eb7ef3da590641625056c3aaafb73a93c1dc71e"),
}
DEFAULT_COMPETITION = "v1"
MANIFEST_FILE, FROZEN_SHA256 = COMPETITIONS[DEFAULT_COMPETITION]
TRACKS = ("smoke", "publication")
FAILURE_POLICY = {
    "invalid_output": "forfeit", "truncated": "forfeit",
    "provider_error": "exclude", "model_mismatch": "exclude", "step_limit": "exclude",
    "interrupted": "exclude", "outcome_unknown": "exclude", "budget_halt": "exclude",
    "not_started": "exclude", "other": "exclude",
    "assisted_actions": "exclude_precedes_forfeit",
}
_PLACEHOLDERS = {"MODEL", "OTHER_MODEL", "CANDIDATE_MODEL", "OPPONENT_MODEL"}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate(manifest: dict[str, Any]) -> None:
    """Reject a manifest that cannot define one unambiguous competition."""
    groups = development_manifest()["deal_groups"]
    _require(manifest["environment_sha256"] == development_manifest()["environment_sha256"],
             "Competition environment hash differs from the development suite")
    models = manifest["models"]
    _require(len(models) >= 2, "A competition needs at least two models")
    names = [m["name"] for m in models]
    _require(len(set(names)) == len(names), "Model names must be unique")
    _require(len({m["model"] for m in models}) == len(models), "Model IDs must be distinct")
    for m in models:
        _require(m["model"] not in _PLACEHOLDERS and "/" in m["model"],
                 f"{m['name']}: use a real provider model ID")
        _require(bool(m["accepted_response_models"]) and all(m["accepted_response_models"]),
                 f"{m['name']}: list accepted returned model IDs")
        _require(bool(m["provider"].strip()), f"{m['name']}: provider pin required")
        t = m["temperature"]
        _require(t is None or (math.isfinite(t) and 0 <= t <= 2), f"{m['name']}: bad temperature")
        _require(bool(m.get("temperature_note")),
                 f"{m['name']}: cite the vendor source of its temperature, or why it is omitted")
        _require(bool(m["reasoning"]), f"{m['name']}: label reasoning settings")
    s = manifest["settings"]
    _require(s["ruleset"] in RULESET_IDS, "Unknown ruleset")
    _require(s["prompt_version"] in PROMPT_VERSIONS, "Unknown prompt version")
    _require(s["llm_response_mode"] in {"strict", "compatible"}, "Unknown response mode")
    _require(s["max_tokens"] >= 1 and s["timeout_seconds"] > 0, "Bad token or timeout limit")
    budget = s.get("reasoning_max_tokens")
    _require(budget is None or (type(budget) is int and 0 < budget < s["max_tokens"]),
             "The reasoning budget must be a positive integer below max_tokens")
    _require(set(manifest["tracks"]) == set(TRACKS), f"Tracks must be {TRACKS}")
    used: set[int] = set()
    for name, track in manifest["tracks"].items():
        seeds = track["seeds"]
        _require(bool(seeds) and len(set(seeds)) == len(seeds), f"{name}: seeds must be unique")
        _require(set(seeds) <= set(groups[track["deal_group"]]),
                 f"{name}: seeds outside the {track['deal_group']} deal group")
        _require(track["deal_group"] != "train", f"{name}: never evaluate on training deals")
        _require(not used.intersection(seeds), "Tracks share seeds")
        used.update(seeds)
        _require(track["target_score"] >= 2 and track["max_steps"] >= 1, f"{name}: bad limits")
    _require(manifest["tracks"]["publication"]["scored"]
             and not manifest["tracks"]["smoke"]["scored"], "Only publication is scored")
    _require(manifest["failure_policy"] == FAILURE_POLICY,
             "Failure policy must map exactly the runner's failure kinds")


def load_competition(version: str = DEFAULT_COMPETITION, *, verify_frozen: bool = True) -> dict[str, Any]:
    if version not in COMPETITIONS:
        raise ValueError(f"Unknown competition {version!r}; choose from {sorted(COMPETITIONS)}")
    filename, frozen = COMPETITIONS[version]
    manifest = load_data(filename)
    if verify_frozen and fingerprint(manifest) != frozen:
        raise ValueError("Competition manifest drift: publish a new competition version")
    validate(manifest)
    return manifest


def load_competition_by_sha256(sha256: str) -> dict[str, Any]:
    """The frozen manifest a queue recorded, found by its hash."""
    for version, (_, frozen) in COMPETITIONS.items():
        if frozen == sha256:
            return load_competition(version)
    raise ValueError("Queue was run under an unknown competition manifest")


def plan(manifest: dict[str, Any], track: str) -> list[dict[str, Any]]:
    """Every game of a track: pairing x seed x team assignment, in a stable order."""
    spec = manifest["tracks"][track]
    jobs = []
    for a, b in itertools.combinations(manifest["models"], 2):
        for seed in spec["seeds"]:
            for teams in ((a, b), (b, a)):
                jobs.append({
                    "job_id": f"{track}:{a['name']}~{b['name']}:{seed}:{teams[0]['name']}-team-0",
                    "track": track,
                    "pairing": [a["name"], b["name"]],
                    "seed": seed,
                    "teams": [teams[0]["name"], teams[1]["name"]],
                })
    return jobs


def play_args(manifest: dict[str, Any], job: dict[str, Any], run_dir: str) -> list[str]:
    """The llmoose-play argv that runs one planned game under the frozen settings."""
    s, track = manifest["settings"], manifest["tracks"][job["track"]]
    by_name = {m["name"]: m for m in manifest["models"]}
    argv = [
        "--seed", str(job["seed"]), "--ruleset", s["ruleset"],
        "--target-score", str(track["target_score"]), "--max-steps", str(track["max_steps"]),
        "--team-0", "llm", "--team-1", "llm", "--run-dir", run_dir,
        "--prompt-version", str(s["prompt_version"]),
        "--llm-response-mode", s["llm_response_mode"],
        "--max-tokens", str(s["max_tokens"]), "--timeout", str(s["timeout_seconds"]),
    ]
    if s.get("reasoning_max_tokens") is not None:
        argv += ["--reasoning-max-tokens", str(s["reasoning_max_tokens"])]
    if s["unassisted"]:
        argv.append("--llm-strict")
    if s["include_reasoning"]:
        argv.append("--reasoning")
    for team, name in enumerate(job["teams"]):
        m = by_name[name]
        argv += [
            f"--team-{team}-model", m["model"],
            f"--team-{team}-base-url", manifest["endpoint"]["base_url"],
            f"--team-{team}-api-key-env", manifest["endpoint"]["api_key_env"],
            f"--team-{team}-provider", m["provider"],
        ]
        for accepted in m["accepted_response_models"]:
            argv += [f"--team-{team}-expected-model", accepted]
        if m["temperature"] is None:
            argv.append(f"--team-{team}-no-temperature")
        else:
            argv += [f"--team-{team}-temperature", str(m["temperature"])]
    return argv


def _get_json(url: str) -> Any:
    with urlopen(Request(url, headers={"Accept": "application/json"}), timeout=30) as response:
        return json.load(response)


def check_catalog(manifest: dict[str, Any], fetch=_get_json) -> list[str]:
    """Problems found in OpenRouter's public catalog; an empty list means ready."""
    base = manifest["endpoint"]["base_url"].rstrip("/")
    catalog = {m["id"]: m for m in fetch(f"{base}/models")["data"]}
    problems = []
    for m in manifest["models"]:
        entry = catalog.get(m["model"])
        if entry is None:
            problems.append(f"{m['name']}: {m['model']} is not listed")
            continue
        if entry.get("canonical_slug") not in m["accepted_response_models"]:
            problems.append(f"{m['name']}: alias now resolves to {entry.get('canonical_slug')!r}")
        params = entry.get("supported_parameters") or []
        if m["temperature"] is not None and "temperature" not in params:
            problems.append(f"{m['name']}: temperature is no longer supported")
        endpoints = fetch(f"{base}/models/{quote(m['model'])}/endpoints")["data"]["endpoints"]
        pinned = [e for e in endpoints if e.get("tag") == m["provider"]]
        if not pinned:
            problems.append(f"{m['name']}: provider {m['provider']!r} no longer serves it")
        elif (pinned[0].get("max_completion_tokens") or math.inf) < manifest["settings"]["max_tokens"]:
            problems.append(f"{m['name']}: provider caps output below max_tokens")
        if pinned and manifest["settings"].get("reasoning_max_tokens") is not None and (
            "reasoning" not in (pinned[0].get("supported_parameters") or params)
        ):
            problems.append(f"{m['name']}: provider does not accept a reasoning budget")
    return problems


def competition_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect a frozen model competition")
    parser.add_argument("--competition", choices=sorted(COMPETITIONS), default=DEFAULT_COMPETITION)
    parser.add_argument("--plan", choices=TRACKS, help="Print every planned game of a track")
    parser.add_argument("--check-catalog", action="store_true",
                        help="Check pins against OpenRouter's public catalog (no key, no cost)")
    args = parser.parse_args(argv)
    try:
        manifest = load_competition(args.competition)
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    if args.plan:
        print(json.dumps(plan(manifest, args.plan), indent=2))
    else:
        print(json.dumps({
            "competition_id": manifest["competition_id"],
            "sha256": COMPETITIONS[args.competition][1],
            "models": [m["model"] for m in manifest["models"]],
            "games": {t: len(plan(manifest, t)) for t in TRACKS},
            "failure_policy": manifest["failure_policy"],
        }, indent=2))
    if args.check_catalog:
        problems = check_catalog(manifest)
        for problem in problems:
            print(f"catalog: {problem}")
        print("catalog: ok" if not problems else "catalog: NOT READY")
        return 1 if problems else 0
    return 0

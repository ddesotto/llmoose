"""Tournament results table for one queue track, recomputed from validated games."""

from __future__ import annotations

import argparse
import csv
import io
import itertools
import json
import random
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from llmoose.benchmark.competition import (
    COMPETITIONS,
    DEFAULT_COMPETITION,
    TRACKS,
    load_competition,
    load_competition_by_sha256,
    plan,
)
from llmoose.benchmark.contract import fingerprint, load_data
from llmoose.benchmark.queue import QUEUE_SCHEMA, QUEUE_SCHEMA_VERSION, pair_manifest
from llmoose.benchmark.runner import (
    _changed_fields,
    _interval,
    _status,
    job_row,
    not_started_row,
)
from llmoose.simulation.artifacts import atomic_bytes, atomic_json, file_digest
from llmoose.simulation.runs import PAUSE_FILE

SCHEMA = "llmoose.leaderboard"
SCHEMA_VERSION = 1
BOOTSTRAP = {
    "type": "percentile_bootstrap", "cluster": "seed", "repetitions": 2000, "seed": 2026,
    "confidence_level": 0.95, "max_skipped_fraction": 0.05,
}
NOT_RUN_KINDS = frozenset({"not_started", "budget_halt"})
USAGE_FIELDS = ("prompt_tokens", "completion_tokens", "reasoning_tokens", "cost")
COUNT_FIELDS = ("requests", "model_decisions", "invalid_outputs", "provider_errors", "retries", "fallbacks")
INDEX_FILE = "intelligence_index_v1.json"
INDEX_SCHEMA = "llmoose.intelligence-index-snapshot"
MIN_CORRELATION_MODELS = 5
_CHECKED_FIELDS = ("complete", "failure_kind", "failing_side", "candidate_won", "assisted_actions")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _read(path: Path) -> Any:
    return json.loads(path.read_text())


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def classify_game(
    raw: dict[str, Any], policy: dict[str, str], pair: Sequence[str], *, running: bool, paused: bool
) -> tuple[str, str | None, str | None, str | None]:
    """Return (state, result, winner, reason) for one re-derived game row."""
    candidate, opponent = pair
    kind = raw["failure_kind"]
    if raw["validation_status"] == "invalid":
        return "excluded", None, None, "invalid_evidence"
    if kind in NOT_RUN_KINDS:
        _require(policy.get(kind) == "exclude", f"Failure policy must exclude {kind}")
        return "not_run", None, None, kind
    if running and raw["validation_status"] in ("partial", "needs_finalization") and not paused:
        return "running", None, None, None
    assisted = raw["assisted_actions"]
    if None in assisted.values():
        return "excluded", None, None, "assistance_unknown"
    if any(assisted.values()):
        return "excluded", None, None, "substituted_action"
    if raw["complete"]:
        return "scored", "natural", candidate if raw["candidate_won"] else opponent, None
    action = policy.get(kind)
    _require(action in ("forfeit", "exclude"), f"Failure policy does not cover {kind!r}")
    if action == "forfeit":
        side = raw["failing_side"]
        if side in ("candidate", "opponent"):
            return "scored", "forfeit", opponent if side == "candidate" else candidate, kind
        return "excluded", None, None, "forfeit_unattributable"
    return "excluded", None, None, kind


def collect(stage: Path) -> dict[str, Any]:
    """Check the queue's identity and re-derive every planned game from its run files."""
    queue_path = stage / "queue.json"
    _require(queue_path.is_file(), f"No queue.json in {stage}")
    queue = _read(queue_path)
    _require(
        queue.get("schema") == QUEUE_SCHEMA and queue.get("schema_version") == QUEUE_SCHEMA_VERSION,
        "Unsupported queue schema",
    )
    manifest = load_competition_by_sha256(queue["competition_sha256"])
    _require(
        queue["competition_id"] == manifest["competition_id"],
        "Queue was run under a different competition manifest",
    )
    track = queue["track"]
    _require(track in TRACKS, f"Unknown track {track!r}")
    names = [m["name"] for m in manifest["models"]]
    _require(queue["participants"] == names, "Queue participants differ from the competition")
    _require(queue["seeds"] == list(manifest["tracks"][track]["seeds"]), "Queue seeds differ from the track")
    jobs = plan(manifest, track)
    _require(queue["planned_games"] == len(jobs), "Queue planned games differ from the plan")
    pairings = list(dict.fromkeys(tuple(job["pairing"]) for job in jobs))
    queue_rows = {row["pairing_id"]: row for row in queue["pairings"]}
    _require(list(queue_rows) == ["~".join(p) for p in pairings], "Queue pairings differ from the plan")
    policy = manifest["failure_policy"]
    _require(policy.get("assisted_actions") == "exclude_precedes_forfeit", "Unsupported assisted-action policy")
    games, warnings = [], []
    for pair in pairings:
        pairing_id = "~".join(pair)
        queue_row = queue_rows[pairing_id]
        pair_dir = stage / queue_row["dir"]
        expected = pair_manifest(manifest, track, list(pair), queue["source_sha256"])
        if (pair_dir / "benchmark.json").exists():
            differences = _changed_fields(_read(pair_dir / "benchmark.json"), expected)
            _require(not differences, f"Pair suite {pairing_id} differs in {', '.join(differences)}")
        summary_path = pair_dir / "summary.json"
        saved = {row["job_id"]: row for row in _read(summary_path)["jobs"]} if summary_path.exists() else {}
        running = queue_row["status"] == "running"
        for job in (j for j in jobs if tuple(j["pairing"]) == pair):
            keys = {"job_id": job["job_id"], "seed": job["seed"], "candidate_team": job["teams"].index(pair[0])}
            path = pair_dir / "jobs" / job["job_id"].replace(":", "_")
            if path.is_dir():
                raw = job_row(
                    pair_dir, path, sides=expected["sides"],
                    validation_status=_status(path), error=None, **keys,
                )
            else:
                stop = (
                    (saved.get(job["job_id"]) or {}).get("stop_reason")
                    or ("pending" if running else None)
                    or (queue.get("halted") or {}).get("stop_reason")
                    or "not_reached"
                )
                raw = not_started_row(pair_dir, path, stop_reason=stop, **keys)
            previous = saved.get(job["job_id"])
            if previous is not None:
                stale = [f for f in _CHECKED_FIELDS if previous.get(f) != raw.get(f)]
                if stale:
                    warnings.append(f"{job['job_id']}: summary.json differs in {', '.join(stale)}; used run files")
            elif path.is_dir():
                warnings.append(f"{job['job_id']}: missing from summary.json; used run files")
            state, result, winner, reason = classify_game(
                raw, policy, pair, running=running, paused=(path / PAUSE_FILE).exists()
            )
            report = path / "report.json"
            games.append({
                "job_id": job["job_id"], "pairing_id": pairing_id, "seed": job["seed"],
                "candidate": pair[0], "opponent": pair[1], "candidate_team": keys["candidate_team"],
                "state": state, "result": result, "winner": winner, "reason": reason,
                "failure_kind": raw["failure_kind"], "failing_side": raw["failing_side"],
                "stop_reason": raw["stop_reason"],
                "candidate_stone_margin": raw["candidate_stone_margin"] if result == "natural" else None,
                "assisted_actions": raw["assisted_actions"],
                "validation_status": raw["validation_status"], "run_id": raw["run_id"],
                "run_dir": f"{queue_row['dir']}/{raw['run_dir']}" if raw["run_dir"] else None,
                "report_sha256": file_digest(report) if report.is_file() else None,
                "llm": {pair[0]: raw.get("candidate_llm_metrics"), pair[1]: raw.get("opponent_llm_metrics")},
                "resolved_models": {
                    pair[0]: raw.get("candidate_resolved_models", []),
                    pair[1]: raw.get("opponent_resolved_models", []),
                },
            })
    return {
        "queue": queue, "queue_sha256": file_digest(queue_path), "manifest": manifest,
        "track": track, "names": names, "pairings": pairings, "games": games, "warnings": warnings,
        "ledger": stage / "ledger.jsonl",
    }


def pairing_stats(games: list[dict[str, Any]], a: str, b: str, seeds: Sequence[int]) -> dict[str, Any]:
    """Head-to-head from a's side: mirrored-pair score, bounds, natural rate, and coverage."""
    values, worst, best = {}, [], []
    for seed in seeds:
        pair = [g for g in games if g["seed"] == seed]
        if len(pair) != 2:
            continue
        if all(g["state"] == "scored" for g in pair):
            values[seed] = sum(g["winner"] == a for g in pair) / 2
        if all(g["state"] in ("scored", "excluded") for g in pair):
            worst.append(sum(g["state"] == "scored" and g["winner"] == a for g in pair) / 2)
            best.append(sum(g["state"] == "excluded" or g["winner"] == a for g in pair) / 2)
    natural = [g for g in games if g["result"] == "natural"]
    margins = [g["candidate_stone_margin"] * (1 if g["candidate"] == a else -1) for g in natural]
    win_rate = _mean(list(values.values()))
    bounds = [_mean(worst), _mean(best)] if worst else None
    return {
        "pairing_id": f"{a}~{b}", "participants": [a, b],
        "planned_pairs": len(seeds), "complete_pairs": len(values),
        "pair_values": {str(seed): value for seed, value in values.items()},
        "win_rate": win_rate, "win_rate_95ci": _interval(list(values.values())),
        "bounds": bounds, "bounds_pairs": len(worst),
        "primary_outside_bounds": (
            win_rate is not None and bounds is not None
            and not bounds[0] - 1e-9 <= win_rate <= bounds[1] + 1e-9
        ),
        "natural_win_rate": _mean([g["winner"] == a for g in natural]), "natural_games": len(natural),
        "mean_stone_margin": _mean(margins),
        "games": dict(Counter(g["state"] for g in games)),
        "exclusions": dict(Counter(g["reason"] for g in games if g["state"] == "excluded")),
        "not_run": dict(Counter(g["reason"] for g in games if g["state"] == "not_run")),
    }


def _flip(interval: list[float] | None) -> list[float] | None:
    return None if interval is None else [1 - interval[1], 1 - interval[0]]


def cell(stats: dict[str, Any], me: str) -> dict[str, Any]:
    """One matrix cell from me's side of a pairing."""
    a, b = stats["participants"]
    mine = me == a

    def rate(value):
        return value if mine or value is None else 1 - value
    return {
        "opponent": b if mine else a,
        "win_rate": rate(stats["win_rate"]),
        "win_rate_95ci": stats["win_rate_95ci"] if mine else _flip(stats["win_rate_95ci"]),
        "bounds": stats["bounds"] if mine else _flip(stats["bounds"]),
        "primary_outside_bounds": stats["primary_outside_bounds"],
        "complete_pairs": stats["complete_pairs"], "planned_pairs": stats["planned_pairs"],
        "natural_win_rate": rate(stats["natural_win_rate"]), "natural_games": stats["natural_games"],
        "mean_stone_margin": (
            stats["mean_stone_margin"] if mine or stats["mean_stone_margin"] is None
            else -stats["mean_stone_margin"]
        ),
    }


def telemetry(metrics: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum per-game LLM metrics; usage nobody reported stays unknown, never zero."""
    totals: dict[str, Any] = {name: sum(m.get(name, 0) for m in metrics) for name in COUNT_FIELDS}
    seconds = sum(m.get("request_seconds", 0.0) for m in metrics)
    requests = totals["requests"]
    totals["mean_request_seconds"] = seconds / requests if requests else None
    usage = {}
    for name in USAGE_FIELDS:
        rows = [m["usage"][name] for m in metrics if "usage" in m]
        reporting = sum(row["requests_reporting"] for row in rows)
        total = sum(row["reported_total"] or 0 for row in rows) if reporting else None
        usage[name] = {
            "reported_total": total, "requests_reporting": reporting,
            "coverage": reporting / requests if requests else None,
            "mean_per_reporting_request": total / reporting if reporting else None,
        }
    totals["usage"] = usage
    totals["games_with_report"] = len(metrics)
    return totals


def _percentile(draws: list[float], skipped: int) -> tuple[list[float] | None, str | None]:
    if not draws:
        return None, "no complete pairs"
    if skipped / BOOTSTRAP["repetitions"] > BOOTSTRAP["max_skipped_fraction"]:
        return None, "too sparse"
    ordered, n = sorted(draws), len(draws)
    return [ordered[int(0.025 * (n - 1))], ordered[int(0.975 * (n - 1))]], None


def tournament_bootstrap(
    pair_values: dict[tuple[str, str], dict[int, float]], names: Sequence[str],
    seeds: Sequence[int], compared: Sequence[str],
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str], dict[str, Any]]]:
    """Resample whole seeds across every pairing; CIs for each overall score and each ranked difference."""
    rng = random.Random(BOOTSTRAP["seed"])
    draws = {m: [] for m in names}
    skipped = dict.fromkeys(names, 0)
    pairs = list(itertools.combinations(compared, 2))
    diffs: dict[tuple[str, str], list[float]] = {p: [] for p in pairs}
    diff_skipped = dict.fromkeys(pairs, 0)
    for _ in range(BOOTSTRAP["repetitions"]):
        sample = [rng.choice(seeds) for _ in seeds]
        rates: dict[tuple[str, str], float | None] = {}
        for (a, b), values in pair_values.items():
            picked = [values[s] for s in sample if s in values]
            rate = sum(picked) / len(picked) if picked else None
            rates[a, b], rates[b, a] = rate, None if rate is None else 1 - rate
        overall = {}
        for m in names:
            row = [rates[m, o] for o in names if o != m]
            overall[m] = None if None in row else sum(row) / len(row)
            if overall[m] is None:
                skipped[m] += 1
            else:
                draws[m].append(overall[m])
        for x, y in pairs:
            if overall[x] is None or overall[y] is None:
                diff_skipped[x, y] += 1
            else:
                diffs[x, y].append(overall[x] - overall[y])
    models = {}
    for m in names:
        interval, note = _percentile(draws[m], skipped[m])
        models[m] = {"ci": interval, "note": note, "skipped": skipped[m]}
    differences = {}
    for p in pairs:
        interval, note = _percentile(diffs[p], diff_skipped[p])
        differences[p] = {"ci": interval, "note": note, "skipped": diff_skipped[p]}
    return models, differences


def rank_ranges(
    ordered: Sequence[str], differences: dict[tuple[str, str], dict[str, Any]]
) -> dict[str, list[int]]:
    """Rank range per model: only differences whose 95% CI excludes zero separate two models."""
    def better(x: str, y: str) -> bool:
        if (x, y) in differences:
            ci = differences[x, y]["ci"]
            return ci is not None and ci[0] > 0
        ci = differences[y, x]["ci"]
        return ci is not None and ci[1] < 0
    n = len(ordered)
    return {
        m: [
            1 + sum(better(o, m) for o in ordered if o != m),
            n - sum(better(m, o) for o in ordered if o != m),
        ]
        for m in ordered
    }


def _ledger(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    lines = path.read_bytes().splitlines()
    rows = []
    for index, line in enumerate(lines):
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            if index != len(lines) - 1:
                raise ValueError("Corrupt line inside ledger.jsonl") from None
    def costed(row):
        return isinstance(row.get("cost"), (int, float)) and not isinstance(row.get("cost"), bool)

    def summarize(selected):
        priced = [row["cost"] for row in selected if costed(row)]
        return {
            "requests": len(selected),
            "requests_without_cost": len(selected) - len(priced),
            "reported_cost": sum(priced) if priced else None,
        }
    participants = sorted({row.get("participant_id") or "unknown" for row in rows})
    return {
        **summarize(rows),
        "by_participant": {
            p: summarize([row for row in rows if (row.get("participant_id") or "unknown") == p])
            for p in participants
        },
    }


def order_ranks(values: dict[str, float]) -> dict[str, int]:
    """Competition ranking: one plus the number of strictly larger values."""
    return {k: 1 + sum(other > v for other in values.values()) for k, v in values.items()}


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Spearman correlation with average ranks for ties; None when undefined."""
    def ranks(values):
        ordered = sorted(range(len(values)), key=lambda i: values[i])
        result = [0.0] * len(values)
        i = 0
        while i < len(ordered):
            j = i
            while j + 1 < len(ordered) and values[ordered[j + 1]] == values[ordered[i]]:
                j += 1
            for k in range(i, j + 1):
                result[ordered[k]] = (i + j) / 2 + 1
            i = j + 1
        return result
    rx, ry = ranks(list(xs)), ranks(list(ys))
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    sx = sum((a - mx) ** 2 for a in rx) ** 0.5
    sy = sum((b - my) ** 2 for b in ry) ** 0.5
    if not sx or not sy:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sx * sy)


def benchmark_comparison(
    models: dict[str, dict[str, Any]], manifest: dict[str, Any], snapshot: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Descriptive comparison with a frozen general-benchmark snapshot; never part of the Mus score."""
    snapshot = snapshot if snapshot is not None else load_data(INDEX_FILE)
    _require(snapshot.get("schema") == INDEX_SCHEMA and snapshot.get("schema_version") == 1,
             "Unsupported intelligence-index snapshot")
    _require(snapshot["competition_id"] == manifest["competition_id"],
             "Intelligence-index snapshot belongs to a different competition")
    reasoning = {m["name"]: m["reasoning"] for m in manifest["models"]}
    rows = []
    for name in models:
        entry = snapshot["models"].get(name)
        listed = bool(entry and entry["listed"])
        flags = []
        if entry is None:
            flags.append("not in snapshot")
        elif not listed:
            flags.append("not listed by source")
        elif entry["competition_reasoning"] != reasoning[name]:
            flags.append("reasoning setting changed since the snapshot; effort may not match")
        t = models[name]["telemetry"]
        cost = t["usage"]["cost"]
        rows.append({
            "model": name,
            "index_value": entry["value"] if listed else None,
            "index_effort": entry["effort"] if listed else None,
            "index_headline": entry["headline_value"] if listed else None,
            "index_headline_effort": entry["headline_effort"] if listed else None,
            "mus_score": models[name]["overall"],
            "mus_status": models[name]["status"],
            "mus_rank": models[name]["rank"],
            "cost_per_game": (
                cost["reported_total"] / t["games_with_report"]
                if cost["reported_total"] is not None and t["games_with_report"] else None
            ),
            "cost_coverage": cost["coverage"],
            "flags": flags,
        })
    index_order = order_ranks({r["model"]: r["index_value"] for r in rows if r["index_value"] is not None})
    mus_order = order_ranks({r["model"]: r["mus_score"] for r in rows if r["mus_score"] is not None})
    for r in rows:
        r["index_order"], r["mus_order"] = index_order.get(r["model"]), mus_order.get(r["model"])
    both = [r for r in rows if r["index_value"] is not None and r["mus_score"] is not None]
    enough = len(both) >= MIN_CORRELATION_MODELS
    return {
        "source": snapshot["source"], "index_version": snapshot["index_version"],
        "retrieved_on": snapshot["retrieved_on"], "snapshot_sha256": fingerprint(snapshot),
        "rows": rows,
        "spearman": spearman([r["mus_score"] for r in both], [r["index_value"] for r in both]) if enough else None,
        "spearman_n": len(both),
        "spearman_note": None if enough else f"not computed: fewer than {MIN_CORRELATION_MODELS} models with both values",
    }


def build(stage: Path, *, min_pairs: int = 1, min_coverage: float = 0.8) -> dict[str, Any]:
    """The canonical leaderboard document for one track."""
    data = collect(stage)
    queue, manifest, track, names = data["queue"], data["manifest"], data["track"], data["names"]
    seeds, games = queue["seeds"], data["games"]
    scored_track = bool(manifest["tracks"][track]["scored"])
    stats = {
        pair: pairing_stats([g for g in games if g["pairing_id"] == "~".join(pair)], *pair, seeds)
        for pair in data["pairings"]
    }
    lookup = {**{pair: s for pair, s in stats.items()}, **{pair[::-1]: s for pair, s in stats.items()}}
    models = {}
    for m in names:
        cells = [cell(lookup[m, o], m) for o in names if o != m]
        missing = [c["opponent"] for c in cells if c["win_rate"] is None]
        thin = [
            f"{c['opponent']} {c['complete_pairs']}/{c['planned_pairs']} pairs"
            for c in cells
            if c["win_rate"] is not None
            and (c["complete_pairs"] < min_pairs or c["complete_pairs"] / c["planned_pairs"] < min_coverage)
        ]
        played = [g for g in games if m in (g["candidate"], g["opponent"])]
        scored = [g for g in played if g["state"] == "scored"]
        lost = Counter(g["reason"] for g in scored if g["result"] == "forfeit" and g["winner"] != m)
        reasons = (
            ([] if scored_track else ["track is not scored"])
            + ([f"no complete pair vs {', '.join(missing)}"] if missing else [])
            + ([f"coverage below threshold vs {', '.join(thin)}"] if thin else [])
        )
        complete_cells = not missing
        models[m] = {
            "model": m,
            "status": "provisional" if reasons else "ranked",
            "provisional_reasons": reasons,
            "overall": _mean([c["win_rate"] for c in cells]) if complete_cells else None,
            "bounds": (
                [_mean([c["bounds"][0] for c in cells]), _mean([c["bounds"][1] for c in cells])]
                if all(c["bounds"] for c in cells) else None
            ),
            "natural_win_rate": (
                _mean([c["natural_win_rate"] for c in cells])
                if all(c["natural_win_rate"] is not None for c in cells) else None
            ),
            "forfeits_lost": dict(lost),
            "forfeit_rate": sum(lost.values()) / len(scored) if scored else None,
            "games": {
                "planned": len(played), **{s: sum(g["state"] == s for g in played)
                                           for s in ("scored", "excluded", "not_run", "running")},
            },
            "exclusions": dict(Counter(g["reason"] for g in played if g["state"] == "excluded")),
            "not_run": dict(Counter(g["reason"] for g in played if g["state"] == "not_run")),
            "telemetry": telemetry([g["llm"][m] for g in played if g["llm"].get(m)]),
            "returned_models": sorted({x for g in played for x in g["resolved_models"].get(m, [])}),
            "cells": cells,
        }
    pair_values = {pair: {int(k): v for k, v in s["pair_values"].items()} for pair, s in stats.items()}
    ranked = sorted(
        (m for m in names if models[m]["status"] == "ranked"),
        key=lambda m: (-models[m]["overall"], m),
    )
    model_cis, differences = tournament_bootstrap(pair_values, names, seeds, ranked)
    ranges = rank_ranges(ranked, differences)
    for m in names:
        models[m]["overall_95ci"] = model_cis[m]["ci"] if models[m]["overall"] is not None else None
        models[m]["overall_ci_note"] = model_cis[m]["note"]
        models[m]["bootstrap_skipped"] = model_cis[m]["skipped"]
        models[m]["rank"] = ranges.get(m)
    provisional = sorted(
        (m for m in names if m not in ranked),
        key=lambda m: (models[m]["overall"] is None, -(models[m]["overall"] or 0), m),
    )
    halted = queue.get("halted")
    banners = []
    if not scored_track:
        banners.append(f"{track.upper()} — not a leaderboard; plumbing check only")
    else:
        banners.append("PROVISIONAL / PILOT — small samples; not a definitive model ranking")
    if any(row["status"] == "running" for row in queue["pairings"]):
        banners.append(f"SNAPSHOT — the queue reports a pairing running (queue updated {queue['updated_at']})")
    if halted:
        banners.append(f"HALTED — {halted['failure_kind']} ({halted['stop_reason']}) at {halted['job_id']}")
    report_spend = telemetry([g["llm"][p] for g in games for p in (g["candidate"], g["opponent"]) if g["llm"].get(p)])
    return {
        "schema": SCHEMA,
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "competition": {
            "id": manifest["competition_id"], "sha256": queue["competition_sha256"], "track": track,
            "scored": scored_track, "failure_policy": manifest["failure_policy"],
        },
        "queue": {
            "sha256": data["queue_sha256"], "updated_at": queue["updated_at"],
            "source_sha256": queue["source_sha256"], "revision": queue.get("revision"),
            "halted": halted,
            "pairings": [{k: row[k] for k in ("pairing_id", "status", "reason")} for row in queue["pairings"]],
        },
        "settings": {"min_pairs": min_pairs, "min_coverage": min_coverage, "bootstrap": BOOTSTRAP},
        "banners": banners,
        "warnings": data["warnings"],
        "order": ranked + provisional,
        "models": models,
        "pairings": list(stats.values()),
        "differences": [
            {"model": x, "other": y, "difference": models[x]["overall"] - models[y]["overall"], **d}
            for (x, y), d in differences.items()
        ],
        "spend": {
            "reports": {
                "requests": report_spend["requests"],
                "reported_cost": report_spend["usage"]["cost"]["reported_total"],
                "requests_reporting_cost": report_spend["usage"]["cost"]["requests_reporting"],
            },
            "ledger": _ledger(data["ledger"]),
        },
        "games": [{k: v for k, v in g.items() if k not in ("llm", "resolved_models")} for g in games],
        "benchmark_comparison": (
            benchmark_comparison(models, manifest)
            if load_data(INDEX_FILE)["competition_id"] == manifest["competition_id"] else None
        ),
    }


def _fmt(value: float | None, digits: int = 2) -> str:
    return "unknown" if value is None else f"{value:.{digits}f}"


def _usd(value: float | None) -> str:
    return "unknown" if value is None else f"${value:.4f}"


def _interval_text(interval: list[float] | None, note: str | None = None) -> str:
    if interval is None:
        return note or "—"
    return f"[{interval[0]:.2f}, {interval[1]:.2f}]"


def _rank_text(rank: list[int] | None) -> str:
    if rank is None:
        return "—"
    return str(rank[0]) if rank[0] == rank[1] else f"{rank[0]}–{rank[1]}"


def _counts(counter: dict[str, int]) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(counter.items())) or "none"


def render_markdown(board: dict[str, Any]) -> str:
    """Readable public table: identities, scores, coverage, and exclusions; no hands or conversations."""
    comp, queue, models = board["competition"], board["queue"], board["models"]
    order = board["order"]
    out = [f"# MooseBench results — {comp['id']} / {comp['track']}", ""]
    out += [f"> **{banner}**" for banner in board["banners"]] + [""]
    out.append(
        f"Generated {board['generated_at']} from queue `{queue['sha256'][:12]}` (updated {queue['updated_at']}), "
        f"source `{queue['source_sha256'][:12]}`, competition `{comp['sha256'][:12]}`."
    )
    out += ["", "## Leaderboard", ""]
    out.append("| Rank | Model | Score | 95% CI | If excluded had finished | Natural-only | Forfeits lost | "
               "Games scored / planned | Excluded | Not run | Returned model |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for m in order:
        row = models[m]
        g = row["games"]
        bounds = _interval_text(row["bounds"])
        out.append(
            f"| {_rank_text(row['rank']) if row['status'] == 'ranked' else 'provisional'} | {m} | "
            f"{_fmt(row['overall'])} | {_interval_text(row['overall_95ci'], row['overall_ci_note'])} | {bounds} | "
            f"{_fmt(row['natural_win_rate'])} | {_counts(row['forfeits_lost'])} | {g['scored']} / {g['planned']} | "
            f"{_counts(row['exclusions'])} | {_counts(row['not_run'])} | {', '.join(row['returned_models']) or 'none'} |"
        )
    reasons = [(m, models[m]["provisional_reasons"]) for m in order if models[m]["provisional_reasons"]]
    if reasons:
        out += ["", "Provisional: " + "; ".join(f"{m}: {', '.join(r)}" for m, r in reasons) + "."]
    out += ["", "## Head-to-head", "", "Row model's win rate against the column model, over complete mirrored pairs.", ""]
    out.append("| | " + " | ".join(order) + " |")
    out.append("|---" * (len(order) + 1) + "|")
    for m in order:
        by_opponent = {c["opponent"]: c for c in models[m]["cells"]}
        entries = []
        for o in order:
            if o == m:
                entries.append("—")
                continue
            c = by_opponent[o]
            mark = " †" if c["primary_outside_bounds"] else ""
            entries.append(
                f"{_fmt(c['win_rate'])}{mark} {_interval_text(c['win_rate_95ci'])} "
                f"({c['complete_pairs']}/{c['planned_pairs']} pairs)"
            )
        out.append(f"| **{m}** | " + " | ".join(entries) + " |")
    if board["differences"]:
        out += ["", "## Score differences between ranked models", ""]
        out += ["| Model | Other | Difference | 95% CI |", "|---|---|---|---|"]
        for d in board["differences"]:
            out.append(f"| {d['model']} | {d['other']} | {d['difference']:+.2f} | {_interval_text(d['ci'], d['note'])} |")
    comparison = board["benchmark_comparison"]
    if comparison:
        out += ["", "## Comparison with general benchmarks (descriptive)", ""]
        out.append(
            f"{comparison['source']} {comparison['index_version']}, retrieved {comparison['retrieved_on']} "
            f"(snapshot `{comparison['snapshot_sha256'][:12]}`). Index values are a frozen baseline at each model's "
            "default reasoning effort; a model whose competition setting differs is flagged. This is context only; "
            "it is not part of the Mus score or ranks."
        )
        out += ["", "| Model | Mus score | Mus order | Index | Index effort | Index order | Cost per game USD | Notes |",
                "|---|---|---|---|---|---|---|---|"]
        by_model = {r["model"]: r for r in comparison["rows"]}
        for m in order:
            r = by_model[m]
            headline = (
                f"; headline {r['index_headline']} at {r['index_headline_effort']}"
                if r["index_headline"] is not None and r["index_headline"] != r["index_value"] else ""
            )
            cost = _usd(r["cost_per_game"])
            if r["cost_per_game"] is not None and r["cost_coverage"] is not None and r["cost_coverage"] < 1:
                cost += f" ({r['cost_coverage']:.0%} of requests reported cost)"
            out.append(
                f"| {m} | {_fmt(r['mus_score'])} | {r['mus_order'] or '—'} | "
                f"{'unknown' if r['index_value'] is None else r['index_value']} | {(r['index_effort'] or '—') + headline} | "
                f"{r['index_order'] or '—'} | {cost} | {'; '.join(r['flags']) or ''} |"
            )
        out += ["", "Mus order is by point estimate and ignores uncertainty; see the ranks above. Spearman correlation: "
                + (f"{comparison['spearman']:+.2f} over {comparison['spearman_n']} models."
                   if comparison["spearman"] is not None else f"{comparison['spearman_note']}.")]
    out += ["", "## Spend and telemetry (every game played, scored or not)", ""]
    out += ["| Model | Requests | Prompt tokens | Completion tokens | Reasoning tokens | Cost USD | "
            "Cost reported by | Mean request s |", "|---|---|---|---|---|---|---|---|"]
    for m in order:
        t = models[m]["telemetry"]
        u = t["usage"]
        coverage = u["cost"]["coverage"]
        out.append(
            f"| {m} | {t['requests']} | {_fmt(u['prompt_tokens']['reported_total'], 0)} | "
            f"{_fmt(u['completion_tokens']['reported_total'], 0)} | {_fmt(u['reasoning_tokens']['reported_total'], 0)} | "
            f"{_fmt(u['cost']['reported_total'], 4)} | {'unknown' if coverage is None else f'{coverage:.0%}'} of requests | "
            f"{_fmt(t['mean_request_seconds'], 1)} |"
        )
    ledger = board["spend"]["ledger"]
    if ledger is not None:
        reports = board["spend"]["reports"]
        out += ["", f"Spending-guard ledger: {ledger['requests']} requests, cost {_usd(ledger['reported_cost'])} "
                f"({ledger['requests_without_cost']} without cost); game reports: {reports['requests']} requests, "
                f"cost {_usd(reports['reported_cost'])}. Requests with an unknown outcome never reach the ledger."]
    out += [
        "", "## How to read this", "",
        "- **Score** is the equal-weight mean of a model's win rates against each opponent. Each win rate uses "
        "only complete mirrored pairs (both seat assignments of a seed scored).",
        "- Invalid or truncated output forfeits the game to the other partnership. A game with any substituted "
        "move is excluded, even if it later ended in a forfeit. Provider errors, wrong returned models, step "
        "limits, interruptions, and unknown outcomes are excluded.",
        "- **If excluded had finished** re-scores every seed where both games started, counting each excluded "
        "game as a loss (low) or a win (high). † marks a score outside that range: the half-finished pairs "
        "disagree with the finished ones. Games never run (budget, not started) are not in this range.",
        "- **Natural-only** is the win rate over games that ended by play, without forfeits. It is a diagnostic.",
        "- Intervals are 95% percentile bootstraps resampling whole seeds across all pairings "
        f"({BOOTSTRAP['repetitions']} draws, seed {BOOTSTRAP['seed']}). Ranks share a range unless the score "
        "difference's interval excludes zero. No multiple-comparison correction is applied.",
        "- A model is ranked only with at least "
        f"{board['settings']['min_pairs']} complete pair(s) and {board['settings']['min_coverage']:.0%} pair "
        "coverage against every opponent. Missing usage is reported as unknown, not zero.",
    ]
    if board["warnings"]:
        out += ["", "## Warnings", ""] + [f"- {w}" for w in board["warnings"]]
    return "\n".join(out) + "\n"


def _csv(header: list[str], rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows([["" if v is None else v for v in row] for row in rows])
    return buffer.getvalue().encode()


def write_outputs(board: dict[str, Any], output: Path) -> None:
    """Write the canonical JSON and the CSV and Markdown views rendered from it."""
    output.mkdir(parents=True, exist_ok=True)
    atomic_json(output / "leaderboard.json", board)
    models = board["models"]
    empty = dict.fromkeys(("index_value", "index_effort", "index_order", "mus_order", "cost_per_game"))
    rows = (board["benchmark_comparison"] or {"rows": []})["rows"]
    index = {m: empty for m in board["order"]} | {r["model"]: r for r in rows}
    model_rows = []
    for m in board["order"]:
        r, t = models[m], models[m]["telemetry"]
        ci, bounds = r["overall_95ci"] or [None, None], r["bounds"] or [None, None]
        model_rows.append([
            _rank_text(r["rank"]) if r["status"] == "ranked" else "", m, r["status"], r["overall"], *ci, *bounds,
            r["natural_win_rate"], r["forfeit_rate"], r["forfeits_lost"].get("invalid_output", 0),
            r["forfeits_lost"].get("truncated", 0), *(r["games"][k] for k in ("planned", "scored", "excluded", "not_run", "running")),
            t["requests"], *(t["usage"][f]["reported_total"] for f in USAGE_FIELDS), t["usage"]["cost"]["coverage"],
            t["mean_request_seconds"], " ".join(r["returned_models"]), "; ".join(r["provisional_reasons"]),
            index[m]["index_value"], index[m]["index_effort"], index[m]["index_order"], index[m]["mus_order"],
            index[m]["cost_per_game"],
        ])
    atomic_bytes(output / "models.csv", _csv([
        "rank", "model", "status", "score", "ci_low", "ci_high", "bounds_low", "bounds_high",
        "natural_win_rate", "forfeit_rate", "invalid_forfeits", "truncated_forfeits", "planned_games",
        "scored_games", "excluded_games", "not_run_games", "running_games", "requests", "prompt_tokens",
        "completion_tokens", "reasoning_tokens", "cost_usd", "cost_coverage", "mean_request_seconds",
        "returned_models", "provisional_reasons", "index_value", "index_effort", "index_order",
        "mus_order", "cost_per_game_usd",
    ], model_rows))
    matrix_rows = [
        [m, c["opponent"], c["win_rate"], *(c["win_rate_95ci"] or [None, None]), c["complete_pairs"],
         c["planned_pairs"], *(c["bounds"] or [None, None]), c["primary_outside_bounds"],
         c["natural_win_rate"], c["natural_games"], c["mean_stone_margin"]]
        for m in board["order"] for c in models[m]["cells"]
    ]
    atomic_bytes(output / "matrix.csv", _csv([
        "model", "opponent", "win_rate", "ci_low", "ci_high", "complete_pairs", "planned_pairs",
        "bounds_low", "bounds_high", "outside_bounds", "natural_win_rate", "natural_games", "mean_stone_margin",
    ], matrix_rows))
    game_fields = [
        "job_id", "pairing_id", "seed", "candidate", "opponent", "candidate_team", "state", "result",
        "winner", "reason", "failure_kind", "failing_side", "stop_reason", "validation_status",
        "run_id", "run_dir", "report_sha256",
    ]
    atomic_bytes(output / "games.csv", _csv(game_fields, [[g[f] for f in game_fields] for g in board["games"]]))
    atomic_bytes(output / "leaderboard.md", render_markdown(board).encode())


def leaderboard_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the results table for one competition track")
    parser.add_argument("--competition", choices=sorted(COMPETITIONS), default=DEFAULT_COMPETITION)
    parser.add_argument("--track", required=True, choices=TRACKS)
    parser.add_argument("--root", type=Path, default=Path("runs/competitions"))
    parser.add_argument("--output", type=Path, help="Default: <root>/<competition>/<track>/leaderboard")
    parser.add_argument("--min-pairs", type=int, default=1, help="Complete pairs needed against every opponent")
    parser.add_argument("--min-coverage", type=float, default=0.8, help="Complete-pair fraction needed per pairing")
    args = parser.parse_args(argv)
    if args.min_pairs < 1 or not 0 < args.min_coverage <= 1:
        parser.error("--min-pairs must be >= 1 and --min-coverage in (0, 1]")
    try:
        stage = args.root / load_competition(args.competition)["competition_id"] / args.track
        board = build(stage, min_pairs=args.min_pairs, min_coverage=args.min_coverage)
        output = args.output or stage / "leaderboard"
        write_outputs(board, output)
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps({
        "output": str(output),
        "banners": board["banners"],
        "models": {
            m: f"{board['models'][m]['status']} score={_fmt(board['models'][m]['overall'])}"
            for m in board["order"]
        },
        "warnings": len(board["warnings"]),
    }, indent=2))
    return 0

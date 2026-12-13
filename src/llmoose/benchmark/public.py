"""Export the public view of a finished queue track for the static site.

Reads a private track directory (queue.json, leaderboard/leaderboard.json and the
validated game runs) and writes an allow-listed public copy: the results table,
protocol, a game index with tags, per-model scouting summaries, and per-game spectator
replays with each model's reasoning text and legal-move menu. Prompts, provider
request IDs, raw records and local paths are never copied.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
from collections import Counter
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

from llmoose.benchmark.competition import load_competition_by_sha256
from llmoose.game.actions import Action, ActionCodec, ActionKind
from llmoose.game.engine import apply_action, legal_actions
from llmoose.game.state import new_game
from llmoose.simulation.frames import frame, transition_frames
from llmoose.simulation.traces import MatchTrace, load_trace, replay_trace
from llmoose.simulation.validation import validate_run

SCHEMA = "llmoose.public-results"
GAME_SCHEMA = "llmoose.public-game"
MODEL_SCHEMA = "llmoose.public-model"
VERSION = 2

LANCES = ("grande", "chica", "pares", "juego", "punto")
KINDS = tuple(k.value for k in ActionKind)
BETTING = ("pass", "bet", "call", "fold", "raise", "ordago")
TAGS = {
    "close": "Natural finish with a final margin of at most a tenth of the target (4 points at 40).",
    "ordago": "Natural finish whose deciding points came from a called órdago.",
    "upset": "Natural finish where the winner's rank range lies entirely below the loser's (e.g. rank 3 beats rank 1–2).",
    "blowout": "Natural finish where the loser ended with at most a quarter of the target (10 points at 40).",
    "longest": "Most actions of any scored game in the track; ties share the tag.",
}
HIGHLIGHT_ORDER = ("close", "ordago", "upset", "blowout", "longest")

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


def _final(decisions: Sequence[Mapping[str, Any]]) -> dict[int, Mapping[str, Any]]:
    """The final chosen or forced attempt of each decision, keyed by action index."""
    return {d["action_index"]: d for d in decisions if d.get("status") in ("chosen", "forced")}


def _notes(decisions: Sequence[Mapping[str, Any]], names: Sequence[str]) -> dict[int, dict]:
    """The final attempt of each decision as a frame note, keyed by action index."""
    notes: dict[int, dict] = {}
    for index, d in _final(decisions).items():
        note: dict[str, Any] = dict(model=names[d["seat"] % 2], status=d["status"])
        if d["status"] == "chosen":
            note["latency"] = round(d["latency_seconds"], 1)
            if isinstance(d.get("reasoning"), str) and d["reasoning"].strip():
                note["text"] = d["reasoning"].strip()
        notes[index] = note
    return notes


def legal_menu(actions: Sequence[Action]) -> list[dict]:
    """Compact legal moves: stakes as min/max ranges, discards as an option count."""
    menu: list[dict] = []
    for a in actions:
        last = menu[-1] if menu else {}
        if a.kind is ActionKind.DISCARD:
            if last.get("kind") == "discard":
                last["options"] += 1
            else:
                menu.append(dict(kind="discard", options=1))
        elif a.amount:
            if last.get("kind") == a.kind.value and last["max"] == a.amount - 1:
                last["max"] = a.amount
            else:
                menu.append(dict(kind=a.kind.value, min=a.amount, max=a.amount))
        else:
            menu.append(dict(kind=a.kind.value))
    return menu


def move(action: Action) -> dict:
    """The chosen action as kind, absolute stake and 0-based discarded card positions."""
    record: dict[str, Any] = dict(kind=action.kind.value)
    if action.amount:
        record["amount"] = action.amount
    if action.card_indices:
        record["cards"] = list(action.card_indices)
    return record


def game_frames(
    trace: MatchTrace, notes: Mapping[int, dict] = {}, recorded_legal: Mapping[int, Sequence[int]] = {}
) -> list[dict]:
    """Spectator frames for a recorded match, replayed through the engine."""
    replay_trace(trace)
    codec = ActionCodec(trace.ruleset.target_score)
    state = new_game(trace.seed, trace.ruleset, trace.dealer)
    frames = [frame(state)]
    for index, action in enumerate(trace.actions):
        legal = legal_actions(state, state.current_seat)
        if index in recorded_legal and sorted(map(codec.encode, legal)) != sorted(recorded_legal[index]):
            raise ValueError(f"Action {index}: engine legal moves differ from the recorded menu")
        after = apply_action(state, action)
        new = transition_frames(state, action, after, note=notes.get(index))
        new[0].update(legal=legal_menu(legal), choice=move(action))
        frames.extend(new)
        state = after
    return frames


def hand_summaries(frames: Sequence[Mapping[str, Any]], award: str = "score_awarded") -> list[dict]:
    """Per-hand box score: frame span, dealer, mano, points awarded and running score."""
    hands: dict[int, dict] = {}
    for i, f in enumerate(frames):
        h = hands.get(f["hand"])
        if h is None:
            h = hands[f["hand"]] = dict(
                hand=f["hand"], dealer=f["dealer"], mano=f["mano"], first_frame=i, last_frame=i,
                start_scores=list(f["scores"]), scores=list(f["scores"]), points=[0, 0], awards=[],
            )
        h["last_frame"], h["scores"] = i, list(f["scores"])
        for e in f["events"]:
            if e["kind"] == award:
                d = e["detail"]
                team, points = int(d["team"]), int(d["points"])
                h["points"][team] += points
                h["awards"].append(dict(lance=d["lance"], team=team, points=points, reason=d["reason"]))
    return list(hands.values())


def game_tags(
    game: Mapping[str, Any], hands: Sequence[Mapping[str, Any]], target: int,
    ranks: Mapping[str, Optional[Sequence[int]]], longest: int,
) -> list[str]:
    """Tags of one scored game; see TAGS for the rules."""
    if game["result"] != "natural" or game["winner"] is None:
        return []
    w = game["winner"]
    loser_score = game["scores"][1 - w]
    awards = [a for h in hands for a in h["awards"]]
    rw, rl = ranks.get(game["names"][w]), ranks.get(game["names"][1 - w])
    rules = dict(
        close=game["margin"] <= target / 10,
        ordago=bool(awards) and awards[-1]["reason"] == "ordago" and awards[-1]["team"] == w,
        upset=bool(rw and rl) and rw[0] > rl[1],
        blowout=loser_score <= target / 4,
        longest=game["actions"] == longest,
    )
    return [t for t in TAGS if rules[t]]


def highlights(games: Sequence[Mapping[str, Any]]) -> list[dict]:
    """One distinct game per tag: closest close/órdago, widest upset/blowout, longest."""
    picked: list[dict] = []
    for tag in HIGHLIGHT_ORDER:
        sign = 1 if tag in ("close", "ordago") else -1
        pool = sorted(
            (g for g in games if tag in g["tags"] and g["id"] not in {p["game"] for p in picked}),
            key=lambda g: (-g["actions"] if tag == "longest" else sign * g["margin"], g["id"]),
        )
        if pool:
            picked.append(dict(tag=tag, game=pool[0]["id"]))
    return picked


def _percentile(values: Sequence[float], p: float) -> Optional[float]:
    """Nearest-rank percentile, or None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(math.ceil(p * len(ordered)) - 1, 0)], 2)


def _sizes(amounts: Sequence[int]) -> dict:
    return dict(
        n=len(amounts),
        median=statistics.median(amounts) if amounts else None,
        mean=round(statistics.fmean(amounts), 2) if amounts else None,
        counts={str(a): n for a, n in sorted(Counter(amounts).items())},
    )


def _point(g: Mapping[str, Any], team: int, h: Mapping[str, Any], scores: Sequence[int], **extra: Any) -> dict:
    return dict(
        game=g["id"], opponent=g["names"][1 - team], seed=g["seed"], hand=h["hand"], frame=h["first_frame"],
        scores=[scores[team], scores[1 - team]], final=[g["scores"][team], g["scores"][1 - team]], **extra,
    )


def model_highlights(name: str, played: Sequence[tuple[Mapping[str, Any], Sequence[Mapping[str, Any]]]]) -> dict:
    """Deterministic standout moments for one model: comeback win, worst loss, best hand."""
    comeback = worst = best = None
    for g, hands in played:
        team = g["names"].index(name)
        if g["winner"] == team:
            h = max(hands, key=lambda h: h["start_scores"][1 - team] - h["start_scores"][team])
            deficit = h["start_scores"][1 - team] - h["start_scores"][team]
            if deficit > 0 and (comeback is None or (-deficit, g["id"]) < (-comeback["deficit"], comeback["game"])):
                comeback = _point(g, team, h, h["start_scores"], deficit=deficit)
        elif g["winner"] == 1 - team:
            margin = g["scores"][1 - team] - g["scores"][team]
            if worst is None or (-margin, g["id"]) < (-worst["margin"], worst["game"]):
                h = max(hands, key=lambda h: h["points"][1 - team])
                worst = _point(g, team, h, h["start_scores"], margin=margin, conceded=h["points"][1 - team])
        for h in hands:
            won = h["points"][team]
            if won and (best is None or (-won, g["id"], h["hand"]) < (-best["points"], best["game"], best["hand"])):
                best = _point(g, team, h, h["start_scores"], points=won)
    return dict(comeback=comeback, worst_loss=worst, best_hand=best)


def model_report(
    name: str, row: Mapping[str, Any], entry: Mapping[str, Any],
    played: Sequence[tuple[Mapping[str, Any], Sequence[Mapping[str, Any]], Sequence[Mapping[str, Any]]]],
    latencies: Sequence[float],
) -> dict:
    """Scouting summary of one model from its scored games."""
    scoring = {lance: dict(won=0, conceded=0) for lance in LANCES}
    kinds: Counter = Counter()
    forced = 0
    bets: list[int] = []
    raises: list[int] = []
    opponents: dict[str, Counter] = {}
    for g, hands, frames in played:
        team = g["names"].index(name)
        rec = opponents.setdefault(g["names"][1 - team], Counter())
        rec["games"] += 1
        rec["wins" if g["winner"] == team else "losses"] += 1
        for a in (a for h in hands for a in h["awards"]):
            scoring[a["lance"]]["won" if a["team"] == team else "conceded"] += a["points"]
        for f in frames:
            if f["actor"] is None or f["actor"] % 2 != team or "note" not in f:
                continue
            if f["note"]["status"] == "forced":
                forced += 1
                continue
            c = f["choice"]
            kinds[c["kind"]] += 1
            if c["kind"] == "bet":
                bets.append(c["amount"])
            elif c["kind"] == "raise":
                raises.append(c["amount"])
    votes = kinds["mus"] + kinds["no_mus"]
    cells = {c["opponent"]: c for c in entry["cells"]}
    return dict(
        schema=MODEL_SCHEMA,
        version=VERSION,
        **{k: row[k] for k in ("name", "model", "provider", "status", "rank", "score", "score_95ci", "natural_win_rate",
                               "wins", "losses", "cost_usd", "cost_per_game_usd", "invalid_outputs", "forfeit_rate",
                               "aa_index")},
        games=row["games"]["scored"],
        forfeits_lost=sum(entry["forfeits_lost"].values()),
        latency=dict(decisions=len(latencies), p50=_percentile(latencies, 0.5), p90=_percentile(latencies, 0.9)),
        opponents=[
            dict(opponent=o, wins=r["wins"], losses=r["losses"], games=r["games"],
                 win_rate=cells[o]["win_rate"], win_rate_95ci=cells[o]["win_rate_95ci"],
                 mean_stone_margin=cells[o]["mean_stone_margin"])
            for o, r in sorted(opponents.items())
        ],
        scoring=scoring,
        playbook=dict(
            decisions=sum(kinds.values()), forced=forced, counts={k: kinds[k] for k in KINDS},
            mus_rate=round(kinds["mus"] / votes, 4) if votes else None,
            betting_decisions=sum(kinds[k] for k in BETTING),
        ),
        bet_sizes=_sizes(bets),
        raise_sizes=_sizes(raises),
        highlights=model_highlights(name, [(g, h) for g, h, _ in played]),
        game_ids=sorted(g["id"] for g, _, _ in played),
    )


def _aa_index(row: Optional[Mapping[str, Any]]) -> Optional[dict]:
    if not row or row["index_value"] is None:
        return None
    return dict(value=row["index_value"], effort=row["index_effort"], headline=row["index_headline"],
                headline_effort=row["index_headline_effort"], flags=row["flags"])


def _model_row(
    name: str, entry: Mapping[str, Any], pinned: Mapping[str, Any],
    record: Mapping[str, int] = {}, aa_row: Optional[Mapping[str, Any]] = None,
) -> dict:
    t = entry["telemetry"]
    usage = t["usage"]
    cost = usage["cost"]["reported_total"]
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
        cost_usd=round(cost, 4),
        cost_coverage=usage["cost"]["coverage"],
        cost_per_game_usd=round(cost / t["games_with_report"], 4) if cost is not None and t["games_with_report"] else None,
        wins=record.get("wins", 0),
        losses=record.get("losses", 0),
        aa_index=_aa_index(aa_row),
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
    for name in board["models"]:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", name):
            raise ValueError(f"Model name is not a safe file name: {name}")

    games, records, played = [], [], []
    latencies: dict[str, list[float]] = {n: [] for n in board["models"]}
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
        final = _final(decisions)
        recorded = {i: d["legal_ids"] for i, d in final.items() if "legal_ids" in d}
        frames = game_frames(trace, _notes(decisions, names), recorded)
        for d in final.values():
            if d["status"] == "chosen":
                latencies[names[d["seat"] % 2]].append(d["latency_seconds"])
        hands = hand_summaries(frames, "score_awarded" if trace.ruleset.deferred_scoring else "lance_resolved")
        if [sum(h["points"][t] for h in hands) for t in (0, 1)] != list(trace.scores):
            raise ValueError(f"{gid}: awarded points do not add up to the final score")
        summary = dict(
            id=gid, seed=g["seed"], names=names, winner=trace.winner, scores=list(trace.scores),
            actions=len(trace.actions), model_decisions=sum(d.get("status") == "chosen" for d in decisions),
            result=g["result"], failure_kind=g["failure_kind"],
            hand_count=len(hands), margin=abs(trace.scores[0] - trace.scores[1]), tags=[], mirror=None,
        )
        games.append(summary)
        records.append(dict(
            schema=GAME_SCHEMA, version=VERSION, **summary,
            target=trace.ruleset.target_score, ruleset=trace.ruleset.id, run_id=g["run_id"],
            match_sha256=_sha256(run / "match.json"), hands=hands, frames=frames,
        ))
        played.append((summary, hands, frames))

    ranks = {n: m["rank"] for n, m in board["models"].items()}
    longest = max((g["actions"] for g in games), default=0)
    ids = {g["id"] for g in games}
    for summary, record, (_, hands, _) in zip(games, records, played):
        mirror = game_id(summary["seed"], summary["names"][::-1])
        summary["mirror"] = record["mirror"] = mirror if mirror in ids else None
        summary["tags"] = record["tags"] = game_tags(summary, hands, record["target"], ranks, longest)

    games_dir, models_dir = out_dir / "games", out_dir / "models"
    for d in (games_dir, models_dir):
        d.mkdir(parents=True, exist_ok=True)
        for stale in d.glob("*.json"):
            stale.unlink()
    for record in records:
        (games_dir / f"{record['id']}.json").write_text(json.dumps(record, separators=(",", ":")), encoding="utf-8")

    order = sorted(board["models"], key=lambda n: (board["models"][n]["rank"] or [99])[0])
    record_of = {
        n: dict(wins=sum(g["names"][g["winner"]] == n for g in games if g["winner"] is not None),
                losses=sum(g["names"][1 - g["winner"]] == n for g in games if g["winner"] is not None))
        for n in order
    }
    pair_record = Counter(
        (g["names"][g["winner"]], g["names"][1 - g["winner"]]) for g in games if g["winner"] is not None
    )
    comparison = board.get("benchmark_comparison")
    aa_rows = {r["model"]: r for r in (comparison or {}).get("rows", [])}
    rows = [_model_row(n, board["models"][n], pinned[n], record_of[n], aa_rows.get(n)) for n in order]
    matrix = [
        dict(model=n, opponent=c["opponent"], win_rate=c["win_rate"], win_rate_95ci=c["win_rate_95ci"],
             complete_pairs=c["complete_pairs"], planned_pairs=c["planned_pairs"],
             mean_stone_margin=c["mean_stone_margin"], wins=pair_record[n, c["opponent"]],
             losses=pair_record[c["opponent"], n], games=pair_record[n, c["opponent"]] + pair_record[c["opponent"], n])
        for n in order for c in board["models"][n]["cells"]
    ]
    for row in rows:
        name = row["name"]
        report = model_report(
            name, row, board["models"][name], [p for p in played if name in p[0]["names"]], latencies[name]
        )
        (models_dir / f"{name}.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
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
        models=rows,
        matrix=matrix,
        differences=[
            {**{k: d[k] for k in ("model", "other", "difference", "ci")},
             "separable": d["ci"] is not None and (d["ci"][0] > 0 or d["ci"][1] < 0)}
            for d in board["differences"]
        ],
        spend=spend,
        limitations=list(LIMITATIONS),
        games=games,
        tag_rules=TAGS,
        highlights=highlights(games),
        aa_index=comparison and dict(
            source=comparison["source"], index_version=comparison["index_version"],
            retrieved_on=comparison["retrieved_on"], snapshot_sha256=comparison["snapshot_sha256"],
            note="Descriptive context from a frozen snapshot at each model's default reasoning effort; never part of the Mus score or ranks.",
        ),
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

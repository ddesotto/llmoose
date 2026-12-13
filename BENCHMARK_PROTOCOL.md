# MooseBench: first runnable slice

`llmoose-bench` currently measures one **candidate partnership** against one
frozen opponent. Either side may be `conservative`, `heuristic`, `random`, or an
LLM served through the existing chat-completions transport. Two LLM sides may
use different model IDs and API endpoints. Each seed runs twice with the
candidate on team 0 and team 1. All four seats get independent policy objects
and every LLM seat gets its own provider instance. Prompt, temperature, token
limit, and strict/assisted mode are shared within a suite.

The run directory contains `benchmark.json`, `summary.json`, and a validated v2
run for each seed and assignment. Rerunning the same command reuses completed
games and resumes partial ones using the saved journal. The manifest pins source,
rules, prompt settings, seeds, opponent, and inference mode. Use a new output
directory after changing any of these. Do not publish raw run directories without
review: they contain private hands and exact model conversations.

The primary score is the candidate's win fraction across **complete seed pairs**.
An incomplete half-pair remains visible in coverage and job rows and contributes
no fabricated loss. The 95% percentile bootstrap resamples seed pairs, with a
fixed bootstrap seed, so the two mirrored games stay together. Stone margin is
reported from the candidate's perspective. Small smoke suites and intervals are
plumbing checks, not reliable model rankings. Hosted model output may vary even
when the environment setup is identical.

The first release intentionally omits dealer rotations, request/cost caps,
batch concurrency, and a held-out benchmark suite.
It also does not claim that the current heuristic is strong Mus play. These are
the next TASK-11/06/12 steps before a public model comparison.

## Competition v1

`competition_v1.json` freezes the first three-model competition; `llmoose-competition`
prints it, `--plan smoke|publication` lists every game, and `--check-catalog` checks
the pins against OpenRouter's public catalog (no key, no cost). Changing the file
without publishing a new version is refused.

- **Models (OpenRouter):** `thinkingmachines/inkling-2-small` (provider together),
  `minimax/minimax-m3.1-flash` (together), `openai/gpt-6.1-terra` (openai).
  Each request pins one provider with fallbacks off, and a free catalog preflight
  runs before each run. Responses may name the requested alias or its dated slug;
  a missing provider field is recorded as unobserved. A different named model or
  provider stops the game as a model mismatch.
- **Settings:** federation ruleset, prompt v5, compatible parsing, unassisted,
  16384 output tokens, 300 s timeout, 1000 steps, dealer NORTH (not rotated).
  Temperature is model-specific, not global: Inkling and MiniMax use their
  vendor-recommended 1.0 (source recorded per model); GPT-6.1 Terra rejects the
  parameter and runs at its provider default. Every model gets the same declared
  reasoning budget (`reasoning.max_tokens` 8000); providers may apply it as an
  effort level, so equal budgets are not equal compute.
- **Why a reasoning budget:** without one, Inkling and MiniMax sometimes reasoned
  until the output cap (at 4096 and again at 16384) and returned no move, which
  forfeits the game. A forfeit on the first failure turns even a small per-request rate
  into lost games (about 60 decisions per side at target 40). A 48-request probe found
  the budget removed these runaways where temperature changes alone did not; the
  smoke run then finished 6/6 games with 132 legal responses and no truncations.
- **Seeds:** smoke uses development seed 1000 at target 8 (6 games, never scored).
  Publication uses test seeds 2000–2004 at target 40 (30 games). Training uses only
  the train group (0–199).
- **Failure policy:** `failure_policy` maps every runner failure kind to
  `forfeit`, `exclude`, or `exclude_precedes_forfeit`. Invalid or truncated model
  output forfeits the game; provider errors, identity mismatches, step limits,
  interruptions and budget halts exclude it. A game with a substituted recovery
  action is excluded even if it would be a forfeit.
- **Not in the manifest:** spending limits (run-time settings, TASK-12) and the
  source digest (recorded per suite; resume requires the same source).

## Game-AI design precedents

- [CallMus](https://github.com/JuanMartinFajardo/muson_line) is a **two-player**
  Mus project. It separates Mus/discard and betting decisions, uses hand win
  probability features, and reports that imitation with random forests was much
  weaker for betting than for the earlier decisions. Its rules and results are
  not interchangeable with this four-seat partnership benchmark.
- [Catanatron](https://docs.catanatron.com/) illustrates the progression from
  fast simulation and interpretable bots to learned agents and a watchable UI.
- [IRIS Mus](https://github.com/intersystems-ib/iris-mus) demonstrates a local
  4B-class LLM as a decision adviser with the game backend validating actions.
  Its repository is an architecture example, not a measured strength baseline.
- A [team Briscola MCTS thesis](https://is.muni.cz/th/s8h0x/) addresses hidden
  information and cooperation, both relevant when stronger Mus opponents are
  added. Search must sample hidden hands consistent with each player's view.
- A [card-game imitation study](https://projekter.aau.dk/learning-based-decision-making-in-a-competitive-card-game-ca046171.html)
  found that copying a search teacher can be limited by information the student
  never receives. A future Mus dataset must keep acting-seat information and
  teacher-only search features separate.


## Competition queue (TASK-12)

`llmoose-queue --track smoke|publication [--max-cost-usd X] [--max-requests N]
[--max-wall-seconds S]` runs every pairing of `competition_v1.json` one game at a
time under `runs/competitions/<competition_id>/<track>/`: `queue.json` (identity,
per-pairing status, spend), `ledger.jsonl` (one line per finished request), and
`pairs/<a>~<b>/` pair suites (schema v2). The first name in a pairing is the candidate.
Rerunning the same command reuses finalized games and resumes the rest; a changed
source or competition hash is refused, so start a new directory instead.

Every game row has a `failure_kind`. Invalid output, truncation and the step
limit finalize a game. Provider errors, model mismatches, local limits and
interruptions pause it: the next run asks again when the last attempt is known to
have failed. A request whose outcome is unknown is never resent; it gets a
recorded `recovery_fallback`. A model mismatch or local limit halts the queue,
and the remaining games are listed as `not_started` with a `stop_reason`.

Local limits are checked before each request and are not part of the suite identity,
so raising a cap continues the same suite. They are a soft guard: cost reported after
a request, and requests without reported cost, can exceed them. Set a credit limit on
the provider key as the hard stop. Forfeit and exclusion rules are applied by the
results table from `failure_policy`; runs record facts only.

Run collection from a frozen checkout so that resume keeps matching the source:
`git worktree add ../llmoose-bench <tag>` and run the queue there.

## Results table (TASK-06)

`llmoose-leaderboard --track smoke|publication [--min-pairs N] [--min-coverage F]`
reads one queue track and writes `leaderboard/` beside `queue.json`. The canonical
file is `leaderboard.json`. `models.csv`, `matrix.csv`, `games.csv`, and
`leaderboard.md` are rendered from it. It never resumes, recovers, or locks a run.
Every planned game is re-derived from its run directory with read-only validation;
`summary.json` is only cross-checked, and a disagreement is listed as a warning.
A pair suite whose protocol or participant identity differs from the frozen
competition is refused.

`failure_policy` is applied in this order. Any substituted move excludes the game,
even one that later ended in a forfeit. Invalid or truncated output forfeits the game
to the other partnership, or excludes it when the failing side is unknown. Other
failures are excluded. Budget halts and unstarted games are "not run".

A pairing's win rate uses complete mirrored pairs only. A model's score is the
equal-weight mean over its opponents. The range "if excluded had finished" re-scores
every seed whose two games both started, counting each excluded game as a loss and
then as a win. The score can fall outside that range; the table marks it. A
natural-only win rate and forfeit counts are shown as diagnostics. Margins use
naturally finished games only.

Intervals resample whole seeds across all pairings (2000 draws, seed 2026). A
resample without a complete pair for a model is skipped. More than 5% skipped
means no interval. A model is ranked only with at least `--min-pairs` complete pairs
and `--min-coverage` pair coverage against every opponent, and only on a scored
track. Ranks are shared unless the 95% interval of the score difference excludes
zero. No multiple-comparison correction is applied. Telemetry covers every game
played. Unreported usage is unknown, never zero. Elo is not implemented.

A descriptive section compares the results with a frozen snapshot of the Artificial
Analysis Intelligence Index (`benchmark/data/intelligence_index_v1.json`). It shows
Mus order next to index order, and measured cost per game. The snapshot is a fixed
baseline: each value is taken at the model's default reasoning effort, not the headline
score. Competition v1 declares an 8000-token reasoning budget, so every model carries
the flag "reasoning setting changed since the snapshot". A missing model stays
unknown. The snapshot is separate from the competition hash; refreshing it never
invalidates games. It is never part of the Mus score or ranks. Spearman correlation
is computed only with at least five models.

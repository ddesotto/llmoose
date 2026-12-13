# llmoose

`llmoose` is a research environment for training and benchmarking SLLMs on the Spanish card game Mus.

Start the [learning guide](docs/README.md) for the path from playing a game to
building MooseBench, preserving traces, distilling an SLM, and training through
play. The [roadmap](TODO.md) separates implemented foundations from planned work.

Open [the interactive HTML workspace](docs/index.html) in a browser for task
checklists, personal notes, the full learning library, evidence, and a trace
explorer. It works offline. Progress is browser-local and can be exported/imported;
it does not edit `TODO.md`. Rebuild after source changes with
`.venv/bin/python scripts/build_dashboard.py`.

The [game and prompt audit](docs/game-and-prompt.md) records the historical ranking
and scoring findings. The ranking fix and the federation-based scoring contract
below are implemented; the broader rules audit and player-interface work remain
tracked in [TODO.md](TODO.md).

## Rules contract

New games default to **`mus_8r8a_federation_no_senas_v2`**. This is a benchmark
adaptation of the Federación de Mus rules dated **16-02-2025, V.7**, particularly
articles 44, 61–62, 69–71: accepted bets settle at hand-end, refusal points are
paid during bidding, cards are revealed at showdown, and an accepted órdago
overrides earlier accepted bets. See the [reference regulation](https://lafederaciondemus.es/wp-content/uploads/2026/02/Reglamento-de-Juego-Federacion.pdf).
The [Pagat explanation](https://www.pagat.com/vying/mus.html) supplies comparison
examples, intrinsic hand values, and a minimum raise increment of two.

Four seats form two partnerships. Each receives four cards from the 40-card
Spanish deck, with twos equivalent to aces and threes equivalent to kings.
Suits do not affect comparisons. Grande compares descending ranks, chica ascending
ranks. Pares orders duples (including four equal) above medias above a pair;
singletons do not break ties. Juego requires at least 31, ordered
31, 32, 40, 37, 36, 35, 34, 33. If nobody has juego, highest total wins punto.
The best eligible individual hand wins for its team; ties follow priority from mano.
No juego real exception is used. Pares and juego declarations are truthful.
Only eligible seats participate; a sole eligible team wins without betting.

The v2 settlement contract is:

| Outcome | Paid immediately | Paid at showdown |
| --- | --- | --- |
| All pass, or an uncontested lance | Nothing | Natural value |
| Numeric bet called | Nothing | Stake, plus intrinsic value for pares/juego/punto |
| Opening bet or opening órdago refused | 1 to the bidding team | That team's intrinsic value for pares/juego/punto |
| Raise or raised órdago refused | Previous numeric stake to the bidding team | That team's intrinsic value for pares/juego/punto |
| Órdago called | Match won by the best eligible hand's team | All pending awards cancelled |

Natural values are 1 for grande/chica/punto; for pares, sum the winning team's
eligible hands (pair 1, medias 2, duples 3); for juego, sum its qualifying hands
(31 scores 3, other qualifying totals 2). Punto's intrinsic value is 1, including
after a call or fold. Called grande/chica pay only the stake; folded grande/chica
have no further award. There is no additional *deje* on a refused raise.

At ordinary showdown all four hands become public, then settlement proceeds in
grande → chica → pares → juego/punto order. Stop at the first team reaching the
target; later pending awards are not paid. Immediate refusal points can end a
match before showdown, even if an earlier accepted bet would favor the other team.
A fold concedes the intrinsic values as well, regardless of who held better cards.
Already-paid refusal points are never paid again. A called órdago raises the
winner's displayed score to the target, preserving the loser's paid score; this
is a terminal encoding, not a target-sized stone bonus.

For example, bet 2 → raise to 6 → fold pays 2 immediately to the raiser's team.
At pares, if that team holds medias plus a pair, it receives 3 more at showdown
unless the match ends first. Conversely, calling a numeric bet of 40 at grande
does not end bidding on the hand: a later accepted órdago at chica can overturn it.

Explicit benchmark adaptations retained in v2:

- One game to a configurable target (default 40), rather than a multi-game match.
- No señas, dialogue, simultaneous speech, revocation of a partner's answer,
  physical dealing faults, tournament penalties, or special invalid-órdago claims.
  The next eligible opposing seat gives one binding team response.
- The finite numeric menu runs from 2 to the target, with raises increasing the
  total by at least 2. Reference play permits larger bets; a menu-limit numeric
  bet remains distinct from órdago and can itself be answered with órdago.
- The existing deterministic seat/deal schedule is retained: NORTH → EAST →
  SOUTH → WEST, priority starting at `(dealer - 1) mod 4`. This is a simulation
  convention rather than a reproduction of physical dealer/postre seating.
- Mus votes are sequential and unanimous; each seat discards 1–4 cards, starting
  at mano. Recycling retains the existing algorithm: if stock cannot fill a draw,
  shuffle all accumulated discards, including that player's new discards, into
  the available stock. Recycled cards are drawn before the residual stock.

Replay selects behavior by the saved ruleset ID. **`mus_8r8a_no_senas_v1`** retains
immediate scoring, one-stone raise increments, no public reveals, and the old
numeric-target/órdago equivalence. Use `--ruleset mus_8r8a_no_senas_v1` for that
legacy environment. Unknown IDs are rejected; trace schema 1 and old files remain
readable. Both rulesets use the corrected hand evaluator: pre-fix traces affected
by the medias bug require their original engine commit, and replay rejects an
outcome mismatch rather than rewriting the artifact.
New training episodes use schema 2 and record their ruleset ID. Schema 1 episodes
remain readable with unknown ruleset provenance (`null`), without guessing from
their rewards or assigning the new default retroactively.

For v2 logs, `lance_pending` records public settlement terms without revealing a
winner. `score_awarded` events are the score-delta ledger. Each folded lance has
one result, first recording refusal points and later accumulating intrinsic points;
`fold_intrinsic` awards reference its result index. Count that lance once in reports.
`cards_revealed` events contain the completed hand's physical cards. Historical
v1 logs continue to use `lance_resolved` events for score deltas.


# Code

Start with three responsibilities:

- **The game** holds the cards and enforces the rules. It knows nothing about
  HTTP requests or language models.
- **A player policy** chooses one move from what that seat can see. A heuristic
  uses Python rules; an LLM policy asks a model. Both expose `act(observation)`.
- **The match loop** connects them, asking the next player for a move and giving
  that move to the game engine.

The important part of each turn is just:

```python
observation = observe(state, actor, codec)
action = policies[actor].act(observation)
state = apply_action(state, action)
```

`codec` translates between numbered menu choices and structured actions such as
`Action(BET, amount=2)`. `observe` removes hidden information; `apply_action`
checks legality and produces the next state.

Read the code in this order:

| File | Question it answers |
| --- | --- |
| [cli.py](src/llmoose/cli.py) → `play_command` | How are options, players, a match, and output wired together? |
| [agents/factory.py](src/llmoose/agents/factory.py) → `build_policies` | Who controls each of the four seats? |
| [simulation/match.py](src/llmoose/simulation/match.py) → `run_match` | What happens on every turn? |
| [observations/core.py](src/llmoose/observations/core.py) → `observe` | What is this player allowed to know? |
| [game/engine.py](src/llmoose/game/engine.py) → `apply_action` | What does the chosen move do? |

Once that loop makes sense, follow the LLM path in
[agents/llm.py](src/llmoose/agents/llm.py): render a prompt, call the provider,
parse the answer, return an action. Logging lives in
[simulation/reporting.py](src/llmoose/simulation/reporting.py) and the spectator
display in [simulation/terminal.py](src/llmoose/simulation/terminal.py).

A human seat would fit at exactly the same boundary: `HumanPolicy.act()` would
display the private observation, wait for your selection, and return an action.
That input policy is not implemented yet. The engine and match loop would not
need to change.

For now, leave `training/` and `benchmark/` until after the turn loop is clear.
`training/` collects hand episodes and returns; it does not yet update model
weights. `game/environment.py` wraps the same engine in `reset()` and `step()`
for that collection. The CLI match runner uses the engine directly.

The project is structured as follows:

```text
src/llmoose/
  rules/          cards, pure hand comparison, versioned rulesets
  game/           immutable state, reset/step environment, legal transitions
  observations/   one private, action-masked view per seat
  agents/         player construction, baselines, prompts, LLM policy and transport
  simulation/     match loop, terminal display, reporting, traces and replay
  benchmark/      fixed-deal suites and aggregate match reports
  training/       per-seat hand trajectories and JSONL datasets
```


# Play

Use `uv` and the committed lockfile (Python 3.11+):

```bash
uv sync --frozen --extra dev
uv run --frozen --extra dev pytest -q
```

`uv` creates and uses the project’s `.venv`; activation is optional.

Watch the heuristic partnership play against the conservative partnership:

```bash
uv run --frozen llmoose-play --seed 12 --target-score 8 --team-0 heuristic --team-1 conservative --watch
```

The spectator view shows all four hands, mano, each decision, and scoring as it
happens. Team 0 is North/South; team 1 is East/West. Agents still receive only
their own private cards and public information.

Use `--step` to advance one action at a time with Enter (`q` quits), or
`--delay 0.1` to change the automatic pace. `--delay 0` prints the whole game
immediately. Both options enable the spectator view.

```bash
uv run --frozen llmoose-play --seed 12 --target-score 8 --policy heuristic --step
uv run --frozen llmoose-play --seed 12 --target-score 8 --policy random --watch --delay 0.1 --trace match.json
```

Available policies are `conservative`, `heuristic`, `random`, and `llm`. `--policy`
sets all seats; `--team-0` and `--team-1` override individual partnerships.

Without spectator options, the command prints only the final result. `--trace`
saves a completed match for deterministic replay. Stopping early does not save
a partial trace.

## OpenRouter player

Put your key and a model ID from [OpenRouter's catalog](https://openrouter.ai/models)
in `.env` in the directory where you run the command:

```dotenv
OPENROUTER_API_KEY=your-key
OPENROUTER_MODEL=provider/model-id
```

The CLI loads `.env` automatically. Existing shell variables take precedence;
`--model` takes precedence over both. `.env` is gitignored. Exporting the variables
in your shell also works. The client uses OpenRouter's
[OpenAI-compatible chat completions format](https://openrouter.ai/docs/quickstart).

```bash
uv run --frozen llmoose-play --seed 12 --target-score 8 \
  --team-0 llm --team-1 heuristic --watch \
  --run-dir runs/llm-seed-12
```

`--model` overrides `OPENROUTER_MODEL`. Both seats in an LLM partnership use
that model, with separate private observations. `--policy llm` plays all four
seats with the same model. Use `--step` to inspect each move; quitting happens
before the next model request.

The model receives its cards, partnership, mano position, scores, public
history, bidding context, and the legal action IDs with descriptions. With prompt v5 it returns exactly `{"action_id": ID}` using a legal ID;
older prompts use `<answer>ID</answer>`. A forced action, such as a truthful
declaration, is performed without an API request.

Invalid responses get up to two retries, then a logged conservative fallback.
Use `--llm-strict` to stop on the first invalid response. Connection or API
failures always stop the match.

`--llm-log` saves prompts, responses, chosen actions, and usage as JSONL.
Records are saved as the match runs; each invocation overwrites the file.
`--trace` saves moves for replay without model calls. See
[the policy](src/llmoose/agents/llm.py) and
[reporting](src/llmoose/simulation/reporting.py) for log details.

## Trace and score a run

`--run-dir runs/llm-seed-12` creates a **new** directory with:

| File | Contents |
| --- | --- |
| `decisions.jsonl` | Exact LLM prompts/responses, prompt version, request timing, usage, retries, and fallbacks; only created for LLM games |
| `moves.jsonl` | Every applied move, public events, and before/after scores, flushed during play |
| `match.json` | Deterministic replay of a completed match |
| `report.json` | Run settings, completion status, automatic game scores, and LLM metrics |
| `manifest.json` | Versioned run intent, rules, policy identities, codec/prompt hashes, seeds, and source provenance; written before play |
| `source.zip` | Exact local Python/package/lockfile snapshot used by this run |
| `records.jsonl` | Fsynced, linked decision, request, selected/applied action, and outcome journal |
| `result.json` / `checksums.json` | Atomic final status and artifact hashes |

Existing run directories are rejected to protect earlier experiments. Use a new
name for each run. `--run-dir` supplies the log and trace paths; do not combine it
with `--llm-log` or `--trace`.

The new journal is **restricted evidence**: its manifest and replay seed can reveal
hidden deals, and its decision records contain private cards. Give policies only
their seat observations. Earlier four-file runs remain readable without rewriting
them. Check a run with:

```bash
uv run --frozen llmoose-validate runs/llm-seed-12
uv run --frozen llmoose-validate runs/llm-seed-12 --save
```

If a process was killed before finalization, `llmoose-validate RUN --recover`
reads complete journal lines and writes a separate partial verdict, or finishes
an already-recorded final result. It never repeats an uncertain model request.
`--save` writes `validation.json` with the verdict and source file hashes.

To continue a partial match with the same installed source and lockfile:

```bash
uv run --frozen llmoose-play --resume-run runs/llm-seed-12
```

Continuation replays committed actions, restores random-policy progress, and
appends to the same run. Every chosen action is journaled before engine
application; a choice saved at a crash boundary is applied once on resume.
A saved legal model answer is used without a new request. If a model request
was started but has no recorded answer, continuation
uses an explicitly logged conservative `recovery_fallback`; it does not resend
the uncertain request. Torn journal bytes and any v1 move log repaired from the
journal are kept as `.bin` backups. Resume refuses changed source code; the
engine-independent `read_evidence()` adapter can still inspect v1/v2 records
and preserves unknown optional v2 fields. It cannot make changed game rules
replay identically.
The [format contract](ARTIFACT_FORMAT.md) defines versioning and crash boundaries.

Store raw private runs under ignored `runs/`; use ignored `artifacts/` for
derived datasets, evaluations, and checkpoints. Keep a raw run while a result
or dataset depends on it. Archive and verify finalized runs before moving them
to access-controlled managed storage; keep only small synthetic examples in
Git. The storage and retention plan is described in [the artifact guide](docs/artifacts.md).

The report scores each partnership with **1 for a win, 0 for a loss**, plus its
stones, stone differential, and per-lance wins and points. Lance results include
folds and uncontested awards, with reasons broken out. These describe the game's
outcome; they are not strategic decision grades or a benchmark win rate.

LLM metrics are reported overall, by team, and by seat. First-try legal rate and
fallback rate use decisions requiring inference as the denominator; forced
moves are excluded. Invalid-response rate counts returned responses, excluding
connection failures. Token and provider-reported cost totals include retries;
each total includes the number of requests that reported it. Missing usage is
`null`, not zero. Cost is recorded as supplied by the provider.

`run_id` identifies the experiment. A zero-based `action_index` links all attempts
for a decision to `moves.jsonl` and the action list in `match.json`.
`decision_index` is local to each seat. The exact prompts remain in the decision
log, alongside the requested and returned model IDs.

If interrupted, limited by `--max-steps`, or stopped by a provider/format error,
the run retains its logs and a partial report. An incomplete game has no winner
or win points. `match.json` is written only after the game completes. A hard
process kill may leave only the already-flushed JSONL logs.

For an offline smoke run:

```bash
uv run --frozen llmoose-play --seed 12 --target-score 8 \
  --team-0 heuristic --team-1 conservative --run-dir runs/baseline-seed-12
```

## First mirrored benchmark

`llmoose-bench` runs each seed twice, swapping the candidate and frozen scripted
opponent between partnerships. It saves a v2 run for every game and a suite
manifest plus `summary.json` in the output directory. Repeating the same command
reuses validated completed games and resumes partial ones when the saved manifest,
including its source hash, matches. Choose a new output name after code or
settings change; the old results stay available in their existing directory.

```bash
uv run --frozen llmoose-bench --suite-id local-smoke-v1 --seeds 12,13 \
  --candidate heuristic --opponent conservative --target-score 8 \
  --output runs/bench-local-smoke-v1
```

An LLM candidate uses `--candidate llm --model MODEL`; an LLM opponent uses
`--opponent llm --opponent-model OTHER_MODEL`. Each team gets separate model
providers, and `--base-url` / `--opponent-base-url` can point to different
endpoints. Replace `MODEL` and `OTHER_MODEL` with actual IDs from your provider's
catalog before running; these names are placeholders. If either model changes,
choose a new suite ID and output directory because the manifest pins both IDs.
The default is strict inference; `--assisted` enables retries and
conservative fallback for both sides. The primary win rate uses only complete
mirrored seed pairs; incomplete games remain in coverage and job rows. A
two-seed smoke result is not a model ranking. The [benchmark protocol](BENCHMARK_PROTOCOL.md)
records the current scope and next gates.

## Inspect and replay games

```bash
# Results, reliability, tokens (including reasoning), and reported cost.
uv run --frozen llmoose-inspect runs/llm-first

# Find an interesting zero-based action index, then read its exact conversation.
uv run --frozen llmoose-inspect runs/llm-first --decisions
uv run --frozen llmoose-inspect runs/llm-first --action 14

# Watch the saved game again, with all four hands visible and no API calls.
uv run --frozen llmoose-inspect runs/llm-first --replay --step
```

Inspection also works during a run: it reads the flushed JSONL records and shows
the latest saved score until the final report exists. Action inspection includes
all retries and any provider-returned reasoning text or summary. Old logs without
reasoning text cannot reconstruct it from token counts.

To request reasoning on a longer game:

```bash
uv run --frozen llmoose-play --seed 12 --target-score 40 \
  --team-0 llm --team-1 heuristic --reasoning --max-tokens 2048 \
  --run-dir runs/llm-long
```

`--reasoning` sends OpenRouter's `reasoning: {enabled: true, exclude: false}`.
The client preserves returned `reasoning` and `reasoning_details` separately from
the final action. Availability depends on the model/provider; a reasoning-token
count does not guarantee readable text. Reasoning tokens are part of the output
budget, so increase `--max-tokens` if answers are truncated. See
[OpenRouter's reasoning documentation](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens).

For background play from your terminal, use a fresh run name:

```bash
mkdir -p runs
nohup uv run --frozen llmoose-play --seed 12 --target-score 40 \
  --team-0 llm --team-1 heuristic --reasoning --max-tokens 2048 \
  --run-dir runs/llm-background > runs/llm-background.console.log 2>&1 < /dev/null &

uv run --frozen llmoose-inspect runs/llm-background
```

The target is a score threshold, not a fixed number of hands; an órdago can end
even a 40-point match early. Use multiple seeded games for performance comparisons.

## Shared system prompts

Game instructions live in
[`src/llmoose/agents/system_prompts/`](src/llmoose/agents/system_prompts/).
`v1.txt` through `v4.txt` preserve the earlier instructions; **`v5.txt` is the
default** and explains the player-facing context, private recall, and history policy.
Every model uses the same selected instructions, followed by its seat/team role.
Private cards, public history, and legal choices stay in the user message.

Use `--prompt-version 1`, `2`, `3`, `4`, or `5` to select a version. Logs and reports
record the prompt and renderer versions. Prompts 1–3 retain renderer 2; prompt 4
uses renderer 3; prompt 5 uses renderer 4. Training renderers accept the same `prompt_version`.
Keep published versions unchanged: add a new `vN.txt` and register it in
`agents/prompt.py` when changing instructions. All versions ship with the package.

Renderer 4 supplies the active lance, eligible seats, tie order, bidding team,
refusal recipient, and contextual action effects. It explicitly asks for one
current decision and forbids continuing the game transcript. It remembers only
the acting seat's discards during the current hand; those cards may return through
recycling. All public history, including earlier showdown cards, remains available,
matching the structured observation given to non-text policies. Opponents' current
unrevealed cards, private discards, stock order, and seeds are excluded. No hand
strength or hidden winner summary is supplied. Full history can exceed a provider's
context window; no silent truncation is performed. Prompt 4 retains its historical
three-hand summary and renderer 3 for reproducible comparisons.

Non-text policies can consume `observations.encoding.policy_input(observation)`, a
versioned JSON-compatible packet containing the seat observation and structured
legal actions. `agents.decision.ActionScorePolicy(codec, scorer)` accepts a callable
returning one finite score per codec ID and selects the highest-scoring legal ID.
The callable can wrap a random forest, neural decision model, or another predictor;
no LLM provider or text parser is required. Map classifier classes explicitly to
codec IDs and version the feature transform and target-score-dependent action
space with the model. Feature reduction is a policy choice; the shared input does
not discard public evidence. The game engine revalidates every selected action.
Do not give a policy the environment, spectator state, or restricted run journal.

The [latest recorded-game audit](docs/game-and-prompt.md#recorded-game-review-2026-10-18)
separates output failures, invented continuations, and transport errors. Reproduce
its counts and source hashes with `.venv/bin/python scripts/audit_policy_inputs.py`.
The saved Qwen/Gemini smoke suite contains four rejected Gemini responses, including
invented votes and discard menus; none entered the engine. The separate two-model
suite stopped on four HTTP 400 errors, whose upstream cause was not recorded.
`testing-things` is a baseline-only run. The final v5 build completed four live mirrored games: 136 model decisions, no
invalid responses, retries, fallbacks, or provider errors. All four journals
validated and their deterministic replays matched. Earlier development trials
covered eight additional games. These results measure protocol compliance, not
optimal strategy.
Prompt v5 was revised in place during this development session at the user's
request. Earlier local v5 runs used XML; identify those runs by saved source and
prompt hashes, not the version number alone. Do not resume them under changed source.

Prompt v5 uses a JSON schema whose `action_id` enum is the current legal menu.
The transport requests supported schema routing on OpenRouter, following its
[structured output contract](https://github.com/OpenRouterTeam/docs/blob/main/guides/features/structured-outputs.mdx).
Local validation still checks every answer before the game engine applies it.
Provider reasoning fields remain separate from the action and are preserved in
records; `--reasoning` requests them when supported. Some model/provider combinations
do not support reasoning and structured output together; unsupported requests fail
explicitly instead of silently changing experiment settings.

`--llm-response-mode compatible` is an opt-in adapter for models that mix prose with
the final answer or lack schema support. It omits the provider schema constraint
and accepts one final JSON action object (or one final XML answer for prompts 1–4),
with preceding explanation. It rejects multiple answers, illegal IDs, extra object
fields, and ambiguous envelopes; it never selects numbers from prose. The full raw
response is saved, and `normalized_responses` counts accepted nonconforming output.
Narrative claims are not validated or added to game state. Keep compatible runs
separate from strict compliance benchmarks. `--llm-strict` separately controls
whether an invalid response stops play or gets retries/fallback.

Request settings are `--max-tokens` (1024), `--temperature` (0), and `--timeout`
(60 seconds). If reasoning uses up the token budget before an answer, increase
`--max-tokens`.

To use a local or hosted OpenAI-compatible server:

```bash
uv run --frozen llmoose-play --team-0 llm --team-1 heuristic --watch \
  --base-url http://localhost:8000/v1 --model your-served-model
```

Custom endpoints use no key unless `--api-key-env YOUR_KEY_VARIABLE` is supplied.
Training and cloud integration plans are in [TODO.md](TODO.md).

The [development suite](DEVELOPMENT_SUITE.md) freezes the environment contract and
provides 46 rules-assisted diagnostic questions, offline checks, non-LLM prediction
grading, and disjoint training/development/test deal allocations. Start with
`uv run --frozen llmoose-diagnose --check`.

## Public replay site

`site/` holds the static site for the competition pilot: a home page, standings
(`/c/<competition>/`), a match list and per-match replay (`/c/<competition>/games/`),
and a scouting report per model (`/models/<name>/`). The old `/benchmark/` and
`/game/?id=` links still resolve. Its data is a committed public export in
`site/data/pilot-v1/`: the leaderboard, match index and tags (`results.json`), one
spectator replay per game with each model's returned reasoning text and legal
moves, and per-model statistics (`models/`). Regenerate it from the private track:

```bash
uv run --frozen llmoose-export-public \
  runs/competitions/moosebench-competition-v1/publication site/data/pilot-v1 \
  --source-tag bench-pilot-v1
```

The export validates every run, checks each report hash against the leaderboard,
and replays each game through the engine. It copies an allow-list only: no prompts,
provider request IDs, raw records or local paths. The build writes `dist/`;
Cloudflare Workers serves it as static assets (`wrangler.jsonc`). No server code
runs and no model is called.

```bash
uv run --frozen python scripts/build_site.py
npx wrangler@4 dev       # http://127.0.0.1:8787/
npx wrangler@4 deploy
```

Cloudflare Workers Builds deploys `main` and gives pull requests a preview URL.
Its build command needs no packages: `PYTHONPATH=src python3 scripts/build_site.py`.
Everything in `dist/` is public. The build writes the page shell at every route
and copies only `site/` assets and `site/data/`.

# References
- [RLCard](https://github.com/datamllab/rlcard),
- [DeepStack](https://pubmed.ncbi.nlm.nih.gov/28254783/)
- [ReBeL](https://proceedings.neurips.cc/paper/2020/hash/c61f571dbd2fb949d3fe5ae1608dd48b-Abstract.html)
- [SPIRAL](https://arxiv.org/abs/2506.24119) (self-play multi-turn RL on text games, Qwen3 base models),
- [TextArena](https://github.com/TextArena/TextArena) (Gym-style text-game interface)
- [Liquid's TRL guide](https://docs.liquid.ai/lfm/fine-tuning/trl)

"""LoRA supervised fine-tuning on Tinker from llmoose-demos records.

Trains only the assistant answer with the base model's own chat renderer, then
samples the trained weights and grades the answers with the benchmark's parser:
parsed, legal, and agreeing with the teacher. Deal groups stay together: held-out
seeds never contribute training examples.

The default target names the chosen menu entry before the JSON ("bet to 4 total" then
{"action_id": 29}), so the first tokens decide the action kind instead of splitting
it across one ID per bet size; compatible response mode accepts that prefix.
--balance oversamples rare action kinds within each decision, which greedy decoding
otherwise never picks.

Needs the optional `tinker` extra and TINKER_API_KEY.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import random
import re
import time
from pathlib import Path
from typing import Any, Sequence

from dotenv import load_dotenv

from llmoose.agents.llm import parse_response

DEFAULT_MODEL = "thinkingmachines/Inkling-2-Mini:peft:65536:free"


def load_demos(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def split_by_seed(records: Sequence[dict], holdout_seeds: set[int]) -> tuple[list[dict], list[dict]]:
    """Training and held-out records; a seed's decisions never straddle the split."""
    train = [r for r in records if r["seed"] not in holdout_seeds]
    held = [r for r in records if r["seed"] in holdout_seeds]
    return train, held


def menu_label(record: dict, action_id: int) -> str:
    """The menu meaning of an action ID, up to the dash ("bet to 4 total")."""
    user = next(m["content"] for m in record["messages"] if m["role"] == "user")
    menu = user[user.rfind("Legal actions (ID: meaning):"):]
    match = re.search(rf"^\s*{action_id}: (.+?)(?: — |$)", menu, re.MULTILINE)
    if not match:
        raise ValueError(f"{record['id']}: action {action_id} is not in the menu")
    return match[1].strip()


def action_kind(label: str) -> str:
    """The action family of a menu label: bet, raise, pass, fold, discard, no mus, ..."""
    return "no mus" if label.startswith("no mus") else label.split()[0]


def chosen_kind(record: dict, action_id: int | None) -> str:
    return "none" if action_id is None else action_kind(menu_label(record, action_id))


def answer(record: dict, labelled: bool) -> str:
    """The target text: an optional hand rating, the menu label, then the JSON."""
    text = f"{menu_label(record, record['chosen_id'])}\n{record['target']}" if labelled else record["target"]
    return f"{record['rationale']}\n{text}" if record.get("rationale") else text


def conversation(record: dict, labelled: bool = True) -> list[dict[str, str]]:
    return [*record["messages"], {"role": "assistant", "content": answer(record, labelled)}]


def decision(record: dict) -> str:
    """The kind of decision: mus vote, discard, facing a bet, or opening."""
    kinds = {action_kind(menu_label(record, i)) for i in record["legal_ids"]}
    if "mus" in kinds or "no mus" in kinds:
        return "mus vote"
    if "discard" in kinds:
        return "discard"
    return "facing" if kinds & {"call", "fold"} else "opening"


def balanced(records: Sequence[dict], cap: float, rng: random.Random) -> list[dict]:
    """Oversample each action kind towards the commonest one of its decision, at most cap times."""
    groups: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for r in records:
        groups[decision(r), action_kind(menu_label(r, r["chosen_id"]))].append(r)
    top = collections.Counter()
    for (d, _), g in groups.items():
        top[d] = max(top[d], len(g))
    out = [r for (d, _), g in groups.items() for r in g * max(1, min(math.floor(cap), top[d] // len(g)))]
    rng.shuffle(out)
    return out


def grade(text: str | None, record: dict) -> dict[str, Any]:
    """Grading of one sampled answer with the benchmark's compatible parser."""
    try:
        chosen, _ = parse_response(text or "", tuple(record["legal_ids"]),
                                   prompt_version=record["prompt_version"], response_mode="compatible")
    except ValueError:
        return dict(parsed=False, legal=False, agrees=False, chosen=None)
    return dict(parsed=True, legal=True, agrees=chosen == record["chosen_id"], chosen=chosen)


def summarize(grades: Sequence[dict[str, Any]], records: Sequence[dict]) -> dict[str, Any]:
    """Rates, plus teacher-vs-student action kinds: a collapsed policy shows here."""
    n = len(grades)
    teacher = [chosen_kind(r, r["chosen_id"]) for r in records]
    agree: dict[str, list[int]] = {}
    for kind, g in zip(teacher, grades):
        agree.setdefault(kind, [0, 0])[0] += g["agrees"]
        agree[kind][1] += 1
    return {k: (sum(g[k] for g in grades) / n if n else 0.0) for k in ("parsed", "legal", "agrees")} | {
        "n": n, "agrees_by_kind": {k: f"{a}/{t}" for k, (a, t) in sorted(agree.items())},
        "student_kinds": dict(collections.Counter(chosen_kind(r, g["chosen"]) for r, g in zip(records, grades)).most_common()),
    }


class TinkerSFT:
    """A LoRA training client plus the renderer that matches its base model."""

    def __init__(self, base_model: str, rank: int, labelled: bool = True):
        import tinker
        from tinker_cookbook import model_info, renderers
        from tinker_cookbook.tokenizer_utils import get_tokenizer

        bare = base_model.split(":", 1)[0]
        self.tinker = tinker
        self.labelled = labelled
        self.renderers = renderers
        self.tokenizer = get_tokenizer(bare)
        self.renderer = renderers.get_renderer(model_info.get_recommended_renderer_name(bare), self.tokenizer)
        self.client = tinker.ServiceClient().create_lora_training_client(base_model=base_model, rank=rank).result()

    def datums(self, records: Sequence[dict]) -> list:
        from tinker_cookbook.supervised.data import conversation_to_datums

        return [
            d for r in records
            for d in conversation_to_datums(conversation(r, self.labelled), self.renderer, None,
                                            self.renderers.TrainOnWhat.LAST_ASSISTANT_MESSAGE)
        ]

    def step(self, records: Sequence[dict], learning_rate: float) -> float:
        """One forward/backward and optimizer step; returns the mean answer NLL."""
        from tinker_cookbook.supervised.common import compute_mean_nll

        batch = self.datums(records)
        fwd = self.client.forward_backward(batch, loss_fn="cross_entropy")
        opt = self.client.optim_step(self.tinker.AdamParams(learning_rate=learning_rate, beta1=0.9, beta2=0.95, eps=1e-8))
        result = fwd.result()
        opt.result()
        return compute_mean_nll([x["logprobs"] for x in result.loss_fn_outputs],
                                [d.loss_fn_inputs["weights"] for d in batch])

    def evaluate(self, records: Sequence[dict], max_tokens: int) -> tuple[dict[str, float], list[dict]]:
        """Sample each prompt once at temperature 0 and grade the answer."""
        from tinker_cookbook.renderers.base import get_text_content

        sampler = self.client.save_weights_and_get_sampling_client().result()
        params = self.tinker.SamplingParams(max_tokens=max_tokens, temperature=0.0,
                                            stop=self.renderer.get_stop_sequences())
        futures = [sampler.sample(self.renderer.build_generation_prompt(r["messages"]), 1, params) for r in records]
        grades, samples = [], []
        for r, f in zip(records, futures):
            tokens = f.result().sequences[0].tokens
            message, termination = self.renderer.parse_response(tokens)
            text = get_text_content(message) if termination.is_clean else None
            g = grade(text, r)
            grades.append(g)
            samples.append(dict(id=r["id"], answer=text, tokens=len(tokens), **g))
        return summarize(grades, records), samples

    def save(self, name: str) -> tuple[str, str]:
        """Training state (to resume) and sampler weights (to play)."""
        state = self.client.save_state(name).result().path
        return state, self.client.save_weights_for_sampler(name).result().path


def sft_command(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LoRA SFT on Tinker from llmoose-demos records")
    parser.add_argument("demos", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="Directory for metrics and samples")
    parser.add_argument("--base-model", default=DEFAULT_MODEL)
    parser.add_argument("--holdout-seeds", default="", help="Comma-separated seeds kept out of training")
    parser.add_argument("--examples", type=int, help="Use only this many training records (overfit check)")
    parser.add_argument("--steps", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--learning-rate", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=32)
    parser.add_argument("--eval-examples", type=int, default=32)
    parser.add_argument("--eval-max-tokens", type=int, default=4096)
    parser.add_argument("--eval-every", type=int, default=0, help="Also evaluate every N steps (0: off)")
    parser.add_argument("--bare-target", action="store_true",
                        help='Train on {"action_id": N} alone, without the menu label first')
    parser.add_argument("--balance", type=float, default=0.0, metavar="CAP",
                        help="Oversample rare action kinds up to CAP times (0: off)")
    args = parser.parse_args(argv)
    load_dotenv(Path.cwd() / ".env", override=False)

    holdout = {int(s) for s in args.holdout_seeds.split(",") if s.strip()}
    train, held = split_by_seed(load_demos(args.demos), holdout)
    rng = random.Random(0)
    rng.shuffle(train)
    rng.shuffle(held)
    if args.examples:
        train = train[: args.examples]
    if not train:
        parser.error("no training records after the holdout split")
    train_eval, held_eval = train[: args.eval_examples], held[: args.eval_examples]
    if args.balance:
        train = balanced(train, args.balance, rng)

    args.out.mkdir(parents=True, exist_ok=True)
    log = (args.out / "metrics.jsonl").open("a", encoding="utf-8")

    def record(**row):
        row["time"] = time.time()
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps(row))

    sft = TinkerSFT(args.base_model, args.rank, labelled=not args.bare_target)
    record(event="start", base_model=args.base_model, train=len(train), held=len(held),
           holdout_seeds=sorted(holdout), **{k: getattr(args, k) for k in
                                             ("steps", "batch_size", "learning_rate", "rank", "bare_target", "balance")})
    def evaluate(when: str) -> None:
        for name, rows in (("train", train_eval), ("held", held_eval)):
            if rows:
                metrics, samples = sft.evaluate(rows, args.eval_max_tokens)
                record(event="eval", when=when, split=name, **metrics)
                (args.out / f"samples-{when}-{name}.json").write_text(json.dumps(samples, indent=1))

    evaluate("before")
    for step in range(args.steps):
        start = (step * args.batch_size) % len(train)
        batch = (train + train)[start : start + min(args.batch_size, len(train))]
        lr = args.learning_rate * (1 - step / args.steps)
        record(event="step", step=step, nll=sft.step(batch, lr), lr=lr, examples=len(batch))
        if args.eval_every and (step + 1) % args.eval_every == 0 and step + 1 < args.steps:
            evaluate(f"step-{step + 1}")
    evaluate("after")
    state, sampler = sft.save("final")
    record(event="saved", state_path=state, sampler_path=sampler)
    return 0


if __name__ == "__main__":
    raise SystemExit(sft_command())

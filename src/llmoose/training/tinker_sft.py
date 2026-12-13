"""LoRA supervised fine-tuning on Tinker from llmoose-demos records.

Trains only the assistant answer ({"action_id": N}) with the base model's own chat
renderer, then samples the trained weights and grades the answers with the
benchmark's parser: parsed, legal, and agreeing with the teacher. Deal groups stay
together: held-out seeds never contribute training examples.

Needs the optional `tinker` extra and TINKER_API_KEY.
"""

from __future__ import annotations

import argparse
import json
import random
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


def conversation(record: dict) -> list[dict[str, str]]:
    return [*record["messages"], {"role": "assistant", "content": record["target"]}]


def grade(text: str | None, record: dict) -> dict[str, bool]:
    """Benchmark-strict grading of one sampled answer."""
    try:
        chosen, _ = parse_response(text or "", tuple(record["legal_ids"]), prompt_version=record["prompt_version"])
    except ValueError:
        return dict(parsed=False, legal=False, agrees=False)
    return dict(parsed=True, legal=True, agrees=chosen == record["chosen_id"])


def summarize(grades: Sequence[dict[str, bool]]) -> dict[str, float]:
    n = len(grades)
    return {k: (sum(g[k] for g in grades) / n if n else 0.0) for k in ("parsed", "legal", "agrees")} | {"n": n}


class TinkerSFT:
    """A LoRA training client plus the renderer that matches its base model."""

    def __init__(self, base_model: str, rank: int):
        import tinker
        from tinker_cookbook import model_info, renderers
        from tinker_cookbook.tokenizer_utils import get_tokenizer

        bare = base_model.split(":", 1)[0]
        self.tinker = tinker
        self.renderers = renderers
        self.tokenizer = get_tokenizer(bare)
        self.renderer = renderers.get_renderer(model_info.get_recommended_renderer_name(bare), self.tokenizer)
        self.client = tinker.ServiceClient().create_lora_training_client(base_model=base_model, rank=rank).result()

    def datums(self, records: Sequence[dict]) -> list:
        from tinker_cookbook.supervised.data import conversation_to_datums

        return [
            d for r in records
            for d in conversation_to_datums(conversation(r), self.renderer, None,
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
        return summarize(grades), samples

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

    args.out.mkdir(parents=True, exist_ok=True)
    log = (args.out / "metrics.jsonl").open("a", encoding="utf-8")

    def record(**row):
        row["time"] = time.time()
        log.write(json.dumps(row) + "\n")
        log.flush()
        print(json.dumps(row))

    sft = TinkerSFT(args.base_model, args.rank)
    record(event="start", base_model=args.base_model, train=len(train), held=len(held),
           holdout_seeds=sorted(holdout), **{k: getattr(args, k) for k in ("steps", "batch_size", "learning_rate", "rank")})
    for name, rows in (("train", train_eval), ("held", held_eval)):
        if rows:
            metrics, samples = sft.evaluate(rows, args.eval_max_tokens)
            record(event="eval", when="before", split=name, **metrics)
            (args.out / f"samples-before-{name}.json").write_text(json.dumps(samples, indent=1))
    for step in range(args.steps):
        start = (step * args.batch_size) % len(train)
        batch = (train + train)[start : start + min(args.batch_size, len(train))]
        lr = args.learning_rate * (1 - step / args.steps)
        record(event="step", step=step, nll=sft.step(batch, lr), lr=lr, examples=len(batch))
    for name, rows in (("train", train_eval), ("held", held_eval)):
        if rows:
            metrics, samples = sft.evaluate(rows, args.eval_max_tokens)
            record(event="eval", when="after", split=name, **metrics)
            (args.out / f"samples-after-{name}.json").write_text(json.dumps(samples, indent=1))
    state, sampler = sft.save("final")
    record(event="saved", state_path=state, sampler_path=sampler)
    return 0


if __name__ == "__main__":
    raise SystemExit(sft_command())

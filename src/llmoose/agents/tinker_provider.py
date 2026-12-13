"""Play with LoRA weights saved on Tinker, through the same policy path as API models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from llmoose.agents.providers import Completion, ProviderError

TINKER_PREFIX = "tinker://"
DEFAULT_BASE_MODEL = "thinkingmachines/Inkling-2-Mini"


@dataclass
class TinkerProvider:
    """Sample a saved Tinker checkpoint with its base model's chat renderer."""

    model_path: str
    base_model: str = DEFAULT_BASE_MODEL
    max_tokens: int = 1024
    temperature: float = 0.0
    _state: dict[str, Any] = field(default_factory=dict, init=False, repr=False)

    def _client(self) -> dict[str, Any]:
        if not self._state:
            import tinker
            from tinker_cookbook import model_info, renderers
            from tinker_cookbook.tokenizer_utils import get_tokenizer

            tokenizer = get_tokenizer(self.base_model)
            renderer = renderers.get_renderer(model_info.get_recommended_renderer_name(self.base_model), tokenizer)
            sampler = tinker.ServiceClient().create_sampling_client(model_path=self.model_path).result()
            params = tinker.SamplingParams(max_tokens=self.max_tokens, temperature=self.temperature,
                                           stop=renderer.get_stop_sequences())
            self._state.update(renderer=renderer, sampler=sampler, params=params)
        return self._state

    def __call__(self, messages: Sequence[Mapping[str, str]]) -> Completion:
        from tinker_cookbook.renderers.base import get_text_content

        try:
            s = self._client()
            prompt = s["renderer"].build_generation_prompt([dict(m) for m in messages])
            tokens = s["sampler"].sample(prompt, 1, s["params"]).result().sequences[0].tokens
        except Exception as exc:  # network, quota or checkpoint errors are provider failures
            raise ProviderError(f"Tinker sampling failed: {type(exc).__name__}: {exc}") from exc
        message, termination = s["renderer"].parse_response(tokens)
        clean = termination.is_clean
        return Completion(
            text=get_text_content(message) if clean else "",
            model=self.model_path,
            finish_reason="stop" if clean else "length",
            usage={"prompt_tokens": prompt.length, "completion_tokens": len(tokens), "cost": 0.0},
            provider="tinker",
        )

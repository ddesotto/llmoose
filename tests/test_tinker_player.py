import argparse
import importlib.util
from pathlib import Path

from llmoose.agents.tinker_provider import TinkerProvider
from llmoose.cli import _build_provider


def _script():
    path = Path(__file__).parents[1] / "scripts" / "play_student.py"
    spec = importlib.util.spec_from_file_location("play_student", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_student_argv_replaces_only_one_team():
    argv = ["--seed", "1000", "--team-0-model", "a", "--team-0-provider", "p", "--team-0-expected-model", "a",
            "--team-0-no-temperature", "--team-1-model", "b", "--team-1-temperature", "1.0"]
    out = _script().student_argv(argv, 0, "tinker://x", 0.0)
    assert out == ["--seed", "1000", "--team-1-model", "b", "--team-1-temperature", "1.0",
                   "--team-0-model", "tinker://x", "--team-0-temperature", "0.0"]


def test_tinker_model_needs_no_api_key():
    args = argparse.Namespace(max_tokens=64)
    provider = _build_provider(args, model="tinker://x", base_url="https://openrouter.ai/api/v1",
                               key_env="MISSING_KEY_FOR_TEST", temperature=None)
    assert isinstance(provider, TinkerProvider) and provider.temperature == 0.0 and provider.max_tokens == 64



def test_byok_requests_count_upstream_cost():
    cost = _script()._request_cost
    assert cost({"cost": 0, "is_byok": True, "cost_details": {"upstream_inference_cost": 0.5}}) == 0.5
    assert cost({"cost": 0.2, "cost_details": {"upstream_inference_cost": 0.19}}) == 0.2

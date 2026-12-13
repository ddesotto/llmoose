"""Local request, cost, and wall-clock limits checked before every model request."""

from __future__ import annotations

import fcntl
import json
import math
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from llmoose.simulation.failures import BudgetHalt

REQUEST_STATUSES = frozenset({"chosen", "invalid", "provider_error", "interrupted"})


@dataclass(frozen=True)
class Limits:
    """Cost and request caps span the whole ledger; wall clock spans one invocation."""

    max_cost_usd: float | None = None
    max_requests: int | None = None
    max_wall_seconds: float | None = None

    def __post_init__(self) -> None:
        for name, value in asdict(self).items():
            if value is not None and (not math.isfinite(value) or value <= 0):
                raise ValueError(f"{name} must be positive")


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) and value >= 0 else None


class SpendingGuard:
    """Soft local guard; the provider-side key limit is the hard stop."""

    def __init__(
        self, ledger: Path, limits: Limits, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.ledger = ledger
        self.limits = limits
        self.clock = clock
        self.started = clock()
        self.context: dict[str, Any] = {}
        self.team_participants: list[str] | None = None
        self.requests = 0
        self.reported_cost = 0.0
        self.cost_unreported = 0
        self.prompt_tokens = 0
        self.completion_tokens = 0
        if ledger.exists():
            for line in ledger.read_text().splitlines():
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # A torn final line from a crash; its request stays unknown.
                self._count(row)

    def _count(self, row: Mapping[str, Any]) -> None:
        self.requests += 1
        cost = _number(row.get("cost"))
        if cost is None:
            self.cost_unreported += 1
        else:
            self.reported_cost += cost
        self.prompt_tokens += int(_number(row.get("prompt_tokens")) or 0)
        self.completion_tokens += int(_number(row.get("completion_tokens")) or 0)

    def check(self) -> None:
        limits = self.limits
        if limits.max_cost_usd is not None and self.reported_cost >= limits.max_cost_usd:
            raise BudgetHalt("budget:cost")
        if limits.max_requests is not None and self.requests >= limits.max_requests:
            raise BudgetHalt("budget:requests")
        if (
            limits.max_wall_seconds is not None
            and self.clock() - self.started >= limits.max_wall_seconds
        ):
            raise BudgetHalt("budget:wall_clock")

    def record(self, record: Mapping[str, Any]) -> None:
        """Append one finished request; missing usage stays null, never zero."""
        if record.get("status") not in REQUEST_STATUSES:
            return
        usage = record.get("usage") or {}
        row = {
            **self.context,
            "seat": record.get("seat"),
            "participant_id": (
                self.team_participants[record["seat"] % 2]
                if self.team_participants and isinstance(record.get("seat"), int) else None
            ),
            "status": record["status"],
            "model": record.get("model"),
            "cost": _number(usage.get("cost")),
            "prompt_tokens": _number(usage.get("prompt_tokens")),
            "completion_tokens": _number(usage.get("completion_tokens")),
            "latency_seconds": record.get("latency_seconds"),
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger.open("a", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            handle.write(json.dumps(row, sort_keys=True) + "\n")
            handle.flush()
        self._count(row)

    def totals(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "reported_cost_usd": round(self.reported_cost, 6),
            "requests_without_cost": self.cost_unreported,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "wall_seconds": round(self.clock() - self.started, 3),
            "limits": asdict(self.limits),
        }

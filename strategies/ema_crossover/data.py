"""EMA Crossover strategy data definitions."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class EMASettings:
    fast: int = 9
    slow: int = 21

    @classmethod
    def from_config(cls, config: dict[str, Any]) -> "EMASettings":
        return cls(fast=int(config.get("fast_ema", 9)), slow=int(config.get("slow_ema", 21)))

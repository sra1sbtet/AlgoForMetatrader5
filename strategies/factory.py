from __future__ import annotations

from typing import Any, Callable, Protocol

from strategies.ema_crossover import EMACrossoverStrategy
from strategies.index_strong_signal import IndexStrongSignalStrategy

class StrategyRuntime(Protocol):
    config: dict[str, Any]

    def step(self) -> str | None:
        ...

class StrategyFactory:
    _registry = {
        "ema_crossover": EMACrossoverStrategy,
        "index_strong_signal": IndexStrongSignalStrategy,
    }

    @classmethod
    def create(cls, strategy_name: str, config: dict[str, Any]) -> type[StrategyRuntime]:
        name = str(strategy_name or "ema_crossover").strip().lower()
        try:
            return cls._registry[name]
        except KeyError as exc:
            available = ", ".join(sorted(cls._registry))
            raise ValueError(f"Unsupported strategy '{name}'. Available strategies: {available}") from exc

    @classmethod
    def register(cls, strategy_name: str, runtime: type[StrategyRuntime]) -> None:
        cls._registry[str(strategy_name).strip().lower()] = runtime

from __future__ import annotations

from config.models import StrategyConfig


def default_config() -> StrategyConfig:
    return StrategyConfig.load({"strategy_type": "ema_crossover"})

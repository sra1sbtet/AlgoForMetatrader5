from __future__ import annotations

from typing import Any

import pandas as pd

from strategies.ema_crossover.data import EMASettings


def calculate_signals(candles: list[dict[str, Any]] | pd.DataFrame, config: dict[str, Any]) -> pd.DataFrame:
    data = candles.copy() if isinstance(candles, pd.DataFrame) else pd.DataFrame(candles)
    if data.empty:
        return data
    settings = EMASettings.from_config(config)
    fast, slow = settings.fast, settings.slow
    data["fast"] = data["close"].ewm(span=fast, adjust=False).mean()
    data["slow"] = data["close"].ewm(span=slow, adjust=False).mean()
    data["ema_buy"] = (data["fast"] > data["slow"]) & (data["fast"].shift(1) <= data["slow"].shift(1))
    data["ema_sell"] = (data["fast"] < data["slow"]) & (data["fast"].shift(1) >= data["slow"].shift(1))
    return data

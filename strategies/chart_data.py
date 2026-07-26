from __future__ import annotations

from typing import Any

import pandas as pd

from strategies.ema_crossover.strategy import calculate_signals as calculate_ema_signals
from strategies.index_strong_signal import calculate_index_strong_signal, index_signal_pulses
from strategies.index_strong_signal.data import Settings
from strategies.strategy_config import StrategyConfig


BASE_CHART_COLUMNS = [
    "time",
    "source_time",
    "open",
    "high",
    "low",
    "close",
    "volume",
]

INDEX_STRONG_SIGNAL_COLUMNS = [
    "OrbHigh", "OrbLow", "first_high", "first_low", "pdh", "pdl",
    "ST3m", "ST5m", "upper", "lower", "buy_score", "sell_score",
    "histby", "histsl", "stngby", "stngsl",
]

EMA_STRATEGY_COLUMNS = [
    "fast",
    "slow",
    "ema_buy",
    "ema_sell",
]


def _calculate_chart_frame(candles: pd.DataFrame, config: StrategyConfig) -> pd.DataFrame:
    strategy_type = str(config.strategy_type or "ema_crossover").strip().lower()
    if strategy_type == "ema_crossover":
        return calculate_ema_signals(candles, config.to_runtime_dict())
    if strategy_type == "index_strong_signal":
        settings = Settings.for_strategy(config)
        data = calculate_index_strong_signal(candles, settings=settings)
        return index_signal_pulses(data, settings)
    return calculate_ema_signals(candles, config.to_runtime_dict())


def _flag(row: pd.Series, key: str) -> bool:
    value = row.get(key, False)
    return False if pd.isna(value) else bool(value)


def _chart_signal(row: pd.Series, previous_row: pd.Series | None, strategy_type: str) -> tuple[str | None, int | None]:
    if strategy_type == "ema_crossover":
        if _flag(row, "ema_buy"):
            return "BUY", None
        if _flag(row, "ema_sell"):
            return "SELL", None
        return None, None
    if strategy_type == "index_strong_signal":
        if _flag(row, "stng_buy"):
            return "BUY", int(row.get("buy_score", 0) or 0)
        if _flag(row, "stng_sell"):
            return "SELL", int(row.get("sell_score", 0) or 0)
        return None, None
    previous_buy = _flag(previous_row, "stngby") if previous_row is not None else False
    previous_sell = _flag(previous_row, "stngsl") if previous_row is not None else False
    if _flag(row, "stngby") and not previous_buy:
        return "BUY", int(row.get("buy_score", 0) or 0)
    if _flag(row, "stngsl") and not previous_sell:
        return "SELL", int(row.get("sell_score", 0) or 0)
    return None, None


def _json_value(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        return value.item()
    return value


def build_strategy_chart_rows(candles: pd.DataFrame, config: StrategyConfig) -> list[dict[str, Any]]:
    """Return compact calculated rows for the strategy-pane canvas chart."""
    if candles.empty:
        return []

    strategy_type = str(config.strategy_type or "ema_crossover").strip().lower()
    data = _calculate_chart_frame(candles, config)
    if data.empty:
        return []

    if "source_time" not in data.columns:
        data = data.copy()
        index_values = pd.Series(data.index, index=data.index)
        if isinstance(data.index, pd.DatetimeIndex):
            data["source_time"] = index_values.dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            data["source_time"] = index_values.astype(str)
    if "time" not in data.columns:
        data = data.copy()
        data["time"] = data["source_time"]

    columns = list(BASE_CHART_COLUMNS)
    if strategy_type == "ema_crossover":
        columns.extend(EMA_STRATEGY_COLUMNS)
    elif strategy_type == "index_strong_signal":
        columns.extend(INDEX_STRONG_SIGNAL_COLUMNS)
    available_columns = [column for column in columns if column in data.columns]

    rows: list[dict[str, Any]] = []
    previous_row: pd.Series | None = None
    for index, row in data[available_columns].iterrows():
        source_row = data.loc[index]
        item = {column: _json_value(row.get(column)) for column in available_columns}
        signal, score = _chart_signal(source_row, previous_row, strategy_type)
        item["chart_signal"] = signal
        item["chart_signal_score"] = score
        if strategy_type == "index_strong_signal" and signal:
            item["chart_signal_label"] = "SB" if signal == "BUY" else "SS"
        rows.append(item)
        previous_row = source_row
    return rows

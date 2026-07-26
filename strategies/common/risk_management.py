from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from config.models import RiskConfig, RiskRule


@dataclass(frozen=True)
class RiskPlan:
    quantity: float
    sl_distance: float | None = None
    tp_distance: float | None = None
    sl_price: float | None = None
    tp_price: float | None = None
    sl_label: str | None = None
    tp_label: str | None = None
    exit_signal: bool = False
    exit_reason: str | None = None
    quantity_source: str = "manual"


def _rule_parts(rule: dict[str, Any] | RiskRule) -> tuple[str, float]:
    if isinstance(rule, RiskRule):
        return rule.type.lower(), float(rule.value or 0)
    return str(rule.get("type", "none")).lower(), float(rule.get("value", 0) or 0)


def _entry_reference(row: pd.Series) -> float:
    high = _positive_float(row.get("high"))
    low = _positive_float(row.get("low"))
    if high is not None and low is not None:
        return (high + low) / 2.0
    return float(row.get("close", 0) or 0)


def _distance_from_rule(
    rule: dict[str, Any] | RiskRule,
    price: float,
    *,
    signal: str | None = None,
    row: pd.Series | None = None,
    sl_distance: float | None = None,
    target: str = "stop",
) -> tuple[float | None, str | None, float | None]:
    rule_type, value = _rule_parts(rule)
    side = str(signal or "").upper()
    if rule_type == "psar":
        psar_value = _positive_float(row.get("psar") if row is not None else None)
        if psar_value is None:
            return None, None, None
        distance = abs(price - psar_value)
        if distance <= 0:
            return None, None, None
        return distance, f"PSAR {psar_value:.5f} ({distance:.5f})", psar_value
    if rule_type == "risk_reward":
        if value > 0 and sl_distance:
            distance = sl_distance * value
            target_price = None
            if side == "BUY":
                target_price = price + distance
            elif side == "SELL":
                target_price = price - distance
            return distance, f"{value:g}:1 R:R ({distance:.5f})", target_price
        return None, None, None
    if value <= 0:
        return None, None, None
    if rule_type == "fixed":
        distance = abs(price - value)
        if distance <= 0:
            return None, None, None
        return distance, f"price {value:.5f} ({distance:.5f})", value
    if rule_type == "percent":
        distance = price * value / 100.0
        target_price = None
        if side == "BUY":
            target_price = price + distance if target == "target" else price - distance
        elif side == "SELL":
            target_price = price - distance if target == "target" else price + distance
        return distance, f"{value:g}% ({distance:.5f})", target_price
    return None, None, None


def _positive_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _strategy_quantity(row: pd.Series) -> float | None:
    for key in ("strategy_quantity", "order_quantity", "calculated_quantity", "lot_size"):
        if key in row:
            quantity = _positive_float(row.get(key))
            if quantity is not None:
                return quantity
    return None


def _money_to_risk(config: dict[str, Any] | RiskConfig) -> float | None:
    if isinstance(config, RiskConfig):
        return _positive_float(config.money_to_risk_per_trade)
    return _positive_float(config.get("money_to_risk_per_trade"))


def _risk_quantity(money_to_risk: float | None, sl_distance: float | None) -> float | None:
    if money_to_risk is None or sl_distance is None or sl_distance <= 0:
        return None
    return money_to_risk / sl_distance


def calculate_risk_plan(
    signal: str | None,
    row: pd.Series,
    config: dict[str, Any] | RiskConfig,
    *,
    current_position: str | None = None,
    manual_quantity: float | None = None,
) -> RiskPlan:
    """Calculate quantity, SL/TP distances, and optional exit reason."""
    price = _entry_reference(row)
    manual_fallback = _positive_float(manual_quantity)
    if isinstance(config, RiskConfig):
        configured_quantity = _positive_float(config.quantity) or 0.01
        stop_loss = config.stop_loss
        take_profit = config.take_profit
    else:
        configured_quantity = _positive_float(config.get("quantity", config.get("volume", 0.01))) or 0.01
        stop_loss = config.get("stop_loss") or {"type": "none", "value": 0}
        take_profit = config.get("take_profit") or {"type": "none", "value": 0}
    sl_distance, sl_label, sl_price = _distance_from_rule(stop_loss, price, signal=signal, row=row)
    tp_distance, tp_label, tp_price = _distance_from_rule(
        take_profit,
        price,
        signal=signal,
        row=row,
        sl_distance=sl_distance,
        target="target",
    )
    risk_quantity = _risk_quantity(_money_to_risk(config), sl_distance) if signal else None
    strategy_quantity = _strategy_quantity(row) if signal else None
    quantity = strategy_quantity or risk_quantity or manual_fallback or configured_quantity
    if strategy_quantity:
        quantity_source = "strategy"
    elif risk_quantity:
        quantity_source = "risk_money"
    elif manual_fallback:
        quantity_source = "manual"
    else:
        quantity_source = "configured"

    exit_signal = False
    exit_reason = None
    if current_position == "BUY" and signal == "SELL":
        exit_signal = True
        exit_reason = "Opposite SELL signal"
    elif current_position == "SELL" and signal == "BUY":
        exit_signal = True
        exit_reason = "Opposite BUY signal"

    return RiskPlan(
        quantity=quantity,
        sl_distance=sl_distance,
        tp_distance=tp_distance,
        sl_price=sl_price,
        tp_price=tp_price,
        sl_label=sl_label,
        tp_label=tp_label,
        exit_signal=exit_signal,
        exit_reason=exit_reason,
        quantity_source=quantity_source,
    )

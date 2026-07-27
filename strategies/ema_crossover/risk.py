"""EMA-specific entry point for shared risk planning."""
from __future__ import annotations

from typing import Any

import pandas as pd

from strategies.common.risk_management import RiskPlan, calculate_risk_plan


def calculate_ema_risk_plan(
    signal: str | None,
    row: pd.Series,
    config: dict[str, Any],
    *,
    current_position: str | None = None,
    manual_quantity: float | None = None,
) -> RiskPlan:
    return calculate_risk_plan(
        signal,
        row,
        config,
        current_position=current_position,
        manual_quantity=manual_quantity,
    )

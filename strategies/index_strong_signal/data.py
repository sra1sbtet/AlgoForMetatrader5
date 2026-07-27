"""Data structures and defaults for the IndexStrongSignal Pine port."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import time
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class Profile:
    normal: str
    orb30: str
    first: str
    after_first: str
    strong: str
    close: time


PINE_PROFILES = {
    "NIFTY": Profile("0921-1515", "0915-0945", "0915-0918", "0918-0945", "0945-1515", time(15, 30)),
    "BANKNIFTY": Profile("0921-1515", "0915-0945", "0915-0918", "0918-0945", "0945-1515", time(15, 30)),
    "NASDAQ": Profile("0936-1545", "0930-1000", "0930-0933", "0933-1000", "1000-1545", time(16)),
    "DOWJONES": Profile("0936-1545", "0930-1000", "0930-0933", "0933-1000", "1000-1345", time(16)),
    "DAX": Profile("0906-1715", "0900-0930", "0900-0903", "0903-0930", "0930-1715", time(17)),
    "NIKKEI": Profile("0921-1515", "0900-0930", "0900-0903", "0903-0930", "0930-1515", time(15, 30)),
}


@dataclass(frozen=True)
class Settings:
    profile: Profile
    multiplier: float = 1.0
    macd_value: float = 1.0
    macd_hist: float = 1.0
    rr: float = 1.5
    close_before: int = 6
    max_trades: int = 4
    gap_minutes: int = 16
    timeout_minutes: int = 90
    money_risk: float = 20.0
    lot_step: float = 0.01
    min_lot: float = 0.01
    max_lot: float = 0.5
    cash_per_point: float = 1.0

    @classmethod
    def for_exchange(cls, exchange: Any) -> "Settings":
        """Return Pine defaults for direct comparison with MT5 source_time."""
        if hasattr(exchange, "normal_session"):
            return cls(Profile(
                str(exchange.normal_session),
                str(exchange.orb30_session),
                str(exchange.orb3_session),
                str(exchange.after_first_candle_session),
                str(exchange.strong_session),
                time(int(exchange.market_close_hour), int(exchange.market_close_minute)),
            ))
        return cls(PINE_PROFILES.get(str(exchange).upper(), PINE_PROFILES["NIFTY"]))

    @classmethod
    def for_strategy(cls, config: Any) -> "Settings":
        """Use shared strategy settings where they match the Pine inputs."""
        base = cls.for_exchange(config.exchange)
        momentum = config.momentum
        risk = config.risk
        return replace(
            base,
            multiplier=float(momentum.source_multiplier),
            macd_value=float(momentum.macd_limit_value),
            macd_hist=float(momentum.macd_histogram_limit_value),
            rr=float(risk.strong_risk_reward_add),
            close_before=int(risk.minutes_before_market_close_exit),
            max_trades=int(risk.max_trades_per_day),
            gap_minutes=int(risk.lockout_after_close_minutes),
            timeout_minutes=int(risk.exit_after_entry_minutes),
            money_risk=float(risk.money_to_risk_per_trade),
            lot_step=float(config.quantity_config.lot_increment),
            min_lot=float(config.quantity_config.minimum_lot),
            max_lot=float(config.quantity_config.maximum_lot),
            cash_per_point=float(config.quantity_config.cash_per_point_per_lot),
        )


@dataclass
class PositionState:
    side: str | None = None
    entry_time: pd.Timestamp | None = None
    last_exit: pd.Timestamp | None = None
    day: object | None = None
    count: int = 0
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    quantity: float | None = None

    def clear(self, now: pd.Timestamp) -> None:
        self.side = None
        self.entry_time = None
        self.entry = None
        self.stop = None
        self.target = None
        self.quantity = None
        self.last_exit = now


@dataclass(frozen=True)
class Entry:
    side: str
    entry: float
    stop: float
    target: float
    quantity: float


@dataclass(frozen=True)
class RiskEvent:
    entry: Entry | None = None
    exit_reason: str | None = None

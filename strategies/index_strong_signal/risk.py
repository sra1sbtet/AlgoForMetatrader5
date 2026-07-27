"""Pine-aligned position state and live runtime for IndexStrongSignal."""
from __future__ import annotations

from math import floor, isfinite
from typing import Any, Callable
import zlib

import pandas as pd

from strategies.index_strong_signal.data import Entry, PositionState, RiskEvent, Settings
from strategies.index_strong_signal.strategy import calculate_index_strong_signal
from strategies.indicators import fetch_ohlcv
from strategies.strategy_config import StrategyConfig


def _flag(row: pd.Series, name: str) -> bool:
    value = row.get(name, False)
    return False if pd.isna(value) else bool(value)


class IndexStrongSignalRiskManager:
    """Replicate the Pine risk-management block one candle at a time."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.state = PositionState()

    def _reset_day(self, now: pd.Timestamp) -> None:
        if self.state.day != now.date():
            self.state.day = now.date()
            self.state.count = 0
            self.state.last_exit = None
            self.state.side = None
            self.state.entry_time = None
            self.state.entry = None
            self.state.stop = None
            self.state.target = None
            self.state.quantity = None

    def _entry(self, row: pd.Series, now: pd.Timestamp) -> Entry | None:
        state = self.state
        if state.side or state.count >= self.settings.max_trades:
            return None
        if state.last_exit is not None and now < state.last_exit + pd.Timedelta(minutes=self.settings.gap_minutes):
            return None

        is_long = _flag(row, "stngby")
        is_short = _flag(row, "stngsl")
        if not (is_long or is_short):
            return None

        # Pine's else-if gives long precedence when both conditions are true.
        side = "BUY" if is_long else "SELL"
        entry = (float(row.prvsrc) + float(row.upper if is_long else row.lower)) / 2
        stop = float(row.ST5m)
        risk = abs(entry - stop)
        quantity = floor((self.settings.money_risk / (risk * self.settings.cash_per_point)) / self.settings.lot_step) * self.settings.lot_step if risk else 0
        if not (
            isfinite(entry)
            and isfinite(stop)
            and quantity >= self.settings.min_lot
            and (stop < entry if is_long else stop > entry)
        ):
            return None

        quantity = min(quantity, self.settings.max_lot)
        target = entry + risk * self.settings.rr if is_long else entry - risk * self.settings.rr
        state.side = side
        state.entry_time = now
        state.entry = entry
        state.stop = stop
        state.target = target
        state.quantity = quantity
        state.count += 1
        return Entry(side, entry, stop, target, quantity)

    def time_exit_reason(self, now: pd.Timestamp) -> str | None:
        """Return a Pine-configured clock exit independently of candle changes."""
        state = self.state
        if not state.side:
            return None
        if state.entry_time is not None and now >= state.entry_time + pd.Timedelta(minutes=self.settings.timeout_minutes):
            return "Entry timeout"
        minutes_to_close = self.settings.profile.close.hour * 60 + self.settings.profile.close.minute - now.hour * 60 - now.minute
        if 0 <= minutes_to_close <= self.settings.close_before:
            return "Market-close exit"
        return None

    def _exit_reason(self, row: pd.Series, now: pd.Timestamp) -> str | None:
        state = self.state
        if not state.side:
            return None

        previous_close = float(row.prvsrc)
        stop_hit = bool(state.stop is not None) and (
            (state.side == "BUY" and previous_close <= state.stop)
            or (state.side == "SELL" and previous_close >= state.stop)
        )
        target_hit = bool(state.target is not None) and (
            (state.side == "BUY" and not stop_hit and float(row.high) >= state.target)
            or (state.side == "SELL" and not stop_hit and float(row.low) <= state.target)
        )
        if stop_hit:
            return "Stop loss"
        if target_hit:
            return "Target"
        return self.time_exit_reason(now)

    def process_bar(self, row: pd.Series, now: pd.Timestamp, *, clear_on_exit: bool = True) -> RiskEvent:
        """Exit first and never open a replacement trade on the same candle."""
        self._reset_day(now)
        exit_reason = self._exit_reason(row, now)
        if exit_reason and clear_on_exit:
            self.state.clear(now)
        if exit_reason:
            return RiskEvent(exit_reason=exit_reason)
        return RiskEvent(entry=self._entry(row, now))


def index_signal_pulses(data: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Add Pine-style one-candle entry/exit pulses for the chart."""
    out = data.copy()
    manager = IndexStrongSignalRiskManager(settings)
    buys: list[bool] = []
    sells: list[bool] = []
    exits: list[bool] = []
    for now, row in out.iterrows():
        event = manager.process_bar(row, pd.Timestamp(now))
        buys.append(bool(event.entry and event.entry.side == "BUY"))
        sells.append(bool(event.entry and event.entry.side == "SELL"))
        exits.append(event.exit_reason is not None)
    out["stng_buy"] = buys
    out["stng_sell"] = sells
    out["stng_exit"] = exits
    return out


class IndexStrongSignalStrategy:
    """Live adapter that uses the same technical and risk components as the chart."""

    def __init__(self, mt5_service, config: dict[str, Any], logger: Callable[..., None]) -> None:
        self.mt5 = mt5_service
        self.strategy_config = StrategyConfig.load(config)
        self.config = self.strategy_config.to_runtime_dict()
        identity = "|".join(
            (
                self.strategy_config.index_name,
                self.strategy_config.symbol,
                self.strategy_config.timeframe,
                f"{self.strategy_config.volume:g}",
            )
        )
        self.magic = 27_000_000 + zlib.crc32(identity.encode("utf-8")) % 999_999
        self.settings = Settings.for_strategy(self.strategy_config)
        self.log = logger
        self.risk = IndexStrongSignalRiskManager(self.settings)
        self.last_bar: str | None = None
        self.error: str | None = None

    def _live_positions(self) -> list[dict[str, Any]]:
        """Return only positions opened by this strategy instance."""
        result = self.mt5.positions(self.config["symbol"])
        if not result.ok:
            self.log(f"Position lookup failed: {result.message}")
            return []
        return [
            position
            for position in (result.data or [])
            if int(position.get("magic", 0) or 0) == self.magic
        ]

    def _sync_live_position(self, positions: list[dict[str, Any]], now: pd.Timestamp) -> None:
        """Recover Pine state from MT5, including after a process restart."""
        state = self.risk.state
        if not positions:
            if state.side:
                state.clear(now)
            return

        position = min(positions, key=lambda item: int(item.get("time", 0) or 0))
        position_time = pd.to_datetime(position.get("time"), unit="s", errors="coerce")
        if pd.isna(position_time):
            position_time = now
        state.side = "BUY" if int(position.get("type", 0)) == 0 else "SELL"
        state.entry_time = pd.Timestamp(position_time)
        state.entry = float(position.get("price_open", 0.0) or 0.0)
        state.stop = float(position.get("sl", 0.0) or 0.0) or None
        state.target = float(position.get("tp", 0.0) or 0.0) or None
        state.quantity = sum(float(item.get("volume", 0.0) or 0.0) for item in positions)
        state.day = now.date()
        state.count = max(1, state.count)

    def _close_live_positions(self, positions: list[dict[str, Any]], reason: str, now: pd.Timestamp, source_time: str) -> bool:
        """Close every matching strategy position and retain state on failure."""
        if not positions:
            self.risk.state.clear(now)
            return True
        failures: list[str] = []
        for position in positions:
            ticket = int(position["ticket"])
            result = self.mt5.close_position(ticket)
            self.log(f"IndexStrongSignal close #{ticket} ({reason}): {result.message}", source_time=source_time)
            if not result.ok:
                failures.append(str(ticket))
        if failures:
            self.log(f"Position close failed; will retry tickets: {', '.join(failures)}", source_time=source_time)
            return False
        self.risk.state.clear(now)
        return True

    def step(self) -> str | None:
        trade_enabled = bool(self.config.get("trade_enabled", False))
        live_positions: list[dict[str, Any]] = []
        if trade_enabled:
            live_positions = self._live_positions()
            tick = self.mt5.symbol_tick(self.config["symbol"])
            if tick.ok and isinstance(tick.data, dict) and tick.data.get("source_time"):
                clock_text = str(tick.data["source_time"])
                clock_now = pd.Timestamp(clock_text)
                self._sync_live_position(live_positions, clock_now)
                time_exit = self.risk.time_exit_reason(clock_now)
                if time_exit:
                    self.log(f"IndexStrongSignal exit: {time_exit}", source_time=clock_text)
                    self._close_live_positions(live_positions, time_exit, clock_now, clock_text)
                    return None

        result, ohlcv = fetch_ohlcv(self.mt5, self.strategy_config.to_candle_request())
        if not result.ok:
            if result.message != self.error:
                self.log(result.message)
                self.error = result.message
            return None
        self.error = None
        if len(ohlcv) < 180:
            self.log("Waiting for at least 180 MT5 candles")
            return None

        data = calculate_index_strong_signal(ohlcv, settings=self.settings)
        row = data.iloc[-1]
        now = pd.Timestamp(data.index[-1])
        bar = str(row.get("source_time") or now)

        if trade_enabled:
            # Keep technical exits aligned with the actual MT5 position. This
            # also supplies a candle-clock fallback if no current tick exists.
            self._sync_live_position(live_positions, now)

        if bar == self.last_bar:
            return None
        self.last_bar = bar

        event = self.risk.process_bar(row, now, clear_on_exit=not trade_enabled)
        if event.exit_reason:
            self.log(f"IndexStrongSignal exit: {event.exit_reason}", source_time=bar)
            if trade_enabled:
                self._close_live_positions(live_positions, event.exit_reason, now, bar)
            return None
        plan = event.entry
        if plan is None:
            return None

        self.log(
            f"IndexStrongSignal {plan.side}: entry {plan.entry:.5f} | "
            f"SL {plan.stop:.5f} | TP {plan.target:.5f} | qty {plan.quantity:g}",
            source_time=bar,
        )
        recorder = self.config.get("signal_recorder")
        if callable(recorder):
            recorder(self.config["symbol"], self.config["timeframe"], plan.side, plan.entry, signal_time=bar)
        if not trade_enabled:
            self.log("Paper mode: no live order sent", source_time=bar)
            return plan.side

        order = self.mt5.market_order(
            self.config["symbol"],
            plan.side,
            plan.quantity,
            magic=self.magic,
            comment="algo_system index strong",
            sl_price=plan.stop,
            tp_price=plan.target,
        )
        self.log(f"Order: {order.message}", source_time=bar)
        if not order.ok:
            self.risk.state.clear(now)
            return None
        order_recorder = self.config.get("order_recorder")
        if callable(order_recorder):
            order_recorder(
                symbol=self.config["symbol"],
                order_type=plan.side,
                volume=plan.quantity,
                ticket=order.data.get("order") if isinstance(order.data, dict) else None,
                status=str(order.data.get("retcode")) if isinstance(order.data, dict) else "OK",
                comment=order.message,
                order_time=bar,
            )
        return plan.side

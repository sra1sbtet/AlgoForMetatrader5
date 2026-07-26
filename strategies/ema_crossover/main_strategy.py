from __future__ import annotations

from typing import Any, Callable

from strategies.indicators import CandleRequest, fetch_ohlcv
from strategies.psar_stoploss import psar_stoploss
from strategies.ema_crossover.risk import calculate_ema_risk_plan
from strategies.ema_crossover.strategy import calculate_signals

try:
    import pandas as pd
except ImportError:  # pragma: no cover - depends on local setup
    pd = None


def _strategy_clock_time(value: str | None, session_timezone: str | None) -> str | None:
    if not value:
        return None
    timezone_label = str(session_timezone or "MT5").strip()
    if timezone_label.upper() in {"", "MT5", "SOURCE", "BROKER", "SERVER"}:
        return value
    timestamp = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(timestamp):
        return value
    return timestamp.tz_convert(timezone_label).strftime("%Y-%m-%d %H:%M:%S")


class EMACrossoverStrategy:
    def __init__(self, mt5_service, config: dict[str, Any], logger: Callable[..., None]) -> None:
        self.mt5 = mt5_service
        self.config = config
        self.log = logger
        self.last_candle_time = None
        self.disabled = False
        self.last_step_error = None
        self.session_logged = False

    def step(self) -> str | None:
        if self.disabled:
            return None

        if pd is None:
            self.log("pandas package is not installed")
            self.disabled = True
            return None

        symbol = self.config["symbol"]
        timeframe = self.config.get("timeframe", "M1")
        fast = int(self.config.get("fast_ema", 9))
        slow = int(self.config.get("slow_ema", 21))
        volume = float(self.config.get("volume", 0.01))
        trade_enabled = bool(self.config.get("trade_enabled", False))
        signal_recorder = self.config.get("signal_recorder")
        order_recorder = self.config.get("order_recorder")
        stop_loss = self.config.get("stop_loss") or {"type": "none"}

        if fast >= slow:
            message = "Fast EMA must be lower than Slow EMA"
            if message != self.last_step_error:
                self.log(message)
                self.last_step_error = message
            return None

        request = CandleRequest(
            symbol=symbol,
            timeframe=timeframe,
            bars=max(80, slow + 5),
            session_start=self._config_time("session_start"),
            session_end=self._config_time("session_end"),
            session_timezone=self.config.get("session_timezone") or (self.config.get("session") or {}).get("timezone") or "MT5",
            weekdays_only=bool(self.config.get("weekdays_only", True)),
        )
        result, data = fetch_ohlcv(self.mt5, request)
        if not result.ok:
            if result.message != self.last_step_error:
                self.log(result.message)
                self.last_step_error = result.message
            return None
        self.last_step_error = None
        if not self.session_logged and request.session_start and request.session_end:
            self.log(
                f"Session filter: {request.session_start.strftime('%H:%M')} "
                f"to {request.session_end.strftime('%H:%M')} {request.session_timezone or 'MT5'} time"
            )
            self.session_logged = True

        if data.empty or len(data) < slow + 2:
            self.log("Waiting for enough candles")
            return None

        data = calculate_signals(data, self.config)
        if stop_loss.get("type") == "psar":
            data["psar"] = psar_stoploss(data)

        last_closed = data.iloc[-2]
        candle_time = str(last_closed.get("source_time") or last_closed["time"])
        if candle_time == self.last_candle_time:
            return None
        self.last_candle_time = candle_time

        signal = "BUY" if bool(last_closed["ema_buy"]) else "SELL" if bool(last_closed["ema_sell"]) else None

        if not signal:
            return None

        self.log(f"Signal: {signal}", source_time=candle_time)
        if callable(signal_recorder):
            signal_recorder(
                symbol,
                timeframe,
                signal,
                float(last_closed["close"]),
                signal_time=candle_time,
            )

        if trade_enabled:
            risk_plan = calculate_ema_risk_plan(
                signal,
                last_closed,
                self.config,
                manual_quantity=volume,
            )

            if risk_plan.sl_label or risk_plan.tp_label:
                self.log(f"Risk: qty {risk_plan.quantity:g} ({risk_plan.quantity_source}) | SL {risk_plan.sl_label or 'none'} | TP {risk_plan.tp_label or 'none'}", source_time=candle_time)

            order = self.mt5.market_order(
                symbol,
                signal,
                risk_plan.quantity,
                comment="algo_system ema",
                sl_distance=risk_plan.sl_distance,
                tp_distance=risk_plan.tp_distance,
                sl_price=risk_plan.sl_price,
                tp_price=risk_plan.tp_price,
            )
            order_source_time = (
                order.data.get("source_time")
                if isinstance(order.data, dict)
                else None
            )
            session_timezone = request.session_timezone
            order_clock_time = _strategy_clock_time(order_source_time, session_timezone)
            self.log(f"Order: {order.message}", source_time=order_clock_time or candle_time)
            if isinstance(order.data, dict) and order.data.get("protection_error"):
                self.log(f"SL/TP warning: {order.data['protection_error']}", source_time=order_clock_time or candle_time)
            if order.ok and callable(order_recorder):
                order_recorder(
                    symbol=symbol,
                    order_type=signal,
                    volume=risk_plan.quantity,
                    ticket=order.data.get("order") if isinstance(order.data, dict) else None,
                    status=str(order.data.get("retcode")) if isinstance(order.data, dict) else "OK",
                    comment=order.message,
                    order_time=order_clock_time,
                )
        else:
            self.log("Paper mode: no live order sent", source_time=candle_time)
        return signal

    def _config_time(self, key: str):
        value = self.config.get(key)
        if not value:
            return None
        if hasattr(value, "hour") and hasattr(value, "minute"):
            return value
        text = str(value).strip()
        if not text:
            return None
        if ":" not in text:
            text = text.zfill(4)
            text = f"{text[:2]}:{text[2:]}"
        hour, minute = text.split(":", 1)
        return pd.Timestamp(year=2000, month=1, day=1, hour=int(hour), minute=int(minute)).time()


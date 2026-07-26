from __future__ import annotations

import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

try:
    import pandas as pd
except ImportError:  # pragma: no cover - depends on local setup
    pd = None

try:
    import MetaTrader5 as mt5
except ImportError:  # pragma: no cover - depends on local MT5 install
    mt5 = None


TIMEFRAMES = {
    "M1": 1,
    "M3": 3,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D1": 1440,
}
@dataclass
class MT5Result:
    ok: bool
    message: str
    data: Any = None


class MT5Service:
    """Small MT5 adapter inspired by OpenAlgo's broker boundary."""

    def __init__(self) -> None:
        self._connected = False
        self._login: str | None = None
        self._password: str | None = None
        self._server: str | None = None

    @property
    def available(self) -> bool:
        return mt5 is not None

    def connect(
        self,
        login: str | int | None = None,
        password: str | None = None,
        server: str | None = None,
    ) -> MT5Result:
        if mt5 is None:
            return MT5Result(False, "MetaTrader5 package is not installed")

        # Always shut down first so we don't reuse a stale session from
        # a previously logged-in account.
        if mt5.terminal_info() is not None:
            mt5.shutdown()
            self._connected = False

        path = os.getenv("MT5_PATH") or None
        initialized = mt5.initialize(path=path) if path else mt5.initialize()
        if not initialized:
            return MT5Result(False, self._last_error("MT5 initialize failed"))

        login = login or os.getenv("MT5_LOGIN")
        password = password or os.getenv("MT5_PASSWORD")
        server = server or os.getenv("MT5_SERVER")

        if login and password and server:
            try:
                login_number = int(login)
            except (TypeError, ValueError):
                mt5.shutdown()
                self._connected = False
                return MT5Result(False, "MT5 login must be a number")

            authorized = mt5.login(login_number, password=str(password), server=str(server))
            if not authorized:
                mt5.shutdown()
                self._connected = False
                return MT5Result(False, self._last_error("MT5 login failed"))

            # Save credentials so _ensure_ready() can restore this session if needed.
            self._login = str(login)
            self._password = str(password)
            self._server = str(server)
        else:
            # No explicit credentials — piggyback on the terminal's active session.
            # Clear stored creds so _ensure_ready() also uses the active session.
            self._login = None
            self._password = None
            self._server = None

        self._connected = True
        return MT5Result(True, "Connected to MT5", self.account_info())

    def disconnect(self) -> MT5Result:
        if mt5 is None:
            return MT5Result(False, "MetaTrader5 package is not installed")

        try:
            mt5.shutdown()
        finally:
            self._connected = False

        return MT5Result(True, "Disconnected from MT5")

    def status(self) -> dict[str, Any]:
        connected = mt5 is not None and mt5.terminal_info() is not None
        return {
            "package_available": self.available,
            "connected": connected,
            "account": self.account_info() if connected else None,
            "terminal": self.terminal_info() if connected else None,
        }

    def account_info(self) -> dict[str, Any] | None:
        if mt5 is None:
            return None
        info = mt5.account_info()
        return info._asdict() if info else None

    def terminal_info(self) -> dict[str, Any] | None:
        if mt5 is None:
            return None
        info = mt5.terminal_info()
        return info._asdict() if info else None

    def symbol_tick(self, symbol: str) -> MT5Result:
        symbol = symbol.strip()
        ready = self._ensure_ready(symbol)
        if not ready.ok:
            return ready
        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return MT5Result(False, self._last_error(f"No tick for {symbol}"))
        data = tick._asdict()
        tick_time = datetime.fromtimestamp(data["time"], timezone.utc)
        data["source_time"] = tick_time.strftime("%Y-%m-%d %H:%M:%S")
        data["time_iso"] = tick_time.isoformat()
        return MT5Result(True, "Tick received", data)

    def candles(self, symbol: str, timeframe: str = "M1", bars: int = 120) -> MT5Result:
        if pd is None:
            return MT5Result(False, "pandas package is not installed")

        symbol = symbol.strip()
        timeframe = timeframe.strip().upper()

        ready = self._ensure_ready(symbol)
        if not ready.ok:
            return ready

        tf = self._timeframe_value(timeframe)
        if tf is None:
            return MT5Result(False, f"Unsupported timeframe: {timeframe}")

        rates = mt5.copy_rates_from_pos(symbol, tf, 0, max(10, min(int(bars), 5000)))
        if rates is None:
            return MT5Result(False, self._last_error(f"No candles for {symbol}"))

        df = pd.DataFrame(rates)
        if df.empty:
            return MT5Result(False, f"No candle data returned for {symbol}")
        df["time_epoch"] = df["time"].astype("int64")
        source_times = pd.to_datetime(df["time_epoch"], unit="s")
        utc_times = pd.to_datetime(df["time_epoch"], unit="s", utc=True)
        df["source_time"] = source_times.dt.strftime("%Y-%m-%d %H:%M:%S")
        df["time_utc"] = utc_times.dt.strftime("%Y-%m-%d %H:%M:%S%z")
        df["time"] = df["source_time"]
        return MT5Result(True, "Candles received", df.to_dict("records"))

    def positions(self, symbol: str | None = None) -> MT5Result:
        ready = self._ensure_connected()
        if not ready.ok:
            return ready
        symbol = symbol.strip() if symbol else None
        positions = mt5.positions_get(symbol=symbol) if symbol else mt5.positions_get()
        if positions is None:
            return MT5Result(False, self._last_error("Could not read positions"))
        return MT5Result(True, "Positions received", [p._asdict() for p in positions])

    def orders(self) -> MT5Result:
        ready = self._ensure_connected()
        if not ready.ok:
            return ready
        orders = mt5.orders_get()
        if orders is None:
            return MT5Result(False, self._last_error("Could not read orders"))
        # orders_get() is separate from positions_get(), but explicitly keep only
        # MT5 pending-order types so this feed can never contain market deals or
        # close-by records returned by a broker/terminal implementation.
        pending_types = {
            mt5.ORDER_TYPE_BUY_LIMIT,
            mt5.ORDER_TYPE_SELL_LIMIT,
            mt5.ORDER_TYPE_BUY_STOP,
            mt5.ORDER_TYPE_SELL_STOP,
            mt5.ORDER_TYPE_BUY_STOP_LIMIT,
            mt5.ORDER_TYPE_SELL_STOP_LIMIT,
        }
        pending_orders = [order._asdict() for order in orders if order.type in pending_types]
        return MT5Result(True, "Pending orders received", pending_orders)

    def order_history(self, days: int = 30, limit: int = 100) -> MT5Result:
        """Return completed order history from the connected MT5 server."""
        ready = self._ensure_connected()
        if not ready.ok:
            return ready

        now = datetime.now(timezone.utc)
        start = now - timedelta(days=max(1, min(int(days), 3650)))
        # Some brokers expose MT5 history timestamps in server time while the
        # Python API compares them as UTC. Include the next day so today's
        # server-time orders are not omitted when the broker is ahead of UTC.
        end = now + timedelta(days=1)
        orders = mt5.history_orders_get(start, end)
        if orders is None:
            return MT5Result(False, self._last_error("Could not read MT5 order history"))

        order_types = {
            mt5.ORDER_TYPE_BUY: "BUY",
            mt5.ORDER_TYPE_SELL: "SELL",
            mt5.ORDER_TYPE_BUY_LIMIT: "BUY LIMIT",
            mt5.ORDER_TYPE_SELL_LIMIT: "SELL LIMIT",
            mt5.ORDER_TYPE_BUY_STOP: "BUY STOP",
            mt5.ORDER_TYPE_SELL_STOP: "SELL STOP",
            mt5.ORDER_TYPE_BUY_STOP_LIMIT: "BUY STOP LIMIT",
            mt5.ORDER_TYPE_SELL_STOP_LIMIT: "SELL STOP LIMIT",
            mt5.ORDER_TYPE_CLOSE_BY: "CLOSE BY",
        }
        order_states = {
            mt5.ORDER_STATE_STARTED: "Started",
            mt5.ORDER_STATE_PLACED: "Placed",
            mt5.ORDER_STATE_CANCELED: "Canceled",
            mt5.ORDER_STATE_PARTIAL: "Partially filled",
            mt5.ORDER_STATE_FILLED: "Filled",
            mt5.ORDER_STATE_REJECTED: "Rejected",
            mt5.ORDER_STATE_EXPIRED: "Expired",
            mt5.ORDER_STATE_REQUEST_ADD: "Adding",
            mt5.ORDER_STATE_REQUEST_MODIFY: "Modifying",
            mt5.ORDER_STATE_REQUEST_CANCEL: "Canceling",
        }

        normalized = []
        for order in orders:
            item = order._asdict()
            timestamp = item.get("time_done") or item.get("time_setup") or 0
            normalized.append(
                {
                    "order_time": datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds"),
                    "symbol": item.get("symbol", ""),
                    "order_type": order_types.get(item.get("type"), str(item.get("type", ""))),
                    "volume": item.get("volume_initial", 0.0),
                    "ticket": item.get("ticket"),
                    "status": order_states.get(item.get("state"), str(item.get("state", ""))),
                    "comment": item.get("comment", ""),
                }
            )

        normalized.sort(key=lambda item: item["order_time"], reverse=True)
        bounded_limit = max(1, min(int(limit), 500))
        return MT5Result(True, "MT5 order history received", normalized[:bounded_limit])

    def market_order(
        self,
        symbol: str,
        side: str,
        volume: float,
        deviation: int = 20,
        magic: int = 240615,
        comment: str = "algo_system",
        sl_distance: float | None = None,
        tp_distance: float | None = None,
        sl_price: float | None = None,
        tp_price: float | None = None,
    ) -> MT5Result:
        symbol = symbol.strip()
        side = side.upper()
        if not symbol:
            return MT5Result(False, "Symbol is required")
        if side not in {"BUY", "SELL"}:
            return MT5Result(False, "Side must be BUY or SELL")

        ready = self._ensure_ready(symbol)
        if not ready.ok:
            return ready
        volume, volume_warning = self._prepare_volume(symbol, volume)

        tick = mt5.symbol_info_tick(symbol)
        if tick is None:
            return MT5Result(False, self._last_error(f"No tick for {symbol}"))

        order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
        price = tick.ask if side == "BUY" else tick.bid

        # Callers may provide absolute protection prices, or distances that
        # are applied to the actual fetched entry price.
        request_sl_price = float(sl_price) if sl_price else 0.0
        if not request_sl_price and sl_distance:
            request_sl_price = price - sl_distance if side == "BUY" else price + sl_distance
        request_tp_price = float(tp_price) if tp_price else 0.0
        if not request_tp_price and tp_distance:
            request_tp_price = price + tp_distance if side == "BUY" else price - tp_distance
        request_sl_price, request_tp_price, protection_warnings = self._prepare_protection_prices_lenient(
            symbol,
            side,
            price,
            request_sl_price,
            request_tp_price,
        )

        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": price,
            "sl": request_sl_price,
            "tp": request_tp_price,
            "deviation": int(deviation),
            "magic": magic,
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._order_filling(symbol),
        }
        result, request, filling_attempts = self._send_order_with_filling_retry(symbol, request)
        if result is None:
            return MT5Result(False, self._last_error("order_send failed"))
        result_dict = result._asdict()
        tick_time = getattr(tick, "time", None)
        if tick_time:
            result_dict["source_time"] = datetime.fromtimestamp(tick_time, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        ok = self._is_trade_success(result.retcode)
        result_dict["request"] = request
        result_dict["requested_sl"] = request_sl_price
        result_dict["requested_tp"] = request_tp_price
        result_dict["requested_volume"] = volume
        if filling_attempts:
            result_dict["filling_attempts"] = filling_attempts
        if volume_warning:
            result_dict["volume_warning"] = volume_warning
        if protection_warnings:
            result_dict["protection_warning"] = "; ".join(protection_warnings)
        if ok and (sl_price or tp_price) and not self._position_has_protection(
            symbol,
            sl_price,
            tp_price,
            result_dict.get("order") or result_dict.get("deal"),
        ):
            protection = self._apply_position_protection(
                symbol,
                sl_price,
                tp_price,
                result_dict.get("order") or result_dict.get("deal"),
            )
            result_dict["protection"] = protection.data
            if not protection.ok:
                result_dict["protection_error"] = protection.message
                message = f"{result.comment or 'Order placed'}; SL/TP update failed: {protection.message}"
                return MT5Result(True, message, result_dict)
        message = self._order_message(result.comment or ("Order placed" if ok else "Order rejected"), volume_warning, protection_warnings)
        return MT5Result(ok, message, result_dict)

    def place_manual_order(
        self,
        symbol: str,
        side: str,
        volume: float,
        order_class: str = "market",
        price: float | None = None,
        stop_price: float | None = None,
        sl: float | None = None,
        tp: float | None = None,
        tp_risk_reward: float | None = None,
        deviation: int = 20,
        magic: int = 240615,
        comment: str = "algo_system manual",
    ) -> MT5Result:
        """Place a manual order from the dashboard.

        order_class: "market" (immediate fill), "limit" (Buy/Sell Limit),
        "stop" (Buy/Sell Stop), or "stop_limit" (Buy/Sell Stop Limit).
        For stop_limit, `stop_price` is the trigger price and `price` is
        the limit price the pending order is placed at once triggered.
        sl/tp are absolute prices. tp_risk_reward, if given instead of tp,
        is a ratio applied to the SL distance from the entry price (live
        tick for market orders, the given price otherwise) — requires sl
        to be set.
        """
        symbol = symbol.strip()
        side = side.upper()
        order_class = order_class.strip().lower()
        if not symbol:
            return MT5Result(False, "Symbol is required")
        if side not in {"BUY", "SELL"}:
            return MT5Result(False, "Side must be BUY or SELL")
        if order_class not in {"market", "limit", "stop", "stop_limit"}:
            return MT5Result(False, "Order type must be market, limit, stop, or stop_limit")
        if order_class != "market" and (price is None or price <= 0):
            return MT5Result(False, f"A valid price is required for {order_class} orders")
        if order_class == "stop_limit" and (stop_price is None or stop_price <= 0):
            return MT5Result(False, "A valid stop price is required for stop_limit orders")
        if tp_risk_reward is not None and not sl:
            return MT5Result(False, "Risk:Reward target requires a stop loss price")

        ready = self._ensure_ready(symbol)
        if not ready.ok:
            return ready
        volume, volume_warning = self._prepare_volume(symbol, volume)

        stoplimit_price = None
        if order_class == "market":
            tick = mt5.symbol_info_tick(symbol)
            if tick is None:
                return MT5Result(False, self._last_error(f"No tick for {symbol}"))
            action = mt5.TRADE_ACTION_DEAL
            order_type = mt5.ORDER_TYPE_BUY if side == "BUY" else mt5.ORDER_TYPE_SELL
            entry_price = tick.ask if side == "BUY" else tick.bid
        else:
            action = mt5.TRADE_ACTION_PENDING
            entry_price = float(price)
            if order_class == "limit":
                order_type = mt5.ORDER_TYPE_BUY_LIMIT if side == "BUY" else mt5.ORDER_TYPE_SELL_LIMIT
            elif order_class == "stop":
                order_type = mt5.ORDER_TYPE_BUY_STOP if side == "BUY" else mt5.ORDER_TYPE_SELL_STOP
            else:  # stop_limit
                order_type = mt5.ORDER_TYPE_BUY_STOP_LIMIT if side == "BUY" else mt5.ORDER_TYPE_SELL_STOP_LIMIT
                stoplimit_price = float(stop_price)

        sl_price = float(sl) if sl else 0.0

        tp_price = 0.0
        if tp_risk_reward is not None and sl:
            sl_distance = abs(entry_price - float(sl))
            ratio = float(tp_risk_reward)
            tp_price = entry_price + sl_distance * ratio if side == "BUY" else entry_price - sl_distance * ratio
        elif tp:
            tp_price = float(tp)
        sl_price, tp_price, protection_warnings = self._prepare_protection_prices_lenient(
            symbol,
            side,
            entry_price,
            sl_price,
            tp_price,
        )

        request = {
            "action": action,
            "symbol": symbol,
            "volume": volume,
            "type": order_type,
            "price": entry_price,
            "sl": sl_price,
            "tp": tp_price,
            "deviation": int(deviation),
            "magic": magic,
            "comment": comment,
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._order_filling(symbol),
        }
        if stoplimit_price is not None:
            request["stoplimit"] = stoplimit_price
        result, request, filling_attempts = self._send_order_with_filling_retry(symbol, request)
        if result is None:
            return MT5Result(False, self._last_error("order_send failed"))
        result_dict = result._asdict()
        if order_class == "market":
            tick_time = getattr(tick, "time", None)
            if tick_time:
                result_dict["source_time"] = datetime.fromtimestamp(tick_time, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        ok = self._is_trade_success(result.retcode)
        default_message = "Order placed" if order_class == "market" else f"{order_class.replace('_', ' ').title()} order placed"
        result_dict["request"] = request
        result_dict["requested_sl"] = sl_price
        result_dict["requested_tp"] = tp_price
        result_dict["requested_volume"] = volume
        if filling_attempts:
            result_dict["filling_attempts"] = filling_attempts
        if volume_warning:
            result_dict["volume_warning"] = volume_warning
        if protection_warnings:
            result_dict["protection_warning"] = "; ".join(protection_warnings)
        if ok and order_class == "market" and (sl_price or tp_price) and not self._position_has_protection(
            symbol,
            sl_price,
            tp_price,
            result_dict.get("order") or result_dict.get("deal"),
        ):
            protection = self._apply_position_protection(
                symbol,
                sl_price,
                tp_price,
                result_dict.get("order") or result_dict.get("deal"),
            )
            result_dict["protection"] = protection.data
            if not protection.ok:
                result_dict["protection_error"] = protection.message
                message = f"{result.comment or default_message}; SL/TP update failed: {protection.message}"
                return MT5Result(True, message, result_dict)
        if ok and order_class != "market" and (sl_price or tp_price):
            ticket = result_dict.get("order")
            if ticket and not self._order_has_protection(int(ticket), sl_price, tp_price):
                protection = self._apply_pending_order_protection(
                    int(ticket),
                    symbol,
                    entry_price,
                    stoplimit_price,
                    sl_price,
                    tp_price,
                )
                result_dict["protection"] = protection.data
                if not protection.ok:
                    result_dict["protection_error"] = protection.message
                    message = f"{result.comment or default_message}; pending SL/TP update failed: {protection.message}"
                    return MT5Result(True, message, result_dict)
        message = self._order_message(result.comment or (default_message if ok else "Order rejected"), volume_warning, protection_warnings)
        return MT5Result(ok, message, result_dict)

    def _position_has_protection(
        self,
        symbol: str,
        sl_price: float,
        tp_price: float,
        order_ticket: int | None = None,
    ) -> bool:
        position = self._latest_position(symbol, order_ticket)
        if position is None:
            return False
        digits = int(getattr(mt5.symbol_info(symbol), "digits", 5) or 5)
        tolerance = 10 ** -digits
        current_sl = float(getattr(position, "sl", 0.0) or 0.0)
        current_tp = float(getattr(position, "tp", 0.0) or 0.0)
        sl_ok = not sl_price or abs(current_sl - float(sl_price)) <= tolerance
        tp_ok = not tp_price or abs(current_tp - float(tp_price)) <= tolerance
        return sl_ok and tp_ok

    def _order_has_protection(self, ticket: int, sl_price: float, tp_price: float) -> bool:
        orders = mt5.orders_get(ticket=int(ticket))
        if not orders:
            return False
        order = orders[0]
        symbol = getattr(order, "symbol", "")
        digits = int(getattr(mt5.symbol_info(symbol), "digits", 5) or 5)
        tolerance = 10 ** -digits
        current_sl = float(getattr(order, "sl", 0.0) or 0.0)
        current_tp = float(getattr(order, "tp", 0.0) or 0.0)
        sl_ok = not sl_price or abs(current_sl - float(sl_price)) <= tolerance
        tp_ok = not tp_price or abs(current_tp - float(tp_price)) <= tolerance
        return sl_ok and tp_ok

    @staticmethod
    def _is_trade_success(retcode: int) -> bool:
        return retcode in {
            mt5.TRADE_RETCODE_DONE,
            mt5.TRADE_RETCODE_DONE_PARTIAL,
            mt5.TRADE_RETCODE_PLACED,
        }

    @staticmethod
    def _order_message(base: str, volume_warning: str | None = None, protection_warnings: list[str] | None = None) -> str:
        parts = [base]
        if volume_warning:
            parts.append(volume_warning)
        if protection_warnings:
            parts.append("Protection skipped: " + "; ".join(protection_warnings))
        return "; ".join(parts)

    @staticmethod
    def _volume_precision(step: float) -> int:
        text = f"{step:.10f}".rstrip("0")
        return len(text.partition(".")[2])

    def _prepare_volume(self, symbol: str, volume: float, fallback: float = 0.01) -> tuple[float, str | None]:
        warning = None
        try:
            requested = float(volume)
        except (TypeError, ValueError):
            requested = 0.0

        adjusted = requested if requested > 0 else float(fallback)
        info = mt5.symbol_info(symbol)
        min_volume = float(getattr(info, "volume_min", 0.0) or 0.0) if info else 0.0
        max_volume = float(getattr(info, "volume_max", 0.0) or 0.0) if info else 0.0
        step = float(getattr(info, "volume_step", 0.0) or 0.0) if info else 0.0

        if min_volume and adjusted < min_volume:
            adjusted = min_volume
        if max_volume and adjusted > max_volume:
            adjusted = max_volume
        if step > 0:
            steps = max(1, round(adjusted / step))
            adjusted = round(steps * step, self._volume_precision(step))
            if min_volume and adjusted < min_volume:
                adjusted = min_volume
            if max_volume and adjusted > max_volume:
                adjusted = max_volume

        if requested <= 0:
            warning = f"Volume defaulted to {adjusted:g}"
        elif abs(adjusted - requested) > 1e-12:
            warning = f"Volume adjusted from {requested:g} to {adjusted:g} for broker limits"
        return float(adjusted), warning

    def _prepare_protection_prices_lenient(
        self,
        symbol: str,
        side: str,
        entry_price: float,
        sl_price: float,
        tp_price: float,
    ) -> tuple[float, float, list[str]]:
        warnings: list[str] = []
        prepared_sl = 0.0
        prepared_tp = 0.0

        if sl_price:
            try:
                prepared_sl, _prepared_tp = self._prepare_protection_prices(symbol, side, entry_price, sl_price, 0.0)
            except ValueError as exc:
                warnings.append(f"SL {sl_price:g} ({exc})")
        if tp_price:
            try:
                _prepared_sl, prepared_tp = self._prepare_protection_prices(symbol, side, entry_price, 0.0, tp_price)
            except ValueError as exc:
                warnings.append(f"TP {tp_price:g} ({exc})")
        return prepared_sl, prepared_tp, warnings

    def _prepare_protection_prices(
        self,
        symbol: str,
        side: str,
        entry_price: float,
        sl_price: float,
        tp_price: float,
    ) -> tuple[float, float]:
        info = mt5.symbol_info(symbol)
        point = float(getattr(info, "point", 0.0) or 0.0) if info else 0.0
        digits = int(getattr(info, "digits", 5) or 5) if info else 5
        min_points = max(
            int(getattr(info, "trade_stops_level", 0) or 0) if info else 0,
            int(getattr(info, "trade_freeze_level", 0) or 0) if info else 0,
        )
        min_distance = point * min_points if point and min_points else 0.0

        if sl_price:
            if side == "BUY" and sl_price >= entry_price:
                raise ValueError("Buy stop loss must be below entry price")
            if side == "SELL" and sl_price <= entry_price:
                raise ValueError("Sell stop loss must be above entry price")
            if min_distance and abs(entry_price - sl_price) < min_distance:
                raise ValueError(f"Stop loss is too close to entry; minimum distance is {min_distance:g}")
            sl_price = round(float(sl_price), digits)
        if tp_price:
            if side == "BUY" and tp_price <= entry_price:
                raise ValueError("Buy target must be above entry price")
            if side == "SELL" and tp_price >= entry_price:
                raise ValueError("Sell target must be below entry price")
            if min_distance and abs(tp_price - entry_price) < min_distance:
                raise ValueError(f"Target is too close to entry; minimum distance is {min_distance:g}")
            tp_price = round(float(tp_price), digits)
        return sl_price, tp_price

    def _apply_position_protection(
        self,
        symbol: str,
        sl_price: float,
        tp_price: float,
        order_ticket: int | None = None,
    ) -> MT5Result:
        position = self._latest_position(symbol, order_ticket)
        if position is None:
            return MT5Result(False, f"No open position found for {symbol} to set SL/TP")
        request = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": int(position.ticket),
            "symbol": symbol,
            "sl": float(sl_price or 0.0),
            "tp": float(tp_price or 0.0),
        }
        result = mt5.order_send(request)
        if result is None:
            return MT5Result(False, self._last_error("SL/TP update failed"))
        result_dict = result._asdict()
        ok = result.retcode == mt5.TRADE_RETCODE_DONE
        return MT5Result(ok, result.comment or ("SL/TP updated" if ok else "SL/TP rejected"), result_dict)

    def _apply_pending_order_protection(
        self,
        ticket: int,
        symbol: str,
        price: float,
        stoplimit_price: float | None,
        sl_price: float,
        tp_price: float,
    ) -> MT5Result:
        request = {
            "action": mt5.TRADE_ACTION_MODIFY,
            "order": int(ticket),
            "symbol": symbol,
            "price": float(price),
            "sl": float(sl_price or 0.0),
            "tp": float(tp_price or 0.0),
            "type_time": mt5.ORDER_TIME_GTC,
        }
        if stoplimit_price is not None:
            request["stoplimit"] = float(stoplimit_price)
        result = mt5.order_send(request)
        if result is None:
            return MT5Result(False, self._last_error("Pending SL/TP update failed"), {"request": request})
        result_dict = result._asdict()
        result_dict["request"] = request
        ok = result.retcode == mt5.TRADE_RETCODE_DONE
        return MT5Result(ok, result.comment or ("Pending SL/TP updated" if ok else "Pending SL/TP rejected"), result_dict)

    def _latest_position(self, symbol: str, order_ticket: int | None = None):
        positions = None
        for _attempt in range(20):
            if order_ticket:
                positions = mt5.positions_get(ticket=int(order_ticket))
            if not positions:
                positions = mt5.positions_get(symbol=symbol)
            if positions:
                return sorted(positions, key=lambda item: getattr(item, "time", 0), reverse=True)[0]
            time.sleep(0.25)
        return None

    def close_position(self, ticket: int, deviation: int = 20) -> MT5Result:
        ready = self._ensure_connected()
        if not ready.ok:
            return ready
        positions = mt5.positions_get(ticket=int(ticket))
        if not positions:
            return MT5Result(False, f"Position not found: {ticket}")

        position = positions[0]
        side = "SELL" if position.type == mt5.POSITION_TYPE_BUY else "BUY"
        tick = mt5.symbol_info_tick(position.symbol)
        if tick is None:
            return MT5Result(False, self._last_error(f"No tick for {position.symbol}"))
        price = tick.bid if side == "SELL" else tick.ask
        request = {
            "action": mt5.TRADE_ACTION_DEAL,
            "position": int(ticket),
            "symbol": position.symbol,
            "volume": position.volume,
            "type": mt5.ORDER_TYPE_SELL if side == "SELL" else mt5.ORDER_TYPE_BUY,
            "price": price,
            "deviation": int(deviation),
            "magic": 240615,
            "comment": "algo_system close",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": self._order_filling(position.symbol),
        }
        result, request, filling_attempts = self._send_order_with_filling_retry(position.symbol, request)
        if result is None:
            return MT5Result(False, self._last_error("close order failed"))
        result_dict = result._asdict()
        result_dict["request"] = request
        if filling_attempts:
            result_dict["filling_attempts"] = filling_attempts
        ok = result.retcode == mt5.TRADE_RETCODE_DONE
        return MT5Result(ok, result.comment or ("Position closed" if ok else "Close rejected"), result_dict)

    def cancel_order(self, ticket: int) -> MT5Result:
        ready = self._ensure_connected()
        if not ready.ok:
            return ready
        orders = mt5.orders_get(ticket=int(ticket))
        if not orders:
            return MT5Result(False, f"Pending order not found: {ticket}")

        request = {
            "action": mt5.TRADE_ACTION_REMOVE,
            "order": int(ticket),
        }
        result = mt5.order_send(request)
        if result is None:
            return MT5Result(False, self._last_error("cancel order failed"))
        result_dict = result._asdict()
        ok = result.retcode == mt5.TRADE_RETCODE_DONE
        return MT5Result(ok, result.comment or ("Order cancelled" if ok else "Cancel rejected"), result_dict)

    def _ensure_connected(self) -> MT5Result:
        if mt5 is None:
            return MT5Result(False, "MetaTrader5 package is not installed")
        if mt5.terminal_info() is None:
            # Re-connect using the credentials from the last successful login,
            # not from .env (which may point to a different account).
            connected = self.connect(
                login=self._login,
                password=self._password,
                server=self._server,
            )
            if not connected.ok:
                return connected
        return MT5Result(True, "Ready")

    def _ensure_ready(self, symbol: str) -> MT5Result:
        if not symbol:
            return MT5Result(False, "Symbol is required")
        ready = self._ensure_connected()
        if not ready.ok:
            return ready
        if not mt5.symbol_select(symbol, True):
            return MT5Result(False, self._last_error(f"Could not select symbol {symbol}"))
        return MT5Result(True, "Ready")

    def _timeframe_value(self, timeframe: str) -> int | None:
        if mt5 is None:
            return None
        attr = f"TIMEFRAME_{timeframe.upper()}"
        return getattr(mt5, attr, None)

    @staticmethod
    def _is_invalid_filling_result(result) -> bool:
        retcode = getattr(result, "retcode", None)
        comment = str(getattr(result, "comment", "") or "").lower()
        return retcode == getattr(mt5, "TRADE_RETCODE_INVALID_FILL", 10030) or "filling" in comment

    def _order_filling_candidates(self, symbol: str, preferred: int | None = None) -> list[int]:
        candidates: list[int] = []

        def add(mode: int | None) -> None:
            if mode is None:
                return
            if mode not in candidates:
                candidates.append(mode)

        add(preferred)
        info = mt5.symbol_info(symbol) if mt5 is not None else None
        filling = getattr(info, "filling_mode", None) if info else None
        try:
            filling_value = int(filling)
        except (TypeError, ValueError):
            filling_value = None

        if filling_value in {
            mt5.ORDER_FILLING_FOK,
            mt5.ORDER_FILLING_IOC,
            mt5.ORDER_FILLING_RETURN,
        }:
            add(filling_value)

        # Some terminals expose filling_mode as a bit mask: 1=FOK, 2=IOC.
        if filling_value is not None:
            if filling_value & 1:
                add(mt5.ORDER_FILLING_FOK)
            if filling_value & 2:
                add(mt5.ORDER_FILLING_IOC)

        trade_exemode = getattr(info, "trade_exemode", None) if info else None
        if trade_exemode != getattr(mt5, "SYMBOL_TRADE_EXECUTION_MARKET", None):
            add(mt5.ORDER_FILLING_RETURN)

        add(mt5.ORDER_FILLING_FOK)
        add(mt5.ORDER_FILLING_IOC)
        add(mt5.ORDER_FILLING_RETURN)
        return candidates

    def _order_filling(self, symbol: str) -> int:
        candidates = self._order_filling_candidates(symbol)
        return candidates[0] if candidates else mt5.ORDER_FILLING_IOC

    def _send_order_with_filling_retry(self, symbol: str, request: dict[str, Any]):
        attempts: list[dict[str, Any]] = []
        last_result = None
        last_request = dict(request)
        preferred = request.get("type_filling")
        candidates: list[int | None] = [*self._order_filling_candidates(symbol, preferred), None]
        seen: set[int | None] = set()

        for filling in candidates:
            if filling in seen:
                continue
            seen.add(filling)
            candidate = dict(request)
            if filling is None:
                candidate.pop("type_filling", None)
                filling_label = "omitted"
            else:
                candidate["type_filling"] = filling
                filling_label = str(filling)

            result = mt5.order_send(candidate)
            last_request = candidate
            if result is None:
                attempts.append({"type_filling": filling_label, "error": self._last_error("order_send failed")})
                continue

            last_result = result
            if self._is_trade_success(result.retcode) or not self._is_invalid_filling_result(result):
                return result, candidate, attempts

            attempts.append(
                {
                    "type_filling": filling_label,
                    "retcode": result.retcode,
                    "comment": result.comment,
                }
            )

        return last_result, last_request, attempts

    def _last_error(self, fallback: str) -> str:
        if mt5 is None:
            return fallback
        code, message = mt5.last_error()
        return f"{fallback}: {code} {message}"

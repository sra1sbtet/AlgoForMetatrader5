from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from typing import Any


def make_key(
    symbol: str,
    timeframe: str,
    volume: float,
    strategy_type: str = "ema_crossover",
    index_name: str | None = None,
) -> str:
    """Build the unique identifier for a running strategy.

    Two strategies are considered "the same" only if strategy type, symbol,
    timeframe, AND volume all match. This lets you run separate strategies
    side by side on the same symbol/timeframe/volume if needed.
    """
    strategy_type = str(strategy_type or "ema_crossover").strip().lower()
    symbol = str(symbol).strip()
    timeframe = str(timeframe).strip().upper()
    volume_label = f"{float(volume):g}"
    index_label = str(index_name or "").strip().upper()
    index_part = f"|{index_label}" if strategy_type == "index_strong_signal" and index_label else ""
    return f"{strategy_type}{index_part}|{symbol}|{timeframe}|{volume_label}"


class _Worker:
    """Runs one Python strategy loop in-process on its own thread."""

    _MARKET_FEED_FIELD = re.compile(
        r"\b(?:open|high|low|close|price|bid|ask|spread|ema\d*|sma\d*|rsi|macd|atr)\s*=",
        re.IGNORECASE,
    )
    _IMPORTANT_LOG_EVENT = re.compile(
        r"\b(?:signal|order|trade|position|entry|exit|target|stop[ -]?loss|take[ -]?profit|"
        r"error|failed|failure|warning|started|stopped|waiting|paper mode)\b",
        re.IGNORECASE,
    )

    def __init__(self, key: str, mt5_service) -> None:
        self.key = key
        self.mt5 = mt5_service
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._state: dict[str, Any] = {
            "key": key,
            "running": False,
            "name": None,
            "symbol": None,
            "timeframe": None,
            "volume": None,
            "started_at": None,
            "last_signal": None,
            "last_error": None,
            "logs": [],
            "config": None,
        }
        self._last_log_message: str | None = None

    def start(self, strategy_factory, config: dict[str, Any]) -> tuple[bool, str]:
        with self._lock:
            if self._state["running"]:
                return False, "Strategy is already running"
            self._stop.clear()
            strategy = strategy_factory(self.mt5, config, self.log)
            self._thread = threading.Thread(target=self._run, args=(strategy,), daemon=True)
            # Keep a JSON-serializable copy of the config (minus callables)
            # so a stopped strategy can be restarted later with identical
            # settings, e.g. via a "Start" button on its row.
            restartable_config = {
                key: value for key, value in config.items() if not callable(value)
            }
            self._state.update(
                {
                    "running": True,
                    "name": config.get("name", "EMA Crossover"),
                    "symbol": config.get("symbol"),
                    "timeframe": config.get("timeframe"),
                    "volume": config.get("volume"),
                    "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                    "last_signal": None,
                    "last_error": None,
                    "config": restartable_config,
                }
            )
            self._thread.start()
            self.log("Strategy started")
            return True, "Strategy started"

    def stop(self) -> tuple[bool, str]:
        with self._lock:
            if not self._state["running"]:
                return False, "No strategy is running"
            self._stop.set()
            thread = self._thread

        if thread and thread.is_alive():
            thread.join(timeout=10)
            if thread.is_alive():
                return False, "Strategy did not stop within 10 seconds"

        self.log("Strategy stopped")
        return True, "Strategy stopped"

    def reconfigure(self, key: str, config: dict[str, Any]) -> None:
        """Replace a stopped worker's restart settings without losing its logs."""
        with self._lock:
            if self._state["running"]:
                raise RuntimeError("Stop the strategy before editing it")
            restartable_config = {
                name: value for name, value in config.items() if not callable(value)
            }
            self.key = key
            self._state.update(
                {
                    "key": key,
                    "name": config.get("name", "EMA Crossover"),
                    "symbol": config.get("symbol"),
                    "timeframe": config.get("timeframe"),
                    "volume": config.get("volume"),
                    "last_error": None,
                    "config": restartable_config,
                }
            )
        self.log("Strategy settings updated")

    def status(self) -> dict[str, Any]:
        with self._lock:
            state = dict(self._state)
            state["logs"] = list(self._state.get("logs", []))
            return state

    def is_running(self) -> bool:
        with self._lock:
            return bool(self._state["running"])

    def should_stop(self) -> bool:
        return self._stop.is_set()

    def log(self, message: str, source_time: str | None = None) -> None:
        message = str(message).strip()
        if not message or self._is_continuous_market_log(message):
            return
        if message == self._last_log_message:
            return
        self._last_log_message = message
        source_time = source_time or self._latest_feed_time()
        if not source_time:
            # Keep the same UTC reference used by MT5 epoch timestamps instead
            # of falling back to the local PC clock.
            source_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        line = {
            "time": source_time[-8:],
            "source_time": source_time,
            "message": message,
        }
        with self._lock:
            logs = self._state.setdefault("logs", [])
            logs.append(line)
            del logs[:-250]

    @classmethod
    def _is_continuous_market_log(cls, message: str) -> bool:
        """Hide polling/feed output while preserving actionable strategy events."""
        if cls._IMPORTANT_LOG_EVENT.search(message):
            return False
        return cls._MARKET_FEED_FIELD.search(message) is not None

    def _latest_feed_time(self) -> str | None:
        with self._lock:
            symbol = self._state.get("symbol")
            timeframe = self._state.get("timeframe") or "M1"
        if not symbol or self.mt5 is None:
            return None
        try:
            result = self.mt5.candles(str(symbol), str(timeframe), 10)
        except Exception:
            result = None
        if result is not None and result.ok and isinstance(result.data, list) and result.data:
            latest = result.data[-1]
            if isinstance(latest, dict):
                candle_time = latest.get("source_time") or latest.get("time")
                if candle_time:
                    return str(candle_time)
        try:
            tick_result = self.mt5.symbol_tick(str(symbol))
        except Exception:
            return None
        if not tick_result.ok or not isinstance(tick_result.data, dict):
            return None
        return tick_result.data.get("source_time") or tick_result.data.get("time_iso")

    def set_signal(self, signal: str | None) -> None:
        with self._lock:
            self._state["last_signal"] = signal

    def _run(self, strategy) -> None:
        try:
            while not self.should_stop():
                signal = strategy.step()
                self.set_signal(signal)
                interval = max(1, int(strategy.config.get("poll_seconds", 10)))
                self._stop.wait(interval)
        except Exception as exc:  # pragma: no cover - runtime protection
            with self._lock:
                self._state["last_error"] = str(exc)
            self.log(f"Strategy error: {exc}")
        finally:
            with self._lock:
                self._state["running"] = False
            self.log("Strategy stopped")


class StrategyManager:
    """Runs multiple strategy workers concurrently, keyed by symbol+timeframe+volume."""

    def __init__(self, mt5_service) -> None:
        self.mt5 = mt5_service
        self._lock = threading.RLock()
        self._workers: dict[str, _Worker] = {}

    def start(self, strategy_factory, config: dict[str, Any]) -> tuple[bool, str, str | None]:
        symbol = config.get("symbol")
        timeframe = config.get("timeframe")
        volume = config.get("volume")
        if not symbol or not timeframe or volume is None:
            return False, "Symbol, timeframe, and volume are required", None

        strategy_type = config.get("strategy_type", "ema_crossover")
        key = make_key(symbol, timeframe, volume, strategy_type, config.get("index_name"))
        with self._lock:
            worker = self._workers.get(key)
            if worker is None or not worker.is_running():
                worker = _Worker(key, self.mt5)
                self._workers[key] = worker
            ok, message = worker.start(strategy_factory, config)
            return ok, message, key

    def stop(self, key: str) -> tuple[bool, str]:
        with self._lock:
            worker = self._workers.get(key)
        if worker is None:
            return False, "No strategy found for that key"
        return worker.stop()

    def remove(self, key: str) -> tuple[bool, str]:
        with self._lock:
            worker = self._workers.get(key)
            if worker is None:
                return False, "No strategy found for that key"
            if worker.is_running():
                return False, "Stop the strategy before removing it"
            del self._workers[key]
        return True, "Strategy removed"

    def update(self, strategy_factory, key: str, config: dict[str, Any]) -> tuple[bool, str, str | None]:
        """Update one strategy and preserve its running/stopped state."""
        symbol = config.get("symbol")
        timeframe = config.get("timeframe")
        volume = config.get("volume")
        if not symbol or not timeframe or volume is None:
            return False, "Symbol, timeframe, and volume are required", None

        strategy_type = config.get("strategy_type", "ema_crossover")
        new_key = make_key(symbol, timeframe, volume, strategy_type, config.get("index_name"))
        with self._lock:
            worker = self._workers.get(key)
            if worker is None:
                return False, "No strategy found for that key", None
            if new_key != key and new_key in self._workers:
                return False, "Another strategy already uses those symbol, timeframe, and volume settings", None
            was_running = worker.is_running()

        if was_running:
            ok, message = worker.stop()
            if not ok:
                return False, message, key

        worker.reconfigure(new_key, config)
        with self._lock:
            if new_key != key:
                del self._workers[key]
            self._workers[new_key] = worker

        if was_running:
            ok, message = worker.start(strategy_factory, config)
            return ok, "Strategy updated and resumed" if ok else message, new_key
        return True, "Strategy updated", new_key

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
        for worker in workers:
            try:
                worker.stop()
            except Exception:
                pass

    def status(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            worker = self._workers.get(key)
        if worker is None:
            return None
        return worker.status()

    def list_status(self) -> list[dict[str, Any]]:
        with self._lock:
            workers = list(self._workers.values())
        statuses = [w.status() for w in workers]
        statuses.sort(key=lambda s: s.get("started_at") or "", reverse=True)
        return statuses

    def running_count(self) -> int:
        with self._lock:
            workers = list(self._workers.values())
        return sum(1 for w in workers if w.is_running())

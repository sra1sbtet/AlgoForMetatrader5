"""Flask application entry point and complete HTTP API for the MT5 terminal."""
from __future__ import annotations

import atexit
import importlib.util
import os
import traceback
from datetime import datetime, time
from pathlib import Path
from typing import Any

from flask import Blueprint, Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

try:
    from dotenv import load_dotenv
    DOTENV_IMPORT_ERROR = None
except ImportError as exc:  # pragma: no cover - depends on local setup
    DOTENV_IMPORT_ERROR = exc

    def load_dotenv(*_args, **_kwargs):
        return False


BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.strategyinput")

from mt5_service import MT5Service
from strategies.chart_data import build_strategy_chart_rows
from strategies.factory import StrategyFactory
from strategies.indicators import CandleRequest, fetch_ohlcv
from strategies.strategy_config import StrategyConfig
from strategy_runner import StrategyManager, make_key
import trading_store


# Shared application services and small API helpers.
mt5_service = MT5Service()
strategy_manager = StrategyManager(mt5_service)
system_logs: list[dict[str, str]] = []
_runtime_initialized = False


def api_response(ok: bool, message: str, data: Any = None, status: int = 200):
    return jsonify({"ok": ok, "message": message, "data": data}), status


def log_report(message: str) -> None:
    system_logs.append({"time": datetime.now().strftime("%H:%M:%S"), "message": message})
    del system_logs[:-250]


def safe_int(value: Any, default: int, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    if maximum is not None:
        parsed = min(maximum, parsed)
    return parsed


def safe_float(value: Any, default: float, minimum: float | None = None) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


def json_payload() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        log_report(f"Invalid JSON payload on {request.path}; using defaults")
        return {}
    return payload


# Route groups stay visually separated in this file without requiring an api/ folder.
dashboard_bp = Blueprint("dashboard", __name__)
mt5_bp = Blueprint("mt5", __name__)
position_bp = Blueprint("positions", __name__)
order_bp = Blueprint("orders", __name__)
signal_bp = Blueprint("signals", __name__)
strategy_bp = Blueprint("strategies", __name__)


# Dashboard routes.
@dashboard_bp.get("/")
def index():
    return render_template(
        "index.html",
        default_symbol=os.getenv("DEFAULT_SYMBOL", ""),
        default_volume=os.getenv("DEFAULT_VOLUME", "0.01"),
        default_timeframe=os.getenv("DEFAULT_TIMEFRAME", "M5"),
    )


@dashboard_bp.get("/api/status")
def status():
    return jsonify(
        {
            "mt5": mt5_service.status(),
            "strategies": strategy_manager.list_status(),
            "system_logs": system_logs,
        }
    )


# MT5 data and connection routes.
def _optional_time(value: str | None) -> time | None:
    text = str(value or "").strip()
    if not text:
        return None
    if ":" not in text:
        text = text.zfill(4)
        text = f"{text[:2]}:{text[2:]}"
    hour, minute = text.split(":", 1)
    return time(int(hour), int(minute))


def _optional_bool(value: str | None, default: bool = True) -> bool:
    if value in (None, ""):
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on", "enabled"}


@mt5_bp.post("/api/connect")
def connect():
    payload = json_payload()
    result = mt5_service.connect(
        login=str(payload.get("login", "")).strip() or None,
        password=str(payload.get("password", "")).strip() or None,
        server=str(payload.get("server", "")).strip() or None,
    )
    if not result.ok:
        log_report(f"Connect failed: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@mt5_bp.post("/api/disconnect")
def disconnect():
    result = mt5_service.disconnect()
    if not result.ok:
        log_report(f"Disconnect failed: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@mt5_bp.get("/api/tick/<symbol>")
def tick(symbol: str):
    symbol = symbol.strip()
    result = mt5_service.symbol_tick(symbol)
    if not result.ok:
        log_report(f"Tick request failed for {symbol}: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@mt5_bp.get("/api/candles/<symbol>")
def candles(symbol: str):
    symbol = symbol.strip()
    timeframe = request.args.get("timeframe", "M1")
    bars = safe_int(request.args.get("bars"), 120, minimum=10, maximum=1000)
    session_start = _optional_time(request.args.get("session_start"))
    session_end = _optional_time(request.args.get("session_end"))
    session_timezone = request.args.get("session_timezone") or "MT5"
    weekdays_only = _optional_bool(request.args.get("weekdays_only"), True)
    if session_start and session_end:
        result, data = fetch_ohlcv(
            mt5_service,
            CandleRequest(
                symbol=symbol,
                timeframe=timeframe,
                bars=bars,
                session_start=session_start,
                session_end=session_end,
                session_timezone=session_timezone,
                weekdays_only=weekdays_only,
            ),
        )
        if result.ok:
            result.data = data.reset_index(drop=True).to_dict("records")
    else:
        result = mt5_service.candles(symbol, timeframe, bars)
    if not result.ok:
        log_report(f"Candle request failed for {symbol} {timeframe}: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


# Position routes.
@position_bp.get("/api/positions")
def positions():
    symbol = request.args.get("symbol") or None
    result = mt5_service.positions(symbol.strip() if symbol else None)
    if not result.ok:
        log_report(f"Positions request failed: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@position_bp.get("/api/live-positions")
def live_positions():
    result = mt5_service.positions()
    if not result.ok:
        log_report(f"Live positions request failed: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@position_bp.post("/api/positions/<int:ticket>/close")
def close_position(ticket: int):
    result = mt5_service.close_position(ticket)
    if not result.ok:
        log_report(f"Close position failed for {ticket}: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


# Manual order routes.
ORDER_CLASSES = {"market", "limit", "stop", "stop_limit"}
TARGET_TYPES = {"none", "price", "risk_reward"}


@order_bp.get("/api/pending-orders")
def pending_orders():
    result = mt5_service.orders()
    if not result.ok:
        log_report(f"Pending orders request failed: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@order_bp.get("/api/orders")
def orders():
    source = request.args.get("source", "mt5").strip().lower()
    limit = safe_int(request.args.get("limit"), 100, minimum=1, maximum=500)
    if source == "mt5":
        days = safe_int(request.args.get("days"), 30, minimum=1, maximum=3650)
        result = mt5_service.order_history(days=days, limit=limit)
        if not result.ok:
            log_report(f"MT5 order history request failed: {result.message}")
        return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)
    if source != "local":
        return api_response(False, "Order source must be 'mt5' or 'local'", status=400)
    return api_response(True, "Order history received", trading_store.list_orders(limit))


@order_bp.delete("/api/orders")
def clear_orders_route():
    count = trading_store.clear_orders()
    return api_response(True, f"Cleared {count} order(s)")


@order_bp.post("/api/order")
def order():
    payload = json_payload()
    symbol = str(payload.get("symbol", "")).strip()
    side = str(payload.get("side", "")).strip().upper()
    volume = safe_float(payload.get("volume"), 0.01, minimum=0.01)
    order_class = str(payload.get("order_class", "market")).strip().lower()
    if not symbol:
        return api_response(False, "Symbol is required", status=400)
    if side not in {"BUY", "SELL"}:
        return api_response(False, "Side must be BUY or SELL", status=400)
    if order_class not in ORDER_CLASSES:
        return api_response(False, f"Invalid order type: {order_class}", status=400)

    price = None
    if order_class != "market":
        price = safe_float(payload.get("price"), 0.0, minimum=0.0)
        if price <= 0:
            return api_response(False, f"A valid price is required for {order_class} orders", status=400)

    stop_price = None
    if order_class == "stop_limit":
        stop_price = safe_float(payload.get("stop_price"), 0.0, minimum=0.0)
        if stop_price <= 0:
            return api_response(False, "A valid stop price is required for stop_limit orders", status=400)

    sl = safe_float(payload.get("sl"), 0.0, minimum=0.0) or None
    target_type = str(payload.get("target_type", "none")).strip().lower()
    if target_type not in TARGET_TYPES:
        return api_response(False, f"Invalid target type: {target_type}", status=400)

    tp = None
    tp_risk_reward = None
    if target_type == "price":
        tp = safe_float(payload.get("target_value"), 0.0, minimum=0.0)
        if tp <= 0:
            return api_response(False, "Target price must be greater than zero", status=400)
    elif target_type == "risk_reward":
        if not sl:
            return api_response(False, "Risk:Reward target requires a stop loss price", status=400)
        tp_risk_reward = safe_float(payload.get("target_value"), 0.0, minimum=0.0)
        if tp_risk_reward <= 0:
            return api_response(False, "Risk:Reward ratio must be greater than zero", status=400)

    result = mt5_service.place_manual_order(
        symbol=symbol,
        side=side,
        volume=volume,
        order_class=order_class,
        price=price,
        stop_price=stop_price,
        sl=sl,
        tp=tp,
        tp_risk_reward=tp_risk_reward,
    )
    if result.ok:
        if isinstance(result.data, dict) and result.data.get("protection_error"):
            log_report(f"Order protection warning for {symbol} {side}: {result.data['protection_error']}")
        order_type_label = side if order_class == "market" else f"{side}_{order_class.upper()}"
        trading_store.record_order(
            symbol=symbol,
            order_type=order_type_label,
            volume=volume,
            ticket=result.data.get("order") if isinstance(result.data, dict) else None,
            status=str(result.data.get("retcode")) if isinstance(result.data, dict) else "OK",
            comment=result.message,
            order_time=result.data.get("source_time") if isinstance(result.data, dict) else None,
        )
    if not result.ok:
        log_report(f"Order failed for {symbol} {side} ({order_class}): {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


@order_bp.post("/api/orders/<int:ticket>/cancel")
def cancel_order(ticket: int):
    result = mt5_service.cancel_order(ticket)
    if not result.ok:
        log_report(f"Cancel order failed for {ticket}: {result.message}")
    return api_response(result.ok, result.message, result.data, 200 if result.ok else 400)


# Signal-history routes.
@signal_bp.get("/api/signals")
def signals():
    limit = safe_int(request.args.get("limit"), 100, minimum=1, maximum=500)
    return api_response(True, "Signals received", trading_store.list_signals(limit))


@signal_bp.delete("/api/signals")
def clear_signals_route():
    count = trading_store.clear_signals()
    return api_response(True, f"Cleared {count} signal(s)")


# Strategy configuration, execution, and chart routes.
def build_strategy_config(payload: dict) -> tuple[dict | None, str | None]:
    try:
        config = StrategyConfig.load(
            payload,
            signal_recorder=trading_store.record_signal,
            order_recorder=trading_store.record_order,
        )
    except ValueError as exc:
        return None, str(exc)
    return config.to_runtime_dict(), None


def persist_and_load_strategy_config(config: dict) -> tuple[str, dict]:
    key = make_key(
        config["symbol"],
        config["timeframe"],
        config["volume"],
        config.get("strategy_type", "ema_crossover"),
        config.get("index_name"),
    )
    storage_config = StrategyConfig.load(config).to_storage_dict()
    trading_store.save_strategy_config(key, storage_config)
    saved = trading_store.load_strategy_config(key)
    if not saved:
        raise RuntimeError("Strategy config was not saved")
    runtime_config = StrategyConfig.load(
        saved["config"],
        signal_recorder=trading_store.record_signal,
        order_recorder=trading_store.record_order,
    ).to_runtime_dict()
    return key, runtime_config


def stopped_strategy_status(key: str, config: dict) -> dict:
    storage_config = StrategyConfig.load(config).to_storage_dict()
    return {
        "key": key,
        "running": False,
        "name": storage_config.get("name"),
        "symbol": storage_config.get("symbol"),
        "timeframe": storage_config.get("timeframe"),
        "volume": storage_config.get("volume"),
        "started_at": None,
        "last_signal": None,
        "last_error": None,
        "logs": [],
        "config": storage_config,
    }


def strategy_factory(config: dict):
    return StrategyFactory.create(config.get("strategy_type", "ema_crossover"), config)


def strategy_config_for_key(key: str) -> dict | None:
    status = strategy_manager.status(key)
    if status and isinstance(status.get("config"), dict):
        return status["config"]
    saved = trading_store.load_strategy_config(key)
    return saved["config"] if saved else None


@strategy_bp.get("/api/strategies")
def list_strategies():
    statuses = strategy_manager.list_status()
    existing = {status.get("key") for status in statuses}
    for saved in trading_store.list_strategy_configs():
        if saved["key"] in existing:
            continue
        config = saved["config"]
        statuses.append(
            {
                "key": saved["key"],
                "running": False,
                "name": config.get("name"),
                "symbol": config.get("symbol"),
                "timeframe": config.get("timeframe"),
                "volume": config.get("volume"),
                "started_at": None,
                "last_signal": None,
                "last_error": None,
                "logs": [],
                "config": config,
            }
        )
    return api_response(True, "Strategies received", statuses)


@strategy_bp.get("/api/strategy-presets/index-strong-signal")
def index_strong_signal_presets():
    from config.index_strong_signal_presets import public_index_strong_signal_presets

    return api_response(
        True,
        "IndexStrongSignal presets received",
        public_index_strong_signal_presets(),
    )


@strategy_bp.post("/api/strategies/start")
def start_strategy():
    config, error = build_strategy_config(json_payload())
    if error:
        return api_response(False, error, status=400)
    _saved_key, config = persist_and_load_strategy_config(config)
    ok, message, key = strategy_manager.start(strategy_factory(config), config)
    if not ok:
        log_report(f"Strategy start failed: {message}")
    data = strategy_manager.status(key) if key else None
    return api_response(ok, message, data, 200 if ok else 400)


@strategy_bp.get("/api/strategies/<path:key>/chart")
def strategy_chart(key: str):
    config_payload = strategy_config_for_key(key)
    if not config_payload:
        return api_response(False, "Strategy config not found", status=404)

    bars = safe_int(request.args.get("bars"), int(config_payload.get("bars", 300) or 300), minimum=100, maximum=5000)
    try:
        strategy_config = StrategyConfig.load({**config_payload, "bars": bars})
    except ValueError as exc:
        return api_response(False, str(exc), status=400)

    result, ohlcv = fetch_ohlcv(mt5_service, strategy_config.to_candle_request())
    if not result.ok:
        log_report(f"Strategy chart failed for {key}: {result.message}")
        return api_response(False, result.message, status=400)

    rows = build_strategy_chart_rows(ohlcv, strategy_config)
    return api_response(True, "Strategy chart received", rows)


@strategy_bp.patch("/api/strategies/<path:key>")
def update_strategy(key: str):
    config, error = build_strategy_config(json_payload())
    if error:
        return api_response(False, error, status=400)
    saved_key, config = persist_and_load_strategy_config(config)
    if strategy_manager.status(key) is None and trading_store.load_strategy_config(key):
        if saved_key != key:
            trading_store.delete_strategy_config(key)
        return api_response(True, "Strategy updated", stopped_strategy_status(saved_key, config))
    ok, message, updated_key = strategy_manager.update(strategy_factory(config), key, config)
    if ok and updated_key and updated_key != key:
        trading_store.delete_strategy_config(key)
    if not ok:
        log_report(f"Strategy update failed: {message}")
    data = strategy_manager.status(updated_key) if updated_key else None
    return api_response(ok, message, data, 200 if ok else 400)


@strategy_bp.post("/api/strategies/<path:key>/stop")
def stop_strategy(key: str):
    ok, message = strategy_manager.stop(key)
    data = strategy_manager.status(key)
    return api_response(ok, message, data, 200 if ok else 400)


@strategy_bp.delete("/api/strategies/<path:key>")
def remove_strategy(key: str):
    ok, message = strategy_manager.remove(key)
    if ok:
        trading_store.delete_strategy_config(key)
    elif strategy_manager.status(key) is None and trading_store.delete_strategy_config(key):
        return api_response(True, "Strategy removed", None, 200)
    return api_response(ok, message, None, 200 if ok else 400)


def dependency_reports() -> list[str]:
    checks = {
        "python-dotenv": "dotenv",
        "pandas": "pandas",
        "MetaTrader5": "MetaTrader5",
    }
    if trading_store.using_postgres():
        checks["psycopg"] = "psycopg"
    reports = []
    for package, module in checks.items():
        if importlib.util.find_spec(module) is None:
            reports.append(f"Missing dependency: {package}. Run pip install -r requirements.txt")
    return reports


def register_blueprints(flask_app: Flask) -> None:
    flask_app.register_blueprint(dashboard_bp)
    flask_app.register_blueprint(mt5_bp)
    flask_app.register_blueprint(position_bp)
    flask_app.register_blueprint(order_bp)
    flask_app.register_blueprint(signal_bp)
    flask_app.register_blueprint(strategy_bp)


def register_error_handlers(flask_app: Flask) -> None:
    @flask_app.errorhandler(Exception)
    def handle_unexpected_error(error):
        if isinstance(error, HTTPException):
            log_report(f"HTTP error on {request.path}: {error.description}")
            return api_response(False, error.description, status=error.code or 500)

        detail = "".join(traceback.format_exception_only(type(error), error)).strip()
        log_report(f"API error on {request.path}: {detail}")
        flask_app.logger.exception("Unhandled API error")
        return api_response(False, "Internal server error. Check Logs for details.", status=500)


def initialize_runtime() -> None:
    global _runtime_initialized
    if _runtime_initialized:
        return
    _runtime_initialized = True

    for report in dependency_reports():
        log_report(report)

    startup_connection = mt5_service.connect()
    log_report(startup_connection.message)

    try:
        trading_store.init_db()
        log_report(f"Database ready: {trading_store.database_label()}")
    except Exception as exc:  # pragma: no cover - depends on local database setup
        log_report(f"Database init failed: {exc}")


def create_app(*, initialize: bool = True) -> Flask:
    if initialize and os.getenv("ALGO_SKIP_RUNTIME_INIT", "0") != "1":
        initialize_runtime()

    flask_app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    register_blueprints(flask_app)
    register_error_handlers(flask_app)
    return flask_app


@atexit.register
def shutdown_everything():
    try:
        strategy_manager.stop_all()
    except Exception:
        pass

    try:
        mt5_service.disconnect()
    except Exception:
        pass


app = create_app()


if __name__ == "__main__":
    app.run(
        host=os.getenv("FLASK_HOST", "127.0.0.1"),
        port=safe_int(os.getenv("FLASK_PORT"), 5050, minimum=1, maximum=65535),
        debug=os.getenv("FLASK_DEBUG", "0") == "1",
        use_reloader=True,
    )

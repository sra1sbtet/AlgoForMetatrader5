from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields, is_dataclass, replace
from datetime import time
from pathlib import Path
from typing import Any, Callable, TypeVar


STOP_LOSS_TYPES = {"none", "fixed", "percent", "psar"}
TAKE_PROFIT_TYPES = {"none", "fixed", "percent", "risk_reward"}
T = TypeVar("T")


def _safe_int(value: Any, default: int, *, minimum: int | None = None, maximum: int | None = None) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    if maximum is not None:
        parsed = min(maximum, parsed)
    return parsed


def _safe_float(value: Any, default: float, *, minimum: float | None = None) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


def _safe_bool(value: Any, default: bool = False) -> bool:
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on", "enabled"}


def _parse_time(value: Any) -> time | None:
    if not value:
        return None
    if isinstance(value, time):
        return value
    text = str(value).strip()
    if not text:
        return None
    if ":" not in text and "." not in text:
        text = text.zfill(4)
        text = f"{text[:2]}:{text[2:]}"
    hour, minute = text.replace(".", ":").split(":", 1)
    return time(int(hour), int(minute))


def _time_text(value: time | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, time):
        return value.strftime("%H:%M")
    text = str(value).strip()
    return text or None


def _env(name: str) -> str | None:
    value = os.getenv(f"STRATEGY_{name.upper()}")
    return value if value not in (None, "") else None


def _payload_or_env(payload: dict[str, Any], payload_key: str, env_name: str, default: Any = None) -> Any:
    value = payload.get(payload_key)
    if value not in (None, ""):
        return value
    env_value = _env(env_name)
    if env_value not in (None, ""):
        return env_value
    return default


def _nested(payload: dict[str, Any], name: str) -> dict[str, Any]:
    value = payload.get(name)
    return value if isinstance(value, dict) else {}


def _coerce_dataclass(cls: type[T], value: Any) -> T:
    if isinstance(value, cls):
        return value
    data = value if isinstance(value, dict) else {}
    names = {item.name for item in fields(cls)}
    return cls(**{key: data[key] for key in names if key in data})


@dataclass(frozen=True)
class ExchangeProfile:
    name: str = "NASDAQ"
    normal_session: str = "16:30-22:57"
    orb60_session: str = "16:30-17:27"
    orb30_session: str = "16:30-16:57"
    orb3_session: str = "16:30-16:33"
    after_first_candle_session: str = "16:33-22:57"
    strong_session: str = "17:00-22:50"
    market_close_hour: int = 22
    market_close_minute: int = 57
    brn_multiple: int = 100


@dataclass(frozen=True)
class ORBConfig:
    or30_session: str = "16:30-16:57"
    or60_session: str = "16:30-17:27"
    orb3_session: str = "16:30-16:33"
    after_first_candle_session: str = "16:33-22:57"
    hide_or30_inside: str = "nan"
    hide_or60_inside: str = "nan"
    narrow_threshold: float | None = None
    strong_session: str = "17:00-22:50"
    strong_strategy_enabled: bool = True
    open_strong_pdhl_break_enabled: bool = True


@dataclass(frozen=True)
class MomentumConfig:
    session_start: time | None = None
    session_end: time | None = None
    session_timezone: str = "MT5"
    weekdays_only: bool = True
    level_strategy_enabled: bool = True
    strong_signal_enabled: bool = True
    medium_timeframe_momentum_enabled: bool = True
    source_multiplier: float = 1.0
    macd_limit_value: float = 1.0
    macd_histogram_limit_value: float = 1.0
    supertrend_factor: float = 2.5
    squeeze_back_comparison_bars: int = 15
    previous_candle_extreme_bars: int = 15


@dataclass(frozen=True)
class RiskRule:
    type: str = "none"
    value: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        return {"type": self.type, "value": self.value}


@dataclass(frozen=True)
class SessionFilterConfig:
    name: str = "NASDAQ_RTH"
    enabled: bool = True
    start: time | None = None
    end: time | None = None
    timezone: str = "MT5"

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "start": _time_text(self.start),
            "end": _time_text(self.end),
            "timezone": self.timezone,
        }


@dataclass(frozen=True)
class RiskConfig:
    stop_loss: RiskRule = field(default_factory=RiskRule)
    take_profit: RiskRule = field(default_factory=RiskRule)
    quantity: float = 0.01
    medium_risk_reward: float = 1.0
    strong_risk_reward_add: float = 1.5
    very_strong_risk_reward: float = 2.0
    exit_after_entry_minutes: int = 90
    lockout_after_close_minutes: int = 16
    max_trades_per_day: int = 4
    minutes_before_market_close_exit: int = 6
    money_to_risk_per_trade: float = 15.0
    signal_type_risk_multiplier: float = 0.5

    def as_dict(self) -> dict[str, Any]:
        return {
            "stop_loss": self.stop_loss.as_dict(),
            "take_profit": self.take_profit.as_dict(),
            "quantity": self.quantity,
            "volume": self.quantity,
        }


@dataclass(frozen=True)
class QuantityConfig:
    lot_increment: float = 0.01
    minimum_lot: float = 0.01
    maximum_lot: float = 0.50
    cash_per_point_per_lot: float = 1.0


@dataclass(frozen=True)
class VolumeConfig:
    high_volume_enabled: bool = True
    min_base_volume: float = 80_000
    max_base_volume: float = 130_000
    input_volume_to_signal: bool = True


@dataclass(frozen=True)
class DashboardConfig:
    text_size: str = "Small"
    location: str = "Bottom"
    offset: int = 0
    show_previous_day_levels: bool = True
    table_cell_width_percent: float = 6.0
    show_brn_price_levels: bool = True
    brn_spot_symbol: str = "NSE:NIFTY"
    brn_price_level_mode: str = "spot"
    gap_strategy_enabled: bool = True
    day_first_candle_timeframe_minutes: int = 3
    lowrlvl1: float = 1000.0
    lowrlvl2: float = 1000.0
    lowrlvl3: float = 1000.0
    show_lowrlvl1: bool = True
    show_lowrlvl2: bool = True
    show_lowrlvl3: bool = True


@dataclass(frozen=True)
class OptionConfig:
    vix_symbol: str = "TVC:VIX"
    atm: int = 5
    strike_difference: int = 5
    expiry_yyMMdd: str = ""
    future_year: int = 2026
    future_month: int = 7
    future_day: int = 30
    round_lot_decimal_places: int = 2
    minimum_lot_size: float = 0.01
    maximum_lot_size: float = 2.0
    script_lot_size: float = 0.01
    next_month_future_oi_symbol: str = "NSE:NIFTY2!"
    far_month_future_oi_symbol: str = "NSE:NIFTY2!"
    vwap_symbol: str = "CAPITALCOM:NAS100"
    show_other_script_vwap: bool = True


@dataclass(frozen=True)
class StrategyConfig:
    name: str = "EMA Crossover"
    strategy_type: str = "ema_crossover"
    index_name: str = "NASDAQ"
    symbol: str = ""
    timeframe: str = "M3"
    volume: float = 0.01
    fast_ema: int = 9
    slow_ema: int = 21
    poll_seconds: int = 10
    trade_enabled: bool = False
    bars: int = 250
    exchange: ExchangeProfile = field(default_factory=ExchangeProfile)
    session: SessionFilterConfig = field(default_factory=SessionFilterConfig)
    orb: ORBConfig = field(default_factory=ORBConfig)
    momentum: MomentumConfig = field(default_factory=MomentumConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    quantity_config: QuantityConfig = field(default_factory=QuantityConfig)
    volume_filter: VolumeConfig = field(default_factory=VolumeConfig)
    dashboard: DashboardConfig = field(default_factory=DashboardConfig)
    option: OptionConfig = field(default_factory=OptionConfig)
    signal_recorder: Callable[..., None] | None = field(default=None, compare=False, repr=False)
    order_recorder: Callable[..., None] | None = field(default=None, compare=False, repr=False)

    @classmethod
    def load(
        cls,
        source: dict[str, Any] | str | Path | None = None,
        *,
        signal_recorder: Callable[..., None] | None = None,
        order_recorder: Callable[..., None] | None = None,
    ) -> "StrategyConfig":
        if isinstance(source, cls):
            config = source
            if signal_recorder or order_recorder:
                config = replace(
                    config,
                    signal_recorder=signal_recorder or config.signal_recorder,
                    order_recorder=order_recorder or config.order_recorder,
                )
            config.validate()
            return config
        if isinstance(source, (str, Path)) and Path(source).exists():
            text = Path(source).read_text(encoding="utf-8")
            if str(source).lower().endswith((".yaml", ".yml")):
                try:
                    import yaml
                except ImportError as exc:  # pragma: no cover
                    raise ValueError("PyYAML is required to load YAML strategy config") from exc
                payload = yaml.safe_load(text) or {}
            else:
                payload = json.loads(text or "{}")
        elif isinstance(source, str):
            payload = json.loads(source or "{}")
        else:
            payload = source or {}
        if not isinstance(payload, dict):
            raise ValueError("Strategy config source must produce a mapping")
        config = cls.from_mapping(payload, signal_recorder=signal_recorder, order_recorder=order_recorder)
        config.validate()
        return config

    @classmethod
    def from_json(
        cls,
        text: str,
        *,
        signal_recorder: Callable[..., None] | None = None,
        order_recorder: Callable[..., None] | None = None,
    ) -> "StrategyConfig":
        return cls.load(json.loads(text or "{}"), signal_recorder=signal_recorder, order_recorder=order_recorder)

    @classmethod
    def from_mapping(
        cls,
        payload: dict[str, Any],
        *,
        signal_recorder: Callable[..., None] | None = None,
        order_recorder: Callable[..., None] | None = None,
    ) -> "StrategyConfig":
        from config.exchange_profiles import EXCHANGE_PROFILES
        from config.index_strong_signal_presets import (
            INDEX_STRONG_SIGNAL_CLOCK,
            get_index_strong_signal_preset,
            normalize_index_name,
        )
        from config.session_profiles import DEFAULT_SESSION_BY_EXCHANGE, SESSION_CONFIG

        strategy_type = str(payload.get("strategy_type", "ema_crossover")).strip().lower()
        if strategy_type not in {"ema_crossover", "index_strong_signal"}:
            raise ValueError(f"Unsupported strategy: {strategy_type}")
        raw_exchange = payload.get("exchange")
        exchange_name_hint = raw_exchange.get("name") if isinstance(raw_exchange, dict) else raw_exchange
        index_name = normalize_index_name(payload.get("index_name") or exchange_name_hint or "NASDAQ")
        index_preset = get_index_strong_signal_preset(index_name) if strategy_type == "index_strong_signal" else None

        default_symbol = os.getenv("DEFAULT_SYMBOL", "")
        default_timeframe = (
            index_preset.instrument.timeframe
            if index_preset
            else os.getenv("DEFAULT_TIMEFRAME", "M1" if strategy_type == "ema_crossover" else "M5")
        )
        default_volume = _safe_float(os.getenv("DEFAULT_VOLUME"), 0.01, minimum=0.01)

        # Runtime dictionaries expose the exchange name in ``exchange`` and
        # the complete clock/session settings in ``exchange_profile``. Honor
        # the latter during persistence round trips instead of silently
        # reverting to whatever preset is loaded in the current process.
        exchange_payload = _nested(payload, "exchange") or _nested(payload, "exchange_profile")
        exchange_name = str(
            exchange_payload.get("name")
            or (index_name if index_preset else _payload_or_env(payload, "exchange", "EXCHANGE", "NASDAQ"))
            or "NASDAQ"
        ).strip().upper()
        if index_preset:
            pine = index_preset.sessions
            exchange = ExchangeProfile(
                name=index_name,
                normal_session=pine.normal_signal,
                orb60_session=pine.orb60,
                orb30_session=pine.orb30,
                orb3_session=pine.orb3,
                after_first_candle_session=pine.after_first_candle,
                strong_session=pine.strong_session,
                market_close_hour=pine.market_close_hour,
                market_close_minute=pine.market_close_minute,
                brn_multiple=pine.brn_multiplier,
            )
        else:
            exchange = EXCHANGE_PROFILES.get(exchange_name, ExchangeProfile(name=exchange_name))
        if exchange_payload:
            exchange = _coerce_dataclass(ExchangeProfile, {**asdict(exchange), **exchange_payload})

        session_payload = _nested(payload, "session")
        default_session_name = (
            f"{exchange.name.upper()}_PINE"
            if index_preset
            else DEFAULT_SESSION_BY_EXCHANGE.get(exchange.name.upper(), "NASDAQ_RTH")
        )
        session_name = str(
            session_payload.get("name")
            or (
                payload.get("session_name", default_session_name)
                if index_preset
                else _payload_or_env(payload, "session_name", "SESSION_NAME", default_session_name)
            )
            or default_session_name
        ).strip().upper()
        if index_preset:
            normal = index_preset.sessions.normal_signal
            session_profile = {
                "enabled": True,
                "start": f"{normal[:2]}:{normal[2:4]}",
                "end": f"{normal[5:7]}:{normal[7:9]}",
                "timezone": INDEX_STRONG_SIGNAL_CLOCK,
            }
        else:
            session_profile = SESSION_CONFIG.get(session_name, SESSION_CONFIG["NASDAQ_RTH"])
        session_start = _time_text(session_payload.get("start") or (
            payload.get("session_start", session_profile.get("start"))
            if index_preset
            else _payload_or_env(payload, "session_start", "SESSION_START", session_profile.get("start"))
        ))
        session_end = _time_text(session_payload.get("end") or (
            payload.get("session_end", session_profile.get("end"))
            if index_preset
            else _payload_or_env(payload, "session_end", "SESSION_END", session_profile.get("end"))
        ))
        session_enabled = _safe_bool(
            session_payload.get("enabled", payload.get("session_enabled")),
            _safe_bool(_env("SESSION_ENABLED"), bool(session_profile.get("enabled", True))),
        )
        session_timezone = (
            INDEX_STRONG_SIGNAL_CLOCK
            if index_preset
            else str(
                session_payload.get("timezone")
                or _payload_or_env(payload, "session_timezone", "SESSION_TIMEZONE", session_profile.get("timezone"))
                or "MT5"
            )
        )
        session = SessionFilterConfig(
            name=session_name,
            enabled=session_enabled,
            start=_parse_time(session_start),
            end=_parse_time(session_end),
            timezone=session_timezone,
        )

        orb_payload = _nested(payload, "orb")
        orb = ORBConfig(
            or30_session=str(orb_payload.get("or30_session") or (
                payload.get("or30_session", exchange.orb30_session)
                if index_preset else _payload_or_env(payload, "or30_session", "OR30_SESSION", exchange.orb30_session)
            )),
            or60_session=str(orb_payload.get("or60_session") or (
                payload.get("or60_session", exchange.orb60_session)
                if index_preset else _payload_or_env(payload, "or60_session", "OR60_SESSION", exchange.orb60_session)
            )),
            orb3_session=str(orb_payload.get("orb3_session") or exchange.orb3_session),
            after_first_candle_session=str(orb_payload.get("after_first_candle_session") or exchange.after_first_candle_session),
            hide_or30_inside=str(orb_payload.get("hide_or30_inside", "nan")),
            hide_or60_inside=str(orb_payload.get("hide_or60_inside", "nan")),
            narrow_threshold=orb_payload.get("narrow_threshold"),
            strong_session=str(orb_payload.get("strong_session") or (
                payload.get("strong_session", exchange.strong_session)
                if index_preset else _payload_or_env(payload, "strong_session", "STRONG_SESSION", exchange.strong_session)
            )),
            strong_strategy_enabled=_safe_bool(orb_payload.get("strong_strategy_enabled", payload.get("strong_strategy_enabled")), _safe_bool(_env("STRONG_ENABLED"), True)),
            open_strong_pdhl_break_enabled=_safe_bool(orb_payload.get("open_strong_pdhl_break_enabled"), True),
        )

        momentum_payload = _nested(payload, "momentum")
        momentum = MomentumConfig(
            session_start=_parse_time(momentum_payload.get("session_start") or session_start) if session.enabled else None,
            session_end=_parse_time(momentum_payload.get("session_end") or session_end) if session.enabled else None,
            session_timezone=(
                INDEX_STRONG_SIGNAL_CLOCK
                if index_preset
                else str(momentum_payload.get("session_timezone") or session.timezone or "MT5")
            ),
            weekdays_only=_safe_bool(momentum_payload.get("weekdays_only", payload.get("weekdays_only")), _safe_bool(_env("WEEKDAYS_ONLY"), True)),
            level_strategy_enabled=_safe_bool(momentum_payload.get("level_strategy_enabled"), True),
            strong_signal_enabled=_safe_bool(momentum_payload.get("strong_signal_enabled"), True),
            medium_timeframe_momentum_enabled=_safe_bool(momentum_payload.get("medium_timeframe_momentum_enabled"), True),
            source_multiplier=_safe_float(
                momentum_payload.get("source_multiplier", payload.get("source_multiplier", payload.get("multiplier", 1.0))),
                1.0,
                minimum=0,
            ),
            macd_limit_value=_safe_float(momentum_payload.get("macd_limit_value"), 1.0, minimum=0),
            macd_histogram_limit_value=_safe_float(momentum_payload.get("macd_histogram_limit_value"), 1.0, minimum=0),
            supertrend_factor=_safe_float(momentum_payload.get("supertrend_factor"), 2.5, minimum=0),
            squeeze_back_comparison_bars=_safe_int(momentum_payload.get("squeeze_back_comparison_bars"), 15, minimum=1),
            previous_candle_extreme_bars=_safe_int(momentum_payload.get("previous_candle_extreme_bars"), 15, minimum=1),
        )

        volume_payload = _nested(payload, "volume_filter") or _nested(payload, "volume")
        volume_filter = VolumeConfig(
            high_volume_enabled=_safe_bool(volume_payload.get("high_volume_enabled", payload.get("high_volume_enabled")), _safe_bool(_env("HIGH_VOLUME_ENABLED"), True)),
            min_base_volume=_safe_float(volume_payload.get("min_base_volume", _payload_or_env(payload, "min_base_volume", "MIN_BASE_VOLUME", 80_000)), 80_000, minimum=0),
            max_base_volume=_safe_float(volume_payload.get("max_base_volume", _payload_or_env(payload, "max_base_volume", "MAX_BASE_VOLUME", 130_000)), 130_000, minimum=0),
            input_volume_to_signal=_safe_bool(volume_payload.get("input_volume_to_signal"), True),
        )

        risk_payload = _nested(payload, "risk")
        preset_risk = index_preset.risk if index_preset else None
        quantity = _payload_or_env(payload, "quantity", "QUANTITY")
        configured_volume = _safe_float(payload.get("volume"), default_volume, minimum=0.01)
        risk = RiskConfig(
            stop_loss=cls._risk_setting({**payload, **risk_payload}, "stop_loss", STOP_LOSS_TYPES),
            take_profit=cls._risk_setting({**payload, **risk_payload}, "take_profit", TAKE_PROFIT_TYPES),
            quantity=_safe_float(quantity, configured_volume, minimum=0.01) if quantity not in (None, "") else configured_volume,
            medium_risk_reward=_safe_float(risk_payload.get("medium_risk_reward"), 1.0, minimum=0),
            strong_risk_reward_add=_safe_float(risk_payload.get("strong_risk_reward_add", payload.get("strong_risk_reward")), preset_risk.strong_risk_reward if preset_risk else 1.5, minimum=0),
            very_strong_risk_reward=_safe_float(risk_payload.get("very_strong_risk_reward"), 2.0, minimum=0),
            exit_after_entry_minutes=_safe_int(risk_payload.get("exit_after_entry_minutes", payload.get("exit_after_entry_minutes")), preset_risk.exit_after_entry_minutes if preset_risk else 90, minimum=0),
            lockout_after_close_minutes=_safe_int(risk_payload.get("lockout_after_close_minutes", payload.get("lockout_after_close_minutes")), preset_risk.lockout_after_close_minutes if preset_risk else 16, minimum=0),
            max_trades_per_day=_safe_int(risk_payload.get("max_trades_per_day", payload.get("max_trades_per_day")), preset_risk.max_trades_per_day if preset_risk else 4, minimum=1),
            minutes_before_market_close_exit=_safe_int(risk_payload.get("minutes_before_market_close_exit", payload.get("minutes_before_market_close_exit")), preset_risk.exit_before_close_minutes if preset_risk else 6, minimum=0),
            money_to_risk_per_trade=_safe_float(
                risk_payload.get("money_to_risk_per_trade")
                or _payload_or_env(payload, "money_to_risk_per_trade", "MONEY_TO_RISK_PER_TRADE", preset_risk.money_risk_per_trade if preset_risk else 15.0),
                preset_risk.money_risk_per_trade if preset_risk else 15.0,
                minimum=0,
            ),
            signal_type_risk_multiplier=_safe_float(
                risk_payload.get("signal_type_risk_multiplier")
                or _payload_or_env(payload, "signal_type_risk_multiplier", "SIGNAL_TYPE_RISK_MULTIPLIER", 0.5),
                0.5,
                minimum=0,
            ),
        )
        quantity_payload = _nested(payload, "quantity_config")
        preset_quantity = index_preset.quantity if index_preset else QuantityConfig()
        quantity_config = QuantityConfig(
            lot_increment=_safe_float(quantity_payload.get("lot_increment", payload.get("lot_increment")), preset_quantity.lot_increment, minimum=0.00000001),
            minimum_lot=_safe_float(quantity_payload.get("minimum_lot", payload.get("minimum_lot")), preset_quantity.minimum_lot, minimum=0.00000001),
            maximum_lot=_safe_float(quantity_payload.get("maximum_lot", payload.get("maximum_lot")), preset_quantity.maximum_lot, minimum=0.00000001),
            cash_per_point_per_lot=_safe_float(quantity_payload.get("cash_per_point_per_lot", payload.get("cash_per_point_per_lot")), preset_quantity.cash_per_point_per_lot, minimum=0.00000001),
        )

        dashboard = _coerce_dataclass(DashboardConfig, _nested(payload, "dashboard"))
        option = _coerce_dataclass(OptionConfig, _nested(payload, "option"))

        return cls(
            name=str(payload.get("name") or (
                "IndexStrongSignal" if strategy_type == "index_strong_signal"
                else "EMA Crossover" if strategy_type == "ema_crossover"
                else "EMA Crossover"
            )),
            strategy_type=strategy_type,
            index_name=index_name,
            symbol=str(payload.get("symbol") or default_symbol).strip(),
            timeframe=str(payload.get("timeframe", default_timeframe)).strip().upper(),
            volume=configured_volume,
            fast_ema=_safe_int(payload.get("fast_ema"), 9, minimum=1),
            slow_ema=_safe_int(payload.get("slow_ema"), 21, minimum=2),
            poll_seconds=_safe_int(payload.get("poll_seconds"), 10, minimum=1),
            trade_enabled=_safe_bool(payload.get("trade_enabled"), False),
            bars=_safe_int(_payload_or_env(payload, "bars", "BARS", 250), 250, minimum=100, maximum=5000),
            exchange=exchange,
            session=session,
            orb=orb,
            momentum=momentum,
            risk=risk,
            quantity_config=quantity_config,
            volume_filter=volume_filter,
            dashboard=dashboard,
            option=option,
            signal_recorder=signal_recorder or payload.get("signal_recorder"),
            order_recorder=order_recorder or payload.get("order_recorder"),
        )

    @staticmethod
    def _risk_setting(payload: dict[str, Any], prefix: str, valid_types: set[str]) -> RiskRule:
        nested = payload.get(prefix)
        if isinstance(nested, RiskRule):
            return nested
        if isinstance(nested, dict) and f"{prefix}_type" not in payload:
            payload = {
                **payload,
                f"{prefix}_type": nested.get("type"),
                f"{prefix}_value": nested.get("value"),
            }
        env_prefix = prefix.upper()
        raw_type = str(_payload_or_env(payload, f"{prefix}_type", f"{env_prefix}_TYPE", "none")).strip().lower()
        if raw_type not in valid_types:
            raise ValueError(f"Invalid {prefix.replace('_', ' ')} type: {raw_type}")
        if raw_type in {"none", "psar"}:
            return RiskRule(raw_type, 0.0)
        value = _safe_float(_payload_or_env(payload, f"{prefix}_value", f"{env_prefix}_VALUE", 0.0), 0.0, minimum=0.0)
        if value <= 0:
            return RiskRule("none", 0.0)
        return RiskRule(raw_type, value)

    def validate(self) -> None:
        if not self.symbol:
            raise ValueError("Symbol is required")
        if self.strategy_type == "ema_crossover" and self.fast_ema >= self.slow_ema:
            raise ValueError("Fast EMA must be lower than Slow EMA")
        if self.volume_filter.max_base_volume < self.volume_filter.min_base_volume:
            raise ValueError("Maximum base volume must be greater than or equal to minimum base volume")
        if self.quantity_config.maximum_lot < self.quantity_config.minimum_lot:
            raise ValueError("Maximum lot must be greater than or equal to minimum lot")

    def to_candle_request(self):
        from config.index_strong_signal_presets import INDEX_STRONG_SIGNAL_CLOCK
        from strategies.indicators import CandleRequest

        session_start = self.momentum.session_start
        if self.strategy_type == "index_strong_signal":
            # Fetch from the exchange cash-session open so the chart and ORB
            # calculations include the opening candles. Signal eligibility is
            # still controlled separately by exchange.normal_session.
            cash_session_start = str(self.exchange.orb60_session).split("-", 1)[0]
            session_start = _parse_time(cash_session_start)

        return CandleRequest(
            symbol=self.symbol,
            timeframe=self.timeframe,
            bars=self.bars,
            exchange=self.exchange.name,
            session_start=session_start,
            session_end=self.momentum.session_end,
            # Compare Pine HHMM values directly with the unconverted MT5
            # source_time. The user adjusts preset values for a broker clock.
            session_timezone=INDEX_STRONG_SIGNAL_CLOCK if self.strategy_type == "index_strong_signal" else self.momentum.session_timezone,
            weekdays_only=self.momentum.weekdays_only,
        )

    def to_momentum_config(self) -> MomentumConfig:
        return self.momentum

    def to_risk_config(self) -> RiskConfig:
        return self.risk

    def to_dict(self) -> dict[str, Any]:
        def encode(value: Any) -> Any:
            if callable(value):
                return value
            if isinstance(value, time):
                return value.strftime("%H:%M")
            if is_dataclass(value):
                return {key: encode(item) for key, item in asdict(value).items()}
            if isinstance(value, dict):
                return {key: encode(item) for key, item in value.items()}
            if isinstance(value, list):
                return [encode(item) for item in value]
            return value

        return encode(self)

    def to_runtime_dict(self) -> dict[str, Any]:
        data = self.to_dict()
        data.update(
            {
                "exchange": self.exchange.name,
                "exchange_profile": asdict(self.exchange),
                "index_name": self.index_name,
                "session": self.session.as_dict(),
                "session_name": self.session.name,
                "session_enabled": self.session.enabled,
                "session_start": _time_text(self.momentum.session_start),
                "session_end": _time_text(self.momentum.session_end),
                "session_timezone": self.momentum.session_timezone,
                "weekdays_only": self.momentum.weekdays_only,
                "high_volume_enabled": self.volume_filter.high_volume_enabled,
                "min_base_volume": self.volume_filter.min_base_volume,
                "max_base_volume": self.volume_filter.max_base_volume,
                "or30_session": self.orb.or30_session,
                "or60_session": self.orb.or60_session,
                "strong_session": self.orb.strong_session,
                "strong_strategy_enabled": self.orb.strong_strategy_enabled,
                "stop_loss": self.risk.stop_loss.as_dict(),
                "take_profit": self.risk.take_profit.as_dict(),
                "quantity": self.risk.quantity,
                "money_to_risk_per_trade": self.risk.money_to_risk_per_trade,
                "signal_type_risk_multiplier": self.risk.signal_type_risk_multiplier,
                "lot_increment": self.quantity_config.lot_increment,
                "minimum_lot": self.quantity_config.minimum_lot,
                "maximum_lot": self.quantity_config.maximum_lot,
                "cash_per_point_per_lot": self.quantity_config.cash_per_point_per_lot,
            }
        )
        if self.signal_recorder is not None:
            data["signal_recorder"] = self.signal_recorder
        if self.order_recorder is not None:
            data["order_recorder"] = self.order_recorder
        return data

    def to_storage_dict(self) -> dict[str, Any]:
        return {
            key: value
            for key, value in self.to_runtime_dict().items()
            if not callable(value) and key not in {"signal_recorder", "order_recorder"}
        }

    def to_json(self, **dumps_kwargs: Any) -> str:
        kwargs = {"indent": 2, "sort_keys": True}
        kwargs.update(dumps_kwargs)
        return json.dumps(self.to_storage_dict(), **kwargs)

    def save(self, path: str | Path) -> None:
        target = Path(path)
        if target.suffix.lower() in {".yaml", ".yml"}:
            try:
                import yaml
            except ImportError as exc:  # pragma: no cover
                raise ValueError("PyYAML is required to save YAML strategy config") from exc
            target.write_text(yaml.safe_dump(self.to_storage_dict(), sort_keys=True), encoding="utf-8")
            return
        target.write_text(self.to_json(), encoding="utf-8")

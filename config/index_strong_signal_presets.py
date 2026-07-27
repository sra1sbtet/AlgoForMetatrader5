"""Typed Pine-compatible presets for IndexStrongSignal."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


# IndexStrongSignal compares the configured Pine HHMM values directly with the
# MT5 adapter's source_time. No local, exchange, or named-timezone conversion is
# applied. Users may adjust the HHMM presets to match their broker/feed clock.
INDEX_STRONG_SIGNAL_CLOCK = "MT5"


@dataclass(frozen=True)
class IndexSessionPreset:
    normal_signal: str
    orb60: str
    orb30: str
    orb3: str
    after_first_candle: str
    strong_session: str
    market_close_hour: int
    market_close_minute: int
    brn_multiplier: int


@dataclass(frozen=True)
class RiskManagementPreset:
    strong_risk_reward: float = 2.0
    exit_before_close_minutes: int = 6
    max_trades_per_day: int = 4
    lockout_after_close_minutes: int = 16
    exit_after_entry_minutes: int = 90
    money_risk_per_trade: float = 20.0


@dataclass(frozen=True)
class QuantityPreset:
    lot_increment: float = 0.01
    minimum_lot: float = 0.01
    maximum_lot: float = 0.50
    cash_per_point_per_lot: float = 1.0


@dataclass(frozen=True)
class InstrumentPreset:
    suggested_symbol: str
    timeframe: str = "M3"


@dataclass(frozen=True)
class IndexStrongSignalPreset:
    index_name: str
    instrument: InstrumentPreset
    sessions: IndexSessionPreset
    risk: RiskManagementPreset = RiskManagementPreset()
    quantity: QuantityPreset = QuantityPreset()

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _preset(
    index_name: str,
    suggested_symbol: str,
    sessions: IndexSessionPreset,
) -> IndexStrongSignalPreset:
    return IndexStrongSignalPreset(
        index_name=index_name,
        instrument=InstrumentPreset(suggested_symbol=suggested_symbol),
        sessions=sessions,
    )


# Timings use the MT5 feed clock. The U.S. cash-session presets below are
# converted from New York daylight time (UTC-4) to the UTC+3 MT5 server clock.
INDEX_STRONG_SIGNAL_PRESETS: dict[str, IndexStrongSignalPreset] = {
    "NIFTY": _preset(
        "NIFTY", "NIFTY",
        IndexSessionPreset("0921-1515", "0915-1015", "0915-0945", "0915-0918", "0918-0945", "0945-1515", 15, 30, 100),
    ),
    "BANKNIFTY": _preset(
        "BANKNIFTY", "BANKNIFTY",
        IndexSessionPreset("0921-1515", "0915-1015", "0915-0945", "0915-0918", "0918-0945", "0945-1515", 15, 30, 500),
    ),
    "NASDAQ": _preset(
        "NASDAQ", "US100Cash",
        IndexSessionPreset("1636-2245", "1630-1730", "1630-1700", "1630-1633", "1633-1700", "1700-2245", 23, 0, 100),
    ),
    "DOWJONES": _preset(
        "DOWJONES", "US30Cash",
        IndexSessionPreset("1636-2245", "1630-1730", "1630-1700", "1630-1633", "1633-1700", "1700-2045", 23, 0, 500),
    ),
    "DAX": _preset(
        "DAX", "GER40Cash",
        IndexSessionPreset("1006-1715", "1000-1100", "1000-1030", "1000-1003", "1003-1030", "1030-1715", 17, 15, 100),
    ),
    "NIKKI": _preset(
        "NIKKI", "JP225Cash",
        IndexSessionPreset("0306-0915", "0300-0400", "0300-0330", "0300-0303", "0303-0330", "0330-0915", 9, 30, 500),
    ),
}

INDEX_NAME_ALIASES = {
    "DJI": "DOWJONES",
    "DJIA": "DOWJONES",
    "DOW JONES": "DOWJONES",
    "NIKKEI": "NIKKI",
    "NIKKEI225": "NIKKI",
}


def normalize_index_name(value: Any) -> str:
    name = str(value or "NASDAQ").strip().upper()
    return INDEX_NAME_ALIASES.get(name, name)


def get_index_strong_signal_preset(value: Any) -> IndexStrongSignalPreset:
    name = normalize_index_name(value)
    try:
        return INDEX_STRONG_SIGNAL_PRESETS[name]
    except KeyError as exc:
        available = ", ".join(INDEX_STRONG_SIGNAL_PRESETS)
        raise ValueError(f"Unsupported IndexStrongSignal index '{name}'. Available indexes: {available}") from exc


def public_index_strong_signal_presets() -> list[dict[str, Any]]:
    return [preset.as_dict() for preset in INDEX_STRONG_SIGNAL_PRESETS.values()]

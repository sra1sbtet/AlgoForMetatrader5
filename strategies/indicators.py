from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import time, timedelta, timezone
from typing import Any

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class CandleRequest:
    symbol: str
    timeframe: str = "M5"
    bars: int = 250
    exchange: str | None = None
    session_start: time | None = None
    session_end: time | None = None
    session_timezone: str | None = "MT5"
    weekdays_only: bool = True


def parse_session(session: str) -> tuple[time, time]:
    text = str(session).strip()
    if "-" not in text:
        raise ValueError("Session must use HH:MM-HH:MM or HHMM-HHMM")
    left, right = text.split("-", 1)

    def parse_one(value: str) -> time:
        value = value.strip()
        if ":" not in value:
            value = value.zfill(4)
            value = f"{value[:2]}:{value[2:]}"
        hour, minute = value.split(":", 1)
        return time(int(hour), int(minute))

    return parse_one(left), parse_one(right)


def _is_source_timezone(value: str | None) -> bool:
    text = str(value or "MT5").strip().upper()
    return text in {"", "MT5", "SOURCE", "BROKER", "SERVER"}


def _timezone_value(value: str | None):
    text = str(value or "MT5").strip()
    upper = text.upper()
    if upper in {"UTC", "Z"}:
        return "UTC"

    match = re.fullmatch(r"(?:UTC)?([+-])(\d{1,2})(?::?(\d{2}))?", text, re.IGNORECASE)
    if match:
        sign = 1 if match.group(1) == "+" else -1
        hours = int(match.group(2))
        minutes = int(match.group(3) or 0)
        return timezone(sign * timedelta(hours=hours, minutes=minutes))

    return text


def _looks_numeric(values: pd.Series) -> bool:
    present = values.dropna()
    if present.empty:
        return False
    parsed = pd.to_numeric(present, errors="coerce")
    return bool(parsed.notna().all())


def _epoch_unit(values: pd.Series) -> str:
    numeric = pd.to_numeric(values, errors="coerce").dropna().abs()
    if numeric.empty:
        return "s"
    return "ms" if numeric.median() > 100_000_000_000 else "s"


def _parse_datetimes(values: Any, *, utc: bool = False) -> pd.Series:
    series = pd.Series(values)
    if _looks_numeric(series):
        numeric = pd.to_numeric(series, errors="coerce")
        return pd.Series(pd.to_datetime(numeric, unit=_epoch_unit(numeric), utc=utc, errors="coerce"))
    return pd.Series(pd.to_datetime(series, utc=utc, errors="coerce"))


def _format_datetimes(values: pd.Series) -> pd.Series:
    return values.dt.strftime("%Y-%m-%d %H:%M:%S")


def _utc_index(data: pd.DataFrame) -> pd.DatetimeIndex | None:
    if "time_utc" in data.columns:
        parsed = _parse_datetimes(data["time_utc"], utc=True)
        return pd.DatetimeIndex(parsed)
    if "time_epoch" in data.columns:
        parsed = _parse_datetimes(data["time_epoch"], utc=True)
        return pd.DatetimeIndex(parsed)
    if isinstance(data.index, pd.DatetimeIndex) and data.index.tz is not None:
        return data.index.tz_convert("UTC")
    return None


def _source_clock_index(data: pd.DataFrame) -> pd.DatetimeIndex:
    if "source_time" in data.columns:
        return pd.DatetimeIndex(_parse_datetimes(data["source_time"]))
    if isinstance(data.index, pd.DatetimeIndex):
        return data.index
    return pd.DatetimeIndex(pd.to_datetime(data.index, errors="coerce"))


def _session_clock_index(data: pd.DataFrame, session_timezone: str | None) -> tuple[pd.DatetimeIndex, bool, str]:
    if _is_source_timezone(session_timezone):
        return _source_clock_index(data), False, "MT5"

    current_timezone = str(data.attrs.get("session_timezone") or "").strip()
    requested_timezone = str(session_timezone or "").strip()
    if current_timezone and current_timezone.casefold() == requested_timezone.casefold():
        return _source_clock_index(data), False, current_timezone

    target_timezone = _timezone_value(session_timezone)
    utc_index = _utc_index(data)
    if utc_index is None:
        base_index = _source_clock_index(data)
        if base_index.tz is None:
            base_index = base_index.tz_localize("UTC")
        utc_index = base_index.tz_convert("UTC")

    return utc_index.tz_convert(target_timezone), True, str(session_timezone)


def normalize_ohlcv(candles: list[dict[str, Any]] | pd.DataFrame) -> pd.DataFrame:
    """Convert MT5 candle records into a clean OHLCV frame for strategies."""
    data = candles.copy() if isinstance(candles, pd.DataFrame) else pd.DataFrame(candles)
    if data.empty:
        return data

    data.columns = [str(column).strip().lower() for column in data.columns]
    time_column = next(
        (column for column in ("source_time", "time", "datetime", "timestamp") if column in data.columns),
        None,
    )
    if time_column in data.columns:
        timestamps = _parse_datetimes(data[time_column])
        valid = timestamps.notna()
        data = data.loc[valid.to_numpy()].copy()
        timestamps = timestamps.loc[valid].reset_index(drop=True)
        data.index = pd.DatetimeIndex(timestamps)
        data.index.name = "time"
        if "source_time" not in data.columns:
            data["source_time"] = _format_datetimes(pd.Series(data.index, index=data.index)).to_numpy()
        if "time_utc" not in data.columns:
            if "time_epoch" in data.columns:
                utc_values = _parse_datetimes(data["time_epoch"], utc=True)
                data["time_utc"] = utc_values.dt.strftime("%Y-%m-%d %H:%M:%S%z").to_numpy()
            elif time_column in {"time", "timestamp"} and _looks_numeric(pd.Series(data[time_column])):
                utc_values = _parse_datetimes(data[time_column], utc=True)
                data["time_utc"] = utc_values.dt.strftime("%Y-%m-%d %H:%M:%S%z").to_numpy()
        data = data.sort_index()

    for column in ("open", "high", "low", "close", "volume", "tick_volume", "real_volume"):
        if column in data.columns:
            data[column] = pd.to_numeric(data[column], errors="coerce")

    required = ["open", "high", "low", "close"]
    missing = [column for column in required if column not in data.columns]
    if missing:
        raise ValueError(f"Missing required OHLC columns: {missing}")

    data = data.dropna(subset=required)
    if "volume" not in data.columns:
        real_volume = data.get("real_volume", pd.Series(0, index=data.index)).fillna(0)
        tick_volume = data.get("tick_volume", pd.Series(0, index=data.index)).fillna(0)
        data["volume"] = real_volume.where(real_volume > 0, tick_volume)
    data["volume"] = data["volume"].fillna(0)
    return data


def filter_session(
    data: pd.DataFrame,
    *,
    session_start: time | None = None,
    session_end: time | None = None,
    session_timezone: str | None = "MT5",
    weekdays_only: bool = True,
) -> pd.DataFrame:
    """Apply optional exchange/session timing to an OHLCV frame."""
    #before = len(data)
    if data.empty or not isinstance(data.index, pd.DatetimeIndex):
        return data

    out = data.copy()
    session_index, relabel_index, timezone_label = _session_clock_index(out, session_timezone)
    session_series = pd.Series(session_index, index=out.index)
    keep = session_series.notna()
    if weekdays_only:
        keep &= session_series.dt.dayofweek < 5
    if session_start and session_end:
        clock = session_series.dt.time
        if session_start <= session_end:
            keep &= (clock >= session_start) & (clock <= session_end)
        else:
            keep &= (clock >= session_start) | (clock <= session_end)
    keep_values = keep.to_numpy()
    filtered_index = pd.DatetimeIndex(session_series.iloc[keep_values])
    out = out.loc[keep_values].copy()
    if relabel_index:
        if filtered_index.tz is not None:
            filtered_index = filtered_index.tz_localize(None)
        out.index = filtered_index
        out.index.name = data.index.name or "time"
        out["source_time"] = _format_datetimes(pd.Series(out.index, index=out.index)).to_numpy()
    out.attrs["session_timezone"] = timezone_label
    #after = len(out)
    #print(f"Filtered session {before} -> {after} ({timezone_label})")
    return out


def fetch_ohlcv(mt5_service, request: CandleRequest):
    """Pull candles from MT5 and return the original MT5 result plus normalized data."""
    raw_bars = request.bars
    if request.session_start and request.session_end:
        raw_bars = min(5000, max(request.bars * 6, request.bars + 500))
    result = mt5_service.candles(request.symbol, request.timeframe, raw_bars)
    if not result.ok:
        return result, pd.DataFrame()

    data = normalize_ohlcv(result.data)
    data = filter_session(
        data,
        session_start=request.session_start,
        session_end=request.session_end,
        session_timezone=request.session_timezone,
        weekdays_only=request.weekdays_only,
    )
    if request.exchange:
        data["exchange"] = request.exchange
    data["symbol"] = request.symbol
    data["timeframe"] = request.timeframe.upper()
    return result, data.tail(request.bars)

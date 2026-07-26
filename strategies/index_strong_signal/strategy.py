"""Technical calculations and final strong-signal flags for IndexStrongSignal."""
from __future__ import annotations

from typing import Any

import pandas as pd
import pandas_ta as ta

from strategies.index_strong_signal.data import Settings
from strategies.indicators import parse_session


def _inside(index: pd.DatetimeIndex, value: str) -> pd.Series:
    start, end = parse_session(value)
    clocks = index.time
    # Pine sessions include the opening boundary and exclude the ending
    # boundary. For example, 0300-0303 on M3 contains only the 03:00 candle.
    values = [(start <= item < end) if start <= end else (item >= start or item < end) for item in clocks]
    return pd.Series(values, index=index)


def _column(frame: pd.DataFrame, prefix: str) -> pd.Series:
    name = next((name for name in frame.columns if str(name).startswith(prefix)), None)
    if name is None:
        raise ValueError(f"Missing pandas_ta indicator column {prefix}")
    return frame[name]


def _session_range(data: pd.DataFrame, session: str) -> tuple[pd.Series, pd.Series]:
    active = _inside(data.index, session)
    selected = data.loc[active, ["high", "low"]]
    day = pd.Series(data.index.normalize(), index=data.index)
    highs = selected.high.groupby(selected.index.normalize()).max()
    lows = selected.low.groupby(selected.index.normalize()).min()
    return day.map(highs).mask(active), day.map(lows).mask(active)


def calculate_index_strong_signal(
    data: pd.DataFrame,
    exchange: Any = "NIFTY",
    *,
    settings: Settings | None = None,
) -> pd.DataFrame:
    """Calculate technical conditions through the final ``stngby``/``stngsl`` flags.

    This is deliberately separate from risk management. The calculations use
    prior-bar indicator values exactly as the Pine strategy does.
    """
    configured = settings or Settings.for_exchange(exchange)
    out = data.copy()
    if out.empty:
        return out

    close = out.close.astype(float)
    high = out.high.astype(float)
    low = out.low.astype(float)
    previous = close.shift(1)
    scaled = close * configured.multiplier
    confirmed_scaled = previous * configured.multiplier
    out["prvsrc"] = previous

    def add_bollinger(length: int, name: str) -> None:
        base = ta.ema(close, length=length).shift(1)
        deviation = ta.stdev(close, length=length).shift(1)
        out[f"{name}u"] = base + deviation
        out[f"{name}l"] = base - deviation
        width = 200 * deviation / base
        out[f"{name}sq"] = width < width.shift(1).rolling(15, min_periods=15).min()

    add_bollinger(20, "bb")
    add_bollinger(34, "bb34")
    out["upper"] = out.bbu
    out["lower"] = out.bbl
    out["BBu0"] = out.bb34u
    out["BBl0"] = out.bb34l
    out["hghlst4"] = high.shift(2).rolling(4).max()
    out["lwslst4"] = low.shift(2).rolling(4).min()
    # Pine: prcbands = prvsrc > lower and prvsrc < upper.
    prcbands = (previous > out.lower) & (previous < out.upper)
    out["clshgr"] = (previous > out.hghlst4) & prcbands
    out["clslwr"] = (previous < out.lwslst4) & prcbands
    orb_high, orb_low = _session_range(out, configured.profile.orb30)
    # The completed 30-minute range is useful only for this market session.
    # Keep it hidden while it is still forming and after the session closes;
    # this also prevents a previous day's ORB levels appearing overnight.
    in_orb30 = _inside(out.index, configured.profile.orb30)
    in_normal_session = _inside(out.index, configured.profile.normal)
    show_orb30 = in_normal_session & ~in_orb30
    out["OrbHigh"] = orb_high.where(show_orb30)
    out["OrbLow"] = orb_low.where(show_orb30)
    out["first_high"], out["first_low"] = _session_range(out, configured.profile.first)

    day = pd.Series(out.index.normalize(), index=out.index)
    grouped = out.groupby(out.index.normalize())
    out["pdh"] = day.map(grouped.high.max().shift(1))
    out["pdl"] = day.map(grouped.low.min().shift(1))
    out["dayopen"] = day.map(grouped.open.first())

    def add_dmi(length: int, smooth: int, suffix: str) -> None:
        value = ta.adx(high, low, close, length=length, signal_length=smooth)
        out[f"dip{suffix}"] = _column(value, "DMP_").shift(1)
        out[f"dim{suffix}"] = _column(value, "DMN_").shift(1)
        out[f"adx{suffix}"] = _column(value, "ADX_").shift(1)

    add_dmi(14, 8, "3")
    add_dmi(28, 16, "5")
    add_dmi(48, 24, "10")

    def add_supertrend(length: int, multiplier: float, name: str) -> None:
        value = ta.supertrend(high, low, close, length=length, multiplier=multiplier)
        out[name] = _column(value, "SUPERT_").shift(1)

    add_supertrend(20, 2.5, "ST3m")
    add_supertrend(30, 3.0, "ST5m")
    add_supertrend(70, 2.5, "ST10m")

    def add_macd(fast: int, slow: int, signal: int, suffix: str) -> None:
        value = ta.macd(scaled, fast=fast, slow=slow, signal=signal)
        out[f"macd{suffix}"] = _column(value, "MACD_").shift(1)
        out[f"sign{suffix}"] = _column(value, "MACDs_").shift(1)
        out[f"hist{suffix}"] = _column(value, "MACDh_").shift(1)

    add_macd(12, 26, 9, "3m")
    add_macd(20, 44, 15, "5m")
    add_macd(41, 89, 31, "10m")
    out["rsi3"] = ta.rsi(scaled, length=14).shift(1)
    out["rsi5"] = ta.rsi(scaled, length=24).shift(1)
    out["rsi10"] = ta.rsi(scaled, length=48).shift(1)

    # Entry signals are evaluated when a new candle opens, using only the
    # previous, fully confirmed candle. Indicator series are shifted above;
    # price comparisons must use that same confirmed candle as well.
    above_20 = confirmed_scaled >= out.upper
    below_20 = confirmed_scaled <= out.lower
    macd_value = configured.macd_value
    macd_hist = configured.macd_hist
    level_buy_3 = (out.macd3m >= 0) & (out.adx3 >= 15) & (confirmed_scaled >= out.ST3m) & (out.rsi3 >= 60) & (out.hist3m >= 0) & above_20
    level_sell_3 = (out.macd3m <= 0) & (out.dip3 < out.dim3) & (confirmed_scaled <= out.ST3m) & (out.rsi3 <= 45) & (out.hist3m <= -macd_hist) & below_20
    level_buy_5 = (out.macd5m >= 0) & (out.adx5 >= 14) & (confirmed_scaled >= out.ST5m) & (out.rsi5 >= 60) & (out.hist5m >= 0) & above_20
    level_sell_5 = (out.macd5m <= 0) & (out.dip5 < out.dim5) & (confirmed_scaled <= out.ST5m) & (out.rsi5 <= 45) & (out.hist5m <= -macd_hist) & below_20
    strong_buy_3 = above_20 & (out.macd3m >= 3 * macd_value) & (out.macd3m >= out.sign3m) & (out.adx3 >= 20) & (confirmed_scaled >= out.ST3m) & (out.rsi3 >= 60)
    strong_sell_3 = below_20 & (out.macd3m <= -3 * macd_value) & (out.dip3 < out.dim3) & (out.macd3m <= out.sign3m) & (out.hist3m <= -3 * macd_hist) & (confirmed_scaled <= out.ST3m) & (out.rsi3 <= 40)
    strong_buy_5 = above_20 & (out.hist5m >= 2 * macd_hist) & (confirmed_scaled >= out.ST5m) & (out.rsi5 >= 60) & (out.adx5 >= 14)
    strong_sell_5 = below_20 & (out.macd5m <= -2 * macd_value) & (out.macd5m <= out.sign5m) & (out.hist5m <= -2 * macd_hist) & (confirmed_scaled <= out.ST5m) & (out.rsi5 <= 40)
    buy_10 = (out.macd10m >= 2 * macd_value) & (out.adx10 >= 14) & (confirmed_scaled >= out.ST10m) & (out.rsi10 >= 60) & (out.hist10m >= 2 * macd_hist)
    sell_10 = (out.macd10m <= -2 * macd_value) & (out.dip10 < out.dim10) & (confirmed_scaled <= out.ST10m) & (out.rsi10 <= 45) & (out.hist10m <= -2 * macd_hist)
    out["buy_score"] = sum(flag.fillna(False).astype(int) for flag in (level_buy_3, level_buy_5, strong_buy_3, strong_buy_5, buy_10))
    out["sell_score"] = sum(flag.fillna(False).astype(int) for flag in (level_sell_3, level_sell_5, strong_sell_3, strong_sell_5, sell_10))
    out["histlt"] = out.buy_score - out.sell_score
    out["histby"] = out.histlt > 1
    out["histsl"] = out.histlt < -1

    # Strong Signal code: retain the Pine names so each condition is directly
    # inspectable in chart data and debugging output.
    bars_in_session = _inside(out.index, configured.profile.strong)
    signal_timing = _inside(out.index, configured.profile.normal)
    bars_in_orb30 = _inside(out.index, configured.profile.orb30)
    bars_after_first = _inside(out.index, configured.profile.after_first)
    out["clsgrhgh"] = previous >= out.OrbHigh
    out["clslwlw"] = previous <= out.OrbLow
    out["stngby1"] = bars_in_session & out.histby & out.clsgrhgh & (previous > out.ST5m)
    out["stngsl1"] = bars_in_session & out.histsl & out.clslwlw & (previous < out.ST5m)

    out["pdhbrak1"] = (previous >= out.pdh) & out.histby & bars_in_orb30 & (previous >= out.first_high)
    out["pdlbrak1"] = (previous <= out.pdl) & out.histsl & bars_in_orb30 & (previous <= out.first_low)
    out["pdhbraksgnl"] = out.pdhbrak1 & ~out.clslwr.fillna(False)
    out["pdlbraksgnl"] = out.pdlbrak1 & ~out.clshgr.fillna(False)
    out["pdhbrak"] = (previous >= out.pdh) & out.histby & (previous >= out.first_high) & (out.dayopen >= out.pdh) & bars_after_first
    out["pdlbrak"] = (previous <= out.pdl) & out.histsl & (previous <= out.first_low) & (out.dayopen <= out.pdl) & bars_after_first

    out["lwsgnl_sprtend_buy"] = previous > out.ST3m
    out["lwsgnl_sprtend_sell"] = previous < out.ST3m
    out["mdmby1"] = out.lwsgnl_sprtend_buy & (out.pdhbraksgnl | out.pdhbrak) & signal_timing
    out["mdmsl"] = out.lwsgnl_sprtend_sell & (out.pdlbraksgnl | out.pdlbrak) & signal_timing
    out["stngby"] = out.stngby1 | out.mdmby1
    out["stngsl"] = out.stngsl1 | out.mdmsl
    return out

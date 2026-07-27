"""Close-confirmed Parabolic SAR matching ``MySAR_optimized.pine``.

Unlike a conventional PSAR, a reversal occurs only when the candle closes
beyond the projected SAR. An intrabar high/low crossing does not reverse it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def psar_stoploss(
    data: pd.DataFrame,
    start_af: float = 0.02,
    increment_af: float = 0.02,
    maximum_af: float = 0.20,
) -> pd.Series:
    """Return the active close-confirmed PSAR series for stop-loss use."""
    return close_confirmed_psar(
        data,
        start_af=start_af,
        increment_af=increment_af,
        maximum_af=maximum_af,
    )["psar"]


def close_confirmed_psar(
    data: pd.DataFrame,
    start_af: float = 0.02,
    increment_af: float = 0.02,
    maximum_af: float = 0.20,
) -> pd.DataFrame:
    """Calculate the close-confirmed PSAR from OHLC data.

    Args:
        data: DataFrame containing ``high``, ``low`` and ``close`` columns.
            Column matching is case-insensitive.
        start_af: Initial acceleration factor.
        increment_af: Acceleration added when a new extreme is reached.
        maximum_af: Maximum acceleration factor.

    Returns:
        A DataFrame, on the same index, with these columns:

        - ``psar``: active close-confirmed PSAR value
        - ``projected_psar``: constrained projection used for reversal testing
        - ``extreme_point`` and ``acceleration_factor``: internal state
        - ``bullish_mode``: nullable boolean trend state
        - ``bullish_reversal`` and ``bearish_reversal``: close-only signals

    Notes:
        The first row is uninitialized, matching Pine's ``bar_index == 1``
        initialization. This function must receive the full chronological data
        history required to build the recursive state.
    """
    if start_af <= 0 or increment_af <= 0 or maximum_af <= 0:
        raise ValueError("Acceleration factors must be positive")

    columns = {str(column).lower(): column for column in data.columns}
    missing = {"high", "low", "close"} - columns.keys()
    if missing:
        raise ValueError(f"Missing required OHLC columns: {sorted(missing)}")

    high = data[columns["high"]].to_numpy(dtype=float, copy=False)
    low = data[columns["low"]].to_numpy(dtype=float, copy=False)
    close = data[columns["close"]].to_numpy(dtype=float, copy=False)
    size = len(data)

    psar = np.full(size, np.nan)
    projected = np.full(size, np.nan)
    extreme = np.full(size, np.nan)
    acceleration = np.full(size, np.nan)
    bullish = np.full(size, False, dtype=bool)
    initialized = np.zeros(size, dtype=bool)
    bullish_reversal = np.zeros(size, dtype=bool)
    bearish_reversal = np.zeros(size, dtype=bool)

    if size >= 2:
        bullish[1] = close[1] > close[0]
        initialized[1] = True
        acceleration[1] = start_af

        if bullish[1]:
            psar[1] = low[0]
            extreme[1] = max(high[1], high[0])
        else:
            psar[1] = high[0]
            extreme[1] = min(low[1], low[0])

    for i in range(2, size):
        previous_psar = psar[i - 1]
        previous_extreme = extreme[i - 1]
        previous_af = acceleration[i - 1]
        previous_bullish = bullish[i - 1]

        next_psar = previous_psar + previous_af * (
            previous_extreme - previous_psar
        )

        if previous_bullish:
            next_psar = min(
                max(next_psar, previous_psar), low[i - 1], low[i - 2]
            )
            projected[i] = next_psar

            if close[i] < next_psar:
                bullish[i] = False
                psar[i] = max(previous_extreme, high[i])
                extreme[i] = low[i]
                acceleration[i] = start_af
                bearish_reversal[i] = True
            else:
                bullish[i] = True
                psar[i] = min(next_psar, close[i])
                if high[i] > previous_extreme:
                    extreme[i] = high[i]
                    acceleration[i] = min(
                        previous_af + increment_af, maximum_af
                    )
                else:
                    extreme[i] = previous_extreme
                    acceleration[i] = previous_af
        else:
            next_psar = max(
                min(next_psar, previous_psar), high[i - 1], high[i - 2]
            )
            projected[i] = next_psar

            if close[i] > next_psar:
                bullish[i] = True
                psar[i] = min(previous_extreme, low[i])
                extreme[i] = high[i]
                acceleration[i] = start_af
                bullish_reversal[i] = True
            else:
                bullish[i] = False
                psar[i] = max(next_psar, close[i])
                if low[i] < previous_extreme:
                    extreme[i] = low[i]
                    acceleration[i] = min(
                        previous_af + increment_af, maximum_af
                    )
                else:
                    extreme[i] = previous_extreme
                    acceleration[i] = previous_af

        initialized[i] = True

    bullish_mode = pd.array([pd.NA] * size, dtype="boolean")
    bullish_mode[initialized] = bullish[initialized]

    return pd.DataFrame(
        {
            "psar": psar,
            "projected_psar": projected,
            "extreme_point": extreme,
            "acceleration_factor": acceleration,
            "bullish_mode": bullish_mode,
            "bullish_reversal": bullish_reversal,
            "bearish_reversal": bearish_reversal,
        },
        index=data.index,
    )


def _verify_wicks_do_not_reverse() -> None:
    """Minimal behavioral check: wick penetration alone must not flip mode."""
    candles = pd.DataFrame(
        {
            "high": [10.0, 11.0, 12.0, 12.5, 12.0],
            "low": [9.0, 10.0, 10.5, 8.0, 7.0],
            "close": [9.5, 10.5, 11.5, 11.0, 7.5],
        }
    )
    result = close_confirmed_psar(candles)

    # Bar 3's low pierces SAR but its close remains above it: no reversal.
    assert candles.loc[3, "low"] < result.loc[3, "projected_psar"]
    assert bool(result.loc[3, "bullish_mode"])
    assert not bool(result.loc[3, "bearish_reversal"])

    # Bar 4 closes below projected SAR: bearish reversal is confirmed.
    assert not bool(result.loc[4, "bullish_mode"])
    assert bool(result.loc[4, "bearish_reversal"])


if __name__ == "__main__":
    _verify_wicks_do_not_reverse()
    print("Verification passed: wick-only crossings do not reverse PSAR.")

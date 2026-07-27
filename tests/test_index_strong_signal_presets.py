from __future__ import annotations

import unittest

import pandas as pd

from config.index_strong_signal_presets import (
    INDEX_STRONG_SIGNAL_CLOCK,
    INDEX_STRONG_SIGNAL_PRESETS,
    get_index_strong_signal_preset,
)
from config.models import StrategyConfig
from strategies.index_strong_signal.data import Profile, Settings
from strategies.index_strong_signal.risk import IndexStrongSignalRiskManager
from strategies.index_strong_signal.strategy import _inside, calculate_index_strong_signal
from strategies.indicators import filter_session
from strategy_runner import make_key


class IndexStrongSignalPresetTests(unittest.TestCase):
    def test_pine_values_resolve_and_survive_storage_round_trip(self) -> None:
        for name, preset in INDEX_STRONG_SIGNAL_PRESETS.items():
            with self.subTest(index=name):
                config = StrategyConfig.load(
                    {
                        "strategy_type": "index_strong_signal",
                        "index_name": name,
                        "symbol": preset.instrument.suggested_symbol,
                        "volume": 0.01,
                    }
                )
                restored = StrategyConfig.load(config.to_storage_dict())
                settings = Settings.for_strategy(restored)

                self.assertEqual(config.exchange.normal_session, preset.sessions.normal_signal)
                self.assertEqual(config.exchange.orb60_session, preset.sessions.orb60)
                self.assertEqual(config.exchange.orb30_session, preset.sessions.orb30)
                self.assertEqual(config.exchange.orb3_session, preset.sessions.orb3)
                self.assertEqual(config.exchange.strong_session, preset.sessions.strong_session)
                self.assertEqual(config.exchange.brn_multiple, preset.sessions.brn_multiplier)
                self.assertEqual(restored.exchange, config.exchange)
                self.assertEqual(restored.session, config.session)
                self.assertEqual(restored.orb, config.orb)
                self.assertEqual(config.timeframe, "M3")
                self.assertEqual(settings.money_risk, 20.0)
                self.assertEqual(settings.lot_step, 0.01)
                self.assertEqual(settings.min_lot, 0.01)
                self.assertEqual(settings.max_lot, 0.5)

    def test_aliases_are_normalized(self) -> None:
        self.assertEqual(get_index_strong_signal_preset("DJI").index_name, "DOWJONES")
        self.assertEqual(get_index_strong_signal_preset("NIKKEI").index_name, "NIKKI")

    def test_us_sessions_use_utc_plus_three_mt5_clock(self) -> None:
        nasdaq = get_index_strong_signal_preset("NASDAQ").sessions
        dow = get_index_strong_signal_preset("DOWJONES").sessions

        for sessions in (nasdaq, dow):
            self.assertEqual(sessions.normal_signal, "1636-2245")
            self.assertEqual(sessions.orb60, "1630-1730")
            self.assertEqual(sessions.orb30, "1630-1700")
            self.assertEqual(sessions.orb3, "1630-1633")
            self.assertEqual(sessions.after_first_candle, "1633-1700")
            self.assertEqual((sessions.market_close_hour, sessions.market_close_minute), (23, 0))
        self.assertEqual(nasdaq.strong_session, "1700-2245")
        self.assertEqual(dow.strong_session, "1700-2045")

    def test_pine_session_end_is_exclusive(self) -> None:
        index = pd.date_range("2026-07-24 03:00:00", periods=3, freq="3min")

        inside = _inside(index, "0300-0303")

        self.assertEqual(inside.tolist(), [True, False, False])

    def test_signal_does_not_use_current_forming_candle_prices(self) -> None:
        index = pd.date_range("2026-07-24 00:00:00", periods=300, freq="3min")
        close = pd.Series([65_000 + position * 2 for position in range(len(index))], index=index, dtype=float)
        candles = pd.DataFrame(
            {
                "open": close - 1,
                "high": close + 5,
                "low": close - 5,
                "close": close,
                "volume": 100,
            },
            index=index,
        )
        settings = Settings(
            profile=Profile("0003-2359", "0000-0030", "0000-0003", "0003-0030", "0030-2359", pd.Timestamp("23:59").time())
        )

        baseline = calculate_index_strong_signal(candles, settings=settings).iloc[-1]
        changed = candles.copy()
        changed.iloc[-1, changed.columns.get_indexer(["open", "high", "low", "close"])] = [
            80_000,
            90_000,
            40_000,
            50_000,
        ]
        recalculated = calculate_index_strong_signal(changed, settings=settings).iloc[-1]

        for column in ("buy_score", "sell_score", "stngby", "stngsl"):
            self.assertEqual(recalculated[column], baseline[column], column)

    def test_explicit_risk_and_quantity_overrides_win(self) -> None:
        config = StrategyConfig.load(
            {
                "strategy_type": "index_strong_signal",
                "index_name": "DAX",
                "symbol": "DE40",
                "strong_risk_reward": 2.5,
                "money_to_risk_per_trade": 30,
                "lot_increment": 0.1,
                "minimum_lot": 0.2,
                "maximum_lot": 2,
                "cash_per_point_per_lot": 1.5,
            }
        )
        settings = Settings.for_strategy(config)
        self.assertEqual(settings.rr, 2.5)
        self.assertEqual(settings.money_risk, 30)
        self.assertEqual(settings.lot_step, 0.1)
        self.assertEqual(settings.min_lot, 0.2)
        self.assertEqual(settings.max_lot, 2)
        self.assertEqual(settings.cash_per_point, 1.5)

    def test_strategy_key_includes_index(self) -> None:
        nasdaq = make_key("INDEX", "M3", 0.1, "index_strong_signal", "NASDAQ")
        dax = make_key("INDEX", "M3", 0.1, "index_strong_signal", "DAX")
        self.assertNotEqual(nasdaq, dax)

    def test_invalid_index_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported IndexStrongSignal index"):
            StrategyConfig.load(
                {
                    "strategy_type": "index_strong_signal",
                    "index_name": "UNKNOWN",
                    "symbol": "UNKNOWN",
                }
            )

    def test_index_strategy_always_requests_unconverted_mt5_source_clock(self) -> None:
        config = StrategyConfig.load(
            {
                "strategy_type": "index_strong_signal",
                "index_name": "NASDAQ",
                "symbol": "NAS100",
                "session_timezone": "Asia/Kolkata",
                "session": {"timezone": "America/New_York"},
                "momentum": {"session_timezone": "Europe/Berlin"},
            }
        )
        self.assertEqual(config.session.timezone, INDEX_STRONG_SIGNAL_CLOCK)
        self.assertEqual(config.momentum.session_timezone, INDEX_STRONG_SIGNAL_CLOCK)
        self.assertEqual(config.to_candle_request().session_timezone, INDEX_STRONG_SIGNAL_CLOCK)

    def test_index_strategy_fetches_from_cash_session_without_changing_signal_start(self) -> None:
        config = StrategyConfig.load(
            {
                "strategy_type": "index_strong_signal",
                "index_name": "NIKKI",
                "symbol": "JP225Cash",
            }
        )

        self.assertEqual(config.to_candle_request().session_start, pd.Timestamp("03:00").time())
        self.assertEqual(config.exchange.normal_session, "0306-0915")

    def test_mt5_session_filter_uses_source_time_without_utc_relabeling(self) -> None:
        frame = pd.DataFrame(
            {
                "source_time": ["2026-07-27 09:35:00", "2026-07-27 09:36:00"],
                "time_utc": ["2026-07-27 04:05:00+0000", "2026-07-27 04:06:00+0000"],
                "open": [1, 1],
                "high": [1, 1],
                "low": [1, 1],
                "close": [1, 1],
            }
        )
        frame.index = pd.DatetimeIndex(pd.to_datetime(frame["source_time"]))
        filtered = filter_session(
            frame,
            session_start=pd.Timestamp("09:36").time(),
            session_end=pd.Timestamp("15:45").time(),
            session_timezone=INDEX_STRONG_SIGNAL_CLOCK,
        )
        self.assertEqual(list(filtered["source_time"]), ["2026-07-27 09:36:00"])
        self.assertEqual(filtered.attrs["session_timezone"], INDEX_STRONG_SIGNAL_CLOCK)

    def test_market_close_exit_uses_supplied_mt5_clock_value_directly(self) -> None:
        settings = Settings(
            profile=Profile("0936-1545", "0930-1000", "0930-0933", "0933-1000", "1000-1545", pd.Timestamp("16:00").time()),
            close_before=6,
        )
        manager = IndexStrongSignalRiskManager(settings)
        manager.state.side = "BUY"
        manager.state.entry_time = pd.Timestamp("2026-07-27 15:00:00")
        self.assertIsNone(manager.time_exit_reason(pd.Timestamp("2026-07-27 15:53:00")))
        self.assertEqual(
            manager.time_exit_reason(pd.Timestamp("2026-07-27 15:54:00")),
            "Market-close exit",
        )


if __name__ == "__main__":
    unittest.main()

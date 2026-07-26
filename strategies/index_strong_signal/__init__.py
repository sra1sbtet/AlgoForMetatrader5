"""Public compatibility exports for the modular IndexStrongSignal strategy."""
from strategies.index_strong_signal.data import Entry, PINE_PROFILES, PositionState, Profile, RiskEvent, Settings
from strategies.index_strong_signal.main_strategy import IndexStrongSignalStrategy
from strategies.index_strong_signal.risk import IndexStrongSignalRiskManager, index_signal_pulses
from strategies.index_strong_signal.strategy import calculate_index_strong_signal

__all__ = [
    "Entry",
    "IndexStrongSignalRiskManager",
    "IndexStrongSignalStrategy",
    "PINE_PROFILES",
    "PositionState",
    "Profile",
    "RiskEvent",
    "Settings",
    "calculate_index_strong_signal",
    "index_signal_pulses",
]

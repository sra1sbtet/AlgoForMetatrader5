from __future__ import annotations


SESSION_CONFIG: dict[str, dict[str, object]] = {
    "NASDAQ_RTH": {
        "enabled": True,
        "start": "16:30",
        "end": "22:57",
        "timezone": "MT5",
    },
    "NASDAQ_EXTENDED": {
        "enabled": False,
        "start": "00:00",
        "end": "23:59",
        "timezone": "MT5",
    },
    "NSE_RTH": {
        "enabled": True,
        "start": "09:15",
        "end": "15:30",
        "timezone": "Asia/Kolkata",
    },
    "BANKNIFTY_RTH": {
        "enabled": True,
        "start": "09:15",
        "end": "15:30",
        "timezone": "Asia/Kolkata",
    },
    "DAX_RTH": {
        "enabled": True,
        "start": "09:00",
        "end": "17:30",
        "timezone": "Europe/Berlin",
    },
    "CRYPTO_24X7": {
        "enabled": False,
        "start": "00:00",
        "end": "23:59",
        "timezone": "MT5",
    },
}


DEFAULT_SESSION_BY_EXCHANGE = {
    "NASDAQ": "NASDAQ_RTH",
    "DOWJONES": "NASDAQ_RTH",
    "NIFTY": "NSE_RTH",
    "BANKNIFTY": "BANKNIFTY_RTH",
    "DAX": "DAX_RTH",
}

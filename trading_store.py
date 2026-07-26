from __future__ import annotations

import os
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import psycopg
    from psycopg.rows import dict_row
except ImportError:  # pragma: no cover - depends on local setup
    psycopg = None
    dict_row = None


BASE_DIR = Path(__file__).resolve().parent
SQLITE_PATH = BASE_DIR / "database" / "trading.db"


def source_time_fallback() -> str:
    """UTC fallback matching the time reference used by MT5 epoch data."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def database_url() -> str:
    return os.getenv("DATABASE_URL", "").strip()


def using_postgres() -> bool:
    url = database_url().lower()
    return url.startswith("postgresql://") or url.startswith("postgres://")


def database_label() -> str:
    return "PostgreSQL" if using_postgres() else f"SQLite ({SQLITE_PATH})"


def get_connection():
    if using_postgres():
        if psycopg is None:
            raise RuntimeError("psycopg is required when DATABASE_URL uses PostgreSQL")
        return psycopg.connect(database_url(), row_factory=dict_row)

    SQLITE_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def param() -> str:
    return "%s" if using_postgres() else "?"


def rows_to_dicts(rows) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def init_db() -> None:
    if using_postgres():
        statements = [
            """
            CREATE TABLE IF NOT EXISTS signals (
                id SERIAL PRIMARY KEY,
                signal_time TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                signal TEXT NOT NULL,
                price DOUBLE PRECISION
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS orders (
                id SERIAL PRIMARY KEY,
                order_time TEXT NOT NULL,
                symbol TEXT NOT NULL,
                order_type TEXT NOT NULL,
                volume DOUBLE PRECISION NOT NULL,
                ticket BIGINT,
                status TEXT,
                comment TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS strategy_configs (
                key TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                strategy_type TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                volume DOUBLE PRECISION NOT NULL,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ]
    else:
        statements = [
            """
            CREATE TABLE IF NOT EXISTS signals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                signal_time TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                signal TEXT NOT NULL,
                price REAL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_time TEXT NOT NULL,
                symbol TEXT NOT NULL,
                order_type TEXT NOT NULL,
                volume REAL NOT NULL,
                ticket INTEGER,
                status TEXT,
                comment TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS strategy_configs (
                key TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                strategy_type TEXT NOT NULL,
                symbol TEXT NOT NULL,
                timeframe TEXT NOT NULL,
                volume REAL NOT NULL,
                config_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ]

    with get_connection() as conn:
        for statement in statements:
            conn.execute(statement)


def list_signals(limit: int = 100) -> list[dict[str, Any]]:
    marker = param()
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM signals ORDER BY id DESC LIMIT {marker}",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
        return rows_to_dicts(rows)


def record_signal(
    symbol: str,
    timeframe: str,
    signal: str,
    price: float | None,
    signal_time: str | None = None,
) -> None:
    marker = param()
    recorded_time = signal_time or source_time_fallback()
    with get_connection() as conn:
        conn.execute(
            f"""
            INSERT INTO signals (signal_time, symbol, timeframe, signal, price)
            VALUES ({marker}, {marker}, {marker}, {marker}, {marker})
            """,
            (
                recorded_time,
                symbol,
                timeframe.upper(),
                signal.upper(),
                price,
            ),
        )


def clear_signals() -> int:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM signals")
        return cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0


def list_orders(limit: int = 100) -> list[dict[str, Any]]:
    marker = param()
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT * FROM orders ORDER BY id DESC LIMIT {marker}",
            (max(1, min(int(limit), 500)),),
        ).fetchall()
        return rows_to_dicts(rows)


def record_order(
    symbol: str,
    order_type: str,
    volume: float,
    ticket: int | None = None,
    status: str | None = None,
    comment: str | None = None,
    order_time: str | None = None,
) -> None:
    marker = param()
    recorded_time = order_time or source_time_fallback()
    with get_connection() as conn:
        conn.execute(
            f"""
            INSERT INTO orders (order_time, symbol, order_type, volume, ticket, status, comment)
            VALUES ({marker}, {marker}, {marker}, {marker}, {marker}, {marker}, {marker})
            """,
            (
                recorded_time,
                symbol,
                order_type.upper(),
                float(volume),
                ticket,
                status,
                comment,
            ),
        )


def clear_orders() -> int:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM orders")
        return cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0


def save_strategy_config(key: str, config: dict[str, Any]) -> None:
    marker = param()
    now = source_time_fallback()
    payload = json.dumps(config, sort_keys=True)
    with get_connection() as conn:
        if using_postgres():
            conn.execute(
                f"""
                INSERT INTO strategy_configs
                    (key, name, strategy_type, symbol, timeframe, volume, config_json, updated_at)
                VALUES ({marker}, {marker}, {marker}, {marker}, {marker}, {marker}, {marker}, {marker})
                ON CONFLICT (key) DO UPDATE SET
                    name = EXCLUDED.name,
                    strategy_type = EXCLUDED.strategy_type,
                    symbol = EXCLUDED.symbol,
                    timeframe = EXCLUDED.timeframe,
                    volume = EXCLUDED.volume,
                    config_json = EXCLUDED.config_json,
                    updated_at = EXCLUDED.updated_at
                """,
                (
                    key,
                    config.get("name", "Strategy"),
                    config.get("strategy_type", "ema_crossover"),
                    config.get("symbol", ""),
                    str(config.get("timeframe", "")).upper(),
                    float(config.get("volume", 0.01) or 0.01),
                    payload,
                    now,
                ),
            )
            return
        conn.execute(
            f"""
            INSERT OR REPLACE INTO strategy_configs
                (key, name, strategy_type, symbol, timeframe, volume, config_json, updated_at)
            VALUES ({marker}, {marker}, {marker}, {marker}, {marker}, {marker}, {marker}, {marker})
            """,
            (
                key,
                config.get("name", "Strategy"),
                config.get("strategy_type", "ema_crossover"),
                config.get("symbol", ""),
                str(config.get("timeframe", "")).upper(),
                float(config.get("volume", 0.01) or 0.01),
                payload,
                now,
            ),
        )


def load_strategy_config(key: str) -> dict[str, Any] | None:
    marker = param()
    with get_connection() as conn:
        row = conn.execute(
            f"SELECT * FROM strategy_configs WHERE key = {marker}",
            (key,),
        ).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["config"] = json.loads(data.pop("config_json"))
    return data


def delete_strategy_config(key: str) -> int:
    marker = param()
    with get_connection() as conn:
        cursor = conn.execute(f"DELETE FROM strategy_configs WHERE key = {marker}", (key,))
        return cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0


def list_strategy_configs() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM strategy_configs ORDER BY updated_at DESC").fetchall()
    out = rows_to_dicts(rows)
    for row in out:
        row["config"] = json.loads(row.pop("config_json"))
    return out

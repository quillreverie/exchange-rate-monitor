from __future__ import annotations
import sqlite3
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class AlertState:
    last_alert_epoch: int
    last_alert_direction: str
    was_exceeded: bool


class Store:
    def __init__(self, db_path: str):
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        c = self._conn
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("""
            CREATE TABLE IF NOT EXISTS price_ticks (
                pair    TEXT NOT NULL,
                date    TEXT NOT NULL,
                rate    TEXT NOT NULL,
                PRIMARY KEY (pair, date)
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS alert_state (
                pair              TEXT PRIMARY KEY,
                last_alert_epoch  INTEGER NOT NULL,
                last_alert_dir    TEXT NOT NULL,
                was_exceeded      INTEGER NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS source_fail (
                pair  TEXT PRIMARY KEY,
                count INTEGER NOT NULL DEFAULT 0
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS pending_alerts (
                seq           INTEGER PRIMARY KEY,
                pair          TEXT NOT NULL,
                message       TEXT NOT NULL,
                created_epoch INTEGER NOT NULL DEFAULT 0
            )
        """)
        # 兼容旧库：补 created_epoch 列
        cols = {row["name"] for row in c.execute("PRAGMA table_info(pending_alerts)")}
        if "created_epoch" not in cols:
            c.execute("ALTER TABLE pending_alerts ADD COLUMN created_epoch INTEGER NOT NULL DEFAULT 0")
        c.execute("""
            CREATE TABLE IF NOT EXISTS seq_counter (
                id    INTEGER PRIMARY KEY CHECK (id = 1),
                value INTEGER NOT NULL DEFAULT 0
            )
        """)
        c.execute("INSERT OR IGNORE INTO seq_counter (id, value) VALUES (1, 0)")
        c.commit()

    def record_tick(self, pair_name: str, date: str, rate: Decimal) -> None:
        self._conn.execute(
            "INSERT INTO price_ticks (pair, date, rate) VALUES (?, ?, ?) "
            "ON CONFLICT(pair, date) DO UPDATE SET rate = excluded.rate",
            (pair_name, date, str(rate)),
        )
        self._conn.commit()

    def get_window(self, pair_name: str, start_date: str, end_date: str) -> list[tuple[str, Decimal]]:
        cur = self._conn.execute(
            "SELECT date, rate FROM price_ticks "
            "WHERE pair = ? AND date BETWEEN ? AND ? ORDER BY date ASC",
            (pair_name, start_date, end_date),
        )
        return [(row["date"], Decimal(row["rate"])) for row in cur.fetchall()]

    def get_last_tick_before(self, pair_name: str, date: str) -> tuple[str, Decimal] | None:
        """严格早于 date 且最近的一条 tick；用于跳变护栏取真正上一价。"""
        cur = self._conn.execute(
            "SELECT date, rate FROM price_ticks "
            "WHERE pair = ? AND date < ? ORDER BY date DESC LIMIT 1",
            (pair_name, date),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return (row["date"], Decimal(row["rate"]))

    def get_alert_state(self, pair_name: str) -> AlertState | None:
        cur = self._conn.execute(
            "SELECT last_alert_epoch, last_alert_dir, was_exceeded FROM alert_state WHERE pair = ?",
            (pair_name,),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return AlertState(
            last_alert_epoch=row["last_alert_epoch"],
            last_alert_direction=row["last_alert_dir"],
            was_exceeded=bool(row["was_exceeded"]),
        )

    def set_alert_state(self, pair_name: str, state: AlertState) -> None:
        self._conn.execute(
            "INSERT INTO alert_state (pair, last_alert_epoch, last_alert_dir, was_exceeded) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(pair) DO UPDATE SET last_alert_epoch=excluded.last_alert_epoch, "
            "last_alert_dir=excluded.last_alert_dir, was_exceeded=excluded.was_exceeded",
            (pair_name, state.last_alert_epoch, state.last_alert_direction, int(state.was_exceeded)),
        )
        self._conn.commit()

    def increment_source_fail(self, pair_name: str) -> int:
        self._conn.execute(
            "INSERT INTO source_fail (pair, count) VALUES (?, 1) "
            "ON CONFLICT(pair) DO UPDATE SET count = count + 1",
            (pair_name,),
        )
        self._conn.commit()
        cur = self._conn.execute("SELECT count FROM source_fail WHERE pair = ?", (pair_name,))
        return cur.fetchone()["count"]

    def reset_source_fail(self, pair_name: str) -> None:
        self._conn.execute("UPDATE source_fail SET count = 0 WHERE pair = ?", (pair_name,))
        self._conn.commit()

    def next_seq(self) -> int:
        self._conn.execute("UPDATE seq_counter SET value = value + 1 WHERE id = 1")
        cur = self._conn.execute("SELECT value FROM seq_counter WHERE id = 1")
        seq = cur.fetchone()["value"]
        self._conn.commit()
        return seq

    def enqueue_pending(self, pair_name: str, message: str, seq: int, created_epoch: int = 0) -> None:
        self._conn.execute(
            "INSERT OR REPLACE INTO pending_alerts (seq, pair, message, created_epoch) "
            "VALUES (?, ?, ?, ?)",
            (seq, pair_name, message, created_epoch),
        )
        self._conn.commit()

    def drain_pending(self) -> list[tuple[int, str, str, int]]:
        cur = self._conn.execute(
            "SELECT seq, pair, message, created_epoch FROM pending_alerts ORDER BY seq ASC"
        )
        return [(row["seq"], row["pair"], row["message"], row["created_epoch"])
                for row in cur.fetchall()]

    def clear_pending(self, seq: int) -> None:
        self._conn.execute("DELETE FROM pending_alerts WHERE seq = ?", (seq,))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()
"""SQLite persistence.

Everything the loop sees and does is logged so you can later (a) backtest the
"LLM + Gemini" decisions, (b) measure which prompts add value, and (c) debug.
We store rich payloads as JSON columns to stay schema-light; the columns that
you'll actually query/filter on (symbol, ts, run_id) are first-class.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from tinywarren.models import (
    ExecutionReport,
    LLMDecision,
    MarketSnapshot,
    PortfolioState,
    RefinedPlan,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id      TEXT PRIMARY KEY,
    started_at  TEXT NOT NULL,
    mode        TEXT NOT NULL,
    dry_run     INTEGER NOT NULL,
    config      TEXT
);

CREATE TABLE IF NOT EXISTS iterations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL,
    ts          TEXT NOT NULL,
    market      TEXT,   -- MarketSnapshot JSON
    portfolio   TEXT,   -- PortfolioState JSON
    decision    TEXT,   -- LLMDecision JSON
    refined     TEXT,   -- RefinedPlan JSON
    execution   TEXT,   -- ExecutionReport JSON
    note        TEXT
);

CREATE TABLE IF NOT EXISTS gemini_qa (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL,
    ts          TEXT NOT NULL,
    prompt      TEXT NOT NULL,
    answer      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      TEXT NOT NULL,
    ts          TEXT NOT NULL,
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL,
    qty         REAL NOT NULL,
    type        TEXT NOT NULL,
    status      TEXT NOT NULL,
    order_id    TEXT,
    filled_qty  REAL,
    filled_avg_price REAL,
    reason      TEXT,
    message     TEXT
);

CREATE INDEX IF NOT EXISTS idx_iter_run ON iterations(run_id);
CREATE INDEX IF NOT EXISTS idx_orders_symbol ON orders(symbol);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(model: Any) -> Optional[str]:
    if model is None:
        return None
    if hasattr(model, "model_dump_json"):
        return model.model_dump_json()
    return json.dumps(model, default=str)


class Storage:
    def __init__(self, db_path: str | Path = "tinywarren.db"):
        self.path = str(db_path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self.conn.commit()

    # ----- run lifecycle -----
    def start_run(self, mode: str, dry_run: bool, config_json: str = "") -> str:
        run_id = uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO runs (run_id, started_at, mode, dry_run, config) VALUES (?,?,?,?,?)",
            (run_id, _now(), mode, int(dry_run), config_json),
        )
        self.conn.commit()
        return run_id

    # ----- per-iteration logging -----
    def log_iteration(
        self,
        run_id: str,
        market: Optional[MarketSnapshot] = None,
        portfolio: Optional[PortfolioState] = None,
        decision: Optional[LLMDecision] = None,
        refined: Optional[RefinedPlan] = None,
        execution: Optional[ExecutionReport] = None,
        note: str = "",
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO iterations
               (run_id, ts, market, portfolio, decision, refined, execution, note)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                run_id,
                _now(),
                _dump(market),
                _dump(portfolio),
                _dump(decision),
                _dump(refined),
                _dump(execution),
                note,
            ),
        )
        # Flatten executed orders into the orders table for easy querying.
        if execution is not None:
            for r in execution.results:
                self.conn.execute(
                    """INSERT INTO orders
                       (run_id, ts, symbol, side, qty, type, status, order_id,
                        filled_qty, filled_avg_price, reason, message)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        run_id,
                        _now(),
                        r.instruction.symbol,
                        r.instruction.side.value,
                        r.instruction.qty,
                        r.instruction.type.value,
                        r.status.value,
                        r.order_id,
                        r.filled_qty,
                        r.filled_avg_price,
                        r.instruction.reason,
                        r.message,
                    ),
                )
        self.conn.commit()
        return cur.lastrowid

    def log_gemini(self, run_id: str, prompt: str, answer: str) -> None:
        self.conn.execute(
            "INSERT INTO gemini_qa (run_id, ts, prompt, answer) VALUES (?,?,?,?)",
            (run_id, _now(), prompt, answer),
        )
        self.conn.commit()

    # ----- read helpers (handy for backtests / debugging) -----
    def recent_gemini(self, limit: int = 5) -> list[dict]:
        rows = self.conn.execute(
            "SELECT ts, prompt, answer FROM gemini_qa ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def recent_orders(self, limit: int = 20) -> list[dict]:
        rows = self.conn.execute(
            "SELECT ts, symbol, side, qty, status, filled_avg_price, reason "
            "FROM orders ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def close(self) -> None:
        self.conn.close()

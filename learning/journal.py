"""Decision journal (SQLite): predictions recorded BEFORE outcomes.

States: PENDING -> MATURED | INVALID | EXCLUDED (last two with a reason).
An outcome can only be attached once its horizon has elapsed, which is
the structural guard against look-ahead bias. Duplicates are rejected
by a content hash. Net return includes a round-trip cost in bps
(fees + spread + slippage + funding, supplied by the caller).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS decisions (
  id INTEGER PRIMARY KEY,
  ts REAL NOT NULL, symbol TEXT NOT NULL, side TEXT NOT NULL,
  confidence REAL NOT NULL, price REAL NOT NULL,
  horizon_s REAL NOT NULL, state TEXT NOT NULL DEFAULT 'PENDING',
  reason TEXT, market_json TEXT, dedupe_hash TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS outcomes (
  decision_id INTEGER PRIMARY KEY REFERENCES decisions(id),
  matured_ts REAL NOT NULL, exit_price REAL NOT NULL,
  net_return REAL NOT NULL, correct INTEGER NOT NULL
);
"""


class DecisionJournal:
    def __init__(self, path: str | Path = ":memory:"):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def log_decision(self, *, symbol: str, side: str, confidence: float,
                     price: float, horizon_s: float = 3600,
                     market: dict | None = None, ts: float | None = None) -> int | None:
        """Record a prediction. Returns id, or None for a duplicate."""
        if side not in ("buy", "sell", "hold"):
            raise ValueError(f"bad side: {side}")
        if not 0.0 <= confidence <= 1.0 or price <= 0:
            raise ValueError("confidence must be 0..1 and price > 0")
        ts = time.time() if ts is None else ts
        key = hashlib.sha256(json.dumps(
            [round(ts, 3), symbol, side, confidence, price, horizon_s],
            sort_keys=True).encode()).hexdigest()
        try:
            cur = self.db.execute(
                "INSERT INTO decisions(ts,symbol,side,confidence,price,horizon_s,"
                "market_json,dedupe_hash) VALUES(?,?,?,?,?,?,?,?)",
                (ts, symbol, side, confidence, price, horizon_s,
                 json.dumps(market or {}), key))
        except sqlite3.IntegrityError:
            return None
        self.db.commit()
        return cur.lastrowid

    def mature(self, decision_id: int, *, exit_price: float,
               cost_bps: float = 10.0, now: float | None = None) -> dict:
        """Attach the realised outcome. Refuses before the horizon ends."""
        row = self.db.execute("SELECT * FROM decisions WHERE id=?",
                              (decision_id,)).fetchone()
        if row is None:
            raise KeyError(decision_id)
        if row["state"] != "PENDING":
            raise ValueError(f"decision {decision_id} already {row['state']}")
        now = time.time() if now is None else now
        if now < row["ts"] + row["horizon_s"]:
            raise ValueError("horizon not elapsed yet (look-ahead guard)")
        move = (exit_price - row["price"]) / row["price"]
        if row["side"] == "sell":
            move = -move
        net = move - cost_bps / 10_000.0
        correct = int(net > 0) if row["side"] != "hold" else int(abs(move) < cost_bps / 10_000.0)
        self.db.execute(
            "INSERT INTO outcomes VALUES(?,?,?,?,?)",
            (decision_id, now, exit_price, net, correct))
        self.db.execute("UPDATE decisions SET state='MATURED' WHERE id=?",
                        (decision_id,))
        self.db.commit()
        return {"decision_id": decision_id, "net_return": net, "correct": bool(correct)}

    def exclude(self, decision_id: int, *, reason: str, invalid: bool = False) -> None:
        state = "INVALID" if invalid else "EXCLUDED"
        cur = self.db.execute(
            "UPDATE decisions SET state=?, reason=? WHERE id=? AND state='PENDING'",
            (state, reason, decision_id))
        if cur.rowcount == 0:
            raise ValueError(f"decision {decision_id} is not PENDING")
        self.db.commit()

    def matured(self) -> list[dict]:
        rows = self.db.execute(
            "SELECT d.side, d.confidence, d.ts, o.net_return, o.correct "
            "FROM decisions d JOIN outcomes o ON o.decision_id=d.id "
            "WHERE d.state='MATURED' ORDER BY d.ts").fetchall()
        return [dict(r) for r in rows]

    def counts(self) -> dict:
        rows = self.db.execute(
            "SELECT state, COUNT(*) n FROM decisions GROUP BY state").fetchall()
        return {r["state"]: r["n"] for r in rows}

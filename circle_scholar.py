"""
circle_scholar.py — The Scholar, Kingdom 2 edition (the Circle's chronicler /
observability layer).

Forked from K1's scholar.py to keep the kingdoms fully separated (same
reason smuggler.py -> circle_smuggler.py, witch.py -> circle_witch.py):
identical tracing logic, its own logger namespace. Unlike Witch, Scholar
never had a file-path collision risk — circle_dragon.py already passes it
an explicit, K2-scoped db_path (SCHOLAR_DB, default data2/trace2.db) rather
than relying on an internal default — so this fork is naming/namespace only,
no behavioral bug to fix.

This is the Kingdom's answer to LangSmith, but in-house, on SQLite, zero external
dependencies. It records a structured, queryable trace of EVERYTHING: every decree,
council, model call (provider/model/cost/tokens via The Smuggler), escalation,
failure, excommunication. When a multi-agent run breaks — the exact place every
rival framework becomes opaque — you can reconstruct the whole causal chain.

Design (built to survive review):
  * NON-BLOCKING: callers `record(...)` synchronously into an in-memory asyncio
    queue and return instantly. A single background writer drains the queue and
    batches inserts. The hot path never touches the disk.
  * NEVER FATAL: a tracing error (full queue, disk hiccup) is swallowed and
    counted, never propagated. Observability must not be able to crash the system
    it observes. Queue is bounded; on overflow it DROPS oldest + counts drops
    rather than blocking the producer.
  * LOW OVERHEAD: writes are batched (size- or time-triggered) in one transaction.
  * CORRELATED: every event carries run_id (a whole daemon lifetime), optional
    session_id (one council cycle), and optional parent_id (causal
    link), so you can rebuild a tree, not just a flat log.
  * QUERYABLE: helper reads to replay a run, a session, the
    spend per model, and the recent error stream.

It writes to its OWN SQLite file by default (decoupled from the Monk), but can
share the Monk's DB path if you prefer one file.
"""
from __future__ import annotations

import os
import time
import json
import uuid
import sqlite3
import asyncio
import logging
import threading
from enum import Enum
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, Optional, List

logger = logging.getLogger("Kingdom2.Scholar")


class EventKind(str, Enum):
    # lifecycle
    RUN_START = "run_start"
    RUN_STOP = "run_stop"
    SESSION_START = "session_start"
    SESSION_STOP = "session_stop"
    # orchestration
    DECREE = "decree"
    COUNCIL = "council"
    DISPATCH = "dispatch"
    GATE = "gate"
    # work
    TASK_START = "task_start"
    TASK_OK = "task_ok"
    TASK_FAIL = "task_fail"
    # model economy (from The Smuggler)
    MODEL_CALL = "model_call"
    ESCALATION = "escalation"
    RATE_LIMIT = "rate_limit"
    # self-healing
    INCIDENT = "incident"
    EXCOMMUNICATION = "excommunication"
    EMERGENCY = "emergency"
    # generic
    INFO = "info"
    ERROR = "error"


@dataclass(slots=True)
class Event:
    kind: str
    actor: str                       # which figure emitted it (e.g. "General", "Smuggler", "Witch")
    ts: float = field(default_factory=time.time)
    run_id: str = ""
    session_id: Optional[str] = None
    parent_id: Optional[str] = None
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    target: Optional[str] = None     # model_id / decree target
    severity: str = "info"           # info | warning | error | critical
    cost_usd: Optional[float] = None
    tokens: Optional[int] = None
    data: Dict[str, Any] = field(default_factory=dict)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id   TEXT PRIMARY KEY,
    ts         REAL NOT NULL,
    run_id     TEXT NOT NULL,
    session_id TEXT,
    parent_id  TEXT,
    kind       TEXT NOT NULL,
    actor      TEXT NOT NULL,
    target     TEXT,
    severity   TEXT NOT NULL,
    cost_usd   REAL,
    tokens     INTEGER,
    data       TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events (run_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_session ON events (session_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events (kind, ts);
CREATE INDEX IF NOT EXISTS idx_events_target ON events (target, ts);
"""


class Scholar:
    """
    Usage:
        scholar = Scholar(db_path="kingdom_trace.db")
        await scholar.start()
        scholar.record(EventKind.COUNCIL, actor="General", data={"tier": "routine"})
        ...
        await scholar.stop()        # flushes the tail

    `record(...)` is sync and instant. Reads are async (run off-thread).
    """
    def __init__(self, db_path: str = "kingdom_trace.db", *, run_id: Optional[str] = None,
                 max_queue: int = 10_000, batch_size: int = 200, flush_interval: float = 1.0):
        self.db_path = db_path
        self.run_id = run_id or uuid.uuid4().hex
        self.batch_size = batch_size
        self.flush_interval = flush_interval

        self._q: asyncio.Queue[Event] = asyncio.Queue(maxsize=max_queue)
        self._writer: Optional[asyncio.Task] = None
        self._stopping = asyncio.Event()
        self._dropped = 0
        self._written = 0

        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        # Guard the single connection: a cancelled writer thread, the final flush
        # thread, and close() must never touch SQLite concurrently. Post-close writes
        # become safe no-ops instead of "database is locked"/"closed database".
        self._db_lock = threading.Lock()
        self._closed = False
        logger.info(f"[SCHOLAR] Cronista pronto. run_id={self.run_id[:8]} db='{db_path}'.")

    # ---------------- lifecycle ----------------
    async def start(self):
        if self._writer is None:
            self._writer = asyncio.create_task(self._run_writer())
        self.record(EventKind.RUN_START, actor="Scholar", data={"db": self.db_path})

    async def stop(self):
        self.record(EventKind.RUN_STOP, actor="Scholar",
                    data={"written": self._written, "dropped": self._dropped})
        self._stopping.set()
        if self._writer:
            try:
                await asyncio.wait_for(self._writer, timeout=5.0)
            except asyncio.TimeoutError:
                self._writer.cancel()
                try:
                    await self._writer  # wait for the cancellation to propagate completely
                except asyncio.CancelledError:
                    pass
        # Only now is it safe to start the synchronous flush: the writer has really terminated,
        # no "database locked" collision on the SQLite connection.
        await asyncio.to_thread(self._flush_remaining_sync)
        await asyncio.to_thread(self._close_sync)
        if self._dropped:
            logger.warning(f"[SCHOLAR] {self._dropped} eventi persi per backpressure (coda piena).")
        logger.info(f"[SCHOLAR] Cronista chiuso. eventi scritti={self._written}.")

    def _close_sync(self):
        with self._db_lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._conn.commit()
                try: self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                except Exception: pass
                self._conn.close()
            except Exception as e:
                logger.error(f"[SCHOLAR] Errore chiusura DB: {e}")

    # ---------------- producer (hot path, sync, instant) ----------------
    def record(self, kind, actor: str, *, session_id=None, parent_id=None, target=None,
               severity: str = "info", cost_usd=None, tokens=None, **data) -> str:
        """Enqueue an event and return its id. Never blocks, never raises."""
        try:
            ev = Event(
                kind=kind.value if isinstance(kind, EventKind) else str(kind),
                actor=actor, run_id=self.run_id, session_id=session_id, parent_id=parent_id,
                target=target, severity=severity, cost_usd=cost_usd, tokens=tokens, data=data or {},
            )
            try:
                self._q.put_nowait(ev)
            except asyncio.QueueFull:
                # Queue full: free the oldest slot (surgical on exceptions,
                # no generic catch that would hide real bugs).
                try:
                    self._q.get_nowait()
                except asyncio.QueueEmpty:
                    pass  # another task has already freed space
                try:
                    self._q.put_nowait(ev)
                except asyncio.QueueFull:
                    pass  # extreme overload: we drop the new event
                self._dropped += 1
            return ev.event_id
        except Exception as e:  # tracing must NEVER break the caller
            logger.debug(f"[SCHOLAR] record skipped: {e}")
            return ""

    def record_model_call(self, smuggler_result: Dict[str, Any], *, actor: str = "Smuggler",
                          session_id=None, parent_id=None) -> str:
        """Convenience: log a TheSmuggler.acomplete() result with cost/tokens/attempts."""
        usage = smuggler_result.get("usage")
        tokens = None
        if usage is not None:
            tokens = (getattr(usage, "prompt_uncached", 0) + getattr(usage, "prompt_cached_read", 0)
                      + getattr(usage, "completion_base", 0) + getattr(usage, "completion_reasoning", 0))
        return self.record(
            EventKind.MODEL_CALL, actor=actor, session_id=session_id, parent_id=parent_id,
            target=smuggler_result.get("model_used"), cost_usd=smuggler_result.get("cost_usd"),
            tokens=tokens, tier=smuggler_result.get("tier"), attempts=smuggler_result.get("attempts"),
        )

    # ---------------- background writer ----------------
    async def _run_writer(self):
        batch: List[Event] = []
        last_flush = time.monotonic()
        try:
            while not (self._stopping.is_set() and self._q.empty() and not batch):
                try:
                    ev = await asyncio.wait_for(self._q.get(), timeout=self.flush_interval)
                    batch.append(ev)
                    # Opportunistic drain: grab everything already queued, up to batch_size,
                    # so even shutdown flushes BIG batches instead of one-per-event.
                    while len(batch) < self.batch_size:
                        try:
                            batch.append(self._q.get_nowait())
                        except asyncio.QueueEmpty:
                            break
                except asyncio.TimeoutError:
                    pass
                now = time.monotonic()
                if batch and (len(batch) >= self.batch_size
                              or (now - last_flush) >= self.flush_interval
                              or self._stopping.is_set()):
                    await asyncio.to_thread(self._write_batch_sync, batch)
                    batch = []
                    last_flush = now
            if batch:
                await asyncio.to_thread(self._write_batch_sync, batch)
        except asyncio.CancelledError:
            # Do not do synchronous I/O on the event loop thread at shutdown: put
            # the incomplete batch back in the queue, _flush_remaining_sync will drain it safely
            # (run in a separate thread by stop()).
            for ev in batch:
                try:
                    self._q.put_nowait(ev)
                except asyncio.QueueFull:
                    self._dropped += 1
            raise

    def _write_batch_sync(self, batch: List[Event]):
        with self._db_lock:
            if self._closed:
                return  # connessione chiusa: scrittura post-close = no-op sicuro
            try:
                self._conn.executemany(
                    "INSERT OR IGNORE INTO events"
                    "(event_id, ts, run_id, session_id, parent_id, kind, actor, target, severity, cost_usd, tokens, data)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(e.event_id, e.ts, e.run_id, e.session_id, e.parent_id, e.kind, e.actor,
                      e.target, e.severity, e.cost_usd, e.tokens, json.dumps(e.data, default=str)) for e in batch],
                )
                self._conn.commit()
                self._written += len(batch)
            except Exception as ex:  # never fatal
                logger.error(f"[SCHOLAR] Errore scrittura batch ({len(batch)} eventi): {ex}")

    def _flush_remaining_sync(self):
        rest: List[Event] = []
        while True:
            try:
                rest.append(self._q.get_nowait())
            except asyncio.QueueEmpty:
                break
        if rest:
            self._write_batch_sync(rest)

    # ---------------- query surface (async, off-thread) ----------------
    async def _query(self, sql: str, params=()) -> List[Dict[str, Any]]:
        def run():
            conn = sqlite3.connect(self.db_path)
            conn.row_factory = sqlite3.Row
            try:
                rows = conn.execute(sql, params).fetchall()
                return [dict(r) for r in rows]
            finally:
                conn.close()
        return await asyncio.to_thread(run)

    async def replay_run(self, run_id: Optional[str] = None, limit: int = 1000):
        return await self._query(
            "SELECT ts, kind, actor, target, severity, cost_usd, tokens, data "
            "FROM events WHERE run_id=? ORDER BY ts LIMIT ?", (run_id or self.run_id, limit))

    async def replay_session(self, session_id: str):
        return await self._query(
            "SELECT ts, kind, actor, target, severity, data FROM events "
            "WHERE session_id=? ORDER BY ts", (session_id,))

    async def target_history(self, target: str):
        return await self._query(
            "SELECT ts, kind, actor, severity, data FROM events WHERE target=? ORDER BY ts", (target,))

    async def spend_by_model(self, run_id: Optional[str] = None):
        return await self._query(
            "SELECT target AS model, COUNT(*) AS calls, COALESCE(SUM(cost_usd),0) AS usd, "
            "COALESCE(SUM(tokens),0) AS tokens FROM events "
            "WHERE kind='model_call' AND run_id=? GROUP BY target ORDER BY usd DESC",
            (run_id or self.run_id,))

    async def recent_errors(self, limit: int = 50):
        return await self._query(
            "SELECT ts, actor, target, kind, data FROM events "
            "WHERE severity IN ('error','critical') ORDER BY ts DESC LIMIT ?", (limit,))

    async def summary(self, run_id: Optional[str] = None) -> Dict[str, Any]:
        rid = run_id or self.run_id
        counts = await self._query(
            "SELECT kind, COUNT(*) AS n FROM events WHERE run_id=? GROUP BY kind", (rid,))
        total_cost = await self._query(
            "SELECT COALESCE(SUM(cost_usd),0) AS usd, COALESCE(SUM(tokens),0) AS tok "
            "FROM events WHERE run_id=?", (rid,))
        return {
            "run_id": rid,
            "by_kind": {r["kind"]: r["n"] for r in counts},
            "total_cost_usd": total_cost[0]["usd"] if total_cost else 0.0,
            "total_tokens": total_cost[0]["tok"] if total_cost else 0,
            "dropped": self._dropped,
        }

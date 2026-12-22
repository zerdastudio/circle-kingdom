"""
circle_alchemist.py — The Circle's Cost Ledger.

Single responsibility: track LLM API spend per session, broken down by figure.

  COST PLANE     — records every LLM call (fed by Smuggler fire-and-forget).
                   Identifies the figure from the role name:
                     kid             → kid_cost
                     elder           → elder_cost
                     oracle_*        → oracle_cost
                     elder_muse, muse / muse_* → muse_cost (Formation M)
                     anything else (consul) → other_cost

  SESSION PLANE  — aggregates per-session cost breakdowns in session_costs.
                   circle.py calls set_session() at Formation start and
                   close_session() after the last turn.

NO revenue table — Circle Kingdom has no revenue economics.
NO veto gate     — The Circle doesn't gate sessions on expected return.

DB concurrency: single-thread executor + asyncio.Lock (same pattern as K1
alchemist.py and elder_memory.py) — prevents SQLite "database is locked"
under concurrent Smuggler fire-and-forget cost-tracking tasks.

Wiring (circle_dragon.py):
    alchemist = CircleAlchemist(circle_path("CIRCLE_ALCH_DB"))
    router.attach_cost_tracker(alchemist.register_consumption)
    router.attach_call_tracker(alchemist.register_call)
    ...
    alchemist.set_session(session.session_id, mode="output_reunion", subject=topic)
    result = await circle.run_output_reunion(topic)
    await alchemist.close_session(session.session_id)
"""
from __future__ import annotations

import re
import asyncio
import concurrent.futures
import json
import logging
import os
import sqlite3
from pathlib import Path

from circle_paths import circle_path
import time
from typing import Dict, Any, FrozenSet, List, Optional, Tuple

logger = logging.getLogger("Kingdom2.CircleAlchemist")

# Role names whose cost belongs to each figure.
# oracle_open / oracle_close / oracle_training all map to oracle_cost — the
# match below is a startswith("oracle") prefix check, already generic enough
# that it needed no change when oracle_council/oracle_analysis were retired
# as registered roles (see decisioni doc §3).
# elder_muse (the Muse's real role), muse, muse_* → muse_cost (Formation M).
_FIGURE_FOR_ROLE: Dict[str, str] = {}   # built lazily in _figure_from_role()


def _figure_from_role(role: str) -> str:
    """Map a Smuggler role name to a figure bucket: kid / elder / oracle / muse."""
    r = role.lower()
    if r == "kid":
        return "kid"
    if r == "elder":
        return "elder"
    if r.startswith("oracle"):
        return "oracle"
    # D22 (10/10, plancia): the Muse's real role is `elder_muse` (registered
    # in circle_smuggler_setup); the `muse_*` ones below no longer exist. Without
    # this line the `muse` column always stayed at $0 and the Muse ended up in `other`.
    if r == "elder_muse" or r.startswith("muse"):
        return "muse"
    # Fallback: unknown role goes into a catch-all bucket
    return "other"


# How many DISTINCT error texts are carried per model in failure_causes().
# It is not sampling and not a `LIMIT` like the one in recent_failures:
# the `failures` count always stays the real one, so what the cap
# leaves out does not vanish — it resurfaces downstream as `campione < 1`, and
# the Inspector prints it as "too thin" instead of pretending to know.
# Deliberately NOT an os.getenv: it would be one more scattered default (R4-3).
_CAUSE_SAMPLES_MAX = 12

_SCHEMA = """
PRAGMA journal_mode=WAL;

-- Raw call-level ledger.  One row per LLM API call.
CREATE TABLE IF NOT EXISTS consumption (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    session_id  TEXT    NOT NULL DEFAULT '',
    role        TEXT    NOT NULL DEFAULT '',
    figure      TEXT    NOT NULL DEFAULT '',
    model       TEXT    NOT NULL DEFAULT '',
    provider    TEXT    NOT NULL DEFAULT '',
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    cost_usd    REAL    NOT NULL DEFAULT 0.0
);

-- RELIABILITY PLANE (added 2026-07-19) — one row per ATTEMPT, not just
-- successes. `consumption` above only ever sees a successful call (fed by
-- attach_cost_tracker); this table is fed separately by attach_call_tracker
-- and sees every attempt, success or failure, with duration. session_id/
-- figure kept here too, matching consumption's own convention, for future
-- per-session reliability drill-down. Same core columns (role, tier,
-- provider, model, success, error, tokens_in, tokens_out, cost_usd,
-- duration_ms) as K1's alchemist.py / Princess's princess_alchemist.py, so
-- a future cross-kingdom merge needs no translation layer.
CREATE TABLE IF NOT EXISTS calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          REAL    NOT NULL,
    session_id  TEXT    NOT NULL DEFAULT '',
    role        TEXT    NOT NULL DEFAULT '',
    figure      TEXT    NOT NULL DEFAULT '',
    tier        TEXT    NOT NULL DEFAULT '',
    provider    TEXT    NOT NULL DEFAULT '',
    model       TEXT    NOT NULL DEFAULT '',
    success     INTEGER NOT NULL DEFAULT 0,
    error       TEXT,
    tokens_in   INTEGER NOT NULL DEFAULT 0,
    tokens_out  INTEGER NOT NULL DEFAULT 0,
    cost_usd    REAL,
    duration_ms INTEGER NOT NULL DEFAULT 0
);

-- Per-session aggregated cost by figure.
-- Populated/updated by close_session().
CREATE TABLE IF NOT EXISTS session_costs (
    session_id   TEXT    PRIMARY KEY,
    reunion_id   TEXT    NOT NULL DEFAULT 'default',
    mode         TEXT    NOT NULL DEFAULT '',
    subject      TEXT    NOT NULL DEFAULT '',
    ts_start     REAL    NOT NULL DEFAULT 0.0,
    ts_end       REAL    NOT NULL DEFAULT 0.0,
    kid_cost     REAL    NOT NULL DEFAULT 0.0,
    elder_cost   REAL    NOT NULL DEFAULT 0.0,
    oracle_cost  REAL    NOT NULL DEFAULT 0.0,
    muse_cost    REAL    NOT NULL DEFAULT 0.0,
    other_cost   REAL    NOT NULL DEFAULT 0.0,
    total_cost   REAL    NOT NULL DEFAULT 0.0,
    turns        INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_cons_ts      ON consumption (ts);
CREATE INDEX IF NOT EXISTS idx_cons_session ON consumption (session_id);
CREATE INDEX IF NOT EXISTS idx_cons_figure  ON consumption (figure);
CREATE INDEX IF NOT EXISTS idx_calls_ts      ON calls (ts);
CREATE INDEX IF NOT EXISTS idx_calls_role    ON calls (role, model);
CREATE INDEX IF NOT EXISTS idx_calls_session ON calls (session_id);
-- (audit 09/08, D2) `failure_causes` senza questo era SCAN calls + due B-tree
-- temporanei, su TUTTO lo storico, a OGNI reflection, su una tabella che
-- nessuno pota. Con l'indice: SEARCH (success=?) gia' ordinata per gruppo.
-- IF NOT EXISTS: si applica ai DB esistenti al primo avvio, nessuna migrazione.
CREATE INDEX IF NOT EXISTS idx_calls_fail    ON calls (success, provider, model, error);
CREATE INDEX IF NOT EXISTS idx_sess_ts      ON session_costs (ts_start);
CREATE INDEX IF NOT EXISTS idx_sess_mode    ON session_costs (mode);
CREATE INDEX IF NOT EXISTS idx_sess_reunion ON session_costs (reunion_id);
"""


class CircleAlchemist:
    """
    Financial ledger for Kingdom 2 — cost-only, no revenue.

    Public API:
        set_session(session_id, mode, subject)   — call before Formation starts
        register_consumption(...)                — wired to Smuggler.attach_cost_tracker
        register_call(...)                       — wired to Smuggler.attach_call_tracker
                                                     (every attempt, success or failure)
        close_session(session_id)                — call after Formation completes
        generate_cost_report()                   — text report for Oracle council
        session_summary(session_id)              — dict with figure breakdown
        recent_sessions(limit)                   — list of last N session rows
        summary(role=, since_ts=)                — totals: calls, success rate, avg latency
        tier_health(role=, since_ts=)             — per (role, tier, model) breakdown
        recent_failures(limit)                   — latest raw failures, with error text
    """

    def __init__(self, db_path: Optional[str] = None):
        # 03/08 — the default was the literal "data2/circle_alchemist.db",
        # a hand copy of the CIRCLE_ALCH_DB fallback in the table. The only
        # real caller already passes an explicit circle_path(...), so it did not
        # bite — but it was the same duplicated literal removed from CircleTower and
        # HermitScout, with the same remedy.
        self.db_path = db_path or circle_path("CIRCLE_ALCH_DB")
        self._conn: Optional[sqlite3.Connection] = None
        # Single-thread executor keeps SQLite writes serial even when multiple
        # Smuggler fire-and-forget tasks are in-flight simultaneously.
        self._db_executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="circle_alch_db"
        )
        self._write_lock = asyncio.Lock()
        # The currently-active session_id, set by set_session().
        # K2 runs one Formation at a time (deliberation, not parallel factory),
        # so a single slot is sufficient and race-free.
        self._current_session_id: str = ""
        logger.info(f"[CIRCLE-ALCHEMIST] Ledger at: {db_path}")

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _ensure_db(self) -> sqlite3.Connection:
        if self._conn is None:
            import os
            os.makedirs(os.path.dirname(self.db_path) or ".", exist_ok=True)
            self._conn = sqlite3.connect(
                self.db_path, check_same_thread=False, timeout=10
            )
            self._conn.row_factory = sqlite3.Row
            self._conn.executescript(_SCHEMA)
            self._conn.commit()
        return self._conn

    def close(self) -> None:
        if self._conn:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        self._db_executor.shutdown(wait=False)

    # ------------------------------------------------------------------
    # SESSION LIFECYCLE — called by circle.py / circle_dragon.py
    # ------------------------------------------------------------------
    def set_session(self, session_id: str, mode: str = "", subject: str = "", reunion_id: str = "default") -> None:
        """
        Register a new Formation session and make it the active one.
        Call this BEFORE the Formation starts so that all Smuggler
        fire-and-forget calls in this session carry the right session_id.

        reunion_id links to the CircleMonk reunion registry for per-reunion
        cost reporting and budget tracking.

        Thread-safe: asyncio is single-threaded; no lock needed here.
        """
        self._current_session_id = session_id
        try:
            conn = self._ensure_db()
            conn.execute(
                """
                INSERT INTO session_costs
                    (session_id, reunion_id, mode, subject, ts_start)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO NOTHING
                """,
                (session_id, reunion_id, mode, subject[:500], time.time()),
            )
            conn.commit()
            logger.debug(
                f"[CIRCLE-ALCHEMIST] Session opened: "
                f"{session_id[:8]}… mode={mode} reunion={reunion_id}"
            )
        except Exception as e:
            logger.debug(f"[CIRCLE-ALCHEMIST] set_session failed: {e}")

    async def close_session(self, session_id: str) -> None:
        """
        Aggregate per-figure costs from consumption into session_costs
        and stamp ts_end.  Call AFTER the Formation's last turn returns.
        Fails silently — cost accounting must never block the Circle.
        """
        try:
            loop = asyncio.get_running_loop()
            async with self._write_lock:
                await loop.run_in_executor(
                    self._db_executor,
                    self._aggregate_session,
                    session_id,
                )
        except Exception as e:
            logger.debug(f"[CIRCLE-ALCHEMIST] close_session failed: {e}")
        finally:
            if self._current_session_id == session_id:
                self._current_session_id = ""

    def _aggregate_session(self, session_id: str) -> None:
        conn = self._ensure_db()
        rows = conn.execute(
            """
            SELECT figure,
                   SUM(cost_usd)    AS cost,
                   COUNT(*)         AS calls
            FROM   consumption
            WHERE  session_id = ?
            GROUP  BY figure
            """,
            (session_id,),
        ).fetchall()

        costs = {"kid": 0.0, "elder": 0.0, "oracle": 0.0, "muse": 0.0, "other": 0.0}
        total_calls = 0
        for r in rows:
            bucket = r["figure"] if r["figure"] in costs else "other"
            costs[bucket] += r["cost"]
            total_calls += r["calls"]
        total = sum(costs.values())

        conn.execute(
            """
            UPDATE session_costs
            SET ts_end      = ?,
                kid_cost    = ?,
                elder_cost  = ?,
                oracle_cost = ?,
                muse_cost   = ?,
                other_cost  = ?,
                total_cost  = ?,
                turns       = ?
            WHERE session_id = ?
            """,
            (
                time.time(),
                costs["kid"],
                costs["elder"],
                costs["oracle"],
                costs["muse"],
                costs["other"],
                total,
                total_calls,
                session_id,
            ),
        )
        conn.commit()
        logger.info(
            f"[CIRCLE-ALCHEMIST] Session closed: {session_id[:8]}… "
            f"total=${total:.5f} "
            f"(kid=${costs['kid']:.5f} elder=${costs['elder']:.5f} "
            f"oracle=${costs['oracle']:.5f} muse=${costs['muse']:.5f} "
            f"other=${costs['other']:.5f})"
        )

    # ------------------------------------------------------------------
    # COST PLANE — fed by Smuggler.attach_cost_tracker (fire-and-forget)
    # ------------------------------------------------------------------
    def register_consumption(
        self,
        role: str,
        model: str,
        provider: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
    ):
        """
        Record one LLM API call.  Signature matches K1 Alchemist so the
        same Smuggler.attach_cost_tracker() wiring works unchanged.

        FIX 2026-07-19 (found by adversarial audit): this is now a plain
        function, not `async def` — it snapshots session_id/figure
        SYNCHRONOUSLY, the instant TheSmuggler calls it (inside
        asyncio.create_task(self._cost_tracker(...)), before the task is
        even scheduled), then returns the coroutine that does the actual
        (deferred) write with that snapshot already baked in as a plain
        argument. Calling convention for TheSmuggler is unchanged either
        way: create_task()/await both still work identically on whatever
        this returns.

        Why this matters: `async def` bodies don't start executing when
        asyncio.create_task(coro) is called — only when the event loop
        actually steps the task, which can be arbitrarily later. With
        CIRCLE_MAX_CONCURRENT=3 (the default), a DIFFERENT session's
        set_session() can run in between and change self._current_session_id
        before this call's OWN first line used to execute — misattributing
        the row to the wrong session. Reading the instance attribute here,
        in a plain function, closes that window: this line runs at the
        exact same synchronous point TheSmuggler dispatches the call, with
        no chance for another coroutine to run in between.

        Never raises — cost-tracking failure must not interrupt the Circle.
        """
        session_id = self._current_session_id   # snapshot NOW, synchronously
        figure     = _figure_from_role(role)
        return self._register_consumption_async(
            session_id, figure, role, model, provider, tokens_in, tokens_out, cost_usd)

    async def _register_consumption_async(
        self, session_id, figure, role, model, provider, tokens_in, tokens_out, cost_usd,
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
            async with self._write_lock:
                await loop.run_in_executor(
                    self._db_executor,
                    self._write_consumption,
                    session_id, role, figure, model, provider,
                    tokens_in, tokens_out, cost_usd,
                )
        except Exception as e:
            logger.debug(f"[CIRCLE-ALCHEMIST] register_consumption skipped: {e}")

    def _write_consumption(
        self,
        session_id: str,
        role: str,
        figure: str,
        model: str,
        provider: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
    ) -> None:
        conn = self._ensure_db()
        conn.execute(
            """
            INSERT INTO consumption
                (ts, session_id, role, figure, model, provider,
                 tokens_in, tokens_out, cost_usd)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                time.time(),
                session_id,
                role,
                figure,
                model,
                provider,
                tokens_in,
                tokens_out,
                cost_usd,
            ),
        )
        conn.commit()

    # ------------------------------------------------------------------
    # RELIABILITY PLANE — fed by Smuggler.attach_call_tracker (fire-and-forget)
    # Every attempt, success or failure — this is what register_consumption
    # above never captured (success-only, no duration, no error). Same
    # session_id snapshot / figure derivation as register_consumption; same
    # executor/lock; a second independent hook, register_consumption's
    # contract is untouched.
    # ------------------------------------------------------------------
    def register_call(
        self,
        role: str,
        tier: str,
        provider: str,
        model: str,
        success: bool,
        error: Optional[str],
        tokens_in: int,
        tokens_out: int,
        cost_usd: Optional[float],
        duration_ms: int,
    ):
        """Record one attempt (success or failure), one row per call. Never
        raises — same contract as register_consumption.

        Plain function, not `async def` — same reason and same fix as
        register_consumption (see its docstring): an `async def` body does
        NOT start executing when asyncio.create_task(coro) merely
        constructs the coroutine, only when the event loop actually steps
        it — arbitrarily later. Keeping this `async def` would silently
        reintroduce the exact bug being fixed (session_id read too late,
        after a concurrent session's set_session() may have already changed
        it — CIRCLE_MAX_CONCURRENT=3 by default makes this a live risk).
        Snapshotting here, synchronously, at the same instant TheSmuggler
        calls this function, closes that window."""
        session_id = self._current_session_id   # snapshot NOW, synchronously
        figure     = _figure_from_role(role)
        return self._register_call_async(
            session_id, figure, role, tier, provider, model,
            success, error, tokens_in, tokens_out, cost_usd, duration_ms)

    async def _register_call_async(
        self, session_id, figure, role, tier, provider, model,
        success, error, tokens_in, tokens_out, cost_usd, duration_ms,
    ) -> None:
        try:
            loop = asyncio.get_running_loop()
            async with self._write_lock:
                await loop.run_in_executor(
                    self._db_executor, self._write_call,
                    session_id, role, figure, tier, provider, model,
                    1 if success else 0, ((error or "")[:400] or None),
                    tokens_in, tokens_out, cost_usd, int(duration_ms),
                )
        except Exception as e:
            logger.debug(f"[CIRCLE-ALCHEMIST] register_call skipped: {e}")

    def _write_call(self, session_id, role, figure, tier, provider, model,
                     success, error, tokens_in, tokens_out, cost_usd, duration_ms) -> None:
        conn = self._ensure_db()
        conn.execute(
            "INSERT INTO calls (ts, session_id, role, figure, tier, provider, model, "
            "success, error, tokens_in, tokens_out, cost_usd, duration_ms) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (time.time(), session_id, role, figure, tier, provider, model,
             success, error, tokens_in, tokens_out, cost_usd, duration_ms),
        )
        conn.commit()

    async def summary(self, role: Optional[str] = None,
                       since_ts: Optional[float] = None) -> Dict[str, Any]:
        """Totals (calls, cost, success rate, average latency),
        optionally per role and/or time window. Same shape as
        K1 alchemist.py / princess_alchemist.py.

        avg_duration_ms is computed ONLY on success=1 (fix 2026-07-19,
        found by the adversarial audit) — without the filter a
        no-capacity row (duration_ms=0) or a timeout (duration_ms=turn_timeout)
        skews the average in both directions."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._db_executor, self._summary_sync, role, since_ts)

    def _summary_sync(self, role, since_ts) -> Dict[str, Any]:
        conn = self._ensure_db()
        where, params = [], []
        if role:
            where.append("role = ?"); params.append(role)
        if since_ts is not None:   # not `if since_ts:` — 0.0 is a declared window (audit 09/08)
            where.append("ts >= ?"); params.append(since_ts)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        row = conn.execute(
            f"SELECT COUNT(*) AS calls, COALESCE(SUM(success),0) AS ok, "
            f"COALESCE(SUM(cost_usd),0) AS cost_usd, "
            f"COALESCE(AVG(CASE WHEN success = 1 THEN duration_ms END),0) AS avg_ms "
            f"FROM calls {clause}", params).fetchone()
        calls = row["calls"] or 0
        ok    = row["ok"] or 0
        return {
            "calls": calls,
            "ok": ok,
            "failed": calls - ok,
            "success_rate": (ok / calls) if calls else None,
            "cost_usd": round(row["cost_usd"], 6),
            "avg_duration_ms": round(row["avg_ms"], 1),
        }

    async def tier_health(self, role: Optional[str] = None,
                           since_ts: Optional[float] = None) -> List[Dict[str, Any]]:
        """Per (role, tier, model): how many times used, how many times failed,
        average latency (on successes only — see the note in summary()). `tier` here
        is the per-attempt assigned/fallback classification (see acomplete()
        in circle_smuggler.py) — not free/paid: K2 is all pay, that
        distinction would say nothing.

        Known caveat (adversarial audit, not resolved here): a model that
        opens the circuit breaker stops being tried and disappears from here —
        'failed' may underestimate the real rate. Cross-check with
        TheSmuggler.breaker.snapshot() to find out."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._db_executor, self._tier_health_sync, role, since_ts)

    def _tier_health_sync(self, role, since_ts) -> List[Dict[str, Any]]:
        conn = self._ensure_db()
        where, params = [], []
        if role:
            where.append("role = ?"); params.append(role)
        if since_ts is not None:   # not `if since_ts:` — 0.0 is a declared window (audit 09/08)
            where.append("ts >= ?"); params.append(since_ts)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        rows = conn.execute(
            f"SELECT role, tier, provider, model, COUNT(*) AS calls, "
            f"COALESCE(SUM(success),0) AS ok, "
            f"COALESCE(AVG(CASE WHEN success = 1 THEN duration_ms END),0) AS avg_ms, "
            f"COALESCE(SUM(cost_usd),0) AS cost_total, "
            f"COALESCE(AVG(CASE WHEN success = 1 THEN cost_usd END),0) AS cost_avg "
            f"FROM calls {clause} GROUP BY role, tier, provider, model "
            f"ORDER BY role, tier", params).fetchall()
        out = []
        for r in rows:
            calls, ok = r["calls"], r["ok"] or 0
            out.append({
                "role": r["role"], "tier": r["tier"], "provider": r["provider"], "model": r["model"],
                "calls": calls, "ok": ok, "failed": calls - ok,
                "success_rate": (ok / calls) if calls else None,
                "avg_duration_ms": round(r["avg_ms"], 1),
                "cost_total_usd": round(r["cost_total"], 6),
                "cost_avg_usd": round(r["cost_avg"], 6),
            })
        return out

    async def build_model_performance_payload(
            self, since_ts: Optional[float] = None,
            chains: Optional[List[Dict[str, Any]]] = None,
            breaker: Optional[Dict[str, Any]] = None,
            credit: Optional[Dict[str, Any]] = None,
            reachable_providers: Optional[List[str]] = None) -> Dict[str, Any]:
        """Same shape as alchemist.py — see there for the full contract.
        'tier' here is assigned/fallback (per-attempt, see circle_smuggler.py),
        not free/paid: consistent with the rest of this file.
        `chains` and `breaker`: taken from the `TheSmuggler` and passed by the CALLER.
        This object does not build them and must not: the Alchemist is a registry
        on its own DB and does not know the router; injecting it for one key would
        tie it to it.

        ⚠ `None` means ABSENT, and travels as absence: the key does not enter
        the dictionary. Sending `[]` or `{}` "for compatibility" would tell whoever
        analyzes "no model is in service" / "no model is
        failing", which is the exact lie these fields exist to avoid
        — better a declared `MISSING: chains`. A REAL `{}` (breaker read,
        none in cooldown) is instead information and travels.

        ⚠ K2 DOES NOT HAVE A CALLER YET — it is item 63 of DA_FARE, which is a
        decision for the King: either K2 stages itself as K1 and the Princess do,
        or the Inspector receives this object injected. Until it is made, the
        kingdom that hosts the Inspector is the only one of the three that does not send it
        its own data, and this signature stays ready and inert.
        """
        rows = await self.tier_health(since_ts=since_ts)
        recent_fail = await self.recent_failures(limit=20, since_ts=since_ts)
        causes = await self.failure_causes(since_ts=since_ts)
        now = time.time()
        payload: Dict[str, Any] = {
            "source": "k2",
            "period_start": since_ts if since_ts is not None else 0.0,
            "period_end": now,
            "rows": rows,
            "recent_failures": recent_fail,
            "failure_causes": causes,
            "coverage": {"has_failure_data": True, "has_latency_data": True,
                         "has_cause_aggregate": True},
        }
        if chains is not None:
            payload["chains"] = chains
        if breaker is not None:
            payload["breaker"] = breaker
            payload["breaker_ts"] = now
        # §4quater — the state of THIS KINGDOM'S key, `{provider: stato}`.
        # Same discipline as the other two: `None` = not read (the report
        # will say `MISSING: credit`), and an `{}` invented "for compatibility"
        # would say "no provider has a credit problem", which is an
        # answer to a question nobody asked.
        if credit is not None:
            payload["credit"] = credit
        # BLOCK 2 of item 118 — the providers that this kingdom reaches, read
        # from its own registry and passed by the CALLER, for the same reason as
        # `chains` and `breaker`: the Alchemist is a registry on its own DB and does not
        # know the router.
        # ⚖️ Why the KINGDOM declares it instead of whoever judges reading it: K2
        # cannot read K1's env — measured. A hand-written list somewhere
        # would go mute the day a new key arrives in a kingdom, and that is the
        # defect that item 118 itself denounces.
        # ⚠ `[]` does NOT become `None` here, and the difference is the whole field: `[]`
        # means "read, and this kingdom reaches nobody" — a kingdom that
        # cannot propose anything. `None` means "I did not read it". The first
        # is a fact to decide on, the second a hole to declare, and
        # confusing them is the exact lie this envelope avoids for the other
        # three fields. That is why the caller's `try` does NOT write `or None`.
        if reachable_providers is not None:
            payload["reachable_providers"] = sorted(set(reachable_providers))
        return payload

    async def recent_failures(self, limit: int = 20,
                               since_ts: Optional[float] = None) -> List[Dict[str, Any]]:
        """Latest raw failures (tier, model, truncated error) — to
        understand WHAT is failing, not just how often.

        ⚠ This is NOT the road on which decisions are made: twenty rows per KINGDOM, `ORDER BY
        ts DESC`. A model that fails 200 times takes all twenty of them
        and every other one comes out without a single row — that is, with cause `unknown`.
        To count, `failure_causes()` is used. This one remains for READING: it carries
        the `ts` and the role of every row, which the aggregate does not have.

        `since_ts` was in the signature of summary() and tier_health() and was missing
        here: the payload declared `period_start` and then attached failures
        taken from BEFORE that instant. Today the caller passes no windows
        and the lie is not visible; the day it passes one, the report
        would mix two periods with no symptom."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._db_executor, self._recent_failures_sync, limit, since_ts)

    def _recent_failures_sync(self, limit: int,
                               since_ts: Optional[float] = None) -> List[Dict[str, Any]]:
        conn = self._ensure_db()
        where, params = ["success = 0"], []
        if since_ts is not None:   # not `if since_ts:` — 0.0 is a declared window (audit 09/08)
            where.append("ts >= ?"); params.append(since_ts)
        params.append(limit)
        rows = conn.execute(
            f"SELECT ts, role, tier, provider, model, error, duration_ms "
            f"FROM calls WHERE {' AND '.join(where)} "
            f"ORDER BY ts DESC LIMIT ?", params
        ).fetchall()
        return [dict(r) for r in rows]

    async def failure_causes(self, since_ts: Optional[float] = None,
                              per_model_max: int = _CAUSE_SAMPLES_MAX
                              ) -> List[Dict[str, Any]]:
        """The failures COUNTED by (provider, model, error text) over
        the whole period. This is the good road for the Inspector; `recent_failures`
        was the fallback.

        WHY IT EXISTS. Whoever analyzes does not classify an error out of curiosity:
        a model that stops because the balance ran out is NOT broken, and has to be
        replaced by writing "credit", not "failure". That distinction is made by
        the error text — so every failure that is not counted is
        a cause that becomes `unknown`, and a widespread `unknown` shuts off the whole
        causal design downstream: no provider grouping, and orders with the
        reason "dominant cause: unknown", that is, orders without analysis.

        SHAPE (contract with inspector.py, which reads `samples`):
            [{"provider": "deepseek", "model": "deepseek-v4-pro",
              "failures": 200,          # the REAL count for the period
              "sampled": 200,           # how many the `samples` below cover
              "distinct_errors": 3,     # how many distinct texts existed
              "last_ts": 1770000000.0,
              "samples": [{"error": "...", "n": 180}, ...]}]

        THE GROUPING IS ON THE EXACT TEXT, and it is not normalized. The
        temptation (stripping digits and ids to merge similar messages) is the
        usual trap: an inferred value in place of a read value. Here
        the digits ARE the information — `402`, `404`, `429` are each a different
        cause, and a merge that eats them turns a bill
        into a failure. Three errors out of four that this kingdom writes are already
        constant strings (`no-capacity`, `timeout`, `empty-content`), so they
        group on their own; the fourth carries the provider's message and may
        fragment. That is what the cap is for, not a normalization.

        THE CAP LOSES NOTHING IN SILENCE. `failures` counts ALL the
        rows, even the ones the cap leaves out: `sampled < failures`
        arrives downstream as a partial sample, and the report prints it. A
        cap that had lowered `failures` too would have made the sample
        1.0 — full and false.

        `error` NULL stays and counts: a failed call without text is
        truly a cause we do not know. Discarding it would raise the
        sample without anyone having looked at anything."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._db_executor, self._failure_causes_sync, since_ts, per_model_max)

    def _failure_causes_sync(self, since_ts: Optional[float],
                              per_model_max: int) -> List[Dict[str, Any]]:
        conn = self._ensure_db()
        where, params = ["success = 0"], []
        if since_ts is not None:   # not `if since_ts:` — 0.0 is a declared window (audit 09/08)
            where.append("ts >= ?"); params.append(since_ts)
        # `n DESC` inside each group: if the cap cuts, it cuts the rare TAIL,
        # not the message that explains the failure.
        rows = conn.execute(
            f"SELECT provider, model, error, COUNT(*) AS n, MAX(ts) AS last_ts "
            f"FROM calls WHERE {' AND '.join(where)} "
            f"GROUP BY provider, model, error "
            f"ORDER BY provider, model, n DESC", params
        ).fetchall()
        tetto = max(1, int(per_model_max))
        per: Dict[Any, Dict[str, Any]] = {}
        for r in rows:
            # Same filter as tier_health: without `model` there is nothing to
            # judge. The empty provider passes, just as it passes over there — if
            # the two parts filtered differently, the sample would lie.
            mid = r["model"] or ""
            if not mid:
                continue
            k = (r["provider"] or "", mid)
            v = per.get(k)
            if v is None:
                v = {"provider": k[0], "model": mid, "failures": 0,
                     "sampled": 0, "distinct_errors": 0, "last_ts": 0.0,
                     "samples": []}
                per[k] = v
            n = int(r["n"] or 0)
            v["failures"] += n
            v["distinct_errors"] += 1
            ts = r["last_ts"]
            if ts is not None and float(ts) > v["last_ts"]:
                v["last_ts"] = float(ts)
            if len(v["samples"]) < tetto:
                v["samples"].append({"error": r["error"], "n": n})
                v["sampled"] += n
        return list(per.values())

    # ------------------------------------------------------------------
    # REPORT — text block for Oracle's Kingdom Council
    # ------------------------------------------------------------------
    async def generate_cost_report(self) -> str:
        """
        Returns a multi-line text report suitable for injection into the
        Oracle's council system message.  Fail-safe: returns a short
        fallback string on any error.
        """
        try:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                self._db_executor, self._build_report
            )
        except Exception as e:
            logger.debug(f"[CIRCLE-ALCHEMIST] Report failed: {e}")
            return "CircleAlchemist: ledger unavailable."

    def _build_report(self) -> str:
        conn = self._ensure_db()
        now = time.time()
        day_ago  = now - 86_400
        week_ago = now - 604_800

        # --- 24 h totals by figure ---
        fig_rows = conn.execute(
            """
            SELECT figure, SUM(cost_usd) AS cost, COUNT(*) AS calls
            FROM   consumption
            WHERE  ts >= ?
            GROUP  BY figure
            ORDER  BY cost DESC
            """,
            (day_ago,),
        ).fetchall()

        day_total = sum(r["cost"] for r in fig_rows)
        if fig_rows:
            fig_lines = "\n".join(
                f"    {r['figure']:<8}: ${r['cost']:.5f}  ({r['calls']} calls)"
                for r in fig_rows
            )
        else:
            fig_lines = "    (no calls in last 24h)"

        # --- 7 day spend ---
        week_row = conn.execute(
            "SELECT SUM(cost_usd) AS s FROM consumption WHERE ts >= ?",
            (week_ago,),
        ).fetchone()
        week_total = week_row["s"] or 0.0

        # --- Most expensive session (24h) ---
        top_session = conn.execute(
            """
            SELECT session_id, mode, subject, total_cost,
                   kid_cost, elder_cost, oracle_cost, muse_cost, turns
            FROM   session_costs
            WHERE  ts_start >= ?
            ORDER  BY total_cost DESC
            LIMIT  1
            """,
            (day_ago,),
        ).fetchone()

        if top_session:
            top_line = (
                f"    [{top_session['mode']}] {top_session['subject'][:60]}…\n"
                f"    Total=${top_session['total_cost']:.5f}  "
                f"kid=${top_session['kid_cost']:.5f}  "
                f"elder=${top_session['elder_cost']:.5f}  "
                f"oracle=${top_session['oracle_cost']:.5f}  "
                f"({top_session['turns']} turns)"
            )
        else:
            top_line = "    (no sessions in last 24h)"

        # --- Session count (24h / 7d) ---
        sess_day = conn.execute(
            "SELECT COUNT(*) AS n FROM session_costs WHERE ts_start >= ?",
            (day_ago,),
        ).fetchone()["n"] or 0
        sess_week = conn.execute(
            "SELECT COUNT(*) AS n FROM session_costs WHERE ts_start >= ?",
            (week_ago,),
        ).fetchone()["n"] or 0

        # --- Per-reunion breakdown (24h) ---
        reunion_rows = conn.execute(
            """
            SELECT reunion_id, SUM(total_cost) AS cost, COUNT(*) AS n
            FROM   session_costs
            WHERE  ts_start >= ?
            GROUP  BY reunion_id
            ORDER  BY cost DESC
            """,
            (day_ago,),
        ).fetchall()
        reunion_lines = "\n".join(
            f"    [{r['reunion_id']}]  ${r['cost']:.5f}  ({r['n']} sessions)"
            for r in reunion_rows
        ) or "    (none)"

        return (
            f"CIRCLE ALCHEMIST — COST REPORT\n"
            f"SPEND (24h): ${day_total:.5f}  |  SPEND (7d): ${week_total:.5f}\n"
            f"SESSIONS:   {sess_day} (24h) / {sess_week} (7d)\n"
            f"SPEND BY FIGURE (24h):\n{fig_lines}\n"
            f"SPEND BY REUNION (24h):\n{reunion_lines}\n"
            f"COSTLIEST SESSION (24h):\n{top_line}"
        )

    # ------------------------------------------------------------------
    # QUERY API — for circle_king.py CLI and circle_dragon.py council
    # ------------------------------------------------------------------
    async def session_summary(self, session_id: str) -> Dict[str, Any]:
        """Return the session_costs row as a dict, or {} if not found."""
        try:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                self._db_executor, self._session_summary, session_id
            )
        except Exception:
            return {}

    def _session_summary(self, session_id: str) -> Dict[str, Any]:
        conn = self._ensure_db()
        row = conn.execute(
            "SELECT * FROM session_costs WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return dict(row) if row else {}

    async def recent_sessions(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Return the last `limit` sessions ordered by start time descending."""
        try:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                self._db_executor, self._recent_sessions, limit
            )
        except Exception:
            return []

    def _recent_sessions(self, limit: int) -> List[Dict[str, Any]]:
        conn = self._ensure_db()
        rows = conn.execute(
            """
            SELECT session_id, mode, subject, ts_start,
                   total_cost, kid_cost, elder_cost, oracle_cost, muse_cost, turns
            FROM   session_costs
            ORDER  BY ts_start DESC
            LIMIT  ?
            """,
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]

    async def figure_spend(
        self, figure: str, since_ts: float = 0.0
    ) -> Dict[str, Any]:
        """
        Total spend + call count for one figure since a given timestamp.
        Useful for budget-alert checks in circle_dragon.py.
        """
        try:
            loop = asyncio.get_running_loop()
            return await loop.run_in_executor(
                self._db_executor, self._figure_spend, figure, since_ts
            )
        except Exception:
            return {"figure": figure, "cost_usd": 0.0, "calls": 0}

    def _figure_spend(self, figure: str, since_ts: float) -> Dict[str, Any]:
        conn = self._ensure_db()
        row = conn.execute(
            """
            SELECT SUM(cost_usd) AS cost, COUNT(*) AS calls
            FROM   consumption
            WHERE  figure = ? AND ts >= ?
            """,
            (figure, since_ts),
        ).fetchone()
        return {
            "figure":   figure,
            "cost_usd": row["cost"] or 0.0,
            "calls":    row["calls"] or 0,
        }


# ═══════════════════════════════════════════════════════════════════════════
# ITEM 63 — the caller that was missing (DA_FARE). `build_model_performance_
# payload` existed and was ready and inert: K2 was the only one of the three kingdoms that
# did not send its own data to the Inspector, because *living in the alchemist*
# is not enough — the Inspector reads from STAGING, not from the Alchemist's DB.
#
# No cadence, no intermediate file: the trigger itself is the computation.
# Called from the manual command that opens the recruit reunion (K2, not yet
# written — the next item), so the verdict is always fresh from that
# moment and there is nothing to keep synchronized between one round and the next.
# ═══════════════════════════════════════════════════════════════════════════

async def k2_stage_and_inspect(alchemist: "CircleAlchemist", smuggler,
                                staging, catalog_store,
                                since_ts: Optional[float] = None) -> Any:
    """Closes item 63: K2 stages itself, then the Inspector reads everything.

    1. Builds K2's payload — `chains`/`breaker`/`credit` ALWAYS come
       from the caller (Smuggler for the first two, its own OpenRouter key
       for the third), never from the Alchemist (which does not know the
       router: see the note on `build_model_performance_payload`, the same
       rule as K1 — dragon.py — and the Princess — royalguard.py, "C1").
    2. Stages it under `"k2"` — same kingdom key as K1 (`"k1"`, via
       reflection) and the Princess (its own name). Last-wins, atomic:
       see `recruit_staging.RecruitStaging.stage`.
    3. Calls the Inspector on the WHOLE staging as it is at that moment
       (k1 + k2 + princess if present), WITH `state_path` — without it, the report
       runs without memory between rounds and `novita()`/`risolti()` stay `[]`
       forever, not just in the first round (audit 11/08, §1.2).

    ⚠ CORRECTION 11/08 (audit): the first draft neither read K2's credit
    nor passed `state_path`, and the three reads chains/breaker/credit
    were not defended against a failure of the Smuggler alone (only against its
    absence). K1 (dragon.py) already did all three things — read and
    copied here, not reinvented.

    `smuggler=None` is legitimate (K2 not yet started, or a bench): chains and
    breaker stay ABSENT — `None`, never fake `[]`/`{}` — and the Inspector
    declares it `MISSING`, it does not confuse it with "zero models/zero failures".
    A read that RAISES (Smuggler present but broken) degrades the same
    way — absent, with a warning — instead of bringing down the whole envelope:
    the failure of an accessory must not cost the payload (`rows`,
    `failure_causes`) for which the envelope exists. Same shape for the credit:
    the cache has a TTL, the failure of a read does not block the staging.

    Sync/async: `stage()` and `Inspector.inspect()` are both synchronous
    (local I/O, no network) — only `build_model_performance_payload` and
    `kingdom_credit` have to be awaited.
    """
    try:
        chains = smuggler.chains() if smuggler is not None else None
    except Exception as e:
        logger.warning(f"[K2] chains() fallito, busta senza catene: {e}")
        chains = None
    try:
        breaker = smuggler.breaker.snapshot() if smuggler is not None else None
    except Exception as e:
        logger.warning(f"[K2] breaker.snapshot() fallito, busta senza breaker: {e}")
        breaker = None
    try:
        # §4quater — EVERY KINGDOM READS ITS OWN KEY (King, 09/08). K2 was
        # the only one of the three not doing it (audit 11/08, §1.1 — same defect
        # already found and closed for the Princess, "C1"): a model stopped for
        # exhausted credit arrived at the reunion looking like a broken one.
        from recruiter import kingdom_credit
        credit = await kingdom_credit(os.getenv("OPENROUTER_API_KEY", ""))
    except Exception as e:
        logger.warning(f"[K2] credito non letto, busta senza: {e}")
        credit = None
    try:
        # BLOCK 2 (item 118) — THIS kingdom says which providers it reaches.
        # Read from its own router's registry, not from a list: it changes by
        # itself when a key changes.
        # ⚠ No `or None` below, unlike the credit: an empty list
        # means "nothing mounted", which is a fact, and turning it into
        # absence would say "I did not look".
        raggiungibili = (smuggler.reachable_providers()
                         if smuggler is not None else None)
    except Exception as e:
        logger.warning(f"[K2] reachable_providers() fallito, busta senza: {e}")
        raggiungibili = None
    payload = await alchemist.build_model_performance_payload(
        since_ts=since_ts, chains=chains, breaker=breaker, credit=credit or None,
        reachable_providers=raggiungibili,
    )
    staging.stage("k2", payload)

    from inspector import Inspector
    from circle_paths import circle_path
    return Inspector(staging=staging, catalog_store=catalog_store,
                      state_path=circle_path("RECRUIT_INSPECTOR_STATE")).inspect()


# ═══════════════════════════════════════════════════════════════════════════
# BLOCK 2 — opens the recruit reunion (§7 DA_FARE). Assembles the three data items for
# the three turns of the Kid formation declared in circle_pro.RECRUIT and calls
# run_pro(). Only FORMATTING here: no decision on what to show, the
# WHAT is said by the spec (the three DataSlot/InputPart), here it gets filled in.
#
# ✅ 30/08 — WIRED. Here there used to be "NOT YET WIRED TO A COMMAND — block 3",
# and it had been false for a while: `recruit_open` has reached the King for some time
# (k2_commands._build_recruit_open -> circle_dragon._handle_king_order
# ':recruit_open' -> build_recruit_request -> session_queue), and since 30/08 there is
# also the twin `recruit_close`. The King types it in chat, it is no longer a
# bench function.
#
# ⚠ TWO DIFFERENT "block 3"s, and this comment confused them:
#   · §7 of DA_FARE   — the wiring to a command. It is THIS ONE, and it is done.
#   · item 118        — the provider permission (`providers_effettivi`). Closed
#                       on 30/08, but it is another numbering and another job.
# A number alone does not say which of the two lists it belongs to: write the
# list next to it, or the comment will become ambiguous again in exactly this way.
# ═══════════════════════════════════════════════════════════════════════════

def _render_catalog_for_elder(catalog_doc: Optional[Dict[str, Any]],
                              *, limit: int = 60,
                              providers: Optional[Tuple[str, ...]] = None,
                              denied: Optional[FrozenSet[Tuple[str, str]]] = None,
                              con_lista: bool = False):
    """Text for the slot 'recruiter_catalog'. An absent or empty catalog SAYS
    so — it does not degrade to an empty list that would look like "the market has
    nothing" instead of "we never asked".

    `providers` — the gate of item 118, block 3, FIRST HALF: which
    providers that kingdom can truly reach/propose, already computed by the
    caller with `inspector.providers_effettivi()` (capability of the kingdom ∩
    permission of the King). `None` = no known constraint, does not filter — NEVER inferred
    in here: this function shows a catalog, it does not decide who can do what.

    `denied` — MODELS forbidden by name, not providers. ADDED on 01/09
    (external audit, finding 1): until then THIS view did not filter
    `denied` at all, only `inspector.resolve_orders()` did — and that
    is the backstop for the close, not the view the Elder reads at
    opening. A forbidden but live model in the catalog (`POLICY_FREE`,
    `FAILING`: `MODEL_GONE`/`DEPRECATED` clean themselves up) stayed a
    candidate, and sorted by price it could appear as the most
    convenient choice on the page — the refusal would only have come at
    `recruit_close`, with the reunion already over. Same computation as the caller's:
    `inspector.modelli_negati(policy, kingdom)`, never inferred in here.

    ⚠ 24/08 — BEFORE it rendered the RAW catalog, and the defect was big and
    invisible. The real catalog is 411 models in the order of
    `PROVIDER_FETCHERS` (openrouter first, 337 rows); the DataSlot's cap
    is 2000 characters; so the Elder read
    **fewer than 30 out of 411, all openrouter**. ⚠ The number is NOT a constant:
    it depends on the length of the `model_id`s and measures between 20 and 28 (an
    external audit counted 26, this docstring said 27 and note 25 — three
    hand-made numbers for a value that has no single one: rule 9). What is
    constant, and is the defect, is **a single provider**. Mistral, DeepSeek and Cohere NEVER reached it. The cut
    was declared (`_data_block`, 29/07) — but declaring "it was cut"
    is not declaring "the cut has the shape of a provider": the figure knew
    it was reading a piece and could not know that the piece was from a single
    provider.

    Now it goes through `inspector.candidates()`, which was already written, already tested
    (`test_inspector`, 133 checks) and called by nobody: it sorts by
    PRICE instead of catalog order — so the cut stops being
    provider-shaped — discards the routers' sentinels and the deprecated ones, and gives
    the `C01..` handles with which the Elder cites a candidate without writing its
    name.

    ⚠ The header says `N of M`, and it is not cosmetic: it is the only line that
    stops the filtered view from becoming the same lie as before in a
    new form. A silenced selection reads as "the market is this".
    """
    righe_catalogo = (catalog_doc or {}).get("catalog") or []
    if not righe_catalogo:
        return ("(no catalog available — 'recruit_scan' has never run, "
                "or the store is empty)")

    # Local import as for `Inspector` further down: `inspector.py` does not import
    # anything from the Kingdom, so there is no cycle — it stays local for consistency with the
    # twin, not out of necessity.
    from inspector import candidates
    # ⚠ `per_provider_floor` turned on: without it, a scan in which only openrouter
    # publishes price lists takes back all 60 slots and the defect of this
    # function returns identical, behind a header that declares itself honest
    # (external audit of 24/08, finding 2). 5 is derived: 4 providers in the
    # catalog, so at most 20 slots reserved out of 60 — the quota
    # never gets to be the majority of the table.
    lista, tabella = candidates(catalog_doc, limit=max(0, limit),
                                per_provider_floor=5, providers=providers,
                                denied=denied)
    if not lista:
        # Full catalog but no candidate: it is a DIFFERENT fact from "absent
        # catalog", and it must be said differently.
        # ⚠ It OBSERVES, it does not explain. The first version said "every row was a
        # router sentinel or a deprecated model" — a CAUSE that this
        # function did not measure, and that with `limit=0` was plainly false
        # (external audit, finding 12). A text that explains an absence with a
        # reason that is not verified is the same form of the defect this
        # function was born to fix, in miniature.
        return (f"(the catalog holds {len(righe_catalogo)} row"
                f"{'s' if len(righe_catalogo) != 1 else ''}, but none of them "
                f"came through as a usable candidate)")

    mix = {}
    for c in lista:
        mix[c["provider"]] = mix.get(c["provider"], 0) + 1
    dettaglio = " · ".join(f"{p} {n}" for p, n in sorted(mix.items()))
    intestazione = (f"CATALOG PHOTO — {len(lista)} of {len(righe_catalogo)} models "
                    f"shown ({dettaglio})")
    ts = (catalog_doc or {}).get("ts")
    # ⚠ `ts` comes from a FAIL-OPEN store (`CatalogStore.current()` falls back and
    # never raises): a non-numeric ts — migrated file, restored by hand,
    # written by a future version — would kill `time.gmtime` and with it
    # the whole construction of the reunion. Absent and unreadable are two different
    # things and are said differently (external audit, finding 13).
    if ts is not None:
        try:
            intestazione += f", taken {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(ts))}"
        except (TypeError, ValueError, OSError, OverflowError):
            intestazione += ", timestamp unreadable — treat the age as unknown"
    intestazione += ("\nThis is the FILTERED view, not the whole market: cheapest first, "
                     "router sentinels and deprecated models removed, and at least a few "
                     "rows kept per provider so the cut cannot silently favour one.")
    if providers is not None:
        # Declared, not silenced — same rule as the line above: a
        # silenced selection reads as "the market is this".
        elenco_prov = ", ".join(providers) or "NONE — no candidate can pass this gate right now"
        intestazione += (f" Only providers this realm can reach and is allowed to use "
                         f"are shown: {elenco_prov}.")
    if denied:
        # SAME RULE, for the model ban (external audit of 01/09,
        # finding 1): the absence of a banned model from the list must not
        # be read as "the market does not produce it" when in fact it was
        # removed by decision of the King.
        elenco_neg = ", ".join(f"{p}/{mo}" for p, mo in sorted(denied))
        intestazione += (f" {len(denied)} model{'s' if len(denied) != 1 else ''} "
                         f"the King has denied for this realm are excluded "
                         f"regardless of price: {elenco_neg}.")
    # `con_lista` (30/08, closing of 118): the opening needs THE
    # SAME handles that end up before the figure's eyes, in order to
    # freeze them. ⚖️ A second `candidates(...)` elsewhere would give the same
    # handles today and would stop giving them the day one of the two callers
    # changes an argument — and the snapshot would be of a catalog nobody
    # read. It is computed ONCE and returned, instead of recomputing and
    # hoping. The default stays the text only: the earlier callers do not change.
    testo = intestazione + "\n\n" + tabella
    return (testo, lista) if con_lista else testo


def _render_chains_for_oracle(chains: Optional[List[Dict[str, Any]]]) -> str:
    """Text for the slot 'env_models'. `chains=None` (Smuggler absent) and
    `chains=[]` (Smuggler present, zero rows) stay distinct in the text —
    same rule as always, None is absence, [] is a fact.

    ⚠ 24/08 — translated. It was in Italian, and it was the TRUE TWIN of the render
    above: same function, same block, **same reunion**. With the other
    slot moved to English, the Elder and the Oracle received in the same turn
    one piece of data in English and one in Italian — and rule 8 warns precisely that
    a figure learns the language of the Kingdom from WHAT REACHES IT, not from what
    is written in the documents. An Italian string in a render is not
    style: it is an implicit instruction to the model that reads it.
    Found by an external audit (finding 8): check [5] of the new bench
    listed by hand the cap of the two slots, not their language.
    """
    if chains is None:
        return "(wiring unavailable — the Smuggler was not passed in)"
    if not chains:
        return "(Smuggler present, but chains() reported no rows)"
    righe = [f"  {r.get('role','?'):<16} pos={r.get('position','?')} "
             f"slot={(r.get('slot') or 'NO ENV SLOT'):<24} "
             f"{r.get('provider','?'):<10} {r.get('model','?')} "
             f"[{r.get('tier','?')}]"
             for r in chains]
    return f"CURRENT WIRING — {len(righe)} rows:\n" + "\n".join(righe)


def _identita_modello(m) -> str:
    """A model's tag: kingdom|provider|model. NOT the handle.

    ⚖️ The whole closing mechanism rests on this distinction. `M01` is a
    POSITION on an ordered list (`inspector.py:1258`), so it only holds for
    the report that coined it: a new model that came into service between
    the opening and the closing shifts all the handles from there on. The tag
    does not move — it is what the model IS, not where it stood in line."""
    return f"{m.kingdom}|{m.provider}|{m.model}"


def _identita_candidato(c: Dict[str, Any]) -> str:
    return f"{c.get('provider','')}|{c.get('model_id','')}"


def _percorso_maniglie(sid: str) -> Path:
    return Path(circle_path("RECRUIT_HANDLES_DIR")) / f"{sid}.json"


def _congela_maniglie(sid: str, report, lista_cand: List[Dict[str, Any]]) -> None:
    """The snapshot of the handles of THIS round, written at the opening.

    Fail-open like the transcript and the deposit: a full disk must not be able to
    make a reunion fail. What is lost is the AUTOMATIC CLOSE, not the reunion
    — and `close_recruit_request` will say so out loud instead of guessing."""
    try:
        foto = {
            "sid": sid,
            "ts": time.time(),
            "models": {m.handle: _identita_modello(m) for m in report.models if m.handle},
            "candidates": {c["handle"]: _identita_candidato(c)
                           for c in lista_cand if c.get("handle")},
        }
        p = _percorso_maniglie(sid)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(foto, indent=2), encoding="utf-8")
        logger.info(f"[K2] maniglie congelate -> {p.name} "
                    f"({len(foto['models'])} modelli, {len(foto['candidates'])} candidati)")
    except Exception as e:
        logger.warning(f"[K2] congelamento maniglie fallito, la chiusura "
                       f"automatica non potra' risolvere questo giro: {e}")


async def build_recruit_request(alchemist, smuggler, staging, catalog_store,
                                 origin: str = ""):
    """Builds the `CircleRequest` of the recruit reunion — it does NOT enqueue it and does
    NOT call `run_pro`.

    ⚠ CORRECTION with respect to the first draft of this block (which called
    `run_pro` directly from here): every other existing pro circle
    starts from `_handle_king_order` in
    `circle_dragon.py`, which builds a `CircleRequest(mode="pro_circle",
    spec_key=...)` and puts it on `self.session_queue` — `run_pro` runs ONLY
    inside the worker that takes that queue apart, with the real `Circle` object
    (built from `req.circle_context`), which does not exist here yet. Calling
    `run_pro` from this function would have bypassed the only point that writes
    to the queue, and would have run without a Circle consistent with the box. Found
    by rereading `_handle_king_order` BEFORE writing the command (block 3),
    not after.

    1. `k2_stage_and_inspect` (above): K2 stages itself, the Inspector reads everything
       and produces the verdict — turn 'kid' (positional payload).
    2. The recruiter's catalog, as it is NOW in `catalog_store`,
       FILTERED by provider and by forbidden model — turn 'elder', slot
       'recruiter_catalog'. No new scan: if a fresh catalog is needed,
       `recruit_scan` must be run BEFORE, elsewhere — it is not the job of
       this function. The provider filter is the gate of item 118,
       block 3 (`providers_effettivi`, capability of the kingdom ∩ permission of the
       King); the model filter is the `denied` half of the same gate
       (`modelli_negati`, closed on 31/08, extended to this view on 01/09 —
       external audit, finding 1). It is NOT the same "block 3" as the comment
       above — that is the command that is still missing, this is the
       provider permission, and it is done.
    3. The real wiring, `smuggler.chains()` NOW — turn 'oracle_close',
       slot 'env_models'.

    `origin`: who authorized this order — the caller passes `normalize_origin
    (order)` (`_handle_king_order`), like ALL the other branches
    (main_circle, kid_circle, training_circle, elder_circle). ⚠ CORRECTION
    (audit 11/08, §2.2): the first draft hard-wired `"princess"` in here
    instead of reading it from the order — today they always coincide (`_write_order`
    always stamps `source="princess"`), but an origin written by hand instead
    of read is exactly what the comment on
    `CIRCLE_ORIGINS` warns against: "one that nobody writes and everybody trusts
    to read". Default `""`: fail-closed, as everywhere — no provenance
    must EVER mean "then it's the King".

    Blacklist and spare-keys list: NOT in this function (decided on
    11/08: the blacklist goes to the Elder, but the mechanism is not written —
    it remains a job of its own, open item on the key rotation).
    """
    report = await k2_stage_and_inspect(alchemist, smuggler, staging, catalog_store)

    # ⚠ THE TWO SLOTS DEGRADE THE SAME WAY, and before they did not (external audit of
    # 24/08, finding 11). `chains()` had its own `try`, the catalog did not: and
    # `test_open_recruit_reunion [5]` celebrates exactly this protection
    # for the twin — "a broken accessory must not cost the rest of the
    # envelope". The fix had gone to only one twin: rule 10.
    # And the exception surface of this side has just grown: before it was
    # a `for` over a dict, now it imports a module and calls `candidates()`.
    # Note: `inspector.py:966-970` already wraps `catalog_store.current()` in a
    # try — the Kingdom was in disagreement with itself about this call.
    try:
        cat_doc = catalog_store.current() if catalog_store is not None else None
    except Exception as e:
        logger.warning(f"[K2] catalog_store.current() fallito, slot senza catalogo: {e}")
        cat_doc = None
    # ⚠ THIRD ACCESSORY THAT CAN BREAK, same rule as the two above (item
    # 118, block 3): the gate that filters the catalog by provider must
    # NEVER cost the reunion if it breaks — it must only stop filtering.
    # `providers_k2=None` is the same "no known constraint" state that
    # `providers_effettivi` already returns for a real hole: degrading here
    # degrades to the same place, it does not invent a new one.
    # `denied_k2` (01/09, external audit finding 1): same policy, read ONCE
    # — two reads of the file in the same request would risk
    # seeing two different versions if someone is writing it by hand right
    # now.
    try:
        from inspector import load_recruit_policy, providers_effettivi, modelli_negati
        policy_k2 = load_recruit_policy()
        providers_k2 = providers_effettivi(report, "k2", policy_k2)
        denied_k2 = modelli_negati(policy_k2, "k2")
    except Exception as e:
        logger.warning(f"[K2] providers_effettivi fallito, catalogo non "
                       f"filtrato per provider: {e}")
        providers_k2 = None
        denied_k2 = None
    lista_cand: List[Dict[str, Any]] = []
    try:
        catalogo_reso, lista_cand = _render_catalog_for_elder(
            cat_doc, providers=providers_k2, denied=denied_k2, con_lista=True)
    except Exception as e:
        logger.warning(f"[K2] render del catalogo fallito, slot dichiarato vuoto: {e}")
        catalogo_reso = "(catalog could not be rendered — treat it as unavailable)"
        lista_cand = []
    try:
        chains = smuggler.chains() if smuggler is not None else None
    except Exception as e:
        logger.warning(f"[K2] chains() fallito (vista oracolo), slot senza cablaggio: {e}")
        chains = None

    inputs = {
        "inspector_verdict": report.render(),
        "recruiter_catalog": catalogo_reso,
        "env_models": _render_chains_for_oracle(chains),
    }

    import uuid
    from circle_dragon import CircleRequest
    sid = str(uuid.uuid4())
    _congela_maniglie(sid, report, lista_cand)
    return CircleRequest(
        session_id=sid,
        mode="pro_circle",
        subject="Model Recruitment Review",
        circle_context="recruit",
        spec_key="recruit",
        pro_inputs=inputs,
        origin=origin,
    )

# ══ THE RECRUIT CLOSE (item 118) ═════════════════════════════════════════════
_COPPIA = re.compile(r"\b(M\d{2,})\s*[:>=\-]{1,2}\s*(C\d{2,})\b")


def _coppie_dal_verdetto(testo: str) -> List[Tuple[str, str]]:
    """The `M07:C12` pairs written by the Oracle, taken by Python.

    ⚖️ This is NOT "making a figure write the names", and it is the distinction that
    holds: a HANDLE is a closed vocabulary that Python coined in
    this round, not a free name. An invented ref gets in nowhere
    — `resolve_orders` refuses it with a declared line ("no model
    carries the ref …"), which is exactly the job the gate exists for.
    A model NAME, on the other hand, would have nothing to be verified
    against: that is why the figures read handles and not names.

    Order kept and duplicates removed: the same pair typed twice
    in the prose is one order row, not two."""
    viste, out = set(), []
    for m, c in _COPPIA.findall(testo or ""):
        if (m, c) not in viste:
            viste.add((m, c))
            out.append((m, c))
    return out


def _rimappa(coppie: List[Tuple[str, str]], foto: Dict[str, Any],
             report, lista_cand: List[Dict[str, Any]]
             ) -> Tuple[List[Tuple[str, str]], List[str]]:
    """Handles of the OPENING -> handles of NOW, going through the tag.

    ⚠️ This is the point of the block. The figure chose `M01` by reading the
    report of the opening; here we look at WHO `M01` was in that snapshot, and we
    look for that tag in the report of now. If in the meantime the positions
    have shifted, the order follows the model and not the number.

    ⚖️ And it resolves on the report of NOW, not on the snapshot: the env line is
    written now, so it must be validated now. A model that vanished from the catalog between the
    reunion and the close must stop the order — with the snapshot alone it would have
    passed, because it was in the snapshot."""
    per_targa_m = {_identita_modello(m): m.handle for m in report.models if m.handle}
    per_targa_c = {_identita_candidato(c): c["handle"] for c in lista_cand if c.get("handle")}
    fuori, persi = [], []
    for mref, cref in coppie:
        targa_m = (foto.get("models") or {}).get(mref)
        targa_c = (foto.get("candidates") or {}).get(cref)
        if targa_m is None or targa_c is None:
            persi.append(f"{mref}:{cref} — non era in questo giro "
                         f"(la riunione ne ha coniate altre)")
            continue
        nuovo_m, nuovo_c = per_targa_m.get(targa_m), per_targa_c.get(targa_c)
        if nuovo_m is None:
            persi.append(f"{mref}:{cref} — {targa_m} non e' piu' in servizio")
            continue
        if nuovo_c is None:
            persi.append(f"{mref}:{cref} — {targa_c} non e' piu' nel catalogo")
            continue
        fuori.append((nuovo_m, nuovo_c))
    return fuori, persi


async def close_recruit_request(alchemist, smuggler, staging, catalog_store,
                                sid: str, verdetto: str) -> str:
    """`recruit_close`: from the verdict of the reunion to the env lines, with nobody in between.

    No human in the middle, and that is the point: the King opens and watches, the system
    closes. What makes it possible without trusting a figure is
    that every ref goes through TWO automatic checks — the snapshot of the handles
    (was it from this round? does it still point to that model?) and the six refusals of
    `resolve_orders` (does it exist? is it not itself? does the kingdom declare the slot? is the
    provider among the effective ones? is the model forbidden by the King? — the last,
    item 118, closed on 31/08).

    Returns the text of `render_orders`, already including the refusals: a
    short list read as complete is the defect that `Ordine` has always avoided.
    """
    from inspector import (resolve_orders, render_orders, load_recruit_policy)
    try:
        foto = json.loads(_percorso_maniglie(sid).read_text(encoding="utf-8"))
    except Exception as e:
        return (f"RECRUIT CLOSE — cannot resolve session {sid[:8]}: the handle "
                f"snapshot taken at opening is missing or unreadable ({e}). "
                f"No env line was written. Re-run recruit_open.")

    coppie = _coppie_dal_verdetto(verdetto)
    if not coppie:
        return (f"RECRUIT CLOSE — session {sid[:8]}: the reunion's verdict "
                f"names no M..:C.. pair. Nothing to resolve, nothing written.")

    report = await k2_stage_and_inspect(alchemist, smuggler, staging, catalog_store)
    cat_doc = None
    try:
        cat_doc = catalog_store.current() if catalog_store is not None else None
    except Exception as e:
        logger.warning(f"[K2] catalogo non leggibile in chiusura: {e}")
    policy_k2 = load_recruit_policy()
    try:
        from inspector import providers_effettivi, modelli_negati
        prov = providers_effettivi(report, "k2", policy_k2)
        neg = modelli_negati(policy_k2, "k2")
    except Exception as e:
        logger.warning(f"[K2] providers_effettivi fallito in chiusura: {e}")
        prov = None
        neg = None
    _, lista_cand = _render_catalog_for_elder(cat_doc, providers=prov, denied=neg,
                                              con_lista=True)

    vive, persi = _rimappa(coppie, foto, report, lista_cand)
    # A SINGLE READ of `recruit_policy.json` for the whole close (01/09,
    # external audit finding 1, collateral measure): before there were two
    # (`providers_effettivi` above, `resolve_orders` here) — a file the King
    # writes by hand could change between the two, and the catalog shown and the
    # gate that closes would see two different policies in the same
    # request.
    ordini = resolve_orders(report, lista_cand, vive, policy=policy_k2)
    testo = render_orders(ordini)
    if persi:
        # THE SKIPPED ONES ARE PRINTED. An order that vanishes between the reunion and the
        # file is the quickest way to read a short list believing it
        # complete — the same rule for which `resolve_orders` does not discard the
        # refusals but writes them with the reason.
        testo += ("\n\nDROPPED BEFORE THE GATE — chosen at the reunion, not "
                  "resolvable now:\n" + "\n".join(f"  · {r}" for r in persi))
    logger.info(f"[K2] recruit_close {sid[:8]}: {len(coppie)} coppie lette, "
                f"{len(vive)} rimappate, {len(persi)} cadute")
    return testo


def leggi_verdetto_depositato(sid: str, box: str = "recruit") -> str:
    """The verdict of reunion `sid`, from the deposit of `_deposita_verdetto`.

    ⚖️ From the DEPOSIT and not from the transcript, and that is why on 30/08 the
    recruit circle gained `deposita_verdetto=True`: the Muse renames the consumed
    transcripts and the Librarian deletes the `.done` ones after 14
    days. A close that read from there would have worked for two
    weeks and then would have stopped, without an error.

    The session_id is in the file NAME (see `_deposita_verdetto`), which is also
    the key of the handles snapshot: the same reunion is found from
    both sides without anybody retyping anything."""
    try:
        from circle_dragon import TRANSCRIPT_DIR
        base = Path(TRANSCRIPT_DIR) / box / "news"
        trovati = sorted(base.glob(f"*_recruit_{sid}.md"))
        if not trovati:
            return ""
        testo = trovati[0].read_text(encoding="utf-8")
        # The header of the deposit is separated from the body by `---`: keep
        # the body, or the pairs would be searched for inside the metadata too.
        return testo.split("\n---\n", 1)[-1].strip()
    except Exception as e:
        logger.warning(f"[K2] verdetto depositato non leggibile per {sid[:8]}: {e}")
        return ""

"""
circle_librarian.py — K2's memory guardian (the Librarian of the Circle).

Same skeleton as librarian.py (K1) — NOT a direct port (K2 has no
Camp/task_nodes, no Journal), but the same proven pattern applied
to the REAL K2 schemas, verified by reading the code before writing this
patch (see the release note for the details of the verification).

── WHAT IT PRUNES BY DEFAULT (operational telemetry and archives, never live data) ──

  1. circle_monk.db → circle_sessions. One row per session, never cleaned
     until now. It touches ONLY rows with status IN ('completed','failed') and
     completed_at < threshold — a session still 'started' is not "old
     data", it is an anomaly to investigate, not to hide by deleting it
     (verified: both close_session and fail_session set completed_at).

  2. .done transcripts on disk (data2/museboxes/*/sessions/*.done PLUS the
     legacy flat dir data2/transcripts/*.done) — renamed after the
     Muse has already consumed them into memory patterns, never deleted
     (confirmed via circle_dragon._mark_transcripts_processed). Never
     .json/.musing (work still live or claimed).

  3. Circle Tower (circle_tower/<category>/<slug>/failure.json) — cleanup
     by age on `last_seen` read FROM THE CONTENT of the JSON (real format
     verified: circle_tower._iso_now() = "%Y-%m-%dT%H:%M:%S", matches
     the parse). More robust than mtime and semantically correct: "slug
     with no new occurrences for N days".

  4. Royal Mail king_to_kingdom/_processed/ — ONLY the archive of orders already read and
     processed; cleanup by age of the file. (Until 31/10 also the _processed/ archives
     of Circle_Pyramid: the Pyramid is gone.)

  5. THE LINKS' SLOTS (20/12, dafare 273 step 3c) — in <slot>/k2/ of every ACTIVE link, the
     RELEASED receipts (done/) and the cards of what was refused (refused/), by age: the age
     is the time of the file, which for a receipt is the time K2 finished with it. NOT done
     here: this module does not know how a slot is made and does not import the Prince. The
     Dragon hands it ONE function (`links_prune`, the Prince's), which never touches the LIVE
     receipts (received/, at any age), taken/ or allowance/, and never anything of the linked
     program. So the order `prune` now removes files in the slots too.

── PRUNABLE BUT OFF BY DEFAULT — the cost ledger (the King's decision) ───

  circle_alchemist.db → consumption + session_costs. `consumption` is
  the exact K2 equivalent of K1's `model_call`, which K1's librarian.py
  treats as PERMANENT ("cost tracking — never lose this", never pruned
  at any age — verified). Here the default is the same: prune_consumption
  and prune_session_costs start as False. The code exists and is tested, but
  it stays DORMANT until the King decides that the ledger is not permanent.
  A deleted ledger cannot be recovered; turning it on is a flag.
  (env in circle_dragon.py: KINGDOM2_LIBRARIAN_PRUNE_CONSUMPTION=1).

── WHAT IT NEVER TOUCHES ─────────────────────────────────────────────────

  reunions — EVERY column (box_targets, hermit_allowed,
  budget_usd, box_prompts, box_files, grade_pin, kid_scout_enabled,
  muse_compress_allowed, total_cost_usd) is live governance data,
  exactly like laws/excommunications/memory_* in K1's librarian.py.
  The Librarian NEVER writes to reunions, for any reason: circle_sessions
  is a child table (FOREIGN KEY reunion_id), deleting rows there never
  touches the parent.

  elder_memory.py (wisdom_patterns/vec_wisdom) — LEARNED data, not
  historical accumulation; K1's librarian excludes the equivalent
  (memory_short/memory_long) for the same reason.

  The King's OUTBOX (kingdom2_mail/kingdom_to_king/) — NEVER pruned. The
  unique notifications (standby, budget) overwrite the same `kind`,
  so only one survives, but it can legitimately be OLD if
  the state is stable (e.g. standby stuck for 40 days): it is the current
  valid state, not garbage, and the King would not rewrite it until it
  transitions again idle→busy→idle. When in doubt, do not delete (K1 principle).

  Anything that lives only in RAM (the Smuggler's grade catalog,
  the KNNRouter vectors) — not persisted, outside the domain of this
  module.

  Transcripts .json/.musing not yet .done; the King's orders not yet
  archived in _processed/.

── DESIGN INVARIANTS — identical to K1, not reinvented ──────────────────

  NEVER FATAL      — a pruning error is logged and counted, it never
                      propagates up to the caller. The Circle runs just fine
                      without the Librarian; the opposite must never
                      happen.
  MICRO-BATCHED     — every write is in batches (200-500 rows) — WAL growth
                      and lock time always bounded.
  BEGIN IMMEDIATE   — fail-fast on contention instead of blocking
                      indefinitely; combined with busy_timeout=5000ms.
  CHECKPOINT (PASSIVE) after every pass — never a WAL that outlives the data
                      it was protecting.
  OWN CONNECTIONS — never shared with Monk/Alchemist while they are
                      hot — isolation from the transactions on the hot path.
"""
from __future__ import annotations

import asyncio
import glob
import json
import logging
import os
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Kingdom2.Librarian")

# What the Tower's pruning and count fall back on if circle_tower does not import. ONE copy (they
# were two, and both had missed `garrison_overflow` when the Tower gained it): test_ponte_k2.py
# holds it equal to circle_tower.CATEGORIES, in both directions.
FALLBACK_TOWER_CATEGORIES = ("prince_dispatch", "session_failure", "channel_failure",
                             "budget_exceeded", "garrison_overflow")


# ─────────────────────────────── configuration ────────────────────────────

@dataclass
class LibrarianConfig:
    """All the retention thresholds in one place. Explicit defaults,
    proposed (not decided on our own) — see the release note for the
    reasoning behind each; all can be overridden via env in
    circle_dragon.py, same pattern as every other constant in that file."""

    # ── circle_alchemist.db: consumption (the cost ledger) ──────────────────
    # OFF BY DEFAULT. `consumption` is the K2 equivalent of K1's `model_call`,
    # which K1's librarian.py explicitly treats as permanent
    # ("cost tracking — never lose this", never pruned at any age). The same
    # treatment is the default here: the pruning code exists and is tested,
    # but stays DORMANT until the King explicitly decides that the ledger
    # is not permanent (prune_consumption=True). A deleted ledger cannot be
    # recovered; turning it on is a flag. Reversibility above all.
    prune_consumption: bool = False
    consumption_keep_days: float = 30.0
    consumption_batch: int = 500

    # ── circle_monk.db: circle_sessions (operational telemetry) ─────────────
    # ON by default: it is telemetry, not an accounting book.
    sessions_keep_days: float = 30.0
    sessions_batch: int = 200

    # ── .done transcripts on disk ────────────────────────────────────────────
    transcripts_keep_days: float = 14.0

    # ── Circle Tower ──────────────────────────────────────────────────────────
    tower_keep_days: float = 14.0

    # ── circle_alchemist.db: session_costs (per-session aggregate of the ledger)─
    # OFF BY DEFAULT, same logic as consumption: it is part of the same
    # accounting book. It follows prune_consumption unless explicitly overridden.
    prune_session_costs: bool = False
    session_costs_keep_days: float = 90.0
    session_costs_batch: int = 200

    # ── Royal Mail: ONLY the _processed/ archive ─────────────────
    # The outbox (kingdom_to_king/) is NEVER pruned: the unique notifications
    # (standby, budget) overwrite the same `kind`, so only one survives,
    # but it can legitimately be OLD if the state is stable
    # (e.g. standby stuck for 40 days) — it is the current valid state, not garbage.
    # The King would not rewrite it until it transitions again idle→busy→idle.
    # Same K1 principle: when in doubt, do not delete.
    mail_processed_keep_days: float = 30.0

    # ── The links' slots: receipts and refusals in <slot>/k2/ ───────────────
    # Same age as the mail archive, counted from when K2 FINISHED with the file (the
    # release of a receipt, the refusal of a take). The live receipts are never pruned.
    # The same number as prince.KEEP_DAYS (what the Prince uses when a slot is full):
    # test_ponte_k2.py holds the two equal.
    links_keep_days: float = 30.0

    # ── SQLite tuning ──────────────────────────────────────────────────────────
    busy_timeout_ms: int = 5000

    # ── Auto-trigger (Dragon integration) ─────────────────────────────────────
    trigger_every_n_sessions: int = 100


# ─────────────────────────────── report ───────────────────────────────────

@dataclass
class PruneReport:
    """Structured reporting — suited to Royal Mail / Scholar-style
    logging, same role as K1's PruneReport."""
    ts: float = field(default_factory=time.time)
    duration_s: float = 0.0
    consumption_deleted: int = 0
    session_costs_deleted: int = 0
    circle_sessions_deleted: int = 0
    transcripts_deleted: int = 0
    tower_entries_deleted: int = 0
    mail_files_deleted: int = 0
    links_files_deleted: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def total_removed(self) -> int:
        return (
            self.consumption_deleted + self.session_costs_deleted +
            self.circle_sessions_deleted + self.transcripts_deleted +
            self.tower_entries_deleted +
            self.mail_files_deleted + self.links_files_deleted
        )

    def summary(self) -> str:
        lines = [
            f"[LIBRARIAN-K2] Potatura in {self.duration_s:.1f}s — "
            f"{self.total_removed} elementi rimossi totali.",
            f"  Alchemist: {self.consumption_deleted} righe consumption · "
            f"{self.session_costs_deleted} righe session_costs.",
            f"  Monk:      {self.circle_sessions_deleted} sessioni chiuse eliminate.",
            f"  Trascritti: {self.transcripts_deleted} file .done rimossi.",
            f"  Tower:     {self.tower_entries_deleted} voci di fallimento rimosse.",
            f"  RoyalMail: {self.mail_files_deleted} ordini archiviati rimossi (outbox intatta).",
            f"  Links:     {self.links_files_deleted} released receipts and cards removed from the slots.",
        ]
        if self.errors:
            shown = "; ".join(self.errors[:3])
            suffix = f" (+{len(self.errors) - 3} altri)" if len(self.errors) > 3 else ""
            lines.append(f"  ⚠  {len(self.errors)} errori non fatali: {shown}{suffix}")
        return "\n".join(lines)


# ─────────────────────────────── main figure ───────────────────────────────

class Librarian:
    """
    The guardian of Kingdom 2's memory. It opens its own SQLite connections;
    it never shares them with Monk/Alchemist. Meant to run from a background
    asyncio.Task, never on the hot path of a session.
    """

    def __init__(
        self,
        config: Optional[LibrarianConfig] = None,
        *,
        alchemist_db: Optional[str] = None,
        monk_db: Optional[str] = None,
        transcript_dir: Optional[str] = None,
        legacy_transcript_dir: Optional[str] = None,
        tower_dir: Optional[str] = None,
        mail_dir: Optional[str] = None,
        links_prune: Optional[Any] = None,
    ):
        self.cfg = config or LibrarianConfig()
        # async (keep_days) -> {"removed": n, "errors": [...]}: the Prince's, given by the Dragon.
        # None with no link declared (no Prince), and for the CLI's `stats` (which only counts).
        self._links_prune = links_prune
        self._alchemist_db = alchemist_db
        self._monk_db = monk_db
        self._transcript_dir = transcript_dir
        self._legacy_transcript_dir = legacy_transcript_dir
        self._tower_dir = tower_dir
        self._mail_dir = mail_dir
        self._running = False   # guardia contro run concorrenti
        logger.info(
            "[LIBRARIAN-K2] Bibliotecario pronto — "
            f"alchemist={alchemist_db} monk={monk_db} "
            f"transcripts={transcript_dir} tower={tower_dir} "
            f"mail={mail_dir}"
        )

    # ── helper SQLite ─────────────────────────────────────────────────────────

    def _connect(self, path: str) -> sqlite3.Connection:
        conn = sqlite3.connect(path, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(f"PRAGMA busy_timeout={self.cfg.busy_timeout_ms};")
        return conn

    def _checkpoint(self, conn: sqlite3.Connection) -> None:
        """Compacts the WAL, best-effort, never fatal. PASSIVE: it never blocks
        concurrent readers/writers — appropriate for a run in the
        background, unlike an aggressive TRUNCATE, to be kept for
        a clean shutdown (not needed here: K2 has no separate
        "last round before shutting down" life cycle for the Alchemist/Monk)."""
        try:
            conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
            conn.commit()
        except Exception as e:
            logger.debug(f"[LIBRARIAN-K2] checkpoint saltato: {e}")

    def _delete_batched(
        self, conn: sqlite3.Connection, *, select_sql: str, select_args: tuple,
        delete_sql: str, batch: int, label: str,
    ) -> int:
        """Common micro-batch DELETE engine: selects a batch of rowids,
        deletes in a BEGIN IMMEDIATE transaction, repeats until no
        candidates are left or contention makes the batch get skipped (the next
        trigger resumes where it left off — never an error that
        propagates)."""
        total = 0
        while True:
            rows = conn.execute(select_sql, select_args + (batch,)).fetchall()
            if not rows:
                break
            ids = [r[0] for r in rows]
            ph = ",".join("?" * len(ids))
            try:
                conn.execute("BEGIN IMMEDIATE;")
                conn.execute(delete_sql.format(ph=ph), ids)
                conn.execute("COMMIT;")
                total += len(ids)
            except sqlite3.OperationalError as e:
                try:
                    conn.execute("ROLLBACK;")
                except Exception:
                    pass
                logger.warning(
                    f"[LIBRARIAN-K2] {label}: lotto di {len(ids)} righe "
                    f"saltato (DB occupato): {e}"
                )
                break
        return total

    # ── 1. circle_alchemist.db: consumption ─────────────────────────────────

    def _prune_consumption_sync(self, report: PruneReport) -> None:
        # OFF by default: the cost ledger is permanent until the King
        # decides otherwise (prune_consumption=True). See LibrarianConfig.
        if not self._alchemist_db or not self.cfg.prune_consumption:
            return
        try:
            conn = self._connect(self._alchemist_db)
        except Exception as e:
            report.errors.append(f"prune_consumption connect: {e}")
            logger.error(f"[LIBRARIAN-K2] {e}")
            return
        try:
            cutoff = time.time() - self.cfg.consumption_keep_days * 86_400
            total = self._delete_batched(
                conn,
                select_sql="SELECT id FROM consumption WHERE ts < ? ORDER BY id ASC LIMIT ?",
                select_args=(cutoff,),
                delete_sql="DELETE FROM consumption WHERE id IN ({ph})",
                batch=self.cfg.consumption_batch,
                label="consumption",
            )
            report.consumption_deleted = total
            if total:
                logger.info(f"[LIBRARIAN-K2] 🧾 Consumption: {total} righe rimosse "
                             f"(> {self.cfg.consumption_keep_days:.0f}gg).")
            self._checkpoint(conn)
        except Exception as e:
            msg = f"prune_consumption: {e}"
            report.errors.append(msg)
            logger.error(f"[LIBRARIAN-K2] {msg}")
        finally:
            try: conn.close()
            except Exception: pass

    # ── 5. circle_alchemist.db: session_costs ────────────────────────────────

    def _prune_session_costs_sync(self, report: PruneReport) -> None:
        # OFF by default, same logic as consumption (same ledger).
        if not self._alchemist_db or not self.cfg.prune_session_costs:
            return
        try:
            conn = self._connect(self._alchemist_db)
        except Exception as e:
            report.errors.append(f"prune_session_costs connect: {e}")
            logger.error(f"[LIBRARIAN-K2] {e}")
            return
        try:
            cutoff = time.time() - self.cfg.session_costs_keep_days * 86_400
            total = self._delete_batched(
                conn,
                select_sql=(
                    "SELECT session_id FROM session_costs "
                    "WHERE ts_start < ? ORDER BY ts_start ASC LIMIT ?"
                ),
                select_args=(cutoff,),
                delete_sql="DELETE FROM session_costs WHERE session_id IN ({ph})",
                batch=self.cfg.session_costs_batch,
                label="session_costs",
            )
            report.session_costs_deleted = total
            if total:
                logger.info(f"[LIBRARIAN-K2] 🧾 Session_costs: {total} righe rimosse "
                             f"(> {self.cfg.session_costs_keep_days:.0f}gg).")
            self._checkpoint(conn)
        except Exception as e:
            msg = f"prune_session_costs: {e}"
            report.errors.append(msg)
            logger.error(f"[LIBRARIAN-K2] {msg}")
        finally:
            try: conn.close()
            except Exception: pass

    # ── 2. circle_monk.db: circle_sessions ────────────────────────────────────

    def _prune_circle_sessions_sync(self, report: PruneReport) -> None:
        """ONLY status IN ('completed','failed') — a 'started' session
        (stuck/orphaned) is never touched: it is not old data, it is
        an anomaly to investigate. reunions is never written by this
        method — it is a child table (FK reunion_id), the DELETE here
        never touches the parent."""
        if not self._monk_db:
            return
        try:
            conn = self._connect(self._monk_db)
        except Exception as e:
            report.errors.append(f"prune_circle_sessions connect: {e}")
            logger.error(f"[LIBRARIAN-K2] {e}")
            return
        try:
            cutoff = time.time() - self.cfg.sessions_keep_days * 86_400
            total = self._delete_batched(
                conn,
                select_sql=(
                    "SELECT id FROM circle_sessions "
                    "WHERE status IN ('completed','failed') AND completed_at < ? "
                    "ORDER BY id ASC LIMIT ?"
                ),
                select_args=(cutoff,),
                delete_sql="DELETE FROM circle_sessions WHERE id IN ({ph})",
                batch=self.cfg.sessions_batch,
                label="circle_sessions",
            )
            report.circle_sessions_deleted = total
            if total:
                logger.info(f"[LIBRARIAN-K2] 🗂  Circle_sessions: {total} sessioni chiuse "
                             f"rimosse (> {self.cfg.sessions_keep_days:.0f}gg).")
            self._checkpoint(conn)
        except Exception as e:
            msg = f"prune_circle_sessions: {e}"
            report.errors.append(msg)
            logger.error(f"[LIBRARIAN-K2] {msg}")
        finally:
            try: conn.close()
            except Exception: pass

    # ── 3. .done transcripts on disk ──────────────────────────────────────────

    def _prune_transcripts_sync(self, report: PruneReport) -> None:
        """Removes ONLY *.done files (never .json/.musing — live or
        claimed work). The age is the file's last modification time: a .done is
        written (rename) only once, at the end of
        _mark_transcripts_processed, so its mtime is exactly the
        moment the Muse finished consuming it."""
        cutoff = time.time() - self.cfg.transcripts_keep_days * 86_400
        removed = 0
        dirs = []
        if self._transcript_dir:
            dirs.append(os.path.join(self._transcript_dir, "*", "sessions", "*.done"))
        if self._legacy_transcript_dir:
            dirs.append(os.path.join(self._legacy_transcript_dir, "*.done"))
        for pattern in dirs:
            try:
                for fp in glob.glob(pattern):
                    try:
                        if os.path.getmtime(fp) < cutoff:
                            os.remove(fp)
                            removed += 1
                    except FileNotFoundError:
                        pass
                    except Exception as e:
                        report.errors.append(f"prune_transcripts '{fp}': {e}")
            except Exception as e:
                msg = f"prune_transcripts glob '{pattern}': {e}"
                report.errors.append(msg)
                logger.error(f"[LIBRARIAN-K2] {msg}")
        report.transcripts_deleted = removed
        if removed:
            logger.info(f"[LIBRARIAN-K2] 📜 Trascritti: {removed} file .done rimossi "
                         f"(> {self.cfg.transcripts_keep_days:.0f}gg).")

    # ── 4. Circle Tower ───────────────────────────────────────────────────────

    def _prune_tower_sync(self, report: PruneReport) -> None:
        """Reads last_seen from the content of each failure.json (not the file's
        mtime — more robust, independent of how the filesystem
        records atomic replaces) and removes the whole slug folder if it is
        older than the threshold. Best-effort: a slug that changes right at
        the instant of reading is simply skipped on the next
        round, never an error that propagates."""
        if not self._tower_dir:
            return
        try:
            from circle_tower import CATEGORIES
        except Exception:
            CATEGORIES = FALLBACK_TOWER_CATEGORIES
        cutoff = time.time() - self.cfg.tower_keep_days * 86_400
        removed = 0
        import shutil
        import datetime
        for cat in CATEGORIES:
            cat_dir = os.path.join(self._tower_dir, cat)
            try:
                entries = list(Path(cat_dir).iterdir())
            except (FileNotFoundError, PermissionError):
                continue
            for entry in entries:
                if not entry.is_dir():
                    continue
                fp = entry / "failure.json"
                if not fp.exists():
                    continue
                try:
                    data = json.loads(fp.read_text(encoding="utf-8"))
                    last_seen = data.get("last_seen") or data.get("first_seen")
                    if not last_seen:
                        continue
                    ts = datetime.datetime.strptime(
                        last_seen, "%Y-%m-%dT%H:%M:%S"
                    ).timestamp()
                    if ts < cutoff:
                        shutil.rmtree(entry, ignore_errors=True)
                        if not entry.exists():
                            removed += 1
                except Exception as e:
                    report.errors.append(f"prune_tower '{entry}': {e}")
        report.tower_entries_deleted = removed
        if removed:
            logger.info(f"[LIBRARIAN-K2] 🏰 Tower: {removed} voci rimosse "
                         f"(> {self.cfg.tower_keep_days:.0f}gg senza nuove occorrenze).")

    # ── 6b. Royal Mail: ONLY the _processed/ archive (never the outbox) ───────

    def _prune_mail_sync(self, report: PruneReport) -> None:
        """Prunes ONLY the King's orders already archived in king_to_kingdom/_processed/.
        The outbox (kingdom_to_king/) is NEVER touched — see LibrarianConfig:
        the unique notifications are valid current state, not garbage, even
        when old."""
        if not self._mail_dir:
            return
        removed = 0
        cutoff = time.time() - self.cfg.mail_processed_keep_days * 86_400
        pattern = os.path.join(self._mail_dir, "king_to_kingdom", "_processed", "*")
        try:
            for fp in glob.glob(pattern):
                if not os.path.isfile(fp):
                    continue
                try:
                    if os.path.getmtime(fp) < cutoff:
                        os.remove(fp)
                        removed += 1
                except FileNotFoundError:
                    pass
                except Exception as e:
                    report.errors.append(f"prune_mail '{fp}': {e}")
        except Exception as e:
            msg = f"prune_mail glob '{pattern}': {e}"
            report.errors.append(msg)
            logger.error(f"[LIBRARIAN-K2] {msg}")
        report.mail_files_deleted = removed
        if removed:
            logger.info(f"[LIBRARIAN-K2] ✉️  Royal Mail: {removed} ordini archiviati "
                         f"rimossi (> {self.cfg.mail_processed_keep_days:.0f}gg). Outbox intatta.")

    # ── 6c. The links' slots (the Prince does it: see the module docstring, 5) ─

    async def _prune_links(self, report: PruneReport) -> None:
        """Never fatal, like every other pass: whatever the hook does, the run goes on."""
        if self._links_prune is None:
            return
        try:
            done = await self._links_prune(self.cfg.links_keep_days)
            report.links_files_deleted = int(done.get("removed") or 0)
            report.errors.extend(str(e) for e in (done.get("errors") or ()))
        except Exception as e:
            report.errors.append(f"prune_links: {type(e).__name__}: {e}")

    # ── orchestrazione ───────────────────────────────────────────────────────

    async def run(self) -> PruneReport:
        """
        Full run, same priority order as the module docstring.
        Silently skipped if a run is already in progress (the next trigger
        will resume — never two concurrent runs on the same files/rows).
        """
        if self._running:
            logger.debug("[LIBRARIAN-K2] Potatura già in corso — skip.")
            return PruneReport(errors=["skipped: already running"])
        self._running = True
        report = PruneReport()
        t0 = time.monotonic()
        try:
            # Cost ledger: OFF by default (see LibrarianConfig). The thread is
            # not even spawned if the King has not turned it on.
            if self.cfg.prune_consumption:
                await asyncio.to_thread(self._prune_consumption_sync, report)
            await asyncio.to_thread(self._prune_circle_sessions_sync, report)
            await asyncio.to_thread(self._prune_transcripts_sync, report)
            await asyncio.to_thread(self._prune_tower_sync, report)
            if self.cfg.prune_session_costs:
                await asyncio.to_thread(self._prune_session_costs_sync, report)
            await asyncio.to_thread(self._prune_mail_sync, report)
            await self._prune_links(report)
        except Exception as e:
            report.errors.append(f"orchestration: {e}")
            logger.error(f"[LIBRARIAN-K2] Errore non atteso nell'orchestrazione: {e}")
        finally:
            report.duration_s = time.monotonic() - t0
            self._running = False
        logger.info(report.summary())
        return report

    # ── stats (sola lettura, per circle_king.py) ──────────────────────────────

    async def db_stats(self) -> Dict[str, Any]:
        """Read-only snapshot: row count for each table +
        file size. Useful to the King to judge the urgency of a manual
        run or to check that the cleanup was effective. No
        writes, no lock beyond a shared read."""
        def _stats_sync() -> Dict[str, Any]:
            out: Dict[str, Any] = {}
            pairs = [
                ("alchemist", self._alchemist_db, [
                    ("consumption_rows",   "SELECT COUNT(*) FROM consumption"),
                    ("session_costs_rows", "SELECT COUNT(*) FROM session_costs"),
                ]),
                ("monk", self._monk_db, [
                    ("circle_sessions_rows",           "SELECT COUNT(*) FROM circle_sessions"),
                    ("circle_sessions_closed",
                     "SELECT COUNT(*) FROM circle_sessions WHERE status IN ('completed','failed')"),
                    ("reunions_rows",                  "SELECT COUNT(*) FROM reunions"),
                ]),
            ]
            for section, path, queries in pairs:
                if not path:
                    continue
                section_data: Dict[str, Any] = {}
                try:
                    section_data["file_mb"] = round(os.path.getsize(path) / (1024 * 1024), 2)
                except OSError:
                    section_data["file_mb"] = None
                try:
                    conn = self._connect(path)
                    for label, sql in queries:
                        try:
                            section_data[label] = conn.execute(sql).fetchone()[0]
                        except Exception:
                            section_data[label] = None
                    conn.close()
                except Exception as e:
                    section_data["error"] = str(e)
                out[section] = section_data

            def _count_glob(pattern: str) -> int:
                try:
                    return len(glob.glob(pattern))
                except Exception:
                    return 0

            if self._transcript_dir:
                out["transcripts_done"] = _count_glob(
                    os.path.join(self._transcript_dir, "*", "sessions", "*.done"))
            if self._tower_dir:
                try:
                    from circle_tower import CATEGORIES
                except Exception:
                    CATEGORIES = FALLBACK_TOWER_CATEGORIES
                out["tower_entries"] = sum(
                    _count_glob(os.path.join(self._tower_dir, cat, "*", "failure.json"))
                    for cat in CATEGORIES
                )
            if self._mail_dir:
                out["mail_outbox"] = _count_glob(
                    os.path.join(self._mail_dir, "kingdom_to_king", "*.json"))
                out["mail_processed"] = _count_glob(
                    os.path.join(self._mail_dir, "king_to_kingdom", "_processed", "*"))
            return out

        return await asyncio.to_thread(_stats_sync)



# Wiring: already hooked up in circle_dragon.py (build() builds Librarian
# with LIBRARIAN_ON/KINGDOM2_LIBRARIAN_TRIGGER_EVERY_N; fire-and-forget trigger
# in _run_session every N sessions; mailbox order 'prune' and CLI command
# 'stats' in circle_king.py). Consumption/session_costs stay OFF until
# KINGDOM2_LIBRARIAN_PRUNE_CONSUMPTION=1 turns them on explicitly.

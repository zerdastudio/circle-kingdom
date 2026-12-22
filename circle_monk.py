"""
circle_monk.py — The Circle's Session Tracker and Reunion Registry.

Two responsibilities:

  GLOSSARY — a "reunion" here IS a MUSEBOX: a CONTAINER with its
                      own name (policy, per-role prompts, reference files,
                      folder on disk data2/museboxes/<box>/). It is NOT the
                      "Muse Queen" of muse.py, which is instead a COUNCIL that
                      runs (Elder→Kid→Elder) and distills the transcripts into the
                      Elder's memory. Container versus process: the
                      Muse Queen runs ON a musebox, and a musebox can
                      deny it access (muse_compress_allowed=0) while remaining
                      fully operational. See the glossary note in
                      muse.py.

  REUNION REGISTRY  — named Circle session contexts. Each reunion has its own
                      profile (authorization level), memory domain scope,
                      commandable targets (box_targets) and budget limit.
                      Examples: "kingdom" (internal governance, no targets),
                      "research" (research, no targets),
                      "client_acme" (external, no targets).

  SESSION TRACKING  — one row per Circle session (Formation A/B/M). Each
                      session belongs to a reunion. Tracks status, turns,
                      cost, failure figure, duration.

K2 Monk tracks sessions + reunion contexts.

Concurrency: single-thread executor + asyncio.Lock — same pattern as
circle_alchemist.py, elder_memory.py. Handles CIRCLE_MAX_CONCURRENT=3.

Wiring (circle_dragon.py):
    monk = CircleMonk(circle_path("CIRCLE_KINGDOM_DB"))
    ...
    reunion = await monk.get_reunion(reunion_id)
    monk.open_session(session_id, reunion_id, mode, subject)
    ...
    await monk.close_session(session_id, cost_usd=0.05, turns_done=4)
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import logging
import sqlite3
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger("Kingdom2.CircleMonk")

# ── THE DB NAME, DECLARED ONLY ONCE ───────────────────────────────────────────
#
# Before, this default was copied in eleven places, with TWO different values:
# `data2/circle_sessions.db` in circle_dragon.py and `data2/monk2.db` in the nine
# places of circle_king.py. As long as KINGDOM_DB is set it does not bite; the day
# it is missing, the Dragon and the CLI open two different files and neither of the two raises an
# error — you only notice because `box list` does not show the boxes you have
# just created.
#
# And there was the twin upstream: `.env.k2` said `data/monk2.db`, the compose
# said `data/k2_monk.db`, and in the container the compose won. Three names for
# a single file.
#
# Now it is one. The name follows the K2 convention (`circle_alchemist.db`,
# `circle_pyramid`, CircleMonk/CircleDragon/CircleKing): everything that belongs to
# this Kingdom carries the prefix, and cannot be mistaken for K1 stuff.
# It lives under `data2/`, which bootstrap.sh declares K2's own tree.
#
# 03/08 — MOVED AGAIN, one step further. It was written here, "in the module that owns the
# DB", and it looked like the end of the story: but `preflight.py` still kept
# two copies of its own (in the k2 table and in the collision check with
# K1), because it could not import this file — too big, too many
# dependencies, and preflight runs BEFORE everything. So the value lives in
# `circle_paths.py`, a module with no dependencies that the code, the preflight
# check and the benches can all read together. The name `DEFAULT_DB_PATH` stays
# here and stays importable: whoever used it does not change a line.
from circle_paths import CIRCLE_PATHS as _CIRCLE_PATHS
DEFAULT_DB_PATH = _CIRCLE_PATHS["CIRCLE_KINGDOM_DB"][0]



def _safe_reunion_dirname(reunion_id: str) -> str:
    """Third twin of circle.py::_safe_box_name and
    CircleDragon._safe_box_dirname — same sanitizing, same reason:
    reunion_id ultimately comes from an order JSON, never a trusted
    path component (no '..', no '/', no leading dot).
    It is needed here for get_memory_db_path(), which generates a path for
    an unregistered box — found missing by the second external review."""
    import re as _re
    n = _re.sub(r"[^A-Za-z0-9_-]", "_", (reunion_id or "").strip())
    return (n.strip("._") or "unknown")[:80]


# ── PROFILES ──────────────────────────────────────────────────────────────────
# Authorization levels for reunions. Controls what a session is allowed to do.

PROFILE_KINGDOM_COUNCIL = "kingdom_council"   # full K1 read+write access
PROFILE_CLIENT_GENERAL  = "client_general"    # text-only, no K1 access
PROFILE_ASSET_GEN       = "asset_generation"  # can trigger K1 factory

ALL_PROFILES = {PROFILE_KINGDOM_COUNCIL, PROFILE_CLIENT_GENERAL, PROFILE_ASSET_GEN}

# Default reunions provisioned on first DB init.
# reunion_id → (profile, label, memory_domains, budget_usd,
#               hermit_allowed, memory_db_path)
# memory_db_path: "" = use global ELDER_WISDOM_DB; non-empty = dedicated box file
# Tuple: (profile, label, domains, budget, hermit, mem_db, box_targets)
# The last field is the CAP on the commandable targets — COMMAND_SETS keys
# separated by commas, '' = none. It must be declared HERE and not
# derived from the column default: a seeded box is born before anyone
# can configure it.
#
# In this copy 'kingdom' is born with NO targets: no custom circle of the
# catalog uses one from that box. A target is added when
# the circle that uses it exists: the whole value of a cap lies
# in being tight, and one raised in advance for convenience protects
# nothing for a year.
def _normalize_domains(raw):
    """List of memory domains, normalized: lowercase, no spaces, no
    duplicates, stable order. Twin of _normalize_targets above, same
    write boundary and same reason: whoever reads (today _infer_domain in
    circle.py) compares already-clean strings instead of cleaning them each time and
    risking doing it in two different ways.

    None stays None, and that is the distinction that holds up the whole preserve-on-update:
    None = "do not touch this box's domains", [] = "declared zero domains",
    two different things that must never be confused.

    It also closes a case that never had a guardian: memory_domains
    arriving as a STRING ("business,cross_domain", from a hand-written
    order). It ended up in the DB as a string, and downstream `dominio.value in "..."`
    became a SUBSTRING search instead of a membership one — true
    by chance, and falsely true for a domain that is a prefix of another.
    """
    if raw is None:
        return None
    parts = raw.split(",") if isinstance(raw, str) else [str(d) for d in raw]
    seen, out = set(), []
    for d in parts:
        k = d.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def _normalize_targets(raw) -> str:
    """CSV of target keys, normalized: lowercase, no spaces, no
    duplicates, stable order. Written ONCE at the write boundary, so
    whoever reads (the two gates) compares already-clean strings instead of cleaning them
    each time and risking doing it in two different ways."""
    if raw is None:
        return ""
    if isinstance(raw, (list, tuple, set)):
        parts = [str(t) for t in raw]
    else:
        parts = str(raw).split(",")
    seen, out = set(), []
    for t in parts:
        k = t.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    return ",".join(out)


# ── THE SEED ──────────────────────────────────────────────────────────────────
# Which boxes exist in a NEW kingdom. Not "which boxes are important": a
# box must be seeded when its ABSENCE is SILENTLY WRONG — that is,
# when, if missing, the system keeps running doing the wrong thing
# without saying so. If it stops with an error when missing, it is created by hand with
# `box create`.
#
# Why the rule matters: K2 has no `--wipe`, but K1 does. Until
# 02/08 the two Kingdoms shared the name KINGDOM_DB and could end up on
# the same file: a K1 wipe took this table away with it. Today the
# name is CIRCLE_KINGDOM_DB and the collision is no longer possible by
# construction — but the rule stays, because the two files can still be
# made to coincide by hand (and that is what preflight checks). At that
# point the SEEDED boxes come back and the hand-created ones vanish forever —
# and a box that vanishes raises no error: get_reunion falls back to 'default', and
# the session runs with the memory, targets and prompts of another box.
#
# NAMED FIELDS, not a positional tuple. Before they were positional and
# `muse_compress_allowed` was not even expressible: it took the column's DEFAULT 1.
# Adding a field to a tuple of nine means a tenth
# element that shifts everything — the same fragility closed elsewhere with
# kw_only. Here every missing item takes its own safe default.
#
# Retired on 28/07: two boxes, seeded and never used. They remain in the DB of
# whoever has already written them (the seed deletes nothing), but a new kingdom no longer
# has them.
_DEFAULT_REUNIONS = {
    # The fallback. The two gates rest on it: if it is missing, get_reunion
    # returns None and the defense is fail-closed — but everything else (memory,
    # prompts) loses its anchor. It must always be there.
    "default": dict(
        profile=PROFILE_CLIENT_GENERAL,
        label="General Purpose",
        domains=["cross_domain"],
        budget=5.0,
        memory_db="",            # "" = ELDER_WISDOM_DB globale
    ),

    # The box of internal governance. In this copy it is born with NO commandable
    # targets: a target is granted by hand (`box create kingdom
    # --targets <key>`), with a key of kingdom_manifest.COMMAND_SETS or the
    # name of a link declared in CIRCLE_LINKS.
    "kingdom": dict(
        profile=PROFILE_KINGDOM_COUNCIL,
        label="Internal Kingdom Governance",
        domains=["circle_strategy", "code_patterns", "business", "cross_domain"],
        budget=20.0,
        hermit=True,
        memory_db="elder/kingdom.db",
    ),

    # Private box: it is activated rarely and by hand, but its data must stay
    # its own over time.
    #
    # muse_compress_allowed=0 IS IN THE SEED, and it is not a detail: if this
    # row disappeared and the box were not seeded, a session here would fall back
    # to 'default' — global memory, and the Muse would mine transcripts that
    # were meant to stay private. It is not recoverable: those patterns would
    # already be in the shared memory. And seeding it WITHOUT the flag would be worse
    # than not seeding it: it would come back with the Muse on, looking protected.
    #
    # Note: seeding does NOT preserve the data. The data lives in elder/recruit.db and
    # in circle_sessions; this row is configuration. It preserves the pointer
    # to the data and the privacy flag — which is what matters, because without the
    # pointer the data is there but nobody looks at it anymore.
    "recruit": dict(
        profile=PROFILE_CLIENT_GENERAL,
        label="Recruitment",
        domains=["cross_domain"],
        budget=5.0,              # the same as 'default': nobody
                                 # chose one, and an invented number would be
                                 # a decision made behind the scenes. One word
                                 # to change when you decide.
        memory_db="elder/recruit.db",
        muse_compress=False,     # the Muse does not mine this box
        # targets absent = "" : it commands no kingdom.
    ),
}



# ── SCHEMA ────────────────────────────────────────────────────────────────────

_SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

-- Named Circle session contexts.
-- Each reunion = one project/client/purpose with its own auth + memory scope.
CREATE TABLE IF NOT EXISTS reunions (
    reunion_id          TEXT    PRIMARY KEY,
    profile             TEXT    NOT NULL DEFAULT 'client_general',
    label               TEXT    NOT NULL DEFAULT '',
    memory_domains      TEXT    NOT NULL DEFAULT '["cross_domain"]',
    -- k1_access / k1_write NON CI SONO PIU' (03/08). Erano state ritirate dal
    -- COMPORTAMENTO il 27/07 e restavano nello schema perche' la migrazione
    -- verso box_targets le legge. Restare "solo per la migrazione" era il
    -- motivo per cui erano ancora scritte in dieci punti — seme, firma,
    -- upsert, SELECT del nucleo, log — cioe' dieci occasioni di divergere per
    -- due colonne che nessun cancello leggeva.
    --
    -- Erano due perche' servivano due cose diverse: PROPORRE comandi
    -- (k1_access, il manifest mostrato all'Oracolo) e CONSEGNARLI davvero a
    -- K1 (k1_write, il gate del Principe). Quella distinzione esisteva perche'
    -- i cerchi di DEFAULT potevano proporre e andava fermato il passo finale.
    -- Da quando comandano solo i cerchi personalizzati — codice fidato, che o
    -- dispaccia o non dispaccia — "propone ma non consegna" non ha piu' un
    -- utente.
    --
    -- LA MIGRAZIONE RESTA E CONTINUA A FUNZIONARE: gira solo quando manca
    -- box_targets, cioe' solo su un FILE vecchio, che le colonne ce le ha
    -- comunque. Toglierle da questo CREATE TABLE non tocca un file esistente
    -- — SQLite non riscrive uno schema perche' e' cambiato il codice. Su un DB
    -- nuovo la migrazione non parte nemmeno, perche' box_targets c'e' gia'.
    -- I bersagli a cui questa box puo' comandare: chiavi di COMMAND_SETS
    -- (kingdom_manifest.py), separate da virgola. '' = NESSUNO.
    --
    -- E' un TETTO, non un instradamento: chi comanda e a chi lo dichiara il
    -- CERCHIO PERSONALIZZATO nella propria voce di catalogo (la spec
    -- `reflection` dichiara box='kingdom' e manifest_ref='k1'). Questa colonna non lo
    -- ripete: lo limita. Serve perche' i cerchi personalizzati nasceranno
    -- copiandosi a vicenda, e copiando si cambia la box e ci si dimentica il
    -- bersaglio — senza tetto quel refuso e' un cerchio che comanda il regno
    -- sbagliato dalla box sbagliata, con tetto e' un log e uno stop. E
    -- perche' "cosa puo' fare questa box?" deve avere una risposta
    -- guardando la box, non grepando i metodi dei cerchi.
    --
    -- DEFAULT '' — al contrario di muse_compress_allowed, che con DEFAULT 1
    -- fa nascere ogni box nuova con la Musa ACCESA: qui il verso giusto e'
    -- l'opposto, una box nuova non comanda niente finche' non glielo dici.
    -- Verificato ai due gate (circle_dragon per il manifest, prince per la
    -- consegna), entrambi fail-closed.
    box_targets         TEXT    NOT NULL DEFAULT '',
    budget_usd          REAL    NOT NULL DEFAULT 5.0,
    hermit_allowed      INTEGER NOT NULL DEFAULT 1,
    memory_db_path      TEXT    NOT NULL DEFAULT '',
    box_prompts         TEXT    NOT NULL DEFAULT '{}',
    -- Per-box REFERENCE FILES, per ruolo: {"elder": ["roi.md"], ...}
    -- Gemello di box_prompts, stessa forma e stesse regole: le chiavi sono i
    -- nomi di ruolo di circle.py, che codificano gia' il TIPO di cerchio
    -- ('elder_open' scatta solo nell'apertura dell'Elder Circle,
    -- 'oracle_training' solo nella chiusura del Training Circle), quindi questa
    -- singola colonna da' file diversi per ruolo E per formazione senza
    -- introdurre nessun concetto nuovo. ECCEZIONE dichiarata: 'kid' resta
    -- una chiave sola per tutte le formazioni che lo usano, di proposito —
    -- la sua personalizzazione si fa nel cerchio (il metodo), non nel ruolo.
    -- I nomi sono RELATIVI a data2/museboxes/<box>/files/ (la stessa cartella
    -- che 'temple sync' popola). Mai percorsi assoluti, mai '..': risolti e
    -- validati in circle.py, un nome che esce dalla cartella viene scartato.
    -- Sono DATI, non istruzioni: circle.py li inietta nel messaggio USER
    -- recintati da circle_hound, mai nel system.
    box_files           TEXT    NOT NULL DEFAULT '{}',
    muse_compress_allowed INTEGER NOT NULL DEFAULT 1,
    -- Per-box scout policy for kid_circle, TRI-STATE:
    --   -1 = inherit the global env default (KID_SCOUT_ENABLED, circle.py)
    --    0 = scout OFF by default for this box's kid_circles
    --    1 = scout ON  by default for this box's kid_circles
    -- Precedence at dispatch (circle_dragon._run_session): an order that
    -- carries scout_enabled explicitly always wins over this — it's a
    -- per-box DEFAULT, not a permission gate like k1_access. Only kid_circle
    -- reads it: main is always-on and training/elder always-off, both
    -- hardcoded in circle.py by design.
    kid_scout_enabled   INTEGER NOT NULL DEFAULT -1,
    -- Per-box grade pin: bypasses the whole-Circle premium/standard switch
    -- (apply_grade / K2_GRADE / a "set_grade" order) for every kid/elder/
    -- oracle turn run inside THIS box's sessions, resolved read-only from
    -- the Smuggler's grade catalog (circle_smuggler.acomplete's
    -- grade_override) — the global assignment every other box still uses
    -- is never touched, so a pinned box and one following the global grade
    -- run in true concurrency.
    --   ''         = no pin, follow the globally active grade (today's
    --                behavior for every existing box)
    --   'premium'  = every turn in this box's sessions pinned to premium
    --   'standard' = every turn in this box's sessions pinned to standard
    -- Unsatisfiable pin (no model registered for that grade/role group) ->
    -- fail-open, falls back to the global grade for that call, with a
    -- warning — see circle_smuggler.acomplete. Set via
    -- 'circle_king.py box create --grade premium|standard|follow'.
    grade_pin           TEXT    NOT NULL DEFAULT '',
    active              INTEGER NOT NULL DEFAULT 1,
    created_at          REAL    NOT NULL DEFAULT 0.0,
    total_sessions      INTEGER NOT NULL DEFAULT 0,
    success_count       INTEGER NOT NULL DEFAULT 0,
    failure_count       INTEGER NOT NULL DEFAULT 0,
    total_cost_usd      REAL    NOT NULL DEFAULT 0.0,
    last_session_at     REAL    NOT NULL DEFAULT 0.0
);

-- One row per Circle session (Formation A / B / M).
CREATE TABLE IF NOT EXISTS circle_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      TEXT    UNIQUE NOT NULL,
    reunion_id      TEXT    NOT NULL DEFAULT 'default',
    profile         TEXT    NOT NULL DEFAULT 'client_general',
    mode            TEXT    NOT NULL DEFAULT '',
    subject         TEXT    NOT NULL DEFAULT '',
    status          TEXT    NOT NULL DEFAULT 'started',
    turns_done      INTEGER NOT NULL DEFAULT 0,
    cost_usd        REAL    NOT NULL DEFAULT 0.0,
    error_figure    TEXT    NOT NULL DEFAULT '',
    error_msg       TEXT    NOT NULL DEFAULT '',
    started_at      REAL    NOT NULL DEFAULT 0.0,
    completed_at    REAL    NOT NULL DEFAULT 0.0,
    duration_sec    REAL    NOT NULL DEFAULT 0.0,
    FOREIGN KEY (reunion_id) REFERENCES reunions(reunion_id)
);

CREATE INDEX IF NOT EXISTS idx_sess_session_id  ON circle_sessions (session_id);
CREATE INDEX IF NOT EXISTS idx_sess_reunion      ON circle_sessions (reunion_id);
CREATE INDEX IF NOT EXISTS idx_sess_status       ON circle_sessions (status);
CREATE INDEX IF NOT EXISTS idx_sess_started      ON circle_sessions (started_at);
CREATE INDEX IF NOT EXISTS idx_sess_mode         ON circle_sessions (mode);
"""

# Session statuses
STATUS_STARTED   = "started"
STATUS_COMPLETED = "completed"
STATUS_FAILED    = "failed"


class CircleMonk:
    """
    K2 session tracker and reunion registry.

    Key invariant: every session belongs to a reunion. If you pass an unknown
    reunion_id to open_session(), it silently falls back to 'default' so
    cost tracking and stats are never blocked.
    """

    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        self._conn: Optional[sqlite3.Connection] = None
        self._db_executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="circle_monk_db"
        )
        self._write_lock = asyncio.Lock()
        logger.info(f"[CIRCLE-MONK] Ledger at: {db_path}")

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
            self._migrate_box_prompts_column()
            self._seed_default_reunions()
        return self._conn

    def _migrate_box_prompts_column(self) -> None:
        """CREATE TABLE IF NOT EXISTS only applies the full schema to a table
        that doesn't exist yet — a reunions table created before box_prompts
        (or muse_compress_allowed) was added here would never get the
        column, and every later query touching it would raise 'no such
        column'. ALTER TABLE ADD COLUMN is safe to attempt and cheap to skip:
        SQLite has no native 'ADD COLUMN IF NOT EXISTS', so check table_info
        first and only add what's actually missing. Never fatal — a failed
        migration here must not prevent the Kingdom from starting; the
        affected column just stays unavailable until investigated."""
        conn = self._conn
        try:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(reunions)").fetchall()}
            if "box_prompts" not in cols:
                conn.execute("ALTER TABLE reunions ADD COLUMN box_prompts TEXT NOT NULL DEFAULT '{}'")
                conn.commit()
                logger.info("[CIRCLE-MONK] Migrated reunions table: added box_prompts column")
            if "box_files" not in cols:
                # Default '{}' (no reference files): every EXISTING box
                # keeps exactly today's behavior
                # until someone declares some. Same preserve-current-behavior
                # rule as the migrations below.
                conn.execute("ALTER TABLE reunions ADD COLUMN box_files TEXT NOT NULL DEFAULT '{}'")
                conn.commit()
                logger.info("[CIRCLE-MONK] Migrated reunions table: added box_files column")
            if "muse_compress_allowed" not in cols:
                # Default 1 (ON): existing boxes keep today's behavior
                # (everything gets compressed) unless someone explicitly
                # turns it off for a specific box.
                conn.execute(
                    "ALTER TABLE reunions ADD COLUMN muse_compress_allowed "
                    "INTEGER NOT NULL DEFAULT 1"
                )
                conn.commit()
                logger.info("[CIRCLE-MONK] Migrated reunions table: added muse_compress_allowed column")
            if "kid_scout_enabled" not in cols:
                # Tri-state (-1 inherit env / 0 off / 1 on — see _SCHEMA
                # comment). Default -1 so every EXISTING box keeps today's
                # exact behavior (follow the global KID_SCOUT_ENABLED env)
                # until someone explicitly pins it — same
                # preserve-current-behavior rule muse_compress_allowed's
                # migration followed with its DEFAULT 1.
                conn.execute(
                    "ALTER TABLE reunions ADD COLUMN kid_scout_enabled "
                    "INTEGER NOT NULL DEFAULT -1"
                )
                conn.commit()
                logger.info("[CIRCLE-MONK] Migrated reunions table: added kid_scout_enabled column")
            if "grade_pin" not in cols:
                # '' = no pin (today's behavior for every EXISTING box —
                # follows whatever grade is globally active) until someone
                # explicitly pins it. Same preserve-current-behavior rule as
                # kid_scout_enabled's migration (DEFAULT -1) and
                # muse_compress_allowed's (DEFAULT 1).
                conn.execute(
                    "ALTER TABLE reunions ADD COLUMN grade_pin "
                    "TEXT NOT NULL DEFAULT ''"
                )
                conn.commit()
                logger.info("[CIRCLE-MONK] Migrated reunions table: added grade_pin column")
            if "box_targets" not in cols:
                # DEFAULT '' (no targets), then POPULATED from the two
                # columns it replaces, so that no box loses the
                # permission it has today. Conversion rule: the new
                # column is a single permission, so the NARROWER
                # of the two old ones applies — whoever could propose but not deliver
                # (k1_access=1, k1_write=0: the seeded 'asset' box) is left
                # with no targets, which is what it de facto already got,
                # since its commands were discarded by the Prince.
                # Taking the wider one would have GIVEN that box a
                # delivery power it never had.
                conn.execute(
                    "ALTER TABLE reunions ADD COLUMN box_targets TEXT NOT NULL DEFAULT ''"
                )
                # 03/08 — the UPDATE is now CONDITIONAL on the existence of the two
                # columns. Since the retirement they are no longer in the CREATE TABLE, so
                # they exist only on old files. A file with NEITHER of the
                # two (exotic schema, or hand-made) made the
                # UPDATE raise and it ended in the except: the migration aborted and the
                # column stayed empty, silently, with an error log that
                # nobody connects to the boxes without targets. Without the columns there
                # is nothing to derive, and it is a correct no-op — not a
                # failure.
                if {"k1_access", "k1_write"} <= set(cols):
                    conn.execute(
                        "UPDATE reunions SET box_targets = 'k1' "
                        "WHERE k1_access = 1 AND k1_write = 1"
                    )
                conn.commit()
                migrated = conn.execute(
                    "SELECT COUNT(*) FROM reunions WHERE box_targets != ''"
                ).fetchone()[0]
                logger.info(
                    f"[CIRCLE-MONK] Migrated reunions table: added box_targets column "
                    f"({migrated} box con bersaglio 'k1' derivato da k1_access+k1_write)"
                )
        except Exception as e:
            logger.error(f"[CIRCLE-MONK] reunions column migration failed (non-fatal): {e}")

    def _seed_default_reunions(self) -> None:
        """Insert default reunions if they don't exist yet."""
        conn = self._conn
        now  = time.time()
        for rid, seed in _DEFAULT_REUNIONS.items():
            # Every missing field takes its own SAFE default, declared
            # here once: no targets, Muse on (like the column),
            # global memory. Adding a field to the seed does not touch the items
            # that do not name it.
            conn.execute(
                """
                INSERT OR IGNORE INTO reunions
                    (reunion_id, profile, label, memory_domains,
                     box_targets, budget_usd,
                     hermit_allowed, memory_db_path, muse_compress_allowed,
                     active, created_at)
                VALUES (?,?,?,?,?,?,?,?,?,1,?)
                """,
                (rid,
                 seed["profile"], seed["label"], json.dumps(seed["domains"]),
                 seed.get("targets", ""), seed["budget"],
                 int(seed.get("hermit", True)), seed.get("memory_db", ""),
                 int(seed.get("muse_compress", True)), now),
            )
        conn.commit()
        logger.debug("[CIRCLE-MONK] Default reunions seeded.")

    @staticmethod
    def box_may_target(reunion: Optional[dict], target: str) -> bool:
        """Can the box command `target`? ONE place only, read by the two gates
        (circle_dragon for the manifest shown, prince for the delivery),
        so they cannot diverge.

        Fail-closed on everything: reunion None (registry unavailable),
        column missing or empty, empty target -> False. The comparison is on
        COMMAND_SETS keys normalized by kingdom_manifest.parse_targets.

        It does NOT look at `active`, and today the question does not arise: no path
        of the project ever writes active=0 — there is no CLI command, no
        order, and _read_reunion does not filter. When deactivation
        exists it will have to be DECIDED what it means for a session already in flight:
        "stop the new ones but let the open ones finish" (then the check
        does NOT go here) or "cut right away" (then it goes here and also in the
        Prince's gate). Left uncovered on purpose rather than choosing now
        for a condition that cannot occur.
        """
        if not target or not reunion:
            return False
        from kingdom_manifest import parse_targets
        return target.strip().lower() in parse_targets(reunion.get("box_targets"))

    def close(self) -> None:
        if self._conn:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None
        self._db_executor.shutdown(wait=False)

    async def _run(self, fn, *args):
        """Route any DB op through the single dedicated thread."""
        loop = asyncio.get_running_loop()
        async with self._write_lock:
            return await loop.run_in_executor(self._db_executor, fn, *args)

    # ------------------------------------------------------------------
    # REUNION REGISTRY
    # ------------------------------------------------------------------
    async def register_reunion(
        self,
        reunion_id:     str,
        profile:        Optional[str]   = None,  # None = preserve on update; new row -> client_general
        label:          Optional[str]   = None,  # None = preserve; new row -> reunion_id
        memory_domains: list  = None,
        box_targets:    Optional[str]   = None,  # None = preserve; new row -> ''
                                                  # csv of COMMAND_SETS keys
        budget_usd:     Optional[float] = None,  # None = preserve; new row -> 5.0
        hermit_allowed: Optional[bool]  = None,  # None = preserve; new row -> True
        memory_db_path: Optional[str]   = None,  # None = preserve; new row -> "" (global DB)
        box_prompts:    Optional[dict] = None,  # None = leave existing prompts untouched
        box_files:      Optional[dict] = None,  # None = leave existing files untouched
        muse_compress_allowed: Optional[bool] = None,  # None = leave existing flag untouched
        kid_scout_enabled: Optional[int] = None,  # None = leave untouched; -1/0/1 = set (see docstring)
        grade_pin:      Optional[str] = None,  # None = leave untouched; ''/'premium'/'standard' = set
    ) -> None:
        """
        Add or update a reunion in the registry.
        Safe to call multiple times — uses INSERT OR REPLACE.
        profile must be one of: kingdom_council | client_general | asset_generation
        memory_domains: list of elder_wisdom Domain values to allow retrieval from.
        None here means "don't touch whatever this reunion's memory_domains
        already are" — it does NOT reset to ["cross_domain"]. Pass the full
        list you want (including "cross_domain" if you still want it) to
        actually change it. New reunions with no existing row default to
        ["cross_domain"] since there's nothing to preserve yet.

        box_prompts: {role: extra_system_text}, e.g. {"elder": "...", "elder_training": "..."}.
        Injected as an ADDITIONAL system message alongside that role's base
        prompt (never replacing prompt_elder.md etc — see circle.py's
        _role_extra_prompt), so a box without an entry for a role just gets
        that role's normal behavior. IMPORTANT: None here means "don't touch
        whatever box_prompts this reunion already has" — it does NOT clear
        them. To actually update prompts, use set_box_prompts() (touches only
        that column) or pass the full dict you want here explicitly. This
        avoids a routine register_reunion() call (e.g. just bumping budget_usd)
        silently wiping a box's custom prompts because the caller didn't
        think to repeat them.

        box_files: {role: [filename, ...]} — reference files this box gives to
        that role, e.g. {"elder": ["roi.md"], "oracle_training": ["logiche.md"]}.
        Read from data2/museboxes/<box>/files/ and injected as DATA in that
        role's user message (fenced by circle_hound), capped per role. A role
        with no entry receives nothing, exactly as today. Because most role
        keys already encode the circle type ('elder_open' only fires in
        the Elder Circle opening, 'oracle_training' only in the Training
        Circle close — 'kid' is the deliberate exception, one key for every
        formation it appears in, since its variation is per-cerchio not
        per-classe), this one column expresses per-role AND per-formation data
        without any new concept. IMPORTANT: None means "don't touch whatever
        this reunion already has" — same preserve-on-update rule as
        box_prompts. Use set_box_files() to edit only this column.

        muse_compress_allowed: whether the global Muse batch process may read
        and compress this box's session transcripts into shared memory
        patterns. Set False for boxes holding a client's own private data
        that shouldn't feed back into anyone else's memory — the transcript
        still gets written to disk under this box's own sessions/ folder (so
        it's still available for e.g. a dedicated Training/Elder Circle
        scoped to just this box in the future), the Muse batch scan just
        skips it. IMPORTANT: None here means "don't touch whatever this
        reunion's flag already is" — same reasoning as box_prompts=None.
        A routine register_reunion() call to bump budget_usd or change the
        label must never silently flip a client's private box back to
        compress-on just because the caller didn't think to repeat the flag.
        New reunions default to True (compress on, today's behavior) when
        this is left as None, since there's nothing existing to preserve yet.

        kid_scout_enabled: this box's persisted default for kid_circle's
        Scout (on-demand web/GitHub research). TRI-STATE, matching the
        None/False/True shape CircleRequest.scout_enabled already uses:
          -1 = inherit the global env default (KID_SCOUT_ENABLED, circle.py)
           0 = scout OFF by default for this box's kid_circles
           1 = scout ON  by default for this box's kid_circles
        An order carrying scout_enabled explicitly still wins over this at
        dispatch time — it's a per-box DEFAULT, not a permission gate like
        box_targets. None here means "don't touch whatever this reunion's
        value already is" — same preserve-on-update rule as
        muse_compress_allowed above; pass -1 explicitly to reset a pinned
        box back to inherit-from-env. New reunions default to -1 (inherit,
        today's behavior) when this is left as None.

        grade_pin: this box's pinned Smuggler grade, bypassing the
        whole-Circle premium/standard switch (apply_grade / K2_GRADE / a
        "set_grade" order) for every kid/elder/oracle turn run inside this
        box's sessions — see circle_smuggler.acomplete's grade_override.
          ''         = no pin, follow the globally active grade (today's
                       behavior for every box)
          'premium'  = pin this box's sessions to premium
          'standard' = pin this box's sessions to standard
        An unsatisfiable pin (no model registered for that grade in the
        relevant role group) fails open per-call rather than raising — see
        circle_smuggler.py. None here means "don't touch whatever this
        reunion's pin already is" — same preserve-on-update rule as
        kid_scout_enabled above; pass '' explicitly to clear a pin back to
        following the global grade. New reunions default to '' (no pin,
        today's behavior) when this is left as None.
        """
        if profile is not None and profile not in ALL_PROFILES:
            raise ValueError(
                f"Unknown profile '{profile}'. "
                f"Use one of: {sorted(ALL_PROFILES)}"
            )
        if kid_scout_enabled is not None and int(kid_scout_enabled) not in (-1, 0, 1):
            raise ValueError(
                f"kid_scout_enabled must be -1 (inherit env), 0 (off) or 1 (on), "
                f"got: {kid_scout_enabled!r}"
            )
        if grade_pin is not None and grade_pin not in ("", "premium", "standard"):
            raise ValueError(
                f"grade_pin must be '' (no pin), 'premium' or 'standard', "
                f"got: {grade_pin!r}"
            )
        if memory_domains is not None:
            # Normalized BEFORE validating, at the write boundary: this way
            # a clean list goes into the DB and readers compare strings
            # already lowercase. (Audit finding 2: the CLI lowercased and
            # here it did not, so an order from elsewhere could deposit 'Business'.)
            memory_domains = _normalize_domains(memory_domains)
            # EMPTY LIST: refused. Not a textbook case — '--domains ""'
            # produces it, and [] downstream does NOT isolate the box on the common floor:
            # _infer_domain would read it as "no restriction", i.e. the
            # opposite of what whoever wrote it believes. Whoever really wants
            # the minimum writes ["cross_domain"]; whoever wants to touch
            # nothing passes None. (Audit finding 1.)
            if not memory_domains:
                raise ValueError(
                    "memory_domains vuoto: passa None per non toccare i domini "
                    "di questa box, o ['cross_domain'] per limitarla al solo "
                    "pavimento comune."
                )
            # The CLI already validates --domains, but an order can also arrive
            # from elsewhere (the same reason box_targets is normalized
            # both in the CLI and here). Nobody validated this list: a nonexistent
            # domain entered the registry and stayed mute forever —
            # _infer_domain would never find it among the candidates, so the
            # box would slip to cross_domain on every session with no error.
            # Lazy import: circle_monk does not depend on elder_memory elsewhere.
            try:
                from elder_memory import Domain as _Dom
                _vivi = {d.value for d in _Dom}
            except Exception:
                _vivi = None      # enum not loadable: this is not the place
                                  # to fail, the registry must stay usable
            if _vivi is not None:
                _ignoti = [d for d in memory_domains if d not in _vivi]
                if _ignoti:
                    raise ValueError(
                        f"Unknown memory domain(s): {', '.join(_ignoti)}. "
                        f"Use one of: {', '.join(sorted(_vivi))}"
                    )
        # memory_domains=None now means "don't touch whatever this reunion
        # already has" — same preserve-on-update rule as box_prompts /
        # muse_compress_allowed (see _write_register_reunion). Previously
        # this always collapsed to ["cross_domain"] on every call, so any
        # routine update (e.g. just bumping budget_usd) silently wiped a
        # box's domain scoping back to the bare default.
        await self._run(
            self._write_register_reunion,
            reunion_id, profile, label, memory_domains,
            budget_usd, hermit_allowed, memory_db_path,
            box_prompts, muse_compress_allowed, kid_scout_enabled, grade_pin,
            box_files, box_targets,
        )
        box_note = (
            "" if memory_db_path is None
            else (f" box={memory_db_path}" if memory_db_path else " box=(global)")
        )
        compress_note = (
            "" if muse_compress_allowed is None
            else f" compress={'on' if muse_compress_allowed else 'off'}"
        )
        scout_note = (
            "" if kid_scout_enabled is None
            else " kid_scout=" + {-1: "inherit", 0: "off", 1: "on"}[int(kid_scout_enabled)]
        )
        targets_note = (
            "" if box_targets is None
            else " targets=" + (_normalize_targets(box_targets) or "(nessuno)")
        )
        grade_note = (
            "" if grade_pin is None
            else " grade=" + (grade_pin if grade_pin else "follow-global")
        )
        # Fields that are None mean "preserved": the log must not invent
        # values (and budget_usd=None with the old f"{...:.2f}" raised).
        _p  = profile if profile is not None else "(invariato)"
        _b  = "(invariato)" if budget_usd is None else f"${float(budget_usd):.2f}"
        logger.info(
            f"[CIRCLE-MONK] Reunion registered: [{reunion_id}] "
            f"profile={_p} "
            f"budget={_b}{box_note}{compress_note}{scout_note}{grade_note}{targets_note}"
        )

    def _write_register_reunion(
        self, reunion_id, profile, label, memory_domains,
        budget_usd, hermit_allowed, memory_db_path="",
        box_prompts=None, muse_compress_allowed=None, kid_scout_enabled=None,
        grade_pin=None, box_files=None, box_targets=None,
    ):
        conn = self._ensure_db()
        # ── PRESERVE-ON-UPDATE on the CORE too ──────────────────────────
        # The same rule already applied six times below (domains, prompts,
        # files, compress, scout, grade): None = "do not touch". Before, these
        # seven fields were ALWAYS overwritten by the upsert — reproduced:
        # 'box create kingdom --grade premium' silently downgraded the
        # council to client_general, zeroed the two retired booleans and reset
        # the budget to 5$. A single read of the core, then each field:
        # explicit -> wins; None on an existing row -> preserved; None on a
        # NEW row -> the usual default (client_general, label=id,
        # 5$, hermit 1, global DB).
        core = conn.execute(
            "SELECT profile, label, budget_usd, "
            "hermit_allowed, memory_db_path FROM reunions WHERE reunion_id = ?",
            (reunion_id,),
        ).fetchone()

        def _keep(value, col, default):
            if value is not None:
                return value
            return core[col] if core is not None else default

        profile_v = _keep(profile,        "profile",        PROFILE_CLIENT_GENERAL)
        label_v   = _keep(label,          "label",          reunion_id)
        budget_v  = float(_keep(budget_usd,        "budget_usd",     5.0))
        hermit_v  = int(bool(_keep(hermit_allowed, "hermit_allowed", True)))
        db_v      = _keep(memory_db_path, "memory_db_path", "")

        if memory_domains is None:
            # Preserve existing memory_domains on update — same reasoning as
            # box_prompts/muse_compress_allowed just below: a routine call
            # must never silently reset a box's domain scoping.
            existing0 = conn.execute(
                "SELECT memory_domains FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            domains = existing0["memory_domains"] if existing0 else json.dumps(["cross_domain"])
        else:
            domains = json.dumps(memory_domains)
        if box_prompts is None:
            # Preserve existing box_prompts on update; new rows get the
            # column's own DEFAULT '{}' since there's nothing to preserve yet.
            existing = conn.execute(
                "SELECT box_prompts FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            prompts_json = existing["box_prompts"] if existing else "{}"
        else:
            prompts_json = json.dumps(box_prompts)
        if box_files is None:
            # Same preserve-on-update rule as box_prompts: a routine call
            # (budget bump, label change) must never silently
            # erase a box's reference files.
            existingF = conn.execute(
                "SELECT box_files FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            files_json = existingF["box_files"] if existingF else "{}"
        else:
            files_json = json.dumps(box_files)
        if muse_compress_allowed is None:
            # Same preserve-on-update rule as box_prompts: a routine update
            # must never silently reset this privacy-sensitive flag.
            existing2 = conn.execute(
                "SELECT muse_compress_allowed FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            compress_val = existing2["muse_compress_allowed"] if existing2 else 1
        else:
            compress_val = int(muse_compress_allowed)
        if kid_scout_enabled is None:
            # Same preserve-on-update rule again: a routine update (label,
            # budget...) must never silently reset a box's pinned scout
            # policy back to inherit. New rows default to -1 (inherit env —
            # exactly today's behavior) since there's nothing to preserve.
            existing3 = conn.execute(
                "SELECT kid_scout_enabled FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            scout_val = existing3["kid_scout_enabled"] if existing3 else -1
        else:
            scout_val = int(kid_scout_enabled)
        if grade_pin is None:
            # Same preserve-on-update rule again: a routine update must never
            # silently clear a box's pinned grade. New rows default to ''
            # (no pin — exactly today's behavior) since there's nothing to
            # preserve yet.
            existing4 = conn.execute(
                "SELECT grade_pin FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            grade_val = existing4["grade_pin"] if existing4 else ""
        else:
            grade_val = grade_pin
        if box_targets is None:
            # Same preserve-on-update rule as all the others: a budget bump
            # must never silently remove a box's targets.
            # NEW row -> '' (no targets), which is the right direction
            # for a permission: a new box commands nothing
            # until you tell it to. (Unlike
            # muse_compress_allowed, which with DEFAULT 1 makes every box start
            # with the Muse already on.)
            existing5 = conn.execute(
                "SELECT box_targets FROM reunions WHERE reunion_id = ?", (reunion_id,)
            ).fetchone()
            targets_val = existing5["box_targets"] if existing5 else ""
        else:
            targets_val = _normalize_targets(box_targets)
        conn.execute(
            """
            INSERT INTO reunions
                (reunion_id, profile, label, memory_domains,
                 box_targets, budget_usd,
                 hermit_allowed, memory_db_path, box_prompts, box_files,
                 muse_compress_allowed, kid_scout_enabled, grade_pin, active, created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?)
            ON CONFLICT(reunion_id) DO UPDATE SET
                profile               = excluded.profile,
                label                 = excluded.label,
                memory_domains        = excluded.memory_domains,
                box_targets           = excluded.box_targets,
                budget_usd            = excluded.budget_usd,
                hermit_allowed        = excluded.hermit_allowed,
                memory_db_path        = excluded.memory_db_path,
                box_prompts           = excluded.box_prompts,
                box_files             = excluded.box_files,
                muse_compress_allowed = excluded.muse_compress_allowed,
                kid_scout_enabled     = excluded.kid_scout_enabled,
                grade_pin             = excluded.grade_pin
            """,
            (reunion_id, profile_v, label_v, domains,
             targets_val, budget_v, hermit_v, db_v, prompts_json,
             files_json, compress_val, scout_val, grade_val, time.time()),
        )
        conn.commit()

    async def get_reunion(self, reunion_id: str) -> Optional[Dict[str, Any]]:
        """
        Fetch a reunion config as a dict. Returns None if not found.
        memory_domains is deserialized from JSON.
        Callers use this for authorization checks before starting a session.
        """
        try:
            result = await self._run(self._read_reunion, reunion_id)
            if result is None:
                # Unknown reunion — fall back to 'default' silently
                result = await self._run(self._read_reunion, "default")
            return result
        except Exception as e:
            logger.debug(f"[CIRCLE-MONK] get_reunion failed: {e}")
            return None

    def _read_reunion(self, reunion_id: str) -> Optional[Dict[str, Any]]:
        conn = self._ensure_db()
        row  = conn.execute(
            "SELECT * FROM reunions WHERE reunion_id = ?", (reunion_id,)
        ).fetchone()
        if row is None:
            return None
        d = dict(row)
        try:
            d["memory_domains"] = json.loads(d["memory_domains"])
        except Exception:
            d["memory_domains"] = ["cross_domain"]
        try:
            bf = json.loads(d.get("box_files") or "{}")
            # Expected shape {role: [name, ...]}: a single string is normalized
            # to a list, and any other shape is discarded instead of propagated.
            # Filter by ROLE and by ELEMENT: before, it kept the whole list
            # as soon as the role had a valid shape, so a non-string
            # element got through and made circle.py raise. Defense in
            # depth behind the validation at write time, for the data
            # already written from before.
            _norm = CircleMonk._normalize_names
            d["box_files"] = {
                k: _norm(v) for k, v in bf.items() if _norm(v)
            } if isinstance(bf, dict) else {}
        except Exception:
            d["box_files"] = {}
        try:
            bp = json.loads(d.get("box_prompts") or "{}")
            _np = CircleMonk._normalize_prompt
            d["box_prompts"] = {
                k: _np(v) for k, v in bp.items() if _np(v)
            } if isinstance(bp, dict) else {}
        except Exception:
            d["box_prompts"] = {}
        return d

    @staticmethod
    def _normalize_prompt(value):
        """Normalizes the prompt text of a role. Returns None if the shape
        is unrecoverable (the caller refuses and logs).

        Same reasons as _normalize_names, at the WRITE BOUNDARY: what
        ends up here is concatenated to the role's system prompt, so
        a non-string value reaches an f-string in circle.py. An empty
        string is REFUSED and not treated as a removal: use
        op='clear' to remove a prompt — a wrong input must never
        have the effect of a deletion.
        """
        if isinstance(value, str):
            v = value.strip()
            return v if v else None
        return None

    async def set_box_prompts_role(self, reunion_id: str, role: str,
                                   text=None, op: str = "set") -> bool:
        """Updates the prompt of ONE role ONLY, leaving the others intact.

        Exact twin of set_box_files_role, and for the same reason: a
        caller that reads the whole dictionary, modifies it and rewrites it has
        a LOST UPDATE window. On box_prompts it was even worse than on
        box_files, because the order always carried the COMPLETE dictionary
        and so two commands close together collided even across DIFFERENT ROLES:
        configuring a box's three prompts with three commands in a row left
        only one. Here reading and writing are inside the SAME executor
        job (max_workers=1 under _write_lock).

        op: 'set' (sets the text) or 'clear' (removes the role). There is
        no 'add': a role's prompt is ONE text, and an 'add' that
        concatenates would be a new feature, not the closing of this
        bug. An order without op is treated as 'set', so those already in
        the queue do not change behavior.
        """
        if op not in ("set", "clear"):
            logger.error(f"[CIRCLE-MONK] set_box_prompts_role: op sconosciuta '{op}' — rifiutata")
            return False
        clean = None
        if op == "set":
            clean = self._normalize_prompt(text)
            if clean is None:
                logger.error(f"[CIRCLE-MONK] set_box_prompts_role: testo non valido per "
                             f"'{reunion_id}'/'{role}' ({type(text).__name__}) — rifiutato "
                             f"(usa op='clear' per rimuovere)")
                return False
        try:
            return await self._run(self._merge_box_prompts_role, reunion_id, role, clean, op)
        except Exception as e:
            logger.error(f"[CIRCLE-MONK] set_box_prompts_role failed for '{reunion_id}': {e}")
            return False

    def _merge_box_prompts_role(self, reunion_id: str, role: str, text, op: str) -> bool:
        conn = self._ensure_db()
        row = conn.execute(
            "SELECT box_prompts FROM reunions WHERE reunion_id = ?", (reunion_id,)
        ).fetchone()
        if row is None:
            return False                      # nonexistent box: never create by mistake
        try:
            cur = json.loads(row["box_prompts"] or "{}")
            if not isinstance(cur, dict):
                cur = {}
        except Exception:
            cur = {}
        if op == "clear":
            cur.pop(role, None)
        else:
            cur[role] = text
        conn.execute("UPDATE reunions SET box_prompts = ? WHERE reunion_id = ?",
                     (json.dumps(cur), reunion_id))
        conn.commit()
        return True

    async def set_box_prompts(self, reunion_id: str, box_prompts: dict) -> bool:
        """
        Update ONLY this reunion's box_prompts, leaving every other column
        untouched — the safe way to edit prompts without accidentally
        re-specifying (and risking drift on) profile/budget/memory settings.
        box_prompts: {role: extra_system_text}. Pass {} to clear all custom
        prompts for this reunion (falls back to each role's base prompt).
        Returns False (never raises) if the reunion doesn't exist or the
        write fails — same fail-open posture as the rest of this class.
        """
        clean = {}
        for role, text in (box_prompts or {}).items():
            t = self._normalize_prompt(text)
            if t is None:
                logger.error(f"[CIRCLE-MONK] set_box_prompts: testo non valido per "
                             f"'{reunion_id}'/'{role}' — scrittura rifiutata per intero")
                return False
            clean[role] = t
        try:
            return await self._run(self._write_box_prompts, reunion_id, json.dumps(clean))
        except Exception as e:
            logger.error(f"[CIRCLE-MONK] set_box_prompts failed for '{reunion_id}': {e}")
            return False

    async def set_box_files(self, reunion_id: str, box_files: dict) -> bool:
        """Updates box_files ONLY, leaving every other column intact —
        exact twin of set_box_prompts, same reasons. Pass {} to
        remove all of the box's reference files. Returns False (never
        raises) if the reunion does not exist or the write fails."""
        clean = {}
        for role, names in (box_files or {}).items():
            n = self._normalize_names(names)
            if n is None:
                logger.error(f"[CIRCLE-MONK] set_box_files: forma non valida per "
                             f"'{reunion_id}'/'{role}' — rifiutata")
                return False
            if n:
                clean[role] = n
        try:
            return await self._run(self._write_box_files, reunion_id, json.dumps(clean))
        except Exception as e:
            logger.error(f"[CIRCLE-MONK] set_box_files failed for '{reunion_id}': {e}")
            return False

    @staticmethod
    def _normalize_names(value):
        """Normalizes a role's list of files. Returns None if the shape
        is unrecoverable (the caller refuses and logs).

        Lives at the WRITE BOUNDARY because the damage is IRREVERSIBLE: a
        string passed where a list is expected is crumbled by list()
        into single characters ('roi.md' -> ['r','o','i','.','m','d']) and no
        normalization at read time can put it back together — at most it can
        discard six '[not readable]' rows injected on every turn. And a
        non-string element (a dict) reaches dict.fromkeys() in
        circle.py and raises TypeError, making that role fail on every
        session until the DB is cleaned by hand. Adversarial review
        finding, accepted.
        """
        if isinstance(value, str):
            return [value] if value.strip() else []
        if isinstance(value, (list, tuple)):
            out = [v.strip() for v in value if isinstance(v, str) and v.strip()]
            # A NON-empty list of which nothing survives is not "empty":
            # it is malformed. Treating it as empty would silently delete the
            # configuration of that role — a wrong input must never
            # have the effect of a removal.
            if value and not out:
                return None
            return out
        return None

    async def set_box_files_role(self, reunion_id: str, role: str,
                                 names, op: str = "set") -> bool:
        """Updates the files of ONE role ONLY, leaving the others intact.

        Why it exists, besides set_box_files(): a caller that reads the
        whole dictionary, modifies it and rewrites it has a LOST
        UPDATE window — two commands close together on different roles and the second,
        computed on stale state, erases the first. It is the normal flow
        of configuring a box (three 'box files add' are launched in a
        row), not an edge case. Here reading and writing are
        INSIDE THE SAME executor job, which has max_workers=1 under
        _write_lock: no other Monk operation can slip in
        between. An empty names removes the role. Adversarial review
        finding, accepted.
        """
        clean = self._normalize_names(names)
        if clean is None:
            logger.error(f"[CIRCLE-MONK] set_box_files_role: forma non valida per "
                         f"'{reunion_id}'/'{role}': {type(names).__name__} — rifiutata")
            return False
        if op not in ("add", "remove", "set"):
            logger.error(f"[CIRCLE-MONK] set_box_files_role: op sconosciuta '{op}' — rifiutata")
            return False
        try:
            return await self._run(self._merge_box_files_role, reunion_id, role, clean, op)
        except Exception as e:
            logger.error(f"[CIRCLE-MONK] set_box_files_role failed for '{reunion_id}': {e}")
            return False

    def _merge_box_files_role(self, reunion_id: str, role: str, names: list,
                              op: str = "set") -> bool:
        conn = self._ensure_db()
        row = conn.execute(
            "SELECT box_files FROM reunions WHERE reunion_id = ?", (reunion_id,)
        ).fetchone()
        if row is None:
            return False                      # nonexistent box: never create by mistake
        try:
            cur = json.loads(row["box_files"] or "{}")
            if not isinstance(cur, dict):
                cur = {}
        except Exception:
            cur = {}
        # The merge works on the OPERATION, not on the result. If the order
        # carried the already computed list, two 'add' in a row on the SAME
        # role before the Dragon's round would lose the first: the second
        # would be computed on a read that does not see the order still in
        # the queue. With add/remove as deltas applied in here — single job,
        # one-thread executor — the problem does not arise for any pair of
        # orders. Adversarial review finding, accepted.
        have = self._normalize_names(cur.get(role)) or []
        if op == "add":
            new = have + [n for n in names if n not in have]
        elif op == "remove":
            new = [n for n in have if n not in names]
        else:
            new = list(names)
        if new:
            cur[role] = new
        else:
            cur.pop(role, None)
        conn.execute("UPDATE reunions SET box_files = ? WHERE reunion_id = ?",
                     (json.dumps(cur), reunion_id))
        conn.commit()
        return True

    def _write_box_files(self, reunion_id: str, files_json: str) -> bool:
        conn = self._ensure_db()
        cur = conn.execute(
            "UPDATE reunions SET box_files = ? WHERE reunion_id = ?",
            (files_json, reunion_id),
        )
        conn.commit()
        return cur.rowcount > 0

    def _write_box_prompts(self, reunion_id: str, prompts_json: str) -> bool:
        conn = self._ensure_db()
        cur = conn.execute(
            "UPDATE reunions SET box_prompts = ? WHERE reunion_id = ?",
            (prompts_json, reunion_id),
        )
        conn.commit()
        return cur.rowcount > 0

    async def get_memory_db_path(self, reunion_id: str) -> str:
        """
        Return the memory box DB path for this reunion.
        Empty string means use the global ELDER_WISDOM_DB.
        Used by circle_dragon to load the right WisdomMemory per session.

        get_reunion() silently falls back to 'default' for an unregistered
        reunion_id (documented there — used for authorization checks that
        genuinely want a safe default). For MEMORY specifically that fallback
        is the wrong direction: 'default' has memory_db_path="" (the shared
        global pool, by design, since 'default' IS the shared pool). Blindly
        returning that for e.g. "client_acme" before anyone has run
        `box create client_acme` would silently pour that box's sessions into
        the shared pool with every other unrelated default/ad-hoc session —
        the exact cross-box memory contamination the dedicated-DB design
        exists to prevent (see k2_faq.md §3). Same guard already used for
        box_files in circle_dragon.py's _run_session (reunion_id == asked-for
        context) — mismatch here means "isolate anyway", not "share".
        """
        try:
            reunion = await self.get_reunion(reunion_id)
            if not reunion:
                return ""
            if reunion.get("reunion_id") != reunion_id:
                # Silent 'default' fallback — an unregistered box asked to
                # behave like the shared pool. Give it its own isolated file
                # instead: worst case an orphan .db from a typo, never a
                # session silently mixed into someone else's memory.
                #
                # reunion_id arrives, in the end, from an order's JSON — never
                # a trusted path component. Sanitized here exactly like its
                # two twins (circle.py's _safe_box_name, CircleDragon's
                # _safe_box_dirname): unsanitized, a circle_context of
                # "../../tmp/pwn" would resolve outside elder/ once
                # _get_memory_box does expanduser()+makedirs() on it. Found by
                # the second external audit — real, not theoretical.
                return f"elder/{_safe_reunion_dirname(reunion_id)}.db"
            return reunion.get("memory_db_path", "")
        except Exception:
            return ""

    async def list_reunions(self, active_only: bool = True) -> List[Dict[str, Any]]:
        """List all registered reunions, ordered by last activity."""
        try:
            return await self._run(self._read_all_reunions, int(active_only))
        except Exception:
            return []

    def _read_all_reunions(self, active_only: int) -> List[Dict[str, Any]]:
        conn  = self._ensure_db()
        where = "WHERE active = 1" if active_only else ""
        rows  = conn.execute(
            f"SELECT * FROM reunions {where} ORDER BY last_session_at DESC"
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            try:
                d["memory_domains"] = json.loads(d["memory_domains"])
            except Exception:
                d["memory_domains"] = ["cross_domain"]
            # The same normalizations as _read_reunion: without them, a caller
            # of list_reunions() received box_files as a raw JSON STRING
            # while get_reunion() gave it a dictionary. Today neither of the two
            # consumers (Muse compress-flags, 'box list') reads box_files, but
            # the next one that did would get a string and fail
            # silently. Closed before it becomes a bug.
            try:
                bp = json.loads(d.get("box_prompts") or "{}")
                _np = CircleMonk._normalize_prompt
                d["box_prompts"] = {k: _np(v) for k, v in bp.items() if _np(v)} \
                    if isinstance(bp, dict) else {}
            except Exception:
                d["box_prompts"] = {}
            try:
                bf = json.loads(d.get("box_files") or "{}")
                _nn = CircleMonk._normalize_names
                d["box_files"] = {k: _nn(v) for k, v in bf.items() if _nn(v)} \
                    if isinstance(bf, dict) else {}
            except Exception:
                d["box_files"] = {}
            result.append(d)
        return result

    async def check_reunion_budget(
        self, reunion_id: str, current_spend_usd: float
    ) -> bool:
        """
        True if current_spend_usd is within the reunion's budget limit.
        Fail-open: returns True on any error so sessions are never blocked
        by a budget-check failure.
        """
        try:
            reunion = await self.get_reunion(reunion_id)
            if reunion is None:
                return True
            budget  = reunion.get("budget_usd", 5.0)
            spent   = reunion.get("total_cost_usd", 0.0)
            allowed = (spent + current_spend_usd) <= budget
            if not allowed:
                logger.warning(
                    f"[CIRCLE-MONK] Budget exceeded for [{reunion_id}]: "
                    f"spent=${spent:.4f} + req=${current_spend_usd:.4f} "
                    f"> budget=${budget:.2f}"
                )
            return allowed
        except Exception:
            return True

    # ------------------------------------------------------------------
    # SESSION LIFECYCLE
    # ------------------------------------------------------------------
    def open_session(
        self,
        session_id: str,
        reunion_id: str  = "default",
        mode:       str  = "",
        subject:    str  = "",
        profile:    str  = "",
    ) -> None:
        """
        Register a new session.  SYNC — call before the asyncio Formation
        starts so the row exists for any concurrent stat queries.

        profile is auto-filled from the reunion if not supplied.
        Falls back to 'default' reunion if reunion_id is unknown.
        """
        try:
            conn = self._ensure_db()
            # Resolve profile from reunion registry if not given
            if not profile:
                row = conn.execute(
                    "SELECT profile FROM reunions WHERE reunion_id = ?",
                    (reunion_id,),
                ).fetchone()
                if row:
                    profile = row["profile"]
                else:
                    # Unknown reunion — use default
                    reunion_id = "default"
                    profile    = PROFILE_CLIENT_GENERAL
                    logger.warning(
                        f"[CIRCLE-MONK] Unknown reunion '{reunion_id}', "
                        f"falling back to 'default'"
                    )

            conn.execute(
                """
                INSERT OR IGNORE INTO circle_sessions
                    (session_id, reunion_id, profile, mode, subject,
                     status, started_at)
                VALUES (?,?,?,?,?,?,?)
                """,
                (session_id, reunion_id, profile,
                 mode, subject[:500], STATUS_STARTED, time.time()),
            )
            conn.commit()
            logger.debug(
                f"[CIRCLE-MONK] Session opened: {session_id[:8]}… "
                f"reunion={reunion_id} mode={mode}"
            )
        except Exception as e:
            logger.debug(f"[CIRCLE-MONK] open_session failed: {e}")

    async def close_session(
        self,
        session_id:  str,
        cost_usd:    float = 0.0,
        turns_done:  int   = 0,
    ) -> None:
        """
        Mark session as completed, update stats.
        Call after Formation's last turn returns successfully.
        """
        try:
            await self._run(
                self._write_close_session,
                session_id, cost_usd, turns_done,
            )
        except Exception as e:
            logger.debug(f"[CIRCLE-MONK] close_session failed: {e}")

    def _write_close_session(
        self, session_id: str, cost_usd: float, turns_done: int
    ) -> None:
        conn = self._ensure_db()
        now  = time.time()

        row = conn.execute(
            "SELECT reunion_id, started_at FROM circle_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            logger.warning(f"[CIRCLE-MONK] close_session: unknown session {session_id[:8]}")
            return

        duration = now - (row["started_at"] or now)

        conn.execute(
            """
            UPDATE circle_sessions
            SET status       = ?,
                cost_usd     = ?,
                turns_done   = ?,
                completed_at = ?,
                duration_sec = ?
            WHERE session_id = ?
            """,
            (STATUS_COMPLETED, cost_usd, turns_done, now, duration, session_id),
        )
        conn.execute(
            """
            UPDATE reunions SET
                total_sessions  = total_sessions + 1,
                success_count   = success_count + 1,
                total_cost_usd  = total_cost_usd + ?,
                last_session_at = ?
            WHERE reunion_id = ?
            """,
            (cost_usd, now, row["reunion_id"]),
        )
        conn.commit()
        logger.info(
            f"[CIRCLE-MONK] Session completed: {session_id[:8]}… "
            f"cost=${cost_usd:.5f} turns={turns_done} "
            f"duration={duration:.1f}s"
        )

    async def fail_session(
        self,
        session_id:   str,
        error_figure: str = "",
        error_msg:    str = "",
    ) -> None:
        """
        Mark session as failed. error_figure names which figure caused the
        failure (kid / elder / oracle / muse / other).
        """
        try:
            await self._run(
                self._write_fail_session,
                session_id, error_figure, error_msg[:500],
            )
        except Exception as e:
            logger.debug(f"[CIRCLE-MONK] fail_session failed: {e}")

    def _write_fail_session(
        self, session_id: str, error_figure: str, error_msg: str
    ) -> None:
        conn = self._ensure_db()
        now  = time.time()

        row = conn.execute(
            "SELECT reunion_id, started_at FROM circle_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        if row is None:
            return

        duration = now - (row["started_at"] or now)
        conn.execute(
            """
            UPDATE circle_sessions
            SET status       = ?,
                error_figure = ?,
                error_msg    = ?,
                completed_at = ?,
                duration_sec = ?
            WHERE session_id = ?
            """,
            (STATUS_FAILED, error_figure, error_msg, now, duration, session_id),
        )
        conn.execute(
            """
            UPDATE reunions SET
                total_sessions = total_sessions + 1,
                failure_count  = failure_count + 1,
                last_session_at = ?
            WHERE reunion_id = ?
            """,
            (now, row["reunion_id"]),
        )
        conn.commit()
        logger.warning(
            f"[CIRCLE-MONK] Session failed: {session_id[:8]}… "
            f"figure={error_figure or 'unknown'} "
            f"msg={error_msg[:80]}"
        )

    async def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Fetch one session row as a dict."""
        try:
            return await self._run(self._read_session, session_id)
        except Exception:
            return None

    def _read_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        conn = self._ensure_db()
        row  = conn.execute(
            "SELECT * FROM circle_sessions WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------
    # REPORTS — for Oracle's Kingdom Council and CLI
    # ------------------------------------------------------------------
    async def session_stats(self, days: float = 1.0) -> str:
        """
        Text report for the Oracle's Kingdom Council.
        Covers all reunions, by mode, by failure figure.
        """
        try:
            return await self._run(self._build_session_stats, days)
        except Exception as e:
            logger.debug(f"[CIRCLE-MONK] session_stats failed: {e}")
            return "CircleMonk: stats unavailable."

    def _build_session_stats(self, days: float) -> str:
        conn     = self._ensure_db()
        since    = time.time() - (days * 86_400)
        week_ago = time.time() - 604_800

        # Totals
        totals = conn.execute(
            """
            SELECT COUNT(*)                     AS total,
                   SUM(status='completed')      AS ok,
                   SUM(status='failed')         AS failed,
                   SUM(cost_usd)                AS cost
            FROM circle_sessions WHERE started_at >= ?
            """, (since,),
        ).fetchone()
        total  = totals["total"]  or 0
        ok     = totals["ok"]     or 0
        failed = totals["failed"] or 0
        cost   = totals["cost"]   or 0.0

        week_cost = conn.execute(
            "SELECT SUM(cost_usd) AS c FROM circle_sessions WHERE started_at >= ?",
            (week_ago,),
        ).fetchone()["c"] or 0.0

        # By mode
        modes = conn.execute(
            """
            SELECT mode,
                   COUNT(*)                AS n,
                   SUM(status='completed') AS ok,
                   SUM(cost_usd)           AS cost,
                   AVG(duration_sec)       AS avg_sec
            FROM circle_sessions WHERE started_at >= ?
            GROUP BY mode ORDER BY n DESC
            """, (since,),
        ).fetchall()
        mode_lines = "\n".join(
            f"    {r['mode'] or '(unset)':<20} {r['n']:>3} sessions  "
            f"${r['cost'] or 0.0:.5f}  "
            f"avg {(r['avg_sec'] or 0.0):.0f}s"
            for r in modes
        ) or "    (no sessions)"

        # By reunion
        by_reunion = conn.execute(
            """
            SELECT reunion_id,
                   COUNT(*)                AS n,
                   SUM(status='failed')    AS fails,
                   SUM(cost_usd)           AS cost
            FROM circle_sessions WHERE started_at >= ?
            GROUP BY reunion_id ORDER BY n DESC
            """, (since,),
        ).fetchall()
        reunion_lines = "\n".join(
            f"    [{r['reunion_id']}]  {r['n']} sessions  "
            f"${r['cost'] or 0.0:.5f}  "
            f"{r['fails'] or 0} failed"
            for r in by_reunion
        ) or "    (none)"

        # Failure causes
        failures = conn.execute(
            """
            SELECT error_figure, COUNT(*) AS n
            FROM circle_sessions
            WHERE status = 'failed' AND started_at >= ?
            GROUP BY error_figure ORDER BY n DESC
            """, (since,),
        ).fetchall()
        failure_lines = "\n".join(
            f"    {r['error_figure'] or 'unknown'}: {r['n']} failures"
            for r in failures
        ) or "    (none)"

        period = f"{int(days)}d" if days >= 1 else f"{int(days*24)}h"
        return (
            f"CIRCLE MONK — SESSION REPORT ({period})\n"
            f"Sessions: {total} total  {ok} completed  {failed} failed\n"
            f"Cost ({period}): ${cost:.5f}  /  Cost (7d): ${week_cost:.5f}\n"
            f"BY MODE:\n{mode_lines}\n"
            f"BY REUNION:\n{reunion_lines}\n"
            f"FAILURE CAUSES:\n{failure_lines}"
        )

    async def reunion_report(self, reunion_id: Optional[str] = None) -> str:
        """
        Detailed stats for one reunion (or all if reunion_id is None).
        Used by circle_king.py CLI.
        """
        try:
            return await self._run(self._build_reunion_report, reunion_id)
        except Exception as e:
            logger.debug(f"[CIRCLE-MONK] reunion_report failed: {e}")
            return "CircleMonk: reunion report unavailable."

    def _build_reunion_report(self, reunion_id: Optional[str]) -> str:
        conn  = self._ensure_db()
        where = "WHERE reunion_id = ?" if reunion_id else ""
        args  = (reunion_id,) if reunion_id else ()
        rows  = conn.execute(
            f"SELECT * FROM reunions {where} ORDER BY last_session_at DESC",
            args,
        ).fetchall()

        if not rows:
            return f"No reunion found: {reunion_id}"

        lines = []
        for r in rows:
            # sqlite3.Row has NO .get() — the old `r.get("memory_db_path")`
            # below raised AttributeError on the very first row, which the
            # outer try/except in reunion_report() swallowed into
            # "reunion report unavailable" — meaning `circle_king.py box
            # info` had NEVER printed a real report. dict(r) restores .get()
            # while every existing r[...] access stays identical.
            r = dict(r)
            try:
                domains = json.loads(r["memory_domains"])
            except Exception:
                domains = ["cross_domain"]
            # REAL targets, from box_targets. Before, this row was computed from
            # k1_access/k1_write, and after their retirement it LIED in both
            # directions: a box created with --targets k1 (a real permission,
            # confirmed by the two gates) was printed "none", and a box
            # with leftover old flags but turned off with --no-targets kept
            # saying "read+write". An operational bug, not a cosmetic one: box info is
            # exactly the tool that answers "what can this box do",
            # which is the question box_targets exists for.
            _tg = (r.get("box_targets") or "").strip()
            targets = _tg if _tg else "(nessuno — questa box non dispaccia)"
            box   = r.get("memory_db_path") or "global (ELDER_WISDOM_DB)"
            # Muse and memory: two governance columns that this report
            # COMPUTED and did not print (`box` was a dead variable, detected
            # by pyflakes). Same class as the targets bug above, in the
            # same function: `box info` is the tool that answers
            # "how is this box configured", and a box created with
            # --no-compress read identical to one with the Muse on —
            # i.e. the only way to check that flag was to open the DB by
            # hand. The sentence direction was chosen to be readable at a glance:
            # it names the CONSEQUENCE (the transcripts are compressed or
            # not), not the value of the column.
            muse  = ("on — i transcript di questa box alimentano la memoria"
                     if r.get("muse_compress_allowed", 1)
                     else "OFF — box privata, la Musa non la mina mai")
            scout = {1: "on (pinned)", 0: "off (pinned)"}.get(
                r.get("kid_scout_enabled", -1), "inherit (env KID_SCOUT_ENABLED)")
            grade = r.get("grade_pin") or ""
            try:
                _bp = json.loads(r.get("box_prompts") or "{}")
                _bp = ", ".join(sorted(_bp)) if isinstance(_bp, dict) and _bp else "(nessuno)"
            except Exception:
                _bp = "(illeggibile)"
            try:
                _bf = json.loads(r.get("box_files") or "{}")
                _bf = ("; ".join(f"{k}: {', '.join(v) if isinstance(v, list) else v}"
                                 for k, v in sorted(_bf.items()))
                       if isinstance(_bf, dict) and _bf else "(nessuno)")
            except Exception:
                _bf = "(illeggibile)"
            grade = f"{grade} (pinned)" if grade else "follow global grade"
            last = (
                f"{(time.time() - r['last_session_at']) / 3600:.1f}h ago"
                if r["last_session_at"] else "never"
            )
            success_rate = (
                f"{100 * r['success_count'] / r['total_sessions']:.0f}%"
                if r["total_sessions"] else "n/a"
            )
            lines.append(
                f"REUNION: [{r['reunion_id']}] — {r['label'] or '(no label)'}\n"
                f"  Profile:        {r['profile']}\n"
                f"  Memory domains: {', '.join(domains)}\n"
                f"  Memory DB:      {box}\n"
                f"  Musa:           {muse}\n"
                f"  Bersagli:       {targets}\n"
                f"  Hermit allowed: {'yes' if r['hermit_allowed'] else 'no'}\n"
                f"  Kid scout:      {scout}\n"
                f"  Grade:          {grade}\n"
                f"  Prompt per ruolo: {_bp}\n"
                f"  File per ruolo:   {_bf}\n"
                f"  Budget:         ${r['budget_usd']:.2f}  "
                f"Spent (total): ${r['total_cost_usd']:.4f}\n"
                f"  Sessions:       {r['total_sessions']}  "
                f"Success: {r['success_count']}  "
                f"Failed: {r['failure_count']}  "
                f"({success_rate})\n"
                f"  Last session:   {last}"
            )

        return "\n\n".join(lines)

    async def recent_sessions(
        self,
        reunion_id: Optional[str] = None,
        limit:      int           = 10,
        status:     Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Return recent sessions, optionally filtered by reunion and/or status.
        Useful for CLI inspection and Dragon's council digest.
        """
        try:
            return await self._run(
                self._read_recent_sessions, reunion_id, limit, status
            )
        except Exception:
            return []

    def _read_recent_sessions(
        self,
        reunion_id: Optional[str],
        limit:      int,
        status:     Optional[str],
    ) -> List[Dict[str, Any]]:
        conn   = self._ensure_db()
        wheres = []
        args   = []
        if reunion_id:
            wheres.append("reunion_id = ?"); args.append(reunion_id)
        if status:
            wheres.append("status = ?"); args.append(status)
        where_sql = ("WHERE " + " AND ".join(wheres)) if wheres else ""
        args.append(limit)
        rows = conn.execute(
            f"""
            SELECT session_id, reunion_id, profile, mode, subject,
                   status, turns_done, cost_usd, error_figure,
                   started_at, duration_sec
            FROM   circle_sessions
            {where_sql}
            ORDER  BY started_at DESC
            LIMIT  ?
            """,
            args,
        ).fetchall()
        return [dict(r) for r in rows]

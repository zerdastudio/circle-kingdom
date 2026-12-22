"""
circle_dragon.py — Circle Kingdom's main daemon (the Dragon)

Runs The Circle: receives session requests, dispatches Kid→Elder→Oracle deliberation,
triggers the Muse for memory compression.

  ✓  Circle (circle.py)     — 4-turn/3-turn deliberation engine
  ✓  Muse (muse.py)         — batch memory compression (Elder→Kid→Elder)
  ✓  Ranger (ranger.py)     — Elder's research dept. (multi-scout web/news/
                               academic/code/hermit); scout.py is the legacy
                               single-engine fallback if Ranger isn't deployed
  ✓  elder_memory.py        — Elder's permanent wisdom DB
  ✓  Prince (prince.py)     — the bridge to the linked programs (circle_links.py):
                               reads what a link publishes, delivers a circle's orders

Session flow:
  King mail (circle_king.py) → session request arrives → _run_session
  → Circle.run_* → result stored → King notified
  → every N sessions → Muse triggers → elder_wisdom.db updated
"""
import re
import os, sys, json, time, signal, asyncio, logging, tempfile
# The single table of K2's paths. A module with no dependencies: importing it
# cannot break anything, and it is what lets preflight.py and the
# benches read the SAME fallbacks that this file uses.
from circle_paths import circle_path
import notary
import guardian as _g
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

# ── .env loader — base config + model identity file ───────────────────────────
_re_commento = re.compile(r"\s#")
_re_virgolette = re.compile(r"^([\"\'])(.*)\1\s*(?:#.*)?$")


def _taglia_commento(v: str) -> str:
    """Strips an inline comment WITHOUT amputating a `#` inside the value.

    03/08 — the copies of this function cut at the first `#` wherever it
    was, and so they DIVERGED FROM THE PRIMARY: python-dotenv on `X=/data/box#1`
    gives `/data/box#1`, the fallback gave `/data/box`. The same `.env` produced
    two different Kingdoms depending on whether a library was installed or not —
    correctness-that-depends-on-startup, which here is a defect by definition.

    03/08, final audit — the QUOTES too: the primary, on
    `X="a # b"` (or single quotes), keeps `a # b` whole; the cut on `\\s#`
    done BEFORE stripping the quotes amputated it to `a`. A value
    entirely between quotes is verbatim, and a comment AFTER the closing
    quote is dropped. Declared subset: no escapes (the `\\n` that the primary
    expands inside double quotes) — the project's `.env` files don't use them, and the guard
    [5-quater] tests this contract, primary in hand, on ALL the copies.

    NO `startswith("#")` branch. The three path tables have it, and
    it is right THERE: a value that starts with `#` is almost certainly a
    badly commented line, and for a path it is better to fall back on the
    declared fallback. But HERE there is no fallback to fall back on, and the job
    of this function is to imitate python-dotenv, which on `X=# testo` keeps
    `"# testo"`.
    """
    v = v.strip()
    if len(v) >= 2 and v[0] in "\"'":
        _m = _re_virgolette.match(v)
        if _m:
            return _m.group(2)
    return _re_commento.split(v, maxsplit=1)[0].strip().strip('"').strip("'")


def _load_dotenv():
    base_path   = os.getenv("CIRCLE_ENV_FILE", ".env.k2")
    if not os.path.exists(base_path):
        base_path = os.getenv("KINGDOM_ENV_FILE", ".env")
    models_path = os.getenv("CIRCLE_MODELS_ENV_FILE", ".env.k2models")

    def _manual_load(path, override):
        if not path or not os.path.exists(path):
            return
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("export "):
                        # `export X=...` is syntax that the primary accepts: without this
                        # row the key literally became "export X" (garbage) and
                        # the real variable stayed UNSET.
                        line = line[7:].lstrip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    k, v = line.split("=", 1)
                    k, v = k.strip(), _taglia_commento(v)  # 03/08 final audit: like the primary
                    if override:
                        os.environ[k] = v
                    else:
                        os.environ.setdefault(k, v)
        except Exception:
            pass

    try:
        from dotenv import load_dotenv
        if base_path and os.path.exists(base_path):
            load_dotenv(base_path)
        if models_path and os.path.exists(models_path):
            # Model identity file loaded AFTER base and WINS on overlap —
            # this is the file meant to become auto-rewritable later.
            load_dotenv(models_path, override=True)
        return
    except Exception:
        pass
    # Fallback parser if python-dotenv isn't installed.
    _manual_load(base_path, override=False)
    _manual_load(models_path, override=True)
_load_dotenv()

# ── project root on path ──────────────────────────────────────────────────────
_ROOT = Path(__file__).parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

logging.basicConfig(level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s")
logger = logging.getLogger("Kingdom2.Dragon")

# ── config helpers ────────────────────────────────────────────────────────────
def _e(n, d):
    raw = os.getenv(n)
    return d if raw is None else (_RE_COMMENTO_ENV.split(raw, maxsplit=1)[0].strip() or d)
def _i(n, d): 
    try: return int(_e(n, d))
    except: return int(d)
def _f(n, d):
    try: return float(_e(n, d))
    except: return float(d)

# ── environment ───────────────────────────────────────────────────────────────
# The default is NOT written here: it lives in circle_monk.DEFAULT_DB_PATH, that is,
# in the module that owns the DB. Before, this row said
# "data2/circle_sessions.db" and the nine points of circle_king.py said
# "data2/monk2.db": two different files for the same question.
from circle_monk import DEFAULT_DB_PATH as _MONK_DB_DEFAULT

_RE_COMMENTO_ENV = re.compile(r"\s#")  # 03/08 final audit: the
# NARROWED for the tables here too — a `#` inside the value survives,
# only `spazio + #` is a comment. The primary delivers `/data/box#1`
# whole: amputating it at read time was the same divergence, one floor below.

DB_PATH           = circle_path("CIRCLE_KINGDOM_DB")
MEMORY_DB         = circle_path("CIRCLE_MEMORY_DB")
# ELDER_DB is no longer a module constant: it is read inside build(), as
# alch_db already does two blocks below. It was frozen at import while FOUR other
# readers (hermit.py, circle_king.py x2, diagnosi_memoria.py,
# test_k2.py) ask circle_path("ELDER_WISDOM_DB") at call time: the same
# frozen-vs-at-call pair already seen on the Tower.
MAIL_DIR          = circle_path("CIRCLE_MAIL_DIR")               # PRIVATE King<->K2 only
RECRUIT_STAGING_DIR = circle_path("RECRUIT_STAGING_DIR")  # K2 accumulates the recruit data per kingdom
RECRUIT_CATALOG_DIR = circle_path("RECRUIT_CATALOG_DIR")  # K2 keeps the recruit catalog (2 copies)
TRANSCRIPT_DIR    = circle_path("CIRCLE_TRANSCRIPT_DIR")
# Legacy flat transcript dir (pre-museboxes). Kept read-only so any
# transcripts written before this change still get picked up by the Muse
# at least once — never written to going forward.
_LEGACY_TRANSCRIPT_DIR = _e("CIRCLE_LEGACY_TRANSCRIPT_DIR", "data2/transcripts")
SCHOLAR_DB        = circle_path("CIRCLE_TRACE_DB")
# 03/08 — the fallback was `""`, and the empty string is not a path: it is a
# STATE. `if HEARTBEAT_FILE:` in run() decides whether to create the heartbeat task, and
# `if not HEARTBEAT_FILE: continue` whether to write it — so the fallback
# meant "heartbeat off". Nobody wants that: healthcheck.py (wired as
# HEALTHCHECK in the Dockerfile) looks for the file, the Reaper measures the silence on it
# to decide whether the Dragon is frozen, and preflight.py validates
# /dev/shm/kingdom2_heartbeat among the volatile ones — that is, it validated a path that
# this fallback guaranteed would never be written.
#
# In production it did NOT bite, and it is worth knowing why: `.env.k2` does not
# set the variable, but the Reaper INJECTS it into the child
# (circle_reaper.py:149, `env["KINGDOM_HEARTBEAT_FILE"] = ...`) and in production
# the Dragon is always launched by the Reaper. So correctness depended on an implicit
# coupling between two processes, declared nowhere —
# and it fell apart as soon as `circle_dragon.py` was launched by hand: heartbeat silently off,
# container unhealthy forever, Dragon alive or dead.
#
# Now the fallback is the one from the table. There is no longer a way to switch off the
# heartbeat by omission, which is the right behavior: "heartbeat disabled"
# is not a state that anyone in this system knows how to handle.
HEARTBEAT_FILE    = circle_path("KINGDOM_HEARTBEAT_FILE")
HEARTBEAT_SEC     = _f("KINGDOM_HEARTBEAT_SEC", "5")
# MUSE_BATCH is the documented name (.env.k2 sets it); ELDER_CHRONICLE_BATCH
# was the name this file historically read — keep it as fallback so existing
# deployments that set only the old var keep working unchanged.
# D31 (11/10): the comment said "sessions per box". The count is ONE for
# all the boxes together, and on the first round after startup it restarts from the transcripts
# still on disk (`_seed_muse_counter`): a restart no longer zeroes it.
MUSE_BATCH        = _i("MUSE_BATCH", _i("ELDER_CHRONICLE_BATCH", "10"))   # sessions (all boxes) before Muse runs
# Box-aware Muse (the flag .env.k2 already sets — previously read by nothing):
# 1 = group transcripts by circle_context and write each box's patterns into
#     THAT box's own elder DB (via _get_memory_box) — closes the learning loop
#     for boxes with a dedicated memory_db_path.
# 0 = legacy behavior: one global Muse run writing only to ELDER_WISDOM_DB.
MUSE_BOX_AWARE    = _e("MUSE_BOX_AWARE", "1") == "1"
# Scale guard: max distinct boxes compressed in ONE Muse trigger. Leftover
# boxes keep their transcripts on disk and are picked up by the next trigger.
MUSE_MAX_BOXES_PER_RUN = _i("MUSE_MAX_BOXES_PER_RUN", "4")
# A transcript claimed (.json → .musing) by a run that crashed would be
# orphaned forever — any .musing older than this is swept back to .json at
# the start of the next load, so nothing is ever lost, only delayed.
MUSE_CLAIM_STALE_SEC   = _i("MUSE_CLAIM_STALE_SEC", "7200")
MAX_CONCURRENT    = _i("CIRCLE_MAX_CONCURRENT", "3")
IDLE_POLL         = _f("KINGDOM_IDLE_POLL",    "1.0")
MAIL_ON           = _e("KINGDOM_MAIL",         "1") == "1"
SCHOLAR_ON        = _e("KINGDOM_SCHOLAR",      "1") == "1"
MAX_CYCLES        = _i("KINGDOM_MAX_CYCLES",   "0")   # 0 = infinite
RUN_SECONDS       = _f("KINGDOM_RUN_SECONDS",  "0")   # 0 = infinite
LIBRARIAN_ON            = _e("KINGDOM2_LIBRARIAN", "1") == "1"
LIBRARIAN_TRIGGER_EVERY_N = _i("KINGDOM2_LIBRARIAN_TRIGGER_EVERY_N", "100")
# The cost ledger (consumption/session_costs) is OFF by default — see
# circle_librarian.py. Turning it on is an explicit choice of the King: a deleted
# ledger cannot be recovered. It applies to both tables together.
LIBRARIAN_PRUNE_CONSUMPTION = _e("KINGDOM2_LIBRARIAN_PRUNE_CONSUMPTION", "0") == "1"


# ── session request ───────────────────────────────────────────────────────────
# THE SESSION MODES, in one place only.
# They were listed in a comment next to the field, and that comment was left
# behind by the rename k1_reflection -> pro_circle: it promised a value
# now impossible. Worse, the same rename had left behind a
# COMPARISON (`req.mode != "k1_reflection"` in the anti-double-send guard),
# which compared against a string that is no longer a mode — that is, a
# guard that was always true, that guarded nothing anymore. With the table here, the
# bench can verify that every comparison on req.mode uses a mode that exists.
CIRCLE_MODES = frozenset({
    "main_circle", "output_reunion", "kid_circle", "training_circle",
    "elder_circle", "analysis_circle", "super_circle",
    # ONE SINGLE mode for all the PRO circles: which circle it is is said by `spec_key`,
    # picking from circle_pro.CATALOGO. Adding one does not add a mode.
    "pro_circle",
})


# ── THE ORIGINS — who can authorize a circle, and how it is written ───────────
# A single scale, declared in one place. Before there was none: there was
# `CircleRequest.priority`, eight writes with seven numbers chosen at random and
# zero reads (see the `origin` field below).
#
#   king     — the operator. K2's CLI, or an order written by hand in the
#              mail. He is the sovereign, BUT HE DOES NOT OVERTAKE: the queue stays FIFO and his
#              order lines up like the others. It is a decision,
#              not an omission — if one day precedence were needed, you
#              change the queue, you do not start writing numbers on the
#              request again.
#   prince   — K2 itself: the bridge that opens a circle on the arrival of an envelope
#              from K1 (reflection, failure_report), and tomorrow the Garrison.
#   princess — an order that comes from OUTSIDE, from the Palace. RoyalGuard already
#              stamps it as "source": "princess" (royalguard.py). It is the origin
#              of the recruit reunion.
#
# There is NO `queen`, and it is a choice. The origin answers "who authorized
# this order that ARRIVED FROM OUTSIDE my round", not "what the data is about".
# The Queen never arrives from outside: she is the council inside K1's round, and in
# K1 she is sovereign. A circle of the `kingdom` box (reflection, k1Tower) reads
# K1's data but NOBODY in K1 asked for that circle: the Prince opens it
# on the arrival of the envelope. Stamping it `queen` would say that K1 ordered a
# thing that K1 did not order — and would create the worst kind of name: one
# that nobody writes and that everybody trusts to read.
#
# The vocabulary is DUPLICATED BY VALUE from K1's oaths.py (HERO_SUMMON_ORIGINS
# = king, prince; `princess` is annotated there as "NOT yet: joins when Pet goes
# live and signs its own orders" — that is, now). Duplicated and not imported
# because oaths.py belongs to K1 and K2 does not import it: same treatment as the
# price tables among the three alchemists. The anti-drift net is in the wiring
# guard, as for HERO_BRIEF_RESERVED_MARKERS.
CIRCLE_ORIGINS = frozenset({"king", "prince", "princess"})


def normalize_origin(order: dict) -> str:
    """Provenance stamp of an order, normalized — or "" if there is none.

    Reads `origin` and, if it is missing, `source`: they are the two names under which
    provenance travels through the mail today (the Prince writes both,
    RoyalGuard only `source`). A name outside CIRCLE_ORIGINS returns "" —
    FAIL CLOSED, like oaths.may_summon_hero: a stamp we do not recognize
    is worth no stamp at all, never as much as the King."""
    if not isinstance(order, dict):
        return ""
    raw = order.get("origin") or order.get("source") or ""
    val = str(raw).strip().lower()
    return val if val in CIRCLE_ORIGINS else ""


@dataclass
class CircleRequest:
    session_id:       str
    mode:              str    # a key of CIRCLE_MODES (see below)
                                # ("analysis_circle" remains accepted: historical name of elder_circle)
    subject:          str
    circle_context:    str   = "default"
    content:           str   = ""
    with_pre_research: bool  = False
    # Number of spins of the Main Circle. It EXISTED on the wire (the King's order
    # carries it, the CLI validates it, the docstring of circle.py describes it) but it did not
    # exist HERE: no field, no read, no pass-through to
    # run_main_circle — so `main "..." --spins 2` ran a single spin,
    # silently, since forever. The only way to get multi-spin was
    # to call run_main_circle by hand from Python.
    spins:             int   = 1
    # ── PRO CIRCLES ────────────────────────────────────────────────────────
    # `spec_key` says WHICH circle of the catalog (circle_pro.CATALOGO), and
    # `pro_inputs` what goes into it. Here there used to be four k1_* fields dedicated
    # to reflection alone: with thirty pro circles they would have become
    # a hundred and twenty fields on this dataclass, one for every datum of every
    # circle. A dictionary does not grow.
    spec_key:          str   = ""
    pro_inputs:        dict  = field(default_factory=dict)
    # Piggyback on the same 'reflection' checkpoint (a separate kind was retired: same
    # data, same instant, no need for a second Circle session). "" when absent/empty —
    # The InputPart of the spec add them only if not empty (circle_pro).
    callback_url:      Optional[str] = None
    # ── WHO AUTHORIZED THIS CIRCLE ────────────────────────────────────────
    # Replaces `priority: int = 0`, retired on 03/08. That was written
    # in EIGHT places with SEVEN different values (3, 5, 6, 7, 8, 9, 10) and read by
    # NOBODY: `.priority` never appeared on the right of a comparison, and
    # `session_queue` is a plain FIFO asyncio.Queue. It was a placeholder —
    # a NUMBER in place of a NAME — waiting for the "future model of the
    # origins". The model was not in the future: it exists, it is alive, and it is K1's
    # (oaths.HERO_SUMMON_ORIGINS, dragon._FORCING_ORIGINS). What
    # was missing was for K2 to write it.
    #
    # Why a name and not a number: a number cannot be checked.
    # `priority=8` is neither true nor false; `origin="prince"` is compared
    # with a declared list. And the information ALREADY ARRIVED: the order in the
    # mail carries "origin" (stamped by the Prince) or "source" (stamped by
    # RoyalGuard for the Princess) — it was thrown away when building the request.
    #
    # FAIL CLOSED, as in oaths.may_summon_hero: a missing or
    # unknown origin stays "", which is not privileged. An order that arrived without a
    # stamp has no provenance, and no provenance must NEVER mean
    # "then it is the King".
    origin:            str   = ""
    # Which command manifest (circle.MANIFEST_REGISTRY) the Oracle's closing
    # turn gets shown. Now valid for main_circle too (it used to have no such
    # channel at all): "" (default) means "use that circle's own default" —
    # KID_MANIFEST_DEFAULT / ELDER_MANIFEST_DEFAULT for those two, None
    # for main_circle, which has no env default on purpose. A caller wanting
    # to force it OFF passes manifest_ref=None explicitly.
    # SECURITY: only ever set by trusted code building a request (this file's
    # order dispatch, Prince for known K1 envelope kinds) — never derived
    # from subject/content text.
    manifest_ref:      Optional[str] = ""
    # Scout (on-demand web/GitHub research) override for kid_circle only —
    # elder_circle/training_circle are unconditionally off with no
    # override (see circle.py's _elder_open_turn /
    # _elder_training_open_turn), main_circle is unconditionally on and has
    # no such parameter. None (default) means "use circle.py's
    # KID_SCOUT_DEFAULT" — same tri-state shape as manifest_ref, same
    # trusted-caller-only rule.
    scout_enabled:     Optional[bool] = None
    # Final narration of the Consul — main_circle only, and only on explicit
    # request of the order. It is no longer an environment default (CONSUL_NARRATION
    # was retired from circle.py): it was on for EVERY Main Circle and nobody
    # ever read the text produced. Whoever turns it on today finds it in the
    # saved transcript (_save_transcript), the only existing consumer.
    consul_narration:  bool = False


# ── Dragon ────────────────────────────────────────────────────────────────────
class CircleDragon:

    def __init__(self):
        # Built in build()
        self.monk      = None
        self.alchemist = None
        self.memory    = None       # default global memory box
        self._memory_boxes: dict = {}  # cached per-context WisdomMemory instances
        self.smuggler  = None
        self.circle   = None
        self.muse     = None
        self.scout    = None
        self.mail     = None
        self.scholar  = None
        self.witch    = None
        # Declared HERE like every other component, and not only inside
        # build(): the main loop does `if self.garrison is not None`,
        # and if build() stopped before its construction
        # that `if` would give AttributeError instead of skipping. All the
        # other seventeen are protected this way; this was the only one outside
        # the scheme.
        self.garrison = None
        # 20/12 (dafare 273): the Prince, K2's bridge to the programs it is linked to.
        # None unless CIRCLE_LINKS declares at least one active link: a K2 without links
        # builds no Prince, resolves no mailbox and delivers nothing.
        self.prince = None
        self.tower    = None
        self.librarian = None

        # Runtime state
        self.shutdown            = asyncio.Event()
        self.session_queue: asyncio.Queue[CircleRequest] = asyncio.Queue()
        self.sem                 = asyncio.Semaphore(MAX_CONCURRENT)
        # Muse mutual exclusion: batch trigger, training-circle immediate
        # trigger and force_muse can all fire concurrently — without this
        # lock two overlapping runs read the same transcripts (files only
        # become .done at the END of a multi-minute run) and write the same
        # patterns twice. Claiming (.json → .musing) inside the lock makes
        # each transcript processed exactly once even across a crash.
        self._muse_lock          = asyncio.Lock()
        self._muse_boxes: dict   = {}  # circle_context -> Muse bound to that box's memory
        self.inflight:set        = set()
        # THE BACKGROUND TASKS — Muse, Librarian, Hermit. Without a strong
        # reference `asyncio.create_task()` keeps a WEAK one, and the
        # garbage collector can destroy them mid-execution: a
        # Muse compression or a Librarian round would be skipped
        # SILENTLY. The pattern is already in this file (`_spawn_session`, with
        # `inflight`), already in `circle_smuggler.py:714` and already in
        # `smuggler.py:641`: here it is extended, not invented. Six calls
        # had been left bare — a debt declared in the note of 07/08 and
        # closed the same day, after an external audit showed that
        # the remedy was already written and it was enough to apply it.
        #
        # SEPARATE SET from `inflight` on purpose: `inflight` is not a
        # container of just any tasks, it is the question "are there circles
        # in flight?" — read by the grade change in order NOT to pull new sessions
        # (`:1957`). Putting a Librarian round in there would block
        # a grade change for a pruning.
        self._bg_tasks:set       = set()
        self.cycle               = 0
        self.sessions_completed  = 0
        self.sessions_since_muse = 0
        self._muse_seeded        = False   # D31: the count restarts from disk, once
        self._standby            = False
        self._heartbeat_task     = None
        # Grade switch (premium/standard) — set by a "set_grade" Royal Mail order,
        # applied in the main loop only once self.inflight is empty (see the
        # "GRADE SWITCH" block below). Never applied mid-circle.
        self._pending_grade: Optional[str] = None

    # ── BUILD ─────────────────────────────────────────────────────────────────

    async def build(self):
        """Initialise all Kingdom 2 components."""
        logger.info("⚗️  Building Kingdom 2 (The Circle)...")

        # Ensure data dirs exist
        for p in [DB_PATH, MEMORY_DB, SCHOLAR_DB]:
            d = os.path.dirname(p)
            if d: os.makedirs(d, exist_ok=True)
        os.makedirs(TRANSCRIPT_DIR, exist_ok=True)
        os.makedirs(MAIL_DIR,       exist_ok=True)
        elder_db = circle_path("ELDER_WISDOM_DB")
        os.makedirs(os.path.dirname(elder_db) or "elder", exist_ok=True)

        # Scholar (tracing — optional, K2-native)
        if SCHOLAR_ON:
            try:
                from circle_scholar import Scholar
                self.scholar = Scholar(SCHOLAR_DB)
                await self.scholar.start()
                logger.info(f"Scholar active → {SCHOLAR_DB}")
            except Exception as e:
                logger.warning(f"Scholar not started: {e}")

        # Witch (semantic security guard — K2-native, own alarm/state channel)
        try:
            from circle_witch import Witch
            self.witch = Witch(db_path=DB_PATH)
            if self.scholar:
                self.witch.attach_scholar(self.scholar)
        except Exception as e:
            logger.warning(f"Witch not started: {e}")

        # Monk (session tracking) — K2-native only, no K1 fallback: if
        # circle_monk.py is missing this degrades to "no session tracking",
        # same fail-open pattern as Scholar/Witch, instead of silently
        # pulling in K1's monk.py (different DB schema, different kingdom).
        try:
            from circle_monk import CircleMonk
            self.monk = CircleMonk(DB_PATH)
        except Exception as e:
            logger.warning(f"Monk not started (no session tracking): {e}")

        # Circle Alchemist
        try:
            from circle_alchemist import CircleAlchemist
            alch_db = circle_path("CIRCLE_ALCH_DB")
            self.alchemist = CircleAlchemist(alch_db)
            logger.info(f"Alchemist -> {alch_db}")
        except Exception as e:
            logger.warning(f"Alchemist not started: {e}")

        # Elder memory (wisdom DB)
        try:
            from elder_memory import WisdomMemory
            self.memory = WisdomMemory(elder_db)
            logger.info(f"Elder wisdom DB → {elder_db}")
        except Exception as e:
            logger.warning(f"Elder memory not started: {e}")

        # Royal Mail — PRIVATE King<->K2 channel only (own folder, own class,
        # never shared with K1: that conflation is exactly what caused the
        # old bug where raw K1 report files sat inside this same directory).
        if MAIL_ON:
            try:
                from circle_royal_mail import CircleRoyalMail
                self.mail = CircleRoyalMail(MAIL_DIR)
                logger.info(f"Royal Mail (K2 private) → {MAIL_DIR}/")
            except Exception as e:
                logger.warning(f"Mail not started: {e}")

        # 31/10 (K2 detachment): here the Circle_Pyramid was built, the folder shared with K1.
        # The bridge is no longer there.

        # Recruit staging — K2 accumulates the recruit data (model performance) of
        # every kingdom here, waiting for the recruit reunion. Transport-agnostic:
        # the kingdoms' recruit data end up here (K1 via the Prince, K2 by itself:
        # see _handle_king_order) as well as — in the future — K1's via the Pyramid.
        # Accumulating never starts a circle.
        try:
            from recruit_staging import RecruitStaging
            self.recruit_staging = RecruitStaging(RECRUIT_STAGING_DIR)
        except Exception as e:
            self.recruit_staging = None
            logger.warning(f"Recruit staging not started: {e}")

        # Recruit catalog store — the snapshot of the available models. Two copies
        # (current + previous); the recruit circle reads the current one. Separate
        # from the staging: that is the per-kingdom data, this is the shared
        # catalog.
        # ⚠ 28/08 (item 114, King) — here it used to say "from the recruiter on the
        # princess … it arrives via the 'recruit_catalog' order". From today the
        # catalog does NOT arrive: K2 itself produces it, in the 'recruit_scan' branch of
        # _handle_king_order. The kingdom that KEEPS the catalog is also the one
        # that ASKS for it — no snapshot in another kingdom's folder, no
        # transport, no third copy in between.
        try:
            from recruit_catalog_store import CatalogStore
            self.recruit_catalog_store = CatalogStore(RECRUIT_CATALOG_DIR)
        except Exception as e:
            self.recruit_catalog_store = None
            logger.warning(f"Recruit catalog store not started: {e}")

        # HTTP injection of the recruiter: None = the real aiohttp (recruiter.
        # _default_http_get). The benches put a fake function there and test
        # the whole round without a network — which is why the recruiter receives
        # http_get instead of calling aiohttp in its fetch methods.
        self._recruiter_http_get = None

        # Circle Tower — K2's own failure archive (prince_dispatch/
        # session_failure/channel_failure/budget_exceeded). Built before
        # Prince and handed to it explicitly instead of letting Prince build
        # its own (tower or CircleTower() in its __init__, used when none is
        # passed).
        # THE SENDERS, recounted on 05/08 (there were two, now three): the Dragon
        # on "budget_exceeded", the Prince on "prince_dispatch"/
        # "channel_failure", and the NOTARY on "session_failure" — which until
        # yesterday was a declared category with no writer. The
        # PROPERTY that this note defends holds unchanged: the category is
        # a path segment, so the three never touch the same
        # failure.json. It is the COUNT that had aged, and it is the kind of
        # sentence that has to be updated together with the code or it becomes a check that
        # nobody redid. This is NOT closing an active race;
        # it's a one-owner-per-resource precaution: one shared instance
        # means both components always agree on tower_dir with zero chance
        # of future drift, and it's what makes CircleTower's own
        # threading.Lock (see its stress-test comment) actually mean
        # "one lock per archive" if a future call site ever DOES reuse a
        # category across Dragon and Prince — a two-instance setup would
        # silently reopen exactly that class of bug the moment it happened.
        try:
            from circle_tower import CircleTower
            self.tower = CircleTower()
            logger.info("Circle Tower ready")
        except Exception as e:
            logger.warning(f"Circle Tower not started: {e}")

        # Garrison — the garrison: it decides WHEN a pro circle opens, not
        # what. Built HERE and ONLY ONCE, and it is not a habit: two
        # `Garrison` objects on the same state folder overwrite each other
        # and lose envelopes (declared in the class docstring). It is the single
        # construction that guarantees the single owner, the same
        # reason why the Tower is built once and handed over.
        #
        # The path comes from `circle_paths` and not from the environment: the Garrison
        # does NOT read the environment on purpose, and its bench verifies it.
        # It degrades like every other component — without a garrison the Prince opens
        # on every envelope, which is the behavior from before 07/08.
        try:
            from circle_garrison import Garrison
            self.garrison = Garrison(state_dir=circle_path("CIRCLE_GARRISON_STATE"))
            logger.info("Garrison ready (presidi: "
                        f"{', '.join(sorted(self.garrison.watches())) or 'nessuno'})")
        except Exception as e:
            logger.warning(f"Garrison not started: {e}")

        # 31/10 (K2 detachment): here the Prince was built, the viceroy of the K1<->K2 bridge
        # (envelopes incoming, orders outgoing). That bridge is no longer there.
        #
        # 20/12 (dafare 273, the King 19/12): the Prince comes back, and the other end of the
        # bridge is never a kingdom. See _build_prince().
        self._build_prince()

        # Librarian — K2's memory guardian: by default it prunes circle_sessions
        # (terminal ones), .done transcripts, Tower, and ONLY the _processed/
        # archive of the RoyalMail. The cost ledger (consumption/session_costs)
        # is OFF unless KINGDOM2_LIBRARIAN_PRUNE_CONSUMPTION=1. NEVER reunions, NEVER
        # elder_memory, NEVER the King's outbox — see circle_librarian.py for
        # the full list. Fail-open like every other component here: if it does not
        # start, K2 runs anyway, just without automatic cleanup.
        if LIBRARIAN_ON:
            try:
                from circle_librarian import Librarian, LibrarianConfig
                librarian_cfg = LibrarianConfig(
                    trigger_every_n_sessions=LIBRARIAN_TRIGGER_EVERY_N,
                    prune_consumption=LIBRARIAN_PRUNE_CONSUMPTION,
                    prune_session_costs=LIBRARIAN_PRUNE_CONSUMPTION,
                )
                self.librarian = Librarian(
                    librarian_cfg,
                    alchemist_db=circle_path("CIRCLE_ALCH_DB"),
                    monk_db=DB_PATH,
                    transcript_dir=TRANSCRIPT_DIR,
                    legacy_transcript_dir=_LEGACY_TRANSCRIPT_DIR,
                    tower_dir=circle_path("KINGDOM2_TOWER_DIR"),
                    mail_dir=MAIL_DIR,
                    # the links' slots: the Prince prunes them (it alone knows how a slot is made:
                    # only what K2 has finished with, never a live receipt). No link declared, no
                    # Prince, no hook.
                    links_prune=(self.prince.prune_links if self.prince is not None else None),
                )
                # ONE number of days for the links' slots, the Librarian's: the Prince prunes a
                # full slot with it too (21/12: it used its own copy, whatever was configured here).
                if self.prince is not None:
                    self.prince.keep_days = librarian_cfg.links_keep_days
                logger.info(
                    f"Librarian K2 ready (trigger every "
                    f"{LIBRARIAN_TRIGGER_EVERY_N} sessions; "
                    f"cost-ledger pruning {'ON' if LIBRARIAN_PRUNE_CONSUMPTION else 'OFF'})"
                )
            except Exception as e:
                logger.warning(f"Librarian K2 not started ({e}); proseguo senza pulizia memoria.")

        # Smuggler (circle roles: kid / elder / oracle_*)
        # One builder only (dafare 270): the fallback on circle.py's old builder is
        # gone with it. If circle_smuggler_setup does not import, the start fails
        # here and says why, instead of running on a builder with other rules.
        from circle_smuggler_setup import build_smuggler
        self.smuggler = build_smuggler()

        # Wire Smuggler -> Alchemist cost tracker
        if self.alchemist and self.smuggler:
            self.smuggler.attach_cost_tracker(self.alchemist.register_consumption)
        # Wire Smuggler -> Alchemist reliability tracker (every attempt,
        # success or failure, with duration) — additive, second independent
        # hook, does not touch the cost-only wiring above.
        if self.alchemist and self.smuggler and hasattr(self.smuggler, "attach_call_tracker"):
            self.smuggler.attach_call_tracker(self.alchemist.register_call)

        # Ranger (Elder's research department — WebScout/NewsScout/AcademicScout/
        # CodeScout/HermitScout, orchestrated in parallel). Elder talks to it
        # directly now instead of the single-engine Scout. Falls back to the
        # legacy Scout if ranger.py/scout_*.py aren't deployed on this box yet.
        try:
            from ranger import Ranger
            self.scout = Ranger.from_env()
            logger.info("Ranger active — Elder has direct multi-source research")
        except ImportError:
            try:
                from scout import Scout
                self.scout = Scout.from_env()
                logger.warning("Ranger stack not found — falling back to legacy single-engine Scout")
            except Exception as e:
                logger.warning(f"Scout not started (no web research): {e}")
        except Exception as e:
            logger.warning(f"Ranger not started (no web research): {e}")

        # The Circle
        from circle import Circle
        self.circle = Circle(
            smuggler    = self.smuggler,
            elder_memory= self.memory,
            scout       = self.scout,
        )

        # The Muse
        from muse import Muse
        self.muse = Muse(
            smuggler     = self.smuggler,
            elder_memory = self.memory,
        )

        logger.info("✅ Kingdom 2 built — Circle ready")

    # ── SESSION PROCESSING ────────────────────────────────────────────────────

    async def _run_session(self, req: CircleRequest):
        """THE EXIT POINT OF A CIRCLE — and there is no other.

        Two producers of requests (the King's orders in here, K1's envelopes
        in the Prince), one queue, `_spawn_session`, this. Every production
        circle passes through here: it is the only place where a verdict can
        be demanded, and that is why the Notary lives here and not in the Tower.
        The Tower ONLY ARCHIVES; the fork "empty mistaken for success" is
        upstream, and it is this one.

        The body is in `_esegui_sessione` and not in here for a
        structural reason, not an aesthetic one: the Notary reads the CIRCUMSTANCE in which
        the execution ends, so that circumstance must be able to reach
        him. A `try` that catches everything and then returns would make every
        path indistinguishable from a success — which is the defect that this
        round closes.

        `archivio` is resolved HERE because here the spec is known: the Notary
        receives it already resolved and does not know what a pro circle is, nor what
        recruit is.
        """
        _archivio = None
        if req.mode == "pro_circle":
            try:
                import circle_pro as _cp
                _spec = _cp.spec(req.spec_key)
                _archivio = _spec.archivio
                # THE BOX IS NORMALIZED HERE, BEFORE THE ACT OPENS. Before it
                # lived further down, inside `_esegui_sessione`, that is AFTER
                # the Notary had already photographed `req.circle_context`: the
                # record said the CALLER's box instead of the one in which the
                # circle actually ran, and the dedup by slug split
                # by calling context — the same failure from two producers
                # made two folders instead of one with count: 2.
                # Latent (today's only producer sends the right ctx), but
                # it is the same invariant that `test_circle_pro_guard [8]`
                # defends — "for a PRO circle the box is declared by the catalog"
                # — left outside the Notary's perimeter. Box and archive now
                # resolve at the same point, from the same source.
                # (External audit R2-5. The block further down stays: it is
                # idempotent, and keeps logging the discrepancy.)
                box_catalogo = _spec.box
                if box_catalogo and req.circle_context != box_catalogo:
                    req.circle_context = box_catalogo
            except Exception:
                # unknown spec_key: we do not guess a
                # destination. None = the default, that is the Tower — and the
                # pro_circle branch will raise anyway further down.
                pass
        try:
            async with notary.atto(req, tower=self.tower,
                                   archivio=_archivio) as atto:
                await self._esegui_sessione(req, atto)
        except Exception:
            # Already transcribed by the Notary and already recorded by the Monk inside
            # `_esegui_sessione`. Here it only stops: a task created with
            # create_task that ends in an exception would leave a "Task
            # exception was never retrieved" and nothing else useful.
            pass
        # asyncio.CancelledError is NOT caught (it is not an Exception): the
        # Notary has already read it as `aborted` and the propagation must be
        # the usual one, or `_graceful_stop` can no longer drain.

    async def _esegui_sessione(self, req: CircleRequest, atto):
        """The body of a session. Identical to before, with only two additions:
        the numbers passed to the Notary, and the exception that RISES instead of dying
        here — because it is the circumstance."""
        try:
            # ── THE BOX OF A PRO CIRCLE IS DECLARED BY THE CATALOG ───────────
            # This must be done HERE, before anything else, because from
            # req.circle_context descend ALL the wiring choices further
            # down: the memory (_get_memory_box), the reunion from which come
            # grade_pin/box_prompts/box_files/memory_domains/box_targets, the
            # box_name, the session opened by the Monk and the folder under which
            # the transcript is archived for the Muse.
            #
            # The historical defect: the Prince forgot to set
            # circle_context, the dataclass default ("default") was
            # applied silently, and every reflection ran with the wiring
            # of the wrong box. It was closed by putting a row in the
            # producer — but with thirty pro circles it would be thirty rows in
            # thirty producers, thirty chances to do it again.
            #
            # Now the authoritative source is ONE: the spec. The producer may
            # even get it wrong or stay silent; here it is normalized. run_pro keeps its
            # own warning, which remains useful to whoever calls it directly
            # without going through the Dragon.
            if req.mode == "pro_circle":
                try:
                    import circle_pro
                    box_catalogo = circle_pro.spec(req.spec_key).box
                    if req.circle_context != box_catalogo:
                        logger.warning(
                            f"[SESSION] {req.session_id[:8]} cerchio pro "
                            f"'{req.spec_key}': ctx della richiesta "
                            f"{req.circle_context!r} != box del catalogo "
                            f"{box_catalogo!r} — vince il catalogo")
                        req.circle_context = box_catalogo
                except KeyError:
                    # unknown spec_key: we do not guess a box.
                    # The pro_circle branch further down will raise with the list
                    # of valid keys, and that is where the failure is read.
                    pass
            logger.info(
                f"[SESSION] {req.session_id[:8]} mode={req.mode} "
                f"ctx={req.circle_context} subject={req.subject[:60]}"
            )
            if self.monk:
                self.monk.open_session(req.session_id, req.circle_context, req.mode, req.subject)
            if self.alchemist:
                self.alchemist.set_session(req.session_id, mode=req.mode,
                    subject=req.subject, reunion_id=req.circle_context)

            from circle import Circle, SuperCircleResult

            # Load the right memory box for this context (cached, thread-safe)
            memory = await self._get_memory_box(req.circle_context)

            # Per-session Circle with the right memory box.
            # Creating Circle is cheap (no DB). This is thread-safe for MAX_CONCURRENT>1.
            if self.monk:
                reunion = await self.monk.get_reunion(req.circle_context)
                mem_domains = (reunion or {}).get("memory_domains")
                box_prompts = (reunion or {}).get("box_prompts")
                # box_files is NOT inherited from 'default'. get_reunion()
                # silently falls back to 'default' for an unregistered context:
                # for box_prompts that is fine (a text works
                # everywhere), for box_files NO — the configuration would come from
                # 'default' but the folder is that of the unknown context,
                # so every name would turn out to be not found and every session would
                # carry around a note block '[x: not readable]'.
                # Configuration and folder must stay the same box.
                # Finding from the adversarial review, accepted.
                box_files = ((reunion or {}).get("box_files")
                             if (reunion or {}).get("reunion_id") == req.circle_context
                             else None)
            else:
                reunion = None
                mem_domains = None
                box_prompts = None
                box_files   = None

            # Governance of the targets: the CAP is reunions.box_targets, and
            # it is applied where the manifest is RENDERED (Circle
            # ._manifest_block), not here — see the note at the passing of
            # box_targets further down. What remains here is only the
            # resolution of the "" sentinel and the fail-closed when the
            # box registry does not answer at all.
            #
            # History, so that we do not fall back into the old model: k1_access and
            # k1_write were two booleans on a single target, and they served to
            # stop the DEFAULT circles, which were born with the manifest on,
            # inherited from the environment. Since the defaults are mute and
            # only the custom circles command, "proposes but does not
            # deliver" no longer has a user: one permission only, per
            # target, in one column only.
            effective_manifest_ref = req.manifest_ref
            if reunion is None:
                # FAIL-CLOSED. Before this branch did not exist: without Monk (or
                # with a get_reunion that raises) NO downgrade
                # happened, so the "" sentinel went down to
                # KID/ELDER_MANIFEST_DEFAULT ("k1", ON) and the Oracle
                # saw the K1 commands manifest without anybody
                # having been able to verify the box's permission. Wrong direction
                # for a permission: it is the exact same principle
                # that prince.py (until 31/10) applied explicitly on the twin gate
                # ("no reference to the Monk — I deny by default").
                # NB: an UNREGISTERED box does NOT pass through here — get_reunion()
                # falls back to 'default' (box_targets=''), so the cap
                # stops it anyway. This covers only the missing registry.
                if effective_manifest_ref != "" and effective_manifest_ref is not None:
                    logger.warning(
                        f"[SESSION] {req.session_id[:8]} registro delle box non "
                        f"disponibile — manifest_ref='{effective_manifest_ref}' "
                        f"negato per default (fail-closed)")
                effective_manifest_ref = None
            # NB: the per-target downgrade no longer lives here. The Dragon
            # would have to know the target that every custom circle
            # declares in its own method in order to filter it — that is,
            # repeat here what the circle says there, with two places that
            # can diverge. The box's cap (box_targets) is
            # passed to the Circle below and applied where the manifest is
            # RENDERED (_manifest_block): one gate only, for every path —
            # default circles, reflection, and every future custom
            # circle — without anybody having to declare it twice.

            circle = Circle(
                smuggler      = self.smuggler,
                elder_memory  = memory,
                scout         = self.scout,
                memory_domains= mem_domains,
                box_prompts   = box_prompts,
                # Reference files per role (reunions.box_files): few,
                # stable, declared once. box_name is needed by the Circle to
                # resolve the box's folder; it is already sanitized by the
                # same _safe_box_dirname used for the transcripts.
                box_files     = box_files,
                box_name      = self._safe_box_dirname(req.circle_context),
                # The CAP of the targets commandable from this box
                # (reunions.box_targets). It does not decide who commands — the
                # custom circle declares that in its own method — but it
                # limits: a target outside this list is not even
                # shown to the Oracle. reunion None (registry not
                # available) -> no target, fail-closed.
                # Same anti-inheritance comparison as the Prince's gate and
                # as box_prompts/box_files above: if the registry has
                # fallen back to 'default' for an unregistered box, its
                # targets are NOT inherited. Today 'default' has none, but
                # safety must not rest on that invariant — a
                # `box create default --targets k1` is a lawful command.
                box_targets   = ((reunion or {}).get("box_targets", "") or ""
                                 if (reunion or {}).get("reunion_id") == req.circle_context
                                 else ""),
                # Per-box grade pin (Task 3): '' or missing -> None -> Circle
                # follows whatever grade is globally active, same as before
                # this parameter existed. 'premium'/'standard' -> every turn
                # this Circle instance runs is pinned to that grade for its
                # acomplete() calls (circle.py threads it through as
                # grade_override), bypassing apply_grade/K2_GRADE/a
                # "set_grade" order for THIS box only — read-only against the
                # Smuggler's catalog, never touches the global paid_chain
                # other boxes still use.
                grade_pin     = (reunion or {}).get("grade_pin") or None,
            )

            if req.mode in ("main_circle", "output_reunion"):
                # manifest_ref: same tri-state shape as kid/elder — ""
                # (default sentinel) = pass nothing, that is None,
                # that is no manifest, exactly as before the Main
                # Circle had this channel. Only a value explicitly requested by
                # the order passes, and in any case already downgraded to
                # None above by the fail-closed on the missing registry.
                main_kwargs = {} if effective_manifest_ref == "" else {"manifest_ref": effective_manifest_ref}
                session = await circle.run_main_circle(
                    req.subject, with_pre_research=req.with_pre_research,
                    circle_context=req.circle_context,
                    spins=req.spins,
                    consul_narration=req.consul_narration,
                    **main_kwargs)
            elif req.mode == "kid_circle":
                # "kingdom_council" was the dead alias of the twin
                # run_kingdom_council(), removed from circle.py — zero
                # producers of this mode, verified.
                kid_kwargs = {} if effective_manifest_ref == "" else {"manifest_ref": effective_manifest_ref}
                if req.scout_enabled is not None:
                    kid_kwargs["scout_enabled"] = req.scout_enabled
                else:
                    # Per-box PERSISTED scout policy (reunions.kid_scout_enabled,
                    # tri-state -1/0/1). An order that says nothing about scout
                    # now resolves from the box it runs in, instead of only from
                    # the process-wide env default — same class of gap
                    # box_targets/hermit_allowed have (declared in the schema,
                    # never enforced) before this session. Precedence:
                    #   request-explicit  >  box policy (0/1)  >  env default.
                    # Request wins because this is a per-box DEFAULT, not a
                    # permission gate like box_targets (which overrides the
                    # request the other way, just above). -1, a legacy row
                    # without the column, or no registry at all -> key left
                    # absent so circle.py's KID_SCOUT_DEFAULT applies —
                    # byte-identical to today's behavior.
                    box_scout = (reunion or {}).get("kid_scout_enabled", -1)
                    if box_scout in (0, 1):
                        kid_kwargs["scout_enabled"] = bool(box_scout)
                session = await circle.run_kid_circle(
                    req.subject, circle_context=req.circle_context, **kid_kwargs)
            elif req.mode == "training_circle":
                session = await circle.run_training_circle(
                    req.subject, circle_context=req.circle_context,
                    research=req.content)
            elif req.mode in ("elder_circle", "analysis_circle"):
                # "analysis_circle" is the historical name of the same
                # formation (see the RENAME note in circle.py): accepted
                # forever on the wire, because an order already written in the
                # mail queue or produced by a component not yet
                # updated must not end up in "Unknown session mode".
                elder_kwargs = {} if effective_manifest_ref == "" else {"manifest_ref": effective_manifest_ref}
                session = await circle.run_elder_circle(
                    req.subject, content=req.content, circle_context=req.circle_context,
                    **elder_kwargs)
            elif req.mode == "super_circle":
                # Phase 2 Scout (Elder's turn of the Kid Circle): same
                # precedence as the kid_circle above — explicit request >
                # box policy (reunions.kid_scout_enabled) > method
                # default (SUPER_SCOUT_DEFAULT, ON). Missing key = method
                # default, not False.
                super_kwargs = {}
                if req.scout_enabled is not None:
                    super_kwargs["scout_enabled"] = req.scout_enabled
                else:
                    box_scout = (reunion or {}).get("kid_scout_enabled", -1)
                    if box_scout in (0, 1):
                        super_kwargs["scout_enabled"] = bool(box_scout)
                session = await circle.run_super_circle(
                    req.subject, content=req.content, circle_context=req.circle_context,
                    **super_kwargs)
            elif req.mode == "pro_circle":
                # ONE SINGLE BRANCH FOR ALL THE PRO CIRCLES.
                # Here there used to be `k1_reflection`, a mode dedicated to reflection
                # alone: every new pro circle would have wanted its own
                # mode, its own branch and its own producer — three places per
                # circle, ninety for thirty circles. Now the circle
                # declares itself in the catalog and this branch never changes again.
                #
                # The manifest: the spec declares its own target, and
                # a value is passed only when the per-box gate has something to
                # say — so this path too obeys box_targets.
                # If one day 'kingdom' lost the target 'k1', the
                # manifest is not even rendered and the circle closes without
                # dispatch.
                import circle_pro
                pro_kwargs = ({} if effective_manifest_ref == ""
                              else {"manifest_ref": effective_manifest_ref})
                session = await circle_pro.run_pro(
                    circle, circle_pro.spec(req.spec_key), req.pro_inputs,
                    **pro_kwargs)
                # 20/12 (dafare 273): the orders in the verdict, if any, go to the LINK the
                # closing turn was shown — never to a kingdom (prince.py). Only here: the
                # five default circles never deliver. relay_outbound never raises.
                # The order carries the id this session is RECORDED under (the Monk's row and
                # the transcript use req.session_id; a Super is saved phase by phase, under the
                # phases' own ids), so whoever receives an order can be told where it came from.
                if self.prince is not None:
                    await self.prince.relay_outbound(
                        session, session_id=(None if isinstance(session, SuperCircleResult)
                                             else req.session_id))
            else:
                # RAISES, does not return. A `return` here would leave the context
                # manager without an exception, that is, it would appear to the Notary as a
                # SUCCESS — while the Monk records it as failed. Two different
                # truths about the same circle, and the one that ends up in the Tower
                # would be the wrong one. A circumstance must be readable,
                # not deduced. (The `except` branch below records it on the
                # Monk exactly as before: no double counting,
                # because that row now lives in one place only.)
                raise ValueError(f"Unknown session mode: {req.mode}")

            if isinstance(session, SuperCircleResult):
                self._save_transcript(session.phase1.session_id, session.phase1,
                    muse_priority=session.phase1.muse_priority, circle_context=req.circle_context)
                self._save_transcript(session.phase2.session_id, session.phase2,
                    muse_priority=session.phase2.muse_priority, circle_context=req.circle_context)
                cost_usd   = session.total_cost
                summary    = session.summary()
                turns_done = len(session.phase1.turns) + len(session.phase2.turns)
            else:
                self._save_transcript(req.session_id, session,
                    muse_priority=getattr(session, "muse_priority", "normal"),
                    circle_context=req.circle_context)
                cost_usd   = session.total_cost
                summary    = session.summary()
                turns_done = len(session.turns)

            # OUTSIDE THE FORK, AND IT IS NOT STYLE. Inside the `else` branch a Super
            # circle that declared `deposita_verdetto=True` would deposit
            # nothing: zero logs, zero exception. It is the lesson of `guardian.py`
            # to the letter — the rule in one place only but THE ARM COPIED
            # INTO THE BRANCH, and an arm per branch is forgotten at the next branch.
            # Here the arm is one: a third form of session, tomorrow, passes
            # through here by construction.
            self._deposita_verdetto(req, session)

            # THE NUMBERS to the Notary: data, not a verdict. He does not use them to
            # decide anything — they end up in the record because whoever reads a
            # failure wants to know whether it cost zero (stopped before) or three
            # turns (stopped mid-run).
            atto.consuntivo(costo=cost_usd, turni=turns_done)
            if self.monk:
                await self.monk.close_session(req.session_id,
                    cost_usd=cost_usd, turns_done=turns_done)
                # Task 3: budget_usd was declared on every reunion since day
                # one but never checked at runtime (same class of gap
                # box_targets/hermit_allowed had before this
                # session). Warning-only by design decision — see
                # _check_and_report_budget's docstring for why this never
                # blocks a session. Called HERE, right after close_session,
                # because total_cost_usd only reflects THIS session's cost
                # once close_session has folded it in.
                await self._check_and_report_budget(
                    req.circle_context, req.session_id, req.mode)
            if self.alchemist:
                await self.alchemist.close_session(req.session_id)
            if self.mail:
                self.mail.notify("session_complete", summary)

            self.sessions_completed  += 1
            if (self.librarian is not None and self.sessions_completed
                    and self.sessions_completed % self.librarian.cfg.trigger_every_n_sessions == 0):
                self._spawn_bg(self.librarian.run(), "librarian.run")
            # Training Circle triggers immediate Muse (no batch wait)
            if req.mode == "training_circle":
                logger.info("[SESSION] Training Circle complete -> immediate Muse trigger")
                self._spawn_bg(self._run_muse(), "muse.run")
                # Don't increment sessions_since_muse — batch counter unaffected
            else:
                self.sessions_since_muse += 1
            logger.info(f"[SESSION] ok {req.session_id[:8]} -- {summary}")

        except asyncio.CancelledError:
            # SHUTDOWN. The Notary transcribes it as `aborted` and does not send it
            # to the Tower — that is right and stays. But without this branch the Monk's
            # row stayed `active` FOREVER (there is no recovery
            # at startup): the Notary said "cancelled" and the registry said
            # "in progress", that is two truths about the same circle — which is
            # exactly the sentence with which this round justified the
            # `raise` on the unknown mode. (External audit, §5.)
            # The Monk has two states and the Notary three: `aborted` maps onto
            # `failed` with the reason written. One truth only, told in two
            # vocabularies of different grain — not two different truths.
            if self.monk:
                await self.monk.fail_session(
                    req.session_id, error_figure="dragon",
                    error_msg="aborted: spegnimento del regno (nessun guasto)")
            if self.alchemist:
                try:
                    await self.alchemist.close_session(req.session_id)
                except Exception:
                    pass
            raise
        except _g.CerchioVuoto as e:
            # THE GUARD. It is not a crash and must not be logged as one.
            # HOW MUCH was spent depends on WHICH layer stopped it, and the
            # comment that stood here told the best case as if it were
            # the only one (external audit R2-9):
            #   empty_input / no_activity  stopped BEFORE spending — zero
            #                              calls to the model.
            #   empty_turn                 after >= 1 paid turn.
            #   no_substance               after 1-2 paid turns.
            # In all four NO TRANSCRIPT is saved, so the Muse
            # will never compress it: the second paid one always closes. And the
            # turns already paid reach the Tower in the `detail` (`turns`), because
            # "stopped before spending" and "stopped mid-run" are two different
            # failures and whoever reads must tell them apart without opening a
            # transcript. The Monk records it as failed like any other; the Notary
            # tells it apart by reading the type, and in the Tower the difference is
            # read in the `reason` (empty_input / no_activity / no_substance) —
            # recurring empty points to the scheduler, a crash points to a bug. Two
            # investigation queues, one outcome only.
            logger.warning(f"[SESSION] guardia {req.session_id[:8]}: {e}")
            if self.monk:
                await self.monk.fail_session(req.session_id,
                    error_figure=(e.da or "guard"), error_msg=str(e)[:400])
            if self.alchemist:
                try:
                    await self.alchemist.close_session(req.session_id)
                except Exception:
                    pass
            raise
        except Exception as e:
            logger.error(f"[SESSION] fail {req.session_id[:8]}: {e}", exc_info=True)
            if self.monk:
                await self.monk.fail_session(req.session_id,
                    error_figure="dragon", error_msg=str(e)[:400])
            if self.alchemist:
                try:
                    await self.alchemist.close_session(req.session_id)
                except Exception:
                    pass
            # RISES all the way to the Notary: it is the exception that is the circumstance.
            # It does not rise further — `_run_session` stops it there.
            raise
        finally:
            self.sem.release()

    async def _check_and_report_budget(
        self, circle_context: str, session_id: str, mode: str
    ) -> None:
        """
        budget_usd enforcement: WARNING ONLY, never a block, never an automatic
        analysis.

        Explicit decision of the King: warning only; the overruns stay
        archived in the Tower and are inspected by hand (no
        auto-triggered elder_circle — it would spend more budget to
        investigate a budget overrun). Technical note: total_cost_usd is
        updated only WHEN THE SESSION IS CLOSED (circle_monk.close_session), so
        this check runs AFTER close_session and is pure side-reporting on the
        box just closed.

        Three steps, each in its own try/except (never fatal, never propagates):
          check_reunion_budget()  — already existed in circle_monk.py, never
                                     called before this patch —
                                     fail-open, never raises.
          -> CircleTower.report_failure("budget_exceeded", ...) — archive
             inspectable by hand, deduplicated per box (same slug = same
             file, only count/last_seen updated, not one file per
             occurrence). This is what the King checks:
             circle_tower/budget_exceeded/<box>/failure.json.
          -> royal_mail.notify(..., unique=True) — ONE persistent notification
             per box to the King (same mechanism as standby), not one per
             every session closed while the box stays over threshold.
        """
        if not self.monk:
            return
        try:
            within_budget = await self.monk.check_reunion_budget(circle_context, 0.0)
        except Exception as e:
            logger.debug(f"[BUDGET] check fallito per '{circle_context}': {e}")
            return
        if within_budget:
            return

        try:
            reunion = await self.monk.get_reunion(circle_context)
        except Exception:
            reunion = None
        spent  = (reunion or {}).get("total_cost_usd", 0.0)
        budget = (reunion or {}).get("budget_usd", 0.0)
        detail = {
            "spent_usd":  round(spent, 5),
            "budget_usd": budget,
            "session_id": session_id,
            "mode":       mode,
        }
        logger.warning(
            f"[BUDGET] Box '{circle_context}' oltre budget: "
            f"spesi ${spent:.4f} / ${budget:.2f}"
        )

        if self.tower:
            try:
                await self.tower.report_failure(
                    "budget_exceeded", slug=circle_context,
                    reason="budget_exceeded", detail=detail,
                )
            except Exception as e:
                logger.debug(f"[BUDGET] Tower report fallito per '{circle_context}': {e}")

        if self.mail:
            try:
                # kind includes the box: an overrun on 'research' and one on
                # 'kingdom' must remain two separate persistent notifications,
                # not one overwriting the other.
                self.mail.notify(
                    f"budget_{circle_context}",
                    f"Box '{circle_context}' oltre budget: "
                    f"spesi ${spent:.4f} / ${budget:.2f}",
                    unique=True, reunion_id=circle_context,
                    spent_usd=spent, budget_usd=budget,
                )
            except Exception as e:
                logger.debug(f"[BUDGET] Notifica al Re fallita per '{circle_context}': {e}")

    def _spawn_session(self, req: CircleRequest):
        t = asyncio.create_task(self._run_session(req))
        self.inflight.add(t)
        t.add_done_callback(self.inflight.discard)

    def _spawn_bg(self, coro, nome: str):
        """A background job that is NOT a session, kept alive.

        Twin of `_spawn_session`, and for the same reason: the set holds the
        strong reference until the task ends, `discard` lets it go by
        itself. It goes here and not in every caller because six copies of the same
        pair of rows diverge at the first change — and that is exactly
        how the six bare calls were born.
        """
        t = asyncio.create_task(coro, name=nome)
        self._bg_tasks.add(t)
        t.add_done_callback(self._bg_tasks.discard)
        return t

    @staticmethod
    def _safe_box_dirname(circle_context: str) -> str:
        """Sanitize a circle_context into a filesystem-safe directory name.
        circle_context ultimately comes from CircleRequest, which in turn can
        originate from a king-order JSON file — never trust it as a raw path
        component (no '..', no '/', no leading dot). Falls back to 'default'
        for anything empty or made entirely of disallowed characters, so a
        malformed circle_context degrades to the shared default box instead
        of failing the whole session or writing outside museboxes/."""
        import re
        name = re.sub(r"[^A-Za-z0-9_-]", "_", (circle_context or "").strip())
        name = name.strip("._") or "default"
        return name[:80]  # keep directory names reasonable

    def _deposita_verdetto(self, req: "CircleRequest", session) -> None:
        """Deposits the verdict as a FILE, in `{box}/news/`, if the circle
        declares it (`CircleSpec.deposita_verdetto`).

        WHY A FILE AND NOT A MODULE — King's order, 15/08. A file is
        read with `cat`, sorted by name, found without learning an API, and
        it does not force us to invent an object and to christen it. The name carries
        the date FIRST precisely for this: `sorted(glob)` is already the chronological
        order, so "the latest reasoning" is `[-1]` and "those of
        August" is a prefix. No counter to keep, no number not
        to break, no migration.

        WHY THE TRANSCRIPT IS NOT ENOUGH. Measured: the Muse renames the consumed
        transcripts `.json` -> `.musing` -> `.done`, and the
        Librarian deletes `*/sessions/*.done` beyond the
        `transcripts_keep_days` (14 by default). "Leaving it in the box"
        would mean losing it after two weeks, silently. This
        folder is not in that glob.

        WHERE IT LIVES AND WHY HERE. Next to `_save_transcript` and not inside
        `run_pro`: same job (the persistence of what a session
        produced), and run_pro stays the execution path with no I/O of its own.
        Declared consequence: a `run_pro` called by hand (CLI, benches)
        does not deposit — intended, it is the same choice already made for the
        transcript.

        SYNCHRONOUS like `_save_transcript`, and for the same reason: it is a
        write of a few tens of KB, and making it async would add a
        suspension point between the end of the reunion and its outcome on
        disk without gaining anything.
        """
        if req.mode != "pro_circle":
            return
        try:
            import circle_pro
            if not circle_pro.spec(req.spec_key).deposita_verdetto:
                return
            testo = (getattr(session, "oracle_verdict", "") or "").strip()
            if not testo:
                # A file without reasoning would say what is false, and the why
                # of the failure already lives in the Tower. No file is the
                # honest outcome.
                logger.info(f"[NEWS] nessun deposito per '{req.spec_key}': verdetto vuoto")
                return
            # ⚠️ WHICH session_id — THE SAME AS THE TRANSCRIPT on disk, which is
            # saved above: for a two-phase session Phase 2
            # (`SuperCircleResult` does NOT have `session_id`: it has `phase1` and `phase2`,
            # and that is what the two transcripts are called; Phase 2 because that is where
            # the verdict lives), for every other THE REQUEST'S ID
            # (`_save_transcript(req.session_id, …)`).
            # 05/10 — D13 of the plancia: here there used to be `session.session_id`, the
            # circle's INTERNAL id, which names no transcript nor the snapshot
            # of the recruit handles (which also has the request's sid).
            # `recruit_close` with the sid of `Recruit reunion queued` answered
            # "no verdict deposited". Bench: `test_news_deposito` [3bis].
            fase2 = getattr(session, "phase2", None)
            sid = (getattr(fase2, "session_id", "") if fase2 is not None
                   else req.session_id) or req.session_id

            box_dir = (Path(TRANSCRIPT_DIR) / self._safe_box_dirname(req.circle_context)
                       / "news")
            box_dir.mkdir(parents=True, exist_ok=True)
            quando = time.strftime("%Y-%m-%d_%H%M%S")
            # The date FIRST (order), then the circle (filterable by eye),
            # then the session_id (uniqueness + the thread to the transcript).
            # Re-running the same session rewrites THE SAME file instead of
            # adding one: idempotence here is a property of the name,
            # not a constraint to be declared somewhere.
            path = box_dir / f"{quando}_{req.spec_key}_{sid}.md"
            gemelli = sorted(box_dir.glob(f"*_{req.spec_key}_{sid}.md"))
            if gemelli:
                path = gemelli[0]
            intestazione = (
                f"# {req.spec_key} — {time.strftime('%Y-%m-%d %H:%M')}\n\n"
                f"- session: `{sid}`\n"
                f"- box: `{req.circle_context}`\n"
                f"- subject: {getattr(session, 'subject', '') or req.subject}\n\n"
                f"---\n\n")
            path.write_text(intestazione + testo + "\n", encoding="utf-8")
            logger.info(f"[NEWS] verdetto depositato -> {path.name} "
                        f"({len(testo)} caratteri)")
        except Exception as e:
            # FAIL-OPEN like `_save_transcript`: a full disk must not be able to
            # make an already paid reunion fail. The reasoning stays in the
            # transcript, so the DEPOSIT is lost, not the text — and it is
            # read here instead of letting the session fall.
            logger.warning(f"[NEWS] deposito non riuscito: {e}")

    def _save_transcript(self, session_id: str, session, muse_priority: str = "normal",
                          circle_context: str = "default"):
        """Save session transcript to file for Muse batch processing.
        Lives under data2/museboxes/{box}/sessions/ so each box's own output
        is browsable on its own — the Muse itself still reads across every
        box's sessions/ folder (see _load_unprocessed_transcripts), so this
        is purely organizational and never creates a memory silo."""
        try:
            box_dir = Path(TRANSCRIPT_DIR) / self._safe_box_dirname(circle_context) / "sessions"
            box_dir.mkdir(parents=True, exist_ok=True)
            path = box_dir / f"{session_id}.json"
            data = {
                "session_id": session_id,
                "circle_context": circle_context,
                "mode":          getattr(session, "circle_type", getattr(session, "mode", "")),
                "subject":       getattr(session, "subject", ""),
                "muse_priority": muse_priority,
                "turns": [
                    {"figure": t.figure, "output": t.output}
                    for t in session.turns
                ],
            }
            # The Consul's narration is not a turn (it is a separate string on
            # the session) and so far was NOT saved anywhere:
            # with CONSUL_NARRATION=1, the previous default, every Main Circle
            # paid for an LLM call whose text was thrown away. Now the
            # narration is opt-in (circle.py: CONSUL_NARRATION_DEFAULT=False)
            # and whoever asks for it finds it here. Key present only if not
            # empty: no existing transcript changes shape.
            _narr = getattr(session, "consul_narrative", "") or ""
            if _narr:
                data["consul_narrative"] = _narr
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Transcript save failed: {e}")

    # ── MUSE TRIGGER ─────────────────────────────────────────────────────────

    async def _maybe_run_muse(self):
        """Trigger Muse after MUSE_BATCH sessions — runs in background."""
        if not self._muse_seeded and self.monk:
            self._muse_seeded = True
            await self._seed_muse_counter()
        if self.sessions_since_muse < MUSE_BATCH:
            return
        logger.info(f"[MUSE] Batch of {MUSE_BATCH} sessions complete — triggering Muse")
        self.sessions_since_muse = 0
        self._spawn_bg(self._run_muse(), "muse.run")

    async def _seed_muse_counter(self):
        """D31 (11/10): the session count lived only in RAM. K2 restarts at
        every `up -d`, at every PC power-on and at every freeze, and in 10
        days it did 10 sessions scattered over many lives of the process: never 10 in
        a single life, so the Muse never started (10 transcripts on
        disk, 0 `.musing`, `muse_cost` = 0 everywhere).

        The true count is already on disk: a transcript not yet compressed is
        a `.json` in `<box>/sessions/`. On the first round after startup it is counted
        with the SAME scan as `_run_muse`, so private boxes
        stay out and an unreadable file does not count. The maximum and not the sum: a
        session closed before this round already has its +1 AND its file
        on disk, and the sum would count it twice.

        ⚠️ A failed Muse round puts the files back to `.json`: at the next restart,
        those files make the Muse start right away. It is intended, because
        before the retry came only after another MUSE_BATCH sessions in the
        same life, that is never. The cost stays one per startup, not one per round
        of the cycle: this count is done once only."""
        try:
            async with self._muse_lock:
                groups = await self._load_unprocessed_transcripts(10 ** 9)
        except Exception as e:
            logger.warning(f"[MUSE] conto dei transcript sul disco fallito: {e}")
            return
        pending = sum(len(v) for v in groups.values())
        if pending > self.sessions_since_muse:
            self.sessions_since_muse = pending
            logger.info(f"[MUSE] {pending} transcript non ancora compressi sul disco: "
                        f"il conto riparte da {self.sessions_since_muse}/{MUSE_BATCH}")

    async def _run_muse(self, only_context: Optional[str] = None):
        """Load session transcripts and run the Muse compression.

        Box-aware (MUSE_BOX_AWARE=1, default): transcripts are grouped by
        circle_context and each group runs its OWN Muse bound to that box's
        memory (via _get_memory_box) — patterns finally land in the DB the
        box's sessions actually retrieve from, instead of always the global
        one. Boxes pointing at the shared DB (memory_db_path="") resolve to
        self.memory and keep today's behavior unchanged.

        Serialized by _muse_lock + per-file claiming (.json → .musing), so
        the three concurrent triggers (batch, training-circle immediate,
        force_muse) can never double-process a transcript.

        only_context: process just that box's transcripts (force_muse with
        an explicit circle_context). None = all boxes.

        Formation-aware apply: Formation M+ output goes through
        apply_muse_to_memory_v2 (merge_text honored, flag_for_king routed to
        the King via Royal Mail, source_type calibration applied) — the V1
        apply silently dropped all three.
        """
        async with self._muse_lock:
            try:
                groups = await self._load_unprocessed_transcripts(
                    MUSE_BATCH, only_context=only_context)
            except Exception as e:
                logger.error(f"[MUSE] transcript load failed: {e}", exc_info=True)
                return
            if not groups:
                logger.info("[MUSE] No transcripts to compress")
                return

            if not MUSE_BOX_AWARE:
                # Legacy mode: collapse everything into one global run,
                # bounded by MUSE_BATCH total exactly as before.
                merged: list = []
                for items in groups.values():
                    merged.extend(items)
                merged.sort(key=lambda it: 0 if it[3] == "high" else 1)
                groups = {"__global__": merged[:MUSE_BATCH]}

            # Order: boxes carrying high-priority (training) output first,
            # then by volume. Cap boxes handled in ONE trigger; deferred
            # boxes keep their .json files untouched for the next trigger.
            ordered = sorted(
                groups.items(),
                key=lambda kv: (
                    0 if any(it[3] == "high" for it in kv[1]) else 1,
                    -len(kv[1]),
                ),
            )[:MUSE_MAX_BOXES_PER_RUN]

            for ctx, items in ordered:
                claimed = self._claim_transcripts([it[2] for it in items])
                if not claimed:
                    continue
                kept  = [it for it in items if it[2] in claimed]
                texts = [it[0] for it in kept]
                ids   = [it[1] for it in kept]
                paths = [claimed[it[2]] for it in kept]
                # A batch made ENTIRELY of training-circle output earns the
                # training_circle confidence floor; any mix stays at the
                # standard muse_derived floor (never over-trust a mixed bag).
                src_type = ("training_circle"
                            if kept and all(it[3] == "high" for it in kept)
                            else "muse_derived")
                await self._run_muse_for_box(ctx, texts, ids, paths, src_type)

    async def _run_muse_for_box(self, ctx, texts, ids, paths, source_type):
        """One Muse run for one box. A failure or an empty/errored Muse
        session unclaims the files (retried next trigger) — one broken box
        must never block or lose another box's compression."""
        try:
            if MUSE_BOX_AWARE and ctx != "__global__":
                memory = await self._get_memory_box(ctx)
                muse   = self._get_muse_for_box(ctx, memory)
            else:
                memory, muse = self.memory, self.muse
            if muse is None:
                logger.error(f"[MUSE] [{ctx}] no Muse instance available — transcripts unclaimed")
                self._unclaim_transcripts(paths)
                return

            label = "global" if ctx == "__global__" else ctx
            logger.info(f"[MUSE] [{label}] compressing {len(texts)} transcript(s)")
            muse_session = await muse.run(texts, ids)
            if getattr(muse_session, "error", ""):
                logger.error(f"[MUSE] [{label}] run error: {muse_session.error} "
                             f"— transcripts unclaimed for retry")
                self._unclaim_transcripts(paths)
                return

            if memory:
                from muse import apply_muse_to_memory, apply_muse_to_memory_v2
                sid = f"muse_{muse_session.session_id[:8]}"
                if getattr(muse_session, "formation", "M") == "M+":
                    muse_session = await apply_muse_to_memory_v2(
                        muse_session, memory, sid,
                        royal_mail=self.mail, source_type=source_type)
                else:
                    muse_session = await apply_muse_to_memory(
                        muse_session, memory, sid, source_type=source_type)

            self._mark_transcripts_processed(paths)
            if self.mail:
                self.mail.notify("muse_complete", f"[{label}] {muse_session.summary()}")
            logger.info(f"[MUSE] [{label}] Complete — {muse_session.summary()}")
        except Exception as e:
            logger.error(f"[MUSE] [{ctx}] Failed: {e}", exc_info=True)
            self._unclaim_transcripts(paths)

    def _get_muse_for_box(self, ctx: str, memory):
        """ATTENTION TO THE NAME — here the two terms touch: "muse" is the
        MUSE QUEEN (the council of muse.py that compresses the transcripts),
        "box" is the MUSEBOX (the container of circle_monk.py). This
        function does NOT create a box: it takes the Muse Queen and binds her to the
        memory of the given box, to run her on that one. One single
        Muse Queen per box, reused. See the lexicon note in muse.py.

        Cached Muse instance bound to this box's memory. Rebuilt if the
        box's memory instance ever changes (e.g. fell back to global)."""
        cached = self._muse_boxes.get(ctx)
        if cached is not None and getattr(cached, "elder_memory", None) is memory:
            return cached
        try:
            from muse import Muse
            m = Muse(smuggler=self.smuggler, elder_memory=memory)
            self._muse_boxes[ctx] = m
            return m
        except Exception as e:
            logger.error(f"[MUSE] could not build Muse for box [{ctx}]: {e}")
            return self.muse

    async def _load_unprocessed_transcripts(
        self, limit_per_box: int, only_context: Optional[str] = None,
    ) -> dict:
        """Scan every box's sessions/ folder (plus the legacy flat dir) and
        return {circle_context: [(text, session_id, path, priority), ...]},
        at most limit_per_box entries per box — high muse_priority first,
        then oldest first (FIFO). Files are NOT claimed here: the caller
        claims only the boxes it will actually process this run, so deferred
        boxes stay untouched on disk. Each file is read and parsed exactly
        once (the old code re-read every file a second time just to sort by
        priority).

        Boxes with muse_compress_allowed=0 are excluded exactly as before
        (FAIL-CLOSED on any doubt): with box-aware Muse their patterns would
        land in their own DB, but the flag's contract is "never mined by the
        Muse at all" and silently relaxing it is not this patch's call — a
        future muse_private mode can revisit that deliberately.
        """
        groups: dict = {}
        # Sweep stale claims from a crashed run back to .json first.
        self._sweep_stale_claims()

        if not self.monk:
            logger.warning("[MUSE] No CircleMonk available — cannot verify per-box "
                            "compress flags, skipping this cycle (fail-closed)")
            return groups
        try:
            reunions = await self.monk.list_reunions(active_only=False)
        except Exception as e:
            logger.warning(f"[MUSE] Could not load box compress-flags — "
                            f"skipping this cycle (fail-closed): {e}")
            return groups
        excluded_boxes: set = {
            r["reunion_id"] for r in reunions
            if not r.get("muse_compress_allowed", 1)
        }
        if only_context and only_context in excluded_boxes:
            msg = (f"force_muse refused: box [{only_context}] has "
                   f"muse_compress_allowed=0 (private box)")
            logger.warning(f"[MUSE] {msg}")
            if self.mail:
                self.mail.notify("muse_refused", msg)
            return groups

        all_files = sorted(Path(TRANSCRIPT_DIR).glob("*/sessions/*.json"))
        legacy_dir = Path(_LEGACY_TRANSCRIPT_DIR)
        if legacy_dir.is_dir():
            all_files += sorted(legacy_dir.glob("*.json"))

        candidates: list = []   # (ctx, prio_rank, mtime, text, sid, path, prio)
        for f in all_files:
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            ctx = data.get("circle_context") or "default"
            if ctx in excluded_boxes:
                continue
            if only_context and ctx != only_context:
                continue
            prio = data.get("muse_priority", "normal")
            try:
                mtime = f.stat().st_mtime
            except OSError:
                continue
            # POISONED FILE: the try above covers only json.loads, so
            # a turn of unexpected shape (missing key, null value, different
            # legacy format) raised KeyError/AttributeError HERE, outside the
            # try — and the exception left the for, interrupting the scan of
            # ALL the files. The caller catches and logs it, but the broken
            # file stays on disk: at every cycle the Muse died again on the
            # same file, and memory compression stayed stopped
            # FOREVER, silently. Now a malformed turn is skipped and the
            # rest of the file goes through.
            turns = data.get("turns") or []
            if not isinstance(turns, list):
                logger.warning(f"[MUSE] '{f.name}': campo 'turns' di forma inattesa — saltato")
                continue
            text  = "\n\n".join(
                f"[{str(t.get('figure') or '?').upper()}]\n{t.get('output') or ''}"
                for t in turns if isinstance(t, dict)
            )
            if not text.strip():
                continue
            candidates.append((ctx, 0 if prio == "high" else 1, mtime,
                               text, data.get("session_id", f.stem), f, prio))

        candidates.sort(key=lambda c: (c[1], c[2]))   # high first, then oldest
        for ctx, _rank, _mt, text, sid, f, prio in candidates:
            bucket = groups.setdefault(ctx, [])
            if len(bucket) >= limit_per_box:
                continue
            bucket.append((text, sid, f, prio))
        return groups

    def _sweep_stale_claims(self):
        """Return any .musing older than MUSE_CLAIM_STALE_SEC to .json —
        recovers transcripts claimed by a run that crashed mid-flight."""
        cutoff = time.time() - MUSE_CLAIM_STALE_SEC
        try:
            stale = list(Path(TRANSCRIPT_DIR).glob("*/sessions/*.musing"))
            legacy_dir = Path(_LEGACY_TRANSCRIPT_DIR)
            if legacy_dir.is_dir():
                stale += list(legacy_dir.glob("*.musing"))
            for f in stale:
                try:
                    if f.stat().st_mtime < cutoff:
                        f.rename(f.with_suffix(".json"))
                        logger.warning(f"[MUSE] recovered stale claim: {f.name}")
                except Exception:
                    pass
        except Exception:
            pass

    def _claim_transcripts(self, paths: list) -> dict:
        """Atomically claim files for this run: .json → .musing (rename is
        atomic on POSIX). A file another run grabbed first simply fails the
        rename and is skipped. Returns {original_path: claimed_path}."""
        claimed: dict = {}
        for src in paths:
            try:
                src = Path(src)
                dst = src.with_suffix(".musing")
                src.rename(dst)
                claimed[src] = dst
            except Exception:
                pass   # already claimed / already processed — skip
        return claimed

    def _unclaim_transcripts(self, paths: list):
        """Failed run: .musing → .json so the next trigger retries them."""
        for p in paths:
            try:
                p = Path(p)
                if p.suffix == ".musing" and p.exists():
                    p.rename(p.with_suffix(".json"))
            except Exception:
                pass

    def _mark_transcripts_processed(self, paths: list):
        """Successful run: rename the exact claimed files (.musing → .done).
        Paths are the ones _claim_transcripts returned — never re-derived
        from a bare session_id, which can't locate a file once transcripts
        live under per-box subfolders."""
        for src in paths:
            try:
                src = Path(src)
                if src.exists():
                    src.rename(src.with_suffix(".done"))
            except Exception:
                pass

    # ── KING ORDERS ──────────────────────────────────────────────────────────

    @staticmethod
    def _order_manifest_ref(order: dict):
        """Read 'manifest_ref' from a king-order dict, preserving the 3-state
        distinction CircleRequest needs: key absent -> "" (use that circle's
        own default), key explicitly null/false -> None (force off), key a
        string -> use that manifest. A malformed non-string/non-null value is
        treated as "absent" (fail-open to the circle's own default) rather
        than crashing order handling."""
        if "manifest_ref" not in order:
            return ""
        val = order.get("manifest_ref")
        if val is None or val is False:
            return None
        if isinstance(val, str):
            return val
        return ""

    async def _links_tick(self) -> None:
        """One round of the bridge's inbound half (dafare 273, step 3b). Never raises.

        1. The Prince reads what the admitted links published in their slots, and queues the
           circles that open. With no link declared there is no Prince and nothing is read.
        2. THE GARRISON'S PATROL, right after the channel and on purpose: a watch held by a
           cooldown that has expired receives nothing more if its source is silent, and without
           this round its envelopes would wait for the next one to arrive. The release is within
           ONE ROUND OF THE DRAGON, not immediate. It is the PRINCE that patrols, and only the
           routes it admits: the Garrison also holds watches of before the bridge (k1_tower), and
           their queues are not this round's to open or to consume."""
        if self.prince is None:
            return
        for step in (self.prince.relay_inbound, self.prince.patrol):
            try:
                await step()
            except Exception as e:                       # neither raises: a belt
                logger.error(f"[PRINCE] {step.__name__} failed: {e}")

    def _build_prince(self) -> None:
        """The Prince, K2's bridge to the programs it is linked to (dafare 273).

        Built when CIRCLE_LINKS declares a link (circle_links.py), active or not: whether a link is
        active is decided again at every delivery, so a link that is off today is refused by the
        Prince, with the reason in the Tower, instead of being dropped where nobody looks. The
        start says which links are active and why the others are not. With no link declared
        self.prince stays None — no Prince, no mailbox resolved, nothing delivered: the K2 of
        before 20/12. Like every other component it degrades instead of stopping the Dragon.
        """
        self.prince = None
        try:
            import circle_links
            declared = circle_links.declared()
            if not declared:
                logger.info("No links declared (CIRCLE_LINKS): no Prince, nothing is delivered")
                return
            links = circle_links.active()
            spenti = [n for n in declared if n not in links]
            if spenti:
                logger.error("Links declared but NOT active: "
                             + "; ".join(f"{n} ({circle_links.why_off(n)})" for n in spenti))
            from prince import Prince
            self.prince = Prince(monk=self.monk, tower=self.tower, garrison=self.garrison,
                                 session_queue=self.session_queue)
            if links:
                logger.info(f"Prince ready — links: {', '.join(links)}")
            else:
                logger.warning("Prince ready — NO active link: every delivery is refused and archived "
                               "in the Tower until a declared link becomes active")
            self._say_links_state(links)
            # 20/12 (dafare 273, step 3c): what a stop left behind. HERE and only here — the
            # Garrison is loaded, no opening of this process exists yet and the queue of the
            # sessions is empty: a live receipt no queue names is one K2 has finished with. The
            # Prince releases them (it never deletes one), says how many, and archives it in
            # the Tower at its first round. Never raises.
            self.prince.release_at_start()
        except Exception as e:
            self.prince = None
            logger.warning(f"Prince not started (no orders delivered to links): {e}")

    def _say_links_state(self, links) -> None:
        """What the start says about the inbound half, once: for each active link whether its
        envelopes are counted (`circle_king.py link arm`) or bounded by the cooldown and the
        spending caps only; and the queues the Garrison holds that no route of an active link
        feeds. One link whose allowance cannot be read silences neither the others nor the queues.
        A PURE READ: saying the state of a link makes no folder in its slot. Never raises."""
        try:
            import circle_links
            import prince as _prince
        except Exception as e:
            logger.warning(f"Links: the state of the inbound half could not be said: {e}")
            return
        for name in links:
            try:
                root, why = circle_links.write_root(name)
                if why:
                    continue
                armed = _prince.allowance(root, name, create=False)
                if armed is None:
                    logger.info(f"Link '{name}': no allowance armed — its envelopes open circles within "
                                f"the cooldown and the spending caps of the roles only")
                else:
                    logger.info(f"Link '{name}': allowance armed — {armed[0] - armed[1]} envelope(s) left "
                                f"of {armed[0]}")
            except Exception as e:
                logger.warning(f"Link '{name}': its allowance cannot be read ({e}) — the link is not read "
                               f"until it can: an allowance that cannot be counted is not unlimited")
        try:
            for key, held in self.prince.held_without_a_route():
                logger.warning(f"The Garrison holds {held} envelope(s) for '{key}', which no route of an "
                               f"active link feeds: they stay held, not opened and not consumed")
        except Exception as e:
            logger.warning(f"Links: the queues no route feeds could not be said: {e}")

    @staticmethod
    def _vet_order_targets(order: dict):
        """box_targets of a register_box order, validated against COMMAND_SETS.

        The CLI already validates and refuses before sending, but an order can
        also arrive from elsewhere (written by hand, from another component):
        a `targets=banana` went through and produced exactly the case that CLI
        validation wants to avoid — a circle that closes without dispatch
        and no error anywhere. Unknown keys are discarded
        with a warning, valid ones stay: rejecting the whole order for
        a typo in an accessory field would be worse.
        """
        if "box_targets" not in order:
            return None
        from kingdom_manifest import parse_targets
        import circle_links
        asked = parse_targets(order["box_targets"])
        # the kingdoms (COMMAND_SETS) and, since 20/12, the links declared in CIRCLE_LINKS
        known = set(circle_links.known_targets())
        unknown = asked - known
        valid = asked & known
        if unknown:
            logger.warning(
                f"[KING] register_box: bersagli sconosciuti scartati "
                f"({', '.join(sorted(unknown))}) — dichiarati in COMMAND_SETS: "
                f"{', '.join(sorted(known))}")
        if asked and not valid:
            # ALL invalid: PRESERVE, do not zero. Decided, not inherited
            # from the worst case.
            # An order with only unknown targets cannot be a request
            # to REMOVE the permissions: the channel to do so exists, is explicit
            # and unambiguous (`--no-targets`, which sends box_targets=""). So
            # 'targets=k11' instead of 'k1' is always and only a typo — and a
            # typo must not silently destroy a permission that
            # somebody had granted on purpose. Returning "" (the
            # previous behavior) stripped it.
            # It weakens nothing at runtime: the box stays exactly with the
            # permission it had, the two gates stay fail-closed, and the
            # behavior becomes symmetric to that of the missing key —
            # no valid instruction, no touch.
            logger.warning(
                f"[KING] register_box: NESSUN bersaglio valido nell'ordine "
                f"('{order['box_targets']}') — i bersagli attuali della box "
                f"restano invariati. Per toglierli davvero serve "
                f"box_targets='' (CLI: --no-targets).")
            return None
        return ",".join(sorted(valid))

    @staticmethod
    def _order_spins(order: dict) -> int:
        """Read 'spins' from a king-order dict. Missing/malformed -> 1, i.e.
        the behavior as it has always been. Clamping to the valid range is done by
        run_main_circle (the single point, so it also holds for a direct
        Python caller); here it is enough not to blow up the dispatch on a
        non-numeric value that arrived from a JSON."""
        try:
            return int(order.get("spins", 1) or 1)
        except (TypeError, ValueError):
            return 1

    @staticmethod
    def _order_scout_enabled(order: dict):
        """Read 'scout_enabled' from a king-order dict: key absent -> None
        (CircleRequest default, meaning "use the circle method's own default"
        — KID_SCOUT_DEFAULT for a Kid Circle, SUPER_SCOUT_DEFAULT for a Super
        Circle's Phase 2), key present -> that value coerced to bool.
        Meaningful for kid_circle and super_circle orders only —
        elder_circle/training_circle are unconditionally Scout-off with no
        override (see circle.py), main_circle unconditionally on."""
        if "scout_enabled" not in order:
            return None
        return bool(order.get("scout_enabled"))

    async def _handle_king_order(self, order: dict):
        """Process mail orders from the King (note, rule, reflect, circle_session)."""
        otype = (order.get("type") or "").lower()
        import uuid

        if otype == "note":
            text = order.get("text", "")
            logger.info(f"[KING] Note: {text[:80]}")

        elif otype == "main_circle":
            # 18/08 — THE `job` ALIAS WAS HERE (DA_FARE item N). K2 no longer has any
            # producer of `job`: the command and the batch left k2_commands.py and
            # circle_king.py in the same round. The line
            # `payload = order if otype == "main_circle" else order["payload"]`
            # existed only to unwrap the batch's envelope; without the batch
            # the order IS the payload, and the double form is gone.
            payload = order
            subject = payload.get("subject", "")
            if not subject: logger.warning("[KING] main_circle no subject"); return
            req = CircleRequest(session_id=str(uuid.uuid4()), mode="main_circle",
                subject=subject, circle_context=payload.get("circle_context","default"),
                with_pre_research=bool(payload.get("pre_research",False)),
                origin=normalize_origin(order),
                spins=self._order_spins(payload),
                manifest_ref=self._order_manifest_ref(payload),
                consul_narration=bool(payload.get("consul_narration", False)))
            await self.session_queue.put(req)
            logger.info(f"[KING] Main Circle queued: {req.session_id[:8]}")
        elif otype == "kid_circle":
            req = CircleRequest(session_id=str(uuid.uuid4()), mode="kid_circle",
                subject=order.get("subject","Manual Kid Circle"),
                circle_context=order.get("circle_context","kingdom"), origin=normalize_origin(order),
                manifest_ref=self._order_manifest_ref(order),
                scout_enabled=self._order_scout_enabled(order))
            await self.session_queue.put(req)
            logger.info(f"[KING] Kid Circle queued: {req.session_id[:8]}")
        elif otype == "training_circle":
            subject = order.get("subject","")
            if not subject: logger.warning("[KING] training_circle no subject"); return
            req = CircleRequest(session_id=str(uuid.uuid4()), mode="training_circle",
                subject=subject, circle_context=order.get("circle_context","default"),
                origin=normalize_origin(order))
            await self.session_queue.put(req)
            logger.info(f"[KING] Training Circle queued: {req.session_id[:8]}")
        elif otype in ("elder_circle", "analysis_circle"):
            subject = order.get("subject","")
            if not subject: logger.warning("[KING] elder_circle no subject"); return
            content = order.get("content","")
            if order.get("include_kingdom_data") and not content:
                content = await self._build_kingdom_analysis_payload()
            req = CircleRequest(session_id=str(uuid.uuid4()), mode="elder_circle",
                subject=subject, content=content,
                circle_context=order.get("circle_context","default"), origin=normalize_origin(order),
                manifest_ref=self._order_manifest_ref(order))
            await self.session_queue.put(req)
            logger.info(f"[KING] Elder Circle queued: {req.session_id[:8]}")
        elif otype == "recruit_scan":
            # 28/08 (item 114, the King's decision) — the SCAN runs HERE.
            # Before: the Princess queried the providers with her keys,
            # wrote a snapshot to a folder of the Palace, and a second command
            # shipped it as a 'recruit_catalog' order. Three steps to bring
            # a datum to the Kingdom that already holds it.
            # ⚠ The four recruiter keys must ALL be there. With OPENROUTER_API_KEY commented out
            # the scan lost 337 models out of 411 **without raising**: fail-open
            # twice over, and the report looked healthy.
            if self.recruit_catalog_store is None:
                logger.warning("[KING] recruit_scan ricevuto ma store catalogo "
                               "non attivo — scartato")
                return
            from recruiter import Recruiter
            keys = {
                "openrouter": os.getenv("OPENROUTER_API_KEY", ""),
                "mistral":    os.getenv("MISTRAL_API_KEY", ""),
                "deepseek":   os.getenv("DEEPSEEK_API_KEY", ""),
                "cohere":     os.getenv("COHERE_API_KEY", ""),
            }
            # db_path="" — fetch_catalog queries and returns, it does not persist. Persistence
            # belongs to the store, and there is only one: that was the defect
            # of item 121 (a second persistence on the sender side, left over).
            recruiter = Recruiter(db_path="", http_get=self._recruiter_http_get)
            try:
                res = await recruiter.fetch_catalog(keys)
            except Exception as e:
                logger.error(f"[KING] recruit_scan fallito, catalogo NON toccato: {e}")
                return
            finally:
                recruiter.close()
            catalog = res.get("catalog", []) or []
            results = res.get("results", {}) or {}
            # R3 (audit 01/09) — `ok` IS NO LONGER ENOUGH TO SAY "FRESH". A
            # provider may have answered and stopped halfway (Cohere:
            # page cap, or a page_token that cycles). Before, that case
            # arrived here as an indistinguishable `ok: True`, entered `fresh`,
            # and the store REPLACED the whole slice with the truncated list: the
            # diff read the missing ones as `removed`, i.e. a false retirement
            # announcement — the exact signal the recruiter exists to give true.
            # Now the partiality travels in the data (`partial`), and a partial
            # provider stays OUT of `fresh`: the store carries over its complete
            # slice from yesterday, which is the job of the carry-over.
            parziali = sorted(p for p, r in (results or {}).items()
                              if r.get("ok") and r.get("partial"))
            fresh = tuple(sorted(p for p, r in (results or {}).items()
                                 if r.get("ok") and not r.get("partial")))
            falliti = sorted(p for p, r in (results or {}).items() if not r.get("ok"))
            if parziali:
                # The models of a partial provider also leave the incoming catalog:
                # the store already discards the non-fresh on its own (guard M1),
                # but letting them reach it would only yield a warning and the
                # same exclusion — better to say it here, where the why is known.
                catalog = [m for m in catalog if m.get("provider") not in set(parziali)]
                logger.warning(f"[KING] recruit_scan: catalogo PARZIALE da "
                               f"{', '.join(parziali)} — fetta non aggiornata, "
                               f"si riporta la precedente invece di leggerla "
                               f"come ritiri.")
            # TOTAL BLACKOUT GUARD, inherited from the Palace — and here it weighs
            # more than there: there the snapshot was a file the King looked at before
            # shipping it, here it goes straight into the store. Without this line an hour of
            # network down would rotate the current to previous with an empty snapshot,
            # and two such rounds would empty the previous one too.
            # ⚠ The manual brake that disappears with the move is replaced by
            # THIS guard plus the two copies of the store (King, 28/08): a
            # PARTIAL blackout is written all the same, because 'fresh' tells the
            # store which providers to carry over from the previous snapshot.
            if not catalog:
                logger.warning(f"[KING] recruit_scan a vuoto: nessun provider ha "
                               f"risposto. Catalogo NON scritto, la corrente resta "
                               f"intatta. Falliti: {', '.join(falliti) or '-'}")
                return
            self.recruit_catalog_store.store(catalog, source="k2",
                                             fresh_providers=fresh,
                                             scan_ts=time.time())
            logger.info(f"[KING] recruit_scan -> store catalogo ({len(catalog)} "
                        f"modelli, fresh={fresh}, falliti={falliti or '-'})")
        elif otype == "recruit_open":
            # Opens the recruit reunion — item 63 + §7, block 3. Unlike
            # 'recruit_scan' (which only updates the catalog), this order
            # STARTS a circle: it builds the
            # CircleRequest (K2 stages itself, the Inspector reads everything, catalog
            # and wiring are assembled — circle_alchemist.build_recruit_
            # request) and puts it in the queue like any other pro circle. Only one
            # point writes to session_queue: here it is not bypassed
            # by calling run_pro directly.
            if self.recruit_staging is None or self.alchemist is None:
                logger.warning("[KING] recruit_open ricevuto ma K2 non e' "
                               "pronto (staging o alchemist assenti) — scartato")
                return
            from circle_alchemist import build_recruit_request
            req = await build_recruit_request(
                self.alchemist, self.smuggler,
                self.recruit_staging, self.recruit_catalog_store,
                origin=normalize_origin(order))
            await self.session_queue.put(req)
            logger.info(f"[KING] Recruit reunion queued: {req.session_id[:8]}")
        elif otype == "recruit_close":
            # The twin of 'recruit_open', on the other side of the reunion.
            # As there, there is no logic here: the real function in
            # circle_alchemist is called, which is where the data lives.
            sid = (order.get("session_id") or "").strip()
            if not sid:
                logger.warning("[KING] recruit_close senza session_id — scartato")
                return
            # D23 (10/10, plancia): the outcome stayed in K2's log, and the King who
            # had launched the command saw nothing of it. Now every output of
            # the closing also reaches his mailbox, as `session_complete`:
            # the proposed env rows, with the refusals, are the reason for the command.
            if self.recruit_staging is None or self.alchemist is None:
                logger.warning("[KING] recruit_close ricevuto ma K2 non e' "
                               "pronto (staging o alchemist assenti) — scartato")
                if self.mail:
                    self.mail.notify("recruit_close", f"recruit_close {sid}: K2 not ready "
                                     f"(staging or alchemist missing) — discarded.", session_id=sid)
                return
            from circle_alchemist import close_recruit_request, leggi_verdetto_depositato
            verdetto = leggi_verdetto_depositato(sid)
            if not verdetto:
                logger.warning(f"[KING] recruit_close {sid[:8]}: nessun verdetto "
                               f"depositato per questa riunione — niente da chiudere")
                if self.mail:
                    self.mail.notify("recruit_close", f"recruit_close {sid}: no verdict "
                                     f"deposited for this reunion — nothing to close.", session_id=sid)
                return
            testo = await close_recruit_request(
                self.alchemist, self.smuggler, self.recruit_staging,
                self.recruit_catalog_store, sid, verdetto)
            logger.info(f"[KING] recruit_close {sid[:8]} risolto:\n{testo}")
            if self.mail:
                self.mail.notify("recruit_close", testo, session_id=sid)
        elif otype == "super_circle":
            subject = order.get("subject","")
            if not subject: logger.warning("[KING] super_circle no subject"); return
            req = CircleRequest(session_id=str(uuid.uuid4()), mode="super_circle",
                subject=subject, content=order.get("content",""),
                circle_context=order.get("circle_context","default"), origin=normalize_origin(order),
                scout_enabled=self._order_scout_enabled(order))
            await self.session_queue.put(req)
            logger.info(f"[KING] Super Circle queued: {req.session_id[:8]}")
        elif otype == "hermit":
            hfile = order.get("file","")
            if not hfile or not os.path.exists(hfile):
                logger.warning(f"[KING] hermit file not found: {hfile}"); return
            self._spawn_bg(self._run_hermit(order), "hermit.run")
        elif otype == "register_box":
            # King creates a new circle_context (memory box) via circle_king.py box create
            if self.monk:
                try:
                    await self.monk.register_reunion(
                        reunion_id     = order.get("reunion_id",""),
                        # label/profile/memory_db_path: None if the order does NOT
                        # carry the key — the same preserve-on-update rule
                        # as the fields below, extended to the CORE. An OLD
                        # order still in the queue (pre-fix CLI) always carries
                        # all three keys and so keeps its behavior
                        # of back then — the same compatibility choice as
                        # the op-less order treated as 'set'.
                        label          = (order["label"]
                                          if "label" in order else None),
                        profile        = (order["profile"]
                                          if "profile" in order else None),
                        memory_db_path = (order["memory_db_path"]
                                          if "memory_db_path" in order else None),
                        # memory_domains: None unless the order explicitly
                        # includes the key — same preserve-on-update reasoning
                        # as box_prompts/muse_compress_allowed just below. Was
                        # previously never forwarded at all, so every box
                        # (new or updated) silently collapsed to
                        # ["cross_domain"] regardless of what 'box create
                        # --domains' asked for.
                        memory_domains = (
                            order["memory_domains"]
                            if "memory_domains" in order else None
                        ),
                        # box_prompts intentionally omitted (defaults to None
                        # in register_reunion) — creating/updating a box via
                        # this order must never wipe prompts set separately
                        # via 'box prompt set'.
                        # muse_compress_allowed: None unless the order
                        # explicitly includes the key — same reasoning as
                        # box_prompts. A routine box-create/update call (e.g.
                        # just changing the label) must never silently reset
                        # a client's private box back to compress-on.
                        muse_compress_allowed = (
                            bool(order["muse_compress_allowed"])
                            if "muse_compress_allowed" in order else None
                        ),
                        # kid_scout_enabled: None unless the order explicitly
                        # includes the key — same reasoning as
                        # muse_compress_allowed just above. Tri-state value
                        # (-1 inherit env / 0 off / 1 on); register_reunion
                        # validates it. A routine box-create/update (e.g.
                        # just changing the label) must never silently reset
                        # a box's pinned scout policy.
                        kid_scout_enabled = (
                            int(order["kid_scout_enabled"])
                            if "kid_scout_enabled" in order else None
                        ),
                        # grade_pin: None unless the order explicitly includes
                        # the key — same preserve-on-update reasoning as
                        # kid_scout_enabled/muse_compress_allowed above. Pins
                        # (or clears, via '') this box's Smuggler grade; see
                        # circle_smuggler.acomplete's grade_override and
                        # circle.py's Circle.grade_pin. register_reunion
                        # validates it ('' / 'premium' / 'standard'). A
                        # routine box-create/update (e.g. just changing the
                        # label) must never silently clear a box's pin.
                        grade_pin = (
                            str(order["grade_pin"]).strip().lower()
                            if "grade_pin" in order else None
                        ),
                        # box_targets: None if the order does not carry the key —
                        # the same preserve-on-update rule as all the fields
                        # above, and here it counts double: it is a PERMISSION, and a
                        # 'box create NAME --label x' that silently zeroed out a
                        # box's targets would leave its custom circles to close
                        # without a dispatch, with no error
                        # anywhere. The validation against COMMAND_SETS was already
                        # done by the CLI; here the normalization is redone by
                        # register_reunion, because an order can also
                        # arrive from elsewhere.
                        box_targets = self._vet_order_targets(order),
                    )
                    if self.mail:
                        self.mail.notify("box_registered",
                            f"Memory box [{order.get('reunion_id')}] registered")
                except Exception as e:
                    logger.error(f"[KING] register_box failed: {e}")

        elif otype == "set_box_prompts":
            # King edits a box's custom role prompts via circle_king.py box prompt ...
            # Uses set_box_prompts() specifically (not register_reunion) so
            # this can never accidentally touch budget/profile/memory_db_path.
            reunion_id = order.get("reunion_id", "")
            prompts    = order.get("box_prompts")
            role       = order.get("role")
            # ROLE-SCOPED form (preferred), same reason as set_box_files:
            # the order carries the operation and the merge is done by the Dragon, sole
            # owner of the DB. Before, the order carried the WHOLE dictionary,
            # so three commands in a row on three different roles left
            # only one of them.
            if self.monk and reunion_id and role:
                try:
                    op = order.get("op", "set")
                    ok = await self.monk.set_box_prompts_role(
                        reunion_id, role, order.get("text"), op)
                    if ok and self.mail:
                        self.mail.notify("box_prompts_updated",
                            f"Box [{reunion_id}] role '{role}': {op}")
                    elif not ok:
                        logger.warning(f"[KING] set_box_prompts: reunion '{reunion_id}' "
                                       f"not found or invalid text")
                except Exception as e:
                    logger.error(f"[KING] set_box_prompts (role) failed: {e}")
            elif self.monk and reunion_id and isinstance(prompts, dict):
                try:
                    ok = await self.monk.set_box_prompts(reunion_id, prompts)
                    if ok and self.mail:
                        self.mail.notify("box_prompts_updated",
                            f"Box [{reunion_id}] prompts updated: {sorted(prompts.keys())}")
                    elif not ok:
                        logger.warning(f"[KING] set_box_prompts: reunion '{reunion_id}' not found")
                except Exception as e:
                    logger.error(f"[KING] set_box_prompts failed: {e}")
            else:
                logger.warning(f"[KING] set_box_prompts: malformed order (reunion_id/box_prompts missing)")

        elif otype == "set_box_files":
            # The King edits a box's reference files per role via
            # circle_king.py box files ... . It uses set_box_files() on purpose (not
            # register_reunion) so it can never touch by mistake
            # budget/profile/memory_db_path — same choice as set_box_prompts.
            reunion_id = order.get("reunion_id", "")
            bfiles     = order.get("box_files")
            role       = order.get("role")
            # ROLE-SCOPED form (preferred): the merge is done by the Dragon, sole
            # owner of the DB, so there is no lost-update window
            # between two close commands on different roles. The
            # whole-dictionary form is still accepted for 'clear' and for
            # compatibility.
            if self.monk and reunion_id and role:
                try:
                    names = order.get("names") or []
                    # An order without 'op' is treated as 'set': the orders
                    # already in the queue at the time of the update keep
                    # exactly the previous behavior.
                    op = order.get("op", "set")
                    ok = await self.monk.set_box_files_role(reunion_id, role, names, op)
                    if ok and self.mail:
                        self.mail.notify("box_files_updated",
                            f"Box [{reunion_id}] role '{role}': {op} {names or '(none)'}")
                    elif not ok:
                        logger.warning(f"[KING] set_box_files: reunion '{reunion_id}' not found")
                except Exception as e:
                    logger.error(f"[KING] set_box_files (role) failed: {e}")
            elif self.monk and reunion_id and isinstance(bfiles, dict):
                try:
                    ok = await self.monk.set_box_files(reunion_id, bfiles)
                    if ok and self.mail:
                        self.mail.notify("box_files_updated",
                            f"Box [{reunion_id}] reference files updated: {sorted(bfiles.keys())}")
                    elif not ok:
                        logger.warning(f"[KING] set_box_files: reunion '{reunion_id}' not found")
                except Exception as e:
                    logger.error(f"[KING] set_box_files failed: {e}")
            else:
                logger.warning("[KING] set_box_files: malformed order (reunion_id/box_files missing)")

        elif otype == "set_grade":
            # Whole-Circle grade switch (Kid + Elder + Oracle together — see
            # circle_smuggler_setup.py's apply_grade()). Deliberately NOT applied
            # here directly: just recorded as pending. The main loop applies it
            # once self.inflight is empty, so a circle already in progress never
            # has its model swapped mid-session. "grade" here is unrelated to
            # register_box's "profile" field above (memory-box profile) and to
            # the Smuggler's free/paid Tier — three different concepts, kept
            # deliberately separate in naming to avoid confusing them.
            grade = (order.get("grade") or "").strip().lower()
            if grade not in ("premium", "standard"):
                logger.warning(f"[KING] set_grade: grade non valido ({order.get('grade')!r}) — ignorato")
            else:
                self._pending_grade = grade
                logger.info(f"[KING] Grade change queued: -> {grade} "
                            f"(applied once {len(self.inflight)} inflight circle(s) drain)")
                if self.mail:
                    self.mail.notify("grade_queued", f"Grade change to '{grade}' queued")

        elif otype == "force_muse":
            # circle_context was always part of the documented order shape
            # (see circle.py header) but was silently ignored here. None /
            # absent = all boxes, exactly as before.
            ctx = order.get("circle_context") or None
            logger.info(f"[KING] Forced Muse{f' — box [{ctx}]' if ctx else ''}")
            self._spawn_bg(self._run_muse(only_context=ctx), "muse.run")

        elif otype == "prune":
            # circle_king.py's 'prune' command — on-demand Librarian run
            # instead of waiting for the periodic trigger. Fire-and-forget,
            # same shape as force_muse just above.
            if self.librarian is not None:
                logger.info("[KING] Potatura forzata dal Re")
                self._spawn_bg(self.librarian.run(), "librarian.run")
            else:
                logger.warning("[KING] prune: Librarian non disponibile (KINGDOM2_LIBRARIAN=0?)")

        elif otype == "reload_manifest":
            # Same idea as the "reload" of Pet/Princess: a command file has changed on
            # disk (new command, new argument) and the shared registry must see it without
            # restarting the Dragon. `reload_all()` reloads EVERY COMMAND_SETS module already
            # imported and then invalidates the registry. (Until 31/10 the Prince did it, with
            # the same call.) Fail-open: a file with a syntax error leaves the old module in
            # memory, and the King is told.
            try:
                from kingdom_manifest import SHARED as _SHARED
                import circle_links
                reloaded = _SHARED.reload_all() + circle_links.reload_all()
                logger.info(f"[KING] command set ricaricati: {', '.join(reloaded) or '(nessuno)'}")
                ok = True
            except Exception as e:
                logger.error(f"[KING] reload_manifest fallito, manifest INVARIATO: {e}")
                ok = False
            if self.mail:
                self.mail.notify(
                    "manifest_reloaded" if ok else "manifest_reload_failed",
                    "command set ricaricati" if ok else "reload fallito, manifest invariato",
                )
        elif order:
            # THE BRANCH THAT WAS MISSING, discovered by removing the `job` alias.
            # Until 18/08 an unhandled type fell to the bottom of the elif chain and
            # left WITHOUT A SINGLE LINE: no error, no log, the order
            # vanished. With `job` still wired the most likely case (a job
            # without subject) at least logs; with the alias removed, the same order
            # became mute — i.e. the removal OPENED a silent hole, and
            # it is closed here rather than later (item 103: every branch that degrades
            # silently is a place where a new defect lives forever).
            #
            # `elif order:` and NOT `else:`, and NOT `elif otype:`.
            #
            # Not `else:`: an empty order (`{}`) with a bare else would have
            # printed a warning on every idle round. A guardian that always
            # shouts is no longer read.
            #
            # NOT `elif otype:` EITHER — and it is the fix from an audit of
            # 18/08, a few hours later. `otype` is `(order.get("type") or
            # "").lower()`: an order with the field MISSING or with the KEY
            # misspelled (`"tyoe"`) gives `otype == ""`, falsy, and skipped
            # this branch too. That is, the branch closed the hole for the unknown type
            # and left it open for the missing type — which is
            # the more likely of the two, because a JSON file written by
            # hand in the inbox gets the key wrong before the value.
            #
            # `order` instead separates the two cases by construction: `{}` from the gate
            # stays mute, and every REAL order speaks — those from the mail
            # always carry at least `_file` (circle_royal_mail:104), so
            # they are always truthy and the log can say WHICH FILE to look at.
            logger.warning(
                f"[KING] ordine ignorato: tipo {otype[:40]!r} sconosciuto o "
                f"assente (file={order.get('_file', '?')})")

    async def _get_memory_box(self, circle_context: str):
        """
        Return the WisdomMemory instance for this context's memory box.
        Each circle_context can have its own isolated elder_wisdom DB file.
        Connections are cached — opened once, reused across concurrent sessions.

        Empty memory_db_path in monk → returns self.memory (global default).
        Non-empty path → opens/caches a dedicated WisdomMemory for that box.
        """
        if circle_context in self._memory_boxes:
            return self._memory_boxes[circle_context]

        db_path = ""
        if self.monk and hasattr(self.monk, "get_memory_db_path"):
            try:
                db_path = await self.monk.get_memory_db_path(circle_context)
            except Exception:
                pass

        if not db_path:
            return self.memory   # global default box

        # Resolve relative paths against project root
        import pathlib
        resolved = str(pathlib.Path(db_path).expanduser())
        os.makedirs(os.path.dirname(resolved) or ".", exist_ok=True)

        try:
            from elder_memory import WisdomMemory
            box = WisdomMemory(resolved)
            self._memory_boxes[circle_context] = box
            logger.info(f"[MEMORY BOX] Opened: [{circle_context}] -> {resolved}")
            return box
        except Exception as e:
            logger.warning(f"[MEMORY BOX] Could not open {resolved}: {e} — using global")
            return self.memory

    async def _build_kingdom_analysis_payload(self) -> str:
        """
        K2's own on-demand kingdom-health snapshot (Alchemist + Monk stats).
        It does not read K1 data: until 31/10 K1's data arrived through the Pyramid as typed
        envelopes (the Prince opened a dedicated circle per kind); since the detachment nothing
        arrives from K1.
        """
        parts = []
        if self.alchemist:
            try:
                parts.append("=== ALCHEMIST ===")
                parts.append(await self.alchemist.generate_cost_report())
            except Exception as e: parts.append(f"[Alchemist: {e}]")
        if self.monk and hasattr(self.monk, "session_stats"):
            try:
                parts.append("=== MONK ===")
                parts.append(await self.monk.session_stats(days=7.0))
            except Exception as e: parts.append(f"[Monk: {e}]")
        return "\n\n".join(parts) if parts else "No kingdom data."

    async def _run_hermit(self, order: dict):
        try:
            ctx = order.get("circle_context", "default")
            # Enforce the box's hermit_allowed policy — the column existed in
            # the reunion registry from day one but nothing ever checked it.
            if self.monk:
                try:
                    reunion = await self.monk.get_reunion(ctx)
                    if reunion and not reunion.get("hermit_allowed", 1):
                        msg = f"Hermit refused: box [{ctx}] has hermit_allowed=0"
                        logger.warning(f"[HERMIT] {msg}")
                        if self.mail:
                            self.mail.notify("hermit_refused", msg)
                        return
                except Exception as e:
                    logger.warning(f"[HERMIT] hermit_allowed check failed (continuing): {e}")
            # Route to THIS box's memory (same fix as the box-aware Muse):
            # a hermit feed for [research] must land in elder/research.db, not
            # the global DB the research box never reads.
            memory = await self._get_memory_box(ctx)
            from hermit import run_hermit_muse, apply_hermit_to_memory
            hs = await run_hermit_muse(smug=self.smuggler, elder_memory=memory,
                filepath=order["file"], source_name=order.get("name","hermit"),
                domain_hint=order.get("domain","cross_domain"),
                reunion_id=ctx)
            if not hs.error and memory:
                hs = await apply_hermit_to_memory(hs, memory)
            if self.mail:
                self.mail.notify("hermit_complete", f"+{hs.entries_added} from {order['file']}")
            logger.info(f"[HERMIT] {hs.summary()}")
        except Exception as e:
            logger.error(f"[HERMIT] {e}", exc_info=True)

    # ── ADMISSION TICK ────────────────────────────────────────────────────────

    async def _admission_tick(self):
        """
        Poll Royal Mail for new King/Princess session orders.
        K2 admission model: orders arrive via Royal Mail (circle_king.py CLI).
        """
        # Primary: Royal Mail (circle_king.py writes here)
        if self.mail:
            try:
                orders = self.mail.pending_orders()
                for order in orders[:5]:
                    await self._handle_king_order(order)
            except Exception as e:
                logger.warning(f"[ADMISSION] Mail poll failed: {e}")

    # ── HEARTBEAT ─────────────────────────────────────────────────────────────

    async def _heartbeat_loop(self):
        while not self.shutdown.is_set():
            try:
                await asyncio.sleep(HEARTBEAT_SEC)
            except asyncio.CancelledError:
                break
            if not HEARTBEAT_FILE:
                continue
            try:
                payload = json.dumps({
                    "ts": time.time(), "cycle": self.cycle,
                    "inflight": len(self.inflight),
                    "sessions": self.sessions_completed,
                })
                d   = os.path.dirname(HEARTBEAT_FILE) or "."
                fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
                with os.fdopen(fd, "w") as f:
                    f.write(payload)
                os.replace(tmp, HEARTBEAT_FILE)
            except Exception as e:
                logger.warning(f"Heartbeat write failed: {e}")

    # ── MAIN LOOP ─────────────────────────────────────────────────────────────

    def _install_signals(self):
        # Here we need the loop OBJECT (`add_signal_handler`), not the time, and the
        # caller is `run()`: always inside a live loop. `get_event_loop()`
        # is deprecated and removed in 3.14 — DA_FARE 75.
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.shutdown.set)
            except (NotImplementedError, RuntimeError):
                pass

    async def run(self):
        await self.build()
        self._install_signals()
        loop  = asyncio.get_running_loop()   # DA_FARE 75 — inside run(), live loop by construction
        start = loop.time()

        if HEARTBEAT_FILE:
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

        logger.info("=" * 72)
        logger.info(f"⚗️  KINGDOM 2 AWAKE  (max_concurrent={MAX_CONCURRENT}, "
                    f"muse_batch={MUSE_BATCH}, "
                    f"muse={'box-aware' if MUSE_BOX_AWARE else 'global'} "
                    f"(max {MUSE_MAX_BOXES_PER_RUN} box/run), "
                    f"k1_bridge=off)")
        logger.info("=" * 72)

        while not self.shutdown.is_set():
            try:
                # DA_FARE 116 — REMOVED `now = loop.time()`, which nobody read.
                # `pyflakes` flagged it ("local variable 'now' is assigned to
                # but never used"), so it was already visible and nobody
                # was looking at it.
                # ⚖️ The question that was worth the line: leftover of a removed cadence,
                # or remnant of a cadence NEVER FINISHED? The second would have meant
                # closing a piece of work without noticing. In K2 EVERY cadence
                # owns its own clock and does not pass through here: the Garrison
                # takes its own inside `patrol()` (circle_garrison.py:755), the
                # Muse counts sessions and not seconds, `RUN_SECONDS` measures
                # from `start` (:2590). The consumer this line would have served does not exist,
                # and no half-built one is left.
                # 📏 `loop` instead is still NEEDED (`start`, `RUN_SECONDS`): the
                # count of item 75 stops before this point.

                # 0) King's orders from mail
                if self.mail:
                    for order in self.mail.pending_orders():
                        await self._handle_king_order(order)

                # 0b) Admission (Royal Mail)
                await self._admission_tick()

                # 1) 20/12 (dafare 273, step 3b): what the LINKED PROGRAMS left, and the
                #    Garrison's patrol. Until 31/10 this step read K1's envelopes; it never
                #    will again (prince.py).
                await self._links_tick()

                # 1b) GRADE SWITCH — apply a queued set_grade order, but only once
                # every inflight circle has finished. While a change is pending and
                # circles are still running, deliberately DON'T pull new sessions
                # this tick (falls through to the idle sleep below) — new circles
                # wait rather than start on a grade that's about to change under
                # them. Slower, never wrong: matches "the system slows down, no hurry, no
                # error" from this session's design discussion.
                if self._pending_grade is not None:
                    if self.inflight:
                        logger.info(
                            f"⏳ Grade change to '{self._pending_grade}' waiting on "
                            f"{len(self.inflight)} inflight circle(s) — holding new sessions"
                        )
                        await asyncio.sleep(IDLE_POLL)
                        continue
                    from circle_smuggler_setup import apply_grade
                    grade = self._pending_grade
                    try:
                        changed = apply_grade(self.smuggler, grade)
                        self._pending_grade = None
                        logger.info(f"⚙️  Grade applied: {grade} — {len(changed)} role(s) changed")
                        if self.mail:
                            self.mail.notify("grade_applied", f"Grade now '{grade}'",
                                              changed_roles=list(changed.keys()))
                    except (ValueError, RuntimeError) as e:
                        # Atomic and all-or-nothing by design (see apply_grade's
                        # docstring) — kid/elder/oracle are untouched. Drop the
                        # pending request rather than retry-loop forever on a
                        # grade that isn't actually configured.
                        self._pending_grade = None
                        logger.error(f"⚠️  Grade change to '{grade}' FAILED, nothing changed: {e}")
                        if self.mail:
                            self.mail.notify("grade_failed", f"Grade change to '{grade}' failed: {e}")

                # 2) Pull next session request
                try:
                    req = self.session_queue.get_nowait()
                except asyncio.QueueEmpty:
                    if not self._standby:
                        self._standby = True
                        logger.info("⏸  Kingdom 2 standing by — waiting for sessions")
                        if self.mail:
                            # unique=True: purges any prior 'standby' notice before writing
                            # this one, same rolling-status mechanism K1's dragon.py already
                            # uses at its own standby call site (royal_mail.notify supports
                            # it; circle_royal_mail.notify carries the identical mechanism —
                            # this call site was simply never passing the flag).
                            self.mail.notify("standby", "Kingdom 2 idle, queue empty", unique=True)
                    # A full Muse batch must not sit on disk just because no
                    # NEW session arrives: the counter is incremented on
                    # session COMPLETION (background task), but the trigger
                    # used to be checked only on the next dispatch.
                    await self._maybe_run_muse()
                    await asyncio.sleep(IDLE_POLL)
                    continue

                if self._standby:
                    logger.info("⚔️  Session received — Kingdom 2 active")
                    self._standby = False

                # 5) Dispatch (backpressure via semaphore)
                await self.sem.acquire()
                self._spawn_session(req)
                self.cycle += 1

                # 6) Muse batch trigger
                await self._maybe_run_muse()

                # 7) Test stop conditions
                if MAX_CYCLES and self.cycle >= MAX_CYCLES:
                    logger.info(f"MAX_CYCLES={MAX_CYCLES} reached — stopping")
                    break
                if RUN_SECONDS and (loop.time() - start) >= RUN_SECONDS:
                    logger.info(f"RUN_SECONDS={RUN_SECONDS} reached — stopping")
                    break

                await asyncio.sleep(0)  # yield

            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Main loop error: {e}", exc_info=True)
                await asyncio.sleep(IDLE_POLL)

        await self._graceful_stop()

    # ── GRACEFUL STOP ─────────────────────────────────────────────────────────

    async def _graceful_stop(self):
        logger.info("🛑 Kingdom 2 shutting down — draining inflight sessions...")
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
        if self.inflight:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*list(self.inflight), return_exceptions=True),
                    timeout=60.0
                )
            except asyncio.TimeoutError:
                logger.warning("Shutdown timeout — cancelling remaining sessions")
                for t in list(self.inflight):
                    t.cancel()
        for box_name, box_mem in list(self._memory_boxes.items()):
            try: box_mem.close()
            except Exception: pass
        self._memory_boxes.clear()
        if self.alchemist:
            try: self.alchemist.close()
            except Exception: pass
        if self.memory:
            try: self.memory.close()
            except Exception: pass
        if self.scholar:
            try: await self.scholar.stop()
            except Exception: pass
        if self.monk and hasattr(self.monk, "close"):
            self.monk.close()
        logger.info("⚗️  KINGDOM 2 DORMANT — state on disk, ready to restart")


if __name__ == "__main__":
    try:
        asyncio.run(CircleDragon().run())
    except KeyboardInterrupt:
        pass
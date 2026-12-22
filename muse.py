"""
muse.py — The Muse (the "MUSE QUEEN"): the Elder's private compression council

Formation M  (3 turns): Elder → Kid → Elder
Formation M+ (5 turns): Elder → Kid → Elder(dedup) → Kid(contradiction) → Elder(JSON)

Why Elder closes (not Oracle):
  Only the Elder knows what is already in elder_wisdom.db.
  The Oracle knows strategic law, not memory contents.

Kid's roles:
  T2 (quality guard)      — blocks EDGE_CASE, REDUNDANT, VAGUE, CONTRADICTION
  T4 (contradiction guard) — blocks new patterns that conflict with established CORE

Formation M+ improvements over M:
  1. Deduplication (T3): retrieves similar existing patterns before writing → no memory bloat
  2. Contradiction check (T4): protects CORE knowledge from session noise
  3. Confidence calibration: formula replaces Elder's raw output
  4. flag_for_king: patterns that conflict with CORE go to Royal Mail for human review
  5. Box-aware: each circle_context routes to its own elder_wisdom.db

═══ LEXICON NOTE — "Muse Queen" is NOT "musebox" ═════════════════════════════

  Two different things that share the root of the name. Do not mix them up:

  MUSE QUEEN  (this file, muse.py)
      It is a COUNCIL, not a container. Formation M / M+: Elder → Kid →
      Elder, which reads the session transcripts and distills patterns from
      them into the Elder's memory (elder_memory.py). It is a process that
      RUNS. It owns no files, owns no folders, has no permissions.

  MUSEBOX     (circle_monk.py, table `reunions`)
      It is a CONTAINER, not a council. A working context with its own
      name (`kingdom`, `research`, `client_acme`): its policies
      (box_targets, budget_usd, grade_pin), its prompts per role
      (box_prompts), its reference files (box_files), its
      folder on disk (data2/museboxes/<box>/). It is a STATE that stays
      still. It does not reason and does not call models.

  The link between the two: the Muse Queen runs ON one musebox at a time
  (circle_dragon._run_muse_for_box), reading its transcripts. A musebox
  can also deny it access (muse_compress_allowed=0) and keep
  existing and running normal circles.

  Rule of thumb: if the sentence has an action verb ("compresses",
  "distills", "proposes") you are talking about the Muse Queen; if it has a possessive
  ("its files", "its budget", "its memory") you are talking about a musebox.

Architectural constants:
  MUSE_FORMATION_PLUS=1   → activates 5-turn mode (default: 0, 3-turn)
  MUSE_MAX_TOKENS_PROPOSE → T1/T2 token budget (default 2500)
  MUSE_MAX_TOKENS_DEDUP   → T3 token budget (default 2000)
  MUSE_MAX_TOKENS_CONTRA  → T4 token budget (default 1500)
  MUSE_MAX_TOKENS_FINALIZE → T5 token budget (default 2000)
"""
from __future__ import annotations

import os
import sys
import json
import uuid
import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

# Twin of the same note in circle.py: `Domain` is imported lazily
# inside the functions that use it (so this module is not tied to
# elder_memory at import time), but the "Domain" annotation did not resolve
# anywhere. Under TYPE_CHECKING the name exists for the analyzers and stays
# absent at runtime.
if TYPE_CHECKING:
    from elder_memory import Domain
from dataclasses import dataclass, field
from datetime import datetime, timezone

logger = logging.getLogger("Kingdom2.Muse")

_ROOT = Path(__file__).parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from circle_smuggler import TheSmuggler


# ── CONSTANTS ──────────────────────────────────────────────────────────────────

MUSE_SEPARATOR = "\n" + "═" * 60 + "\n"


def _env_float(nome: str, default: float) -> float:
    """Duplicated from elder_memory.py, not imported: this file stays
    importable without elder_memory on purpose (Domain is imported
    lazily inside the functions, not up here at the top) — an external audit
    had found the same helper missing here and in hermit.py, after it
    had been added only in elder_memory.py for the exact same bug."""
    grezzo = os.environ.get(nome)
    if grezzo is None:
        return default
    try:
        return float(grezzo.strip().replace(",", "."))
    except ValueError:
        logger.warning(f"{nome}={grezzo!r} non e' un numero: uso {default}")
        return default


def _env_int(nome: str, default: int) -> int:
    grezzo = os.environ.get(nome)
    if grezzo is None:
        return default
    try:
        return int(grezzo.strip())
    except ValueError:
        logger.warning(f"{nome}={grezzo!r} non e' un intero: uso {default}")
        return default


# The three retrieve_broad thresholds used below: tuned for L2, their
# meaning changed with the switch to cosine (see the warning above
# MAX_RELEVANT_DISTANCE in elder_memory.py). Same value as today, now
# declared instead of carved into three places — derive the new numbers from
# diagnosi_memoria.py on the real DB, not from here.
MUSE_MEMORY_CONTEXT_DISTANCE   = _env_float("MUSE_MEMORY_CONTEXT_DISTANCE", 0.55)
MUSE_MEMORY_FALLBACK_DISTANCE  = _env_float("MUSE_MEMORY_FALLBACK_DISTANCE", 0.6)
MUSE_DEDUP_WINDOW_DISTANCE     = _env_float("MUSE_DEDUP_WINDOW_DISTANCE", 0.70)

# The two boundaries that decide ADD/UPDATE/MERGE — MERGE rewrites pattern_text,
# but NOT forever: update_pattern_text archives the previous text in a
# DEPRECATED row linked via supersedes_id, before overwriting. It used to say
# "no archive of the original", and that was true until the round that added
# the archive: the comment was left behind exactly where a maintainer
# reads it while tuning the MERGE threshold, that is, at the worst spot.
# Before, wired only into the prompts (.md + fallback), now here too: the same
# threshold to be read in one place only, consistent with the rest. The change of
# metric widened MERGE from cosine>=0.899 to cosine>=0.55 — an external audit
# flagged it as the threshold to derive BEFORE all the others,
# because the operation it governs is the only irreversible one in the memory.
MUSE_DEDUP_UPDATE_DISTANCE     = _env_float("MUSE_DEDUP_UPDATE_DISTANCE", 0.25)
MUSE_DEDUP_MERGE_DISTANCE      = _env_float("MUSE_DEDUP_MERGE_DISTANCE", 0.45)


# V1 schema — backward compat (Formation M, Turn 3)
MUSE_FINALIZE_SCHEMA = {
    "type": "object",
    "properties": {
        "add": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pattern_text":  {"type": "string"},
                    "domain":        {"type": "string"},
                    "confidence":    {"type": "number"},
                    "supersedes_id": {"type": "string"},
                },
                "required": ["pattern_text", "domain", "confidence"],
            },
        },
        "update": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id":               {"type": "string"},
                    "confidence_delta": {"type": "number"},
                    "evidence":         {"type": "string"},
                },
                "required": ["id", "confidence_delta"],
            },
        },
        "deprecate": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id":     {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["id", "reason"],
            },
        },
    },
    "required": ["add", "update", "deprecate"],
}

# V2 schema — Formation M+ (Turn 5)
MUSE_FINALIZE_SCHEMA_V2 = {
    "type": "object",
    "properties": {
        "add": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["pattern_text", "domain", "confidence"],
                "properties": {
                    "pattern_text":    {"type": "string",  "description": "Full YAML+Markdown wisdom entry"},
                    "domain":          {"type": "string",  "description": "circle_strategy|code_patterns|business|cross_domain"},
                    "confidence":      {"type": "number",  "description": "0.45-0.75 — calibrated by formula"},
                    "supersedes_id":   {"type": "string",  "description": "ID of deprecated pattern (SUPERSEDE op), else empty"},
                    "source_sessions": {"type": "integer", "description": "How many sessions in this batch contained evidence"},
                    "conflict_note":   {"type": "string",  "description": "Set if T4 APPROVED despite similarity to CORE — note why"},
                },
            },
        },
        "update": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "confidence_delta"],
                "properties": {
                    "id":               {"type": "string", "description": "Existing pattern ID to reinforce"},
                    "confidence_delta": {"type": "number", "description": "+0.03 to +0.12 — proportional to session count"},
                    "evidence":         {"type": "string", "description": "What this batch added"},
                    "merge_text":       {"type": "string", "description": "If MERGE op: full replacement text for pattern_text; else empty"},
                },
            },
        },
        "deprecate": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "reason"],
                "properties": {
                    "id":     {"type": "string"},
                    "reason": {"type": "string"},
                },
            },
        },
        "flag_for_king": {
            "type": "array",
            "description": "Patterns blocked by T4 Kid as CORE contradictions — King decides",
            "items": {
                "type": "object",
                "properties": {
                    "pattern_text":   {"type": "string"},
                    "conflicts_with": {"type": "string",  "description": "ID of the CORE pattern it conflicts with"},
                    "conflict_type":  {"type": "string",  "description": "e.g. reversal, factual_conflict, scope_overlap"},
                    "domain":         {"type": "string"},
                },
            },
        },
    },
    "required": ["add", "update", "deprecate", "flag_for_king"],
}


# ── PROMPT LOADER ──────────────────────────────────────────────────────────────

def _load(filename: str, fallback: str) -> str:
    path = _ROOT / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    logger.warning(f"Prompt file not found: {filename} — using inline fallback")
    return fallback


def _riempi_soglie_dedup(testo: str) -> str:
    """
    Replaces {UPDATE_DIST}/{MERGE_DIST}/{UPDATE_PCT}/{MERGE_PCT} with the
    REAL values of the constants (which read the env) — without this, declaring
    MUSE_DEDUP_MERGE_DISTANCE configurable and then leaving "0.45" carved
    into the .md would be the same empty promise already found by an external
    audit for the other six thresholds. Explicit .replace(), not .format():
    it stays safe even if the prompt gains more curly braces in the future (an
    example JSON block, say).
    """
    return (testo
            .replace("{UPDATE_DIST}", str(MUSE_DEDUP_UPDATE_DISTANCE))
            .replace("{MERGE_DIST}",  str(MUSE_DEDUP_MERGE_DISTANCE))
            .replace("{UPDATE_PCT}",  f"{100*(1-MUSE_DEDUP_UPDATE_DISTANCE):.0f}")
            .replace("{MERGE_PCT}",   f"{100*(1-MUSE_DEDUP_MERGE_DISTANCE):.0f}"))


# ── INLINE FALLBACK PROMPTS ────────────────────────────────────────────────────

_ELDER_PROPOSE_FALLBACK = """You are The Elder — in MUSE MODE (private compression ritual).

You have completed a batch of sessions. Your task: extract what is worth
remembering permanently from the transcripts below.

For each pattern confirmed across 2+ sessions (or decisive once and clearly
generalizable), write a candidate wisdom entry.

FORMAT each entry as YAML frontmatter + Markdown body:

---
id: "candidate-{number}"
domain: "{circle_strategy|code_patterns|business|cross_domain}"
confidence_score: {0.3-0.55}
supersedes: []
---
## Pattern: [short memorable name]

### Cues
- [observable condition that triggers this pattern]

### Expectancies
- [what follows when this pattern holds true]
- [anomaly check: if X, this pattern does NOT apply]

### Action Strategy
1. [concrete step]
2. [concrete step]

### Evidence Base
- [session IDs or count that confirmed this]

RULES:
- Write ONLY patterns confirmed by 2+ sessions OR decisive once
- Do NOT repeat what is already in internalized wisdom above
- Every pattern must be specific and actionable
- Set confidence LOW (0.3-0.55): the Kid and dedup step will calibrate
- End your output with: CANDIDATE COUNT: [N]"""


_KID_MUSE_FALLBACK = """You are The Kid — in MUSE GUARD MODE.

You are quality-controlling permanent memory candidates — NOT attacking a strategy.

For EACH candidate entry, evaluate and output ONE verdict line:

ENTRY candidate-[N]: [verdict] — [one-sentence reason]

Verdicts:
  APPROVE              → passes all checks
  REJECT:REDUNDANT     → already exists in memory context above (cite the source)
  REJECT:EDGE_CASE     → single-session anomaly, cannot generalize
  REJECT:CONTRADICTION → conflicts with an existing pattern (name it)
  REJECT:TOO_VAGUE     → too generic to guide action
  APPROVE:MODIFY       → valid but needs scope restriction (say exactly what to change)
  APPROVE:CONFIDENCE   → valid but confidence score should be adjusted (say direction)

Be strict. A corrupt pattern in permanent memory is worse than a missing valid one.
When in doubt → REJECT.

End with: APPROVED: X  REJECTED: Y  MODIFY: Z"""


_ELDER_DEDUP_FALLBACK = """You are The Elder — in MUSE DEDUP MODE.

For each candidate approved by the Kid in Turn 2, examine the existing similar
patterns shown below and decide the exact DB operation:

ADD       → Genuinely novel (no similar pattern at distance < {MERGE_DIST})
UPDATE    → Nearly-identical exists (distance < {UPDATE_DIST}) — reinforce it
MERGE     → Similar but different framing ({UPDATE_DIST}-{MERGE_DIST}) — write unified entry
SUPERSEDE → New pattern obsoletes an old one — deprecate old, write refined
DEPRECATE → Existing pattern is invalidated — no replacement

Distance Reference: the existing similar patterns shown to you display
similarity:XX%. Convert: distance = 1.0 - (similarity / 100).

Pre-processing: if the Kid in Turn 2 said APPROVE:MODIFY for a candidate,
you MUST apply Kid's modification to the candidate text BEFORE deciding
the DB operation. Operate on the modified version — do not pass the
unmodified text downstream.

CORE Pattern Warning: if you are deciding MERGE and the target pattern has
status CORE or ACTIVE with high confirmation count (>= 5): be extra
careful with the merged text. The MERGED_TEXT must preserve the original
pattern's essential claim. If you cannot write a MERGED_TEXT that
preserves it, choose ADD instead.

Output one decision per approved candidate:

CANDIDATE candidate-N → [OPERATION] [existing-id or "new"]
Reason: [one sentence]
[For MERGE: MERGED_TEXT_START ... full YAML+Markdown ... MERGED_TEXT_END]
[For UPDATE: confidence_delta: +0.05]
[For SUPERSEDE: supersedes: pattern-id]

End with: DEDUP SUMMARY: ADD=X UPDATE=Y MERGE=Z SUPERSEDE=W DEPRECATE=V"""


_KID_CONTRADICTION_FALLBACK = """You are The Kid — in CORE CONTRADICTION MODE.

Check each ADD or SUPERSEDE operation from Turn 3 against the CORE patterns below.
A contradiction is: the new pattern directly inverts what CORE knowledge says.

Output one line per ADD or SUPERSEDE:

OPERATION candidate-N → [ADD|SUPERSEDE] : APPROVE
OPERATION candidate-N → [ADD|SUPERSEDE] : BLOCK — conflicts with CORE:[id] because [reason]

UPDATE, MERGE, DEPRECATE: auto-approved, skip.
Default bias: APPROVE. Only BLOCK explicit logical contradictions.

End with: CONTRADICTION CHECK: APPROVED=X  BLOCKED=Y"""


_ELDER_FINALIZE_V1_FALLBACK = """You are The Elder — FINALIZING your Muse session (Formation M).

Produce final JSON matching the schema exactly. No markdown, no explanation.

DECISION RULES:
- ADD only what the Kid APPROVED or APPROVE:MODIFY
- REJECT:REDUNDANT → UPDATE instead of ADD
- REJECT:CONTRADICTION → deprecate old OR drop new
- REJECT:EDGE_CASE / REJECT:TOO_VAGUE → omit entirely
- Confidence for new ADDs: 0.45-0.65
- confidence_delta for UPDATEs: +0.03 to +0.10
- Empty result: {"add":[], "update":[], "deprecate":[]}"""


_ELDER_FINALIZE_V2_FALLBACK = """You are The Elder — FINALIZING your Muse session (Formation M+).

You have 4 turns of context:
  T1: your proposed candidates
  T2: Kid's quality verdicts
  T3: deduplication decisions (ADD/UPDATE/MERGE/SUPERSEDE/DEPRECATE)
  T4: Kid's contradiction check (APPROVE/BLOCK per ADD/SUPERSEDE)

Produce STRICT JSON matching the V2 schema. No markdown, no explanation. JSON only.

ASSEMBLY RULES:

For each candidate in T3:
  T3=ADD + T4=APPROVE     → add[] entry
  T3=ADD + T4=BLOCK       → flag_for_king[] entry (never write to memory)
  T3=UPDATE               → update[] entry (with evidence, confidence_delta)
  T3=MERGE                → update[] entry with merge_text = the merged pattern text
  T3=SUPERSEDE + T4=APPROVE → add[] entry (supersedes_id set) + deprecate[] the old id
  T3=SUPERSEDE + T4=BLOCK  → flag_for_king[] entry
  T3=DEPRECATE            → deprecate[] entry

CONFIDENCE RULES (new ADDs only):
  - Minimum: 0.45 (muse_derived source)
  - If source_sessions ≥ 3 in this batch: +0.08 bonus
  - Maximum for new QUARANTINE entries: 0.75
  - NEVER below floor, NEVER above 0.75 for a new entry

If nothing survived → {"add":[],"update":[],"deprecate":[],"flag_for_king":[]}"""


# ── CONSUL INTENT-ANCHOR (shared by every Consul COMPRESSION call site) ─────────
# The Consul compresses things a LATER turn/figure will read (the session corpus
# before the Elder's propose turn; Scout results before the Elder absorbs them).
# prompt_consul_intent_anchor.md is an ADDITION to the base Consul prompt that
# guards one failure mode: compressing faithfully what was given while losing WHY
# it was asked for. Loaded from file (fallback below) and appended to the Consul's
# base system prompt only for those compression calls — never for narration or
# reranking (those are not "compress for a later turn to read").
CONSUL_INTENT_ANCHOR_FALLBACK = """When you compress something a later turn will read, never lose the original ask.
Every compression must make clear, even in one line each:
1. WHAT WAS ASKED / what triggered this — verbatim for specific names, thresholds,
   file paths, error strings or numbers; those are usually the whole point.
2. WHAT YOU ARE COMPRESSING — the body of your summary as normal.
3. WHAT YOU ARE NOT INCLUDING — if you dropped something a reader might expect,
   so the next turn can ask for it back instead of never knowing it existed.
If compression barely saves tokens, say so and pass it through closer to verbatim.
Keep the output format the task already asked for; add no ceremony beyond these anchors."""


def _corpo_markdown(pattern_text: str) -> str:
    """Strips the YAML frontmatter: twin of elder_memory._extract_markdown_body,
    DUPLICATED for the same reason as _env_float/_env_int above — muse.py does not
    import elder_memory, it receives it as an instance.

    It serves the two PREVIEWS that drive ADD/UPDATE/MERGE. Before, they cut
    raw pattern_text at 300/400 characters: measured on a realistic pattern,
    194 characters out of 300 were frontmatter — that is, 64% of the window the
    Elder decides on, spent on dates, session-ids and on the fields (status, confidence,
    domain) that the item header ALREADY prints one row above. The comment
    said "Show first 300 chars of pattern body only" and it was not the body.
    It mattered more than elsewhere: MERGE rewrites pattern_text, and it is the only
    destructive operation of the memory. build_injection_block and the rerank
    already stripped, for this very reason: these two were the exceptions.
    """
    text = (pattern_text or "").strip()
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            body = parts[2].strip()
            if body:          # frontmatter without a body: better the whole text
                return body
    return text


def consul_compress_messages(consul_system_prompt, anchor_text, user_content):
    """Message list for a Consul COMPRESSION call. Appends the intent-anchor
    addendum to the Consul's base system prompt so the compression keeps the
    original ask and flags what was dropped. Passing our own system message means
    the Smuggler will NOT prepend the plain 'consul' role prompt (it only injects
    the role default when messages[0] is not already a system turn) — so we fold
    the base prompt in here. With no anchor text, returns just the user message
    unchanged, and the Smuggler prepends the plain role prompt exactly as before.
    Shared by muse._consul_compress_corpus and circle's Consul Scout relay."""
    anchor = (anchor_text or "").strip()
    if not anchor:
        return [{"role": "user", "content": user_content}]
    base = (consul_system_prompt or "").strip()
    system = (base + "\n\n" + anchor) if base else anchor
    return [{"role": "system", "content": system},
            {"role": "user", "content": user_content}]


# ── DATA STRUCTURES ────────────────────────────────────────────────────────────

@dataclass
class MuseTurn:
    figure:      str
    turn_number: int
    output:      str
    model_used:  str = ""
    cost_usd:    float = 0.0


@dataclass
class MuseSession:
    session_id:          str
    source_sessions:     list[str]
    turns:               list[MuseTurn] = field(default_factory=list)
    started_at:          str = ""
    completed_at:        str = ""
    total_cost:          float = 0.0
    entries_added:       int = 0
    entries_updated:     int = 0
    entries_deprecated:  int = 0
    entries_flagged:     int = 0   # flag_for_king (new in M+)
    formation:           str = "M"  # "M" or "M+"
    error:               str = ""   # set if Muse run failed mid-turn

    def summary(self) -> str:
        flag_str = f" 🚩{self.entries_flagged}" if self.entries_flagged else ""
        return (
            f"[muse/{self.formation}] "
            f"+{self.entries_added} ~{self.entries_updated} "
            f"-{self.entries_deprecated}{flag_str} · "
            f"${self.total_cost:.4f} · "
            f"src={len(self.source_sessions)} sessions"
        )


# ── CONFIDENCE CALIBRATION ─────────────────────────────────────────────────────

def _calibrate_confidence(
    raw_confidence: float,
    source_type: str = "muse_derived",
    source_sessions: int = 1,
    total_sessions: int = 1,
) -> float:
    """
    Apply structured confidence calibration formula.
    Replaces Elder's raw score with evidence-weighted value.

    source_floor:
      muse_derived    0.45   (standard Muse run)
      hermit_channel  0.60   (Hermit already pre-filtered)
      training_circle 0.55   (Training Circle = high priority session)
      certified       0.90   (manual King certification)

    consistency_bonus = min(source_sessions / total_sessions, 1.0) * 0.10
      (max +0.10 if every session in the batch confirmed it)

    Clamp: floor .. 0.75  (new QUARANTINE entries never exceed 0.75)
    """
    FLOORS = {
        "muse_derived":    0.45,
        "hermit_channel":  0.60,
        "training_circle": 0.55,
        "certified":       0.90,
    }
    floor = FLOORS.get(source_type, 0.45)
    if source_type == "certified":
        return 0.90  # certified is fixed, no formula

    if total_sessions > 0:
        ratio = min(source_sessions, total_sessions) / total_sessions
        bonus = ratio * 0.10
    else:
        bonus = 0.0

    # Blend: take Elder's raw as the base signal, apply floor and bonus
    calibrated = max(floor, min(raw_confidence + bonus, 0.75))
    return round(calibrated, 3)


# ── THE MUSE ───────────────────────────────────────────────────────────────────

class Muse:
    """
    The Elder's private compression ritual.

    Formation M  (default): Elder proposes → Kid guards → Elder finalizes (JSON)
    Formation M+          : adds dedup (T3) + contradiction check (T4) before finalize

    Set MUSE_FORMATION_PLUS=1 in environment to activate M+.
    Can also be forced per-run: muse.run(..., formation_plus=True)
    """

    def __init__(
        self,
        smuggler:           TheSmuggler,
        elder_memory,                           # WisdomMemory instance
        max_wisdom_context: int = 5,
    ):
        self.smug               = smuggler
        self.elder_memory       = elder_memory
        self.max_wisdom_context = max_wisdom_context

        # Token budgets per turn — via _env_int and not a raw int(): these
        # five run in __init__, that is, at EVERY construction of the Muse,
        # not at import. The previous round had protected "every module
        # parse", which was literally true and incomplete: here a
        # "2.500" with the Italian thousands separator brought the
        # Muse down inside the daemon, not at startup. Found by the class
        # bench, which descends into every function instead of stopping at the module.
        self._tok_propose  = _env_int("MUSE_MAX_TOKENS_PROPOSE",  2500)
        self._tok_finalize = _env_int("MUSE_MAX_TOKENS_FINALIZE", 2000)
        self._tok_dedup    = _env_int("MUSE_MAX_TOKENS_DEDUP",    2000)
        self._tok_contra   = _env_int("MUSE_MAX_TOKENS_CONTRA",   1500)

        # Default formation from env
        self._formation_plus_default = bool(_env_int("MUSE_FORMATION_PLUS", 0))

        # Load prompts (file → fallback)
        self._elder_propose = _load("prompt_elder_muse_propose.md",       _ELDER_PROPOSE_FALLBACK)
        self._kid_muse      = _load("prompt_kid_muse.md",                 _KID_MUSE_FALLBACK)
        self._elder_dedup   = _riempi_soglie_dedup(
            _load("prompt_elder_muse_dedup.md", _ELDER_DEDUP_FALLBACK))
        self._kid_contra    = _load("prompt_kid_muse_contradiction.md",   _KID_CONTRADICTION_FALLBACK)
        self._elder_final_v1 = _load("prompt_elder_muse_finalize.md",     _ELDER_FINALIZE_V1_FALLBACK)
        self._elder_final_v2 = _load("prompt_elder_muse_finalize_v2.md",  _ELDER_FINALIZE_V2_FALLBACK)
        # Addendum appended to the Consul's base prompt for corpus compression (below).
        self._consul_anchor = _load("prompt_consul_intent_anchor.md", CONSUL_INTENT_ANCHOR_FALLBACK)

    # ── CONSUL ASSIST ──────────────────────────────────────────────────────────

    async def _consul_compress_corpus(self, corpus: str) -> str:
        """
        Consul pre-trims the raw session corpus before Elder's T1 propose turn.

        Opt-in only (MUSE_CONSUL_COMPRESS=1): pattern-mining needs real detail,
        so this trims verbose boilerplate/framing and repeated separators —
        it must NEVER paraphrase away specific claims, numbers, or examples.
        A missed pattern is recoverable; a corrupted one is not (same principle
        as Consul's Muse mandate in prompt_consul.md).

        Fails open on any error, and also refuses its own output if it looks
        too aggressive (< 30% of original length) — safer to feed Elder a
        longer corpus than a suspiciously over-trimmed one.
        """
        if "consul" not in self.smug.roles:
            return corpus
        threshold = _env_int("MUSE_CONSUL_THRESHOLD", 8000)
        if len(corpus) <= threshold:
            return corpus

        context = (
            f"RAW SESSION CORPUS ({len(corpus)} chars, multiple sessions, "
            f"'── SESSION N ──' headers separate them):\n\n{corpus}\n\n"
            "Trim ONLY verbose framing, repeated boilerplate, and separator noise. "
            "Preserve every specific claim, number, example, and disagreement "
            "verbatim in substance — this feeds pattern extraction, so losing "
            "a detail here is worse than leaving the text long. Keep the "
            "'── SESSION N ──' headers so session boundaries stay intact."
        )
        try:
            base_consul = getattr(self.smug.roles.get("consul"), "system_prompt", None)
            result = await self.smug.acomplete(
                "consul",
                consul_compress_messages(base_consul, self._consul_anchor, context),
                max_tokens=self._tok_propose,
            )
            compressed = result.get("content", "")
            if not compressed or len(compressed) < len(corpus) * 0.3:
                logger.warning(
                    "  [MUSE] Consul corpus compress: output too short/empty — "
                    "keeping raw corpus (safety guard)"
                )
                return corpus
            logger.info(f"  [MUSE] Consul corpus compress: {len(corpus)} → {len(compressed)} chars")
            return compressed
        except Exception as e:
            logger.warning(f"  [MUSE] Consul corpus compress failed (non-critical): {e}")
            return corpus

    # ── PUBLIC API ─────────────────────────────────────────────────────────────

    async def run(
        self,
        session_transcripts: list[str],
        source_session_ids:  list[str],
        formation_plus:      bool | None = None,
    ) -> MuseSession:
        """
        Run the Muse ritual.

        formation_plus=None  → uses MUSE_FORMATION_PLUS env var (default False)
        formation_plus=True  → forces Formation M+ (5 turns)
        formation_plus=False → forces Formation M  (3 turns)
        """
        use_plus = self._formation_plus_default if formation_plus is None else formation_plus

        ms = MuseSession(
            session_id      = str(uuid.uuid4()),
            source_sessions = source_session_ids,
            started_at      = datetime.now(timezone.utc).isoformat(),
            formation       = "M+" if use_plus else "M",
        )
        logger.info(
            f"Muse/{ms.formation} {ms.session_id[:8]} — "
            f"compressing {len(session_transcripts)} sessions"
        )

        corpus = _build_corpus(session_transcripts)
        if os.environ.get("MUSE_CONSUL_COMPRESS", "0") == "1":
            corpus = await self._consul_compress_corpus(corpus)
        memory_block = await self._get_memory_context(corpus)

        # ── T1: Elder proposes candidates ──────────────────────────────────────
        t1 = await self._elder_propose_turn(corpus, memory_block, len(session_transcripts))
        ms.turns.append(t1)
        if not t1.output.strip():
            ms.error = "T1 Elder returned empty content — check MUSE_MAX_TOKENS_PROPOSE or model"
            ms.completed_at = datetime.now(timezone.utc).isoformat()
            logger.error(f"[MUSE] {ms.error}")
            return ms
        logger.info(
            f"  T1 Elder: {t1.output.count('candidate-')} candidates "
            f"(${t1.cost_usd:.4f})"
        )

        # ── T2: Kid quality-controls the candidates ────────────────────────────
        t2 = await self._kid_quality_turn(t1.output, memory_block)
        ms.turns.append(t2)
        # Count approvals precisely (exclude REJECT lines that contain "APPROVE" in reason)
        approved_count = sum(
            1 for line in t2.output.splitlines()
            if "APPROVE" in line.upper() and "REJECT" not in line.upper()
        )
        rejected_count = t2.output.upper().count("REJECT:")
        logger.info(
            f"  T2 Kid: {approved_count} approved, {rejected_count} rejected "
            f"(${t2.cost_usd:.4f})"
        )

        # Early exit: no point running T3-T5 if nothing survived quality check
        if approved_count == 0:
            logger.info("  T2 Kid: 0 approved — short-circuiting (no DB writes needed)")
            ms.completed_at = datetime.now(timezone.utc).isoformat()
            ms.total_cost   = sum(t.cost_usd for t in ms.turns)
            return ms

        if use_plus:
            ms = await self._run_formation_plus(ms, t1, t2, memory_block)
        else:
            ms = await self._run_formation_m(ms, t1, t2, memory_block)

        ms.completed_at = datetime.now(timezone.utc).isoformat()
        ms.total_cost   = sum(t.cost_usd for t in ms.turns)
        logger.info(ms.summary())
        return ms

    # ── FORMATION M (3 turns) ──────────────────────────────────────────────────

    async def _run_formation_m(
        self,
        ms:           MuseSession,
        t1:           MuseTurn,
        t2:           MuseTurn,
        memory_block: str,
    ) -> MuseSession:
        """Original 3-turn Muse — backward compatible."""
        t3 = await self._elder_finalize_v1(t1.output, t2.output, memory_block)
        ms.turns.append(t3)
        logger.info(f"  T3 Elder finalized (Formation M) (${t3.cost_usd:.4f})")
        return ms

    # ── FORMATION M+ (5 turns) ────────────────────────────────────────────────

    async def _run_formation_plus(
        self,
        ms:              MuseSession,
        t1:              MuseTurn,
        t2:              MuseTurn,
        memory_block:    str,
    ) -> MuseSession:
        """5-turn Formation M+: adds dedup + contradiction check before finalize.

        NB: there is NO source_type parameter here anymore. There used to be one, forwarded
        from Muse.run(muse_source_type=...), and it was not read by any row
        of this method — while the Dragon called muse.run(texts, ids) without
        ever passing it. A wire that carries no current and looks connected is the
        trap for whoever will hook up the calibration tomorrow believing it is
        already there: the LIVE path is another one, the source_type reaches the
        write functions (apply_muse_to_memory / _v2) from the Dragon."""

        # ── T3: Elder deduplicates ─────────────────────────────────────────────
        dedup_context = await self._get_dedup_context(t1.output)
        t3 = await self._elder_dedup_turn(t1.output, t2.output, memory_block, dedup_context)
        ms.turns.append(t3)
        add_count    = t3.output.upper().count("→ ADD")
        update_count = t3.output.upper().count("→ UPDATE")
        merge_count  = t3.output.upper().count("→ MERGE")
        logger.info(
            f"  T3 Elder dedup: ADD={add_count} UPDATE={update_count} "
            f"MERGE={merge_count} (${t3.cost_usd:.4f})"
        )

        # ── T4: Kid contradiction check ────────────────────────────────────────
        core_context = await self._get_core_context()
        t4 = await self._kid_contradiction_turn(t3.output, core_context)
        ms.turns.append(t4)
        approved_ops = t4.output.upper().count(": APPROVE")
        blocked_ops  = t4.output.upper().count(": BLOCK")
        logger.info(
            f"  T4 Kid contradiction: {approved_ops} approved, {blocked_ops} blocked "
            f"(${t4.cost_usd:.4f})"
        )

        # ── T5: Elder finalizes → strict JSON V2 ──────────────────────────────
        # T5 gets assembly rules only — stale memory_block adds bloat without value
        # by T5 all context is in user content (T1-T4 turns)
        t5 = await self._elder_finalize_v2(
            t1.output, t2.output, t3.output, t4.output,
            memory_block="",
        )
        ms.turns.append(t5)
        logger.info(f"  T5 Elder finalized (Formation M+) (${t5.cost_usd:.4f})")

        return ms

    # ── INDIVIDUAL TURN METHODS ────────────────────────────────────────────────

    async def _elder_propose_turn(
        self,
        corpus:          str,
        memory_block:    str,
        session_count:   int,
    ) -> MuseTurn:
        """T1: Elder proposes candidates from session corpus."""
        return await self._elder_call(
            system_prompt = self._elder_propose,
            memory_block  = memory_block,
            user_content  = (
                f"SESSION CORPUS — {session_count} sessions to compress:\n\n{corpus}"
            ),
            turn_number = 1,
            max_tokens  = self._tok_propose,
        )

    async def _kid_quality_turn(
        self,
        proposals:    str,
        memory_block: str,
    ) -> MuseTurn:
        """T2: Kid quality-controls the Elder's proposals."""
        return await self._kid_call(
            kid_system_extra = self._kid_muse,
            memory_block     = memory_block,
            user_content     = (
                f"ELDER'S PROPOSED CANDIDATES:\n\n{proposals}\n\n"
                f"Evaluate every candidate. Output one verdict line per entry."
            ),
            turn_number = 2,
            max_tokens  = self._tok_propose,
        )

    async def _elder_dedup_turn(
        self,
        proposals:     str,
        kid_verdicts:  str,
        memory_block:  str,
        dedup_context: str,
    ) -> MuseTurn:
        """T3 (M+ only): Elder decides ADD/UPDATE/MERGE/SUPERSEDE/DEPRECATE."""
        combined_context = "\n\n".join(filter(None, [memory_block, dedup_context]))
        return await self._elder_call(
            system_prompt = self._elder_dedup,
            memory_block  = combined_context,
            user_content  = (
                f"YOUR TURN 1 PROPOSALS:\n\n{proposals}\n\n"
                f"KID'S QUALITY VERDICTS (Turn 2):\n\n{kid_verdicts}\n\n"
                f"Decide the exact DB operation for each approved candidate.\n"
                f"Use the existing similar patterns shown in your context."
            ),
            turn_number = 3,
            max_tokens  = self._tok_dedup,
        )

    async def _kid_contradiction_turn(
        self,
        dedup_ops:    str,
        core_context: str,
    ) -> MuseTurn:
        """T4 (M+ only): Kid checks new patterns against CORE memory."""
        return await self._kid_call(
            kid_system_extra = self._kid_contra,
            memory_block     = core_context,
            user_content     = (
                f"ELDER'S TURN 3 OPERATIONS:\n\n{dedup_ops}\n\n"
                f"Check each ADD and SUPERSEDE for contradictions with the CORE "
                f"patterns shown in your context. UPDATE/MERGE/DEPRECATE: auto-approve."
            ),
            turn_number = 4,
            max_tokens  = self._tok_contra,
        )

    async def _elder_finalize_v1(
        self,
        proposals:    str,
        kid_verdicts: str,
        memory_block: str,
    ) -> MuseTurn:
        """T3 (Formation M): Elder finalizes with V1 JSON schema."""
        return await self._elder_finalize_call(
            system_prompt = self._elder_final_v1,
            memory_block  = memory_block,
            user_content  = (
                f"YOUR PROPOSED CANDIDATES:\n\n{proposals}\n\n"
                f"KID'S QUALITY REVIEW:\n\n{kid_verdicts}\n\n"
                f"Produce the final JSON operations.\n"
                f"ADD only Kid-approved entries. "
                f"Convert REJECT:REDUNDANT → UPDATE. "
                f"Resolve contradictions (deprecate old OR drop new)."
            ),
            turn_number = 3,
            schema      = MUSE_FINALIZE_SCHEMA,
        )

    async def _elder_finalize_v2(
        self,
        proposals:    str,
        kid_verdicts: str,
        dedup_ops:    str,
        contra_check: str,
        memory_block: str,
    ) -> MuseTurn:
        """T5 (Formation M+): Elder finalizes with V2 JSON schema."""
        return await self._elder_finalize_call(
            system_prompt = self._elder_final_v2,
            memory_block  = memory_block,
            user_content  = (
                f"TURN 1 — PROPOSED CANDIDATES:\n\n{proposals}\n\n"
                f"TURN 2 — KID QUALITY VERDICTS:\n\n{kid_verdicts}\n\n"
                f"TURN 3 — DEDUP OPERATIONS:\n\n{dedup_ops}\n\n"
                f"TURN 4 — CONTRADICTION CHECK:\n\n{contra_check}\n\n"
                f"Produce the final JSON using V2 schema.\n"
                f"Assemble operations exactly as T3 decided + T4 override.\n"
                f"BLOCKED by T4 → flag_for_king[], never add[].\n"
                f"Apply confidence calibration formula."
            ),
            turn_number = 5,
            schema      = MUSE_FINALIZE_SCHEMA_V2,
        )

    # ── CALL HELPERS ───────────────────────────────────────────────────────────

    async def _elder_call(
        self,
        system_prompt: str,
        memory_block:  str,
        user_content:  str,
        turn_number:   int,
        max_tokens:    int,
    ) -> MuseTurn:
        """
        Elder Muse call: combines static system prompt + memory into one system message.
        Memory lands in SYSTEM role = internalized truth, not external reference.
        """
        import time
        combined = f"{system_prompt}\n\n{memory_block}" if memory_block else system_prompt
        messages = [
            {"role": "system", "content": combined},
            {"role": "user",   "content": user_content},
        ]
        # Use 'elder_muse' role (Flash) for Muse — Pro's thinking budget
        # eats all max_tokens leaving empty content. Flash is cheaper + reliable here.
        muse_role = "elder_muse" if "elder_muse" in self.smug.roles else "elder"
        result = await self.smug.acomplete(muse_role, messages, max_tokens=max_tokens)
        content = result.get("content") or ""
        # Gemini Pro: if thinking budget exhausted content is empty/null
        # Log and return so the caller can set session.error
        if not content.strip():
            logger.warning(
                f"[MUSE] Elder T{turn_number} returned empty content "
                f"(model={result.get('model_used','?')}). "
                f"Increase MUSE_MAX_TOKENS_* or check model thinking budget."
            )
        return MuseTurn(
            figure      = "elder",
            turn_number = turn_number,
            output      = content,
            model_used  = result.get("model_used", ""),
            cost_usd    = result.get("cost_usd", 0.0),
        )

    async def _kid_call(
        self,
        kid_system_extra: str,
        memory_block:     str,
        user_content:     str,
        turn_number:      int,
        max_tokens:       int,
    ) -> MuseTurn:
        """
        Kid Muse call: merges Kid's role system prompt + Muse-specific instructions.
        kid_system_extra contains the Muse-role-specific prompt (quality guard or
        contradiction guard) — appended after Kid's identity system prompt.
        """
        import time
        kid_cfg = self.smug.roles.get("kid")
        kid_identity = (kid_cfg.system_prompt or "") if kid_cfg else ""

        # Build Kid's system: identity + Muse-specific role
        parts = [p for p in [kid_identity, kid_system_extra, memory_block] if p]
        combined = "\n\n".join(parts)

        messages = [
            {"role": "system", "content": combined},
            {"role": "user",   "content": user_content},
        ]
        result = await self.smug.acomplete("kid", messages, max_tokens=max_tokens)
        return MuseTurn(
            figure      = "kid",
            turn_number = turn_number,
            output      = result["content"],
            model_used  = result.get("model_used", ""),
            cost_usd    = result.get("cost_usd", 0.0),
        )

    async def _elder_finalize_call(
        self,
        system_prompt: str,
        memory_block:  str,
        user_content:  str,
        turn_number:   int,
        schema:        dict,
    ) -> MuseTurn:
        """
        Elder finalize call: strict JSON schema enforced via Smuggler's schema param.
        json.loads() is unbreakable — no fragile string matching.
        """
        combined = f"{system_prompt}\n\n{memory_block}" if memory_block else system_prompt
        messages = [
            {"role": "system", "content": combined},
            {"role": "user",   "content": user_content},
        ]
        muse_role = "elder_muse" if "elder_muse" in self.smug.roles else "elder"
        result = await self.smug.acomplete(
            muse_role,
            messages,
            schema     = schema,
            max_tokens = self._tok_finalize,
        )
        return MuseTurn(
            figure      = "elder",
            turn_number = turn_number,
            output      = result["content"],
            model_used  = result.get("model_used", ""),
            cost_usd    = result.get("cost_usd", 0.0),
        )

    # ── MEMORY CONTEXT BUILDERS ────────────────────────────────────────────────

    async def _get_memory_context(self, query_text: str) -> str:
        """
        Memory context for T1/T2: top-K patterns across ALL domains.
        Uses retrieve_broad() (all-domain search) when available, falls back
        to CROSS_DOMAIN retrieve() if elder_memory_additions.py not yet applied.
        """
        if not self.elder_memory:
            return ""
        try:
            if hasattr(self.elder_memory, "retrieve_broad"):
                # M+ path: all-domain search (tighter distance than dedup)
                patterns = await self.elder_memory.retrieve_broad(
                    query_text   = query_text[:500],
                    top_k        = self.max_wisdom_context,
                    max_distance = MUSE_MEMORY_CONTEXT_DISTANCE,
                )
            else:
                # Fallback: CROSS_DOMAIN only (original behaviour)
                from elder_memory import Domain
                patterns = await self.elder_memory.retrieve(
                    query_text   = query_text[:500],
                    domain       = Domain.CROSS_DOMAIN,
                    top_k        = self.max_wisdom_context,
                    max_distance = MUSE_MEMORY_FALLBACK_DISTANCE,
                )
            return self.elder_memory.build_injection_block(patterns) if patterns else ""
        except Exception as e:
            logger.warning(f"Memory context retrieval failed: {e}")
            return ""

    async def _get_dedup_context(self, proposals_text: str) -> str:
        """
        Broad semantic search for T3 Elder dedup.
        Retrieves similar patterns across ALL domains with loose distance threshold.
        Returns a block showing ID, status, confidence, similarity, and text preview
        for each match — Elder uses this to decide ADD vs UPDATE vs MERGE vs SUPERSEDE.
        """
        if not self.elder_memory:
            return ""
        try:
            # Check if elder_memory has retrieve_broad (M+ method)
            if not hasattr(self.elder_memory, "retrieve_broad"):
                logger.warning("elder_memory.retrieve_broad() not available — skipping dedup context")
                return ""

            patterns = await self.elder_memory.retrieve_broad(
                query_text   = proposals_text[:800],
                top_k        = 20,
                max_distance = MUSE_DEDUP_WINDOW_DISTANCE,
            )
            if not patterns:
                return ""

            lines = [
                "<existing_similar_patterns>",
                "These patterns already exist in your memory.",
                "Use ID, status, confidence, and similarity to decide ADD vs UPDATE vs MERGE.\n",
            ]
            for p in patterns:
                dist = p.get("distance")
                if dist is None:
                    # No distance = no honest similarity judgment
                    # to show. The old default (0.5) produced 50%,
                    # right in the middle of the MERGE band — a missing datum became
                    # a merge decision. Better to omit it than to invent it.
                    continue
                # With cosine dist lives in [0,2]: 1-dist can be negative
                # (a distant pattern shown as "similarity:-40%"), inside
                # a section that drives UPDATE/MERGE — a DESTRUCTIVE
                # rewrite of pattern_text, not just a read as in
                # build_injection_block. Same bug pattern, more serious place.
                similarity_pct = int(min(1.0, max(0.0, 1.0 - dist)) * 100)
                status    = p["epistemic_status"]
                conf      = p["confidence_score"]
                domain    = p.get("domain_tag", "?")
                pid       = p["id"]
                # The first 300 characters of the BODY — not of pattern_text.
                body = _corpo_markdown(p.get("pattern_text", ""))
                if len(body) > 300:
                    body = body[:297] + "..."

                lines.append(
                    f"[id:{pid} | {status} | conf:{conf:.2f} | "
                    f"domain:{domain} | similarity:{similarity_pct}%]"
                )
                lines.append(body)
                lines.append("")

            lines.append("</existing_similar_patterns>")
            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Dedup context retrieval failed: {e}")
            return ""

    async def _get_core_context(self) -> str:
        """
        CORE patterns for T4 Kid contradiction check.
        No semantic filtering — all CORE patterns, ordered by confidence.
        These are the established truths Kid must protect.
        """
        if not self.elder_memory:
            return ""
        try:
            if not hasattr(self.elder_memory, "get_core_patterns"):
                logger.warning("elder_memory.get_core_patterns() not available — skipping contradiction context")
                return ""

            patterns = await self.elder_memory.get_core_patterns(limit=50)
            if not patterns:
                return "<core_memory_patterns>No CORE patterns yet — contradiction check auto-passes.</core_memory_patterns>"

            lines = [
                "<core_memory_patterns>",
                "These are CORE patterns — validated by 5+ independent sessions.",
                "Treat as established truth. Any new pattern that inverts these is a contradiction.\n",
            ]
            for p in patterns:
                conf    = p["confidence_score"]
                domain  = p.get("domain_tag", "?")
                pid     = p["id"]
                confirms = p.get("confirmation_count", 0)
                body    = _corpo_markdown(p.get("pattern_text", ""))
                if len(body) > 400:
                    body = body[:397] + "..."

                lines.append(
                    f"[CORE:{pid} | domain:{domain} | conf:{conf:.2f} | confirms:{confirms}]"
                )
                lines.append(body)
                lines.append("")

            lines.append("</core_memory_patterns>")
            return "\n".join(lines)

        except Exception as e:
            logger.warning(f"Core context retrieval failed: {e}")
            return ""


# ── PARSERS ────────────────────────────────────────────────────────────────────

def parse_muse_output(elder_json_output: str) -> dict:
    """
    Parse Elder's finalize turn JSON output.
    Handles both V1 and V2 schemas.
    Strips markdown code fences if model wraps them despite instructions.
    """
    cleaned = elder_json_output.strip()
    if cleaned.startswith("```"):
        lines   = cleaned.split("\n")
        cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    try:
        data = json.loads(cleaned)
        return {
            "add":          data.get("add",          []),
            "update":       data.get("update",       []),
            "deprecate":    data.get("deprecate",    []),
            "flag_for_king": data.get("flag_for_king", []),
        }
    except json.JSONDecodeError as e:
        logger.error(f"Muse finalize output is not valid JSON: {e}")
        logger.debug(f"Raw output (first 500 chars): {cleaned[:500]}")
        return {"add": [], "update": [], "deprecate": [], "flag_for_king": []}


# ── APPLY V1 — backward compatible ────────────────────────────────────────────

async def apply_muse_to_memory(
    muse_session: MuseSession,
    elder_memory,
    session_id: str,
    source_type: str = "muse_derived",
) -> MuseSession:
    """
    Write Formation M (3-turn) Muse output to elder_wisdom.db.
    Parses the LAST turn's output (Turn 3 for Formation M).

    source_type: feeds the calibration floor (_calibrate_confidence,
    FLOORS). It was HARDWIRED to "muse_derived" in here while only V2 accepted
    it — and since MUSE_FORMATION_PLUS=0 ships V1 by default, the
    highest floor of the Training Circle was UNREACHABLE in the shipped
    configuration, and the src_type that the Dragon computes was wasted work.
    Real effect limited (the floor only bites when
    raw + bonus stays below the threshold) but the disconnected wire was real.
    """
    from elder_memory import Domain
    # For Formation M, finalize turn is index 2 (0-based)
    finalize_turn_idx = 2 if muse_session.formation == "M" else 4
    if len(muse_session.turns) <= finalize_turn_idx:
        # INFO, not ERROR. The normal case that ends up here is the intended short
        # circuit: when the Kid approves NO candidate the Muse
        # exits at 2 turns, by design, and there is nothing to write. The
        # Dragon calls the apply anyway, which finds fewer turns than expected and
        # exits without writing — correct behavior.
        # Logging it as ERROR taught the operator that the Muse's errors
        # are noise, that is, to ignore the real ones too: and this file
        # emits eight others that instead indicate failed writes.
        logger.info(
            f"[MUSE] sessione a {len(muse_session.turns)} turni (attesi "
            f">={finalize_turn_idx+1}): nessun candidato approvato, niente da "
            f"scrivere in memoria"
        )
        return muse_session

    ops = parse_muse_output(muse_session.turns[finalize_turn_idx].output)

    for i, entry in enumerate(ops.get("add", [])):
        pid = f"muse-{muse_session.session_id[:8]}-{i:03d}"
        try:
            domain = _detect_domain(entry.get("domain", "cross_domain"))
            conf   = _calibrate_confidence(
                raw_confidence  = float(entry.get("confidence", 0.5)),
                source_type     = source_type,
                source_sessions = int(entry.get("source_sessions", 1)),
                total_sessions  = len(muse_session.source_sessions),
            )
            await elder_memory.add_pattern(
                pattern_id    = pid,
                pattern_text  = entry["pattern_text"],
                domain        = domain,
                confidence    = conf,
                session_id    = session_id,
                certified     = False,
                supersedes_id = entry.get("supersedes_id") or None,
            )
            muse_session.entries_added += 1
        except Exception as e:
            logger.error(f"Muse ADD failed entry {i}: {e}")

    for upd in ops.get("update", []):
        try:
            current_conf = await _get_pattern_confidence(elder_memory, upd["id"])
            delta        = float(upd.get("confidence_delta", 0.05))
            new_conf     = min(0.95, current_conf + delta)
            await elder_memory.confirm_pattern(
                pattern_id     = upd["id"],
                new_confidence = new_conf,
            )
            muse_session.entries_updated += 1
        except Exception as e:
            logger.error(f"Muse UPDATE failed {upd.get('id')}: {e}")

    for dep in ops.get("deprecate", []):
        try:
            # deprecate(), not manual_deprecate(): this function runs inside
            # the async loop of circle_dragon.py, on the same WisdomMemory that
            # the Elder reads live — exactly the case for which manual_
            # deprecate() (synchronous, writes outside the executor's only
            # thread) is wrong. Measured: under true write-against-
            # write it raises sqlite3.InterfaceError, intermittently.
            await elder_memory.deprecate(dep["id"])
            muse_session.entries_deprecated += 1
        except Exception as e:
            logger.error(f"Muse DEPRECATE failed {dep.get('id')}: {e}")

    logger.info(
        f"Muse V1 applied: +{muse_session.entries_added} "
        f"~{muse_session.entries_updated} -{muse_session.entries_deprecated}"
    )
    return muse_session


# ── APPLY V2 — Formation M+ ───────────────────────────────────────────────────

async def apply_muse_to_memory_v2(
    muse_session:   MuseSession,
    elder_memory,
    session_id:     str,
    royal_mail=None,                  # optional: royal_mail.py instance for flag_for_king
    source_type:    str = "muse_derived",
) -> MuseSession:
    """
    Write Formation M+ (5-turn) Muse output to elder_wisdom.db.

    Handles all V2 operations:
      add[]         → add_pattern() → QUARANTINE
      update[]      → confirm_pattern() + optional update_pattern_text() for MERGE
      deprecate[]   → deprecate() (async-safe — see elder_memory.py)
      flag_for_king[] → Royal Mail notification (King decides manually)
    """
    from elder_memory import Domain

    # Formation M+ has 5 turns — finalize is index 4
    if len(muse_session.turns) < 5:
        logger.error(
            f"Formation M+ requires 5 turns, got {len(muse_session.turns)} — "
            f"falling back to V1 apply"
        )
        return await apply_muse_to_memory(muse_session, elder_memory, session_id)

    ops = parse_muse_output(muse_session.turns[4].output)
    total_sessions = len(muse_session.source_sessions)

    # ── ADD operations ─────────────────────────────────────────────────────────
    for i, entry in enumerate(ops.get("add", [])):
        pid = f"muse-{muse_session.session_id[:8]}-{i:03d}"
        try:
            domain       = _detect_domain(entry.get("domain", "cross_domain"))
            src_sessions = int(entry.get("source_sessions", 1))
            conf         = _calibrate_confidence(
                raw_confidence  = float(entry.get("confidence", 0.5)),
                source_type     = source_type,
                source_sessions = src_sessions,
                total_sessions  = total_sessions,
            )
            supersedes = entry.get("supersedes_id") or None

            await elder_memory.add_pattern(
                pattern_id    = pid,
                pattern_text  = entry["pattern_text"],
                domain        = domain,
                confidence    = conf,
                session_id    = session_id,
                certified     = False,
                supersedes_id = supersedes,
            )
            muse_session.entries_added += 1
            logger.debug(
                f"  ADD {pid} domain={domain.value} conf={conf:.3f}"
                + (f" supersedes={supersedes}" if supersedes else "")
            )
        except Exception as e:
            logger.error(f"Muse V2 ADD failed entry {i}: {e}")

    # ── UPDATE operations (including MERGE via merge_text) ─────────────────────
    for upd in ops.get("update", []):
        pid = upd.get("id", "")
        if not pid:
            continue
        try:
            current_conf = await _get_pattern_confidence(elder_memory, pid)
            delta        = float(upd.get("confidence_delta", 0.05))
            new_conf     = min(0.95, current_conf + delta)

            await elder_memory.confirm_pattern(
                pattern_id     = pid,
                new_confidence = new_conf,
            )

            # MERGE: replace pattern text with the merged version
            merge_text = (upd.get("merge_text") or "").strip()
            if merge_text and hasattr(elder_memory, "update_pattern_text"):
                await elder_memory.update_pattern_text(pid, merge_text)
                logger.debug(f"  MERGE update text for {pid}")

            muse_session.entries_updated += 1
        except Exception as e:
            logger.error(f"Muse V2 UPDATE failed {pid}: {e}")

    # ── DEPRECATE operations ───────────────────────────────────────────────────
    for dep in ops.get("deprecate", []):
        pid = dep.get("id", "")
        if not pid:
            continue
        try:
            await elder_memory.deprecate(pid)   # see the comment in V1, same reason
            muse_session.entries_deprecated += 1
            logger.debug(f"  DEPRECATE {pid}: {dep.get('reason','')[:80]}")
        except Exception as e:
            logger.error(f"Muse V2 DEPRECATE failed {pid}: {e}")

    # ── FLAG FOR KING operations ───────────────────────────────────────────────
    flagged = ops.get("flag_for_king", [])
    if flagged:
        muse_session.entries_flagged = len(flagged)
        _notify_king_of_conflicts(flagged, muse_session, royal_mail)

    logger.info(
        f"Muse V2 applied: "
        f"+{muse_session.entries_added} ADD, "
        f"~{muse_session.entries_updated} UPDATE, "
        f"-{muse_session.entries_deprecated} DEPRECATE, "
        f"🚩{muse_session.entries_flagged} FLAG"
    )
    return muse_session


# ── HELPERS ────────────────────────────────────────────────────────────────────

async def _get_pattern_confidence(elder_memory, pattern_id: str) -> float:
    """Fetch current confidence score for an existing pattern."""
    try:
        def _fetch():
            row = elder_memory.conn.execute(
                "SELECT confidence_score FROM wisdom_patterns WHERE id=?",
                [pattern_id]
            ).fetchone()
            return float(row["confidence_score"]) if row else 0.5
        return await elder_memory._run_db(_fetch)
    except Exception:
        return 0.5


def _notify_king_of_conflicts(
    flagged:      list[dict],
    muse_session: MuseSession,
    royal_mail=None,
) -> None:
    """
    Write flag_for_king entries to Royal Mail for human review.
    Falls back to logging if no mail instance available.
    """
    if not flagged:
        return

    summary_lines = [
        f"[Muse {muse_session.session_id[:8]}] {len(flagged)} pattern(s) blocked by "
        f"contradiction check — King review needed:",
    ]
    for f in flagged:
        summary_lines.append(
            f"  • conflicts_with: {f.get('conflicts_with','?')} "
            f"| type: {f.get('conflict_type','?')} "
            f"| domain: {f.get('domain','?')}"
        )
        text_preview = (f.get("pattern_text") or "")[:120]
        if text_preview:
            summary_lines.append(f"    preview: {text_preview}...")

    message = "\n".join(summary_lines)
    if royal_mail:
        try:
            royal_mail.notify("muse_conflict_review", message)
            logger.info(f"[MUSE] {len(flagged)} conflicts sent to King via Royal Mail")
        except Exception as e:
            logger.warning(f"[MUSE] Royal Mail notify failed: {e}")
            logger.warning(f"[MUSE] FLAG_FOR_KING:\n{message}")
    else:
        logger.warning(f"[MUSE] FLAG_FOR_KING (no Royal Mail):\n{message}")


def _detect_domain(raw: str) -> "Domain":
    from elder_memory import Domain
    try:
        return Domain(raw.strip().lower())
    except ValueError:
        return Domain.CROSS_DOMAIN


def _build_corpus(transcripts: list[str]) -> str:
    parts = [f"── SESSION {i} ──\n{t}" for i, t in enumerate(transcripts, 1)]
    return MUSE_SEPARATOR.join(parts)

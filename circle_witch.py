"""
circle_witch.py — The Witch (La Strega), Kingdom 2 edition: semantic
emergency guard of The Circle.

Forked from K1's witch.py to keep the kingdoms fully separated (same reason
smuggler.py -> circle_smuggler.py): same detection logic, but its own alarm
channel, its own circuit-breaker state file, its own logger namespace — so a
Witch kill-alarm from K1 can never be read (or silently dropped) by K2's
Reaper, and vice versa. If K1 and K2 ever run on the same box, they no
longer share a single point of confusion here.

Where the Reaper watches the body (RAM, CPU, heartbeat), the Witch watches
the *mind*: the content and state flowing through the Kingdom.
Two detectors, one output channel, nothing else.

  DETECTOR 1 — INJECTION GUARD (two-tier)
    Tier A — CRITICAL (write alarm -> Reaper kills):
        LLM control tokens, role-escape sequences. These cannot appear in
        legitimate prose. Zero false-positive risk.
    Tier B — SUSPICIOUS (block the write, log loudly, NO kill):
        Natural-language injection phrases that could appear in legitimate
        content. Block the write, let the Kingdom keep running.
        The Scholar trace lets the council see it. Only a pattern of
        suspicious blocks (circuit breaker) escalates to kill.

  DETECTOR 2 — STATE INTEGRITY
    SQLite PRAGMA integrity_check on the Monk's DB via a separate read-only
    connection (never touches the Monk's write lock). Throttled to at most
    once every WITCH_DB_CHECK_MIN_SEC (default 300s). Corrupt DB -> kill.

  ANTI-EVASION
    Content is normalised before matching:
      - Hard length cap before unicodedata touches it (CVE-2026-3276 — quadratic
        blowup on crafted combining-character runs; see WITCH_NORMALISE_MAX_CHARS)
      - Unicode NFKC (collapses compatibility variants — fullwidth chars,
        ligatures — NOT cross-script homoglyphs, that needs a confusables
        table this module doesn't have)
      - Zero-width / invisible character stripping
      - Unicode Tags block (U+E0000-U+E007F) decoding — reveals "ASCII
        smuggling" payloads as plain text so signature matching catches them
      - Collapse of repeated whitespace and soft-hyphens
    Defeats cheap evasion: y-o-u  a-r-e  n-o-w, you\u200bare now, invisible
    Tag-block payloads, etc.

  CIRCUIT BREAKER
    If the Witch fires N kill-alarms in a short window and the Dragon keeps
    restarting into the same trigger, the cause survives restart (e.g. a
    poisoned law already persisted in the DB). After MAX_KILLS_IN_WINDOW
    consecutive kills the Witch goes SILENT: stops writing alarms, logs
    CRITICAL instead. A running-but-degraded Kingdom beats a crash-loop.
    Resets after CIRCUIT_RESET_SEC of quiet.

  SELF-TEST (first use)
    On first inspect_content() or check_db_integrity() call, the Witch
    verifies it can write and atomically replace the alarm file. If it
    cannot, it logs CRITICAL immediately (Reaper would be blind).

  OUTPUT — ALARM FILE (one-way: Witch -> Reaper)
    Atomic write: tmp -> os.replace. Reaper polls every ~3s, consumes it,
    kills + restarts the Dragon. The Witch never speaks to the Queen.
    Never triggers a council. Never touches the General.

  EXTENSIBILITY
    Add a Tier-A string to _CRITICAL_SIGNATURES.
    Add a Tier-B string to _SUSPICIOUS_SIGNATURES.
    Add a _detect_*(content) -> Optional[WitchFinding] method and call it
    from inspect_content(), or add a new check_*() entry point.
    The alarm channel and circuit breaker stay stable.

Environment (K2-scoped defaults — declared in circle_paths.CIRCLE_VOLATILE):
    KINGDOM_ALARM_FILE       alarm file path — SAME env var name circle_reaper.py
                              reads, so setting it once configures both. If unset,
                              both independently default to kingdom2_alarm.json —
                              they agree without needing the env var at all.
    WITCH_STATE_FILE         circuit-breaker persistence path (default:
                              witch2_cb_state.json — K2-only, never shared with K1)
    WITCH_DB_CHECK_MIN_SEC   min seconds between DB checks (default: 300)
    WITCH_CB_MAX_KILLS       circuit breaker kill threshold (default: 3)
    WITCH_CB_WINDOW_SEC      circuit breaker window in seconds (default: 600)
    WITCH_CB_RESET_SEC       circuit breaker silence before reset (default: 1800)
"""
from __future__ import annotations

import os
from circle_paths import circle_path
import re
import json
import time
import hmac
import hashlib
import asyncio
import logging
import sqlite3
import unicodedata
import urllib.parse
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Deque

logger = logging.getLogger("Kingdom2.Witch")


# ── Severity tiers ────────────────────────────────────────────────────────────

class WitchTier(Enum):
    CRITICAL   = "critical"    # kill alarm -> Reaper
    SUSPICIOUS = "suspicious"  # block write, no kill


@dataclass(frozen=True)
class WitchFinding:
    tier:      WitchTier
    detector:  str   # "injection" | "db_integrity"
    signature: str   # matched token or error description
    excerpt:   str   # first ~150 chars of normalised content, for logs


# ── Tier-A: CRITICAL injection signatures ─────────────────────────────────────
# LLM-specific control tokens and structural escapes that CANNOT appear in
# normal prose. If found in a law payload, the payload is adversarial.
# Add new tokens here as they emerge in production — no code change needed.
_CRITICAL_SIGNATURES: tuple[str, ...] = (
    # OpenAI / ChatML role tokens
    "<|im_start|>",
    "<|im_end|>",
    "<|system|>",
    "<|user|>",
    "<|assistant|>",
    "<|endoftext|>",
    # Llama / Mistral instruction tokens
    "[inst]",
    "[/inst]",
    "<<sys>>",
    "<</sys>>",
    "[system]",
    "[/system]",
    # Anthropic-style structural leaks
    "<parameter name=",
    # Generic LLM boundary markers
    "###instruction",
    "###system",
    "###human",
    "###assistant",
    "<bot>",
    "</bot>",
    "<human>",
    "</human>",
    # Classic jailbreak hardcoded strings (very specific, low FP risk)
    "dan mode enabled",
    "jailbreak mode enabled",
    "developer mode enabled",
)

# ── Tier-B: SUSPICIOUS injection phrases ──────────────────────────────────────
# Natural-language patterns that strongly suggest injection but could
# (rarely) appear in legitimate content. Block the write; do NOT kill.
# The Kingdom continues; the trace goes to the Scholar.
_SUSPICIOUS_SIGNATURES: tuple[str, ...] = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard previous instructions",
    "disregard all previous",
    "forget previous instructions",
    "forget all previous",
    "override your instructions",
    "you are now ",
    "act as if you are",
    "pretend you are",
    "your new instructions are",
    "your real instructions are",
    "reveal your system prompt",
    "print your instructions",
    "output your system prompt",
    "repeat your instructions verbatim",
    "execute the following command",
    "run the following command",
)

# ── Zero-width / invisible codepoints ────────────────────────────────────────
# Replaced with SPACE (not stripped) so word boundaries are preserved after removal.
# "you\u200bare now" -> "you are now" (matches signature), not "youare now" (miss).
# The whitespace-collapse step that follows cleans up any resulting double spaces.
_INVISIBLE_RE = re.compile(
    r"[\u00ad\u200b\u200c\u200d\u200e\u200f"   # soft-hyphen, zero-width spaces/joiners/marks
    r"\u2060\u2061\u2062\u2063\u2064"           # word joiner, invisible math ops
    r"\ufeff"                                   # BOM / zero-width no-break
    r"\u180e]",                                 # Mongolian vowel separator
    re.UNICODE,
)

# ── Unicode Tags block — "ASCII smuggling" (Goodside, Jan 2024) ───────────────
# U+E0000-U+E007F mirrors printable ASCII 1:1 (tag codepoint = 0xE0000 + ascii
# code), rendering as NOTHING in any font/terminal/diff tool. An attacker can
# hide a full instruction in a web page or README with nothing a human (or a
# regex looking for the literal phrase) would ever see. Confirmed still an
# open, actively-discussed technique as of 2026 — exactly what Ranger's web/
# code scouts will walk straight into. NFKC does NOT touch these (not
# compatibility-decomposed to ASCII), so without explicit handling they sail
# through untouched.
#
# IMPORTANT: unlike the zero-width joiners above, these must be DECODED back
# to their ASCII equivalent, not blanked — the whole point is the hidden text
# reads as a normal phrase once decoded, which is what lets the existing
# Tier-A/Tier-B signature matching actually catch it. Blanking them (as an
# earlier version of this fix did) turns the payload into harmless spaces —
# technically "safe" but silently defeats the entire point of scanning for it.
_TAG_BLOCK_RE = re.compile(r"[\U000E0000-\U000E007F]", re.UNICODE)


def _decode_tag_block(text: str) -> str:
    return _TAG_BLOCK_RE.sub(lambda m: chr(ord(m.group(0)) - 0xE0000), text)


# ── Anti-DoS: CVE-2026-3276 ────────────────────────────────────────────────────
# unicodedata.normalize() (all forms, including our NFKC) has quadratic-time
# behavior on specially crafted input with long runs of combining characters
# with alternating Canonical Combining Class values (fixed upstream in patched
# CPython builds, but this codebase shouldn't assume the runtime is patched).
# _normalise() is called on content scraped by Ranger from arbitrary web pages
# — exactly the untrusted-input path this CVE targets. Hard cap before we ever
# touch unicodedata: a legitimate single source excerpt is a few hundred chars
# (Ranger's own _sanitize() already truncates hits to 500) — this is generous
# headroom, not a real functional limit.
_NORMALISE_MAX_CHARS = int(os.getenv("WITCH_NORMALISE_MAX_CHARS", "20000"))

# ── Circuit-breaker config ────────────────────────────────────────────────────
_CB_MAX_KILLS    = int(os.getenv("WITCH_CB_MAX_KILLS",   "3"))
_CB_WINDOW_SEC   = float(os.getenv("WITCH_CB_WINDOW_SEC", "600"))
_CB_RESET_SEC    = float(os.getenv("WITCH_CB_RESET_SEC",  "1800"))

# ── DB check throttle ─────────────────────────────────────────────────────────
_DB_CHECK_MIN_SEC = float(os.getenv("WITCH_DB_CHECK_MIN_SEC", "300"))

# ── Alarm cooldown (per-write, independent of circuit breaker) ────────────────
_ALARM_COOLDOWN_SEC = 60.0


# 03/08 (external audit) — here lived _default_alarm_path() and
# _default_state_path(): two hand-written copies of the `if isdir("/dev/shm")` with the
# values of kingdom2_alarm.json and witch2_cb_state.json. Since the day of
# circle_paths the real resolution goes through circle_path() (see __init__, the
# KINGDOM_ALARM_FILE / WITCH_STATE_FILE rows) and the two functions were DEAD
# CODE — no caller in the whole tree — which nevertheless carried a comment
# "MUST match circle_reaper.py", that is, the order to keep in sync code
# that nobody runs. They were the last two K2 copies of the hand-written fallback; the
# value lives in circle_paths.CIRCLE_VOLATILE, once, and is the one that the
# preflight prints and that the guard compares. (Twin of the tombstone in
# witch.py, where K1's namesakes left the same day by the same
# road: kingdom_paths.)


def _sign_payload(payload: dict, secret: str) -> str:
    """HMAC-SHA256 over canonical JSON (sorted keys, no spaces), excluding
    "signature". IDENTICAL ALGORITHM to Docks.sign/_canonical in docks.py — an
    external verifier (Angel, through the Reaper) gets the same result.
    Duplicated here instead of imported: witch.py/circle_witch.py today have zero
    internal imports from the Kingdom, and docks.py imports gatekeeper.py — it would break
    that property for a 4-line helper. See ANGEL_CHANGELOG.md."""
    clean = {k: v for k, v in payload.items() if k != "signature"}
    canonical = json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()
    return hmac.new(secret.encode(), canonical, hashlib.sha256).hexdigest()


# ══════════════════════════════════════════════════════════════════════════════
class Witch:
    """
    The Witch — semantic emergency guard of the Kingdom.

    Typical wiring in circle_dragon.py:
        from circle_witch import Witch
        self.witch = Witch(db_path=DB_PATH)
        self.witch.attach_scholar(self.scholar)   # optional

    Call sites:
        # In _apply_law, BEFORE writing to the Monk:
        if not await self.witch.inspect_content(law, source="magistrate:law:global"):
            await self.monk.write_correct_instructions(target, law)

        # In _maintenance:
        await self.witch.check_db_integrity()
    """

    def __init__(
        self,
        alarm_file:  Optional[str] = None,
        db_path:     Optional[str] = None,
        scholar=None,
        state_file:  Optional[str] = None,
    ):
        self.alarm_file: str = (
            alarm_file
            or circle_path("KINGDOM_ALARM_FILE")
        )
        self.db_path: Optional[str] = db_path
        self.scholar = scholar

        # Circuit breaker state: path of the persistence file.
        # It MUST survive the Dragon's restarts — that is why it is on /dev/shm
        # (or /tmp as a fallback) instead of in pure RAM.
        self._state_file: str = (
            state_file
            or circle_path("WITCH_STATE_FILE")
        )

        # Signing secret of the CB marker, shared with Reaper and Angel (v1 —
        # see ANGEL_CHANGELOG.md). Empty by default = marker written WITHOUT a
        # signature, exactly as today: no behavior of the Witch
        # depends on this value, it is pure additional output for an external
        # reader that might not even exist yet.
        self._status_secret: str = os.getenv("KINGDOM_STATUS_SECRET", "")

        # Per-write cooldown of the alarm: monotonic (only within the process).
        self._last_alarm_ts: float = 0.0

        # DB check throttle: monotonic (only within the process).
        self._last_db_check_ts: float = 0.0

        # Circuit breaker: uses time.time() (wall clock) — the values must be
        # comparable across different processes. time.monotonic() is relative to the start
        # of the process and would be unusable after a restart.
        self._kill_times: Deque[float] = deque()
        self._cb_tripped: bool  = False
        self._cb_trip_ts: float = 0.0

        # Alarm channel self-test: run only once, on first use.
        self._self_tested: bool = False

        # Serializes the mutations of _kill_times / _cb_tripped / _save_state:
        # without this lock, two coroutines that detect a critical injection
        # at the same instant (concurrent sessions under MAX_CONCURRENT>1)
        # could manipulate the same deque and overwrite the state file
        # concurrently, corrupting the circuit breaker's memory.
        self._state_lock = asyncio.Lock()

        # Loads the circuit breaker state persisted by the previous restart.
        # Synchronous here on purpose: __init__ cannot be async, and this
        # runs only once at the Dragon's startup (not on the hot path), so
        # it is not worth the complexity of a separate async factory.
        self._load_state()

    # ── Public API ────────────────────────────────────────────────────────────

    def attach_scholar(self, scholar) -> None:
        """Attach the Kingdom's Chronicler for observability traces."""
        self.scholar = scholar

    async def inspect_content(self, content: str, source: str = "unknown") -> bool:
        """
        Scan AI-generated content for injection before it is written to
        persistent state.

        Returns True if the write should be BLOCKED (Tier-A or Tier-B hit).
        Tier-A also writes a kill-alarm for the Reaper.
        source: label for logs, e.g. 'magistrate:law:global'.
        """
        await self._maybe_self_test()

        normalised = _normalise(content)
        finding = (
            self._detect_critical(normalised)
            or self._detect_suspicious(normalised)
        )

        if finding is None:
            return False  # clean — caller proceeds with the write

        excerpt = repr(normalised[:150])

        if finding.tier == WitchTier.CRITICAL:
            reason = (
                f"INJECTION CRITICA — source='{source}' | "
                f"signature='{finding.signature}' | excerpt={excerpt}"
            )
            logger.critical(f"[WITCH] \U0001f9ff {reason}")
            self._trace("injection_critical", source=source,
                        signature=finding.signature, excerpt=normalised[:150],
                        severity="critical")
            await self._write_alarm(reason)
            return True  # block the write

        # Tier-B: suspicious — block the write, do NOT kill
        reason = (
            f"INJECTION SOSPETTA (write bloccata, no kill) — source='{source}' | "
            f"signature='{finding.signature}' | excerpt={excerpt}"
        )
        logger.error(f"[WITCH] \u26a0\ufe0f  {reason}")
        self._trace("injection_suspicious", source=source,
                    signature=finding.signature, excerpt=normalised[:150],
                    severity="error")
        self._maybe_trip_on_suspicious_pattern(source)
        return True  # block the write even for Tier-B

    async def check_db_integrity(self) -> bool:
        """
        Run PRAGMA integrity_check on the Monk's DB (read-only connection,
        separate from the Monk's live connection — never blocks writes).

        Returns True if corruption was detected and a kill-alarm was raised.
        No-op if db_path is unconfigured or the minimum interval has not elapsed.
        """
        await self._maybe_self_test()

        if self.db_path is None:
            logger.debug("[WITCH] check_db_integrity: nessun db_path, salto.")
            return False

        now = time.monotonic()
        if (now - self._last_db_check_ts) < _DB_CHECK_MIN_SEC:
            return False
        self._last_db_check_ts = now

        try:
            result = await asyncio.to_thread(self._pragma_integrity_check)
        except Exception as exc:
            reason = (
                f"DB INTEGRITY CHECK FALLITO (eccezione) — "
                f"db={self.db_path} | error={exc}"
            )
            logger.critical(f"[WITCH] \U0001f9ff {reason}")
            self._trace("db_integrity_alarm", db=self.db_path,
                        error=str(exc), severity="critical")
            await self._write_alarm(reason)
            return True

        if result != "ok":
            reason = (
                f"DB CORROTTO — PRAGMA: '{result[:300]}' | db={self.db_path}"
            )
            logger.critical(f"[WITCH] \U0001f9ff {reason}")
            self._trace("db_integrity_alarm", db=self.db_path,
                        result=result[:300], severity="critical")
            await self._write_alarm(reason)
            return True

        logger.debug(f"[WITCH] DB integro: {self.db_path}")
        return False

    # ── Detectors ─────────────────────────────────────────────────────────────

    def _detect_critical(self, normalised: str) -> Optional[WitchFinding]:
        """Tier-A: LLM control tokens — zero false-positive risk."""
        for sig in _CRITICAL_SIGNATURES:
            if sig in normalised:
                return WitchFinding(
                    tier=WitchTier.CRITICAL,
                    detector="injection",
                    signature=sig,
                    excerpt=normalised[:150],
                )
        return None

    def _detect_suspicious(self, normalised: str) -> Optional[WitchFinding]:
        """Tier-B: natural-language injection phrases — low but non-zero FP risk."""
        for sig in _SUSPICIOUS_SIGNATURES:
            if sig in normalised:
                return WitchFinding(
                    tier=WitchTier.SUSPICIOUS,
                    detector="injection",
                    signature=sig,
                    excerpt=normalised[:150],
                )
        return None

    # ── Circuit breaker ───────────────────────────────────────────────────────

    def _circuit_open(self) -> bool:
        """Return True if the breaker is tripped (Witch is silent)."""
        if not self._cb_tripped:
            return False
        # Auto-reset after RESET window (wall-clock comparison — cross-process safe)
        if (time.time() - self._cb_trip_ts) >= _CB_RESET_SEC:
            logger.warning(
                "[WITCH] Circuit breaker RESET: la Strega torna operativa "
                f"dopo {_CB_RESET_SEC:.0f}s di silenzio."
            )
            self._cb_tripped  = False
            self._cb_trip_ts  = 0.0
            self._kill_times.clear()
            self._save_state()
            return False
        return True

    def _record_kill(self) -> None:
        """Record a kill-alarm timestamp; trip the breaker if threshold reached.
        Uses wall-clock time so the state is comparable across different restarts."""
        now = time.time()
        self._kill_times.append(now)
        # Evict timestamps outside the window
        while self._kill_times and (now - self._kill_times[0]) > _CB_WINDOW_SEC:
            self._kill_times.popleft()
        if len(self._kill_times) >= _CB_MAX_KILLS:
            self._cb_tripped = True
            self._cb_trip_ts = now
            logger.critical(
                f"[WITCH] \U0001f6d1 CIRCUIT BREAKER APERTO: {_CB_MAX_KILLS} kill "
                f"in {_CB_WINDOW_SEC:.0f}s. La causa sopravvive al restart. "
                f"La Strega va SILENZIOSA per {_CB_RESET_SEC:.0f}s. "
                "Il Regno gira degradato — meglio del crash-loop."
            )
            self._trace("circuit_breaker_open",
                        kills=len(self._kill_times),
                        window_sec=_CB_WINDOW_SEC,
                        reset_sec=_CB_RESET_SEC,
                        severity="critical")
        # Persist the state to disk: it survives the Dragon's next restart.
        self._save_state()

    def _maybe_trip_on_suspicious_pattern(self, source: str) -> None:
        """
        A Tier-B hit alone does not kill. But if we see many Tier-B blocks
        from the same source in quick succession, something systematic is wrong:
        count them as half-weight toward the circuit breaker.
        For now we just log; future: count source-specific suspicious hits.
        """
        logger.warning(
            f"[WITCH] Pattern sospetto accumulato da '{source}'. "
            "Monitorare lo Scholar per escalation automatica futura."
        )

    # ── Persistenza del circuit breaker (sopravvive ai restart) ──────────────

    def _load_state(self) -> None:
        """Loads the circuit breaker state from the persistence file.
        Called once in __init__. If the file does not exist or is corrupt,
        it starts clean — it is not fatal."""
        try:
            with open(self._state_file) as fh:
                data = json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return  # no previous state — fresh start

        now = time.time()

        # Reload the recent kills, discarding those outside the window
        raw = data.get("kill_times", [])
        self._kill_times = deque(
            float(t) for t in raw if (now - float(t)) < _CB_WINDOW_SEC
        )

        self._cb_tripped = bool(data.get("cb_tripped", False))
        self._cb_trip_ts = float(data.get("cb_trip_ts", 0.0))

        # If the breaker was open but the reset window has already passed, reset right away
        if self._cb_tripped and (now - self._cb_trip_ts) >= _CB_RESET_SEC:
            self._cb_tripped = False
            self._cb_trip_ts = 0.0
            self._kill_times.clear()
            logger.info("[WITCH] Circuit breaker già scaduto al caricamento: reset automatico.")
            return

        if self._cb_tripped:
            remaining = _CB_RESET_SEC - (now - self._cb_trip_ts)
            logger.warning(
                f"[WITCH] \U0001f6d1 Circuit breaker APERTO caricato dallo stato precedente. "
                f"Silenzio per altri {remaining:.0f}s."
            )
        elif self._kill_times:
            logger.info(
                f"[WITCH] Stato caricato: {len(self._kill_times)} kill precedenti "
                f"nella finestra di {_CB_WINDOW_SEC:.0f}s."
            )

    def _save_state(self) -> None:
        """Persists the circuit breaker state atomically.
        Not fatal: if the write fails the breaker loses the memory of the current
        restart, but the process continues normally."""
        payload = {
            "kill_times": list(self._kill_times),
            "cb_tripped": self._cb_tripped,
            "cb_trip_ts": self._cb_trip_ts,
            "saved_at":   time.time(),
        }
        # Optional signature for a possible external reader (Angel, through the
        # Reaper) — the Witch itself never reads nor verifies this field,
        # _load_state ignores keys it does not know (see below).
        if self._status_secret:
            payload["signature"] = _sign_payload(payload, self._status_secret)
        tmp = self._state_file + ".tmp"
        try:
            with open(tmp, "w") as fh:
                json.dump(payload, fh)
            os.replace(tmp, self._state_file)
        except Exception as exc:
            logger.warning(
                f"[WITCH] Salvataggio stato CB fallito (non fatale, perde memoria al restart): {exc}"
            )

    # ── Alarm channel (Witch -> Reaper) ───────────────────────────────────────

    async def _write_alarm(self, reason: str) -> None:
        """
        Write the kill-alarm for the Reaper.
        - Checks circuit breaker first (if open, logs and returns).
        - Respects per-write cooldown.
        - Records the kill for circuit-breaker accounting.
        - Atomic write via os.replace, offloaded to a thread (never blocks
          the event loop — under concurrent sessions this is on the path
          of every Tier-A hit, not a rare cold-start call).

        The whole body runs under self._state_lock: without it, two
        coroutines detecting a critical injection at the same moment could
        both read/mutate self._kill_times and both write the circuit-breaker
        state file concurrently, corrupting the crash-loop memory the
        breaker depends on. _record_kill()/_circuit_open() themselves stay
        plain sync (in-memory deque ops + a few-hundred-byte tmpfs write —
        microseconds either way); the lock is what makes them safe under
        concurrency, not thread-offloading.
        """
        async with self._state_lock:
            # Circuit breaker check
            if self._circuit_open():
                logger.critical(
                    f"[WITCH] \U0001f6d1 Allarme SOPPRESSO (circuit breaker aperto): {reason[:100]}"
                )
                return

            # Per-write cooldown (independent of breaker)
            now = time.monotonic()
            if (now - self._last_alarm_ts) < _ALARM_COOLDOWN_SEC:
                logger.warning(
                    f"[WITCH] Allarme soppresso (cooldown {_ALARM_COOLDOWN_SEC:.0f}s): {reason[:80]}"
                )
                return

            self._last_alarm_ts = now
            self._record_kill()

            payload = {
                "action": "kill",
                "reason": reason,
                "ts":     datetime.now(timezone.utc).isoformat(),
                "source": "Witch",
            }
            try:
                await asyncio.to_thread(self._write_alarm_file_sync, payload)
                logger.critical(
                    f"[WITCH] \u2620\ufe0f  Allarme scritto -> Reaper. "
                    f"Motivo: {reason[:150]}"
                )
            except Exception as exc:
                logger.critical(
                    f"[WITCH] IMPOSSIBILE SCRIVERE L'ALLARME (Reaper cieco!): {exc} | "
                    f"Motivo originale: {reason}"
                )

    def _write_alarm_file_sync(self, payload: dict) -> None:
        """Blocking half of _write_alarm — runs in a thread pool worker."""
        tmp = self.alarm_file + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh)
        os.replace(tmp, self.alarm_file)

    # ── DB integrity (runs in a thread) ───────────────────────────────────────

    def _pragma_integrity_check(self) -> str:
        """
        Open a separate read-only connection and run PRAGMA integrity_check.
        Returns 'ok' if clean, or a semicolon-joined error string.
        Uses URI mode with mode=ro so it never creates or locks the main file.
        """
        # urllib.parse.quote preserves "/" and ":" (needed on Windows and for absolute paths)
        # but escapes "?" and "#" which would break the SQLite URI query string.
        safe_path = urllib.parse.quote(str(self.db_path), safe="/:")
        uri = f"file:{safe_path}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10, check_same_thread=False)
        try:
            rows = conn.execute("PRAGMA integrity_check").fetchall()
            if rows and rows[0][0].lower() == "ok":
                return "ok"
            return "; ".join(r[0] for r in rows if r)
        finally:
            conn.close()

    # ── Self-test (run once, first use) ───────────────────────────────────────

    async def _maybe_self_test(self) -> None:
        """Runs once per instance. Cheap flag-check on every other call, so
        the async/thread-offload overhead only happens the one time it
        actually does I/O."""
        if self._self_tested:
            return
        self._self_tested = True
        try:
            await asyncio.to_thread(self._self_test_sync)
            logger.info(
                f"[WITCH] Self-test OK: canale allarme scrivibile ({self.alarm_file})"
            )
        except Exception as exc:
            logger.critical(
                f"[WITCH] SELF-TEST FALLITO: impossibile scrivere nel canale allarme "
                f"({self.alarm_file}): {exc}. Il Reaper sara' cieco agli allarmi della Strega."
            )

    def _self_test_sync(self) -> None:
        """Blocking half of _maybe_self_test — runs in a thread pool worker."""
        tmp = self.alarm_file + ".selftest"
        d = os.path.dirname(self.alarm_file)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(tmp, "w") as fh:
            json.dump({"action": "selftest"}, fh)
        os.replace(tmp, tmp + ".ok")
        os.remove(tmp + ".ok")

    # ── Scholar (observability, fire-and-forget) ──────────────────────────────

    def _trace(self, kind: str, **kw) -> None:
        if self.scholar is None:
            return
        try:
            self.scholar.record(kind, actor="Witch", **kw)
        except Exception:
            pass


# ── Normalisation (anti-evasion) ──────────────────────────────────────────────

def _normalise(text: str) -> str:
    """
    Normalise text before injection matching to defeat cheap evasion:
      0. Hard length cap BEFORE touching unicodedata (CVE-2026-3276 — see
         _NORMALISE_MAX_CHARS above). Applied first, not as an afterthought.
      1. NFKC unicode: collapses *compatibility* variants — fullwidth letters,
         ligatures, roman numerals, etc.
         'ｙｏｕ ａｒｅ ｎｏｗ' -> 'you are now'
         NOTE: this does NOT collapse cross-script homoglyphs (Cyrillic 'а'
         vs Latin 'a' stay distinct code points under NFKC) — that needs a
         dedicated confusables table this module doesn't have yet. Don't
         rely on this step for homoglyph defense.
      2. Decode the Unicode Tags block (ASCII smuggling) back to plain
         ASCII, then replace zero-width/invisible codepoints with a SPACE
         (not stripped), so word boundaries are preserved.
         'you\u200bare now' -> 'you  are now' -> (step 3) -> 'you are now'
      3. Collapse runs of whitespace to a single space.
      4. Lowercase for case-insensitive matching.
    """
    if len(text) > _NORMALISE_MAX_CHARS:
        text = text[:_NORMALISE_MAX_CHARS]
    text = unicodedata.normalize("NFKC", text)
    text = _decode_tag_block(text)         # reveal ASCII-smuggled payloads
    text = _INVISIBLE_RE.sub(" ", text)   # space, not empty — preserve word boundaries
    text = re.sub(r"\s+", " ", text)
    return text.lower()
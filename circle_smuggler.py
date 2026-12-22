"""
circle_smuggler.py — The Smuggler (provider-agnostic ModelRouter), K2's own copy.

Forked from K1's smuggler.py. Renamed with the circle_ prefix because K1 and
K2 can be loaded from the same folder/path — two modules both named
"smuggler.py" would collide. Same convention as every other K2 fork
(circle_king.py, circle_dragon.py, circle_alchemist.py, circle_monk.py...).

He moves work across borders: many providers, many free keys, one budget.
Layers (each independently testable):
  1. ProviderAdapter      -> normalizes heterogeneous `usage` envelopes into one
                             NormalizedUsage, then prices it. (Anthropic has no
                             `choices`; Gemini uses `usageMetadata`; DeepSeek puts
                             cache hit/miss at top level; OpenRouter returns `cost`.)
  2. RateLimitGovernor    -> in-RAM RPM/TPM/RPD token-buckets per (provider,key),
                             key rotation, and a 429/5xx circuit-breaker cooldown.
                             Self-contained bucket (no aiolimiter dependency).
  3. budget per role      -> asyncio.Lock-guarded spend caps (carried over from v1).
  4. HeuristicRouter      -> O(1) cold-start difficulty estimate (free vs paid),
                             plus post-hoc confidence escalation. This is the
                             BOOTSTRAP; a self-learning kNN router (trained on past
                             escalations stored in SQLite) replaces it next.

The actual network call is an injectable `transport`, so routing/fallback/budget
are testable offline. `openai_transport` (lazy `openai` import) is the default.
"""
from __future__ import annotations

import os
import re
import json
import math
import time
import asyncio
import logging
import sqlite3
import hashlib
from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional, Callable, Awaitable

try:
    import numpy as np
except ImportError:  # numpy is only needed for the kNN router
    np = None

logger = logging.getLogger("Kingdom2.Smuggler")


# =====================================================================
# 1. USAGE NORMALIZATION + COST
# =====================================================================
@dataclass
class NormalizedUsage:
    prompt_uncached: int = 0
    prompt_cached_read: int = 0
    prompt_cached_write: int = 0
    completion_base: int = 0
    completion_reasoning: int = 0


class ProviderAdapter:
    """Base: prices a NormalizedUsage from a per-model rate table (USD / 1M tokens)."""
    def normalize(self, response: Dict[str, Any]) -> NormalizedUsage:  # noqa: D401
        raise NotImplementedError

    def cost(self, usage: NormalizedUsage, rates: Dict[str, float], response: Dict[str, Any]) -> float:
        m = 1_000_000
        return (
            usage.prompt_uncached / m * rates.get("input", 0.0)
            + usage.prompt_cached_read / m * rates.get("cache_read", 0.0)
            + usage.prompt_cached_write / m * rates.get("cache_write", 0.0)
            + usage.completion_base / m * rates.get("output", 0.0)
            + usage.completion_reasoning / m * rates.get("output_reasoning", rates.get("output", 0.0))
        )


def _n(d: Dict[str, Any], key: str, default: Any = 0) -> Any:
    """Like d.get(key, default), but it also treats `null` as absent.

    `dict.get(k, 0)` returns the default only if the KEY IS MISSING: if the
    provider sends the key with the JSON value null (DashScope/Qwen does it on
    `cached_tokens` when there is no cache hit, Gemini on `thoughtsTokenCount`),
    the value is None and it travels all the way to `prompt - cached` -> TypeError.
    The nested dicts were already defended with `or {}`; the scalar values
    inside them were not. Diagnosed on K1 (the Doctor was dying on dashscope) and
    ported here: the shape of the defect is identical, line by line."""
    v = d.get(key, default)
    return default if v is None else v


class OpenAICompatAdapter(ProviderAdapter):
    """OpenAI, Groq, Mistral, vLLM — `usage` with nested details."""
    def normalize(self, response):
        u = response.get("usage", {}) or {}
        pd = u.get("prompt_tokens_details", {}) or {}
        cd = u.get("completion_tokens_details", {}) or {}
        prompt = _n(u, "prompt_tokens")
        cached = _n(pd, "cached_tokens")
        reasoning = _n(cd, "reasoning_tokens")
        completion = _n(u, "completion_tokens")
        base = max(0, completion - reasoning)
        # A0bis (03/10) — twin of smuggler.OpenAICompatAdapter: the
        # reasoning that Gemini puts only in `total_tokens` enters the count.
        # On a response of OpenAI shape the difference is zero.
        total = _n(u, "total_tokens")
        if (not reasoning and isinstance(total, (int, float)) and isinstance(prompt, (int, float))
                and isinstance(completion, (int, float)) and total > prompt + completion):
            reasoning = int(total - prompt - completion)
            base = completion
        return NormalizedUsage(
            prompt_uncached=max(0, prompt - cached),
            prompt_cached_read=cached,
            prompt_cached_write=_n(pd, "cache_write_tokens"),
            completion_base=base,
            completion_reasoning=reasoning,
        )


class DeepSeekAdapter(ProviderAdapter):
    """Top-level cache hit/miss; prompt_tokens == hit + miss."""
    def normalize(self, response):
        u = response.get("usage", {}) or {}
        cd = u.get("completion_tokens_details", {}) or {}
        hit = _n(u, "prompt_cache_hit_tokens")
        miss = _n(u, "prompt_cache_miss_tokens", _n(u, "prompt_tokens"))
        reasoning = _n(cd, "reasoning_tokens", _n(u, "reasoning_tokens"))
        completion = _n(u, "completion_tokens")
        return NormalizedUsage(
            prompt_uncached=miss,
            prompt_cached_read=hit,
            completion_base=max(0, completion - reasoning),
            completion_reasoning=reasoning,
        )


class AnthropicAdapter(ProviderAdapter):
    """No `choices`; three-state input cache."""
    def normalize(self, response):
        u = response.get("usage", {}) or {}
        return NormalizedUsage(
            prompt_uncached=_n(u, "input_tokens"),
            prompt_cached_read=_n(u, "cache_read_input_tokens"),
            prompt_cached_write=_n(u, "cache_creation_input_tokens"),
            completion_base=_n(u, "output_tokens"),
            completion_reasoning=0,
        )


class GeminiAdapter(ProviderAdapter):
    """
    `usageMetadata` instead of `usage`. The thorny part: whether candidatesTokenCount
    already includes thoughtsTokenCount depends on the endpoint and can shift between
    model versions. Rather than always guessing (which risks silent double-billing),
    `mode` can be pinned when you know your endpoint:
      'developer' -> candidates INCLUDES thoughts (subtract to get base)
      'vertex'    -> candidates EXCLUDES thoughts (output = candidates + thoughts)
      'auto'      -> heuristic (only when you genuinely don't know)
    """
    def __init__(self, mode: str = "auto"):
        self.mode = mode

    def normalize(self, response):
        u = response.get("usageMetadata", {}) or {}
        cached = _n(u, "cachedContentTokenCount")
        prompt = _n(u, "promptTokenCount")
        thoughts = _n(u, "thoughtsTokenCount")
        out = _n(u, "candidatesTokenCount")
        if self.mode == "vertex":
            base_out = out                      # candidates excludes thoughts
        elif self.mode == "developer":
            base_out = max(0, out - thoughts)   # candidates includes thoughts
        else:  # auto
            base_out = out if thoughts > out else max(0, out - thoughts)
        return NormalizedUsage(
            prompt_uncached=max(0, prompt - cached),
            prompt_cached_read=cached,
            completion_base=base_out,
            completion_reasoning=thoughts,
        )


class OpenRouterAdapter(OpenAICompatAdapter):
    """Tokens like OpenAI, but trust OpenRouter's own `cost` field when present.

    WHERE THAT FIELD LIVES (fixed 21/09). OpenRouter reports the real cost
    INSIDE the `usage` object — `usage.cost`, USD — on every response; the
    `usage: {include: true}` request parameter is deprecated and has no effect.
    This class used to look for a TOP-LEVEL `response["cost"]`, which OpenRouter
    does not send: the lookup never matched, so every OpenRouter slot here was
    priced from the rate table — or from nothing, i.e. $0, when no rate was
    written. The Palace had it right: princess_alchemist.py:324 and
    maid.py:554 both read usage["cost"].
    Twin file: smuggler.py (K1).
    """
    def cost(self, usage, rates, response):
        reported = None
        if isinstance(response, dict):
            u = response.get("usage")
            if isinstance(u, dict):
                reported = u.get("cost")
            if reported is None:
                # Kept as a fallback: it is where this code used to look, and a
                # gateway that lifts the field to the top level costs nothing.
                reported = response.get("cost")
        if reported is not None:
            try:
                value = float(reported)
            except (ValueError, TypeError):
                value = None
            # Item 263a (24/11): a reported cost that is not a finite, non-negative
            # number is not a cost. `nan` made the role's spent_usd nan, and the cap
            # check `spent >= cap` is always False on nan: the cap stayed off for the
            # whole window. A negative value reopened it. Both fall back to the rates,
            # like a malformed value.
            if value is not None and math.isfinite(value) and value >= 0:
                return value
            logger.warning(f"[SMUGGLER] OpenRouter reported cost {reported!r} is not "
                           f"a finite non-negative number: priced from rates instead.")
        return super().cost(usage, rates, response)


ADAPTERS: Dict[str, ProviderAdapter] = {
    "openai": OpenAICompatAdapter(), "groq": OpenAICompatAdapter(),
    "mistral": OpenAICompatAdapter(), "vllm": OpenAICompatAdapter(),
    "deepseek": DeepSeekAdapter(), "anthropic": AnthropicAdapter(),
    # NOTE: "gemini" maps to OpenAICompatAdapter, not GeminiAdapter, because
    # every Gemini call in this project goes through the OpenAI-compat
    # endpoint (.../v1beta/openai/) via openai_transport — confirmed live:
    # the [SMUGGLER-DIAG] empty-content log showed a plain "usage" key
    # (prompt_tokens/completion_tokens), not native "usageMetadata". Feeding
    # that response to GeminiAdapter silently zeroed Gemini's cost tracking.
    # GeminiAdapter stays defined and available for if/when a native Gemini
    # transport (generativelanguage.googleapis.com, not /openai/) is added —
    # register it under a distinct provider tag then, e.g. "gemini-native".
    "gemini": OpenAICompatAdapter(), "openrouter": OpenRouterAdapter(),
}


# =====================================================================
# 1bis. THE SIGNATURE OF THE ERROR — the metadata go AT THE HEAD
# =====================================================================
# WHY IT EXISTS. OpenRouter is an intermediary: when the upstream provider
# fails, OpenRouter WRAPS that error inside `error.metadata` and puts on top
# a transport code of its own. A DeepSeek-via-OpenRouter with the credit
# exhausted therefore arrives as "502 Provider returned error" — and whoever classifies
# by reading only the first level writes *temporary outage*: the report
# says to wait while the problem is a bill. On the most used provider
# of the kingdom, it is the nine causal rules that all switch off together.
#
# AT THE HEAD, not at the tail: `Alchemist.register_call` cuts `error` to 400
# characters and this cuts `str(e)` to _ERR_TAIL_MAX. The informative part is
# the deepest one, so it is the first to die in the cut if it is left where it
# is. It is extracted and brought to the front.
#
# THE KEYS ARE SORTED, and it is not pedantry: since the Alchemist groups
# failures on the EXACT TEXT (`failure_causes`), two equal dicts with a
# different iteration order would become two distinct causes. A stable order
# is part of the contract, not aesthetics.
_ERR_HEAD_MAX = 200      # how much room is granted to the metadata at the head
_ERR_TAIL_MAX = 300      # the first-level message, as before
_ERR_VALUE_MAX = 120     # per single value, or `raw` eats the whole head

# Metadata keys that do NOT describe the failure and do not go in the signature.
# `flagged_input` is the user's PROMPT sent back by moderation:
# it would enter the ledger (it is not its place) and, worse, would carry
# arbitrary text inside the string that somebody else classifies — a prompt that
# contains the word "timeout" would make a moderation failure come out as a
# timeout. An error is not judged on its input.
#
# SAME RULE, second family (audit 09/08, D3): the IDENTIFIERS.
# `request_id`, `trace_id`, a timestamp — they identify the REQUEST, not the
# failure, and change at every call. Since `failure_causes` groups on the
# exact text, a volatile id at the head splits the same failure into N causes of
# one line each: measured, 100 IDENTICAL credit failures came out as
# `distinct_errors=100`, cap 12, sample 0.12 — "too thin" on the healthiest
# possible signal, on exactly the provider the signature exists for. Excluding a
# KEY is not normalizing the message: the text that remains is read, not
# deduced. The twin inside `raw` (an id drowned IN the upstream body) stays:
# there the valve is the cap + `sampled`, as designed.
_ERR_META_ESCLUSE = frozenset({
    "flagged_input", "prompt", "input", "messages",
    "id", "request_id", "trace_id", "span_id",
    "timestamp", "created", "created_at", "ts",
})
# The composite variants (`provider_request_id`, `upstream_id`, ...) are caught by the
# suffix: what ends in `_id` identifies, by construction of the name.
def _err_chiave_esclusa(k: Any) -> bool:
    return k in _ERR_META_ESCLUSE or (isinstance(k, str) and k.endswith("_id"))


# THE ORDER OF THE KEYS SERVES TWO DIFFERENT THINGS, and each of the two revisions
# solved one:
#   (1) STABILITY. Since `failure_causes` groups on the EXACT TEXT, two equal
#       dicts with a different iteration order would become two distinct
#       causes. `sorted(..., key=str)` takes care of it.
#   (2) PRIORITY. The head is CUT at _ERR_HEAD_MAX, so the order decides
#       WHAT SURVIVES the cut.
# ⚠ The alphabet alone gave (1) and not (2), and was worse than useless: `raw` — the
# message of the UPSTREAM provider, the only field that says whether it is a bill —
# sits at the bottom of the alphabet. Measured on an OpenRouter error with eight
# metadata: `raw` cut away, at the head remained `headers_seen=x-ratelimit,...`
# and an exhausted credit came out classified `rate_limit`. Not ignorance:
# WRONG — that is, the very failure this block exists to avoid, produced
# by the block itself.
# ⚠⚠ And it has already been lost once in a merge: the D1/D3 revision was born on a
# base that did not yet have this list, and bringing it in without
# putting the list back made `rate_limit` return silently — green on all the
# benches but one. The two fixes are ORTHOGONAL and BOTH are needed.
# As deterministic as `sorted()`: a fixed list is a fixed order.
_ERR_META_PRIORITA = (
    "raw",            # the upstream provider's error, verbatim: it IS the cause
    "provider_code",  # its code, when the intermediary extracts it
    "error_type",
    "reasons",        # moderation: why it was blocked
    "provider_name",  # who really failed
)


def _err_chiavi_ordinate(meta: Dict[str, Any]) -> List[Any]:
    """First the fields that classify, then the alphabet. See the note above."""
    resto = sorted((k for k in meta if k not in _ERR_META_PRIORITA), key=str)
    return [k for k in _ERR_META_PRIORITA if k in meta] + resto


def _error_body(e: BaseException) -> Optional[Dict[str, Any]]:
    """The JSON body of the error, IF somebody has already parsed it.

    No network call is made and the socket is not re-read: we look at
    `e.body` (the openai SDK already puts it there parsed) and, if it is missing, we try
    `e.response.json()` on the response that the exception carries along. If there is
    nothing, `None` — and the signature stays as before, which is the
    behavior of today. A body that has not arrived is never guessed."""
    # `getattr(..., None)` is NOT enough: the default covers AttributeError, not a
    # `property` that raises something else. A hostile exception — or an SDK that computes
    # `body` lazily and fails — would blow up the branch that exists to
    # record a blowup. Found by the bench, not by reasoning.
    try:
        b = getattr(e, "body", None)
        if isinstance(b, dict):
            return b
    except Exception:
        pass
    try:
        resp = getattr(e, "response", None)
        if resp is not None:
            j = resp.json()
            if isinstance(j, dict):
                return j
    except Exception:
        pass
    return None


def _err_valore(v: Any, mask: bool = False) -> str:
    """A metadata value rendered as a compact, truncated string."""
    if isinstance(v, (str, int, float, bool)):
        s = str(v)
    else:
        try:
            s = json.dumps(v, separators=(",", ":"), sort_keys=True, default=str)
        except Exception:
            s = str(v)
    s = " ".join(s.split())          # no newlines: a log line is a line
    if mask:
        s = _mask_secrets(s)         # BEFORE the cut, see `_mask_secrets`
    return s[:_ERR_VALUE_MAX]


# 22/12 (Valkyrie, C3): what an error says goes to the LOG at every failed attempt, and a
# provider can bounce a key back inside its own message. The ledger keeps the signature as
# it is (it is a contract, and a database); a log line is read by more eyes. The patterns
# of the models' probe, with one difference (22/12, Lab k2rev-p4): `Bearer` in any case —
# an auth scheme is case-insensitive and a gateway echoes the header as it likes.
# It is a mask BY SHAPE: a key of a shape that is not here (another prefix under 32
# characters, a `.` `/` `+` `=` inside, a key the provider echoes cut short) passes.
# It never raises: it sits in the error branches.
_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{6,}|gsk_[A-Za-z0-9_\-]{6,}|AIza[0-9A-Za-z_\-]{10,}|"
                        r"(?i:Bearer)\s+[A-Za-z0-9._\-]{8,}|[A-Za-z0-9_\-]{32,})")


def _mask_secrets(text: Any) -> str:
    """`text` with anything that looks like a key replaced by `<masked>`.

    It must see the text BEFORE any cut (22/12, Valkyrie N1): a key made only of
    letters and digits is recognized by its length, and one cut short of 32
    characters by `_err_testo` or `_err_valore` went through as plain text. The
    roads that lead to the log ask those two for `mask=True`; the ledger does not,
    and its signature stays what it was. Same text in the twin."""
    try:
        return _SECRET_RE.sub("<masked>", text if isinstance(text, str) else str(text))
    except Exception:
        return "<unreadable>"


def _err_testo(e: Any, max_len: int, mask: bool = False) -> str:
    """A `str(e)` that cannot blow up. The default of `getattr` covered
    AttributeError and not a hostile `property` (see `_error_body`); here it is
    the same hole one floor up — a `__str__` that raises blows up the
    branch that exists to RECORD a blowup, and with it the round of the
    chain dies: measured, the first hostile model left the second never tried.
    Found by the audit with the counter-field, not by reasoning."""
    try:
        s = str(e)
        if mask:
            s = _mask_secrets(s)     # BEFORE the cut, see `_mask_secrets`
        return s[:max_len]
    except Exception:
        try:
            return f"<{type(e).__name__}: __str__ illeggibile>"
        except Exception:
            return "<__str__ illeggibile>"


def error_signature(e: BaseException, status: Any = 0, mask: bool = False) -> str:
    """The string that ends up in the ledger for a transport failure.

        http502: provider=DeepSeek code=402 raw={"error":{"message":"Insufficient Balance"...}} | Error code: 502 - ...

    What it carries at the head: EVERYTHING that is in `error.metadata`, plus `type` and
    `code` of the `error` level when present. Field names decided from
    memory are not searched for — what has arrived is taken. The documentation of
    an intermediary changes; a dictionary that was read does not.

    What it does NOT do: it does not normalize, rewrite or translate. The classification
    is the Inspector's job and lives in one place only; here the datum is carried
    as far as where it can read it. If the body is missing or has no metadata, the
    signature is identical to the one before — no kingdom changes behavior
    for a provider that wraps nothing.

    NEVER RAISES, and this time literally (audit 09/08, D1): `str(e)` is
    armored (`_err_testo` — a hostile `__str__` broke the round of the chain
    at the first model), `sorted` holds up on non-string keys (`key=str`), and an outer
    belt covers what no bench has imagined yet. An error branch
    cannot itself be an error — now it is a fact of the code, not a sentence of the
    docstring."""
    try:
        testa: List[str] = []
        corpo = _error_body(e)
        # 11/10 (plancia: the DashScope 403 and the Groq 429 both had an
        # empty head). The openai SDK puts in `e.body` the INNER dictionary, already
        # peeled (`_client._make_status_error`: `body.get("error", body)`), not
        # `{"error": {...}}`: the outer shape arrives only from the fallback
        # `e.response.json()`. Reading only `corpo["error"]` left the head empty
        # for every supplier in OpenAI format, and the bench did not see it because it
        # faked the outer shape. Both are read.
        err = None
        if isinstance(corpo, dict):
            err = corpo["error"] if isinstance(corpo.get("error"), dict) else corpo
        if isinstance(err, dict):
            for campo in ("type", "code"):
                v = err.get(campo)
                if v not in (None, ""):
                    testa.append(f"{campo}={_err_valore(v, mask)}")
            meta = err.get("metadata")
            if isinstance(meta, dict):
                # Stable AND prioritized: `key=str` holds up on non-string keys
                # (TypeError on mixed `<`), the priority list makes sure
                # that the cut of the head eats the decorative tail instead of
                # the proof. Both are needed — see the note on
                # `_ERR_META_PRIORITA`.
                for k in _err_chiavi_ordinate(meta):
                    if _err_chiave_esclusa(k):
                        continue
                    v = meta[k]
                    if v in (None, "", [], {}):
                        continue
                    # The NAME too, before the head is cut: it is text of the provider
                    # like its value.
                    nome = _mask_secrets(k) if mask else k
                    testa.append(f"{nome}={_err_valore(v, mask)}")
        prefisso = f"http{status or '?'}: "
        coda = _err_testo(e, _ERR_TAIL_MAX, mask)
        # The echo is cut ONLY if something of the body has arrived at the head: with an empty
        # head the cut threw away the only copy of the reason (11/10, "<body at the head>"
        # with an empty head on the planner's 403 and 429).
        if corpo is not None and testa:
            # The body that the SDK BOUNCES back in its own message (`Error code:
            # N - {body}`) is the same dictionary just read and brought to the
            # head: keeping it at the tail too is duplication — and duplication with
            # a volatile id inside is fragmentation through the back door.
            # Found by bench [8], rule 8: the first fix excluded the
            # keys only at the head, and the counter-field came out RED because
            # the id came back in by bounce. The cut is made AT the body, with a
            # constant marker in place of the echo; what is not the body — the text
            # of a gateway, a free message — stays INTACT: here we do not
            # rewrite anything that we have not already written ourselves by reading it.
            # A measurable bonus: the echo was eating half of the 400 of the ledger.
            i = coda.find(" - {")
            if i > 0:
                coda = coda[:i] + " - <corpo in testa>"
        if not testa:
            firma = prefisso + coda
        else:
            firma = prefisso + " ".join(testa)[:_ERR_HEAD_MAX] + " | " + coda
        # `mask` is asked by the LOG, never by the ledger: names, values and tail were
        # masked before their cuts; this last pass is for what got into the signature
        # by a road nobody listed (the status, a joint).
        return _mask_secrets(firma) if mask else firma
    except Exception:
        # OUTER BELT. If we get here there is a case that the benches do not
        # cover yet: the signature degrades to an HONEST marker (it is a real cause:
        # "the signature could not be read") instead of letting the chain
        # fallback die while describing its first link.
        return "http?: <error_signature fallita: " + _err_testo(e, 80, mask) + ">"


# =====================================================================
# 2. RATE-LIMIT GOVERNANCE (self-contained token bucket, no aiolimiter)
# =====================================================================
class _Bucket:
    def __init__(self, max_rate: float, period: float):
        self.capacity = float(max_rate)
        self.tokens = float(max_rate)
        self.rate = max_rate / period if period else float("inf")
        self.updated = time.monotonic()

    def _refill(self):
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
        self.updated = now

    def has(self, amount: float) -> bool:
        self._refill()
        return self.tokens >= amount

    def eta(self, amount: float) -> float:
        """Seconds until `amount` tokens are available (0 if already there)."""
        self._refill()
        if self.tokens >= amount:
            return 0.0
        if self.rate <= 0:
            return float("inf")
        return (amount - self.tokens) / self.rate

    def take(self, amount: float):
        self._refill()
        self.tokens -= amount


class KeyState:
    def __init__(self, key: str, rpm: int, tpm: int, rpd: int):
        self.key = key
        self.rpm = _Bucket(rpm, 60)
        self.tpm = _Bucket(tpm, 60)
        self.rpd = _Bucket(rpd, 86400)
        self.cooldown_until = 0.0

    def available(self, est_tokens: int) -> bool:
        if time.time() < self.cooldown_until:
            return False
        return self.rpm.has(1) and self.rpd.has(1) and self.tpm.has(est_tokens)

    def wait_eta(self, est_tokens: int) -> float:
        """Seconds until this key could serve the request (inf if in cooldown / RPD-dry)."""
        cd = max(0.0, self.cooldown_until - time.time())
        if cd > 0:
            return float("inf")  # don't wait out a circuit-breaker; rotate instead
        if not self.rpd.has(1):
            return float("inf")  # daily cap is not worth waiting on
        return max(self.rpm.eta(1), self.tpm.eta(est_tokens))

    def reserve(self, est_tokens: int):
        self.rpm.take(1); self.rpd.take(1); self.tpm.take(est_tokens)

    def cooldown(self, seconds: float):
        # It never SHORTENS a rest already running: a 5xx that lands on a key resting
        # for a rejection (a call that was already on the wire) would bring it back
        # into the rotation after 60 seconds.
        self.cooldown_until = max(self.cooldown_until, time.time() + seconds)


def _auth_cooldown_seconds(value: Any = None) -> float:
    """SMUG_AUTH_COOLDOWN as seconds: how long a key rests after the provider rejected
    it (HTTP 401). Missing, empty or blank = 900. 0 = off. A value that is not a number raises
    at construction, like SMUG_CB_COOLDOWN. A number that is not finite or is negative
    falls back to 900 AND SAYS SO: `nan` or `-5` would switch the cure off in silence,
    `inf` would never give the key back."""
    raw = os.getenv("SMUG_AUTH_COOLDOWN") if value is None else value
    if raw is None or isinstance(raw, str):
        # empty or blank = 900 from the variable AND from the argument (22/12, Lab k2rev-p4:
        # the argument raised where the docstring says 900)
        raw = (raw or "").strip() or "900"
    seconds = float(raw)
    if not math.isfinite(seconds) or seconds < 0:
        logger.warning(f"[SMUGGLER] SMUG_AUTH_COOLDOWN={raw!r} is not a number of seconds "
                       f"(finite, 0 or more): using 900.")
        return 900.0
    return seconds


class RateLimitGovernor:
    def __init__(self, max_wait: float = 2.5, auth_cooldown: Optional[float] = None):
        self._pools: Dict[str, List[KeyState]] = {}
        self._rr: Dict[str, int] = {}
        self._lock = asyncio.Lock()
        self.max_wait = max_wait  # if the refill is within this, wait instead of paying
        # SMUG_AUTH_COOLDOWN = seconds a key rests after the provider REJECTED it
        # (HTTP 401). Default 900; 0 = off, the key stays in the rotation as before.
        # Read through `_auth_cooldown_seconds`.
        self.auth_cooldown = _auth_cooldown_seconds(auth_cooldown)

    def add_keys(self, provider: str, keys_config: List[Dict[str, Any]]):
        pool = self._pools.setdefault(provider, [])
        for cfg in keys_config:
            # A pool is a SET of keys (22/12, Lab k2rev-p4). The same key twice was two
            # turns of the round-robin for one key, and a rest reached the first copy
            # only: with [dead, dead, good] the dead key kept taking calls for ever. The
            # two setups already add a key once; this holds for every other caller. The
            # first limits given for a key stay.
            if any(ks.key == cfg["key"] for ks in pool):
                continue
            pool.append(KeyState(cfg["key"], cfg.get("rpm", 60), cfg.get("tpm", 60000), cfg.get("rpd", 1000)))
        self._rr.setdefault(provider, 0)

    async def acquire_key(self, provider: str, est_tokens: int) -> str:
        wait_for = 0.0
        async with self._lock:
            pool = self._pools.get(provider) or []
            if not pool:
                raise ValueError(f"Provider '{provider}' not configured in the Governor.")
            n = len(pool)
            start = self._rr.get(provider, 0)

            # Pass 1: a key with capacity right now.
            for i in range(n):
                ks = pool[(start + i) % n]
                if ks.available(est_tokens):
                    ks.reserve(est_tokens)
                    self._rr[provider] = (start + i + 1) % n  # round-robin fairness
                    return ks.key

            # Pass 2 (SHAPE, not DROP): is a refill imminent? Waiting a fraction of a
            # second is cheaper and more invisible than escalating to a paid model.
            best_eta, best_ks = float("inf"), None
            for ks in pool:
                eta = ks.wait_eta(est_tokens)
                if eta < best_eta:
                    best_eta, best_ks = eta, ks
            if best_ks is None or best_eta > self.max_wait:
                raise asyncio.TimeoutError(
                    f"All '{provider}' keys rate-limited or in cooldown (minimum ETA {best_eta:.1f}s).")
            # Reserve NOW (buckets may go briefly negative, they self-heal on refill),
            # then sleep OUTSIDE the lock so other providers aren't blocked.
            best_ks.reserve(est_tokens)
            chosen, wait_for = best_ks.key, best_eta

        if wait_for > 0:
            await asyncio.sleep(wait_for)
        return chosen

    def report_failure(self, provider: str, key: str, http_status: int, seconds: float = 60,
                       est_tokens: int = 1):
        # 22/12: a key the provider REJECTS (401) stayed in the rotation for ever —
        # only 429 and 5xx set a key aside. With two keys under one provider the dead
        # one took one call out of two, and each of those fell to the next model of
        # the chain (seen live: a Kid answered by its reserve, 148 ms, 'Invalid API
        # Key', and no line that said so). It RESTS, longer than for a rate limit, and
        # is not removed: a rejection that was the provider's own fault heals by
        # itself, and a dead key costs one call per rest.
        # ONLY WHILE THE PROVIDER HAS ANOTHER KEY TO GIVE — one that `acquire_key` would
        # give to this very request (`est_tokens`), now or within `max_wait`: the same
        # test as its second pass. A key that does not rest but has no capacity left is
        # not a key to give (22/12, Valkyrie N1); a key whose refill is a second away IS
        # one, or the dead key would take every call of a busy minute (Valkyrie, C1 of
        # round 2). `wait_eta` is infinite while a key rests or is at its daily cap.
        # The last key that can be given
        # never rests for a rejection: resting it would save nothing (the call fails
        # either way), it would turn a provider's passing fault into a quarter of an
        # hour of darkness, and the ledger would read `no-capacity` — our own rate
        # limiter — where the truth is a 401.
        # THE TEST IS MADE ONCE, on the request that took the 401, and the rest then
        # holds for every request (22/12, Lab k2rev-p4). A resting key is a key that is
        # not there: a later request that the other keys cannot serve (too many tokens
        # for their minute, their daily cap) finds no key and is booked `no-capacity`,
        # as it would be with the dead key taken out of the env. Not cured, said in the
        # plancia: giving a rejected key back to such a request is in the dafare.
        # Twin: smuggler.py.
        pool = self._pools.get(provider, [])
        now = time.time()
        rejected = (http_status == 401 and self.auth_cooldown > 0
                    and any(k.key != key and k.wait_eta(est_tokens) <= self.max_wait
                            for k in pool))
        if rejected:
            seconds = self.auth_cooldown
        if rejected or http_status in (429, 500, 502, 503, 504):
            for ks in pool:
                if ks.key == key:
                    ks.cooldown(seconds)
                    # 28/09 (plancia.md 4bis) — here there was `{key[:6]}…`: the first six
                    # characters of a REAL key, at every 429, in the production
                    # logs. Now the sha256 fingerprint (8 digits): it identifies the
                    # key — the same 8 digits the Inspector prints — and does not
                    # reconstruct anything of it. Twin: smuggler.py.
                    impronta = hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
                    nota = ""
                    if rejected:
                        left = sum(1 for k in pool if now >= k.cooldown_until)
                        nota = (f" The provider rejected this key: {left} of {len(pool)} "
                                f"key(s) of '{provider}' left in the rotation.")
                    logger.warning(f"[SMUGGLER] Cooldown {seconds:.0f}s su {provider}/key sha256:{impronta} (HTTP {http_status}).{nota}")
                    break


# =====================================================================
# 3. HEURISTIC DIFFICULTY (bootstrap; kNN replaces this next)
# =====================================================================
class Tier:
    FREE = "free"
    PAID = "paid"


class HeuristicRouter:
    def __init__(self, threshold: int = 5):
        self.threshold = threshold
        self.cognitive = re.compile(
            r"\b(analyz|optimi|prove|reason step|systematically|refactor|complexity|algorithm|contradiction|ottimizz|dimostra|ragiona)\w*",
            re.IGNORECASE,
        )

    def estimate(self, messages: List[Dict[str, str]], tools=None, schema=None) -> str:
        text = " ".join(m.get("content", "") or "" for m in messages)
        score = 0
        if len(text) > 25_000:
            score += 2
        if len(text) > 50_000:
            score += 3
        if self.cognitive.search(text):
            score += 3
        if schema and self._depth(schema) > 2:
            score += 2
        if tools and len(tools) > 1:
            score += 2
        return Tier.PAID if score >= self.threshold else Tier.FREE

    def _depth(self, el, d=1):
        if not isinstance(el, dict) or not el:
            return d
        return max((self._depth(v, d + 1) for v in el.values()), default=d)

    @staticmethod
    def requires_escalation(text: str, schema_required: bool = False) -> bool:
        low = (text or "").lower()
        if any(m in low for m in ("i cannot determine", "not sure", "non sono sicuro", "i can't accurately")):
            return True
        if schema_required:
            try:
                parsed = json.loads(text)
                return isinstance(parsed, dict) and len(parsed) == 0
            except json.JSONDecodeError:
                return True
        return False


# =====================================================================
# 3b. SELF-LEARNING kNN ROUTER (replaces the heuristic once it has data)
# =====================================================================
class Embedder:
    """Inject your own. `embed(text) -> list[float]`. Async so it can do I/O."""
    async def embed(self, text: str) -> List[float]:
        raise NotImplementedError


class OnnxEmbedder(Embedder):
    """
    Local, offline embedder (chosen for a serious, network-independent backend).
    Fill in with a small sentence-embedding model exported to ONNX (a few MB).
    Runs the session in a thread so it never blocks the event loop.

    Wiring (do once in Colab/prod):
        emb = OnnxEmbedder("all-MiniLM-L6-v2.onnx", tokenizer)
    """
    def __init__(self, model_path: str, tokenizer: Any = None):
        import onnxruntime as ort  # lazy: only when you actually use ONNX
        self.session = ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])
        self.tokenizer = tokenizer

    def _embed_sync(self, text: str) -> List[float]:
        enc = self.tokenizer(text, return_tensors="np", truncation=True, max_length=256, padding=True)
        inputs = {i.name: enc[i.name] for i in self.session.get_inputs() if i.name in enc}
        out = self.session.run(None, inputs)[0]          # (1, seq, dim)
        vec = out[0].mean(axis=0)                         # mean pooling
        return vec.tolist()

    async def embed(self, text: str) -> List[float]:
        return await asyncio.to_thread(self._embed_sync, text)


class KNNRouter:
    """
    Self-learning difficulty router. Cold-starts FREE; every time a free model's
    answer triggers escalation, it remembers the prompt's embedding as PAID. Future
    similar prompts are then sent straight to the paid tier — no wasted free-tier
    call, no doubled latency. Vectors persist in SQLite (WAL); cosine kNN in RAM.

    NOTE (verified): as of this fix, nothing in the project ever instantiates or
    calls this class (TheSmuggler.__init__ only stores `knn` as an attribute for
    constructor back-compat; acomplete() never consults it — K2's chain is
    deterministic by design, see TheSmuggler.__init__). This fix is written
    defensively for the day it's wired up, not because it's growing today.

    Bounded ring buffer (KNN_ROUTER_MAX_VECTORS, default 5000): once full,
    learn() overwrites the OLDEST slot instead of growing — O(1) amortized
    insert, no O(N) np.vstack copy per call, RAM bounded forever regardless of
    how many learn() calls ever happen. The same cap applies when loading from
    disk (_init_db keeps only the most recent max_vectors rows), so a process
    restart can never reload more than the cap even from a pre-existing,
    already-large DB — and the on-disk table itself is pruned back down
    periodically inside learn() so disk doesn't grow unbounded either.
    """
    _PRUNE_EVERY = 200  # learn() calls between opportunistic disk prunes — keeps the hot path cheap

    def __init__(self, embedder: Optional[Embedder] = None, db_path: str = "smuggler_knn.db",
                 k: int = 3, threshold: float = 0.82,
                 max_vectors: Optional[int] = None, embed_max_chars: Optional[int] = None):
        self.embedder = embedder
        self.db_path = db_path
        self.k = k
        self.threshold = threshold
        self.max_vectors = max(1, max_vectors or int(os.getenv("KNN_ROUTER_MAX_VECTORS", "5000")))
        # 500 chars matches the existing convention for "understand the query,
        # don't read it end to end" truncation elsewhere in the project (e.g.
        # elder_memory.retrieve_broad's query_text[:500], muse.py's own [:500]).
        self.embed_max_chars = embed_max_chars or int(os.getenv("KNN_ROUTER_EMBED_MAX_CHARS", "500"))
        self._vectors = None                    # np.ndarray (max_vectors, D) ring buffer, L2-normalized
        self._tiers: List[Optional[str]] = [None] * self.max_vectors   # parallel ring buffer
        self._count = 0                         # valid rows so far, <= max_vectors
        self._write_idx = 0                     # next slot to (over)write — wraps, giving FIFO eviction
        self._inserts_since_prune = 0
        self._init_db()

    # ---- ring buffer core (shared by _init_db load and learn) ----
    def _store(self, v, tier: str) -> None:
        """Write one L2-normalized vector into the ring buffer, evicting the
        oldest slot (FIFO) once at capacity. O(1) — never copies the array."""
        if self._vectors is None:
            self._vectors = np.zeros((self.max_vectors, v.shape[0]), dtype=np.float32)
        self._vectors[self._write_idx] = v
        self._tiers[self._write_idx] = tier
        self._write_idx = (self._write_idx + 1) % self.max_vectors
        self._count = min(self._count + 1, self.max_vectors)

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("CREATE TABLE IF NOT EXISTS knn(text_hash TEXT PRIMARY KEY, vector TEXT NOT NULL, tier TEXT NOT NULL)")
            total = conn.execute("SELECT COUNT(*) FROM knn").fetchone()[0]
            # Most recent max_vectors rows only (rowid order == insertion order
            # for this table) — a DB grown large before this cap existed must
            # not balloon RAM back up on the very next restart.
            rows = conn.execute(
                "SELECT vector, tier FROM knn ORDER BY rowid DESC LIMIT ?", (self.max_vectors,)
            ).fetchall()
        rows.reverse()  # oldest-of-the-kept-window first, so eviction stays chronological from here on
        if rows and np is not None:
            for vec_json, tier in rows:
                self._store(self._normalize(json.loads(vec_json)), tier)
            if total > len(rows):
                logger.info(
                    f"[SMUGGLER] KNNRouter: {total} vettori persistiti in {self.db_path}, "
                    f"caricati solo i {len(rows)} più recenti (KNN_ROUTER_MAX_VECTORS="
                    f"{self.max_vectors}); il resto verrà potato da disco al prossimo learn()."
                )

    @staticmethod
    def _normalize(vec):
        a = np.asarray(vec, dtype=np.float32)
        n = np.linalg.norm(a)
        return a / n if n else a

    async def embed(self, text: str) -> Optional[List[float]]:
        if self.embedder is None:
            return None
        try:
            # Routing only needs to recognize the TYPE of request, not read it
            # end to end — an Analysis Circle payload can be hundreds of pages.
            # Only the first embed_max_chars go to the embedder; the real
            # content still goes, untouched, to whichever model gets chosen.
            return await self.embedder.embed(text[: self.embed_max_chars])
        except Exception as e:
            logger.warning(f"[SMUGGLER] Embedding fallito ({e}); fallback all'euristica.")
            return None

    def tier_for(self, vector: Optional[List[float]]) -> Optional[str]:
        """kNN majority vote. Returns None when there's no usable history yet."""
        if vector is None or np is None or self._vectors is None or self._count == 0:
            return None
        q = self._normalize(vector)
        active = self._vectors[: self._count]           # ignore unfilled ring-buffer slots
        sims = active @ q                                # cosine (all L2-normalized)
        idx = np.argsort(sims)[::-1][: self.k]
        neigh = [(float(sims[i]), self._tiers[i]) for i in idx if sims[i] >= self.threshold]
        if not neigh:
            return None
        paid = sum(1 for _, t in neigh if t == Tier.PAID)
        return Tier.PAID if paid > len(neigh) / 2 else Tier.FREE

    def learn(self, text: str, vector: Optional[List[float]], tier: str = Tier.PAID):
        if vector is None or np is None:
            return
        self._store(self._normalize(vector), tier)
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("INSERT OR IGNORE INTO knn(text_hash, vector, tier) VALUES(?,?,?)",
                             (h, json.dumps(list(map(float, vector))), tier))
                self._inserts_since_prune += 1
                if self._inserts_since_prune >= self._PRUNE_EVERY:
                    self._inserts_since_prune = 0
                    self._prune_db(conn)
        except Exception as e:
            logger.debug(f"[SMUGGLER] kNN persist skipped: {e}")

    def _prune_db(self, conn: sqlite3.Connection) -> None:
        """Keep the on-disk table from growing forever even though RAM only ever
        holds the most recent max_vectors rows. Cheap by construction: runs once
        every _PRUNE_EVERY learn() calls (not per-call), and only deletes once
        comfortably over cap (2x) so it isn't churning the table on every
        borderline insert."""
        try:
            total = conn.execute("SELECT COUNT(*) FROM knn").fetchone()[0]
            if total > self.max_vectors * 2:
                conn.execute(
                    "DELETE FROM knn WHERE rowid NOT IN "
                    "(SELECT rowid FROM knn ORDER BY rowid DESC LIMIT ?)",
                    (self.max_vectors,),
                )
                logger.info(f"[SMUGGLER] KNNRouter: potati {total - self.max_vectors} vettori "
                            f"più vecchi da {self.db_path} (soglia 2x{self.max_vectors}).")
        except Exception as e:
            logger.debug(f"[SMUGGLER] kNN prune skipped: {e}")


# =====================================================================
# 3c. PER-MODEL CIRCUIT BREAKER
# =====================================================================
class ModelBreaker:
    """
    Circuit breaker PER MODEL (not per key — that is already done by the
    RateLimitGovernor on the 429/5xx). Here the question is different: "is this
    model failing repeatedly, regardless of the key?"
    If so, the Smuggler does NOT restart from the first of the chain at every call
    — it jumps straight to the second until the breaker cools down.

      SMUG_CB_FAILS    = CONSECUTIVE failures that open the breaker (default 3)
      SMUG_CB_COOLDOWN = seconds of cooldown before trying it again (default 180)

    Fail-open by construction: if EVERY model of the chain is in cooldown,
    the chain is attempted anyway in full — better to try a "sick"
    model than not to answer at all.
    """
    def __init__(self,
                 max_fails: Optional[int] = None,
                 cooldown_sec: Optional[float] = None):
        self.max_fails    = max_fails    or int(os.getenv("SMUG_CB_FAILS", "3"))
        self.cooldown_sec = cooldown_sec or float(os.getenv("SMUG_CB_COOLDOWN", "180"))
        # model_id -> [fallimenti_consecutivi, timestamp_fine_cooldown]
        self._state: Dict[str, list] = {}

    def is_open(self, model_id: str) -> bool:
        st = self._state.get(model_id)
        if not st:
            return False
        fails, until = st
        if fails < self.max_fails:
            return False
        if time.time() >= until:
            # Cooldown expired: half-open — grants ONE trial attempt.
            st[0] = self.max_fails - 1
            return False
        return True

    def record_failure(self, model_id: str) -> None:
        st = self._state.setdefault(model_id, [0, 0.0])
        st[0] += 1
        if st[0] >= self.max_fails:
            st[1] = time.time() + self.cooldown_sec
            logger.warning(
                f"[SMUGGLER] ⛔ Circuit breaker APERTO per '{model_id}': "
                f"{st[0]} fallimenti consecutivi — salto ai successivi per "
                f"{self.cooldown_sec:.0f}s."
            )

    def record_success(self, model_id: str) -> None:
        if model_id in self._state:
            self._state.pop(model_id, None)

    def snapshot(self) -> Dict[str, Any]:
        """Readable state for the analysis circles (Alchemist/Scholar)."""
        now = time.time()
        return {
            m: {"fails": st[0], "open": st[0] >= self.max_fails and now < st[1],
                "cooldown_left_s": max(0.0, st[1] - now)}
            for m, st in self._state.items()
        }


# =====================================================================
# 4. THE SMUGGLER
# =====================================================================
@dataclass
class ModelSpec:
    model_id: str
    provider: str
    rates: Dict[str, float]
    # None = NOT DECLARED, and then `register_model` derives it from the rates.
    # It used to be `Tier.FREE` as the default, and none of the ~10 call sites of the setup passed
    # `tier=`: every model of K2 — Claude Sonnet at $3/$15 included — came out
    # `free`. As long as the field stayed internal it did no harm; since
    # `chains()` carries it to the Inspector it is a CONTRACT, and the Inspector does
    # "the chain beats the catalog" — that is, it overwrites with our `tier` the
    # `gratis` it had just computed correctly from the list price. Result:
    # a rate-limit on a paid model dropped to WATCH/SHOULD, and a 5xx
    # was explained as "free withdrawn without notice, cap 20 req/min" —
    # a sentence that describes nothing of the Anthropic API.
    # Whoever REALLY wants to force `free` on a zero-cost model passes
    # an explicit `tier=Tier.FREE`, and it remains possible.
    tier: Optional[str] = None
    base_url: Optional[str] = None
    # api_model_id: the string actually sent to the provider as "model". Defaults
    # to model_id if unset. Lets two ModelSpecs point at the SAME real model under
    # different internal registry keys — e.g. "gemini-2.5-pro" (normal) and
    # "gemini-2.5-pro-muse" (same model, different extra_body) can coexist.
    api_model_id: Optional[str] = None
    # extra_body: forwarded as-is to the OpenAI-compatible request body. Used for
    # provider-specific knobs the shared acomplete() signature doesn't expose —
    # e.g. capping Gemini's internal thinking-token budget so reasoning can't
    # silently consume the whole max_tokens, leaving visible content empty.
    extra_body: Optional[Dict[str, Any]] = None
    # reasoning_headroom: tokens that this model can burn in
    # REASONING before starting to write.
    #
    # It exists to restore an invariant that the rest of the Kingdom takes for
    # granted. circle.py writes it in black and white: "a verdict cannot be
    # longer than the model is AUTHORIZED TO WRITE, that is,
    # CIRCLE_MAX_TOKENS tokens". On the wire, however, `max_tokens` of an
    # OpenAI-compat endpoint limits reasoning + writing TOGETHER: for a model that
    # reasons the writable part can be zero, and indeed it has been —
    # measured twice with CIRCLE_MAX_TOKENS=2048, gemini-2.5-pro
    # consumed 2045 reasoning tokens and produced 0 text tokens, once
    # in a probe and once INSIDE a real Training Circle.
    #
    # With this field the number that arrives from the caller goes back to meaning
    # "how much it can WRITE", identical for every model, and the margin for
    # thinking is added by whoever knows the model — that is, the catalog.
    #
    # 0 = the model does not reason (or needs no margin): the value on the wire
    # stays exactly the one requested, byte for byte as before this
    # field. No model changes behavior until it declares it.
    reasoning_headroom: int = 0


@dataclass
class RoleConfig:
    name: str
    free_chain: List[str]
    paid_chain: List[str]
    max_budget_usd: float
    spent_usd: float = 0.0
    system_prompt: Optional[str] = None   # per-role personality + output contract
    budget_window_start: float = 0.0      # inizio finestra budget (v. SMUG_BUDGET_WINDOW_SEC)


# transport(spec, api_key, messages, schema, tools, max_tokens) -> raw_response_dict
Transport = Callable[..., Awaitable[Dict[str, Any]]]


class TheSmuggler:
    # How long (seconds) a role's Queen-directive is cached before re-reading it from the
    # source. Directives change only at the rare reflection council, so this keeps the
    # per-call hot path off the DB while staying fresh within a cycle.
    _DIRECTIVE_TTL = 45.0

    def __init__(self, transport: Optional[Transport] = None,
                 transports: Optional[Dict[str, Transport]] = None,
                 heuristic: Optional[HeuristicRouter] = None,
                 knn: Optional["KNNRouter"] = None):
        self.models: Dict[str, ModelSpec] = {}
        self.roles: Dict[str, RoleConfig] = {}
        # reg_key -> the ENV LINES that mount it (see declare_slot).
        self.slot_of: Dict[str, List[str]] = {}
        self._chain_loaded_at: float = time.time()
        self.governor = RateLimitGovernor()
        self.breaker = ModelBreaker()
        # K2 = DETERMINISTIC chain. The pay/free router (heuristic/kNN) is
        # DISABLED here by design: the cost/quality positioning in K2 is
        # decided with K2_GRADE (premium/standard), never by estimating the difficulty
        # of the single request. heuristic/knn remain only as attributes
        # for backward compatibility of the constructors — acomplete() does not consult them.
        self.heuristic = heuristic or HeuristicRouter()
        self.knn = knn
        # Cap on attempts per single request: 1-2 assigned models
        # + 1-2 fallbacks, but never more than 3 calls in total.
        self.max_attempts = int(os.getenv("SMUG_MAX_ATTEMPTS", "3"))
        # Hard timeout per SINGLE turn — see the note in acomplete: a hung
        # call never fails by itself, the breaker would never trip.
        self.turn_timeout = float(os.getenv("SMUG_TURN_TIMEOUT", "120"))
        # Per-provider transport override. "anthropic" defaults to the native
        # Messages API transport (correct usage/cost shape — AnthropicAdapter
        # was already built expecting this, it just had no transport feeding
        # it real data until now). Everything else still uses openai_transport
        # (or whatever `transport` overrides it to) unless explicitly mapped.
        self.default_transport = transport or openai_transport
        self.transports: Dict[str, Transport] = dict(transports or {})
        self.transports.setdefault("anthropic", anthropic_transport)
        self._budget_lock = asyncio.Lock()
        # Optional source of the Queen's per-role standing directives. Decoupled from the
        # Journal type — dragon wires it to journal.directive_for(role). Lightly TTL-cached.
        self.directive_source: Optional[Callable[[str], Awaitable[Optional[str]]]] = None
        self._directive_cache: Dict[str, tuple] = {}
        self._cost_tracker = None   # wired by attach_cost_tracker → alchemist.register_consumption
        self._call_tracker = None   # wired by attach_call_tracker → alchemist.register_call
        # Strong references to background cost-tracking tasks: prevents the GC from
        # destroying them mid-execution (classic asyncio.create_task() pitfall).
        self._bg_tasks: set = set()

    # ---- config ----
    def register_model(self, spec: ModelSpec, key: Optional[str] = None) -> str:
        """Registers a model and returns the registry key used.

        Explicit key -> uses that one (same contract as K1). Without a key:
        if the same model_id is ALREADY registered under a different provider
        (same native slug on a provider AND routed via another, different
        prices), it disambiguates into '{model_id}#{provider}' instead of silently
        reusing the wrong spec. The string sent to the provider always stays
        spec.api_model_id/model_id: only the internal key changes,
        which is the one to put in the chains (use the return value)."""
        reg_key = key or spec.model_id
        if key is None:
            existing = self.models.get(spec.model_id)
            if existing is not None and existing.provider != spec.provider:
                reg_key = f"{spec.model_id}#{spec.provider}"
                logger.info(f"[SMUGGLER] '{spec.model_id}' gia' registrato su "
                            f"'{existing.provider}' — lo slot {spec.provider} "
                            f"usa la chiave interna '{reg_key}'.")
            elif existing is not None:
                # D27 (11/10, plancia): same model, same supplier, hence the
                # same registry entry, and the last registration wins (the
                # rates: DA_FARE 155 point 3). But the Circle's fallback line
                # (`CIRCLE_FALLBACK_1`) registers `deepseek-v4-pro` AFTER the standard
                # Oracle and without margin: it won over that one too, and
                # `ORACLE_STANDARD_REASONING_HEADROOM` would have vanished silently.
                # A registration that declares no margin or supplier parameters keeps
                # the ones declared before. The reasoning belongs to the model, not to the role:
                # it holds for whoever calls it.
                if spec.extra_body is None and existing.extra_body is not None:
                    spec.extra_body = existing.extra_body
                if not spec.reasoning_headroom and existing.reasoning_headroom:
                    spec.reasoning_headroom = existing.reasoning_headroom
                    logger.info(f"[SMUGGLER] '{spec.model_id}' registered again: it keeps "
                                f"reasoning_headroom={existing.reasoning_headroom} from the first slot.")
        if spec.tier is None:
            # Derived, not chosen: if a rate is declared the model is
            # paid. It sits here and not in the call sites because a new call site cannot
            # forget what it must not write.
            # 01/10 (DA_FARE 166): on OpenRouter the price arrives from the wire and
            # free is told by the slug (`:free`), not by the rates. Twin of
            # smuggler_setup.resolve_slots (K1).
            spec.tier = (Tier.PAID
                         if (spec.rates.get("input") or spec.rates.get("output")
                             or (spec.provider == "openrouter" and ":free" not in spec.model_id))
                         else Tier.FREE)
        self.models[reg_key] = spec
        return reg_key

    def register_role(self, name, free_chain, paid_chain, budget, system_prompt=None):
        self.roles[name] = RoleConfig(name, free_chain, paid_chain, budget, system_prompt=system_prompt)

    def declare_slot(self, reg_key: str, slot: str) -> None:
        """Declares the ENV LINE that mounts `reg_key`. Called by whoever reads the env.

        The name of the slot is NOT reconstructed downstream. It seems it can be
        (`f"{ruolo.upper()}_MODEL_{posizione+1}"`) and it cannot, for three
        reasons all alive in this kingdom:
          · in K2 NO slot has the form `{RUOLO}_MODEL_{N}`: they are called
            `KID_PREMIUM_MODEL`, `ORACLE_STANDARD_BACKUP_MODEL`,
            `CIRCLE_FALLBACK_1_MODEL`. The formula would get every line wrong;
          · a slot without a key is skipped silently, so the
            position in the chain is not the line number;
          · the legacy ALIASES (`KID_MODEL`, `KID_FALLBACK_MODEL`) make the
            right line depend on which of the two was set: only
            whoever read the env knows.
        Reconstructing it would write a line that does not exist: the change would seem
        applied and the broken model would stay in the chain.

        It is ALWAYS called, even when the model was already registered by
        another slot — it is the second line that must be collected, not the first.
        """
        if not reg_key or not slot:
            return
        righe = self.slot_of.setdefault(reg_key, [])
        if slot not in righe:
            righe.append(slot)

    def reachable_providers(self) -> List[str]:
        """The providers that THIS kingdom can really reach, right now.

        It is not a list written somewhere: it is the REGISTRY. A slot
        enters `self.models` only if it passed the mounting — model
        declared, URL known, and above all A KEY (see smuggler_setup: without a
        key the slot is skipped with a warning). So the set of
        registered providers IS the set of reachable providers, and it
        updates itself: the day a new key arrives in this kingdom,
        this list notices without anybody having to remember to go
        and edit a file. It is the same rule already written for the credit —
        "every kingdom reads its own key… a new kingdom is born with its
        key and tells itself" (King, 09/08).

        ⚠ It is NOT `chains()`, and that is the distinction it exists for: `chains()`
        says what is WIRED now, this says what is REACHABLE. The second
        set contains the first and is bigger, and the difference is
        exactly the space in which a recruit reunion can propose
        something: on `chains()` the Elder could only reshuffle what we already
        use.

        ⚠ An EMPTY list is information, not an absence: it means that
        this process has mounted no slot. Whoever receives it must not
        convert it to `None` "for convenience" — it would say "I did not read it" in
        place of "I read it, and there is nothing".
        """
        return sorted({s.provider for s in self.models.values() if s.provider})

    def chains(self) -> List[Dict[str, Any]]:
        """The CONFIGURED chain, role by role: what this process has
        loaded and in what order.

        ⚠ It is a STATIC view, not the attempt state of this instant, and
        the difference matters to whoever reads it:
          · the models with the circuit breaker OPEN stay reported, and in
            position 0 if they are the primaries — even if right now they would be skipped
            as a block. This is intended: a breaker is temporary, and a consumer that
            asks "is this model still in the chain?" must read yes, or a
            cooldown would make it pass for withdrawn;
          · the cap on attempts (CIRCLE_MAX_ATTEMPTS, today 3) is not applied: the
            links beyond the third are reported even if a healthy request would never
            reach them.
        Whoever wants to lean a judgment of URGENCY on it ("runs in position
        1 of 2, fallback line over") must first decide which of the two questions they are
        asking, and if anything add a field per row — not deduce it from here.

        It is not the same thing as reading `.env.k2models`. The env says what is
        WRITTEN; this says what is LOADED — a slot without a key is
        skipped silently at construction, so a line of the file may be in
        no chain, and whoever analyzes the models would order the replacement of a model that
        never entered service.

        `position` is the order of ATTEMPT among the loaded models (0 =
        primary), not the index in the written list: the links never loaded do not
        occupy a position, because no call will ever see them.

        `slot` is None when the env line was not declared. None is the right
        answer: downstream a change order stays unresolved and says
        so, instead of writing a plausible key into a configuration
        file and staying there.

        One row per (role, position, slot): a model that holds two env lines
        produces two, so that downstream both are fixed.
        """
        fuori: List[Dict[str, Any]] = []
        for nome, cfg in self.roles.items():
            # THE ORDER IS THAT OF `acomplete`, and in K2 it is `paid + free`:
            # paid_chain are the ASSIGNED ones of the active grade, free_chain the designated
            # fallbacks (the fallback line alternated per figure). It is the opposite
            # of K1, where the order is written by the env and free precedes paid. Copying
            # the K1 line here would put the fallback line first and the primary at the
            # tail: `position` would say the opposite of the truth, and the first
            # consumer of that field — "runs in position 1 of 2, fallback line over" —
            # would read K2 backwards.
            #
            # It is the STATIC view: a per-call `grade_override` can
            # replace paid_chain in that single request, and here it is not
            # seen. The global grade instead is, because `apply_grade()`
            # rewrites `cfg.paid_chain`.
            catena = list(cfg.paid_chain) + list(cfg.free_chain)
            visti: set = set()
            catena = [k for k in catena if not (k in visti or visti.add(k))]
            posizione = 0
            for reg_key in catena:
                spec = self.models.get(reg_key)
                if spec is None:
                    continue          # in the chain but never loaded: it is not a position
                base = {
                    "role": nome,
                    "position": posizione,
                    "tier": getattr(spec, "tier", ""),
                    "provider": spec.provider,
                    # ⚠ `model` IS `spec.model_id`, and the choice is forced.
                    # Here there was `api_model_id or model_id`, that is, the string
                    # sent to the provider — which for a synthetic alias is
                    # ANOTHER name. `_track_call` writes into the ledger
                    # `spec.model_id`, and whoever analyzes joins the two views on
                    # (provider, model): with two different names the join MISSES, the
                    # model results "in no chain" and the Inspector
                    # archives it as WITHDRAWN — "nothing to decide" on a figure
                    # that is running. Measured on the real setup: `elder_muse`
                    # (`gemini-2.5-pro-muse` -> `gemini-2.5-pro`) was exactly
                    # this case, and failed silently.
                    # The history of the ledger is not migrated, so IT is the
                    # anchor: `model` carries the name that the registry uses, and the API
                    # string travels alongside without overwriting it.
                    "model": spec.model_id,
                    "api_model_id": getattr(spec, "api_model_id", None) or spec.model_id,
                    "registry_key": reg_key,
                    # When this PROCESS built the chain. It is not
                    # "in use since": a restart resets it, so it only says
                    # "at least since". Whoever reads it must say it that way.
                    "chain_loaded_at": self._chain_loaded_at,
                }
                righe = self.slot_of.get(reg_key) or [None]
                for slot in righe:
                    r = dict(base)
                    r["slot"] = slot
                    fuori.append(r)
                posizione += 1
        return fuori

    def attach_directive_source(self, source: Callable[[str], Awaitable[Optional[str]]]) -> None:
        """Wire the source of the Queen's per-role standing directives (e.g. journal.directive_for).
        Once attached, every acomplete() steers the model with the Queen's directive for that role."""
        self.directive_source = source

    def attach_cost_tracker(self, tracker_fn) -> None:
        """Wire the Alchemist's register_consumption as a fire-and-forget callback.
        Every acomplete() pushes spend data without adding latency to LLM calls."""
        self._cost_tracker = tracker_fn

    def attach_call_tracker(self, tracker_fn) -> None:
        """Wire the CircleAlchemist's register_call as a fire-and-forget callback.
        Unlike attach_cost_tracker (success-only, no duration), this fires on
        EVERY attempt in the chain — success or failure — with duration_ms.
        Additive, not a replacement: register_consumption keeps its existing
        contract untouched, so nothing that already reads `consumption`
        (the Oracle's cost report, session_costs aggregation) changes shape."""
        self._call_tracker = tracker_fn

    def _track_call(self, role: str, spec: "ModelSpec", tier: str, *, success: bool,
                     error: Optional[str], duration_ms: int,
                     usage: Optional[NormalizedUsage] = None,
                     cost_usd: Optional[float] = None) -> None:
        """Fire-and-forget dispatch to the call-tracker, mirroring the
        _cost_tracker background-task pattern (_bg_tasks holds a strong ref
        so the GC can't destroy it mid-flight). `tier` here is the PER-ATTEMPT
        assigned/fallback classification computed in acomplete() for this
        specific model_id — not spec.tier (free/paid): K2 is 'tutto pay', so
        free/paid would be uninformative here; assigned-vs-fallback is what
        actually varies and is worth knowing."""
        if self._call_tracker is None:
            return
        try:
            tokens_in  = (usage.prompt_uncached + usage.prompt_cached_read) if usage else 0
            tokens_out = (usage.completion_base + usage.completion_reasoning) if usage else 0
            task = asyncio.create_task(self._call_tracker(
                role=role, tier=tier, provider=spec.provider, model=spec.model_id,
                success=success, error=error, tokens_in=tokens_in, tokens_out=tokens_out,
                cost_usd=cost_usd, duration_ms=duration_ms,
            ))
            self._bg_tasks.add(task)
            task.add_done_callback(self._bg_tasks.discard)
        except Exception:
            pass

    async def _directive_for_role(self, role: str) -> str:
        """The Queen's standing directive for a role, via the injected source, TTL-cached.
        No source / no directive / any error -> '' (the Smuggler behaves exactly as before)."""
        if self.directive_source is None:
            return ""
        now = time.monotonic()
        cached = self._directive_cache.get(role)
        if cached is not None and (now - cached[1]) < self._DIRECTIVE_TTL:
            return cached[0]
        try:
            txt = await self.directive_source(role)
            txt = (txt or "").strip()
        except Exception:
            txt = ""
        self._directive_cache[role] = (txt, now)
        return txt

    def add_keys(self, provider, keys_config):
        self.governor.add_keys(provider, keys_config)

    @staticmethod
    def _estimate_tokens(messages, max_tokens) -> int:
        chars = sum(len(m.get("content", "") or "") for m in messages)
        return chars // 4 + max_tokens  # over-estimate: safer against hard limits

    # ---- main entry ----
    async def acomplete(self, role: str, messages, schema=None, tools=None, max_tokens: int = 1024,
                         grade_override: Optional[str] = None) -> Dict[str, Any]:
        if role not in self.roles:
            raise ValueError(f"Ruolo sconosciuto: {role}")
        cfg = self.roles[role]

        # ── PER-BOX GRADE PIN (Task 3) ────────────────────────────────────────
        # grade_override, when passed by a pinned box's Circle instance
        # (circle.py: Circle.grade_pin, set from reunions.grade_pin via
        # circle_dragon._run_session), bypasses the whole-Circle premium/
        # standard switch (apply_grade / K2_GRADE / a "set_grade" order) for
        # THIS call only. Resolved read-only from smug.k2_grade_catalog +
        # smug.k2_grade_role_group (both attached by circle_smuggler_setup.
        # build_smuggler(), next to each other) — cfg.paid_chain, the GLOBAL
        # assignment every unpinned box still uses, is never written here.
        # That's what lets a pinned box and one following the global grade
        # run in true concurrency without racing each other.
        # Fail-open: an unsatisfiable pin (role's group not found, or no
        # model registered for it at that grade — missing key, catalog built
        # without that slot) logs a warning and quietly falls back to
        # whatever's globally active, exactly as if grade_override had been
        # None. A misconfigured pin degrades one call; it never raises.
        override_chain: Optional[List[str]] = None
        if grade_override is not None:
            if grade_override not in ("premium", "standard"):
                raise ValueError(
                    f"grade_override deve essere 'premium' o 'standard', ricevuto: {grade_override!r}"
                )
            catalog   = getattr(self, "k2_grade_catalog", None) or {}
            group     = (getattr(self, "k2_grade_role_group", None) or {}).get(role)
            candidate = [m for m in ((catalog.get(group) or {}).get(grade_override) or []) if m in self.models]
            if candidate:
                override_chain = candidate
            else:
                logger.warning(
                    f"[SMUGGLER] grade_override='{grade_override}' per ruolo '{role}' "
                    f"(gruppo {group!r}) non ha un modello registrato nel catalogo — "
                    f"fail-open, uso il grade globalmente attivo "
                    f"('{getattr(self, 'k2_grade_active', '?')}') per questa chiamata."
                )

        # Prepend the role's system prompt (personality + output contract) unless the
        # caller already provided a system message of their own.
        if cfg.system_prompt and not (messages and messages[0].get("role") == "system"):
            messages = [{"role": "system", "content": cfg.system_prompt}] + list(messages)

        # THE QUEEN'S UNIVERSAL LEVER. This is the single chokepoint every LLM call passes
        # through, so injecting her per-role directive here steers EVERY role at once —
        # Doctor, Commander, Specialist, the builders, and any future figure —
        # with no per-class wiring. The text was Witch-checked before it reached the Journal;
        # it AUGMENTS the role's system steer and never replaces the output contract.
        directive = await self._directive_for_role(role)
        if directive:
            steer = "[Queen's standing directive — follow where relevant] " + directive
            if messages and messages[0].get("role") == "system":
                head = messages[0]
                messages = [{**head, "content": (head.get("content") or "") + "\n\n" + steer}] + list(messages[1:])
            else:
                messages = [{"role": "system", "content": steer}] + list(messages)

        async with self._budget_lock:
            # WINDOW budget (default 24h): the per-role cap goes back to
            # being periodic instead of "for the life of the process" — with
            # small budgets and an always-on daemon, the old behavior
            # killed the role silently after a few days
            # (PermissionError until you restarted). SMUG_BUDGET_WINDOW_SEC=0
            # restores the life-long cap of before.
            _window = float(os.getenv("SMUG_BUDGET_WINDOW_SEC", "86400"))
            _now = time.time()
            if cfg.budget_window_start <= 0.0:
                cfg.budget_window_start = _now
            elif _window > 0 and (_now - cfg.budget_window_start) >= _window:
                logger.info(f"[SMUGGLER] Budget window reset per '{role}' "
                            f"(spesi ${cfg.spent_usd:.4f} nella finestra precedente).")
                cfg.spent_usd = 0.0
                cfg.budget_window_start = _now
            if cfg.spent_usd >= cfg.max_budget_usd:
                raise PermissionError(f"Budget esaurito per il ruolo '{role}'.")

        # ── DETERMINISTIC CHAIN (no pay/free router in K2) ─────────────
        # paid_chain  = the ASSIGNED models of the active grade (1 or 2, via apply_grade)
        #               — or, if this call carries a valid and satisfied grade_override
        #               (see above), the chain of THAT grade
        #               read from the catalog (read-only) instead of the global one.
        # free_chain  = the designated fallbacks (DeepSeek/Mistral alternated per figure)
        # Fixed order: assigned, then fallbacks. The difficulty of the request
        # no longer matters at all — the positioning is changed only with K2_GRADE
        # (or, for a single pinned box, with the grade_override above).
        paid_source = override_chain if override_chain is not None else cfg.paid_chain
        full_chain = [m for m in (list(paid_source) + list(cfg.free_chain))
                      if m in self.models]
        # Dedup preserving the order (a fallback may coincide with a standard).
        seen: set = set()
        full_chain = [m for m in full_chain if not (m in seen or seen.add(m))]

        # Circuit breaker: the models in cooldown are SKIPPED — we start
        # directly from the next healthy one. Fail-open: if they are all in
        # cooldown, the whole chain is attempted anyway.
        healthy = [m for m in full_chain if not self.breaker.is_open(m)]
        chain = (healthy or full_chain)[: self.max_attempts]
        # tier must reflect the chain REALLY "assigned" for THIS
        # call: cfg.paid_chain for a non-pinned call, paid_source
        # (== the override's chain) for a pinned one. Always checking only
        # cfg.paid_chain here would label every successful pinned call
        # "fallback" — the premium model of a pinned box is not IN
        # cfg.paid_chain while the global grade is standard, even though it is
        # exactly the model this call was supposed to use.
        tier = "assigned" if chain and chain[0] in paid_source else "fallback"

        est = self._estimate_tokens(messages, max_tokens)
        attempts: List[str] = []
        last_err: Optional[Exception] = None

        # The chain is walked by index and not with `for`, because a token-starved
        # model must be retried WITHOUT advancing to the next: that is
        # the whole point of the fix. `starve_extra` is the extra margin of the
        # second attempt, and goes back to 0 at every new model — a model
        # does not inherit the room granted to another.
        i = 0
        starve_extra = 0
        # A1, audit of 03/10: the last TRUNCATED response discarded in order to move on to
        # the next model. If none of the following answers, this one is returned:
        # it is what would have been returned before A1, and downstream whoever checks
        # the output recognizes it. Without it, a model's
        # timeout afterwards turned a truncated response into an exhausted chain.
        ultimo_tagliato = None
        # D28 (11/10, plancia): how much was PAID in this call, empty,
        # starved and truncated attempts included. The result reports it in `cost_usd`:
        # before it carried only the call that had answered, and the cost of a session
        # ($0.0091) did not see the two empties of the Oracle that the Alchemist counted ($0.02308).
        # The role's cap (`cfg.spent_usd`) already counted them: the measure changes, not the spend.
        pagato = 0.0
        while i < len(chain):
            model_id = chain[i]
            spec = self.models.get(model_id)
            if spec is None:
                i += 1
                starve_extra = 0
                continue
            # Per-attempt classification for the reliability ledger: was THIS
            # specific model the one K2_GRADE actually assigned, or the network
            # fallback? Distinct from `tier` above (computed once from chain[0]
            # for the whole call, used unchanged in the return value below) —
            # a later fallback attempt within an "assigned" call must not be
            # mislabeled as assigned too.
            attempt_tier = "assigned" if model_id in paid_source else "fallback"
            try:
                api_key = await self.governor.acquire_key(spec.provider, est)
            except (asyncio.TimeoutError, ValueError) as e:
                last_err = e
                attempts.append(f"{model_id}:no-capacity")
                # 22/12: the three branches that leave a model for the next one said
                # NOTHING (this one, the timeout and the transport error below). A
                # circle whose Kid was answered by the reserve came back green and
                # no line, in the output or in the log, could tell why.
                logger.warning(
                    f"[SMUGGLER] role '{role}': {model_id} not attempted, no key "
                    f"capacity ({_err_testo(e, _ERR_TAIL_MAX, mask=True)}). "
                    f"Moving to the next model.")
                # No transport call ever happened — nothing to time. duration_ms=0
                # keeps this failure category distinct from a genuine model-side
                # timeout/error: it's OUR rate limiter, not the model, being slow.
                self._track_call(role, spec, attempt_tier, success=False,
                                  error="no-capacity", duration_ms=0)
                i += 1
                starve_extra = 0
                continue

            # `max_tokens` from the caller = how much the model can WRITE.
            # On the wire the reasoning margin DECLARED by the
            # catalog for this model must be added, or the reasoning eats
            # the writing. `starve_extra` is the additional margin of a
            # possible second attempt (see below): 0 on the first round, so
            # for every model with headroom=0 this line is worth exactly
            # `max_tokens` as before.
            wire_max_tokens = (max_tokens or 0) + spec.reasoning_headroom + starve_extra \
                              if max_tokens else max_tokens

            t0 = time.monotonic()
            try:
                transport_fn = self.transports.get(spec.provider, self.default_transport)
                raw = await asyncio.wait_for(
                    transport_fn(spec=spec, api_key=api_key, messages=messages,
                                 schema=schema, tools=tools, max_tokens=wire_max_tokens),
                    timeout=self.turn_timeout,
                )
            except asyncio.TimeoutError:
                # Timeout = real failure: breaker + next model.
                ms = int((time.monotonic() - t0) * 1000)
                self.breaker.record_failure(model_id)
                last_err = asyncio.TimeoutError(
                    f"{model_id}: nessuna risposta entro {self.turn_timeout:.0f}s")
                attempts.append(f"{model_id}:timeout")
                logger.warning(
                    f"[SMUGGLER] role '{role}': {model_id} gave no answer within "
                    f"{self.turn_timeout:.0f}s. Moving to the next model.")
                self._track_call(role, spec, attempt_tier, success=False,
                                  error="timeout", duration_ms=ms)
                i += 1
                starve_extra = 0
                continue
            except Exception as e:
                ms = int((time.monotonic() - t0) * 1000)
                status = getattr(e, "status_code", getattr(e, "status", 0)) or 0
                self.governor.report_failure(spec.provider, api_key, status, est_tokens=est)
                self.breaker.record_failure(model_id)
                last_err = e
                # The status goes through the mask here too (22/12, Lab k2rev-p4): this list
                # ends in the message of the exhausted chain, whose other half is masked.
                attempts.append(f"{model_id}:err{_mask_secrets(status) if status else '?'}")
                # §4bis: the signature carries at the HEAD the intermediary's metadata,
                # or an upstream exhausted credit reads as a transit 502.
                logger.warning(
                    f"[SMUGGLER] role '{role}': {model_id} failed after {ms} ms "
                    f"({error_signature(e, status, mask=True)}). Moving to the next model.")
                self._track_call(role, spec, attempt_tier, success=False,
                                  error=error_signature(e, status), duration_ms=ms)
                i += 1
                starve_extra = 0
                continue

            ms = int((time.monotonic() - t0) * 1000)
            adapter = ADAPTERS.get(spec.provider, OpenAICompatAdapter())
            try:
                usage = adapter.normalize(raw)
                cost = adapter.cost(usage, spec.rates, raw)
            except Exception as e:
                # DEFENSE IN DEPTH: here the response HAS ALREADY ARRIVED and the
                # tokens have already been consumed — and in K2 they are PAY tokens. A
                # defect in the ACCOUNTING must not throw away the response
                # nor switch off the chain: before, a single `null` in `usage`
                # made TypeError propagate out of acomplete (the transport's try
                # closes just above), hence no fallback, no row in the
                # ledger, role dead. The measure is lost, not
                # the response.
                logger.warning(f"[SMUGGLER] Usage non interpretabile da "
                               f"{spec.provider}/{model_id}: {type(e).__name__}: {e}. "
                               f"Risposta tenuta, costo non misurato.")
                usage, cost = NormalizedUsage(0, 0, 0, 0, 0), 0.0
            # Item 263a, round 2 (24/11): the last gate before the cap. A cost that is
            # not a finite, non-negative number (a NaN or Infinity in the TOKENS, which
            # json.loads accepts, reaches here through any adapter) is treated like an
            # unreadable usage: cost not measured. A nan here made spent_usd nan, and
            # the cap check `spent >= cap` is always False on nan.
            if not math.isfinite(cost) or cost < 0:
                logger.warning(f"[SMUGGLER] Cost {cost!r} from {spec.provider}/{model_id} "
                               f"is not a finite non-negative number: counted as 0.")
                cost = 0.0
            async with self._budget_lock:
                cfg.spent_usd += cost
            pagato += cost

            # Fire-and-forget cost tracking → Alchemist ledger.
            # _bg_tasks holds a strong reference so the GC cannot destroy the
            # task before it completes (asyncio.create_task() pitfall fix).
            if self._cost_tracker is not None:
                try:
                    task = asyncio.create_task(self._cost_tracker(
                        role=role,
                        model=spec.model_id,
                        provider=spec.provider,
                        tokens_in=usage.prompt_uncached + usage.prompt_cached_read,
                        tokens_out=usage.completion_base + usage.completion_reasoning,
                        cost_usd=cost,
                    ))
                    self._bg_tasks.add(task)
                    task.add_done_callback(self._bg_tasks.discard)
                except Exception:
                    pass

            content = _extract_text(raw, spec.provider)
            # `.strip()` and not `if not content`, and it is item §36quinquies.
            # `"  \n"` PASSED: the ledger said success, the breaker
            # saw nothing, and the empty reached the circle to die at the first
            # shot with `empty_turn` — where there is neither retry nor chain. The
            # transient must be absorbed WHERE THE RETRY LIVES.
            # A single variable for the two branches: they were two separate `if not content`
            # thirty lines of comment apart, and two copies of the same
            # condition are two things that will diverge one day.
            # The text delivered downstream stays NOT stripped: the decision changes,
            # not the datum.
            senza_testo = not content.strip()
            if senza_testo:
                # TEMP DIAGNOSTIC: extracted nothing despite a response — show the raw shape
                # so we can see where the provider actually put the text (or why it's empty).
                import json as _json
                logger.warning(f"[SMUGGLER-DIAG] content VUOTO da {spec.provider}/{model_id}. "
                               f"raw keys={list(raw.keys())}. "
                               f"raw[:800]={_json.dumps(raw, default=str)[:800]}")
            # No "weak response → paid model" escalation: in K2
            # the chain is deterministic. An empty response counts as a
            # real failure and we move on to the next model.
            # BUT "empty" is not a single condition, and treating it as such
            # cured the wrong disease. Two opposite causes:
            #
            #   a) the model DID NOT ANSWER (refusal, filter, failure) —
            #      changing model is right;
            #   b) the model HAD NO ROOM to answer: it finished the
            #      budget reasoning (finish_reason="length", zero visible
            #      tokens). Here changing model is the wrong reaction
            #      on the wrong axis — the model is perfectly fine, it lacks
            #      the room. And you pay the price twice: you lose the grade
            #      you are paying for, AND the breaker accumulates failures
            #      against a healthy model, which after SMUG_CB_FAILS leaves the
            #      chain for SMUG_CB_COOLDOWN seconds. A configuration
            #      problem disguised as a broken model.
            #
            # `finish_reason` was read by NO line of the project: the
            # difference between (a) and (b) was on the wire and nobody looked at it.
            if senza_testo:
                starved = _is_starved(raw, usage)
                if starved and starve_extra == 0 and max_tokens:
                    # Same response, right axis: more room, SAME model.
                    # It does not touch the breaker (the model did not fail) and does not
                    # downgrade the grade. The margin doubles because the
                    # reasoning consumed the whole budget: less than
                    # double cannot suffice by construction.
                    starve_extra = (max_tokens + spec.reasoning_headroom)
                    attempts.append(f"{model_id}:starved-retry")
                    # The number of burned tokens is the datum needed to
                    # declare reasoning_headroom and stop paying
                    # double: if the message says "?" the warning is of no use to
                    # calibrate anything. Some providers put it only in the
                    # total, so it is derived from there when missing.
                    _bruciati = (usage.completion_reasoning or 0) + (usage.completion_base or 0)
                    if not _bruciati and isinstance(raw.get("usage"), dict):
                        _u = raw["usage"]
                        _bruciati = (_u.get("total_tokens") or 0) - (_u.get("prompt_tokens") or 0)
                    logger.warning(
                        f"[SMUGGLER] {model_id}: ragionamento ha consumato tutto il budget "
                        f"({_bruciati or 'n/d'} token bruciati, 0 scritti). Riprovo LO STESSO "
                        f"modello con {max_tokens + spec.reasoning_headroom + starve_extra} "
                        f"token invece di declassare il grade. Se si ripete, dichiara "
                        f"reasoning_headroom≈{_bruciati or '?'} per questo slot."
                    )
                    self._track_call(role, spec, attempt_tier, success=False,
                                      error="reasoning-starved", duration_ms=ms,
                                      usage=usage, cost_usd=cost)
                    continue

                # (a), or (b) that repeats: here the model has truly
                # exhausted what it could give.
                self.breaker.record_failure(model_id)
                attempts.append(f"{model_id}:{'starved' if starved else 'empty'}")
                last_err = RuntimeError(
                    f"{'ragionamento ha divorato il budget' if starved else 'contenuto vuoto'} "
                    f"da {model_id}")
                # Tokens/cost ARE real here — the provider billed a response,
                # it just came back empty. Worth surfacing, not hiding.
                self._track_call(role, spec, attempt_tier, success=False,
                                  error="reasoning-starved" if starved else "empty-content",
                                  duration_ms=ms, usage=usage, cost_usd=cost)
                i += 1
                starve_extra = 0
                continue

            # A1 (03/10) — TWIN of smuggler.py: text present but cut
            # by token limit = unusable output (a cut Oracle
            # loses the block of commands at the bottom, a cut Muse the JSON).
            # Next model, breaker intact, `truncated` row; if it is
            # the last of the chain the response returns as it was before.
            if _is_truncated(raw):
                if i < len(chain) - 1:
                    attempts.append(f"{model_id}:truncated")
                    last_err = RuntimeError(f"{model_id}: truncated output (finish_reason=length)")
                    logger.warning(
                        f"[SMUGGLER] {model_id}: TRUNCATED output (finish_reason=length, "
                        f"cap {wire_max_tokens}). Moving to the next model.")
                    self._track_call(role, spec, attempt_tier, success=False,
                                      error="truncated", duration_ms=ms,
                                      usage=usage, cost_usd=cost)
                    ultimo_tagliato = {"content": content, "model_used": model_id, "tier": tier,
                                       "cost_usd": cost, "role_spent_usd": cfg.spent_usd,
                                       "usage": usage}
                    i += 1
                    starve_extra = 0
                    continue
                logger.warning(
                    f"[SMUGGLER] {model_id}: TRUNCATED output from the last model of the chain — "
                    f"returned as is.")
            self.breaker.record_success(model_id)
            attempts.append(f"{model_id}:truncated-last" if _is_truncated(raw) else f"{model_id}:ok")
            self._track_call(role, spec, attempt_tier, success=True,
                              error=None, duration_ms=ms, usage=usage, cost_usd=cost)
            return {"content": content, "model_used": model_id, "tier": tier,
                    "cost_usd": pagato, "role_spent_usd": cfg.spent_usd,
                    "usage": usage, "attempts": attempts}

        # `_err_testo`, not a bare `{last_err}`: same hostile `__str__`, same
        # armor — or the last error of the chain kills the message that
        # was supposed to tell about it (audit 09/08, D1).
        if ultimo_tagliato is not None:            # twin of smuggler.py (audit 03/10)
            logger.warning(
                f"[SMUGGLER] role '{role}': no model after the truncated one answered — "
                f"returning the truncated output of {ultimo_tagliato['model_used']}. "
                f"Attempts={attempts}")
            return {**ultimo_tagliato, "cost_usd": pagato, "attempts": attempts}
        raise RuntimeError(f"Catena esaurita per ruolo '{role}'. Tentativi={attempts} "
                           f"ultimo_errore={_err_testo(last_err, _ERR_TAIL_MAX, mask=True)}")


# The two reasons with which a provider declares it has CUT by token
# limit. Twin of smuggler._MOTIVI_TAGLIO.
_MOTIVI_TAGLIO = ("length", "max_tokens")


def _motivo_fine(raw: Any) -> str:
    """The `finish_reason` of the response ('' if absent or in an unexpected shape).
    A single read for `_is_starved` and `_is_truncated` — twin of
    smuggler._motivo_fine (03/10)."""
    try:
        if not isinstance(raw, dict):
            return ""
        scelte = raw.get("choices")
        if isinstance(scelte, list) and scelte and isinstance(scelte[0], dict):
            motivo = str(scelte[0].get("finish_reason") or "")
            if motivo:
                return motivo
        # forma nativa Anthropic
        return str(raw.get("stop_reason") or "")
    except Exception:
        return ""


def _is_truncated(raw: Any) -> bool:
    """Text present but cut by token limit (A1, 03/10). Twin of
    smuggler._is_truncated: the caller uses it only after having seen text."""
    return _motivo_fine(raw) in _MOTIVI_TAGLIO


def _is_starved(raw: Any, usage: Any) -> bool:
    """Did the model remain WITHOUT ROOM to write, instead of not having
    answered?

    The two conditions hold together and neither suffices alone:

      1. `finish_reason == "length"` — the provider declares it TRUNCATED
         by token limit, not that it finished, refused or filtered. It is
         the only signal that distinguishes "it had no room" from "it did not want to
         answer", and it was read by no line of the project.
      2. tokens generated > 0 — something was produced (reasoning) even
         if nothing writable arrived. Without this, a model that
         returns zero and nothing else would be mistaken for starved and retried
         in vain, paying twice.

    Tolerant by construction: any unexpected shape returns False, that is, the
    behavior of before (failure, next model). A detector that
    blows up on a malformed response would put back into K2 exactly the class
    of failure that the Smuggler's round has just closed.
    """
    try:
        if not isinstance(raw, dict):
            return False
        if _motivo_fine(raw) not in _MOTIVI_TAGLIO:
            return False
        prodotti = (getattr(usage, "completion_base", 0) or 0) + \
                   (getattr(usage, "completion_reasoning", 0) or 0)
        if prodotti > 0:
            return True
        # Some providers declare completion_tokens=0 even though they reasoned:
        # the reasoning is seen only in the total. It is the case measured on
        # 01/08 on gemini-2.5-pro (prompt 680, completion 0, total 2725).
        u = raw.get("usage")
        if isinstance(u, dict):
            tot = u.get("total_tokens") or 0
            pro = u.get("prompt_tokens") or 0
            if isinstance(tot, int) and isinstance(pro, int) and tot - pro > 0:
                return True
        return False
    except Exception:
        return False


def _extract_text(raw: Dict[str, Any], provider: str) -> str:
    """The text of the response, whatever shape the provider has.

    ROBUST BY CONSTRUCTION: this function runs in the UNPROTECTED region of
    acomplete (after the response has arrived AND HAS BEEN PAID, outside the
    transport's try), so any exception in here would kill the
    whole chain of the role with no fallback and no row in the ledger.
    An unexpected shape must mean "text absent" -> the caller treats it as an
    empty response, records the failure and moves on to the next model.
    Seven real shapes made it blow up: choices[0] non-dict (proxy),
    content/candidates/parts null, raw non-dict."""
    if not isinstance(raw, dict):
        return ""
    if provider == "anthropic":
        blocks = raw.get("content") or []
        if not isinstance(blocks, list):
            return ""
        return "".join(b.get("text") or "" for b in blocks if isinstance(b, dict))
    # OpenAI-compatible format first: most providers (incl. Gemini/Groq/OpenRouter via
    # their OpenAI-compatible endpoints) return `choices[].message.content`. We check this
    # for EVERY provider, because that's how they answer through those endpoints.
    choices = raw.get("choices") or []
    if isinstance(choices, list) and choices:
        first = choices[0]
        msg = first.get("message") if isinstance(first, dict) else None
        if isinstance(msg, dict):
            testo = msg.get("content") or ""
            # EIGHTH shape, found on 06/08: some OpenAI-compatible proxies
            # put in `content` the LIST of blocks in Anthropic style (or a
            # dict). `or ""` does not stop it — it is truthy — and a
            # list came out of here, with the `-> str` annotation saying the opposite.
            # It stayed harmless as long as the caller did only `if not content`; the
            # day that check becomes `content.strip()` (§36quinquies)
            # it would have become an `AttributeError` IN THE UNPROTECTED REGION,
            # that is, the very failure this function exists to prevent.
            # The contract is written two lines above and holds for this one too:
            # an unexpected shape means "text absent".
            #
            # NINTH shape, seen live on 22/12: a model that reasons can answer with
            # `content` as a LIST of typed blocks, the reasoning first and the answer
            # after it — Mistral Large 4: [{"type": "thinking", ...}, {"type": "text",
            # "text": "..."}], finish_reason "stop", 871 characters of answer that the
            # line above read as "text absent". The turn was paid, thrown away and
            # retried, three times, until the breaker set the model aside. A list is
            # no longer an unexpected shape: the text is what its "text" blocks carry,
            # in order. Every other block (thinking, anything without that type, a
            # non-dict) is not text, and a list with no text block is still "".
            if isinstance(testo, list):
                return "".join(b["text"] for b in testo
                               if isinstance(b, dict) and b.get("type") == "text"
                               and isinstance(b.get("text"), str))
            return testo if isinstance(testo, str) else ""
        return ""
    # Native Gemini fallback (only if you call the native endpoint, not the OpenAI one).
    if provider == "gemini":
        cands = raw.get("candidates") or []
        if isinstance(cands, list) and cands and isinstance(cands[0], dict):
            content = cands[0].get("content") or {}
            parts = (content.get("parts") or []) if isinstance(content, dict) else []
            if isinstance(parts, list):
                return "".join(p.get("text") or "" for p in parts if isinstance(p, dict))
    return ""


# ---- native Anthropic transport (Messages API — production path) ----
async def anthropic_transport(spec: ModelSpec, api_key: str, messages, schema, tools, max_tokens) -> Dict[str, Any]:
    """
    Native Anthropic Messages API — NOT the OpenAI-compat layer. Anthropic's
    own docs say the compat layer is "primarily intended to test and compare
    model capabilities... not considered a long-term or production-ready
    solution". This is the production path: correct system-prompt handling,
    real usage shape (input_tokens/output_tokens/cache_*) that AnthropicAdapter
    was already built to parse, and guaranteed-schema JSON via forced tool use
    (the long-standing reliable pattern — more certain than the newer
    Structured Outputs beta, whose exact current shape isn't verified here).
    """
    from anthropic import AsyncAnthropic  # lazy
    _to      = float(os.getenv("SMUG_HTTP_TIMEOUT", "100"))
    _retries = int(os.getenv("SMUG_SDK_RETRIES", "1"))
    client = _cached_client(
        "anthropic",
        lambda: AsyncAnthropic(api_key=api_key, timeout=_to, max_retries=_retries),
        None, api_key)

    # Anthropic takes one system prompt, not a role="system" message in the
    # list. Concatenate any system-role messages (mirrors what Anthropic's
    # own OpenAI-compat layer does internally, per their docs — safe to copy).
    system_parts = [m.get("content", "") for m in messages if m.get("role") == "system"]
    system_prompt = "\n\n".join(p for p in system_parts if p) or None
    convo = [m for m in messages if m.get("role") != "system"]

    kwargs: Dict[str, Any] = {
        "model": spec.api_model_id or spec.model_id,
        "max_tokens": max_tokens,
        "messages": convo,
    }
    if system_prompt:
        kwargs["system"] = system_prompt
    if spec.extra_body:
        # e.g. {"thinking": {"type": "enabled", "budget_tokens": 2000}} —
        # native extended-thinking control, per Anthropic's OpenAI-SDK docs.
        kwargs.update(spec.extra_body)

    if schema:
        tool_name = "emit_result"
        kwargs["tools"] = [{
            "name": tool_name,
            "description": "Emit the result. You MUST call this with the final answer.",
            "input_schema": schema,
        }]
        kwargs["tool_choice"] = {"type": "tool", "name": tool_name}
    elif tools:
        kwargs["tools"] = tools

    resp = await client.messages.create(**kwargs)
    raw = resp.model_dump()

    if schema:
        # Fold the forced tool_use's input into a synthetic text block so the
        # existing _extract_text() anthropic path (which reads content[].text)
        # picks it up with zero changes needed there.
        import json as _json
        content = raw.get("content") or []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                content.append({"type": "text", "text": _json.dumps(block.get("input", {}))})
                break
        raw["content"] = content

    return raw


# ---- default real transport (OpenAI-compatible endpoints) ----

def _token_limit_param(spec: "ModelSpec") -> str:
    """The NAME of the request field that carries the token limit, for this model's provider.

    Seen live on 22/12: OpenAI's own API answers 400 to `max_tokens` on the models that reason
    ("Unsupported parameter: 'max_tokens' is not supported with this model. Use
    'max_completion_tokens' instead." — gpt-6.2-astra and gpt-6.2-sol), and it accepts
    `max_completion_tokens` on every chat model. The other OpenAI-compatible endpoints this
    transport serves (Mistral, DeepSeek, Gemini, OpenRouter, Cohere, Groq, a local server) are
    asked with `max_tokens`, as before: nothing was measured that says they take the new name.
    The rule is by PROVIDER, not by model name: a model name ages, the provider's API does not
    go back.

    "OpenAI's own API" is the provider `openai` AT OpenAI's address. The provider alone is not
    enough: `_detect_provider` answers "openai" for every address it does not know, and a line
    can say `_PROVIDER=openai` with a `_BASE_URL` of its own — a local server, another vendor.
    Those are "the other endpoints" of the paragraph above, and they get `max_tokens`. No
    address at all means the SDK's default, which is OpenAI's."""
    if spec.provider != "openai":
        return "max_tokens"
    url = (spec.base_url or "").lower()
    return "max_completion_tokens" if (not url or "api.openai.com" in url) else "max_tokens"


# ── CLIENT CACHE — one SDK client per (loop, class, base_url, key) ─────────
# Before: a NEW client at every call, never closed — HTTP pool never reused
# (TLS handshake at every turn) and file descriptors accumulating for the whole
# life of the daemon. The key includes the current loop so that processes that
# do several asyncio.run() (CLI, tests) do not reuse clients bound to a loop
# already closed. Client timeout/retry via SMUG_HTTP_TIMEOUT / SMUG_SDK_RETRIES.
_CLIENT_CACHE: Dict[tuple, Any] = {}

def _cached_client(cls_name: str, factory, base_url, api_key: str):
    try:
        loop_id = id(asyncio.get_running_loop())
    except RuntimeError:
        loop_id = 0
    ck = (loop_id, cls_name, base_url or "", api_key)
    client = _CLIENT_CACHE.get(ck)
    if client is None:
        client = factory()
        _CLIENT_CACHE[ck] = client
    return client

async def openai_transport(spec: ModelSpec, api_key: str, messages, schema, tools, max_tokens) -> Dict[str, Any]:
    from openai import AsyncOpenAI  # lazy
    _to      = float(os.getenv("SMUG_HTTP_TIMEOUT", "100"))
    _retries = int(os.getenv("SMUG_SDK_RETRIES", "1"))
    client = _cached_client(
        "openai",
        lambda: AsyncOpenAI(api_key=api_key, base_url=spec.base_url,
                            timeout=_to, max_retries=_retries),
        spec.base_url, api_key)
    kwargs: Dict[str, Any] = {
        "model": spec.api_model_id or spec.model_id,
        "messages": messages,
        _token_limit_param(spec): max_tokens,
    }
    if spec.extra_body:
        kwargs["extra_body"] = spec.extra_body
    if schema:
        kwargs["response_format"] = {"type": "json_object"}
        sys_msg = "Return ONLY a valid json object: " + json.dumps(schema)
        # Merge into the existing system message (always first) or prepend a new one.
        # Never append a second system message at the end — many providers reject it.
        if messages and messages[0].get("role") == "system":
            new_msgs = list(messages)
            new_msgs[0] = {**new_msgs[0],
                           "content": (new_msgs[0].get("content") or "") + "\n\n" + sys_msg}
            kwargs["messages"] = new_msgs
        else:
            kwargs["messages"] = [{"role": "system", "content": sys_msg}] + list(messages)
    if tools:
        kwargs["tools"] = tools
    resp = await client.chat.completions.create(**kwargs)
    return resp.model_dump()
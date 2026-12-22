"""
inspector.py — THE MODEL SENTINEL (box `recruit`).

What it does, in one sentence: it takes the raw call data of ALL the kingdoms plus
the catalog of available models, and produces ONE ROW PER MODEL with a
VERDICT and a CAUSE. No LLM, no network, stdlib only: it is Python looking
at numbers, and it must be able to run in an offline bench.

Why the cause, and not only the alarm
──────────────────────────────────────
§27 said "if a model does not work, send an alarm". That is not enough, and the
case that proves it is credit: a model that stops because the credit ran out
is NOT broken, and ordering its replacement is a wrong move taken on
a true fact. So the product of this file is not "broken/healthy" but
(verdict, cause), and the cause comes out of a DETERMINISTIC classification of the
error text that the Alchemist already saves. A fact is declared, not deduced
— and you do not pay a model to deduce it.

The three things this file knows that nobody would hand it on their own
───────────────────────────────────────────────────────────────────────
1) THE BREAKER HIDES THE BROKEN MODELS. It is already written in the docstring of
   `alchemist.tier_health()`: a model that fails enough to open the
   circuit breaker STOPS BEING TRIED, so it stops showing up among the
   failed ones. A dead model may have 3 failures, a wobbly one 200.
   Without crossing `ModelBreaker.snapshot()` this file would promote the
   dead one and condemn the wobbly one, IN SILENCE. The snapshot is in memory
   and per-process: it travels inside the payload (field `breaker`), it is not read from
   here.

2) ABSENCE FROM THE CATALOG IS NOT PROOF, IF THE CATALOG DOES NOT COVER THAT
   PROVIDER. The recruiter queries four providers (openrouter, mistral,
   deepseek, cohere); openai/google/groq/dashscope called directly are NOT
   in it. Saying "it is not in the catalog so it is gone" about a Google model
   would be a condemnation built on a gap. Coverage is DERIVED from the
   catalog itself (which providers are inside it), and outside that we
   declare `coverage_gap` instead of guessing.

3) `no-capacity` IS NOT THE MODEL. It is the string that the two Smuggler files write
   when our RateLimitGovernor did not hand over a key — no
   call ever left (`duration_ms=0`, explicit comment in
   smuggler.py/circle_smuggler.py). Counting it among the model's failures
   means condemning a model for a defect of our own house.

The handles (M01, M02, ...)
───────────────────────────
Every model in use gets a SHORT HANDLE, assigned here and stable
in the ordering of the report. It is needed because in the Kid Circle the Oracle sees a
BRIEF from the Consul about Kid and Elder, not their texts: a `qwen/qwen3.5-122b-a10b`
does not survive that passage, `M07` does. The figures pass handles around, never
names; resolving them is done by Python, against the tables it generated itself. A
nonexistent handle is refused — a hallucinated name would instead be pasted into
an env file.

LANGUAGE: the comments were in Italian, like the rest of the code, when this was written; `render()`
writes in ENGLISH (DA_FARE §38) — that text is read by the Kid, and it is the same
reason why the Journal was translated when the News circle began
reading it.

Contract: NEVER RAISES on dirty data. An unreadable kingdom is skipped
and DECLARED in the report; a report that is silent about a missing kingdom would be
worse than no report.
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

logger = logging.getLogger("Circle.Inspector")


# ══ THRESHOLDS — declared, not scattered ══════════════════════════════════════
# Each one is a choice, not a truth: they live here and in one place only, with
# the env as an override for the day the real fleet says otherwise.
MIN_CALLS      = int(os.getenv("INSPECTOR_MIN_CALLS", "5"))      # below: no verdict
FAIL_RATE_MUST = float(os.getenv("INSPECTOR_FAIL_MUST", "0.50")) # success below: MUST
FAIL_RATE_WARN = float(os.getenv("INSPECTOR_FAIL_WARN", "0.90")) # success below: SHOULD
SLOW_MS        = float(os.getenv("INSPECTOR_SLOW_MS", "45000"))  # average latency above: SHOULD
STALE_HOURS    = float(os.getenv("INSPECTOR_STALE_H", "48"))     # data from a kingdom older than this: suspect


# ══ THE STATE BETWEEN TWO RUNS ═══════════════════════════════════════════════
# A report says "now". An ALARM says "now, and not before" — and that is the
# difference between something you read and something you stop reading: a
# notice identical at every run becomes noise in three days, and on the fourth day
# nobody sees the new one among the others.
S_NUOVO    = "NEW"        # was not there last run
S_CAMBIATO = "CHANGED"    # was there, with a different verdict
S_ANCORA   = "STILL"      # identical to last run
S_MUTO     = "SILENT"     # was a problem, and NOW DOES NOT APPEAR ANY MORE IN THE DATA

# For how many runs a MUTE problem stays in memory. It is needed because a vanished problem
# does NOT leave the state: if it did, the day the model comes back
# healthy nobody would know it had been broken — and whoever had read the MUST would never
# find out it is fine. Worse: a problem could CLEAN UP ITS
# RECORD by vanishing for one run and coming back as "new". The cap exists only
# so that the state does not grow forever, and it is declared rather than infinite.
MUTI_MAX_GIRI = int(os.getenv("INSPECTOR_SILENT_RUNS", "12"))

# What share of the WATCHED failures must back a cause for that
# cause to be able to CHANGE the verdict (credit, key, our governor).
# Why it exists: those three branches exit early and STOP the replacement — they are
# the only rules that make a model innocent. A single `402` ending up by
# chance in a sample of twenty timeouts would be enough to turn "it must be changed" into
# "just pay", and the broken model would stay in the chain with an excuse. Below
# this threshold the cause is written in the reason but does not decide.
QUOTA_CAUSA_FORTE = float(os.getenv("INSPECTOR_CAUSE_SHARE", "0.5"))
# §5 — beyond these hours a provider's slice of the catalog is OLD and can
# no longer condemn anyone. It is not "the catalog is old" wholesale: it is
# per-provider, because the carry-over is per-provider. 48h is two runs of the daily
# scan plus margin: below it, a provider down for one night
# would keep doing its job; above it, we stop saying "gone" and
# go back to "I don't know".
CATALOG_STALE_H = float(os.getenv("INSPECTOR_CATALOG_STALE_H", "48"))

# ⚠ THE DISTINCTION THAT NOBODY MAKES AND THAT COSTS DEAR: a broken model that vanishes
# from the data is NOT a healed model. It is the opposite — a model that fails
# enough stops being called (the breaker skips it, or the King removes it by
# hand), so SILENCE IS THE EXPECTED SYMPTOM of a serious failure. Calling it
# "resolved" means canceling the alarm just when it has come true.
# For a problem to count as resolved it must be STILL IN THE DATA, with a
# healthy verdict.
VERDETTI_PROBLEMA = frozenset()   # filled in further below, after the verdicts


def _scrivi_atomico(path: str, testo: str) -> None:
    """tmp + os.replace, like RecruitStaging and CirclePyramid: whoever reads never
    catches a half-written file. It does not raise: losing the state costs one
    run of delta, letting the inspection die costs the whole report."""
    import tempfile
    try:
        d = os.path.dirname(os.path.abspath(path)) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(testo)
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except Exception as e:
        logger.warning(f"[INSPECTOR] scrittura fallita ({path}): {e}")


# ══ THE CAUSES ════════════════════════════════════════════════════════════════
CAUSA_AUTH      = "auth"           # chiave invalida/assente lato provider
CAUSA_CREDITO   = "no_credit"      # balance exhausted — NOT a broken model
CAUSA_SPARITO   = "gone"           # the provider no longer knows this model
CAUSA_LIMITE    = "rate_limit"     # 429 del provider
CAUSA_CAPACITA  = "provider_down"  # 5xx, sovraccarico
CAUSA_LENTO     = "timeout"        # time ran out on our side
CAUSA_INUSABILE = "unusable"       # it answers, but it cannot be used (empty, truncated, filtered)
CAUSA_LOCALE    = "local_throttle" # OUR governor: no call left
CAUSA_ALTROVE   = "unavailable_here"  # it exists, it works, but not from where we are
CAUSA_IGNOTA    = "unknown"        # matches nothing — a REAL category, not a bin

# THE EPISTEMIC STATE OF EACH RULE, declared row by row.
# Why this field exists: the rules below decide whether a model is
# GUILTY or INNOCENT, and they were born as hypotheses of whoever wrote them about what
# the providers answer. A wrong hypothesis here gives no error: it gives a
# clean and false verdict. Until a rule has been checked against
# reality, it must be possible to KNOW WHICH ONES, without rereading them all.
FONTE_OSSERVATA = "osservato"   # seen in a real log of this kingdom
FONTE_DOC       = "doc"         # on the provider's documentation
FONTE_IPOTESI   = "ipotesi"     # written from memory: TO BE VERIFIED


@dataclass(frozen=True)
class RegolaCausa:
    causa:   str
    pattern: str
    fonte:   str = FONTE_IPOTESI
    nota:    str = ""


# THE ORDER IS THE RULE: first match wins, and two overlaps are
# deliberate and must be read.
#   · CREDIT BEFORE LIMIT — at least one provider returns `insufficient_quota`
#     with HTTP 429, that is a BILLING problem disguised as a rate limit.
#     Reversing the order, a kingdom stopped by exhausted credit would be
#     filed as "too much traffic" and nobody would pay.
#   · GONE BEFORE UNUSABLE — "model not found" contains "not", and several
#     retirement wordings talk about content. The retirement is the bigger
#     news of the two and must not lose the race.
_REGOLE: Tuple[RegolaCausa, ...] = (
    RegolaCausa(CAUSA_LOCALE, r"no-capacity", FONTE_OSSERVATA,
                "stringa NOSTRA: smuggler.py e circle_smuggler.py la scrivono "
                "quando il RateLimitGovernor non consegna una chiave"),

    # AUTH — 403 confirmed as permissions at least on Gemini (PERMISSION_DENIED).
    # Geo-blocking, which I feared would end up here, has its own status and its own rule
    # (see CAUSA_ALTROVE): the ambiguity of the 403 is resolved, not inherited.
    RegolaCausa(CAUSA_AUTH,
                r"\b401\b|\b403\b|permission[\s_-]*denied|unauthorized|"
                r"invalid[\s_-]*api[\s_-]*key|authentication[\s_-]*(failed|error)|"
                r"invalid[\s_-]*token|no[\s_-]*api[\s_-]*key",
                FONTE_DOC, "Gemini: 403 PERMISSION_DENIED"),

    # CREDIT — five providers confirmed, and one has OVERTURNED a hypothesis:
    #   openai      429 + insufficient_quota   ← the credit-before-limit order
    #                                            was right, and it is confirmed
    #   anthropic   402 + billing_error
    #   deepseek    402 + "Insufficient Balance"
    #   openrouter  402 + "insufficient credits"
    #   cohere      429 + "trial token rate limit exceeded"   ⚠ THE REVERSAL
    # The Cohere case is the one this rule existed to catch and did NOT
    # catch: the phrase contains "rate limit" and nothing else resembling a
    # credit, so it ended up in `rate_limit` -> WATCH instead of MUST, and an exhausted
    # trial key remained a trifle to keep an eye on.
    # ⚠ It stays ambiguous on its own: on Cohere trial keys that phrase covers both the
    # per-minute limit and the monthly cap. It sits here all the same because THE
    # CONSEQUENCE IS THE SAME either way — a trial key must be changed or
    # promoted, not waited for.
    RegolaCausa(CAUSA_CREDITO,
                r"\b402\b|insufficient[\s_-]*(balance|credit|credits|funds|quota)|"
                r"billing[\s_-]*error|payment[\s_-]*required|billing|"
                r"out[\s_-]*of[\s_-]*credit|credit[\s_-]*(exhaust|depleted)|"
                r"top[\s_-]*up|trial[\s_-]*token[\s_-]*rate[\s_-]*limit",
                FONTE_DOC,
                "openai 429/insufficient_quota · anthropic 402/billing_error · "
                "deepseek 402/Insufficient Balance · openrouter 402/insufficient "
                "credits · cohere 429/trial token rate limit"),

    # GONE — four wordings confirmed. The 404 stays wide on purpose:
    # it is the most reliable signal there is, given that deprecation in the
    # catalog almost never arrives (see `deprecated` on ModelVerdict).
    RegolaCausa(CAUSA_SPARITO,
                r"\b404\b|model[\s_-]*not[\s_-]*found|not_found_error|"
                r"unknown[\s_-]*model|no[\s_-]*such[\s_-]*model|"
                r"does[\s_-]*not[\s_-]*exist|is_deprecated|model[\s_-]*"
                r"(is[\s_-]*)?(deprecated|retired|removed|sunset|discontinued)|"
                r"decommission",
                FONTE_DOC,
                "openai model_not_found · anthropic not_found_error · mistral "
                "unknown_model · cohere \"model '*' not found\" · groq 404"),

    # NOT FROM HERE — NEW category, and the research made it necessary.
    # Gemini answers 400 + FAILED_PRECONDITION when the model is not
    # served in our region. Before, it fell into `unknown`; had I put it
    # in `auth` it would have been worse, because `auth` declares the model
    # INNOCENT and nobody would change it — while from here it will never work.
    RegolaCausa(CAUSA_ALTROVE,
                r"failed[\s_-]*precondition|not[\s_-]*available[\s_-]*in[\s_-]*your|"
                r"(user[\s_-]*)?location[\s_-]*is[\s_-]*not[\s_-]*supported|"
                r"country[\s_-]*not[\s_-]*supported|region[\s_-]*not[\s_-]*supported",
                FONTE_DOC, "Gemini: 400 FAILED_PRECONDITION (geo)"),

    RegolaCausa(CAUSA_LIMITE,
                r"\b429\b|rate[\s_-]*limit|too[\s_-]*many[\s_-]*requests|"
                r"requests[\s_-]*per[\s_-]*(minute|second|day)",
                FONTE_DOC, "perde di proposito contro CREDITO: v. l'ordine sopra"),

    # CAPACITY — added Groq's 498, which is non-standard and which no
    # rule on 5xx statuses would ever have caught.
    RegolaCausa(CAUSA_CAPACITA,
                r"\b50[0234]\b|\b498\b|flex[\s_-]*tier|overloaded|"
                r"service[\s_-]*unavailable|server[\s_-]*error|capacity|"
                r"bad[\s_-]*gateway",
                FONTE_DOC, "groq 498 Flex Tier Capacity Exceeded"),

    RegolaCausa(CAUSA_LENTO,
                r"timeout|timed[\s_-]*out|deadline|read[\s_-]*operation",
                FONTE_OSSERVATA, "i timeout li scrive il nostro client, non il provider"),

    RegolaCausa(CAUSA_INUSABILE,
                r"empty[\s_-]*(response|reply|content)?|blank|no[\s_-]*content|"
                r"content[\s_-]*filter|invalid[\s_-]*json|unparse|malformed|"
                r"max[\s_-]*tokens|truncat|length[\s_-]*limit|refus|finish_reason|"
                # 25/10 (item 229 d): `reasoning-starved` is the signature that the
                # Smuggler writes ON PURPOSE for this rule (`smuggler.py`, the starved
                # branch), and the rule did not read it: it ended up `unknown`.
                # Since P54 it is also the final row of a repeated starvation in K1.
                r"starv",
                FONTE_IPOTESI,
                "l'unica rimasta ipotesi: nessun provider documenta come si "
                "presenta una risposta inutilizzabile, perche' per loro non e' un "
                "errore. Si chiude guardando un log vero, non una documentazione"),
)

_REGOLE_CAUSA: Tuple[Tuple[str, str], ...] = tuple((r.causa, r.pattern) for r in _REGOLE)


def regole_da_verificare() -> List[RegolaCausa]:
    """The rules that nobody has yet checked against reality. It is not a
    curiosity: each one decides the guilt or innocence of a model, and a wrong
    one does not fail — it produces a clean and false verdict. Having them in a
    list is the difference between a declared debt and a forgotten one."""
    return [r for r in _REGOLE if r.fonte == FONTE_IPOTESI]


_REGOLE_COMPILATE = tuple((c, re.compile(p, re.I)) for c, p in _REGOLE_CAUSA)

# Causes that are NOT the model's fault. The distinction is not cosmetic: it is
# what keeps this file from ordering the replacement of a healthy
# model because a credit card expired or because our governor was
# short of keys.
CAUSE_NON_DEL_MODELLO = frozenset({CAUSA_AUTH, CAUSA_CREDITO, CAUSA_LOCALE})
# PROVIDER causes: if they hit several models of the same provider, the
# news is ONE (the provider is blocked), not N.
CAUSE_DI_PROVIDER = frozenset({CAUSA_AUTH, CAUSA_CREDITO})


# ══ THE REMOVAL REASONS ═══════════════════════════════════════════════════════
# THEY ARE NOT THE CAUSES ABOVE, and the difference is the whole reason for this
# block. A CAUSE answers "why did this call fail"; a REMOVAL
# REASON answers "why did this model leave the chain". The two questions
# do not imply each other in either direction:
#   · a model can leave because of POLICY_FREE without ever having failed once,
#     and no cause would say so;
#   · a model can fail a thousand times for `auth` and NOT leave, because it is
#     not its fault.
# Why a CODE and not the English sentence that is already in `why`: the blacklist
# (§B) serves to not propose again in the next run what has just been removed, and
# deriving it by rereading prose would mean depending on how whoever wrote it
# phrased it that day. The prose is regenerated from the codes; the codes
# cannot be recovered from the prose.
# ⚠ AND NO FIGURE EVER WRITES THEM. Same rule by which the Oracle does not write
# model names: the last hand on a string that will end up in persisted
# data is Python.
RIM_CREDITO  = "CREDIT_EXHAUSTED"
RIM_SPARITO  = "MODEL_GONE"
RIM_RITIRATO = "DEPRECATED"
RIM_NON_QUI  = "UNAVAILABLE_HERE"
RIM_QUALITA  = "FAILING"
RIM_POLITICA = "POLICY_FREE"
RIM_NESSUNA  = ""     # It is NOT a removal. It is a declared value, not a void.

# WHAT each code EXCLUDES, and it is the column that makes the code more useful
# than the sentence. `CREDIT_EXHAUSTED` is the ACCOUNT's balance: proposing another
# model of the same provider is useless, so it excludes the whole PROVIDER.
# `MODEL_GONE` excludes the model and nothing else — the provider is perfectly
# fine, and deleting all of it would remove healthy models from the choice.
# Getting this column wrong gives no error: it gives a blacklist that wipes out a
# live provider, or that proposes again the model just removed.
ESCLUDE_PROVIDER = "provider"
ESCLUDE_MODELLO  = "model"

# WHO WRITES THE CODE. It exists for the same reason as `FONTE_*` on the cause
# rules: if every member of the set were by construction a verdict of the
# Inspector, this would not be a closed set — it would be the Inspector's
# verdicts under another name, and the first removal decided elsewhere would
# have nowhere to go. `POLICY_FREE` is that case today: the list of free
# providers that the King updates by hand is a CIRCLE SLOT (§57), not a datum of
# the Inspector — it says how the models in use are doing, not which ones are wanted.
SCRITTO_QUI     = "inspector"   # a branch of `_decidi` writes it
SCRITTO_ALTROVE = "circle"      # no branch here writes it, and it is not an oversight


@dataclass(frozen=True)
class MotivoRimozione:
    codice:  str
    esclude: str
    scritto: str
    nota:    str = ""


_MOTIVI: Tuple[MotivoRimozione, ...] = (
    MotivoRimozione(RIM_CREDITO, ESCLUDE_PROVIDER, SCRITTO_QUI,
                    "saldo dell'account finito (§58). Il modello non e' rotto: "
                    "e' l'unico codice che esclude il provider e non il modello"),
    MotivoRimozione(RIM_SPARITO, ESCLUDE_MODELLO, SCRITTO_QUI,
                    "il provider non lo elenca piu', o l'ha ritirato senza dirlo"),
    MotivoRimozione(RIM_RITIRATO, ESCLUDE_MODELLO, SCRITTO_QUI,
                    "ritiro ANNUNCIATO: ha una data di fine e non e' ancora "
                    "sparito — si esce prima, non dopo il 404"),
    MotivoRimozione(RIM_NON_QUI, ESCLUDE_MODELLO, SCRITTO_QUI,
                    "esiste e funziona, non da dove giriamo noi. Non e' un "
                    "guasto e non passera' MAI: aspettare non e' una strategia"),
    MotivoRimozione(RIM_QUALITA, ESCLUDE_MODELLO, SCRITTO_QUI,
                    "fallisce per colpa sua, o il breaker lo ha aperto. E' il "
                    "codice che impedisce di riproporre il giro dopo cio' che "
                    "e' appena stato tolto per lo stesso motivo"),
    MotivoRimozione(RIM_POLITICA, ESCLUDE_MODELLO, SCRITTO_ALTROVE,
                    "il cerchio non vuole piu' questa classe di modelli (§57). "
                    "Nessun fallimento lo precede, e nessuna causa lo direbbe"),
)

MOTIVI_RIMOZIONE = frozenset(m.codice for m in _MOTIVI)
_ESCLUDE = {m.codice: m.esclude for m in _MOTIVI}


def esclusione(codice: str) -> str:
    """Code -> what it puts on the blacklist (`""` if it is not a removal).

    An UNKNOWN code returns `""`, that is it excludes nothing. It is deliberate: the
    harm of not excluding is a model proposed again and discarded again next run;
    the harm of excluding on a code that nobody declared would be a
    blacklist that grows on its own on strings that nobody guarantees — and it is
    exactly what this block exists to prevent."""
    return _ESCLUDE.get(codice or "", "")


def motivi_non_scritti_qui() -> List[MotivoRimozione]:
    """The codes that the Inspector never emits. Twin of
    `regole_da_verificare()`: the debt is declared, not discovered."""
    return [m for m in _MOTIVI if m.scritto != SCRITTO_QUI]


# ══ I VERDETTI ════════════════════════════════════════════════════════════════
V_REPLACE     = "REPLACE"          # it must be changed, it is a fact
V_PAY         = "PAY_OR_REPLACE"   # it works, the credit is missing
V_FIX         = "FIX_CONFIG"       # it is not the model: it is the key/the configuration
V_WATCH       = "WATCH"            # it degrades, it is not dead
V_RETIRED     = "RETIRED"          # already out of the chain: NOTHING TO DO
V_BLOCKED     = "PROVIDER_BLOCKED" # the true verdict is on the provider, not here
V_THIN        = "NO_DATA"          # sample too small to say anything
V_OK          = "OK"

# Three lanes, and they NEVER mix. It is the property that makes this
# file useful: `MUST` means "it is a fact", and if an advice could get in, the King
# would have to reread the mandatory list too.
S_MUST = "MUST"
S_SHOULD = "SHOULD"
S_FYI = "FYI"

_ORDINE_SEVERITA = {S_MUST: 0, S_SHOULD: 1, S_FYI: 2}

# The verdicts that are a PROBLEM. It serves the delta: a problem that vanishes from the
# data is not resolved (see the note on S_MUTO), and one that stays with a
# healthy verdict is. Declared here rather than deduced from severity: `PROVIDER_BLOCKED`
# is FYI but remains a problem, and `NO_DATA` never was one.
VERDETTI_PROBLEMA = frozenset({V_REPLACE, V_PAY, V_FIX, V_WATCH, V_BLOCKED})


def classifica(errore: Optional[str]) -> str:
    """Error text -> cause. First rule that matches. Empty/None ->
    `unknown`: a failure without text is a failure whose reason we do not
    know, and pretending to know it is exactly the defect this file
    exists not to commit."""
    if not errore:
        return CAUSA_IGNOTA
    testo = str(errore)
    for causa, rx in _REGOLE_COMPILATE:
        if rx.search(testo):
            return causa
    return CAUSA_IGNOTA


def _intero(x: Any, default: int = 0) -> int:
    """Usable integer, or the default. It exists for a row that the bench
    found in the first run: an `int(r.get("calls") or 0)` on a kingdom that had
    written `"calls": "tre"` RAISES, and with it the whole inspection dies — that is
    all the other kingdoms, for the wrong field of just one. The contract of
    this file is the opposite: what cannot be read is skipped and declared."""
    try:
        v = int(x)
    except (TypeError, ValueError):
        return default
    return v


def _finito(x: Any) -> bool:
    """Usable number? The sentinels of the OpenRouter routers are worth -1 per
    token (-1e6 per million) and a negative cost does not fail: it POLLUTES
    every ordering in silence. Same rule as princess_alchemist (§7a)."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return False
    return math.isfinite(v) and v >= 0.0


def _data_sana(ts: Any, now: float) -> Optional[float]:
    """A date in the future is not a date: it is a broken clock. Here it returns
    `None` — "I don't know when it was read" — and is NOT squashed to `now`.

    ⚠ The difference from the clamp of `CatalogStore` is deliberate, and the first attempt
    at a fix got it wrong. There, `min(scan_ts, now)` degrades to "I use the arrival
    time", which is the previous behavior and is sensible. Here it is not: squashing
    to `now` means declaring the reading **freshest**, and a wrong
    reading would beat every true reading — the defect survives its own
    fix, just with a different number.

    A date that cannot be believed must not WIN: it must leave the
    comparison. This way a well-dated reading displaces the wrong one in
    both arrival orders, which is the only property that matters."""
    try:
        v = float(ts)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(v) or v > now:
        return None
    return v


def _num_segnato(x: Any) -> bool:
    """Like `_finito`, but it admits NEGATIVES. It exists because `_finito` was born
    for PRICES, where a value below zero is a router sentinel and must be
    thrown away — and reusing it elsewhere brings that rule along without anyone
    seeing it.

    The real case (audit, L6): `key_limit_remaining_usd` can come back NEGATIVE
    when a concurrent burst overshoots the key's cap. Read with
    `_finito` it became "absent" -> the report printed *remaining unknown*
    on a state that we know perfectly well, and it is the one that sends the 402s:
    **over the cap**. A known failure read as unknown is worse than an unknown
    failure, because whoever reads stops looking for it."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return False
    return math.isfinite(v)


# AN ABSENT PRICE AND A FALSE PRICE ARE TWO DIFFERENT THINGS, and confusing them cost
# three providers out of four. Measured on the real catalog of 08/08 (411 models):
#   · openrouter  → 315 true prices, 17 at zero, 5 SENTINELS at -1e6
#   · mistral (52), cohere (20), deepseek (2) → price_in/price_out = None, ALL
# That is: only OpenRouter publishes prices in the model list. A rule that
# discards "invalid price" throws away mistral, cohere and deepseek ENTIRELY, and
# the Elder would choose the replacements from a single provider without anyone
# saying so. `None` = the provider does not declare it (the model stays, the price does not);
# negative = it is a sentinel and the number is a lie (the model goes out).
def _prezzo(x: Any) -> Optional[float]:
    """None = not declared. Raises nothing; absurd values become None
    only by going through `_sentinella`."""
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _sentinella(x: Any) -> bool:
    """True if the number is a SENTINEL: declared but impossible. The meta routers
    of OpenRouter (`openrouter/auto`, `fusion`, `pareto-code`…) are worth
    -1 per token, and without this check they would be the cheapest candidates
    in the world — besides not being models."""
    v = _prezzo(x)
    return v is not None and v < 0.0


# ══ THE VERDICT OF A MODEL ════════════════════════════════════════════════════
@dataclass
class ModelVerdict:
    handle:        str            # M01 — what the figures pass around
    kingdom:       str
    provider:      str
    model:         str
    roles:         Tuple[str, ...] = ()   # "elder/premium", "kid/assigned", ...
    calls:         int   = 0
    ok:            int   = 0
    failed:        int   = 0
    success_rate:  Optional[float] = None
    avg_ms:        float = 0.0
    cost_total:    float = 0.0
    cost_avg:      float = 0.0
    causes:        Dict[str, int] = field(default_factory=dict)
    cause:         str   = CAUSA_IGNOTA
    # HOW MUCH the declared cause is worth. `campione` = how many failures we were
    # able to look at out of how many happened; `quota` = what share of
    # those looked at backs the dominant cause. Two different numbers: you can
    # have a tiny and unanimous sample, or a large and divided one, and the two things
    # authorize different moves.
    campione:      float = 0.0
    quota:         float = 0.0
    breaker_open:  bool  = False
    breaker_fails: int   = 0
    in_catalog:    Optional[bool] = None   # None = the catalog does not cover the provider
    # L1 (audit) — `Optional`, like `RecruitModel.deprecated`: `bool()` made
    # "the provider does not say" go back to "it is not deprecated", flattening again
    # downstream the distinction won upstream. Harmless for rule (11),
    # which looks only at True — but it is the same distinction predicated everywhere,
    # and a single exception teaches that it can be done.
    gratis:        bool  = False   # free tier: fails more BY DESIGN
    # ⚠ RETIREMENT IS WATCHED ON ONE PROVIDER OUT OF FOUR. Updated on 09/08
    # after measuring the real cause; before, it said here that none of the
    # four declared it "or the recruiter does not normalize it", which was a
    # line of reasoning and not a verification. The real picture, provider by provider:
    #   · cohere     — `is_deprecated`, explicit boolean: IT IS WATCHED.
    #                  Until 09/08 twenty models out of N were read (the
    #                  first page), so the signal was there and did not arrive.
    #   · openrouter — `deprecation_date`: present = announced retirement. It holds,
    #                  but it says only what the intermediary knows about its deaths.
    #   · mistral    — `archived`: WEAK signal, born for fine-tuned models. It is not
    #                  an end-of-life date and must not be read as one.
    #   · deepseek   — NOTHING, and it is the case that motivated the whole recruiter
    #                  (deepseek-chat/-reasoner retired on 24/07 without a flag).
    #                  Here retirement is NOT watched: the only warning is the
    #                  `removed` of the diff, that is after, or a 404 on the call.
    # So rule (11) can fire — but its absence does not say "no
    # model is about to be retired": it says "none of the providers that speak
    # has announced it". On deepseek it says nothing at all.
    deprecated:    Optional[bool] = None   # None = the provider does not declare it
    in_chain:      Optional[bool] = None   # None = the kingdom does not declare the chains
    in_uso_da:     Optional[float] = None
    # THE ENV ROWS that hold this model ("QUEEN_MODEL_1", ...). They come
    # from the declaration of the chains and from nowhere else: it is the only way
    # to name the row to change without guessing it. Empty = we do not know,
    # and the resolver refuses the order instead of writing a plausible key.
    slots:         Tuple[str, ...] = ()
    finestra_mista: bool = False           # see below: the aggregate mixes before/after
    stale_source:  bool  = False           # the kingdom has not sent data for too long
    verdict:       str   = V_OK
    severity:      str   = S_FYI
    why:           str   = ""
    # THE REMOVAL REASON, from the closed set and never from a sentence. It sits
    # next to `why` and not inside it: `why` is for the King, this one is for the next
    # turn. ⚠ It is NOT deduced from `(verdict, cause)`: two branches produce
    # `REPLACE`+`MUST` for different reasons — gone from the catalog and breaker
    # open — and a downstream map would not know which of the two fired.
    # That is why EVERY branch of `_decidi` writes it, on the same row as the
    # verdict, where the reason is still known.
    removal:       str   = RIM_NESSUNA
    # ── the comparison with the previous run ───────────────────────────
    stato:         str   = S_NUOVO      # NEW / CHANGED / STILL
    verdetto_prima: str  = ""           # what last run said
    visto_da:      Optional[float] = None   # first run in which the problem exists
    giri:          int   = 1            # for how many runs it has been like this

    @property
    def chiave(self) -> str:
        """THE PERSISTENT IDENTITY, and it is not the handle. The handles (M01…) are
        reassigned at every run because they depend on WHO IS THERE that run: a
        model that vanishes shifts down all those below it. Using them as
        identity between two runs would make every model below the first one that
        vanished show as "changed" — a mass alarm from a single fact. The handle is
        a tool INTERNAL to a report; the identity is this."""
        return f"{self.kingdom}|{self.provider}|{self.model}"

    @property
    def etichetta(self) -> str:
        return f"{self.kingdom} · {self.provider}/{self.model}"


@dataclass
class ProviderFinding:
    """A piece of news that concerns a PROVIDER, not a model. It exists so that the circle
    does not write six replacements when a single key expired."""
    kingdom:  str
    provider: str
    cause:    str
    models:   Tuple[str, ...]      # maniglie coinvolte
    severity: str = S_MUST
    why:      str = ""


@dataclass
class ProblemaMuto:
    """A problem that was there last run and NOW DOES NOT APPEAR IN THE DATA.

    It is not one row less: it is a question. A model stops appearing for
    two opposite reasons — the King removed it (excellent) or it stopped
    answering altogether and nobody calls it any more (terrible) — and the data, alone,
    do not tell them apart. So the silence is declared instead of being filed
    as a recovery."""
    kingdom:  str
    provider: str
    model:    str
    verdetto_prima: str
    severita_prima: str
    visto_da: Optional[float] = None
    giri_muto: int = 1


@dataclass
class RealmNote:
    """What we know, and what we do NOT know, about a kingdom. A report that is silent about
    an absent kingdom is worse than no report: whoever reads would assume that
    kingdom is fine."""
    kingdom:   str
    ts:        float = 0.0
    age_h:     Optional[float] = None
    rows:      int = 0
    has_breaker: bool = False
    has_chains:  bool = False
    has_credit:  bool = False
    cause_aggregate: bool = False   # False = causes from the 20-row fallback
    # The providers that the kingdom SAYS it reaches (block 2 of item 118).
    # ⚠ Three states, not two, and it is the reason why it is `Optional` and not `list`:
    #   None  = the kingdom did not declare it — a hole, and the report says so;
    #   []    = declared, and it reaches none — a fact one decides on;
    #   [...] = declared.
    # An empty starting `list` would have squashed the first two into one, and the
    # kingdom that stays silent would have been read as the kingdom that has no keys.
    reachable_providers: Optional[List[str]] = None
    # Nodes that the kingdom LOST because no chain answered (K1 sends it
    # since 11/08, item 85). ⚖️ It sits here and not among the model verdicts because
    # it is not a fact OF a model: it is how much it cost the kingdom that
    # nobody answered. The ledger says WHICH chains died, this says
    # HOW MUCH work died with them — and without it, a breaker full of open
    # circuits reads as a technical problem instead of as production at a standstill.
    # 0 = the kingdom did not send it or did not lose any: in both cases
    # there is nothing to say, and the row does not appear.
    nodes_lost_no_model: int = 0
    stale:     bool = False
    problem:   str = ""


# ══ THE REPORT ════════════════════════════════════════════════════════════════
@dataclass
class InspectorReport:
    ts:        float
    realms:    List[RealmNote]      = field(default_factory=list)
    models:    List[ModelVerdict]   = field(default_factory=list)
    providers: List[ProviderFinding] = field(default_factory=list)
    catalog_ts:        Optional[float] = None
    catalog_size:      int = 0
    catalog_providers: Tuple[str, ...] = ()
    # §5 — coverage is not enough: we need to know WHEN each slice was read. The store reports
    # the providers that did not answer, and their slice stays in the catalog with its true date.
    # Empty = the document does not declare it (old store), which is "I don't know", not "all
    # fresh".
    catalog_age_h:          Dict[str, float] = field(default_factory=dict)
    catalog_stale_providers: Tuple[str, ...] = ()
    catalog_diff:      Dict[str, Any]  = field(default_factory=dict)
    credit:    Dict[str, Dict[str, Any]] = field(default_factory=dict)
    muti:      List[ProblemaMuto] = field(default_factory=list)
    ha_stato:  bool = False        # False = first run, or state not configured

    # ── the three lanes ─────────────────────────────────────────────────
    def must(self)   -> List[ModelVerdict]: return [m for m in self.models if m.severity == S_MUST]
    def should(self) -> List[ModelVerdict]: return [m for m in self.models if m.severity == S_SHOULD]

    # ── the delta ───────────────────────────────────────────────────────
    def novita(self) -> List[ModelVerdict]:
        """What the last run did not say: new or worsened problems.
        It is the list to look at first — and on the FIRST run it is empty by design, not by
        mistake: without a term of comparison everything would be "new" and the alarm would be
        born shouting."""
        if not self.ha_stato:
            return []
        return [m for m in self.models
                if m.stato in (S_NUOVO, S_CAMBIATO) and m.verdict in VERDETTI_PROBLEMA]

    def risolti(self) -> List[ModelVerdict]:
        """Yesterday's problems that are healthy today. ONLY models STILL PRESENT in the data: one
        that vanished sits in `muti`, and that difference is the heart of this file (see the note
        on S_MUTO)."""
        if not self.ha_stato:
            return []
        return [m for m in self.models
                if m.verdetto_prima in VERDETTI_PROBLEMA
                and m.verdict not in VERDETTI_PROBLEMA]

    def niente_di_nuovo(self) -> bool:
        """True when there is nothing to report to a human. The point is practical: an alarm that
        fires on every run stops being read."""
        return self.ha_stato and not (self.novita() or self.risolti() or self.muti)

    def by_handle(self, handle: str) -> Optional[ModelVerdict]:
        """Handle -> model, or None. This is the RESOLVER: when the Oracle says "M07", this is
        where M07 becomes an exact string again. A handle that does not exist returns None and the
        caller refuses it — no figure ever writes a model name,
        so no name can be invented."""
        h = (handle or "").strip().upper()
        for m in self.models:
            if m.handle == h:
                return m
        return None

    def activity(self) -> Dict[str, int]:
        """The counters for the Guardian's layer B. All at zero ⇒ there is nothing to judge and
        the reunion must not open. To be declared in the spec ONLY the day this
        field really travels
        (rule "no orphan key")."""
        d = self.catalog_diff or {}
        return {
            "models_watched":  len(self.models),
            "calls_period":    sum(m.calls for m in self.models),
            "verdicts_must":   len(self.must()),
            "verdicts_should": len(self.should()),
            "verdicts_new":    len(self.novita()),
            "silent_problems": len(self.muti),
            "provider_alarms": len(self.providers),
            "catalog_changes": (len(d.get("new") or []) + len(d.get("removed") or [])
                                + len(d.get("price_changed") or [])
                                + len(d.get("newly_deprecated") or [])),
        }

    # ── the text the Kid will read — IN ENGLISH (§38) ───────────────────
    def render(self, max_rows: int = 60) -> str:
        R: List[str] = []
        A = R.append
        A("INSPECTOR — MODEL VERDICTS")
        A(f"Compiled: {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(self.ts))}")
        A("")

        # 1. What we know and what we don't. Before any verdict, because a verdict read without
        #    knowing what data it rests on is a trap.
        A("── DATA IN HAND ──")
        for r in self.realms:
            if r.problem:
                A(f"  {r.kingdom:<10} UNREADABLE — {r.problem}")
                continue
            eta = f"{r.age_h:.1f}h old" if r.age_h is not None else "age unknown"
            mancano = [n for n, ok in (("breaker", r.has_breaker),
                                       ("chains", r.has_chains),
                                       ("credit", r.has_credit),
                                       ("failure_causes", r.cause_aggregate),
                                       ("reachable_providers",
                                        r.reachable_providers is not None)) if not ok]
            coda = f"  MISSING: {', '.join(mancano)}" if mancano else ""
            A(f"  {r.kingdom:<10} {r.rows:>4} model rows, {eta}"
              + ("  ⚠ STALE" if r.stale else "") + coda)
            if r.reachable_providers is not None:
                # IT IS PRINTED, and it is not cosmetic: it is the only place where a human sees
                # this set CHANGE from one run to the next. The day a new key reaches a kingdom,
                # the row notices it by itself. A field that travels and is read nowhere would be
                # `recruit_policy.json` a second time — that is, the
                # defect that item 118
                # exists to close.
                elenco = ", ".join(r.reachable_providers) or "NONE — this realm can reach no provider"
                A(f"             reachable: {elenco}")
            if r.nodes_lost_no_model:
                # In English like everything a model reads (§38), and RIGHT BELOW the kingdom's row:
                # it is the cost of those numbers,
                # not a separate statistic.
                A(f"             ⚠ {r.nodes_lost_no_model} task(s) died with no model "
                  f"available — that is work lost, not just calls failed.")
        # If NO kingdom sends the aggregated causes, the sentence must be said once and loudly:
        # without it, the reader thinks "unknown" describes the failures rather than our
        # observation window.
        if self.realms and not any(r.cause_aggregate for r in self.realms if not r.problem):
            A("  ⚠ causes come from the last 20 failures PER REALM, not from the "
              "whole period: where a cause reads 'unknown' it may mean we did not "
              "look, not that the failure was unexplained.")
        dubbie = regole_da_verificare()
        if dubbie:
            # The report declares its own fragility. Whoever reads a causal verdict must know that
            # the rule that produced it may never have been
            # compared with a real error.
            A(f"  ⚠ {len(dubbie)} of {len(_REGOLE)} cause rules are UNVERIFIED "
              f"guesses about provider error strings "
              f"({', '.join(r.causa for r in dubbie)}). Where they are wrong, a "
              f"verdict here is clean and false.")
        if self.catalog_ts is None:
            A("  catalog    ABSENT — 'gone' cannot be asserted for any model")
        else:
            eta = (self.ts - self.catalog_ts) / 3600.0
            A(f"  catalog    {self.catalog_size} models, {eta:.1f}h old, "
              f"covers: {', '.join(self.catalog_providers) or '—'}")
            # §5 — the slice of a provider carried over by the carry-over carries its TRUE date,
            # which is not the document's. Saying so here is the whole point: without it,
            # the report shows a single age and
            # the reader believes it holds for everyone.
            if self.catalog_stale_providers:
                dettaglio = ", ".join(
                    f"{p} {self.catalog_age_h.get(p, 0.0):.0f}h"
                    for p in self.catalog_stale_providers)
                A(f"             STALE SLICES ({dettaglio}) — carried over, not "
                  f"re-read: 'gone' is NOT asserted for these providers")
        if self.credit:
            for prov, c in sorted(self.credit.items()):
                bal = c.get("balance_usd")
                spent = c.get("spent_since_usd")
                riga = f"  credit     {prov}: "
                riga += f"${bal:.2f} as of {time.strftime('%Y-%m-%d', time.gmtime(c.get('as_of', 0)))}" \
                    if _finito(bal) else "balance unknown"
                # Real balance and estimate are shown SIDE BY SIDE and never merged: subtraction accumulates
                # error (cost_usd is NULL without a tariff) and a single number would become an ever more
                # confident lie.
                if _finito(spent):
                    riga += f"  (estimated spend since then: ${spent:.2f})"
                A(riga)
                # §4quater — ONE ROW PER KEY. With every kingdom reading its own, "openrouter" is N keys:
                # showing only one
                # would tell the story of one on behalf of all.
                for imp, k in sorted(c.get("keys", {}).items()):
                    chi = "+".join(k.get("kingdoms") or ()) or "?"
                    rem, cap = k.get("key_limit_remaining_usd"), k.get("key_limit_usd")
                    # `_num_segnato` and not `_finito`: a NEGATIVE remainder means ABOVE THE CAP, which is
                    # the state that sends the 402s — not a value to throw away.
                    # The cap, instead, stays `_finito`:
                    # a negative cap means nothing.
                    if _finito(cap):
                        if _num_segnato(rem) and float(rem) < 0:
                            q = f"OVER CAP by ${-float(rem):.2f} of ${cap:.2f}"
                        elif _num_segnato(rem):
                            q = f"${rem:.2f} of ${cap:.2f} left"
                        else:
                            q = f"${cap:.2f} cap, remaining unknown"
                        if k.get("key_limit_reset"):
                            q += f", resets {k['key_limit_reset']}"
                    else:
                        q = "no spending cap"
                    used = k.get("key_usage_usd")
                    speso = f"${used:.2f}" if _num_segnato(used) else "unknown"
                    A(f"             key {imp[:8]} [{chi}]: {q} · spent {speso}")
                if c.get("keys"):
                    # The sum is "how much we spent passing through here", true anyway; it is NOT a balance,
                    # and caps are not summed.
                    riga = (f"             spent via our keys: "
                            f"${c.get('spent_via_our_keys_usd', 0.0):.2f} "
                            f"across {len(c['keys'])} key(s)")
                    if c.get("usage_unknown_keys"):
                        riga += f" ({c['usage_unknown_keys']} not reporting usage)"
                    if c.get("same_account") is not True and len(c["keys"]) > 1:
                        riga += " — same account UNKNOWN: /api/v1/key gives no account id"
                    A(riga + "  (NOT the account balance)")
        A("")

        # 2. The blocked providers — BEFORE the models, because they change the reading of all the
        #    rows that concern them.
        if self.providers:
            A("── PROVIDER-LEVEL (read this before judging any model below) ──")
            for p in self.providers:
                A(f"  [{p.severity}] {p.kingdom} · {p.provider} — {p.cause}: {p.why}")
                A(f"           affects: {', '.join(p.models)}")
            A("")

        # 2bis. THE DELTA — what a human reads first, and often the only thing they read.
        #       It goes BEFORE the lanes because "what has changed" is a different question
        #       from "how are we", and whoever opens
        #       this text usually has the first.
        if self.ha_stato:
            nuove, risolte = self.novita(), self.risolti()
            A("── SINCE THE PREVIOUS RUN ──")
            if not (nuove or risolte or self.muti):
                A("  Nothing changed. Same verdicts as last time.")
            for m in nuove:
                da = f" (was {m.verdetto_prima})" if m.verdetto_prima else ""
                A(f"  + NEW      {m.handle} {m.etichetta} → {m.verdict}{da}")
            for m in risolte:
                A(f"  - RESOLVED {m.handle} {m.etichetta}: "
                  f"{m.verdetto_prima} → {m.verdict}")
            for s in self.muti:
                # Phrased as a QUESTION, not as an outcome: the data cannot tell whether it was removed or
                # stopped answering.
                da = f" for {s.giri_muto} runs" if s.giri_muto > 1 else ""
                A(f"  ? SILENT   {s.kingdom} · {s.provider}/{s.model} was "
                  f"{s.verdetto_prima} and no longer appears in the data{da}. "
                  f"Removed on purpose, or stopped being called at all?")
            A("")

        # 3. The three lanes, separate by construction.
        for sev, titolo in ((S_MUST,   "MUST CHANGE — established fact"),
                            (S_SHOULD, "SHOULD CONSIDER — judgement, not fact"),
                            (S_FYI,    "FOR INFORMATION")):
            righe = [m for m in self.models if m.severity == sev]
            if not righe:
                continue
            A(f"── {titolo} ({len(righe)}) ──")
            for m in righe[:max_rows]:
                sr = f"{m.success_rate:.0%}" if m.success_rate is not None else "n/a"
                # The age of a problem does not soften it: it is declared because "it has been like this for
                # six runs" and "it just happened" ask for different things, and neither is less urgent by
                # definition.
                tag = ""
                if self.ha_stato and m.verdict in VERDETTI_PROBLEMA:
                    if m.stato == S_NUOVO:
                        tag = "  [NEW]"
                    elif m.stato == S_CAMBIATO:
                        tag = f"  [CHANGED from {m.verdetto_prima}]"
                    elif m.giri > 1:
                        tag = f"  [STILL — {m.giri} runs]"
                A(f"  {m.handle}  {m.etichetta}{tag}")
                A(f"        used as: {', '.join(m.roles) or '—'}")
                A(f"        {m.calls} calls, {sr} ok, avg {m.avg_ms:.0f}ms, "
                  f"${m.cost_total:.4f} total  |  verdict: {m.verdict}")
                A(f"        why: {m.why}")
            if len(righe) > max_rows:
                A(f"  … {len(righe) - max_rows} more rows omitted at this severity.")
            A("")

        if not self.models:
            A("No model rows in any realm for this period.")
        return "\n".join(R)


# ══ THE SENTINEL ══════════════════════════════════════════════════════════════
class Inspector:
    """Reads staging + catalog, writes verdicts. No network, no LLM.

    The dependencies are INJECTED (staging, catalog_store, clock) rather than built here: that
    is what makes this file provable offline with fake data, the same choice as
    `Garrison(catalogo=..., orologio=...)`.
    """

    def __init__(self, staging: Any = None, catalog_store: Any = None,
                 orologio=None, state_path: Optional[str] = None):
        self.staging = staging
        self.catalog_store = catalog_store
        self._ora = orologio or time.time
        # None = no memory between runs: the report stays valid, the delta does not exist and
        # `ha_stato` DECLARES it. This way a caller that does not configure the state does not get a
        # fake delta full of "NEW".
        self.state_path = state_path

    # ── the state between two runs ─────────────────────────────────────
    def _carica_stato(self) -> Optional[Dict[str, Any]]:
        if not self.state_path or not os.path.exists(self.state_path):
            return None
        try:
            import json
            with open(self.state_path, encoding="utf-8") as f:
                doc = json.load(f)
            return doc if isinstance(doc, dict) else None
        except Exception as e:
            # An unreadable state degrades to "first run": a delta is lost,
            # not the report.
            logger.warning(f"[INSPECTOR] stato illeggibile, riparto da zero: {e}")
            return None

    def _salva_stato(self, rep: InspectorReport) -> None:
        if not self.state_path:
            return
        import json
        voci = {m.chiave: {"verdict": m.verdict, "severity": m.severity,
                           "first_seen": m.visto_da, "last_seen": rep.ts,
                           "runs": m.giri, "silent_runs": 0}
                for m in rep.models}
        # THE MUTES ARE CARRIED FORWARD. A problem that vanished from the data is unresolved,
        # and a state that forgot it would let a broken model
        # come back with a clean record.
        for s in rep.muti:
            chiave = f"{s.kingdom}|{s.provider}|{s.model}"
            if chiave in voci or s.giri_muto > MUTI_MAX_GIRI:
                continue
            voci[chiave] = {"verdict": s.verdetto_prima, "severity": s.severita_prima,
                            "first_seen": s.visto_da, "last_seen": rep.ts,
                            "runs": 1, "silent_runs": s.giri_muto}
        _scrivi_atomico(self.state_path,
                        json.dumps({"ts": rep.ts, "models": voci},
                                   ensure_ascii=False, indent=1))

    def _delta(self, rep: InspectorReport, prima: Optional[Dict[str, Any]]) -> None:
        """Compares with the previous run. Key = (kingdom, provider, model),
        NEVER the handle: see `ModelVerdict.chiave`."""
        if prima is None:
            # First run: every row is `NEW` by definition, and declaring it would be shouting.
            # `ha_stato=False` silences the delta.
            for m in rep.models:
                m.visto_da = rep.ts
            return
        rep.ha_stato = True
        vecchi = prima.get("models") or {}
        visti = set()
        for m in rep.models:
            visti.add(m.chiave)
            p = vecchi.get(m.chiave)
            if not isinstance(p, dict):
                m.stato, m.visto_da, m.giri = S_NUOVO, rep.ts, 1
                continue
            m.verdetto_prima = str(p.get("verdict") or "")
            muto_prima = _intero(p.get("silent_runs")) > 0
            if m.verdetto_prima != m.verdict or muto_prima:
                # A verdict that changes starts over from scratch: "for three runs it is
                # REPLACE" and "for three runs it was WATCH and now it is REPLACE" are
                # two different sentences, and the second one is the news. A model that
                # COMES BACK after being silent counts as a change even with an identical
                # verdict: its reappearance is the fact.
                m.stato, m.visto_da, m.giri = S_CAMBIATO, rep.ts, 1
            else:
                m.stato = S_ANCORA
                m.visto_da = p.get("first_seen") if _finito(p.get("first_seen")) else rep.ts
                m.giri = _intero(p.get("runs"), 1) + 1

        # THE SILENCES. Keys that were there and now do not appear: they are declared
        # only if they were a problem — a healthy model that stops being
        # used is a choice, not news.
        for chiave, p in vecchi.items():
            if chiave in visti or not isinstance(p, dict):
                continue
            if str(p.get("verdict") or "") not in VERDETTI_PROBLEMA:
                continue
            giri_muto = _intero(p.get("silent_runs")) + 1
            if giri_muto > MUTI_MAX_GIRI:
                continue                     # forgotten, and the cap is declared
            pezzi = str(chiave).split("|")
            if len(pezzi) != 3:
                continue
            rep.muti.append(ProblemaMuto(
                kingdom=pezzi[0], provider=pezzi[1], model=pezzi[2],
                verdetto_prima=str(p.get("verdict") or ""),
                severita_prima=str(p.get("severity") or ""),
                giri_muto=giri_muto,
                visto_da=p.get("first_seen") if _finito(p.get("first_seen")) else None))
        rep.muti.sort(key=lambda s: (s.kingdom, s.provider, s.model))

    # ── lettura difensiva ────────────────────────────────────────────────
    def _leggi_staging(self) -> List[Dict[str, Any]]:
        if self.staging is None:
            return []
        try:
            return list(self.staging.read_all() or [])
        except Exception as e:
            logger.warning(f"[INSPECTOR] staging illeggibile: {e}")
            return []

    def _leggi_catalogo(self) -> Tuple[Optional[Dict[str, Any]], Dict[str, Any]]:
        if self.catalog_store is None:
            return None, {}
        cur, dif = None, {}
        try:
            cur = self.catalog_store.current()
        except Exception as e:
            logger.warning(f"[INSPECTOR] catalogo illeggibile: {e}")
        try:
            dif = self.catalog_store.diff() or {}
        except Exception as e:
            logger.debug(f"[INSPECTOR] diff non disponibile: {e}")
        return cur, dif

    # ── the credit: put it back together without inventing an account ────
    @staticmethod
    def _fondi_credito(rep: "InspectorReport", prov: str,
                       c: Dict[str, Any], regno: str, now: float) -> None:
        """Puts together what the kingdoms say about ONE provider.

        ⚠ THERE USED TO BE A `setdefault` HERE, and with a single kingdom it
        was not visible: the FIRST kingdom read won and the second vanished silently, with the
        order decided by how the staging returns the documents. Since
        EVERY KINGDOM reads its own key (King, 09/08) the kingdoms that talk about
        `openrouter` are two, and "the first one wins" would have become "the
        report tells the story of a random key on behalf of all of them".

        THE ACCOUNT IS ONE, THE KEYS ARE NOT — and there is no way to know from
        `/api/v1/key` whether two different keys sit on the same account:
        the endpoint returns no account identifier. So the
        grouping is on the key's FINGERPRINT, which is the only deterministic
        thing available:
          · EQUAL fingerprints     -> it is the same key, hence certainly the
            same account: a single item, with the list of kingdoms that use it;
          · DIFFERENT fingerprints -> separate items. `same_account` stays `None`, which
            means "we do not know", not "no".
        Deducing the account identity from the prefix of the `label` would be a
        deduced value in place of a read one.

        THE ONLY NUMBER THAT IS SUMMED is `key_usage_usd`: "how much we spent
        going through here", which is true whether the keys are one or ten, on the
        same account or on different accounts. `spent_via_our_keys_usd` carries along
        `usage_unknown_keys`, because a partial sum passed off as a total
        is worse than a sum declared partial. The CAPS are never summed:
        two $10 caps do not make $20 of capacity, they make two keys that
        stop at $10 each."""
        v = rep.credit.get(prov)
        if v is None:
            v = {"provider": prov, "keys": {}, "kingdoms": (),
                 "spent_via_our_keys_usd": 0.0, "usage_unknown_keys": 0,
                 "same_account": None}
            rep.credit[prov] = v
        # The ACCOUNT fields (true balance) stay where they are if someone
        # supplies them: today nobody does (it needs a management key).
        for campo in ("balance_usd", "spent_since_usd", "as_of"):
            if campo in c and campo not in v and c.get(campo) is not None:
                v[campo] = c[campo]
        if regno and regno not in v["kingdoms"]:
            v["kingdoms"] = v["kingdoms"] + (regno,)
        imp = str(c.get("key_fingerprint") or "")
        if not imp and not any(x.startswith("key_") for x in c):
            # L3 (audit) — a `credit` with no fingerprint AND no key fields is not
            # a key: it is a document of unknown shape (hand-written
            # staging). Recording it as an item would produce a "no spending cap" row
            # about data that does not exist — the absent-that-becomes-a-fact,
            # right inside the patch that fights it.
            return
        if not imp:
            # Without a fingerprint we cannot tell whether it is a new key or the
            # same one already seen: it is kept under the kingdom, which at least is
            # a stable key, and it is not merged with anything.
            imp = f"?{regno}"
        nuovi = {x: y for x, y in c.items() if x.startswith("key_")
                 or x in ("is_free_tier", "as_of", "source")}
        # M5 — WE NORMALIZE ON ENTRY, not at comparison. The clamp placed
        # only on the comparison was not enough: the FIRST reading of a key does not
        # go through any comparison, so a date in the future took root and
        # from there on won against all the others — the defect survived its own
        # fix. A date that comes in is already checked against the
        # present; everything downstream compares sane values.
        if "as_of" in nuovi:
            nuovi["as_of"] = _data_sana(nuovi.get("as_of"), now)
        k = v["keys"].get(imp)
        if k is None:
            nuovi["kingdoms"] = ()
            v["keys"][imp] = k = nuovi
        else:
            # M3 (audit) — THE SAME DISEASE ONE FLOOR DOWN. Fixed "the first
            # KINGDOM wins" for the provider's item, "the first one
            # READ wins" remained for the key's fields. With the 30' cache per kingdom the
            # two readings of the same key really do diverge, and the per-key row
            # could tell the past while the sum was
            # right — that is, a report that contradicts itself.
            # The MOST RECENT reading wins, and the criterion is `as_of`, not
            # the order in which the staging returns the documents.
            # M5 (audit) — the `as_of` is compared also against THE CLOCK, not
            # only among kingdoms. `store()` already has the clamp on `scan_ts`
            # (`letta = min(letta, now)`) and it was missing here: a kingdom with its clock
            # ahead would have won the per-key row FOR EVER, and no
            # comparison among peers would have found out because it really wins
            # every time. Same family as M2: a date that nobody
            # checked against the present.
            vecchio_as = k.get("as_of")      # already normalized on entry
            nuovo_as = nuovi.get("as_of")
            if nuovo_as is not None and (vecchio_as is None
                                         or float(nuovo_as) > float(vecchio_as)):
                regni = k.get("kingdoms", ())
                k.clear(); k.update(nuovi); k["kingdoms"] = regni
        if regno and regno not in k["kingdoms"]:
            k["kingdoms"] = k["kingdoms"] + (regno,)
        # `same_account` is True only with a SINGLE fingerprint. With two it is not
        # False: it is unknown, and it stays `None`.
        vere = [i for i in v["keys"] if not i.startswith("?")]
        v["same_account"] = True if len(vere) == 1 and len(v["keys"]) == 1 else None
        tot, ignote = 0.0, 0
        for kk in v["keys"].values():
            u = kk.get("key_usage_usd")
            if _num_segnato(u):
                tot += float(u)
            else:
                ignote += 1
        v["spent_via_our_keys_usd"] = tot
        v["usage_unknown_keys"] = ignote

    # ── the work ─────────────────────────────────────────────────────────
    def inspect(self) -> InspectorReport:
        now = self._ora()
        rep = InspectorReport(ts=now)

        cat_doc, rep.catalog_diff = self._leggi_catalogo()
        cat_index: Dict[Tuple[str, str], Dict[str, Any]] = {}
        if cat_doc:
            rep.catalog_ts = cat_doc.get("ts")
            for m in (cat_doc.get("catalog") or []):
                prov, mid = m.get("provider", ""), m.get("model_id", "")
                if prov and mid:
                    cat_index[(prov, mid)] = m
            rep.catalog_size = len(cat_index)
            # THE COVERAGE IS DERIVED FROM THE CATALOG, not from a hand-written
            # list: the day the recruiter adds a provider, this
            # file knows it without anyone remembering.
            rep.catalog_providers = tuple(sorted({p for p, _ in cat_index}))
            # ⚠ BUT "present in the catalog" DOES NOT MEAN "read just now" (§5).
            # The store reports the providers that did not answer: their slice
            # stays in the document with its TRUE date, not with that of the
            # document. Without looking at it, rule (2) — "the provider no longer
            # lists it, it cannot be kept" — could fire on a
            # HEALTHY model just because it was added while that provider
            # was down: a mandatory replacement decided on an old snapshot.
            # `provider_ts` missing = old document or a store that does not
            # declare it: then we do not know, and not knowing changes nothing
            # (behavior as before, unchanged).
            pts = cat_doc.get("provider_ts")
            if isinstance(pts, dict):
                for p, t in pts.items():
                    if not _finito(t):
                        continue
                    eta = (now - float(t)) / 3600.0
                    rep.catalog_age_h[str(p)] = eta
                    if eta > CATALOG_STALE_H:
                        rep.catalog_stale_providers += (str(p),)

        grezzi: List[ModelVerdict] = []
        for doc in self._leggi_staging():
            nota, righe = self._un_regno(doc, now, cat_index, rep)
            rep.realms.append(nota)
            grezzi.extend(righe)

        # Handles: STABLE ordering, so that two runs on the same data
        # give the same handles and a report can be compared with the
        # previous one.
        grezzi.sort(key=lambda m: (m.kingdom, m.provider, m.model))
        for i, m in enumerate(grezzi, start=1):
            m.handle = f"M{i:02d}"

        rep.models = grezzi
        self._verdetti_di_provider(rep)
        for m in rep.models:
            self._verdetto(m, rep)
        # The delta AFTER the verdicts (it compares verdicts, not numbers) and BEFORE
        # the final ordering, which is only a matter of reading.
        self._delta(rep, self._carica_stato())
        # MUST on top: whoever reads must meet the facts before the advice.
        rep.models.sort(key=lambda m: (_ORDINE_SEVERITA.get(m.severity, 9),
                                       -(m.failed or 0), m.kingdom, m.model))
        rep.realms.sort(key=lambda r: r.kingdom)
        self._salva_stato(rep)
        return rep

    # ── a kingdom ────────────────────────────────────────────────────────
    def _un_regno(self, doc: Dict[str, Any], now: float,
                  cat_index: Dict[Tuple[str, str], Dict[str, Any]],
                  rep: InspectorReport) -> Tuple[RealmNote, List[ModelVerdict]]:
        regno = str((doc or {}).get("kingdom") or "unknown")
        nota = RealmNote(kingdom=regno)
        payload = (doc or {}).get("payload")
        if not isinstance(payload, dict):
            nota.problem = "payload is not an object"
            return nota, []

        ts = doc.get("ts")
        if _finito(ts):
            nota.ts = float(ts)
            nota.age_h = max(0.0, (now - float(ts)) / 3600.0)
            nota.stale = nota.age_h > STALE_HOURS

        breaker = payload.get("breaker") if isinstance(payload.get("breaker"), dict) else {}
        catene  = payload.get("chains")  if isinstance(payload.get("chains"), list) else None
        credito = payload.get("credit")  if isinstance(payload.get("credit"), dict) else {}
        nota.has_breaker = bool(payload.get("breaker") is not None)
        nota.has_chains  = catene is not None
        nota.has_credit  = bool(credito)
        # Just `list`: an unexpected type counts as "not declared", never a
        # half-read set on which someone would then decide.
        _ragg = payload.get("reachable_providers")
        nota.reachable_providers = (sorted({str(p) for p in _ragg if str(p).strip()})
                                    if isinstance(_ragg, list) else None)
        # `int(... or 0)` inside a try: the field comes from another process
        # through a JSON file, and an unexpected type must not cost the
        # report of a whole kingdom for one extra row.
        try:
            nota.nodes_lost_no_model = max(0, int(payload.get("nodes_lost_no_model") or 0))
        except (TypeError, ValueError):
            nota.nodes_lost_no_model = 0
        for prov, c in credito.items():
            if isinstance(c, dict):
                self._fondi_credito(rep, str(prov), c, nota.kingdom, now)

        # Chains in force: {(provider, model): in_uso_da}. It is what
        # tells "this model is failing" apart from "this model WAS failing,
        # and the King has already changed it by hand" — without it, the reunion orders the
        # replacement of something that is no longer in service.
        in_catena: Dict[Tuple[str, str], Optional[float]] = {}
        slot_di: Dict[Tuple[str, str], Tuple[str, ...]] = {}
        tier_di: Dict[Tuple[str, str], str] = {}
        for c in (catene or []):
            if not isinstance(c, dict):
                continue
            k = (str(c.get("provider", "")), str(c.get("model", "")))
            if all(k):
                # `chain_loaded_at` is the honest name: it says when THE PROCESS
                # built the chain, so "at least since", not "since" — a
                # restart zeroes it. `in_uso_da` is still read because a producer
                # that persisted the true date would use that name, and it is the only one
                # that means "since". If only the first arrives, `finestra_mista`
                # fires at every restart inside the window: it is consistent with
                # "at least since", and the reason says so.
                _da = c.get("in_uso_da")
                if not _finito(_da):
                    _da = c.get("chain_loaded_at")
                in_catena[k] = _da if _finito(_da) else None
                # The same model can hold MORE env rows (primary of one
                # role and backup of another): we keep them all, or a change would
                # fix one and leave the other pointing at the broken
                # model — half the work, which is worse than none.
                s = str(c.get("slot") or "").strip()
                if s and s not in slot_di.get(k, ()):
                    slot_di[k] = slot_di.get(k, ()) + (s,)
                t = str(c.get("tier") or "").strip()
                if t:
                    tier_di[k] = t

        # ── WHERE THE CAUSES COME FROM, and why there are two roads ──────────
        # The good road is `failure_causes`: a count of the error texts
        # over the WHOLE period, aggregated by the Alchemist.
        # The fallback is `recent_failures`, which today is what arrives — and it is
        # `ORDER BY ts DESC LIMIT 20` PER KINGDOM. Twenty rows in all: a single
        # model that fails 200 times takes them all, and every other
        # model would come out with cause `unknown`. It is not a sampling
        # detail: it is the whole causal design hanging on a LIMIT. As long as
        # only the fallback arrives, the report DECLARES it instead of pretending
        # that twenty rows describe a kingdom.
        periodo_inizio = payload.get("period_start") if _finito(payload.get("period_start")) else 0.0
        cause: Dict[Tuple[str, str], Dict[str, int]] = {}
        visti_per_modello: Dict[Tuple[str, str], int] = {}
        aggregate = payload.get("failure_causes")
        nota.cause_aggregate = isinstance(aggregate, list)

        # ⚠ THE FILTER IS `not mid`, NOT `not all(k)`, and it is a repair.
        # The verdicts are built from `rows` discarding only the rows WITHOUT
        # A MODEL (`if not mid`), so a row with an empty provider PRODUCES a
        # ModelVerdict. Discarding the empty provider here too meant
        # receiving the cause of that model, holding it, and throwing it away: the
        # report came out `unknown` with sample 0% on data that was in the
        # envelope. It is the difference between "we did not look" and "we
        # looked and then threw it away" — the first is honest, the second is not.
        # Found in the audit by measuring the two parts together; the producer's
        # comment that said "they filter the same" was false.
        if nota.cause_aggregate:
            for voce in aggregate:
                if not isinstance(voce, dict):
                    continue
                k = (str(voce.get("provider", "")), str(voce.get("model", "")))
                if not k[1]:
                    continue
                for s in (voce.get("samples") or []):
                    if not isinstance(s, dict):
                        continue
                    n = max(0, _intero(s.get("n"), 1))
                    if not n:
                        continue
                    c = classifica(s.get("error"))
                    cause.setdefault(k, {})
                    cause[k][c] = cause[k].get(c, 0) + n
                    visti_per_modello[k] = visti_per_modello.get(k, 0) + n
        else:
            for f in (payload.get("recent_failures") or []):
                if not isinstance(f, dict):
                    continue
                k = (str(f.get("provider", "")), str(f.get("model", "")))
                if not k[1]:
                    continue
                cause.setdefault(k, {})
                c = classifica(f.get("error"))
                cause[k][c] = cause[k].get(c, 0) + 1
                visti_per_modello[k] = visti_per_modello.get(k, 0) + 1

        # Rows aggregated by (role, tier, provider, model) -> one row per
        # MODEL, keeping the list of roles: the change is made on an ENV
        # KEY, which is per role, so the list is needed downstream.
        per_modello: Dict[Tuple[str, str], ModelVerdict] = {}
        righe = payload.get("rows") or []
        nota.rows = len(righe) if isinstance(righe, list) else 0
        for r in (righe if isinstance(righe, list) else []):
            if not isinstance(r, dict):
                continue
            prov, mid = str(r.get("provider") or ""), str(r.get("model") or "")
            if not mid:
                continue
            k = (prov, mid)
            v = per_modello.get(k)
            if v is None:
                v = ModelVerdict(handle="", kingdom=regno, provider=prov, model=mid)
                per_modello[k] = v
            ruolo = f"{r.get('role') or '?'}/{r.get('tier') or '?'}"
            if ruolo not in v.roles:
                v.roles = v.roles + (ruolo,)
            ok_riga = _intero(r.get("ok"))
            call_riga = _intero(r.get("calls"))
            # LATENCY: average weighted on the SUCCESSES, not on the calls. It is not
            # nitpicking — the Alchemist computes `avg_duration_ms` on the successes
            # only (fix 2026-07-19, precisely so as not to make a model full of
            # 0ms no-capacity look fast). Weighting it on the total
            # calls would reintroduce here the same distortion that was removed
            # there, one level higher and without anyone noticing.
            if _finito(r.get("avg_duration_ms")) and ok_riga:
                v.avg_ms = ((v.avg_ms * v.ok) + float(r["avg_duration_ms"]) * ok_riga) / (v.ok + ok_riga)
            v.calls += call_riga
            v.ok    += ok_riga
            if _finito(r.get("cost_total_usd")):
                v.cost_total += float(r["cost_total_usd"])
            if _finito(r.get("cost_avg_usd")):
                v.cost_avg = max(v.cost_avg, float(r["cost_avg_usd"]))

        for (prov, mid), v in per_modello.items():
            v.stale_source = nota.stale
            # `failed` is DERIVED from calls-ok instead of summing a third field
            # that the producer already computes that way. Three numbers of which one is
            # redundant are three numbers that can contradict each other, and a
            # report that declares 40 calls, 2 succeeded and 5 failed is not
            # wrong in one spot: it is unusable.
            v.failed = max(0, v.calls - v.ok)
            v.success_rate = (v.ok / v.calls) if v.calls else None
            v.causes = dict(cause.get((prov, mid), {}))
            # Dominant cause: the most frequent one. No sampled failure
            # -> `unknown`, which is honest: we know HOW MUCH it failed, not why.
            v.cause = (max(v.causes.items(), key=lambda kv: kv[1])[0]
                       if v.causes else CAUSA_IGNOTA)
            guardati = visti_per_modello.get((prov, mid), 0)
            v.campione = (min(1.0, guardati / v.failed) if v.failed else 0.0)
            v.quota = (v.causes.get(v.cause, 0) / guardati) if guardati else 0.0

            b = breaker.get(mid) if isinstance(breaker.get(mid), dict) else None
            if b:
                v.breaker_open = bool(b.get("open"))
                v.breaker_fails = _intero(b.get("fails"))

            # Catalog: only where it covers. Outside the providers that the recruiter
            # queries, `in_catalog` stays None and nobody can say "gone".
            if cat_index and prov in rep.catalog_providers:
                m = cat_index.get((prov, mid))
                # §5 — on an OLD slice the absence is not proof. A
                # model added while the provider was down is not in the
                # reported slice: saying "gone" would be condemning it with a
                # photo from before it was born. Present stays present (an
                # old photo that lists it is a confirmation anyway); absent
                # returns `None`, that is "I don't know", and rule (2) does not fire.
                if m is None and prov in rep.catalog_stale_providers:
                    v.in_catalog = None
                else:
                    v.in_catalog = m is not None
                if m is None:
                    # (audit, minor) — there used to be `False` here when `in_catalog is
                    # False`. Inert today, but inconsistent: a catalog that does NOT
                    # contain a model has nothing to say about its retirement,
                    # and "not deprecated" is an assertion. `None` = nobody
                    # says so, which is the rule for all the rest.
                    v.deprecated = None
                else:
                    d = m.get("deprecated")
                    v.deprecated = None if d is None else bool(d)
                if m is not None:
                    pi, po = _prezzo(m.get("price_in")), _prezzo(m.get("price_out"))
                    v.gratis = (pi == 0.0 and po == 0.0) or ":free" in mid
            # The chain beats the catalog: `tier` is how the KINGDOM treats that
            # model, and the price in the list is only a hint.
            tier_dichiarato = tier_di.get((prov, mid), "")
            if tier_dichiarato:
                v.gratis = tier_dichiarato.lower() in ("free", "gratis")

            if catene is not None:
                v.in_chain = (prov, mid) in in_catena
                v.in_uso_da = in_catena.get((prov, mid))
                v.slots = slot_di.get((prov, mid), ())
                # The aggregate is undated: if the model entered the chain AFTER
                # the start of the period, these numbers mix the before and the
                # after. We DECLARE it instead of pretending.
                if v.in_uso_da is not None and v.in_uso_da > periodo_inizio:
                    v.finestra_mista = True

        return nota, list(per_modello.values())

    # ── the provider, before its models ──────────────────────────────────
    def _verdetti_di_provider(self, rep: InspectorReport) -> None:
        """If a key is dead, the news is ONE. Without this step the
        circle would see six MUST rows and order six replacements for
        a problem that is solved by a renewal."""
        gruppi: Dict[Tuple[str, str, str], List[ModelVerdict]] = {}
        for m in rep.models:
            # Same threshold as the strong branches: a provider alarm declares
            # ALL its models innocent, and it is the broadest claim
            # that this file knows how to make.
            if m.cause in CAUSE_DI_PROVIDER and m.failed and m.quota >= QUOTA_CAUSA_FORTE:
                gruppi.setdefault((m.kingdom, m.provider, m.cause), []).append(m)
        for (regno, prov, causa), membri in gruppi.items():
            # A single one can be an isolated case; two or more on the same
            # provider and with the same cause is the provider.
            if len(membri) < 2:
                continue
            rep.providers.append(ProviderFinding(
                kingdom=regno, provider=prov, cause=causa,
                models=tuple(m.handle for m in membri),
                severity=S_MUST,
                why=("the API key is rejected — this is configuration, not a model fault"
                     if causa == CAUSA_AUTH else
                     "the account is out of credit — these models are not broken"),
            ))
            for m in membri:
                m.verdict = V_BLOCKED
                m.severity = S_FYI
                m.why = (f"not judged on its own merits: {prov} is blocked "
                         f"({causa}). See the provider-level finding above.")
                # THE CODE IS WRITTEN HERE TOO, and this branch is the more
                # important of the two. `_verdetto` skips `_decidi` when the
                # verdict is already BLOCKED, so without this row the models
                # that leave for credit would NOT have the code exactly
                # when the failure is biggest: a single one at zero balance goes
                # through branch (3) and gets it, five of the same account
                # end up here and would not get it.
                # ⚠ `auth` is NOT a removal: the key gets fixed, the
                # model stays. The code distinguishes, the verdict does not — they are
                # both `PROVIDER_BLOCKED`.
                m.removal = RIM_CREDITO if causa == CAUSA_CREDITO else RIM_NESSUNA

    # ── the verdict of a model ──────────────────────────────────────────
    def _verdetto(self, m: ModelVerdict, rep: InspectorReport) -> None:
        """Verdict + WARNINGS. They are two separate steps because of a real defect,
        found by running the test and not by rereading the code: the warnings
        sat at the bottom of `_decidi`, and EVERY branch that exited early — that is, the
        six most important ones — skipped them. A model that entered the chain
        after the period started came out without the notice exactly when the verdict was
        MUST. A warning that exists only on the quiet cases is not a
        warning."""
        if m.verdict != V_BLOCKED:                     # BLOCKED is decided by the provider
            self._decidi(m)
        note: List[str] = []
        if m.finestra_mista:
            note.append("this model entered the chain partway through the measured "
                        "period: the aggregate mixes before and after")
        if m.stale_source:
            note.append(f"{m.kingdom} has not sent fresh data in over "
                        f"{STALE_HOURS:.0f}h — this may describe the past")
        if m.in_catalog is False and m.ok > 0 and m.cause != CAUSA_SPARITO and not m.gratis:
            note.append(f"absent from the {m.provider} catalog, yet it answered {m.ok} "
                        f"time(s) in this period: most likely an alias or a gap in the "
                        f"listing, not a retired model")
        if m.deprecated and m.verdict not in (V_RETIRED, V_THIN):
            note.append("the catalog marks this model deprecated: it has an end date")
        if m.failed and m.campione < 0.25 and m.verdict in VERDETTI_PROBLEMA:
            note.append(f"the cause rests on {m.campione:.0%} of this model's "
                        f"failures — too thin to be sure why it fails")
        elif m.failed and m.quota and m.quota < QUOTA_CAUSA_FORTE:
            note.append(f"no single cause dominates ({m.quota:.0%} at most): "
                        f"the failures are mixed")
        if m.gratis and m.verdict in VERDETTI_PROBLEMA and m.cause != CAUSA_LIMITE:
            note.append("this is a FREE-tier model: withdrawn with no notice and "
                        "capped at 20 req/min (50/day under $10 lifetime spend), "
                        "so judge it against that")
        if m.in_chain is None and m.verdict in (V_REPLACE, V_PAY, V_FIX):
            note.append("this realm does not declare its chains, so we cannot tell "
                        "whether it is still in service")
        if note:
            m.why += "  ⚠ " + "; ".join(note) + "."

    def _decidi(self, m: ModelVerdict) -> None:
        """THE ORDER OF THE RULES IS THE DESIGN. First we get out of the way what
        there is nothing to be done about (already withdrawn, not its fault,
        sample too small), then the facts, then the judgments. Swapping any
        pair produces a true verdict and a wrong consequence."""

        # (1) ALREADY OUT OF THE CHAIN. Before anything else: ordering the
        #     replacement of a model that the King has already changed by hand is
        #     the exact way in which the Inspector would confuse the circle it
        #     should serve.
        if m.in_chain is False:
            m.verdict, m.severity, m.removal = V_RETIRED, S_FYI, RIM_NESSUNA
            m.why = ("no longer in any model chain — these numbers are history. "
                     "Nothing to decide.")
            return

        # (2) GONE FROM THE CATALOG. Only where the catalog covers the provider:
        #     `in_catalog is None` means we do not know, and
        #     not knowing is not a conviction.
        #     E1 (03/10) — AND NOT EVEN A MODEL THAT ANSWERS. The recruit scan of
        #     01/10 lists `deepseek-flash` and not `deepseek-v4-flash`, which however
        #     sits in three K1 slots and in that night's batch HAS ANSWERED: for
        #     the provider it is an alias, not a withdrawal. Absent from the list AND with
        #     answers in the window = a gap in the list; it stays "gone"
        #     only if it never answered, or if its failures say `gone`
        #     (the 404 "model not found"). The rest is judged by the rules below.
        #     ⚠ NOT for the free ones: a free model removed from the list IS withdrawn (free
        #     ones vanish without notice, and it is the list that says so) — "gone"
        #     beats "still answered", as it beats "quota exhausted" (test_inspector).
        if m.in_catalog is False and (m.ok == 0 or m.cause == CAUSA_SPARITO or m.gratis):
            m.verdict, m.severity, m.removal = V_REPLACE, S_MUST, RIM_SPARITO
            m.why = (f"{m.provider} no longer lists this model in the current "
                     f"catalog. It cannot be kept.")
            return

        # (2bis) NOT FROM HERE. The model exists and works: not for us. It sits
        #        next to "gone" and not next to "key" for one reason
        #        only — `auth` declares the model INNOCENT and leaves it in the
        #        chain, and this one from here will NEVER work. The only move is
        #        to change it; waiting is not a strategy, it is a wait.
        if m.cause == CAUSA_ALTROVE and m.failed and m.quota >= QUOTA_CAUSA_FORTE:
            m.verdict, m.severity, m.removal = V_REPLACE, S_MUST, RIM_NON_QUI
            m.why = ("the provider serves this model, but not to our region "
                     "(geo/precondition). No amount of waiting fixes it: this "
                     "slot needs a model available where we run.")
            return

        # (3) THE CREDIT. It works: the balance is missing. The consequence is to pay
        #     OR to change — two roads, and the choice is the King's, not ours.
        forte = m.quota >= QUOTA_CAUSA_FORTE
        if m.cause == CAUSA_CREDITO and m.failed and forte:
            m.verdict, m.severity, m.removal = V_PAY, S_MUST, RIM_CREDITO
            m.why = ("failing for lack of credit, not for quality. Two roads, and "
                     "BOTH are legitimate: top up the provider, or move this slot to "
                     "another one. Under full automation the second is the default — "
                     "nobody can pay a bill from inside a circle. What must not "
                     "happen is judging the model itself for this.")
            return

        # (4) THE KEY. Same shape: it is not the model.
        if m.cause == CAUSA_AUTH and m.failed and forte:
            m.verdict, m.severity, m.removal = V_FIX, S_MUST, RIM_NESSUNA
            m.why = ("the provider rejects our key. Configuration, not model "
                     "quality — replacing the model would not fix it.")
            return

        # (5) OUR GOVERNOR. `no-capacity` means that no call
        #     ever left: counting it against the model would be condemning it
        #     for a defect of our own house.
        if m.cause == CAUSA_LOCALE and m.failed and forte:
            m.verdict, m.severity, m.removal = V_WATCH, S_FYI, RIM_NESSUNA
            m.why = ("blocked by OUR OWN rate governor before any request left "
                     "— no evidence about this model. Look at key budgets.")
            return

        # (5bis) THE FREE TIER THAT EXHAUSTS ITS QUOTA. A free model that
        #        gets 429 is working as it is designed: the daily
        #        quota is over. Treating it as a failure would fill the
        #        list of obligations with healthy models, and the King would stop
        #        reading it. ⚠ It holds ONLY for the limit: a free one that answers
        #        empty, or that vanishes, remains a problem like the others.
        if m.gratis and m.cause == CAUSA_LIMITE and m.failed and forte:
            m.verdict, m.severity, m.removal = V_WATCH, S_SHOULD, RIM_NESSUNA
            m.why = ("free tier: the daily quota ran out. Working as designed, "
                     "not a defect — but a slot that depends on it is unreliable "
                     "by construction. For scale: OpenRouter free tiers run at "
                     "20 requests/min and 50/day under $10 lifetime spend, 1000/day "
                     "above it. A role that needs more than that cannot sit here.")
            return

        # (5ter) THE FREE ONE THAT VANISHES WITHOUT SAYING SO. Documented: OpenRouter
        #        withdraws free models WITHOUT NOTICE, and the withdrawal
        #        shows up at runtime as 502 or 404. The 404 is already caught by
        #        `gone`; the 502 is not — it would fall into `provider_down`, that is, into
        #        "temporary outage", and a withdrawn free model would stay in the
        #        chain failing forever labeled as a hiccup.
        #        A 5xx that lasts, on a tier that withdraws by habit, is not
        #        a hiccup. ⚠ It holds only with a true failure rate: a free one
        #        with a few 502s and the rest healthy really is an outage.
        if (m.gratis and m.cause == CAUSA_CAPACITA and m.failed
                and (m.success_rate is not None and m.success_rate < FAIL_RATE_MUST)):
            m.verdict, m.severity, m.removal = V_REPLACE, S_MUST, RIM_SPARITO
            m.why = ("a free-tier slot failing steadily with upstream 5xx. Free "
                     "models are withdrawn with no notice and it shows exactly "
                     "like this — read it as a withdrawal, not an outage.")
            return

        # (6) SAMPLE TOO SMALL. One failure on one call is not a
        #     verdict, and treating it as one teaches people to ignore the report.
        if m.calls < MIN_CALLS:
            m.verdict, m.severity, m.removal = V_THIN, S_FYI, RIM_NESSUNA
            m.why = (f"only {m.calls} call(s) this period — below the "
                     f"{MIN_CALLS}-call floor. No verdict.")
            return

        # (7) THE BREAKER. The most important row of the file: a model that the
        #     breaker has opened STOPS being tried, so its
        #     failures UNDERESTIMATE. Few failures + open breaker is worth
        #     more than many failures without a breaker.
        if m.breaker_open:
            m.verdict, m.severity, m.removal = V_REPLACE, S_MUST, RIM_QUALITA
            m.why = (f"the circuit breaker is OPEN ({m.breaker_fails} consecutive "
                     f"failures): the chain has stopped trying it, so its "
                     f"{m.failed} recorded failures understate the problem. "
                     f"Dominant cause: {m.cause}.")
            return

        sr = m.success_rate if m.success_rate is not None else 1.0

        # (8) FALLISCE TANTO, PER COLPA SUA.
        if sr < FAIL_RATE_MUST and m.cause not in CAUSE_NON_DEL_MODELLO:
            m.verdict, m.severity, m.removal = V_REPLACE, S_MUST, RIM_QUALITA
            m.why = (f"succeeds {sr:.0%} of the time over {m.calls} calls; "
                     f"dominant cause: {m.cause}.")
        # (9) DEGRADA.
        elif sr < FAIL_RATE_WARN:
            m.verdict, m.severity, m.removal = V_WATCH, S_SHOULD, RIM_NESSUNA
            m.why = (f"succeeds {sr:.0%} of the time over {m.calls} calls "
                     f"(cause: {m.cause}). Working, but not well.")
        # (10) LENTO.
        elif m.avg_ms > SLOW_MS:
            m.verdict, m.severity, m.removal = V_WATCH, S_SHOULD, RIM_NESSUNA
            m.why = (f"average successful call takes {m.avg_ms:.0f}ms, above the "
                     f"{SLOW_MS:.0f}ms line. Reliable but slow.")
        # (11) WITHDRAWAL ANNOUNCED — not urgent, but it has a deadline. It is the
        #      only condition that, by itself, is enough to move a row into
        #      SHOULD; when it accompanies another verdict it travels as a
        #      warning, so it is neither lost nor overrides.
        elif m.deprecated:
            m.verdict, m.severity, m.removal = V_WATCH, S_SHOULD, RIM_RITIRATO
            m.why = "the catalog marks this model deprecated: it has an end date."
        else:
            m.verdict, m.severity, m.removal = V_OK, S_FYI, RIM_NESSUNA
            m.why = (f"{sr:.0%} success over {m.calls} calls, avg {m.avg_ms:.0f}ms."
                     if m.calls else "no calls this period.")


# ══ THE CANDIDATES VIEW — the other half, for the Elder ═══════════════════════
def candidates(catalog_doc: Optional[Dict[str, Any]], *,
               min_context: int = 0, max_price_out: Optional[float] = None,
               providers: Optional[Tuple[str, ...]] = None,
               denied: Optional[FrozenSet[Tuple[str, str]]] = None,
               per_provider_floor: int = 0,
               limit: int = 60) -> Tuple[List[Dict[str, Any]], str]:
    """Catalog -> (candidates list with handle C.., English text for the slot).

    Why filtering is mandatory, not a luxury: OpenRouter alone is
    hundreds of models, and passed raw they either blow the budget or get
    SILENTLY TRUNCATED IN THE MIDDLE by `_excerpt`. The Elder must not see the
    catalog: it must see the candidates.

    It discards invalid prices (the -1 sentinels of the OpenRouter routers) and the
    deprecated: proposing a replacement with an end date already written is
    a job to redo in a month.

    `denied` — the set of (provider, model) that the King has forbidden (item 118),
    from `modelli_negati(policy, kingdom)`. ADDED on 01/09 (external audit,
    finding 1): before, it filtered only by `providers` (permission on the PROVIDER),
    and a model forbidden by NAME — alive, in the catalog, provider allowed —
    remained a candidate. Sorted by price, a `POLICY_FREE` or `FAILING`
    (the two codes whose model stays in the catalog: `MODEL_GONE` and
    `DEPRECATED` clean themselves up) could end up at the top of
    the page — the model that the King forbade, proposed as the most
    convenient choice. `resolve_orders` would have refused it anyway, but when the
    reunion was over: three turns spent on a proposal dead on arrival.
    `None` or empty: no filter, behavior as always.
    """
    fuori: List[Dict[str, Any]] = []

    for m in ((catalog_doc or {}).get("catalog") or []):
        if not isinstance(m, dict):
            continue
        if m.get("deprecated"):
            continue
        prov, mid = m.get("provider"), m.get("model_id")
        if not prov or not mid:
            continue
        # ⚠ `is not None`, not truthiness: `providers=()` is a TRUE STATE — "the
        # kingdom reaches zero providers" (item 118 block 2, RealmNote.
        # reachable_providers can be `[]`) — and it must discard EVERYTHING, not
        # let everything through. `if providers` alone treats an empty tuple
        # as "no filter", the exact opposite of what it declares.
        if providers is not None and prov not in providers:
            continue
        # A MODEL FORBIDDEN BY NAME (item 118, audit of 01/09, finding 1).
        # Different from the filter above: that one is on the PROVIDER, this one on the
        # MODEL — an allowed provider can have a specific model
        # forbidden. `denied` empty or absent filters nothing: here we do not need
        # the `is not None` distinction of `providers`, because an empty set
        # of forbidden pairs already means, literally, "none".
        if denied and (prov, mid) in denied:
            continue
        # SENTINELS out: they are not models, they are routers, and the number lies.
        if _sentinella(m.get("price_in")) or _sentinella(m.get("price_out")):
            continue
        pin, pout = _prezzo(m.get("price_in")), _prezzo(m.get("price_out"))
        noto = pin is not None and pout is not None
        ctx = _intero(m.get("context_length"))
        if min_context and ctx < min_context:
            continue
        # A price cap cannot be applied to a price that is not there.
        # Excluding them would make three providers out of four vanish; including them
        # silently would blow the cap. They stay, MARKED, and the text says so.
        if max_price_out is not None and noto and pout > max_price_out:
            continue
        fuori.append({"provider": prov, "model_id": mid, "name": m.get("name") or mid,
                      "context_length": ctx, "price_in": pin, "price_out": pout,
                      "price_known": noto,
                      # `gratis` is a HYPOTHESIS from the price, not a fact: in the real
                      # catalog 17 models sit at 0/0 but only 14 carry
                      # the `:free` suffix — the others are media models without
                      # a per-token rate. Whoever decides looks at both signs.
                      "gratis": bool(noto and pin == 0.0 and pout == 0.0),
                      "free_tag": ":free" in str(mid)})

    # Stable and readable ordering: cheapest first, by name on a tie.
    # Unknown prices go at the BOTTOM, not at the top: ordering them as 0.0 would
    # make them look the cheapest, which is the opposite and more expensive mistake.
    fuori.sort(key=lambda c: (0 if c["price_known"] else 1,
                              c["price_out"] if c["price_known"] else 0.0,
                              c["price_in"] if c["price_known"] else 0.0,
                              c["provider"], c["model_id"]))

    # ⚠ QUOTA PER VENDOR — off by default, and the reason has to be written here
    # because it is not visible from the code (external audit of 24/08, finding 2).
    # Sorting by price and then cutting is honest AS LONG AS the coverage of
    # prices is symmetric among vendors. It is not: the docstring above
    # says that excluding the no-price ones "would make three providers out of
    # four vanish". So all it takes is one scan in which mistral/deepseek/cohere do not
    # publish the list, and the 60 seats are taken by openrouter — measured:
    # {'openrouter': 60}. The vendor-shaped cut comes back IDENTICAL, and
    # this time behind a header that declares itself honest.
    # `per_provider_floor` reserves a seat for the first N of EVERY vendor present,
    # then fills the rest by global price. It is not a preference: it is
    # the guarantee that the cut stays PRICE-shaped, which is the criterion
    # that the header declares.
    if per_provider_floor > 0 and fuori:
        per_prov: Dict[str, List[Dict[str, Any]]] = {}
        for c in fuori:                       # already in price order
            per_prov.setdefault(c["provider"], []).append(c)
        riservati: List[Dict[str, Any]] = []
        for elenco in per_prov.values():
            riservati.extend(elenco[:per_provider_floor])
        visti = {id(c) for c in riservati}
        # The rest by global price, skipping those who already got in by quota.
        resto = [c for c in fuori if id(c) not in visti]
        scelti = riservati + resto[:max(0, limit - len(riservati))]
        # Reordered by price: the quota decides WHO gets in, never in what order
        # it reads — a table ordered in vendor blocks would suggest
        # a preference that is not there.
        scelti.sort(key=lambda c: (0 if c["price_known"] else 1,
                                   c["price_out"] if c["price_known"] else 0.0,
                                   c["price_in"] if c["price_known"] else 0.0,
                                   c["provider"], c["model_id"]))
        fuori = scelti[:limit]
    else:
        fuori = fuori[:limit]
    # ⚠ COUNTED AFTER THE CUT, and the row exists because of a real defect (external
    # audit of 24/08, finding 3). Counting it before, the footer printed
    # "(100 of 60 shown)" — a hundred out of sixty — and on top of that with ZERO `?` rows
    # visible, because the no-price ones go to the bottom and the cut takes them away
    # first. The number was not only impossible: it described rows that the
    # figure did not have in front of it.
    # The defect was DORMANT as long as `candidates` was uncalled code:
    # wiring it to the Elder's render (item 122) woke it up. The 133 checks did not
    # catch it because nobody called it with catalog > limit AND
    # no-price ones at the tail: two conditions together, each harmless alone.
    senza_prezzo = sum(1 for c in fuori if not c["price_known"])
    for i, c in enumerate(fuori, start=1):
        c["handle"] = f"C{i:02d}"

    R = ["CANDIDATE MODELS — filtered from the catalog above",
         f"{len(fuori)} candidates"
         + (f" (min context {min_context})" if min_context else "")
         + (f" (max ${max_price_out}/M out)" if max_price_out is not None else ""),
         "",
         f"{'ref':<5} {'provider':<12} {'model':<44} {'ctx':>9} {'$in/M':>8} {'$out/M':>8}"]
    for c in fuori:
        pi = f"{c['price_in']:>8.3f}" if c["price_known"] else "       ?"
        po = f"{c['price_out']:>8.3f}" if c["price_known"] else "       ?"
        segno = " FREE" if (c["gratis"] or c["free_tag"]) else ""
        R.append(f"{c['handle']:<5} {c['provider']:<12} {c['model_id']:<44} "
                 f"{c['context_length']:>9} {pi} {po}{segno}")
    R.append("")
    if senza_prezzo:
        R.append(f"'?' = the provider does not publish a price in its model listing "
                 f"({senza_prezzo} of {len(fuori)} shown). They are NOT free — the price "
                 f"is simply unknown, and any price cap above could not be applied to them.")
    R.append("Refer to a candidate by its ref (C01, C02 …). Never by name: "
             "refs are resolved against this table, names are not.")
    return fuori, "\n".join(R)


# ══ THE RESOLVER — the last gate before claude-code ═══════════════════════════
# Where the change goes, per kingdom. ⚠ These names are the class that DA_FARE R4-3
# calls "a scattered default": they are hardwired in six files and `caravan.py` already
# diverges. Here they live in ONE place and nothing else derives them — the day they enter
# `palace_paths` this map gets deleted and read from there.
FILE_MODELLI = {
    "k1":       ".env.k1models",
    "k2":       ".env.k2models",
}


@dataclass
class Ordine:
    """A change row, already verified or already refused. A refusal is NOT
    discarded: it stays written with the reason, or the King would read a short list
    believing it complete."""
    ok:        bool
    model_ref: str
    cand_ref:  str = ""
    kingdom:   str = ""
    env_file:  str = ""
    slot:      str = ""
    da:        str = ""
    a:         str = ""
    provider:  str = ""
    lane:      str = ""          # MUST / SHOULD / ADVISORY
    reason:    str = ""
    # THE REMOVAL REASON that this row would record IF IT WERE APPLIED.
    # It is the distinction that holds the whole block up: on the `ModelVerdict`
    # the code says "here is why it would leave", here it says "here is why it
    # left" — and the blacklist (§B) is built from the APPLIED ORDERS, never
    # from the verdicts. Without this distinction a `DEPRECATED` — which is an
    # ANNOUNCED withdrawal, that is, a model that today works perfectly well —
    # would end up on the blacklist at the first report that names it, and we would have removed
    # a healthy model ourselves months before its end date.
    # ⚠ EMPTY ON THE REFUSED ROWS, and it is not an oversight: the refusals
    # below say why THE ROW could not be written, not why the
    # model left. They are a second closed set, today still in hand-written
    # English prose, and it is not this item.
    # 📏 They were four when this row was written; the provider
    # gate (item 118, block 3) added a fifth, and the number above
    # went stale silently within a day. Removed: a
    # hand count inside a comment has no `assert` to keep it honest
    # — if you need to know, count the branches, do not read a word.
    removal:   str = RIM_NESSUNA
    # THE CODE OF A REFUSAL FOR `denied` (item 118, half of gate 2 —
    # external audit of 01/09, finding 4). It is NOT `removal`: that field is
    # anchored by contract to "what this row would record IF
    # IT WERE APPLIED" (see above), and the blacklist (§B) is built from the
    # APPLIED ORDERS, never from the refusals. A refusal for `denied` is never
    # applied: slipping a code into `removal` would poison exactly
    # the distinction that that field exists to keep. Empty when the
    # refusal is not for a forbidden model — same rule as `removal`,
    # so the absence is seen instead of missing.
    denied_code: str = ""


def _riga_provider(slot: str) -> str:
    """The env row that declares the PROVIDER of the given slot.

    It is not `{slot}_PROVIDER`. Slots come in two forms and only one holds up
    that concatenation:
      · `QUEEN_MODEL_1`      -> `QUEEN_MODEL_1_PROVIDER`      (true row)
      · `KID_PREMIUM_MODEL`  -> `KID_PREMIUM_PROVIDER`, NOT `..._MODEL_PROVIDER`
    The whole K1 fallback line (`KINGDOM_FALLBACK_PRO_1_MODEL`) and EVERY K2 slot
    end in `_MODEL`. Just concatenating would write a row that nobody
    reads, and a model change with a provider change would start with the old
    provider — or be discarded at boot as an absent provider. It is exactly
    the class of failure that the work on the slots exists to close.

    ⚠ DECLARED LIMIT: it is a rule derived from the name, not a datum. It covers
    all the live rows of today (verified on .env.k1models and .env.k2models,
    including the old `DOCTOR_PAID_1_MODEL` scheme). It does not cover the legacy
    aliases of K2 (`KID_MODEL`), which take the provider from ANOTHER row
    (`KID_PREMIUM_PROVIDER`): today none of those aliases is set, but the
    real fix is that `declare_slot` declares the PAIR (model row, provider
    row), because whoever reads the env knows both and must not deduce them.
    """
    return (slot[:-len("_MODEL")] if slot.endswith("_MODEL") else slot) + "_PROVIDER"


def load_recruit_policy(path: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """`recruit_policy.json` — read, not guessed (item 118, block 3).

    The King writes it by hand: it is static configuration in the tree, not runtime
    state — `circle_paths.py` does not dedicate an entry to it because it does not
    live under `data2/`, it lives next to the code. The default resolves the
    path from here (`inspector.py`), where the file actually sits today.

    FAIL-OPEN like every other accessory of the reunion (`chains()`, the
    Elder's catalog): a file that is absent, unreadable, or valid JSON but not
    an object (a list, a number) degrades to `None` — with a warning in the
    log, never with an exception that would bring the reunion down. `None` is
    exactly what `providers_effettivi` reads as "no policy
    found, no ADDITIONAL constraint", never as "refuse everything": a broken
    file must not invent a prohibition that nobody wrote.
    """
    p = path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "recruit_policy.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except Exception as e:
        logger.warning(f"[INSPECTOR] recruit_policy.json non letta, nessun "
                       f"vincolo in piu': {e}")
        return None
    return doc if isinstance(doc, dict) else None


def providers_effettivi(rep: InspectorReport, kingdom: str,
                        policy: Optional[Dict[str, Any]] = None
                        ) -> Optional[Tuple[str, ...]]:
    """The gate of item 118, in one place only: which providers an order
    toward `kingdom` can TRULY propose — not "wired" (`chains()`), that
    is a different and smaller set.

    Two data that answer different questions, and the effective one is their
    INTERSECTION — never one of the two alone:
      · CAPACITY — which providers the kingdom reaches. The kingdom declares it
        (Smuggler registry, item 118 block 2): read from
        `rep.realms[...].reachable_providers`.
      · PERMISSION — which among those the King allows. Read from
        `recruit_policy.json` (`policy[kingdom]["providers"]`) — "a
        permission, not a preference" (`_comment` of the file).

    An ABSENCE has a different meaning depending on which half is missing, and
    confusing them is exactly the defect that this function closes:
      · capacity absent (`reachable_providers is None`: the kingdom never
        declared itself) -> no constraint FROM THIS side. It is not a fact to
        restrict on: it is a hole, and the report already says so by itself
        (`MISSING: reachable_providers`).
      · permission absent (no section for `kingdom` in policy, or a section
        without `providers`) -> no ADDITIONAL constraint. A new kingdom that
        stages without policy still has a well-defined reachable
        set, from the capacity alone — nobody has to write anything so that it
        stops being "refuse everything".
      · BOTH absent -> `None`: no known constraint. The caller does not
        filter — it is not the same as "no provider": it would be inventing a
        refusal from a double hole, the class of defect that the whole block
        exists to avoid.
    """
    capacita: Optional[frozenset] = None
    for r in rep.realms:
        if r.kingdom == kingdom:
            if r.reachable_providers is not None:
                capacita = frozenset(r.reachable_providers)
            break

    permesso: Optional[frozenset] = None
    sezione = (policy or {}).get(kingdom)
    if isinstance(sezione, dict):
        lista = sezione.get("providers")
        if lista is not None:
            permesso = frozenset(str(p) for p in lista)

    if capacita is None and permesso is None:
        return None
    if capacita is None:
        return tuple(sorted(permesso))
    if permesso is None:
        return tuple(sorted(capacita))
    return tuple(sorted(capacita & permesso))


def modello_negato(policy: Optional[Dict[str, Any]], kingdom: str,
                   provider: str, model: str) -> Optional[Dict[str, Any]]:
    """The `denied` HALF of gate 2 (item 118, closed on 31/08): is the
    candidate a MODEL that the King has forbidden for this kingdom?

    Different from `providers_effettivi`: that one is a permission on the PROVIDER
    (item 118, block 3), this one is a prohibition on the MODEL. An allowed
    provider can have a specific model on the blacklist without
    the whole provider paying the price — removing the whole provider to
    forbid one would make healthy models vanish from the choice (`_comment`
    of the file). That is why they are two checks, not one: `providers_effettivi`
    decides WHAT IS REACHABLE, this function decides WHAT WAS REMOVED FOR
    CAUSE inside what remains reachable.

    FAIL-OPEN like every other accessory of the reunion: no policy,
    no section for `kingdom`, `denied` absent or not a list, or an entry
    without a matching `provider`/`model` -> `None`, 'no ADDITIONAL model
    forbidden' — NEVER 'forbid everything'. It is the same meaning that
    `providers_effettivi` gives to the absent permission, for the same reason: a
    new kingdom with no entry in the policy is neither crippled nor blocked.
    """
    sezione = (policy or {}).get(kingdom)
    if not isinstance(sezione, dict):
        return None
    denied = sezione.get("denied")
    if not isinstance(denied, list):
        return None
    provider, model = str(provider).strip(), str(model).strip()
    for voce in denied:
        if not isinstance(voce, dict):
            continue
        if (str(voce.get("provider", "")).strip() == provider
                and str(voce.get("model", "")).strip() == model):
            return voce
    return None


def modelli_negati(policy: Optional[Dict[str, Any]],
                   kingdom: str) -> FrozenSet[Tuple[str, str]]:
    """The set of (provider, model) forbidden for `kingdom` — same reading as
    `modello_negato`, but as a whole SET instead of one lookup at a
    time. It serves `candidates()` (external audit of 01/09, finding 1): the
    catalog must be discarded BEFORE the Elder sees it, not one candidate at a
    time as `resolve_orders` does — that is the backstop, not the filter.
    Without this, a model forbidden for POLICY_FREE or FAILING (alive and in the
    catalog — `MODEL_GONE`/`DEPRECATED` clean themselves up) stays
    proposable, and sorted by price it can end up at the top of the page: the
    refusal would come only when the reunion is over, with three turns already spent on
    a proposal guaranteed dead.

    Same fail-open as `modello_negato`: policy absent, section absent, or
    `denied` invalid -> EMPTY set, never 'everything forbidden'. Entries without
    readable `provider`/`model` are discarded, they do not raise.
    """
    sezione = (policy or {}).get(kingdom)
    if not isinstance(sezione, dict):
        return frozenset()
    denied = sezione.get("denied")
    if not isinstance(denied, list):
        return frozenset()
    fuori: Set[Tuple[str, str]] = set()
    for voce in denied:
        if not isinstance(voce, dict):
            continue
        p, m = voce.get("provider"), voce.get("model")
        if p and m:
            fuori.add((str(p).strip(), str(m).strip()))
    return frozenset(fuori)


def resolve_orders(rep: InspectorReport, candidati: List[Dict[str, Any]],
                   ordini: List[Tuple[str, str]],
                   policy: Optional[Dict[str, Any]] = None) -> List[Ordine]:
    """(model handle, candidate handle) -> verified env rows.

    THIS IS WHERE THE DESIGN CLOSES. In the Kid Circle the Oracle sees a BRIEF from the
    Consul on Kid and Elder, not their texts: no model identifier
    survives intact up to it. So the figures write none of them —
    handles are passed — and the last hand on a string that will end up in an
    env file is PYTHON, against the two tables that it generated itself.

    The SIX things that this gate prevents, and that no prompt can:
      · a HALLUCINATED model name (there is no handle for what
        is not in the table);
      · a change toward a candidate that is not in the current catalog;
      · a GUESSED ENV KEY — if the kingdom does not declare the chains, the
        change is right and the row stays unresolved instead of being invented;
      · advice disguised as an obligation: the lane comes from the
        Inspector's VERDICT, not from what the Oracle wrote;
      · a candidate of a PROVIDER THAT THAT KINGDOM DOES NOT REACH OR CANNOT
        PROPOSE (item 118, block 3) — `providers_effettivi(rep, m.kingdom,
        policy)` is the same gate that filters the catalog shown to
        the Elder (`candidates(providers=…)`): here it is the backstop, for the
        case in which the proposal goes through anyway (an old Elder, a
        catalog filtered with a policy different from the one running here).
        A hole (`providers_effettivi` -> `None`) does NOT refuse: there is no basis
        to invent a prohibition that nobody wrote;
      · a candidate that IS A MODEL FORBIDDEN BY THE KING (item 118, half
        `denied` of gate 2, closed on 31/08) — `modello_negato(policy,
        m.kingdom, c["provider"], c["model_id"])`, the last check of
        this function. Different from the permission on providers: here the provider
        is allowed, but THAT model was removed for cause. Same
        fail-open as the previous block: no policy for the kingdom, or
        no matching entry, does NOT refuse.
    """
    per_ref = {c.get("handle"): c for c in (candidati or []) if c.get("handle")}
    fuori: List[Ordine] = []

    for mref, cref in (ordini or []):
        mref = (mref or "").strip().upper()
        cref = (cref or "").strip().upper()
        m = rep.by_handle(mref)
        if m is None:
            fuori.append(Ordine(ok=False, model_ref=mref, cand_ref=cref,
                                reason=f"no model carries the ref {mref!r} in this report"))
            continue
        c = per_ref.get(cref)
        if c is None:
            fuori.append(Ordine(ok=False, model_ref=mref, cand_ref=cref,
                                kingdom=m.kingdom, da=f"{m.provider}/{m.model}",
                                reason=f"no candidate carries the ref {cref!r} in the "
                                       f"catalogue view given to the Elder"))
            continue
        if (c["provider"], c["model_id"]) == (m.provider, m.model):
            fuori.append(Ordine(ok=False, model_ref=mref, cand_ref=cref,
                                kingdom=m.kingdom, da=f"{m.provider}/{m.model}",
                                reason="the candidate IS the model in place — no change"))
            continue
        # THE ENV KEY IS NOT GUESSED. Without the chains declared by the kingdom
        # we do not know which row to touch, and writing `QUEEN_MODEL_1` because
        # "it is usually that one" is exactly the kind of assumption that
        # ends up in a configuration file and stays there.
        if not m.slots:
            fuori.append(Ordine(ok=False, model_ref=mref, cand_ref=cref,
                                kingdom=m.kingdom, da=f"{m.provider}/{m.model}",
                                a=f"{c['provider']}/{c['model_id']}",
                                reason=f"{m.kingdom} does not declare which env slot holds "
                                       f"this model: the change is understood, the line is not"))
            continue
        # A PROVIDER THAT THAT KINGDOM DOES NOT REACH OR CANNOT PROPOSE (item
        # 118, block 3). The effective one is the intersection of CAPACITY (what the
        # kingdom reaches, declared by it) and PERMISSION (what the King grants,
        # `recruit_policy.json`) — see `providers_effettivi`. A hole in
        # both (`None`) does not refuse: it is not the same as "no
        # provider", and inventing a prohibition from a double hole is exactly
        # the defect that this block closes.
        effettivi = providers_effettivi(rep, m.kingdom, policy)
        if effettivi is not None and c["provider"] not in effettivi:
            fuori.append(Ordine(ok=False, model_ref=mref, cand_ref=cref,
                                kingdom=m.kingdom, da=f"{m.provider}/{m.model}",
                                a=f"{c['provider']}/{c['model_id']}",
                                reason=(f"{c['provider']} is not among the effective "
                                       f"providers for {m.kingdom} "
                                       f"({', '.join(effettivi) or 'none'})")))
            continue
        # A MODEL THAT THE KING HAS FORBIDDEN (item 118, the `denied` HALF of
        # gate 2 — closed on 31/08). Different from the permission on providers
        # above: an allowed provider can still have a specific MODEL
        # on the blacklist. The code is read from the `code` field,
        # NEVER recognized inside the prose of `why` (item 119).
        negato = modello_negato(policy, m.kingdom, c["provider"], c["model_id"])
        if negato is not None:
            # VALIDATED against the closed set (external audit of 01/09,
            # finding 2): a hand-written `code` can have a typo
            # (`MODELGONE`, lowercase, a wrong alphabet), and without this
            # check it would end up as-is in the refusal — a field with a
            # better name but the same reliability as the prose it was meant to
            # replace. An unknown code does not cancel the prohibition (the
            # entry is there, that is intended): it only declares that the code is not
            # trusted, instead of passing it off as one of the six.
            grezzo = negato.get("code")
            if grezzo in MOTIVI_RIMOZIONE:
                codice = grezzo
            else:
                codice = f"UNKNOWN({grezzo!r})"
                logger.warning(f"[INSPECTOR] recruit_policy.json: "
                               f"{c['provider']}/{c['model_id']} negato per "
                               f"{m.kingdom} con code {grezzo!r}, fuori "
                               f"dall'insieme chiuso ({sorted(MOTIVI_RIMOZIONE)})")
            # `why` normalized to one row (audit, finding 5): multi-row
            # would break the one-row-per-refusal format of the REJECTED block,
            # and an absent value must not leave an empty colon.
            motivo = " ".join(str(negato.get("why") or "").split())
            fuori.append(Ordine(ok=False, model_ref=mref, cand_ref=cref,
                                kingdom=m.kingdom, da=f"{m.provider}/{m.model}",
                                a=f"{c['provider']}/{c['model_id']}",
                                denied_code=codice,
                                reason=(f"{c['provider']}/{c['model_id']} is on the "
                                       f"King's denied list for {m.kingdom} "
                                       f"({codice})"
                                       + (f": {motivo}" if motivo else ""))))
            continue
        # The lane is decided by the INSPECTOR. A change on a model that the Inspector
        # has not flagged remains legitimate (the Elder may advise on its own
        # initiative) but travels as `ADVISORY` and never enters among the obligations.
        lane = (S_MUST if m.severity == S_MUST and m.verdict in (V_REPLACE, V_PAY, V_FIX)
                else S_SHOULD if m.severity == S_SHOULD else "ADVISORY")
        for slot in m.slots:
            fuori.append(Ordine(
                ok=True, model_ref=mref, cand_ref=cref, kingdom=m.kingdom,
                env_file=FILE_MODELLI.get(m.kingdom, f"<unknown env file for {m.kingdom}>"),
                slot=slot, da=m.model, a=c["model_id"], provider=c["provider"],
                lane=lane, removal=m.removal,
                reason=(m.why or "").split("  ⚠")[0].strip()))
    return fuori


def render_orders(ordini: List[Ordine]) -> str:
    """The file that claude-code will read. Verified and refused IN THE SAME
    text: a list of only good rows reads as "here is everything", and what
    fell out nobody knows."""
    R = ["MODEL CHANGE ORDERS — every line below was resolved against the "
         "catalogue and the declared chains.", ""]
    buone = [o for o in ordini if o.ok]
    male = [o for o in ordini if not o.ok]
    for lane in (S_MUST, S_SHOULD, "ADVISORY"):
        gruppo = [o for o in buone if o.lane == lane]
        if not gruppo:
            continue
        R.append(f"── {lane} ({len(gruppo)}) ──")
        for o in gruppo:
            R.append(f"  {o.env_file} · {o.slot}")
            R.append(f"      {o.slot} = {o.a}")
            R.append(f"      {_riga_provider(o.slot)} = {o.provider}")
            R.append(f"      (was {o.da}; {o.model_ref} → {o.cand_ref}) — {o.reason}")
            # A ROW OF ITS OWN, not a word inside the sentence. Whoever rereads this
            # file to know what has already been removed must be able to get it with
            # a `grep`, not by reading the English: it is half the value of having
            # a code. `removal: —` when there is none is intended: the row always exists,
            # so the absence is seen instead of missing.
            R.append(f"      removal: {o.removal or '—'}"
                     + (f" (blacklists the {esclusione(o.removal)})"
                        if esclusione(o.removal) else ""))
        R.append("")
    if male:
        R.append(f"── REJECTED ({len(male)}) — not applied, and here is why ──")
        for o in male:
            R.append(f"  {o.model_ref} → {o.cand_ref or '—'}: {o.reason}")
            # SAME RULE as the `removal:` row on the applied orders (external
            # audit of 01/09, finding 4): whoever rereads this file to know
            # WHICH refusals are for a forbidden model gets it with a
            # `grep`, not by fishing the code out of `reason`.
            if o.denied_code:
                R.append(f"      denied: {o.denied_code}")
        R.append("")
    if not ordini:
        R.append("No orders were issued.")
    return "\n".join(R)


# ══ CLI — so that the King can look without opening a reunion ═════════════════
def main(argv: Optional[List[str]] = None) -> int:
    """`python3 inspector.py` — the table, now, without calling any model.

    It is half the value of this file: §27 says that today the King reads and
    changes the models by hand, and to do so he needs a command, not a circle.
    """
    import argparse, json
    p = argparse.ArgumentParser(description="Model sentinel — verdicts, no LLM, no network.")
    p.add_argument("--staging-dir", default=None, help="cartella dati recruit per regno")
    p.add_argument("--catalog-dir", default=None, help="cartella catalogo (2 copie)")
    p.add_argument("--state", default=None, help="file di stato per il delta fra i giri")
    p.add_argument("--out", default=None, help="scrivi anche il rapporto qui")
    p.add_argument("--json", action="store_true", help="stampa il rapporto come JSON")
    p.add_argument("--rules", action="store_true",
                   help="stampa le regole di causa e quali sono ancora ipotesi")
    p.add_argument("--only-new", action="store_true",
                   help="esci 0 in silenzio se niente e' cambiato dal giro scorso")
    a = p.parse_args(argv)

    if a.rules:
        for r in _REGOLE:
            segno = "?" if r.fonte == FONTE_IPOTESI else "✓"
            print(f"{segno} {r.causa:<15} [{r.fonte}]")
            print(f"    {r.pattern}")
            if r.nota:
                print(f"    → {r.nota}")
        print(f"\n{len(regole_da_verificare())}/{len(_REGOLE)} da verificare.")
        return 0

    staging = catalogo = None
    try:                                            # import PIGRI e opzionali:
        from recruit_staging import RecruitStaging  # inspector.py stays
        if a.staging_dir:                           # importable on its own, and the
            staging = RecruitStaging(a.staging_dir)  # bench does not need
    except Exception as e:                          # the whole kingdom to run.
        logger.warning(f"[INSPECTOR] staging non disponibile: {e}")
    try:
        from recruit_catalog_store import CatalogStore
        if a.catalog_dir:
            catalogo = CatalogStore(a.catalog_dir)
    except Exception as e:
        logger.warning(f"[INSPECTOR] catalogo non disponibile: {e}")

    rep = Inspector(staging=staging, catalog_store=catalogo, state_path=a.state).inspect()

    if a.only_new and rep.niente_di_nuovo():
        return 0                                    # silence: nothing to read
    testo = (json.dumps({"activity": rep.activity(),
                         "must": [m.__dict__ for m in rep.must()],
                         "should": [m.__dict__ for m in rep.should()],
                         "silent": [s.__dict__ for s in rep.muti]},
                        ensure_ascii=False, indent=1, default=str)
             if a.json else rep.render())
    print(testo)
    if a.out:
        _scrivi_atomico(a.out, testo)
    # SPEAKING exit code: 2 = there is at least one MUST. This way a cron or a
    # `&&` in a command line already know whether a human is needed.
    return 2 if rep.must() else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())

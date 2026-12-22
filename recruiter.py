"""
recruiter.py — what exists TODAY in the catalog of available LLM models: which models,
how much they cost, whether something has disappeared or been renamed since last time.

Why it exists (see the models reunion, kind='model_performance'): that
reunion says "our model X fails/costs/is slow" — but to
recommend a replacement we need to know WHAT ELSE IS AVAILABLE, not
just how the models we already use are doing. Without this, the reunion can
criticize, not update.

PROVIDERS COVERED (first block, decided in chat — not all 10):
  - openrouter: public, no key needed to read the catalog,
    covers by reflection Anthropic/OpenAI/Google (completions) and Gemini/OpenAI/
    Mistral/Qwen (embedding) — verified with real response examples before
    writing the parser, not assumed.
  - mistral, deepseek: already called directly by the Palace (same keys as
    maid.py — MISTRAL_API_KEY, DEEPSEEK_API_KEY; the latter was called
    GLOBAL_FALLBACK_API_KEY until 21/08).
  - cohere: no embedding coverage confirmed on OpenRouter (unlike
    Gemini) — it needs direct access. It also has the ONLY explicit and reliable
    deprecation signal of the four (is_deprecated, boolean).
The other 6 (anthropic, openai, google, groq, dashscope + any others)
stay out for now — their presence is already visible, second-hand, on
OpenRouter. Adding them later is the same work, not an architectural problem.

WHY A HISTORY IS NEEDED, AND WHY IT IS NOT HERE: of the 4 providers of this
block, ONLY Cohere and OpenRouter say anything in the API about a model that is
about to disappear (is_deprecated, deprecation_date). Mistral has a weak signal
(archived, mainly for fine-tuned models). DeepSeek says NOTHING — and it is
exactly the real case that motivated this file: deepseek-chat/
deepseek-reasoner retired on 24 July 2026 with no flag in the
response of /models, the only way to notice from code is to see that the
model of yesterday is no longer there today. So a history is needed, but it belongs to ANOTHER
file: `recruit_catalog_store.py` in K2 keeps the two copies (current and
previous) and computes the diff with its own `catalog_diff`, and that is what
the Inspector reads. This module QUERIES AND RETURNS, it persists nothing:
a single persistence, and it is not here (item 121, decision of the King of 28/08 —
the sender-side persistence was the remainder of a pipeline that today has
no sender any more, pruned on 01/09).

Injectable HTTP transport (same principle as TheSmuggler.transport in
smuggler.py): the class never calls aiohttp directly in its fetch methods,
it receives a function http_get(url, headers) -> dict. In production
it is real aiohttp; in tests it is a fake function that returns the real responses
documented by the providers — it allows testing offline with no network, same
principle as KINGDOM_MOCK in the rest of the project.
"""
from __future__ import annotations

import os
import time
import math
import asyncio
import logging
import hashlib
from urllib.parse import quote
from dataclasses import dataclass
from typing import Any, Callable, Awaitable, Dict, List, Optional

logger = logging.getLogger("Princess.Recruiter")

HttpGet = Callable[[str, Dict[str, str]], Awaitable[Dict[str, Any]]]


async def _default_http_get(url: str, headers: Dict[str, str],
                            timeout_s: Optional[float] = None) -> Dict[str, Any]:
    """Real transport — never used in tests, see the module docstring."""
    import aiohttp
    timeout = aiohttp.ClientTimeout(
        total=float(os.getenv("RECRUITER_HTTP_TIMEOUT", "20"))
        if timeout_s is None else timeout_s)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, headers=headers) as resp:
            resp.raise_for_status()
            return await resp.json()


# ── PRICES: ABSENT, TRUE, IMPOSSIBLE — they are THREE things, not two ─────────
# OpenRouter uses `-1` as a SENTINEL on the meta routers (`openrouter/auto`,
# `fusion`, `pareto-code`…): it is not a low price, it is "here the price cannot
# be told, it depends on where I route". Five models out of 411 (measured on 08/08).
#
# THE DEFECT (§B(a), measured on 24/08): the normalization just multiplied,
# so `-1` came out as **`-1000000.0`** and traveled like that in the catalog,
# in the store and in its two copies. Three damages, in order of severity:
#   · a million NEGATIVE dollars per million tokens is a number that
#     *looks like* a measurement: whoever does not check it sorts by it, and a router becomes
#     the cheapest model in the world — besides not being a model;
#   · `recruit_catalog_store.catalog_diff` compares the RAW prices, so
#     a sentinel that changes shape enters `price_changed` and from there
#     `InspectorReport.activity()["catalog_changes"]` — a fake number that
#     moves a field born to decide **whether a reunion opens**;
#   · the false scale hid that the value was a sentinel: `-1` is
#     recognized at a glance inside a JSON, `-1000000.0` looks like a broken price.
#
# THE FIX LIVES HERE, WHERE THE PRICE IS BORN. Downstream there are already three defenses
# (`inspector._sentinella`, `inspector._prezzo`, `princess_alchemist.
# catalog_rates`) and they stay where they are — but a defense in three copies downstream of
# a source that lies is the way a class of defects multiplies:
# a fourth reader who does not know the rule is enough. Here the source stops
# lying; the three readers become redundancy, which is their right place.
#
# ⚠ ZERO IS NOT A SENTINEL. Seventeen models out of 411 truly cost
# zero (the `:free` ones of OpenRouter): "free" is a true, sortable price.
# Treating it as impossible would erase from the catalog exactly the models that
# a cost reunion looks for first.
PREZZO_SENTINELLA = -1.0


def _to_per_million(v: Any) -> Optional[float]:
    """From $/token (string, as OpenRouter gives them: '0.000003') to $/1M token,
    the unit of the rest of the project (ModelSpec.rates, the Alchemists, same as
    _env.*models) — I normalize here once only, I do not let every reader
    redo the conversion in their own way.

    THREE OUTPUTS, not two:
      · `None`               the provider does not declare it. It is not `0.0`: "it does not
                             say" and "it is free" are two different things, and it is
                             `None` for 100% of mistral, cohere and deepseek.
      · `PREZZO_SENTINELLA`  declared but IMPOSSIBLE. **The scale is not
                             applied to a value that is not a measurement**: that is
                             the whole defect, in one line. It stays NEGATIVE, so that
                             the downstream readers recognize it exactly as
                             before (`< 0`, none of them needs to be touched), but
                             CANONICAL: `-1`, `-2` and `-0.000001` all come out as
                             `-1.0`, and two different sentinels no longer produce
                             a fake `price_changed` in the store's diff.
      · `float >= 0`         the true price, multiplied.
    """
    if v is None:
        return None
    # Minor ones (audit 01/09) — `True` is an `int` in Python, so `float(True)`
    # gives `1.0` and a price of **one million** per 1M tokens. No provider sends
    # a boolean today; but the "three outputs" table below promises that what
    # is not a measurement does not become a number, and a `bool` is not a measurement.
    if isinstance(v, bool):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n):
        # inf/nan were not in the item and are the same thing with another
        # face — even worse, for TWO reasons.
        #   · `nan < 0` is **false**, so they passed through
        #     `inspector._sentinella` without being seen. (Not through
        #     `_prezzo`: that one has the same `math.isfinite` and nulls them — but
        #     nulling means marking the candidate `?` and keeping it, not
        #     discarding it. The model stayed in the list, declared with no price.)
        #   · **`nan != nan`**: two IDENTICAL scans with a `NaN` price produce
        #     a `price_changed` at EVERY round, forever. It is not the single hit
        #     of the `-1` → `-2`: it is perpetual noise in a field born to decide
        #     whether a reunion opens. Verified in a bench.
        # On top of that `json.dump` writes them as `NaN`/`Infinity`, which is non-standard JSON
        # and a strict reader rejects — that is, the store's file becomes
        # unreadable because of a field nobody was using.
        return PREZZO_SENTINELLA
    if n < 0.0:
        return PREZZO_SENTINELLA
    # `-0` is negative by sign but not by comparison (`-0.0 < 0.0` is
    # false), so it slips down to here and `-0.0` would end up in the JSON. Harmless
    # downstream, but it is a number with a sign that means nothing: `+ 0.0`
    # normalizes it without touching any other value.
    n = n + 0.0
    fuori = n * 1_000_000
    # R1 (audit 01/09) — THE CHECK ABOVE LOOKS AT THE INPUT, BUT THE INFINITY
    # IS BORN HERE. `1e303` is finite and passes `isfinite`; `1e303 * 1_000_000` no longer
    # is. BOTH damages that this block declares closed were reopened: the
    # catalog went back to containing `Infinity` (non-standard JSON, unreadable by
    # a strict reader), and `_sentinella(inf)` is **false** — because `_prezzo`
    # nulls the value before the `< 0` comparison — so the model did NOT drop out:
    # it became a candidate "unknown price" marked `?`, with the note to the Elder
    # declaring "the provider does not publish a price". False: the provider
    # had published the price, it was my multiplication that had lost it.
    # It is the same silent inversion that the negative sign existed to
    # prevent, entered through the other door. The OUTPUT is checked, which is the value
    # that then travels.
    #
    # ⚠ STILL OPEN, declared: the UNDERFLOW. `1e-400` goes to `0.0` already inside
    # `float()`, that is it reads as "free" — and zero is a true, sortable price,
    # so it cannot be told apart here without rereading the input
    # string. No provider quotes 1e-400 per token; it is written down because the
    # table below says "three outputs", and this is the only road by which an
    # impossible one comes out as true.
    return fuori if math.isfinite(fuori) else PREZZO_SENTINELLA


# COHERE PAGINATION — the only one of the four that paginates. `page_size` has default
# 20 and maximum 1000 (official doc `GET /v1/models`): the maximum is asked for
# to make a single call in the normal case, and `next_page_token` is followed for the
# rest. The cap on pages is a valve, not a policy: a thousand models
# per page for twenty pages are twenty thousand, orders of magnitude above the
# whole catalog — if we get there it is a defect, and indeed it is logged.
_COHERE_PAGE_SIZE = 1000
_COHERE_MAX_PAGES = 20


class CatalogoParziale(Exception):
    """R3 (audit 01/09) — PARTIALITY MUST TRAVEL IN THE DATA, NOT IN THE LOG.

    When `fetch_cohere` stops because of the page cap or because of a token that
    repeats, it holds a TRUNCATED list. Before, it exited with a `return out`
    and a `logger.warning`: `_scan_one` packaged it as `{"ok": True}`,
    `circle_dragon` computed `fresh` straight from `ok`, the store replaced
    the WHOLE Cohere slice, and `catalog_diff` read the missing models as
    `removed`. **The false retirement announcement that the docstring of `fetch_cohere`
    exists to prevent**, entered through the valve instead of through the missing
    pagination — and the only witness was a log line that no code reads.

    It is not an error: the models read are TRUE and must be brought home. For
    this reason the exception carries them in `.models`. Whoever catches it knows two things
    instead of one — "it answered" and "it did not finish" — and can keep the provider
    out of `fresh`, which is exactly the job of the carry-over: better a
    complete slice of yesterday than a truncated slice of today read as five
    retirements."""

    def __init__(self, provider: str, models: List["RecruitModel"], motivo: str):
        super().__init__(f"{provider}: catalogo parziale ({len(models)} modelli) — {motivo}")
        self.provider = provider
        self.models = models
        self.motivo = motivo


def _conta_sentinelle(models: List["RecruitModel"]) -> int:
    """R6 (audit 01/09) — HOW MANY I COLLAPSED. The normalization was mute:
    if one day OpenRouter answered `-1` on 300 models out of 411 instead of 5,
    the catalog would show 300 impossible ones without anyone saying so, and
    `inspector.candidates()` would discard them with a bare `continue` — another 300
    silences. Two silences in a row make a third of the market disappear without a
    line of noise. The number costs one pass over the list and lives in
    `results[provider]["sentinelle"]`, next to `count`, where whoever reads the
    scan result already finds it.

    ⚠ It is not an alarm and decides nothing: it is a MEASURE. The threshold beyond which
    "many sentinels" means "the provider changed format" I do
    not know, and inventing it here would be worse than silence."""
    return sum(1 for m in models
               if m.price_in == PREZZO_SENTINELLA or m.price_out == PREZZO_SENTINELLA)


@dataclass
class RecruitModel:
    provider: str
    model_id: str
    name: Optional[str] = None
    context_length: Optional[int] = None
    price_in: Optional[float] = None    # $ per 1M tokens, normalized. `None` = the
    price_out: Optional[float] = None   # provider does not say it here (it is not 0 = free);
                                        # `PREZZO_SENTINELLA` (-1.0) = it says it but it is
                                        # impossible (OpenRouter's meta routers).
    deprecated: Optional[bool] = None   # None = the provider does not say at all
                                          # (see module docstring — 2 out of 4 in this block)


# ---------------------------------------------------------------------------
# Adapters per provider — same signature (http_get, api_key) -> list[RecruitModel].
# Different shapes verified on the documented real responses, not assumed
# equal just because "all are OpenAI-compatible".
# ---------------------------------------------------------------------------

async def fetch_openrouter(http_get: HttpGet, api_key: str = "") -> List[RecruitModel]:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    data = await http_get("https://openrouter.ai/api/v1/models", headers)
    out = []
    for m in data.get("data", []) or []:
        pricing = m.get("pricing") or {}
        out.append(RecruitModel(
            provider="openrouter",
            model_id=m.get("id", ""),
            name=m.get("name"),
            context_length=m.get("context_length"),
            price_in=_to_per_million(pricing.get("prompt")),
            price_out=_to_per_million(pricing.get("completion")),
            # deprecation_date, NOT expiration_date — verified on the official
            # OpenRouter doc ("Provider Integration") after the audit
            # pointed out that the old name is not documented anywhere:
            # it was wrong both here and in the test fixture, which
            # therefore confirmed the defect instead of excluding it.
            deprecated=bool(m.get("deprecation_date")),
        ))
    return out


async def fetch_mistral(http_get: HttpGet, api_key: str) -> List[RecruitModel]:
    if not api_key:
        raise ValueError("mistral: manca la chiave (MISTRAL_API_KEY)")
    headers = {"Authorization": f"Bearer {api_key}"}
    data = await http_get("https://api.mistral.ai/v1/models", headers)
    out = []
    for m in data.get("data", []) or []:
        out.append(RecruitModel(
            provider="mistral",
            model_id=m.get("id", ""),
            context_length=m.get("max_context_length"),
            # No price here (confirmed: Mistral keeps it only on the
            # portal). 'archived' is weak — especially for fine-tuned models,
            # not a general end-of-life signal like Cohere's is_deprecated —
            # but it is what there is, better than nothing.
            deprecated=bool(m.get("archived")),
        ))
    return out


async def fetch_deepseek(http_get: HttpGet, api_key: str) -> List[RecruitModel]:
    if not api_key:
        # ⚠️ The NAME in the sentence is the only indication the reader of
        # the error has about where to look. Renamed on 21/08 together with the three
        # real readers: forgetting it here breaks nothing and sends people looking for
        # a variable that no longer exists (DA_FARE item 35).
        raise ValueError("deepseek: manca la chiave (DEEPSEEK_API_KEY)")
    headers = {"Authorization": f"Bearer {api_key}"}
    data = await http_get("https://api.deepseek.com/models", headers)
    out = []
    for m in data.get("data", []) or []:
        out.append(RecruitModel(
            provider="deepseek",
            model_id=m.get("id", ""),
            # No deprecation signal anywhere in this
            # response — it is EXACTLY the deepseek-chat/-reasoner case that
            # motivated this file. The comparison between two catalogs
            # (catalog_diff in recruit_catalog_store) is the only way.
            deprecated=None,
        ))
    return out


async def fetch_cohere(http_get: HttpGet, api_key: str) -> List[RecruitModel]:
    """⚠ The ONLY one of the four that PAGINATES, and for years only the first
    page was read.

    Cohere's `GET /v1/models` has `page_size` with **default 20** (max 1000) and
    returns `next_page_token`. Here a single bare GET was made: the catalog
    claimed to know Cohere and knew **twenty** of its models. It is not a guess —
    the real catalog of 08/08 reports a round `cohere (20)`, next to
    `mistral (52)` and `deepseek (2)` which are true counts: twenty is not how many
    models Cohere has, it is how many fit in one page.

    Why it hurts right here: Cohere is in the first block **for the deprecation
    signal**, which is the only explicit boolean of the four. Reading only one
    page means that retirement is not watched **precisely on the
    provider chosen to watch it** — and in silence, because twenty models
    are a perfectly plausible answer.

    And there is a second damage, more insidious than the first: the composition of the
    first page can change without anything changing in Cohere's catalog.
    The downstream diff (`catalog_diff`, in `recruit_catalog_store.py`) would read
    that reshuffling as `removed` + `new` — that is a **false retirement
    announcement**, which is exactly the signal this file exists to make
    true."""
    if not api_key:
        raise ValueError("cohere: manca la chiave (COHERE_API_KEY)")
    headers = {"Authorization": f"Bearer {api_key}"}
    out: List[RecruitModel] = []
    token: Optional[str] = None
    visti: set = set()
    for _ in range(_COHERE_MAX_PAGES):
        url = f"https://api.cohere.com/v1/models?page_size={_COHERE_PAGE_SIZE}"
        if token:
            # M4 (audit) — the token is OPAQUE: a `+`, `/`, `=` or `&` inside
            # would corrupt the query, and the server-side `+` is a SPACE. You do not
            # concatenate someone else's string into a URL: you encode it.
            url += f"&page_token={quote(str(token), safe='')}"
        data = await http_get(url, headers)
        # Different root from the other three ('models', not 'data') and the model's
        # key is 'name', not 'id' — verified on the real documentation,
        # not assumed for consistency with the rest.
        for m in data.get("models", []) or []:
            out.append(RecruitModel(
                provider="cohere",
                model_id=m.get("name", ""),
                context_length=m.get("context_length"),
                # The only explicit boolean deprecation signal of the
                # four — the reason why Cohere is in the first block even with
                # equal usage (only the Consul calls it today).
                # ⚠ Not `bool(m.get(...))`: if one day Cohere removed the
                # field, the absence would become `False` — "this model is NOT
                # deprecated", asserted by nobody. Absent stays `None`,
                # which the rest of the file reads as "the provider does not say".
                deprecated=(bool(m["is_deprecated"])
                            if "is_deprecated" in m else None),
            ))
        token = data.get("next_page_token")
        if not token:
            return out
        if token in visti:
            # A token that repeats is a loop: we exit with what is there
            # instead of spinning forever inside a scan that has a single
            # attempt. It is not gratuitous paranoia — it is the only point of the file
            # where a provider's response governs a `while`.
            logger.warning("[RECRUITER] cohere: page_token ripetuto, "
                           f"mi fermo a {len(out)} modelli.")
            raise CatalogoParziale("cohere", out, "page_token ripetuto (ciclo)")
        visti.add(token)
    logger.warning(f"[RECRUITER] cohere: tetto di {_COHERE_MAX_PAGES} pagine "
                   f"raggiunto a {len(out)} modelli — il catalogo e' PARZIALE.")
    raise CatalogoParziale("cohere", out,
                           f"tetto di {_COHERE_MAX_PAGES} pagine raggiunto")


# ---------------------------------------------------------------------------
# §4quater — THE CREDIT. It is not a model: it is the state of the account, and it serves to
# tell "this model is broken" from "we have run out of money".
# ---------------------------------------------------------------------------

def _impronta(api_key: str) -> str:
    """The first twelve hexadecimal digits of the sha256 of the key.

    WHAT IT IS FOR, and it is not security: it is the only DETERMINISTIC thing that
    tells "the two kingdoms read the SAME key" from "we do not know".
    `GET /api/v1/key` returns no ACCOUNT identifier — neither
    account id nor organization: only `label`, which is a hand-written label
    and identifies nothing. So two different keys can be on
    the same account and there is no way to know it from here.
    Equal fingerprints -> same key -> **certainly** same account: they are merged.
    Different fingerprints -> **we do not know**: they are kept separate and nothing
    is summed that claims to be a balance. Deducing "same label prefix,
    therefore same account" would be a deduced value in place of a
    read one, which is the trap of this kingdom.

    Nothing of the key ever comes out: sha256 and twelve digits are enough to
    tell two keys apart and not enough to reconstruct one."""
    return hashlib.sha256((api_key or "").encode("utf-8")).hexdigest()[:12]


async def openrouter_key_status(http_get: HttpGet, api_key: str) -> Dict[str, Any]:
    """State of OUR key on OpenRouter, read from `GET /api/v1/key`.

    WHY THIS ENDPOINT AND NOT `/credits`: `/credits` (total_credits,
    total_usage) wants a **management key**, which is a NEW key and
    different from the inference one. `/api/v1/key` answers to the key we
    already have — no new secret to create, keep and revoke in order to read
    a number.

    ⚠⚠ AND HERE IS THE WHOLE PATCH: `limit_remaining` **is NOT the account
    balance**. It is what remains of an OPTIONAL SPENDING CAP set on that
    single key (official doc: "Per-key credit limits — an optional
    spending cap configured on an individual API key"). The two consequences
    are opposite and both must be stated:

      · `limit` and `limit_remaining` are **`null` when the key has no
        cap**, which is the normal case. `null` means **UNLIMITED**, not
        "zero". Reading it as 0.0 would make the report write *"the account is
        out of credit — these models are not broken"* on a full account: one
        would order a top-up, or to move all the slots elsewhere, for a
        number nobody asserted. It is the `assente ≠ vuoto` (absent ≠ empty) on the field where
        it costs the most.
      · and conversely, `limit_remaining = 5.0` **does not say the account has 5
        dollars**: it says this key can still spend 5 of its own
        cap. The account can be at zero — and return 402 everywhere — while that
        number is still positive.

    For this reason the result does NOT fill `balance_usd`. The true balance stays
    unknown (and the report prints `balance unknown`, which is true) until
    someone decides to create a management key. Here we report fields
    with honest names, that say what they are:

        {"provider": "openrouter", "as_of": 1770000000.0,
         "key_limit_usd": 20.0 | None,        # the cap, None = no cap
         "key_limit_remaining_usd": 5.0 | None,
         "key_usage_usd": 15.0,               # spent on THIS key
         "key_limit_reset": "monthly" | None,
         "is_free_tier": False,
         "source": "openrouter:/api/v1/key"}

    `None` travels as `None` and never becomes `0.0`. Fail-open: whatever
    goes wrong returns `{}` — absent, which the reader declares as
    `MISSING: credit`, instead of an invented number."""
    if not api_key:
        return {}
    try:
        headers = {"Authorization": f"Bearer {api_key}"}
        data = await http_get("https://openrouter.ai/api/v1/key", headers)
        d = (data or {}).get("data")
        if not isinstance(d, dict):
            return {}
        def _num(v):
            # `None` stays `None`. Only this: no `or 0.0` anywhere,
            # which is exactly the way "unlimited" would become
            # "exhausted".
            return float(v) if isinstance(v, (int, float)) else None
        return {"provider": "openrouter",
                "as_of": time.time(),
                # THE FINGERPRINT, and it is the linchpin of everything else (see below).
                "key_fingerprint": _impronta(api_key),
                "key_label": d.get("label"),
                "key_limit_usd": _num(d.get("limit")),
                "key_limit_remaining_usd": _num(d.get("limit_remaining")),
                "key_usage_usd": _num(d.get("usage")),
                "key_limit_reset": d.get("limit_reset"),
                "is_free_tier": bool(d.get("is_free_tier")),
                "source": "openrouter:/api/v1/key"}
    except Exception as e:
        logger.warning(f"[RECRUITER] stato chiave openrouter non letto: {e}")
        return {}


# The credit is read rarely: it changes in hours, not in seconds, and the reflection
# runs much more often than that. A module cache with TTL avoids
# knocking on OpenRouter at every round without adding any state to manage.
_CREDIT_TTL_S = float(os.getenv("CREDIT_TTL_S", "1800"))
_CREDIT_TIMEOUT_S = float(os.getenv("CREDIT_TIMEOUT_S", "5"))
_credit_cache: Dict[str, tuple] = {}


async def kingdom_credit(api_key: str, http_get: Optional[HttpGet] = None,
                         ttl_s: Optional[float] = None,
                         orologio: Callable[[], float] = time.time
                         ) -> Dict[str, Dict[str, Any]]:
    """The `credit` field of the payload of ONE KINGDOM: `{provider: stato}`.

    EVERY KINGDOM READS ITS OWN KEY (decision of the King, 09/08), and it is not just
    elegance: a new kingdom that is born with its own key reports itself,
    without anyone having to remember to add it somewhere. The
    alternative — a single reader on the Princess — would have reported
    the PRINCESS'S key on behalf of everyone.

    ⚠ OPENROUTER IS ONE ACCOUNT, THE KEYS ARE NOT. This function says what
    THIS KINGDOM'S KEY sees: a per-key cap and how much that
    key has spent. It does not say the account balance, and does not try to deduce it. The account is
    recomposed by whoever receives the pieces (`inspector`), and it does so deterministically
    on the FINGERPRINT — equal fingerprints are the same key and are merged, different fingerprints
    stay separate because nobody can know whether they are on the same
    account. Summing the spending of two keys is legitimate and useful ("how much we have
    spent passing through here"); calling it a balance is not.

    Empty if there is no key or the read fails: absent, never invented.
    """
    if not api_key:
        return {}
    ttl = _CREDIT_TTL_S if ttl_s is None else ttl_s
    ora = orologio()
    imp = _impronta(api_key)
    voce = _credit_cache.get(imp)
    if voce is not None and (ora - voce[0]) < ttl:
        return {"openrouter": dict(voce[1])} if voce[1] else {}
    # L2 (audit) — the credit is an EXTRA inside a path (the reflection)
    # that used to be local-only: twenty seconds of timeout are those of the
    # catalog scan, where waiting makes sense. Not here: if it does not answer in
    # five, the envelope goes out without it and the report declares `MISSING: credit`.
    async def _corto(url, headers):
        return await _default_http_get(url, headers, timeout_s=_CREDIT_TIMEOUT_S)
    stato = await openrouter_key_status(http_get or _corto, api_key)
    # The failure (`{}`) is cached TOO, or a provider that is down would be
    # knocked on again at every reflection exactly while it is in trouble.
    _credit_cache[imp] = (ora, stato)
    return {"openrouter": dict(stato)} if stato else {}


PROVIDER_FETCHERS: Dict[str, Callable[[HttpGet, str], Awaitable[List[RecruitModel]]]] = {
    "openrouter": fetch_openrouter,
    "mistral": fetch_mistral,
    "deepseek": fetch_deepseek,
    "cohere": fetch_cohere,
}
# openrouter does not need a key to read the catalog — the only case.
PROVIDERS_NEEDING_KEY = {"mistral", "deepseek", "cohere"}


class Recruiter:
    """
    One for the Empire: a single recruiter updates the catalog shared by all
    the kingdoms. WHERE it runs (Palace or K2) is a configuration detail — only
    the key map passed to fetch_catalog() changes, not this class (since
    28/08, item 114, it runs in K2: all four keys are there). No single kingdom
    necessarily has all the keys of all the providers (today and in the future),
    so the placement is to be decided outside of here and stays swappable.

    STATELESS, since 01/09 (item 121): the class queries the providers and
    returns: it opens no db, writes no files, keeps no connections. It had its
    own SQLite (tables `snapshots`/`scans`, a single connection in WAL,
    one-thread executor, write lock, atomic `_store`) serving
    `scan`/`current_catalog`/`diff_since_last` — the sender-side persistence
    of a Palace -> K2 pipeline that with item 114 no longer has a sender.
    The `recruit_scan` branch (circle_dragon.py) calls ONLY fetch_catalog and
    passes the result to `recruit_catalog_store`, which is the only persistence:
    there live the two copies and the diff. Two persistences for the same data were
    the defect, not a redundancy — pruned here, not duplicated there.
    """

    def __init__(self, db_path: str = "",
                 http_get: Optional[HttpGet] = None):
        # `db_path` no longer opens anything: it stays in the signature because the
        # live caller (circle_dragon.py, `recruit_scan` branch) has been passing it
        # explicitly as "" since before the pruning, and changing two files
        # for an argument that is already empty is noise. Accepted and ignored, not
        # "reserved for future use": a persistence will not return here.
        # R5 (audit 01/09) — AND IF SOMEONE PASSES US A PATH, THEY MUST
        # KNOW. Saying "in six months someone tries to use it" and then doing
        # nothing to notice it is a mute trap: it costs one line to make it
        # visible. It does not raise — an extra path is not a reason to
        # make a scan fail — but it does not pass in silence either.
        if db_path:
            logger.warning(f"[RECRUITER] db_path ignorato ({db_path!r}): qui non "
                           f"si persiste, la persistenza è dello store di K2 "
                           f"(voce 121).")
        # No `self.db_path`: it would be an attribute that nobody reads any more
        # — verified on the tree — that is the same vestige, one
        # level lower.
        self._http_get = http_get or _default_http_get
        logger.info("[RECRUITER] Pronto (senza stato: interroga e ritorna).")

    def close(self) -> None:
        """There is nothing left to close — no db, no executor. It stays
        because the caller invokes it in a `finally`, and a close() that does not
        exist would break the branch right on the error path."""
        return None

    # ------------------------------------------------------------------
    # FETCH — calls all the configured providers and does not blow up if one
    # fails (same fail-open principle as smuggler_setup.py: a provider
    # with no key or unreachable must not block the other three).
    # ------------------------------------------------------------------
    async def _fetch_all(self, keys: Dict[str, str]):
        """Queries ALL the providers in parallel (fail-open, per-
        provider timeout) and returns (results, all_models). It was the part shared between
        scan() and fetch_catalog(); after the pruning of item 121 there is only
        one caller, but it stays separate because it is the "talks to the providers" piece,
        distinct from the "packages the catalog" piece that sits above it.
        The providers are independent: in parallel, not in line —
        so the total time is ~= the slowest one, not the sum of the timeouts.
        _scan_one never raises, so gather without return_exceptions is enough;
        the order of results stays that of PROVIDER_FETCHERS."""
        results: Dict[str, Any] = {}
        all_models: List[RecruitModel] = []

        async def _scan_one(provider: str, fetcher, key: str):
            """One provider: without a key (if it requires one) -> skipped; otherwise
            fetch with per-provider timeout. NEVER raises (fail-open): it catches
            everything and returns (provider, result_dict, models)."""
            if provider in PROVIDERS_NEEDING_KEY and not key:
                logger.warning(f"[RECRUITER] {provider}: nessuna chiave configurata, saltato.")
                return provider, {"ok": False, "error": "no-key", "count": 0}, []
            try:
                per_timeout = float(os.getenv("RECRUITER_PROVIDER_TIMEOUT", "30"))
                models = await asyncio.wait_for(fetcher(self._http_get, key), timeout=per_timeout)
                return provider, {"ok": True, "count": len(models),
                                  "sentinelle": _conta_sentinelle(models)}, models
            except CatalogoParziale as p:
                # R3 — BEFORE the generic one, and deliberately `ok: True`. The models
                # read are true: saying `ok: False` would throw them all away to
                # punish a short list. But `partial` tells the caller to
                # keep the provider out of `fresh`, so the store carries over the
                # complete slice of yesterday instead of replacing it with this one.
                # ⚠ If this `except` ended up BELOW the generic one it would
                # be useless: `CatalogoParziale` is an `Exception`, and
                # it would be swallowed like any failure.
                logger.warning(f"[RECRUITER] {provider}: {p}")
                return provider, {"ok": True, "partial": True, "count": len(p.models),
                                  "reason": p.motivo,
                                  "sentinelle": _conta_sentinelle(p.models)}, p.models
            except Exception as e:
                logger.error(f"[RECRUITER] {provider}: scan fallito: {e}")
                return provider, {"ok": False, "error": str(e)[:300], "count": 0}, []

        gathered = await asyncio.gather(*[
            _scan_one(p, f, keys.get(p, "") or "") for p, f in PROVIDER_FETCHERS.items()
        ])
        for provider, res, models in gathered:
            results[provider] = res
            all_models.extend(models)
        return results, all_models

    async def fetch_catalog(self, keys: Dict[str, str]) -> Dict[str, Any]:
        """Queries the providers and RETURNS the complete catalog (list of
        model dicts: provider, model_id, name, context_length, price_in,
        price_out, deprecated), WITHOUT touching any db — it is the ONLY entry
        point of the class, and since 01/09 (item 121) also the only way in
        which the catalog leaves here. The caller (the `recruit_scan` branch of K2)
        passes it to `recruit_catalog_store`, where history and the diff live
        (two-copy store). Fail-open: a provider that is down does not make the
        catalog fail, it can be seen in `results[provider]["ok"]`."""
        from dataclasses import asdict
        results, all_models = await self._fetch_all(keys)
        catalog = [asdict(m) for m in all_models]
        logger.info(f"[RECRUITER] fetch_catalog: {len(catalog)} modelli")
        return {"catalog": catalog, "results": results, "total_models": len(catalog)}

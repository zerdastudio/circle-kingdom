"""
circle_smuggler_setup.py — Smuggler configuration for Kingdom 2 (The Circle)

K2 has its OWN copy of the Smuggler engine now — circle_smuggler.py (forked
from K1's smuggler.py, renamed with the circle_ prefix since both kingdoms
can load from the same folder). K2's profile concept (premium/standard)
doesn't exist in K1, so the two are expected to diverge over time. See
circle_smuggler.py's module docstring for the engine itself; this file only
wires up K2's specific roles/models.

Registers 7 roles across 4 figures (kid, elder + elder_muse, oracle, consul):
  kid            → fast adversarial (OpenAI)
  elder          → wise ally (Gemini Pro, large context)
  elder_muse     → same Gemini Pro model, capped thinking budget for the Muse
  oracle_open/close/training → sovereign authority (Anthropic primary). Two
                   of the five original oracle_* roles — oracle_council and
                   oracle_analysis — were retired: both closing structures
                   are now oracle_close plus a `circle_addition` string
                   loaded by the CALLING CIRCLE METHOD in circle.py (e.g.
                   run_pro loads prompt_oracle_tower.md from the
                   K1_TOWER spec's `prompts`), never a separate registered
                   Smuggler role. See decisioni
                   doc §3. (The previous count here also undercounted by one
                   — elder_muse was never listed despite being real.)
  consul         → fast/cheap assistant (dedicated env chain, outside the
                   grade: CONSUL_MODEL primary + CONSUL_BACKUP_MODEL second,
                   then the universal net — see the Consul block below)

Universal rule: DeepSeek is the system-wide fallback. Every role that has a
DeepSeek-reachable path keeps DeepSeek somewhere in its chain, so nothing is
ever left with zero fallback even if its "premium" key runs out of credit.
IMPORTANT: DeepSeek sits in the Smuggler's free_chain slot because that slot
controls TRY-ORDER (easy prompts try it first), not cost — DeepSeek is a
real paid model (rates 0.15/0.6 flash), never treat it as "free" ($0) when
reasoning about cost. Groq's genuinely free ($0) model was removed from K2
this session — it belongs to K1's Commander figure, not here.

── GRADE SWITCH (premium/standard) ─────────────────────────────────────────
Kid, Elder, and Oracle (all 3 oracle_* roles, since they share one physical
Oracle model) move together as a single unit — there is no per-role grade,
only a whole-Circle one. Two states: "premium" or "standard". Both catalog
slots are registered at build time regardless of which is active, so
switching at runtime (apply_grade()) never registers anything new — it only
rewrites which already-registered model_id sits in paid_chain[0].

  .env.k2models:
    K2_GRADE=premium|standard   (boot-time default, "premium" if unset)
    {ROLE}_PREMIUM_MODEL/_PROVIDER/_BASE_URL
    {ROLE}_STANDARD_MODEL/_PROVIDER/_BASE_URL

  Runtime: circle_dragon.py calls apply_grade(smug, "standard") in response
  to a Royal Mail {"type": "set_grade", "grade": "standard"} order — but
  only once smug's inflight set is empty (drains running circles first, so
  nothing is ever swapped mid-session; see circle_dragon.py's main loop).

  apply_grade() is atomic and all-or-nothing across kid+elder+oracle: if the
  requested grade is missing a registered model for even one of the three,
  it raises and changes NOTHING, rather than leaving the three figures on
  mismatched grades.

  Elder_muse is intentionally NOT part of the switch — always stays on the
  premium Gemini Pro model regardless of Elder's active grade. Its capped
  thinking_budget trick is Gemini-specific (extra_body shape assumes the
  Gemini OpenAI-compat endpoint); silently pointing it at a standard-tier
  model like Llama 4 Maverick would make that extra_body meaningless for
  that provider — same class of bug as "an adapter fed the wrong response
  shape" from earlier in this project. Kept fixed on purpose.

Swap Oracle backend from DeepSeek to Anthropic (legacy single-pair shape,
still honored as a fallback if the new catalog names aren't set):
  Set in .env.k2models:
    ORACLE_MODEL=claude-sonnet-4-6
    ORACLE_BASE_URL=https://api.anthropic.com/v1/
  Key stays in .env.k2 (ORACLE_API_KEY or ANTHROPIC_API_KEY). Zero code changes.
"""
from __future__ import annotations

import re
import os, logging, sys
from pathlib import Path
from typing import Optional

_ROOT = Path(__file__).parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from circle_smuggler import TheSmuggler, ModelSpec

_RE_COMMENTO_ENV = re.compile(r"\s#")  # 03/08 final audit: the cut
# NARROWED for the tables here too — a `#` inside the value survives,
# only `spazio + #` is a comment. The primary delivers `/data/box#1`
# whole: amputating it at read time was the same divergence, one floor below.


logger = logging.getLogger("Kingdom2.SmugSetup")

# 21/09 — DEFAULT DeepSeek Flash price (USD/1M, strings because they go through
# _e()). K2 does NOT have a known price table like K1 (_KNOWN_DEEPSEEK_RATES):
# every slot reads _RATE_IN/_OUT from the env and falls back HERE. Before, there were six places
# in the code with the literals 0.14/0.28 (Kid, DEEPSEEK_STD twice, Elder,
# Oracle, CIRCLE_FALLBACK_1) — six places to remember at every new price list.
# Now one. (Revision 21/09: the first draft said "seven"; the seventh was
# the docstring, which is not a default.)
# Value: V4.1-Flash, off-peak + cache-miss (VERIFIED on
# api-docs.deepseek.com/quick_start/pricing). `deepseek-v4-flash` is legacy:
# served and billed as V4.1-Flash since 10/09. Peak is double.
# ⚠️ This is the FLASH price, and it is the fallback ONLY of the slots that use it
# (standard primaries of Kid/Elder/Oracle, DEEPSEEK_STD_MODEL, CIRCLE_FALLBACK_1).
# The other slots have their OWN default (the grade BACKUPs 0.5/1.5, the
# CONSUL_BACKUP the OpenRouter one): a DeepSeek put there without _RATE_* takes
# that number, not this one. And the same model_id registered by two slots takes
# the price of the LAST one (DA_FARE 155 point 3). DEEPSEEK_STD_MODEL does not read
# _RATE_*: it is always priced Flash. Watched by: test_prezzi_deepseek [5].
_DS_FLASH_IN  = "0.15"
_DS_FLASH_OUT = "0.6"

# 21/09 — Price of DeepSeek CACHED tokens (USD/1M, off-peak), per model_id.
# circle_smuggler.DeepSeekAdapter already separates hit/miss and ProviderAdapter.cost
# prices the hits at rates["cache_read"] — which no registration in this
# file set: every DeepSeek cached token entered the ledger at $0. Here it CANNOT
# be put in the individual rates={...} because K2's rates come
# from the env and the env has no (nor should have) a line for the cache: the pass
# _prezza_cache_deepseek() at the end of build_smuggler() adds them to EVERY
# registered DeepSeek spec, whichever slot brought it.
_DS_CACHE_READ = {
    "deepseek-flash":    0.003,
    "deepseek-v4-flash": 0.003,   # legacy, servito come V4.1-Flash
    "deepseek-v4-pro":   0.022,   # V4-Pro-0813, vivo
}


def _prezza_cache_deepseek(smug) -> dict:
    """Adds "cache_read" to every DeepSeek ModelSpec that does not have it.

    An already present rate wins (whoever sets it by hand knows what they are doing). A model_id
    DeepSeek that is not in _DS_CACHE_READ is DECLARED in the log instead of
    staying at $0 in silence: it is the signal that the price list has changed.

    Revision 21/09, two corrections to the first draft:
      · the log is in ENGLISH (CLAUDE.md rule 8: the log is the language of the Kingdom).
        Before it was Italian, with the tag [PREZZI]: new debt added to the 38;
      · the pass closes with ONE outcome line even when everything goes well.
        Before, its success was SILENCE — and it is silence also when the
        pass does not run at all: P11 ("zero warning lines") called
        both cases green. Now the absence of the line is the red.
    Returns the counts (test_prezzi_deepseek reads them)."""
    esito = {"priced": 0, "kept": 0, "missing": 0}
    for reg_key, spec in smug.models.items():
        if spec.provider != "deepseek":
            continue
        if "cache_read" in spec.rates:
            esito["kept"] += 1
            continue
        prezzo = _DS_CACHE_READ.get(spec.model_id)
        if prezzo is None:
            esito["missing"] += 1
            logger.warning(
                f"  [PRICING] '{spec.model_id}' (deepseek, key '{reg_key}') has no "
                f"cache price in _DS_CACHE_READ: its cached tokens enter the ledger "
                f"at $0. Update the table from the DeepSeek price list.")
            continue
        spec.rates["cache_read"] = prezzo
        esito["priced"] += 1
    logger.info(
        f"  [PRICING] DeepSeek cache price: {esito['priced']} spec(s) priced, "
        f"{esito['kept']} kept as set, {esito['missing']} missing")
    return esito

# Role names that move together under one Oracle model. Shared by
# build_smuggler() (registration) and apply_grade() (runtime switch) so the
# two can never drift apart on which role names belong to "oracle".
#
# oracle_council/oracle_analysis RETIRED as registered roles (see
# the module docstring above and decisioni doc §3) — both closings are now
# oracle_close + a circle_addition loaded by the circle's method in
# circle.py, never a separate Smuggler role.
_ORACLE_ROLE_NAMES = [
    "oracle_open", "oracle_close", "oracle_training",
]


def _e(k, d=""):
    raw = os.getenv(k)
    return d if raw is None else (_RE_COMMENTO_ENV.split(raw, maxsplit=1)[0].strip() or d)


def _slot_usato(*nomi: str) -> Optional[str]:
    """Which env line REALLY gave the value: the first one set.

    It is needed because the slot's name CANNOT be deduced downstream. In K2 no
    slot has the form `{RUOLO}_MODEL_{N}` (they are called `KID_PREMIUM_MODEL`,
    `ORACLE_STANDARD_BACKUP_MODEL`, `CIRCLE_FALLBACK_1_MODEL`), and above
    each there is a legacy ALIAS (`KID_MODEL`, `KID_FALLBACK_MODEL`): which one is
    the right line depends on which of the two was set, and only whoever has
    read the env knows.

    None when the value comes from a default in the CODE — and then there is
    no line to change. Saying so is better than naming a plausible one:
    downstream the change order stays unresolved and says so, instead of writing
    in .env.k2models a key that nobody reads.
    """
    for n in nomi:
        if _e(n):
            return n
    return None


def _extra_body_slot(nome_env: str) -> Optional[dict]:
    """05/10 — D15 of the plancia, twin of K1's `{RUOLO}_MODEL_{N}_EXTRA_BODY_JSON`
    (A0, 03/10): provider parameters for ONE slot, written in the env as
    a JSON object and passed as they are in the request body
    (`ModelSpec.extra_body` -> `extra_body=` of `openai_transport`).

    Line missing or empty = None, and the body stays byte for byte the same as before.
    Invalid JSON, or not an object = it is DECLARED and ignored: a wrong parameter
    must not remove the slot, and a mute error would let it be believed
    applied."""
    grezzo = _e(nome_env, "")
    if not grezzo:
        return None
    import json as _json
    try:
        valore = _json.loads(grezzo)
    except Exception as e:
        logger.warning(f"  {nome_env} is not valid JSON ({e}) — ignored, the slot keeps its default body.")
        return None
    if not isinstance(valore, dict) or not valore:
        logger.warning(f"  {nome_env} must be a non-empty JSON object — ignored, the slot keeps its default body.")
        return None
    return valore


def _slot_reasoning(prefix: str, label: str = "") -> dict:
    """22/12 — the two reasoning knobs of ONE slot, for EVERY slot that registers a model:
    `{PREFIX}_REASONING_HEADROOM` (tokens added on the wire so that the reasoning does not eat the
    writing; it falls back on `SMUG_REASONING_HEADROOM`, then 0) and `{PREFIX}_EXTRA_BODY_JSON`
    (provider parameters, sent as they are: see `_extra_body_slot`).

    Until today only two slots read the margin (Elder premium, Oracle standard) and three the
    parameters. On 22/12 every model of the day turned out to reason before writing — the Kid's
    standard model burned 2048 tokens out of 2048 and wrote nothing — and the slot it sat in had no
    line to give it room. Returned as the two keyword arguments of `ModelSpec`, so that a call
    site cannot take one and forget the other. Without the lines: `extra_body=None` and
    `reasoning_headroom=0`, the request byte for byte as before."""
    extra = _extra_body_slot(f"{prefix}_EXTRA_BODY_JSON")
    if extra and label:
        logger.info(f"  {label}: extra_body {extra}")
    return {"extra_body": extra,
            "reasoning_headroom": int(_e(f"{prefix}_REASONING_HEADROOM",
                                         _e("SMUG_REASONING_HEADROOM", "0")))}


def _load_prompts() -> dict[str, str]:
    """Load system prompts from .md files with inline fallbacks.

    oracle_council/oracle_analysis are no longer here: they were prompts PER
    registered role, now they are `circle_addition` loaded directly by the method
    of the circle (circle.py), not by this function. prompt_oracle_tower.md
    has taken the place of prompt_oracle_council.md and of
    prompt_oracle_analysis.md.
    ⚠️ 23/08 — here it said "prompt_oracle_reflection.md has taken the
    place of council; the FUTURE prompt_oracle_tower.md will take the place of
    analysis, when the Tower circle is built". The Tower was
    built on 07/08 and the reflection was removed on 23/08: the sentence described
    a future already past and a present already dead.
    """
    files = {
        "kid":             "prompt_kid.md",
        "elder":           "prompt_elder.md",
        "oracle_open":     "prompt_oracle_open.md",
        "oracle_close":    "prompt_oracle_close.md",
        "oracle_training": "prompt_oracle_training.md",
        "consul":          "prompt_consul.md",
    }
    prompts = {}
    for role, fname in files.items():
        p = _ROOT / fname
        if p.exists():
            prompts[role] = p.read_text(encoding="utf-8").strip()
            logger.info(f"  Prompt loaded: {fname}")
        else:
            prompts[role] = ""
            logger.warning(f"  Prompt file missing: {fname} — role will have no system prompt")
    return prompts


def apply_grade(smug: TheSmuggler, grade: str) -> dict:
    """
    Runtime (or boot-time) grade switch for Kid + Elder + all 3 Oracle roles,
    together, atomically. Rewrites paid_chain to hold exactly the requested
    grade's model chain (1 or 2 models: primary + designated backup) —
    free_chain (the universal DeepSeek/Mistral fallback line) is untouched, it isn't
    part of the grade concept.

    Requires build_smuggler() to have already populated smug.k2_grade_catalog
    (a {"kid": {...}, "elder": {...}, "oracle": {...}} dict of
    {"premium": [model_ids], "standard": [model_ids]}).

    Raises ValueError for an unrecognized grade, or RuntimeError if the
    requested grade doesn't have a registered model for kid/elder/oracle —
    in either error case NOTHING is changed. Callers (build_smuggler() at
    boot, circle_dragon.py at runtime) decide what to do about a failed
    switch; this function's only job is "apply cleanly, or don't touch
    anything at all."

    Returns {role_name: {"from": [...], "to": [...]}} for the roles that
    actually changed — empty dict if the requested grade was already active
    everywhere (a safe no-op, not an error).
    """
    if grade not in ("premium", "standard"):
        raise ValueError(f"grade dev'essere 'premium' o 'standard', ricevuto: {grade!r}")

    catalog = getattr(smug, "k2_grade_catalog", None)
    if not catalog:
        raise RuntimeError(
            "smug.k2_grade_catalog non è popolato — build_smuggler() non è stato "
            "eseguito, o questo Smuggler non è stato costruito da questo modulo."
        )

    groups = {
        "kid":    ["kid"],
        "elder":  ["elder"],
        "oracle": list(_ORACLE_ROLE_NAMES),
    }

    # Pass 1 — resolve every group's target model_id and validate it's actually
    # registered. Nothing is mutated yet: if any single group can't satisfy the
    # requested grade, the whole switch is refused rather than leaving
    # kid/elder/oracle on mismatched grades.
    targets: dict[str, list] = {}
    missing: list[str] = []
    for group in groups:
        chain = (catalog.get(group) or {}).get(grade) or []
        if isinstance(chain, str):                      # retro-compat: singolo model_id
            chain = [chain]
        chain = [m for m in chain if m and m in smug.models]
        if not chain:
            missing.append(group)
        else:
            targets[group] = chain
    if missing:
        raise RuntimeError(
            f"Grade '{grade}' NON applicato — nessun modello registrato per: {', '.join(missing)} "
            f"(chiave API mancante o {missing[0].upper()}_{grade.upper()}_MODEL non impostato in "
            f".env.k2models). Nessuna modifica fatta — lo switch è tutto-o-niente."
        )

    # Pass 2 — everything resolved and validated, apply for real.
    changed: dict = {}
    for group, role_names in groups.items():
        target_chain = targets[group]
        for role_name in role_names:
            cfg = smug.roles.get(role_name)
            if cfg is None:
                continue
            old_chain = list(cfg.paid_chain)
            if old_chain == target_chain:
                continue  # already on this grade — no-op for this role
            cfg.paid_chain = list(target_chain)
            changed[role_name] = {"from": old_chain, "to": list(target_chain)}

    smug.k2_grade_active = grade
    return changed


def _pick_boot_grade(role_label: str, requested: str, grades: dict) -> str:
    """
    Best-effort grade resolution for a SINGLE role at boot time, used only to
    pick a non-crashing provisional paid_chain before all three figures are
    registered (apply_grade() below immediately overwrites this with the
    real, atomic, all-three-together decision). Never raises — falls through
    premium → standard, and returns "" only if neither slot has a model
    (the caller's own RuntimeError for a totally unconfigured role still
    applies on top of this).
    """
    if grades.get(requested):
        return requested
    for g in ("premium", "standard"):
        if grades.get(g):
            return g
    return ""


# Provider infra — auth + endpoint. NOT a catalog of who is in use today: the
# twin of K1 (`smuggler_setup._PROVIDER_INFRA`) carries the same set
# MINUS `anthropic`, which is K2 only (24/09, D8 of the recruited project: K1
# speaks only the OpenAI-compatible transport, and Anthropic comes back empty there).
# 20/08: `cohere` was missing — the CONSUL_PROVIDER of .env.k2models — and `groq`
# (DA_FARE item N-env). `google` is the env's convenient alias for `gemini`, and lives
# only here.
_PROVIDER_URLS = {
    "deepseek":   "https://api.deepseek.com",
    "mistral":    "https://api.mistral.ai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "openai":     "https://api.openai.com/v1",
    "gemini":     "https://generativelanguage.googleapis.com/v1beta/openai/",
    "google":     "https://generativelanguage.googleapis.com/v1beta/openai/",
    "dashscope":  "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
    "anthropic":  "https://api.anthropic.com/v1/",
    "cohere":     "https://api.cohere.ai/compatibility/v1",
    "groq":       "https://api.groq.com/openai/v1",
}


def _grade_endpoint(slot: str, url_envs: tuple, provider_envs: tuple,
                    default_provider: str, obbligatorio: bool = False) -> tuple:
    """
    Provider and URL of one of the six grade slots (Kid/Elder/Oracle, premium and
    standard). Returns (provider, url); url == "" means a slot to skip.

    24/09 — DA_FARE 158c (recruited project, delivery 0-B). Before, the default URL
    was that of the FIGURE (`KID_PREMIUM_BASE_URL` -> OpenAI, Oracle ->
    Anthropic...) whatever `_PROVIDER` was: changing provider without
    `_BASE_URL` sent the new provider's key to the old URL. It is the
    class of N-env, which on 20/08 fixed `_resolve_extra_slot` and the
    Consul but not these six. Now it does as they do: the default URL is that of the
    PROVIDER, and a `_BASE_URL` in the env always wins.
    The provider is deduced from the URL only if the URL is WRITTEN in the env; otherwise it is
    the figure's — before, Kid and Oracle premium deduced it from the figure's
    default URL, that is from themselves.
    Provider out of the map and no URL: each slot keeps the severity it has for
    the missing key — an optional slot skips and says so, a mandatory one
    (Elder and Oracle premium) stops K2 with the reason.
    """
    url = next((u for u in (_e(n) for n in url_envs) if u), "")
    provider = next((p for p in (_e(n) for n in provider_envs) if p), "")
    if not provider:
        provider = _detect_provider(url) if url else default_provider
    provider = provider.lower()
    if provider == "google":
        provider = "gemini"   # alias comodo nell'env
    url = url or _PROVIDER_URLS.get(provider, "")
    if not url:
        motivo = (f"Slot {slot}: provider '{provider}' is not in _PROVIDER_URLS "
                  f"and {slot}_BASE_URL is not set")
        if obbligatorio:
            raise RuntimeError(f"{motivo} — K2 cannot start without this slot. "
                               f"Add the provider to the map, or the URL to the env.")
        logger.warning(f"  {motivo} — slot skipped. Add the provider to the map, "
                       f"or the URL to the env.")
    return provider, url


def _slot_provider(prefix: str, default_provider: str = "") -> tuple:
    """The provider an extra slot `{PREFIX}_*` names: (as written in the env, as the registry knows it).
    "google" is a convenient alias in the env; the adapter, the key pool and the key's name are gemini's.

    One place on purpose (20/12, dafare 276): `_resolve_extra_slot()` reads the slot's key under this name, and
    the line that says the Consul is not registered names the same key. Before, that line listed the keys of the
    DEFAULT fallback line (DeepSeek, Mistral) whatever the env had put there."""
    provider = (_e(f"{prefix}_PROVIDER", default_provider) or "openrouter").lower()
    return provider, ("gemini" if provider == "google" else provider)


def _slot_key_name(prefix: str, default_provider: str = "") -> str:
    """The name of the provider key that would register the extra slot `{PREFIX}_*`, or "" when no key
    would: a provider outside _PROVIDER_URLS with no `{PREFIX}_BASE_URL` is skipped whatever key is there
    (_resolve_extra_slot says so on its own line), and naming its key would send the reader to add a
    key that registers nothing (20/12, dafare 276, second round)."""
    provider, provider_key = _slot_provider(prefix, default_provider)
    if not (_e(f"{prefix}_BASE_URL") or _PROVIDER_URLS.get(provider)):
        return ""
    return provider_key.upper() + "_API_KEY"


def _resolve_extra_slot(smug, add_key_once, prefix: str, deepseek_key: str,
                        default_model: str = "", default_provider: str = "",
                        rate_in: str = "0.5", rate_out: str = "1.5",
                        righe_default: tuple = ()):
    """
    Reads a generic slot {PREFIX}_MODEL/_PROVIDER/_BASE_URL(+_API_KEY,
    _RATE_IN/_RATE_OUT) from .env.k2models, registers the model and the key,
    and returns the model_id — or None if the slot is not set / has no key.
    Used for the grade BACKUPs and for the universal fallback line of the Circle:
    ALL the fallbacks live in the env, never in the code.
    """
    from circle_smuggler import ModelSpec
    model = _e(f"{prefix}_MODEL", default_model)
    if not model:
        return None
    provider, provider_key = _slot_provider(prefix, default_provider)
    # 20/08 — DA_FARE item N-env. Before: `.get(provider, _PROVIDER_URLS["openrouter"])`,
    # that is a provider out of the map ended up on OpenRouter's URL IN SILENCE,
    # taking along the key of another provider. Now it skips and says so, like
    # K1's twin at `smuggler_setup.py:180-183`. An explicit `_BASE_URL`
    # in the env always wins: with that, nothing changes.
    _url_default = _PROVIDER_URLS.get(provider)
    url = _e(f"{prefix}_BASE_URL", _url_default or "")
    if not url:
        logger.warning(f"  Slot {prefix}: provider '{provider}' non e' in _PROVIDER_URLS "
                       f"e non c'e' {prefix}_BASE_URL — slot saltato. Aggiungi il "
                       f"provider alla mappa, o l'URL nell'env.")
        return None
    key = (
        _e(f"{prefix}_API_KEY")
        or _e(f"{provider_key.upper()}_API_KEY")
        or (deepseek_key if provider_key == "deepseek" else "")
    )
    if not key:
        logger.warning(f"  Slot {prefix}: modello '{model}' impostato ma nessuna chiave "
                       f"({provider_key.upper()}_API_KEY) — saltato.")
        return None
    # Registration ALWAYS captured: register_model now disambiguates on its own
    # the same model_id on different providers ('{id}#{provider}') and returns the
    # right registry key to put in the chain. The old guard
    # `not in smug.models` silently reused the spec of the first provider.
    reg_key = smug.register_model(ModelSpec(
        model_id = model,
        provider = provider_key,
        base_url = url,
        rates    = {"input":  float(_e(f"{prefix}_RATE_IN",  rate_in)),
                    "output": float(_e(f"{prefix}_RATE_OUT", rate_out))},
        **_slot_reasoning(prefix, f"Slot {prefix}"),
    ))
    # ⚠ `righe_default`: `default_model` is not always a constant in the code —
    # often it is itself an ENV LINE (the Consul's backup falls back on
    # CONSUL_OPENROUTER_MODEL). Stopping at `{prefix}_MODEL` would give `None` on a
    # line that exists and could have been named: honest, but needlessly mute, and
    # downstream a change order would stay unresolved for nothing.
    smug.declare_slot(reg_key, _slot_usato(f"{prefix}_MODEL", *righe_default))
    add_key_once(provider_key, key)
    return reg_key


def build_smuggler() -> TheSmuggler:
    """
    Build and return a configured Smuggler instance for Kingdom 2.
    Called by circle_dragon.py during build().
    """
    smug    = TheSmuggler()
    prompts = _load_prompts()

    # Dedup guard: the same physical key can legitimately end up requested for
    # two different roles under the same provider (e.g. ANTHROPIC_API_KEY used
    # by both Oracle and Consul once Oracle moves to Anthropic too). Re-adding
    # an identical (provider, key) pair to the governor would just duplicate
    # it in the round-robin pool — harmless but wasteful and confusing in logs.
    _added_keys: set[tuple[str, str]] = set()

    def _add_key_once(provider: str, key: str):
        if not key:
            return
        sig = (provider, key)
        if sig in _added_keys:
            return
        smug.governor.add_keys(provider, [{"key": key}])
        _added_keys.add(sig)

    k2_grade = _e("K2_GRADE", "premium").strip().lower()
    if k2_grade not in ("premium", "standard"):
        logger.warning(f"  K2_GRADE={k2_grade!r} non riconosciuto — uso 'premium'")
        k2_grade = "premium"

    deepseek_key = _e("DEEPSEEK_API_KEY")   # fetched early: universal fallback, used by every role
    # deepseek-chat/-reasoner: aliases RETIRED since 24/07/2026 15:59 UTC —
    # default migrated to deepseek-v4-flash. 21/09: that name is legacy, served
    # and billed as V4.1-Flash -> the price is _DS_FLASH_IN/_OUT (see below).
    deepseek_std_model = _e("DEEPSEEK_STD_MODEL", "deepseek-v4-flash")

    # ── KID — OpenAI GPT (fast, adversarial) ──────────────────────────────────
    kid_grades: dict[str, Optional[str]] = {"premium": None, "standard": None}
    kid_free_chain = []

    # PREMIUM slot — falls back to the legacy KID_MODEL/_BASE_URL if the new
    # catalog names aren't set, so an old .env.k2models keeps working as-is.
    kid_premium_model    = _e("KID_PREMIUM_MODEL", _e("KID_MODEL", "gpt-4o-mini"))
    # Provider and prices from the env as for the Oracle — before they were hardcoded
    # ("openai", 0.15/0.60): KID_PREMIUM_PROVIDER was ignored and a gpt-4o
    # set up via env was accounted at gpt-4o-mini prices (~16x less
    # on the output) toward Alchemist and budget.
    kid_premium_provider, kid_premium_url = _grade_endpoint(
        "KID_PREMIUM", ("KID_PREMIUM_BASE_URL", "KID_BASE_URL"),
        ("KID_PREMIUM_PROVIDER",), "openai")
    kid_premium_key = (_e("KID_PREMIUM_API_KEY")
                       or _e(f"{kid_premium_provider.upper()}_API_KEY"))
    if kid_premium_key and kid_premium_model and kid_premium_url:
        _reg = smug.register_model(ModelSpec(
            model_id = kid_premium_model,
            provider = kid_premium_provider,
            base_url = kid_premium_url,
            rates    = {"input":  float(_e("KID_PREMIUM_RATE_IN",  "0.15")),
                        "output": float(_e("KID_PREMIUM_RATE_OUT", "0.60"))},
            **_slot_reasoning("KID_PREMIUM", "Kid premium slot"),
        ))
        _add_key_once(kid_premium_provider, kid_premium_key)
        smug.declare_slot(_reg, _slot_usato("KID_PREMIUM_MODEL", "KID_MODEL"))
        kid_grades["premium"] = _reg
        logger.info(f"  Kid premium slot: {kid_premium_model} ({kid_premium_provider})")
    elif kid_premium_model and kid_premium_url:
        # 19/12 (dafare 271): this slot was skipped without a word. Every other
        # slot that has a model and no key says so; the rule is "an empty key
        # makes the slot skip, and the start declares it".
        logger.warning(f"  Kid premium model set ({kid_premium_model}) but no key found — skipped.")

    # STANDARD slot — falls back to the legacy KID_FALLBACK_* trio.
    kid_standard_model    = _e("KID_STANDARD_MODEL",    _e("KID_FALLBACK_MODEL", ""))
    kid_standard_provider, kid_standard_url = _grade_endpoint(
        "KID_STANDARD", ("KID_STANDARD_BASE_URL", "KID_FALLBACK_BASE_URL"),
        ("KID_STANDARD_PROVIDER", "KID_FALLBACK_PROVIDER"), "deepseek")
    if kid_standard_model and kid_standard_url:
        kid_standard_key = (
            _e("KID_STANDARD_API_KEY") or _e("KID_FALLBACK_API_KEY")
            or _e(f"{kid_standard_provider.upper()}_API_KEY")   # e.g. OPENROUTER_API_KEY
            or (deepseek_key if kid_standard_provider == "deepseek" else None)
        )
        if kid_standard_key:
            _reg = smug.register_model(ModelSpec(
                model_id = kid_standard_model,
                provider = kid_standard_provider,
                base_url = kid_standard_url,
                rates    = {
                    "input":  float(_e("KID_STANDARD_RATE_IN",  _e("KID_FALLBACK_RATE_IN",  _DS_FLASH_IN))),
                    "output": float(_e("KID_STANDARD_RATE_OUT", _e("KID_FALLBACK_RATE_OUT", _DS_FLASH_OUT))),
                },
                **_slot_reasoning("KID_STANDARD", "Kid standard slot"),
            ))
            _add_key_once(kid_standard_provider, kid_standard_key)
            smug.declare_slot(_reg, _slot_usato("KID_STANDARD_MODEL", "KID_FALLBACK_MODEL"))
            kid_grades["standard"] = _reg
            verify_tag = " — NEEDS LIVE VERIFICATION before trusting it in rotation" \
                         if kid_standard_provider == "openrouter" else ""
            logger.info(f"  Kid standard slot: {kid_standard_model} ({kid_standard_provider}){verify_tag}")
        else:
            logger.warning(f"  Kid standard model set ({kid_standard_model}) but no key found — skipped.")

    # NOTE: Groq's free llama-3.3-70b-versatile used to be wired in here. Removed
    # this session — confirmed it belongs to K1's Commander figure, not K2. Was
    # only ever here for test convenience. GROQ_API_KEY is no longer read by Kid.

    # 05/10 — DA_FARE 145, cleanup decided by the King. Here `deepseek_std_model` was
    # registered ALWAYS (with the DeepSeek key), and a second time for Elder
    # further below: leftovers from when it was the inline fallback of Kid and Elder and the
    # fallback of the Consul without a key. Today those places are held by the universal fallback line
    # of the Circle (CIRCLE_FALLBACK_*, which registers its own model and its own
    # key), and with the real env no chain used it: it was registered and outside
    # all the chains, the orphan of `test_breaker_e_identita` [4]. Only one
    # consumer remains: the Consul with the dedicated key but without CONSUL_MODEL,
    # which now registers this model itself, at the Flash price (further below).

    kid_boot_grade = _pick_boot_grade("Kid", k2_grade, kid_grades)
    if not kid_boot_grade:
        raise RuntimeError("Kid needs OPENAI_API_KEY (premium) or a configured standard slot + key")

    smug.register_role(
        name          = "kid",
        free_chain    = kid_free_chain,
        paid_chain    = [kid_grades[kid_boot_grade]],   # provisional — apply_grade() below finalizes it
        budget        = float(_e("KID_BUDGET_USD", "5.0")),
        system_prompt = prompts["kid"],
    )

    # ── ELDER — Gemini Pro by default (large context, research-capable) ───────
    # NOTE: Gemini Flash is banned in K2 (reserved for K1 only, per instruction).
    # 19/12 (the King, dafare 270): the start used to stop here without
    # GEMINI_API_KEY, whatever provider the Elder's slots named. Since 24/09 the
    # premium slot takes the key of ITS OWN provider (below), so this check only
    # forced a Google key on an Elder that does not use Google. The slot without
    # its key still stops the start, a few lines down, and names the right key.

    elder_grades: dict[str, Optional[str]] = {"premium": None, "standard": None}
    elder_free_chain = []

    elder_premium_model = _e("ELDER_PREMIUM_MODEL", _e("ELDER_MODEL", "gemini-2.5-pro"))
    elder_premium_provider, elder_premium_url = _grade_endpoint(
        "ELDER_PREMIUM", ("ELDER_PREMIUM_BASE_URL", "ELDER_BASE_URL"),
        ("ELDER_PREMIUM_PROVIDER",), "gemini", obbligatorio=True)
    # 24/09 (DA_FARE 158c) — here there was also `or gemini_key`: with a provider
    # that is not Gemini, the Gemini key went off to another one's URL. For
    # Gemini it was not needed: it is the same GEMINI_API_KEY that the line below reads
    # by provider name.
    elder_premium_key = (_e("ELDER_PREMIUM_API_KEY")
                         or _e(f"{elder_premium_provider.upper()}_API_KEY"))
    if not elder_premium_key:
        raise RuntimeError(f"Elder premium needs ELDER_PREMIUM_API_KEY or "
                           f"{elder_premium_provider.upper()}_API_KEY")
    # reasoning_headroom: tokens that this model can burn THINKING before
    # writing. Needed because `max_tokens` on OpenAI-compat endpoints limits
    # reasoning + writing together, while the whole Kingdom assumes that this
    # number is "how much the model can WRITE" (circle.py states it
    # verbatim, deriving from it also the cap of the Super's seed).
    #
    # DEFAULT 0, and it is not laziness: it is the only honest value. Measured twice
    # on gemini-2.5-pro with a budget of 2048, the reasoning cost 2045
    # tokens both times — that is, the model consumes ALL that you
    # give it, which says how much you gave it and not how much it needs. From that data
    # a "right" margin cannot be derived, and inventing it would be the patch that
    # this fix avoids. With 0 the value on the wire stays identical to before
    # for every model, and token starvation is solved by the adaptive retry
    # in acomplete(), which does not need to know the number in advance.
    #
    # WHEN TO DECLARE IT: the retry works but costs — the starved call
    # has already been paid for. If the Alchemist's ledger shows
    # recurring "reasoning-starved" on this slot, that is the moment to
    # put a margin here and stop paying twice. The number to
    # put is then MEASURED (the reasoning tokens seen in the ledger),
    # not chosen.
    # 📏 05/10 — D15 of the plancia: THAT MOMENT HAS COME. The first six calls
    # out of six "reasoning-starved" or "truncated" (2045 tokens thought out of 2048), the
    # retry at 4096 always succeeded: 40-44% of the cost of a premium
    # circle was the wasted call. The King (05/10) chose the two levers
    # together, both in the env: the measured margin
    # (`ELDER_PREMIUM_REASONING_HEADROOM`) and a CAP on the reasoning
    # (`ELDER_PREMIUM_EXTRA_BODY_JSON={"reasoning_effort": "low"}`: for Gemini
    # 2.5 it is worth a budget of 1024 tokens; on the Pro the reasoning cannot be switched off).
    _elder_premium_extra = _extra_body_slot("ELDER_PREMIUM_EXTRA_BODY_JSON")
    _reg = smug.register_model(ModelSpec(
        model_id = elder_premium_model,
        provider = elder_premium_provider,
        base_url = elder_premium_url,
        rates    = {"input":  float(_e("ELDER_PREMIUM_RATE_IN",  "1.25")),
                    "output": float(_e("ELDER_PREMIUM_RATE_OUT", "5.0"))},
        extra_body = _elder_premium_extra,
        reasoning_headroom = int(_e("ELDER_PREMIUM_REASONING_HEADROOM",
                                    _e("SMUG_REASONING_HEADROOM", "0"))),
    ))
    if _elder_premium_extra:
        logger.info(f"  Elder premium slot: extra_body {_elder_premium_extra}")
    _add_key_once(elder_premium_provider, elder_premium_key)
    smug.declare_slot(_reg, _slot_usato("ELDER_PREMIUM_MODEL", "ELDER_MODEL"))
    elder_grades["premium"] = _reg
    logger.info(f"  Elder premium slot: {elder_premium_model} ({elder_premium_provider}) — Flash NOT used in K2")

    elder_standard_model    = _e("ELDER_STANDARD_MODEL",    _e("ELDER_FALLBACK_MODEL", ""))
    elder_standard_provider, elder_standard_url = _grade_endpoint(
        "ELDER_STANDARD", ("ELDER_STANDARD_BASE_URL", "ELDER_FALLBACK_BASE_URL"),
        ("ELDER_STANDARD_PROVIDER", "ELDER_FALLBACK_PROVIDER"), "deepseek")
    if elder_standard_model and elder_standard_url:
        elder_standard_key = (
            _e("ELDER_STANDARD_API_KEY") or _e("ELDER_FALLBACK_API_KEY")
            or _e(f"{elder_standard_provider.upper()}_API_KEY")   # e.g. OPENROUTER_API_KEY
            or (deepseek_key if elder_standard_provider == "deepseek" else None)
        )
        if elder_standard_key:
            _reg = smug.register_model(ModelSpec(
                model_id = elder_standard_model,
                provider = elder_standard_provider,
                base_url = elder_standard_url,
                rates    = {
                    "input":  float(_e("ELDER_STANDARD_RATE_IN",  _e("ELDER_FALLBACK_RATE_IN",  _DS_FLASH_IN))),
                    "output": float(_e("ELDER_STANDARD_RATE_OUT", _e("ELDER_FALLBACK_RATE_OUT", _DS_FLASH_OUT))),
                },
                **_slot_reasoning("ELDER_STANDARD", "Elder standard slot"),
            ))
            _add_key_once(elder_standard_provider, elder_standard_key)
            smug.declare_slot(_reg, _slot_usato("ELDER_STANDARD_MODEL", "ELDER_FALLBACK_MODEL"))
            elder_grades["standard"] = _reg
            verify_tag = " — NEEDS LIVE VERIFICATION before trusting it in rotation" \
                         if elder_standard_provider == "openrouter" else ""
            logger.info(f"  Elder standard slot: {elder_standard_model} ({elder_standard_provider}){verify_tag}")
        else:
            logger.warning(f"  Elder standard model set ({elder_standard_model}) but no key found — skipped.")

    # Elder's fallback is no longer inline DeepSeek: it comes from the universal
    # fallback line of the Circle (assigned at the end of the function, alternated with
    # Kid so the two debaters never fall on the SAME model).
    # (05/10: here there was the second registration of `deepseek_std_model`, removed
    # with the first — see above, DA_FARE 145.)

    elder_boot_grade = _pick_boot_grade("Elder", k2_grade, elder_grades)
    if not elder_boot_grade:
        raise RuntimeError("Elder needs at least the premium (Gemini) slot configured")

    smug.register_role(
        name          = "elder",
        free_chain    = elder_free_chain,
        paid_chain    = [elder_grades[elder_boot_grade]],   # provisional — apply_grade() finalizes it
        budget        = float(_e("ELDER_BUDGET_USD", "10.0")),
        system_prompt = prompts["elder"],
    )

    # ── ELDER_MUSE — same Gemini Pro model, capped thinking budget ────────────
    # Muse feeds Elder long raw corpora (up to MUSE_BATCH sessions at once).
    # Gemini 2.5 Pro's extended thinking can silently consume the entire
    # max_tokens budget on long/complex prompts, leaving visible content
    # empty (observed live: finish_reason="length", completion_tokens=0).
    # Flash would fix this but is banned in K2 — instead: register the SAME
    # model under a second internal key with a capped thinking_budget via
    # extra_body, so reasoning can no longer starve the actual output.
    #
    # INTENTIONALLY NOT part of the grade switch — always the premium Gemini
    # model regardless of Elder's active grade. See module docstring for why
    # (the thinking_budget extra_body shape is Gemini-specific; pointing this
    # at a standard-tier non-Gemini model would silently no-op the cap).
    #
    # CAVEAT: the exact extra_body shape for Gemini's OpenAI-compat thinking
    # cap is a best-effort guess, NOT verified live from here. If it doesn't
    # take effect, override MUSE_ELDER_EXTRA_BODY_JSON with the correct shape
    # for your SDK/API version — no code change needed.
    # muse.py already auto-detects this role by name (muse.py:_elder_call) —
    # registering it here is the only change needed to activate it.
    import json as _json
    muse_thinking_budget = int(_e("MUSE_ELDER_THINKING_BUDGET", "2048"))
    muse_extra_body_raw  = _e("MUSE_ELDER_EXTRA_BODY_JSON", "")
    try:
        muse_extra_body = (
            _json.loads(muse_extra_body_raw) if muse_extra_body_raw else
            {"extra_body": {"google": {"thinking_config": {"thinking_budget": muse_thinking_budget}}}}
        )
    except Exception as e:
        logger.warning(f"  MUSE_ELDER_EXTRA_BODY_JSON invalid ({e}) — using default thinking cap")
        muse_extra_body = {"extra_body": {"google": {"thinking_config": {"thinking_budget": muse_thinking_budget}}}}

    # 19/12 (the King, dafare 270): this slot said provider="gemini" whatever the
    # Elder's premium provider was. With an Elder on another provider the alias
    # pointed at that provider's URL and model but looked for the Gemini key, and
    # sent Google's thinking cap to an API that does not know it. Now it follows
    # the Elder's premium slot: same provider, same key, same rates. The default
    # thinking cap is Google's shape, so it is sent to Gemini only; a
    # MUSE_ELDER_EXTRA_BODY_JSON written in the env is sent as it is, to anyone.
    if elder_premium_provider != "gemini" and not muse_extra_body_raw:
        muse_extra_body = None
    _reg_muse = smug.register_model(ModelSpec(
        model_id     = "gemini-2.5-pro-muse",     # internal alias, distinct from plain "elder"
        api_model_id = elder_premium_model,        # real API model — always Elder's PREMIUM slot, on purpose
        provider     = elder_premium_provider,
        base_url     = elder_premium_url,
        rates        = {"input":  float(_e("ELDER_PREMIUM_RATE_IN",  "1.25")),
                        "output": float(_e("ELDER_PREMIUM_RATE_OUT", "5.0"))},
        extra_body   = muse_extra_body,
    ))
    # The synthetic alias `gemini-2.5-pro-muse` points with `api_model_id` to the
    # SAME physical model as Elder premium, so the env line that governs it is
    # Elder's. It must be declared on THIS registry_key and the one of
    # `elder` is not enough: under K2_GRADE=standard `elder` moves to the standard model and
    # stops touching this (provider, model) pair — at that point
    # `elder_muse` is its only line in `chains()`, and without a declaration
    # it would stay `slot=None`. Under `premium` the hole does not show: it is the
    # declaration of `elder` that covers it by coincidence.
    smug.declare_slot(_reg_muse, _slot_usato("ELDER_PREMIUM_MODEL", "ELDER_MODEL"))

    smug.register_role(
        name          = "elder_muse",
        free_chain    = elder_free_chain,     # same DeepSeek fallback as Elder
        paid_chain    = ["gemini-2.5-pro-muse"],
        budget        = float(_e("SCRIBE_BUDGET_USD", "5.0")),
        system_prompt = prompts["elder"],
    )
    logger.info(f"  Elder_muse: {elder_premium_model} ({elder_premium_provider}, "
                + (f"thinking_budget≈{muse_thinking_budget}" if muse_extra_body else "no thinking cap")
                + ", fixed premium, not grade-switched) — verify live")

    # ── ORACLE — Anthropic primary, DeepSeek standard/fallback ─────────────────
    oracle_grades: dict[str, Optional[str]] = {"premium": None, "standard": None}

    oracle_premium_model = _e("ORACLE_PREMIUM_MODEL", _e("ORACLE_MODEL", "claude-sonnet-4-6"))
    oracle_premium_provider, oracle_premium_url = _grade_endpoint(
        "ORACLE_PREMIUM", ("ORACLE_PREMIUM_BASE_URL", "ORACLE_BASE_URL"),
        ("ORACLE_PREMIUM_PROVIDER",), "anthropic", obbligatorio=True)
    # 24/09 (DA_FARE 158c) — before `ORACLE_API_KEY or ANTHROPIC_API_KEY` whatever
    # the provider was: on an Oracle moved elsewhere the Anthropic key was sent.
    # ORACLE_API_KEY is the historical alias of the Anthropic key, and counts
    # only there.
    oracle_premium_key   = ((_e("ORACLE_API_KEY") if oracle_premium_provider == "anthropic" else "")
                            or _e(f"{oracle_premium_provider.upper()}_API_KEY"))

    if not oracle_premium_key:
        raise RuntimeError(
            f"Oracle needs {oracle_premium_provider.upper()}_API_KEY for the premium slot "
            f"(ORACLE_API_KEY also works when the provider is anthropic). "
            "Set DEEPSEEK_API_KEY for the standard slot / fallback."
        )

    _reg = smug.register_model(ModelSpec(
        model_id = oracle_premium_model,
        provider = oracle_premium_provider,
        base_url = oracle_premium_url,
        rates    = {"input":  float(_e("ORACLE_PREMIUM_RATE_IN",  "3.0")),
                    "output": float(_e("ORACLE_PREMIUM_RATE_OUT", "15.0"))},
        **_slot_reasoning("ORACLE_PREMIUM", "Oracle premium slot"),
    ))
    _add_key_once(oracle_premium_provider, oracle_premium_key)
    smug.declare_slot(_reg, _slot_usato("ORACLE_PREMIUM_MODEL", "ORACLE_MODEL"))
    oracle_grades["premium"] = _reg
    logger.info(f"  Oracle premium slot: {oracle_premium_model} ({oracle_premium_provider})")

    # Default migrated: deepseek-reasoner is an alias RETIRED since 24/07/2026
    # (it already mapped onto the thinking mode of v4-flash). For the "real
    # pro" tier explicitly set deepseek-v4-pro in .env.k2models.
    oracle_standard_model    = _e("ORACLE_STANDARD_MODEL",    _e("ORACLE_FALLBACK_MODEL",    "deepseek-v4-flash"))
    oracle_standard_provider, oracle_standard_url = _grade_endpoint(
        "ORACLE_STANDARD", ("ORACLE_STANDARD_BASE_URL", "ORACLE_FALLBACK_BASE_URL"),
        ("ORACLE_STANDARD_PROVIDER", "ORACLE_FALLBACK_PROVIDER"), "deepseek")
    oracle_standard_key = (
        _e("ORACLE_STANDARD_API_KEY") or _e("ORACLE_FALLBACK_API_KEY")
        or _e(f"{oracle_standard_provider.upper()}_API_KEY")   # e.g. DEEPSEEK_API_KEY
        or (deepseek_key if oracle_standard_provider == "deepseek" else None)
    )
    oracle_free_chain = []
    if oracle_standard_key and oracle_standard_url:
        # D27 (11/10, plancia) — the two levers of D15, given to this slot too.
        # 📏 Live, 10/10 22:53: the circle `k1_tower` in standard, `deepseek-v4-pro`
        # burned 2048 tokens reasoning and 0 written, then 4096 in the retry, and the
        # verdict came from the reserve. Margin (`ORACLE_STANDARD_REASONING_HEADROOM`)
        # and provider parameters (`ORACLE_STANDARD_EXTRA_BODY_JSON`) live in the env,
        # as for the Elder premium; without the lines the slot stays as before.
        _oracle_standard_extra = _extra_body_slot("ORACLE_STANDARD_EXTRA_BODY_JSON")
        _reg = smug.register_model(ModelSpec(
            model_id = oracle_standard_model,
            provider = oracle_standard_provider,
            base_url = oracle_standard_url,
            rates    = {
                "input":  float(_e("ORACLE_STANDARD_RATE_IN",  _e("ORACLE_FALLBACK_RATE_IN",  _DS_FLASH_IN))),
                "output": float(_e("ORACLE_STANDARD_RATE_OUT", _e("ORACLE_FALLBACK_RATE_OUT", _DS_FLASH_OUT))),
            },
            extra_body = _oracle_standard_extra,
            reasoning_headroom = int(_e("ORACLE_STANDARD_REASONING_HEADROOM",
                                        _e("SMUG_REASONING_HEADROOM", "0"))),
        ))
        if _oracle_standard_extra:
            logger.info(f"  Oracle standard slot: extra_body {_oracle_standard_extra}")
        _add_key_once(oracle_standard_provider, oracle_standard_key)
        smug.declare_slot(_reg, _slot_usato("ORACLE_STANDARD_MODEL", "ORACLE_FALLBACK_MODEL"))
        oracle_grades["standard"] = _reg
        oracle_free_chain = [_reg]   # standard-tier model doubles as Oracle's free_chain safety net
        logger.info(f"  Oracle standard slot: {oracle_standard_model} ({oracle_standard_provider})")
    elif oracle_standard_model and oracle_standard_url:
        # 19/12 (dafare 271): the twin of the Kid's premium slot, silent too.
        logger.warning(f"  Oracle standard model set ({oracle_standard_model}) but no key found — skipped.")

    oracle_budget = float(_e("ORACLE_BUDGET_USD", "10.0"))
    oracle_boot_grade = _pick_boot_grade("Oracle", k2_grade, oracle_grades)
    if not oracle_boot_grade:
        raise RuntimeError("Oracle needs at least the premium (Anthropic) slot configured")

    for role_name, prompt_key in [
        ("oracle_open",     "oracle_open"),
        ("oracle_close",    "oracle_close"),
        ("oracle_training", "oracle_training"),
    ]:
        smug.register_role(
            name          = role_name,
            free_chain    = oracle_free_chain,
            paid_chain    = [oracle_grades[oracle_boot_grade]],   # provisional — apply_grade() finalizes it
            budget        = oracle_budget,
            system_prompt = prompts[prompt_key],
        )

    # ── GRADE RESOLUTION — Kid + Elder + Oracle, atomically, together ─────────
    # Every role above was registered with a provisional (per-role best-effort)
    # paid_chain just so register_role() had something valid to hold. This is
    # the ONE real decision: reuse apply_grade() itself, so boot-time and
    # runtime switching share the exact same atomic all-or-nothing logic and
    # can never quietly drift apart into two different code paths.
    # Every grade is a CHAIN of 1-2 models: primary + designated backup
    # (fixed point of the models plan: "2 selected" per grade).
    #   {FIGURA}_{GRADE}_BACKUP_MODEL/_PROVIDER/_BASE_URL in .env.k2models.
    # Default of the PREMIUM_BACKUP: the standard model of the same figure
    # (the promise the env comments had been making for a while — now it is true).
    # The STANDARD_BACKUP has no default: empty until you name it.
    def _grade_chains(figure: str, grades: dict) -> dict:
        out: dict = {}
        for g in ("premium", "standard"):
            chain = [grades[g]] if grades.get(g) else []
            extra = _resolve_extra_slot(smug, _add_key_once,
                                        f"{figure}_{g.upper()}_BACKUP", deepseek_key)
            if extra and extra not in chain:
                chain.append(extra)
            elif g == "premium" and grades.get("standard") and grades["standard"] not in chain:
                chain.append(grades["standard"])
            out[g] = chain
        return out

    smug.k2_grade_catalog = {
        "kid":    _grade_chains("KID",    kid_grades),
        "elder":  _grade_chains("ELDER",  elder_grades),
        "oracle": _grade_chains("ORACLE", oracle_grades),
    }
    # role name -> catalog group, for acomplete()'s per-call grade_override
    # (Task 3: per-box grade pin). Derived from _ORACLE_ROLE_NAMES — the same
    # constant apply_grade() above already uses — so registration, the global
    # grade switch, and a single pinned call can never drift apart on which
    # role names belong to "oracle". circle_smuggler.py's core stays generic
    # (it only ever does a dict lookup); zero K2-specific role names are
    # hardcoded there.
    smug.k2_grade_role_group = {"kid": "kid", "elder": "elder"}
    smug.k2_grade_role_group.update({name: "oracle" for name in _ORACLE_ROLE_NAMES})
    try:
        apply_grade(smug, k2_grade)
        logger.info(f"  ⚙️  K2 grade active: {k2_grade}")
    except RuntimeError as e:
        logger.warning(f"  K2_GRADE='{k2_grade}' not fully available at boot ({e}) — falling back to 'premium'")
        apply_grade(smug, "premium")   # if even premium can't satisfy all three, this raises for real
        logger.info("  ⚙️  K2 grade active: premium (boot fallback)")

    # ── UNIVERSAL FALLBACK LINE OF THE CIRCLE — PRO line, all in .env.k2models ──
    # Two independent fallback lines behind EVERY figure of the Circle (Kid/Elder/Oracle/
    # elder_muse): by default DeepSeek Reasoner (direct) and Mistral Large
    # (direct, La Plateforme). Rules of the plan:
    #   • out of the code: models/providers/urls all in env, only defaults here;
    #   • "1 gets in, not both": with the cap SMUG_MAX_ATTEMPTS=3 and 2 models
    #     assigned per grade, a request touches at most ONE fallback — the
    #     second exists only as a reserve if the first is in circuit-breaker;
    #   • ALTERNATION: Kid receives [A, B], Elder receives [B, A] — if both
    #     debaters fall back at the same moment, two DIFFERENT models still
    #     speak, never the same model answering itself.
    #     The oracle_* roles alternate in pairs for the same reason.
    # Default line A migrated to v4-flash (the reasoner alias, retired on
    # 24/07/2026, mapped onto the thinking of v4-flash anyway). If you want the
    # real high tier on the line: CIRCLE_FALLBACK_1_MODEL=deepseek-v4-pro.
    fb_a = _resolve_extra_slot(smug, _add_key_once, "CIRCLE_FALLBACK_1", deepseek_key,
                               default_model="deepseek-v4-flash", default_provider="deepseek",
                               rate_in=_DS_FLASH_IN, rate_out=_DS_FLASH_OUT)
    fb_b = _resolve_extra_slot(smug, _add_key_once, "CIRCLE_FALLBACK_2", deepseek_key,
                               default_model="mistral-large-latest", default_provider="mistral",
                               rate_in="0.50", rate_out="1.50")
    net_ab = [m for m in (fb_a, fb_b) if m]
    net_ba = [m for m in (fb_b, fb_a) if m]
    if not net_ab:
        logger.warning("  ⚠️  Nessuna rete universale del Cerchio disponibile "
                       "(né DeepSeek né Mistral hanno chiave) — le figure restano "
                       "senza fallback condiviso.")
    else:
        alternation = {
            "kid":             net_ab,
            "elder":           net_ba,
            "elder_muse":      net_ba,
            "oracle_open":     net_ab,
            "oracle_close":    net_ba,
            "oracle_training": net_ba,
        }
        for role_name, net in alternation.items():
            cfg = smug.roles.get(role_name)
            if cfg is None:
                continue
            merged = list(cfg.free_chain)
            persi = []
            for m in net:
                if m in cfg.paid_chain:
                    persi.append(f"{m} (e' gia' fra gli assegnati del grade di avvio)")
                elif m in merged:
                    persi.append(f"{m} (e' gia' una riserva del ruolo)")
                else:
                    merged.append(m)
            cfg.free_chain = merged
            # ── The real chain, said out loud at start ───────────────────
            # Same warning as maid.py (block 7) and smuggler_setup (K1):
            # a link of the fallback line that coincides with a tier of the figure does NOT
            # add anything — the per-call dedup of acomplete() would
            # remove it anyway, but in silence, and a chain shorter
            # than planned must not be discovered from a failure log. It is the
            # live case today in env (CIRCLE_FALLBACK_1 == ORACLE_STANDARD).
            # It holds for the START grade: a change of K2_GRADE afterwards can
            # create or dissolve the coincidence — there the per-call
            # dedup keeps covering; this warning is the starting truth.
            # Warning, not error: fewer tiers can be a choice.
            # D21 (10/10, plancia): here `paid_chain + merged` was printed
            # as it was. For the oracle_* the role's reserve IS their standard,
            # already among the assigned: the line said "4 tiers" with a duplicate,
            # and the real chain has 3. Now it is that of `acomplete`, dedup included.
            if persi:
                _vera = list(dict.fromkeys(cfg.paid_chain + merged))
                logger.warning(
                    f"  ⚠️  '{role_name}': catena da {len(_vera)} tier invece di "
                    f"{len(_vera) + len(persi)}: {_vera}. Scartati "
                    f"dalla rete del Cerchio: {'; '.join(persi)}.")
        logger.info(f"  🕸️  Rete universale del Cerchio: A={fb_a or '—'} | B={fb_b or '—'} "
                    f"(alternata Kid↔Elder e tra gli oracle_*)")

    # ── CONSUL — fast assistant: narration, compression, briefing, rerank ─────
    # Anthropic is reserved for Oracle only (explicit decision — don't let
    # Consul silently share ORACLE_API_KEY/ANTHROPIC_API_KEY; that would burn
    # the same $5 credit meant for testing Oracle's premium tier). Consul's
    # premium here defaults to DeepSeek Chat. If you ever want Consul on
    # Anthropic too, give it its OWN separate CONSUL_API_KEY explicitly —
    # never inherited from ANTHROPIC_API_KEY.
    # NOT part of the grade switch — untouched by K2_GRADE / apply_grade(),
    # per explicit instruction this session.
    consul_model    = _e("CONSUL_MODEL", deepseek_std_model)
    consul_key      = _e("CONSUL_API_KEY")   # dedicated only — NOT ANTHROPIC_API_KEY
    # 20/08 — DA_FARE item N-env. The full reasoning is there and in the
    # note of the day; here the fact and its consequence.
    # BEFORE: `_e("CONSUL_BASE_URL", "https://api.deepseek.com")` — a literal,
    # that is the Consul's primary did not go through _PROVIDER_URLS at all. With
    # CONSUL_PROVIDER=cohere and CONSUL_BASE_URL removed from the env, the Cohere key
    # went off to api.deepseek.com.
    # NOW, three cases and no other:
    #   provider declared and in the map  -> URL from the map
    #   provider NOT declared             -> DeepSeek Chat, the historical default
    #                                       declared in the comment above
    #   provider declared OUT of the map  -> no guessing: the primary is NOT
    #                                       registered, as _resolve_extra_slot does
    # An explicit `CONSUL_BASE_URL` always wins over all three.
    consul_provider = (_e("CONSUL_PROVIDER") or "").lower()
    _consul_url_default = (_PROVIDER_URLS.get(consul_provider) if consul_provider
                           else "https://api.deepseek.com")
    consul_url = _e("CONSUL_BASE_URL", _consul_url_default or "")
    if not consul_provider:
        consul_provider = _detect_provider(consul_url)
    consul_paid_chain = []
    consul_free_chain = []

    # 30/08 — DA_FARE item 115, option (2). The Consul's primary has ONE SINGLE
    # place where it is decided, and every case comes out with ONE line only.
    # BEFORE there were two points 20 lines apart: above an `if consul_key
    # and not consul_url` that warned "PRIMARIO NON REGISTRATO", and below an
    # `elif deepseek_key` that registered the primary all the same, on DeepSeek.
    # 📏 Reproduced by running build_smuggler(), not by rereading: with CONSUL_API_KEY
    # set, CONSUL_PROVIDER outside _PROVIDER_URLS and no
    # CONSUL_BASE_URL, the two lines came out in a row, the second contradicting the
    # first. The comment of 20/08 said it had removed the continuation
    # on the DeepSeek URL: it had moved it into the `elif` branch, not removed it.
    if consul_key and consul_url:
        # Explicit dedicated key given — use whatever CONSUL_MODEL/_PROVIDER/_URL says.
        # 05/10 (DA_FARE 145): without CONSUL_MODEL the model is `deepseek_std_model`,
        # which used to arrive already registered at the Flash price. Now the Consul
        # registers it, and the price default stays Flash instead of the generic 1.00/5.00;
        # the declared line is the one that gave the value
        # (bench `test_wiring_slots` [3bis]).
        _consul_ds_default = not _e("CONSUL_MODEL") and consul_provider == "deepseek"
        if consul_model not in smug.models:
            smug.register_model(ModelSpec(
                model_id = consul_model,
                provider = consul_provider,
                base_url = consul_url,
                rates    = {
                    "input":  float(_e("CONSUL_RATE_IN",  _DS_FLASH_IN  if _consul_ds_default else "1.00")),
                    "output": float(_e("CONSUL_RATE_OUT", _DS_FLASH_OUT if _consul_ds_default else "5.00")),
                },
                **_slot_reasoning("CONSUL", "Consul primary"),
            ))
        _add_key_once(consul_provider, consul_key)
        consul_paid_chain.append(consul_model)
        smug.declare_slot(consul_model, _slot_usato("CONSUL_MODEL", "DEEPSEEK_STD_MODEL"))
        logger.info(f"  Consul primary: {consul_model} ({consul_provider})")
    else:
        # The primary SKIPS, as `_resolve_extra_slot` does for every other slot
        # (`:311-315`). It does not leave the Consul without models: below there are the
        # BACKUP chosen in the env, the universal fallback line of the Circle and, as the last
        # fallback line, the Kid's free_chain. Losing a tier and saying so costs less than
        # guessing which endpoint to send a provider's key to.
        # ⚠️ The two reasons are NOT the same thing and the line tells them apart: a
        # missing key is added, a key that is there but has nowhere
        # to go is CONFIGURED. The old text said "no dedicated key"
        # even when the key was there, set and unusable.
        if consul_key:
            _motivo = (f"CONSUL_API_KEY c'e' ma e' inutilizzabile — provider "
                       f"'{consul_provider}' non e' in _PROVIDER_URLS e non c'e' "
                       f"CONSUL_BASE_URL. Aggiungi il provider alla mappa, o l'URL "
                       f"nell'env")
        else:
            _motivo = ("nessuna CONSUL_API_KEY dedicata (ANTHROPIC_API_KEY non "
                       "viene letta qui di proposito, v. commento sopra)")
        logger.warning(
            f"  ⚠️  Consul: PRIMARIO NON REGISTRATO — {_motivo}. "
            f"La catena parte dal BACKUP e prosegue sulla rete del Cerchio: "
            f"un tier in meno, dichiarato qui e non scoperto a valle.")

    # ── SECOND ASSIGNED slot of the Consul — CHOSEN by you, like every class ────
    # This is the difference between backup and fallback line: on the line the model is
    # fixed for everyone; on the BACKUP YOU choose the model suited to the role
    # (the Consul needs RAG-friendly models for compression/rerank).
    # CONSUL_BACKUP_MODEL/_PROVIDER/_BASE_URL(+_API_KEY, _RATE_IN/_RATE_OUT)
    # in .env.k2models. Retro-compat: if not set, it uses the old
    # CONSUL_OPENROUTER_MODEL (default llama-3.3-70b via OpenRouter).
    _legacy_or_model = _e("CONSUL_OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct")
    consul_backup = _resolve_extra_slot(
        smug, _add_key_once, "CONSUL_BACKUP", deepseek_key,
        default_model=_legacy_or_model, default_provider="openrouter",
        rate_in=_e("OPENROUTER_RATE_IN", "0.13"), rate_out=_e("OPENROUTER_RATE_OUT", "0.39"),
        righe_default=("CONSUL_OPENROUTER_MODEL",))
    if consul_backup and consul_backup not in consul_paid_chain:
        consul_paid_chain.append(consul_backup)
        logger.info(f"  Consul backup (scelto): {consul_backup}")
    elif consul_backup:
        # 30/08 — item 115, fourth effect, the one that no line said.
        # This `not in` discarded the BACKUP **in silence**. 📏 Measured
        # by running, on the real env: with the fallback `elif deepseek_key` above,
        # `deepseek-v4-flash` ended up in the paid_chain, and CONSUL_BACKUP_MODEL —
        # which in the env IS deepseek-v4-flash — vanished without a word. The
        # lost tier was exactly the one chosen by the King, and the log did not say so.
        # Same form as the discards of the fallback line below: it is declared.
        logger.warning(
            f"  ⚠️  Consul: il BACKUP scelto ({consul_backup}) coincide con un "
            f"tier gia' in catena — un tier in meno, non due modelli. "
            f"Metti un modello diverso in CONSUL_BACKUP_MODEL.")

    # ── Universal fallback line of the Circle at the tail, order [A, B] ──────────
    # As for all: ONE gets in per request (cap at 3), the second
    # is the circuit breaker's reserve. And as for all, a link that
    # coincides with a tier of the Consul adds nothing: it is declared
    # (same warning as the figures above), not discovered afterwards.
    consul_persi = []
    for fb in net_ab:
        if fb in consul_paid_chain:
            consul_persi.append(f"{fb} (e' gia' fra gli assegnati del Consul)")
        elif fb in consul_free_chain:
            consul_persi.append(f"{fb} (e' gia' una riserva del Consul)")
        else:
            consul_free_chain.append(fb)
    if consul_persi:
        _tot = len(consul_paid_chain) + len(consul_free_chain)
        logger.warning(
            f"  ⚠️  'consul': catena da {_tot} tier invece di "
            f"{_tot + len(consul_persi)}: {consul_paid_chain + consul_free_chain}. "
            f"Scartati dalla rete del Cerchio: {'; '.join(consul_persi)}.")

    # NOTE: Groq's free llama-3.3-70b-versatile used to be an option here too.
    # Removed for the same reason as Kid's — Groq belongs to K1's Commander, not
    # K2. If you want it back specifically for Consul, say so explicitly; for
    # now GROQ_API_KEY is not read anywhere in K2.

    if not consul_paid_chain and not consul_free_chain and kid_free_chain:
        # Absolute last resort — no dedicated Consul config at all. Reuse Kid's
        # free_chain so Consul is never silently absent just because nothing
        # above matched (e.g. DEEPSEEK_API_KEY unset).
        consul_free_chain = list(kid_free_chain)
        logger.info(f"  Consul: no dedicated key — reusing Kid's free_chain ({consul_free_chain[0]})")

    consul_registered = bool(consul_paid_chain or consul_free_chain)
    if consul_registered:
        smug.register_role(
            name          = "consul",
            paid_chain    = consul_paid_chain,
            free_chain    = consul_free_chain,
            budget        = float(_e("CONSUL_BUDGET_USD", "3.0")),
            system_prompt = prompts["consul"],
        )
    else:
        # 20/12 (dafare 276): the keys named here are the ones of the slots AS CONFIGURED. The Consul also runs
        # on the shared fallback line (`net_ab` above), whatever provider the env put there: with the line on
        # Gemini and no key, this said "DEEPSEEK_API_KEY, MISTRAL_API_KEY" and never GEMINI_API_KEY. The three
        # default providers are the ones of the three `_resolve_extra_slot` calls above; the bench
        # (`test_slot_saltato_dichiarato` [4]) holds that every key named registers the Consul, by default and
        # with the slots moved.
        _backup_key = _slot_key_name("CONSUL_BACKUP", "openrouter") or "none: its provider has no URL"
        _line_keys = ", ".join(dict.fromkeys(
            _k for _k in (_slot_key_name(_p, _d) for _p, _d in (("CIRCLE_FALLBACK_1", "deepseek"),
                                                                 ("CIRCLE_FALLBACK_2", "mistral"))) if _k))
        logger.warning(
            "  Consul NOT registered — no usable key found (CONSUL_API_KEY, "
            "CONSUL_BACKUP_API_KEY, the key of the backup's provider "
            f"({_backup_key}), and the keys of the shared fallback line "
            f"({_line_keys or 'none: its providers have no URL'}, "
            "or a CIRCLE_FALLBACK_1_API_KEY / CIRCLE_FALLBACK_2_API_KEY of its own) "
            "all missing — the Consul's own slot deliberately does NOT fall back to ANTHROPIC_API_KEY, "
            "see the dedicated-key comment above). "
            "All Consul features (narration, compression, "
            "briefing, rerank) will be silently skipped — nothing breaks, "
            "but nothing is saved either."
        )

    # Last, after EVERY registration: it also covers the slots that will arrive
    # from a new branch without anyone remembering (see _DS_CACHE_READ).
    _prezza_cache_deepseek(smug)

    total_roles = len(smug.roles) if hasattr(smug, "roles") else "?"
    logger.info(
        f"✅ Circle Smuggler ready — 4 figures (Elder/Kid/Oracle/Consul), "
        f"{total_roles} roles registered, grade={smug.k2_grade_active} "
        f"(Consul={'active' if consul_registered else 'MISSING'})"
    )
    return smug


def _detect_provider(url: str) -> str:
    # ⚠️ THE ORDER OF THE BRANCHES IS THE FUNCTION. Almost all these endpoints are
    # OpenAI-compatible and carry "openai" INSIDE the path: the generic branch goes
    # last, the specific domains first. 📏 20/08: "openai" was tested
    # BEFORE "googleapis", and
    #   https://generativelanguage.googleapis.com/v1beta/openai/
    # contains both -> it returned "openai" instead of "gemini". Same for
    # https://api.groq.com/openai/v1. Latent, not active: the callers
    # (`_grade_endpoint` for the six grade slots, since 24/09; the Consul) have
    # their own explicit _PROVIDER in the env today, and this function is reached
    # only if it is missing — and, since 24/09, only if the URL is written in the env.
    # But ELDER_PREMIUM_PROVIDER=google shows that that form is in use.
    u = url.lower()
    if "anthropic"  in u: return "anthropic"
    if "deepseek"   in u: return "deepseek"
    if "googleapis" in u: return "gemini"
    if "cohere"     in u: return "cohere"
    if "openrouter" in u: return "openrouter"
    if "groq"       in u: return "groq"
    if "mistral"    in u: return "mistral"
    if "dashscope"  in u: return "dashscope"
    if "openai"     in u: return "openai"
    return "openai"

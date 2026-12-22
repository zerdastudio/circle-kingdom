# elder_memory.py — v3 FINAL
# Self-audit clean: all critical/serious/minor issues resolved.
#
# EMBEDDING: Gemini gemini-embedding-2 SDK | OpenAI text-embedding-3-large fallback | 1024 dims (MRL)
#   — replaces local nomic model (incompatible with weak PC)
#   — RETRIEVAL_DOCUMENT for storage, RETRIEVAL_QUERY for retrieval
#   — supports batch embedding (up to 100 texts per API call)
#
# CONCURRENCY: single-thread ThreadPoolExecutor for ALL DB ops
#   — async write lock prevents write contention at the event-loop layer
#   — executor serialises reads + writes on one thread → no cursor corruption
#
# MEMORY LIFECYCLE: QUARANTINE → ACTIVE → CORE (strict step-ladder)
#   — junk can never skip ACTIVE and reach CORE
#   — CORE confidence only increases, never bleeds down
#   — supersedes chain: nothing ever deleted, full audit trail

import os
import sqlite3
import sqlite_vec
import time
import struct
import asyncio
import logging
import threading
import concurrent.futures
from enum import Enum

logger = logging.getLogger("Kingdom2.ElderMemory")


def _env_float(nome: str, default: float) -> float:
    """
    A malformed value must not prevent the import: it is logged and the
    default is used. At import time there is no upstream fail-open that can
    remedy it — an external audit found that a comma in place of a
    period (the most natural mistake in a project written in Italian)
    made the import of ELDER_MEMORY fail, and with it muse.py/circle.py.
    """
    grezzo = os.environ.get(nome)
    if grezzo is None:
        return default
    try:
        return float(grezzo.strip().replace(",", "."))   # the comma is the expected error
    except ValueError:
        logger.warning(f"{nome}={grezzo!r} non e' un numero: uso {default}")
        return default


def _env_int(nome: str, default: int) -> int:
    """Twin of _env_float for integers."""
    grezzo = os.environ.get(nome)
    if grezzo is None:
        return default
    try:
        return int(grezzo.strip())
    except ValueError:
        logger.warning(f"{nome}={grezzo!r} non e' un intero: uso {default}")
        return default


# ── CONSTANTS ─────────────────────────────────────────────────────────────────

EMBEDDING_DIM                      = _env_int("EMBED_DIMS", 1024)  # 1024: MRL truncation (best for RAG, 66% lighter than 3072)
EMBED_DIMS    = EMBEDDING_DIM  # 1024 = optimal: lighter storage, same RAG quality as 3072
VALIDATION_CONFIDENCE_THRESHOLD    = 0.65
VALIDATION_CONFIRMATION_THRESHOLD  = 2
CORE_CONFIRMATION_THRESHOLD        = 5

# The metric, declared ONCE. Schema, migration and bench read it from
# here: if it changes, it changes in one place only.
#
# WHY IT IS WRITTEN. Without `distance_metric=` sqlite-vec uses its default,
# which is L2 — not cosine. Measured: two orthogonal unit vectors gave
# distance 1.414214 (square root of 2), not 1.0. Three consequences, all silent:
#   1. MAX_RELEVANT_DISTANCE=0.65 on L2 demands cosine similarity >= 0.7887.
#      It is not a relevance filter, it is a near-duplicate filter: almost
#      nothing passed it, and so the Consul's rerank never started because
#      the candidates were always <= top_n.
#   2. build_injection_block showed the Elder `relevance: 1 - distance`, which
#      on L2 goes NEGATIVE. Measured -0.34 on the best candidate.
#   3. On L2 the length of the vector matters as much as the direction: a pattern
#      perfectly aligned with the query but of norm 5 ended up BEHIND an
#      orthogonal one. With cosine it goes back to distance 0.000000.
# The migration is free: the embeddings are already in wisdom_patterns, no
# API is called again. See _migrate_vec_wisdom.
VEC_DISTANCE_METRIC                = "cosine"

# Minimum KNN window. It is NOT a cap: retrieve() uses
# max(top_k, OVERFETCH_K). Before, k was fixed at this value, so asking for
# top_k=100 silently returned 50 rows. Measured on sqlite-vec v0.1.9:
# k=300 returns 300 rows — the limit was only this constant.
OVERFETCH_K                        = 50

# WARNING — the meaning of this number CHANGED with the metric.
# On L2 it demanded cosine >= 0.7887. On cosine it demands cosine >= 0.35, which is
# what the author had in mind: the historical comment ("0.65=OpenAI |
# 0.45=Gemini") makes sense only as a COSINE threshold. It is not a new number, it is
# the original intent holding again.
# IT IS NOT YET TUNED ON THE CORPUS. It is derived from the percentiles of the real DB with
# diagnosi_memoria.py, not chosen by hand.
MAX_RELEVANT_DISTANCE              = _env_float("EMBED_MAX_DISTANCE", 0.65)
# WARNING (found by an external audit, verified): when the metric was
# L2 this threshold and the six below (retrieve_broad, the three of muse.py, the two
# of hermit.py) were all tuned for that metric. The switch to
# cosine changed their MEANING — not the value — on every one of them:
#   L2  0.25 (near-identical)   -> cosine 0.969  now -> cosine 0.75
#   L2  0.45 (MERGE boundary)   -> cosine 0.899  now -> cosine 0.55
#   L2  0.55                    -> cosine 0.849  now -> cosine 0.45
#   L2  0.65 (MAX_RELEVANT)     -> cosine 0.789  now -> cosine 0.35
#   L2  0.70 (dedup window)     -> cosine 0.755  now -> cosine 0.30
# I did not choose new numbers: it would be one hand-carved exactly the same
# as the one that caused the problem. The VALUES stay those of today
# (operating behavior unchanged) until you run diagnosi_memoria.py
# on the real DB and read the percentiles of the cosine distance — that is the
# place to derive the new numbers from, not this comment.
RETRIEVE_BROAD_DEFAULT_DISTANCE     = _env_float("RETRIEVE_BROAD_MAX_DISTANCE", 0.70)


# ── ENUMS ─────────────────────────────────────────────────────────────────────

class EpistemicStatus(str, Enum):
    QUARANTINE = "QUARANTINE"   # auto-generated, unvalidated
    ACTIVE     = "ACTIVE"       # confirmed by 2+ sessions at ≥0.65
    DEPRECATED = "DEPRECATED"   # superseded — kept for audit trail
    CORE       = "CORE"         # confirmed 5+ times — asymptotic lock-in


class Domain(str, Enum):
    # RETIRED on 09/08: two domains. No box
    # admitted them in memory_domains (neither the seed nor a real box), so they were
    # dead on READ: _infer_domain picked them on generic words
    # and the box gate
    # collapsed the query onto CROSS_DOMAIN — a dead domain that stole the
    # query from a live one, silently. The King will put in more suitable ones.
    #
    # ROWS ALREADY WRITTEN: the retirement does NOT delete or break them. The only two
    # string-to-enum conversions (muse._detect_domain, hermit) are
    # already protected by ValueError -> CROSS_DOMAIN, so nothing raises. A
    # row with a retired domain_tag stays PARKED: invisible to
    # retrieve() (no query will ask for that domain anymore) and still visible
    # to retrieve_broad() (the Muse's context and dedup). The count is printed by
    # diagnosi_memoria.py, which flags the domains outside the enum. They are recoverable
    # with an UPDATE the day the right domain is born — flattening them onto
    # cross_domain now, instead, would throw away the only information that says
    # WHERE they will have to be put back.
    CIRCLE_STRATEGY = "circle_strategy"
    CODE_PATTERNS   = "code_patterns"
    BUSINESS        = "business"
    CROSS_DOMAIN    = "cross_domain"   # always retrieved regardless of query domain


# ── SCHEMA ─────────────────────────────────────────────────────────────────────

SCHEMA_SQL = f"""
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
-- Serve a trg_wisdom_delete: SQLite fa scattare i trigger di DELETE causati
-- da una REPLACE solo con i trigger ricorsivi accesi. Senza questa riga il
-- trigger esiste ma su 'INSERT OR REPLACE' non parte, ed e' proprio il caso
-- che deve coprire. Nessun rischio di ricorsione: i tre trigger agiscono su
-- vec_wisdom, che di trigger non ne ha.
PRAGMA recursive_triggers = ON;

CREATE TABLE IF NOT EXISTS wisdom_patterns (
    id                  TEXT PRIMARY KEY,
    pattern_text        TEXT NOT NULL,
    domain_tag          TEXT NOT NULL,
    epistemic_status    TEXT DEFAULT 'QUARANTINE',
    confidence_score    REAL DEFAULT 0.3,
    confirmation_count  INTEGER DEFAULT 1,
    certified_for_ai    INTEGER DEFAULT 0,
    supersedes_id       TEXT,
    source_session_id   TEXT,
    created_at          TEXT DEFAULT (datetime('now')),
    last_validated_at   TEXT DEFAULT (datetime('now')),
    embedding           BLOB NOT NULL,
    -- IL TIMBRO. Quale modello ha prodotto QUESTO vettore, e a quante
    -- dimensioni. Senza queste due colonne un cambio di modello non e'
    -- ne' verificabile ne' riprendibile: modelli diversi sono spazi
    -- ESTRANEI, non scale diverse, e la catena di ripiego
    -- (Gemini -> Cohere -> OpenAI) scatta in silenzio a ogni eccezione.
    -- Senza il timbro un DB misto non e' nemmeno diagnosticabile: non sai
    -- quali righe sono da rifare.
    -- NULL = sconosciuto, ed e' la verita' per ogni riga scritta prima di
    -- questa colonna. Non si tira a indovinare: un timbro che mente e'
    -- peggio di un timbro assente.
    embed_model         TEXT,
    embed_dims          INTEGER,
    FOREIGN KEY (supersedes_id) REFERENCES wisdom_patterns(id)
) STRICT;

-- domain_tag / epistemic_status sono colonne METADATA (nessun '+'), non
-- ausiliarie. La differenza non e' cosmetica: le ausiliarie sqlite-vec le
-- restituisce ma NON le filtra, quindi il filtro finiva DOPO il taglio a k
-- e la finestra veniva spesa su righe che poi si buttavano (QUARANTINE,
-- DEPRECATED, altri domini). Con le metadata il filtro entra dentro la KNN:
-- i 50 posti vanno solo a righe eleggibili. Vedi _migrate_vec_wisdom.
CREATE VIRTUAL TABLE IF NOT EXISTS vec_wisdom USING vec0(
    id TEXT PRIMARY KEY,
    embedding float[{EMBEDDING_DIM}] distance_metric={VEC_DISTANCE_METRIC},
    domain_tag TEXT,
    epistemic_status TEXT
);

-- Virtual tables prefer DELETE+INSERT over UPDATE for index consistency
CREATE TRIGGER IF NOT EXISTS trg_wisdom_insert
AFTER INSERT ON wisdom_patterns BEGIN
    INSERT INTO vec_wisdom(id, embedding, domain_tag, epistemic_status)
    VALUES (new.id, new.embedding, new.domain_tag, new.epistemic_status);
END;

CREATE TRIGGER IF NOT EXISTS trg_wisdom_update
AFTER UPDATE ON wisdom_patterns BEGIN
    DELETE FROM vec_wisdom WHERE id = old.id;
    INSERT INTO vec_wisdom(id, embedding, domain_tag, epistemic_status)
    VALUES (new.id, new.embedding, new.domain_tag, new.epistemic_status);
END;

-- Mancava, ed e' il gemello dei due sopra. Senza, 'INSERT OR REPLACE' in
-- add_pattern (che e' delete+insert, non un update) lasciava viva la riga
-- vecchia in vec_wisdom e la nuova sbatteva contro la PRIMARY KEY: un
-- add_pattern su un id gia' esistente SOLLEVA invece di sostituire, al
-- contrario di quello che promette il suo stesso SQL. Stessa riga risolve
-- anche i vettori orfani se un domani qualcuno potera' wisdom_patterns.
CREATE TRIGGER IF NOT EXISTS trg_wisdom_delete
AFTER DELETE ON wisdom_patterns BEGIN
    DELETE FROM vec_wisdom WHERE id = old.id;
END;
"""


# ── EMBEDDINGS — Gemini API, no local model ────────────────────────────────────

# ── Embeddings — Gemini (multi-model) with OpenAI + Cohere fallback ───────────
# If Gemini fails → OpenAI text-embedding-3-large. If that also fails (or
# EMBED_PROVIDER=cohere is forced) → Cohere embed-v4.0. All three truncated to
# EMBEDDING_DIM (1024) via each provider's native dimensionality control, so
# vectors stay comparable in the same sqlite-vec table regardless of provider.
# Set EMBED_PROVIDER=openai|cohere in .env.kingdom2 to force one, skipping Gemini.
# Set GEMINI_EMBEDDING_MODEL=gemini-embedding-001 to pin the legacy Gemini model.
#
# GEMINI SDK MIGRATION (google-generativeai → google-genai). The old
# package is deprecated by its own author and is not used elsewhere in the
# project (grep -rl over the whole repo: only this file). The new client is
# `google.genai`, already installed and INSPECTED — not just read about in the docs:
#   - genai.Client(api_key=...) and client.models.embed_content(model=, contents=,
#     config=) are the REAL signatures, taken from inspect.signature() on the
#     installed package, not from a copied example.
#   - The model NO LONGER wants the "models/" prefix: that rule belonged to the
#     old SDK. Both Gemini models use the bare name, verified
#     both by reading the official examples and in the `if not
#     self._api_client.vertexai: ... return self._embed_content(model=model,
#     ...)` branch of the installed source — no rewriting of the name in between.
#   - gemini-embedding-2 NO LONGER accepts task_type (confirmed by the official
#     embeddings page, not by a third-party blog): the instruction goes in the
#     text with the EXACT documented prefix ("task: search result | query: "
#     for queries, "title: {t} | text: " for documents) — not a
#     made-up dash, which would have produced silently worse embeddings.
#   - THE BUG THAT NOBODY HAD SEEN: gemini-embedding-2 aggregates several inputs into
#     ONE SINGLE vector if they are not already separate Contents. Verified by reading
#     `t_contents` in the installed source: consecutive strings are
#     merged into a single UserContent with several Parts, not returned as
#     distinct Contents. The old _embed_gemini_batch_sync passed
#     raw `content=texts` — with -2 it would have fused every batch of patterns into an
#     averaged vector, silently. The fix (one Content per text, verified
#     line by line in the branching of embed_content) is below.
#
# WHAT REMAINS TO BE VERIFIED FOR REAL (not executable here: this sandbox has no
# network access to googleapis.com/api.cohere.com, so no live call is
# possible with or without a key):
#   - the real values returned by a real call (only the signatures and the
#     construction of the request were inspected, not the output);
#   - that the order of `result.embeddings` mirrors the order of the Contents in
#     input for a batch of -2 (assumed from the official examples, not proven
#     live);
#   - the Cohere/OpenAI functions below: not touched in this round, same
#     warning as before.

def _gemini_model_id() -> str:
    """The name of the Gemini model, resolved in ONE place: both the
    call and the stamp use it, so they cannot diverge.

    Default gemini-embedding-2 (no longer 001): GA since 22 April 2026,
    verified. No "models/" prefix — that rule belonged to the
    old SDK (google-generativeai) and does not apply to google-genai."""
    return os.environ.get("GEMINI_EMBEDDING_MODEL", "gemini-embedding-2")


def _is_gemini2(model: str) -> bool:
    """gemini-embedding-2 and gemini-embedding-001 want different call shapes
    (text prefix vs native task_type; Content-per-item vs raw
    list). A single point decides which of the two applies."""
    return "gemini-embedding-2" in model


def _gemini2_query_prefix(text: str) -> str:
    """Query format for the search/retrieval case (asymmetric).
    Verified on the official embeddings page, table 'Retrieval use
    cases': 'task: search result | query: {content}'. The project uses only
    search/retrieval (never question-answering, fact-checking, code-retrieval),
    so 'search result' is the only prefix that is really needed."""
    return f"task: search result | query: {text}"


def _gemini2_document_prefix(text: str, title: "str | None" = None) -> str:
    """Document format for the asymmetric case: 'title: {title} | text:
    {content}', 'title: none' if missing. The Elder's patterns have no
    title of their own in the schema, so it is always 'none' — it is not a random
    default, it is the only value the data allows."""
    return f"title: {title or 'none'} | text: {text}"


def _openai_model_id() -> str:
    return os.environ.get("OPENAI_EMBEDDING_MODEL", "text-embedding-3-large")


def _cohere_model_id() -> str:
    return os.environ.get("COHERE_EMBED_MODEL", "embed-v4.0")


class _Stamped(list):
    """A vector that carries along WHO produced it.

    It is a `list` for all purposes: serialize_f32, len(), iteration and every
    existing consumer work identically. The extra attribute travels with the
    value, so the stamp cannot come unstuck from the vector it describes.

    WHY THIS WAY and not a module variable: get_embedding runs inside
    asyncio.to_thread and several calls can overlap. A global
    "last model used" would be a race, that is a stamp that sometimes
    lies — and in this project a field that can lie is worse than an
    absent field.

    WHY NOT an extra parameter: test_k2_offline replaces
    get_embedding with a fake taking two arguments. Adding a kwargs
    would force touching a green bench. This way the fake stays valid and
    its vectors come out without a stamp — which is the truth: no model
    produced them.
    """
    __slots__ = ("embed_model",)


def _mark(vector, model_id: str) -> _Stamped:
    """Attaches the stamp to a vector. Called by the provider that produced it,
    so the name in the stamp and the model actually queried are the same
    line of code — even when a fallback answered."""
    v = _Stamped(vector)
    v.embed_model = model_id
    return v


def _stamp_of(vector) -> "str | None":
    """The stamp of a vector, or None if it has none (fake/patched embedder)."""
    m = getattr(vector, "embed_model", None)
    return m if isinstance(m, str) and m else None


def _embed_gemini_sync(text: str, task_type: str = "RETRIEVAL_DOCUMENT") -> list[float]:
    """Single-text embedding via google-genai (the unified SDK, not the
    deprecated google-generativeai). Signatures verified with inspect.signature()
    of the installed package — see the comment block above.

    gemini-embedding-2: task_type is NOT sent (the field is ignored by the
    backend for this model — confirmed by the official page, not by
    assumption); the instruction goes into the text with the exact prefix.
    gemini-embedding-001: behavior unchanged, native task_type."""
    from google import genai
    from google.genai import types

    model  = _gemini_model_id()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    if _is_gemini2(model):
        prompt = (_gemini2_query_prefix(text) if task_type == "RETRIEVAL_QUERY"
                  else _gemini2_document_prefix(text))
        config = types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIM)
    else:
        prompt = text
        config = types.EmbedContentConfig(
            task_type=task_type, output_dimensionality=EMBEDDING_DIM)

    result = client.models.embed_content(model=model, contents=prompt, config=config)
    return _mark(result.embeddings[0].values, f"gemini:{model}")


def _embed_gemini_batch_sync(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """Batch embedding via google-genai — a single HTTP call for the whole
    batch, one embedding per text in output.

    THE POINT THAT MATTERED: for gemini-embedding-2, passing `contents=texts`
    (a list of raw strings) does not return N embeddings — it returns ONE, averaged
    over the whole batch. Verified by reading `t_contents` in the
    SDK's installed source: consecutive strings are merged into a single
    Content with several Parts; only an ALREADY-built Content object arrives
    intact in the result. The remedy, therefore, is one Content per text — not
    an assumption, the same form that the official examples use to
    get separate embeddings.

    gemini-embedding-001 does not have this problem (it does not go through t_contents for
    that branch of the SDK's internal branching): the raw list stays,
    behavior identical to before."""
    from google import genai
    from google.genai import types

    model  = _gemini_model_id()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    if _is_gemini2(model):
        prep = (_gemini2_query_prefix if task_type == "RETRIEVAL_QUERY"
                else _gemini2_document_prefix)
        contents = [types.Content(parts=[types.Part.from_text(text=prep(t))])
                    for t in texts]
        config = types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIM)
    else:
        contents = texts
        config = types.EmbedContentConfig(
            task_type=task_type, output_dimensionality=EMBEDDING_DIM)

    result = client.models.embed_content(model=model, contents=contents, config=config)
    return [_mark(e.values, f"gemini:{model}") for e in result.embeddings]


def _embed_openai_sync(text: str) -> list[float]:
    """Fallback embedding via OpenAI text-embedding-3-large, truncated to EMBEDDING_DIM."""
    from openai import OpenAI
    client = OpenAI(api_key=os.environ["OPENAI_API_KEY"])
    resp = client.embeddings.create(
        model=_openai_model_id(),
        input=text,
        dimensions=EMBEDDING_DIM,
    )
    return _mark(resp.data[0].embedding, f"openai:{_openai_model_id()}")


_COHERE_VALID_DIMS = (256, 512, 1024, 1536)   # embed-v4 and later, from the installed docstring


_dims_avvisato = False


def _cohere_check_dims() -> None:
    """EMBED_DIMS=3072 (the natural choice for text-embedding-3-large) would
    make ONLY the Cohere tier fail with a 400, silently inside the fallback —
    reported by an external audit. It does not correct the value (it would change the
    dimensions compared with what is declared for the other providers): it warns
    and that is all, so the 400 (if it fires) is not the only clue.

    HOOKED in at the entry of the two Cohere fallbacks (a later audit: the
    function existed and no production path executed it — the only
    caller was the bench, which certified the function and not the wiring).

    Why here and not at module level: at module level it would warn
    on every import, even for someone who will never touch Cohere, and a warning that
    always appears is a warning that nobody reads anymore. Why once
    only: it is the convention that this file has already chosen for the
    mixed stamp (_timbro_misto_avvisato), not a third one invented here.
    """
    global _dims_avvisato
    if _dims_avvisato:
        return
    if EMBEDDING_DIM not in _COHERE_VALID_DIMS:
        _dims_avvisato = True
        logger.warning(
            f"EMBED_DIMS={EMBEDDING_DIM} non e' fra i valori validi per Cohere "
            f"embed-v4 {_COHERE_VALID_DIMS}: il ripiego su Cohere fallira' con "
            f"un 400 se mai scatta."
        )


def _embed_cohere_sync(text: str, task_type: str = "RETRIEVAL_DOCUMENT") -> list[float]:
    """Second fallback: Cohere embed-v4.0. input_type mirrors Gemini's task_type split.

    CORRECTED by an external audit, reproduced EXACTLY as described:
    two independent errors, both blocking, that made this fallback
    dead from birth.
      1. output_dimension exists ONLY on cohere.ClientV2, not on Client (v1)
         — verified with inspect.signature(): immediate TypeError, before
         any network.
      2. The field is called .float_ (alias="float" only in JSON
         deserialization, not readable by attribute) — AttributeError reproduced.
    Result before the fix: a forced EMBED_PROVIDER=cohere had NO
    fallback; with COHERE_API_KEY but without OPENAI_API_KEY the embedding failed
    completely even though a working fallback existed further down the chain.
    """
    _cohere_check_dims()
    import cohere
    co = cohere.ClientV2(api_key=os.environ["COHERE_API_KEY"])
    input_type = "search_query" if task_type == "RETRIEVAL_QUERY" else "search_document"
    resp = co.embed(
        texts=[text],
        model=_cohere_model_id(),
        input_type=input_type,
        embedding_types=["float"],
        output_dimension=EMBEDDING_DIM,
    )
    return _mark(resp.embeddings.float_[0], f"cohere:{_cohere_model_id()}")


def _embed_cohere_batch_sync(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """Batch counterpart — one API call for the whole list. Same fix as
    _embed_cohere_sync: ClientV2, .float_."""
    _cohere_check_dims()
    import cohere
    co = cohere.ClientV2(api_key=os.environ["COHERE_API_KEY"])
    input_type = "search_query" if task_type == "RETRIEVAL_QUERY" else "search_document"
    resp = co.embed(
        texts=texts,
        model=_cohere_model_id(),
        input_type=input_type,
        embedding_types=["float"],
        output_dimension=EMBEDDING_DIM,
    )
    return [_mark(v, f"cohere:{_cohere_model_id()}") for v in resp.embeddings.float_]


def _embed_sync(text: str, task_type: str = "RETRIEVAL_DOCUMENT") -> list[float]:
    """
    Router: calls the correct SDK function based on EMBED_PROVIDER.
      gemini (default) → _embed_gemini_sync (google-genai, gemini-embedding-2)
      openai           → _embed_openai_sync (text-embedding-3-large)
      cohere           → _embed_cohere_sync (embed-v4.0)
    Auto-fallback chain when provider="gemini" (default): Gemini → Cohere → OpenAI,
    each tier only tried if its API key is actually set.
    """
    provider = os.environ.get("EMBED_PROVIDER", "gemini").lower()

    if provider == "openai":
        return _embed_openai_sync(text)
    if provider == "cohere":
        return _embed_cohere_sync(text, task_type)

    try:
        return _embed_gemini_sync(text, task_type)
    except Exception as gemini_err:
        if os.environ.get("COHERE_API_KEY"):
            print(f"[EMBED] Gemini failed ({gemini_err!r}) — falling back to Cohere")
            try:
                return _embed_cohere_sync(text, task_type)
            except Exception as cohere_err:
                if os.environ.get("OPENAI_API_KEY"):
                    print(f"[EMBED] Cohere failed ({cohere_err!r}) — falling back to OpenAI")
                    return _embed_openai_sync(text)
                raise
        if os.environ.get("OPENAI_API_KEY"):
            print(f"[EMBED] Gemini failed ({gemini_err!r}) — falling back to OpenAI")
            return _embed_openai_sync(text)
        raise


def _embed_batch_sync(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """
    Router for batch embeddings.
      gemini → _embed_gemini_batch_sync (google-genai; Content/Part per text
               ONLY for gemini-embedding-2 — see the comment in the function)
      openai → sequential _embed_openai_sync calls
      cohere → _embed_cohere_batch_sync (one call)
    Auto-fallback chain when provider="gemini" (default): Gemini → Cohere → OpenAI.
    """
    provider = os.environ.get("EMBED_PROVIDER", "gemini").lower()
    if provider == "openai":
        return [_embed_openai_sync(t) for t in texts]
    if provider == "cohere":
        return _embed_cohere_batch_sync(texts, task_type)

    try:
        return _embed_gemini_batch_sync(texts, task_type)
    except Exception as gemini_err:
        if os.environ.get("COHERE_API_KEY"):
            print(f"[EMBED] Gemini batch failed ({gemini_err!r}) — falling back to Cohere")
            try:
                return _embed_cohere_batch_sync(texts, task_type)
            except Exception as cohere_err:
                if os.environ.get("OPENAI_API_KEY"):
                    print(f"[EMBED] Cohere batch failed ({cohere_err!r}) — falling back to OpenAI")
                    return [_embed_openai_sync(t) for t in texts]
                raise
        if os.environ.get("OPENAI_API_KEY"):
            print(f"[EMBED] Gemini batch failed ({gemini_err!r}) — falling back to OpenAI")
            return [_embed_openai_sync(t) for t in texts]
        raise


async def get_embedding(text: str, task_type: str = "RETRIEVAL_DOCUMENT") -> list[float]:
    """Async wrapper — never blocks the event loop."""
    return await asyncio.to_thread(_embed_sync, text, task_type)


async def get_embeddings_batch(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """
    Async batch wrapper (cheap: N texts = 1 API call when the provider
    supports it — see _embed_gemini_batch_sync for the aggregation fix
    on gemini-embedding-2).

    HONESTY, found by an external audit: this function and _embed_batch_sync
    have ZERO callers in the whole repo today (verified with grep on every
    .py). The docstring said "for Chronicle distillation" — false, the
    Chronicle does not use it. The aggregation fix remains correct as
    future protection for when/if a batch caller arrives, but
    the production impact today is nil, not "the most important bug".
    """
    return await asyncio.to_thread(_embed_batch_sync, texts, task_type)


def serialize_f32(vector: list[float]) -> bytes:
    return struct.pack(f"{len(vector)}f", *vector)


# ── FRONTMATTER STRIPPER ───────────────────────────────────────────────────────

def _extract_markdown_body(pattern_text: str) -> str:
    """
    Strip YAML frontmatter — return only the Markdown body.
    Used for: (a) embedding (avoid vector drift from metadata)
              (b) prompt injection (avoid context bloat)
    """
    text = pattern_text.strip()
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            body = parts[2].strip()
            if body:          # edge case: frontmatter with no body
                return body
    return text               # no frontmatter found — return as-is


# ── CORE CLASS ─────────────────────────────────────────────────────────────────

class WisdomMemory:
    """
    The Elder's persistent wisdom database.

    Concurrency model:
      - _db_executor: single-thread pool — ALL DB ops route here,
        preventing concurrent mutation of the shared connection object.
      - _write_lock: asyncio.Lock — serialises writes at event-loop layer,
        preventing two write coroutines from queuing simultaneously.
      - Reads do NOT acquire _write_lock — they queue behind writes
        naturally via the single-thread executor.

    Admin methods (manual_deprecate, manual_promote, get_quarantine_review,
    stats) are synchronous and bypass the executor. Call them ONLY when
    the async daemon is not running, or they risk connection collision —
    verified: sqlite3.InterfaceError under real contention (see deprecate()).
    If the caller runs in the same process as the daemon, use the
    async versions deprecate()/promote() instead of the two synchronous _manual_ ones.
    """

    def __init__(self, db_path: str = "elder_wisdom.db"):
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.enable_load_extension(True)
        sqlite_vec.load(self.conn)
        self.conn.enable_load_extension(False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA_SQL)
        self.conn.commit()
        # Order: first the columns (CREATE TABLE IF NOT EXISTS does not add them
        # to a table that already exists), then the vector index.
        self._migrate_stamp_columns()
        self._migrate_vec_wisdom()

        # Single-thread executor: ALL DB ops serialised on one thread.
        self._db_executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="elder_db"
        )
        # Async write lock: prevents concurrent write coroutines from
        # racing to queue on the executor simultaneously.
        self._write_lock = asyncio.Lock()

    def _migrate_stamp_columns(self) -> None:
        """Adds embed_model / embed_dims to a wisdom_patterns that lacks them.

        FREE and with no network. Idempotent. Never fatal.
        Pre-existing rows stay at NULL: we do not guess which
        model wrote them. NULL means "we do not know", and it is
        exactly what the future migration needs to recognize the
        rows to redo.
        """
        try:
            hanno = {r["name"] for r in
                     self.conn.execute("PRAGMA table_info(wisdom_patterns)")}
            manca = [(c, t) for c, t in (("embed_model", "TEXT"),
                                         ("embed_dims", "INTEGER"))
                     if c not in hanno]
            if not manca:
                return
            with self.conn:
                for col, tipo in manca:
                    self.conn.execute(
                        f"ALTER TABLE wisdom_patterns ADD COLUMN {col} {tipo}")
            senza = self.conn.execute(
                "SELECT COUNT(*) c FROM wisdom_patterns WHERE embed_model IS NULL"
            ).fetchone()["c"]
            print(f"[ELDER-MEMORY] timbro aggiunto ({', '.join(c for c, _ in manca)}). "
                  f"{senza} pattern senza timbro: sono quelli scritti prima, "
                  f"modello sconosciuto per costruzione.")
        except Exception as e:
            print(f"[ELDER-MEMORY] colonne del timbro non aggiunte ({e}) — "
                  f"il DB resta utilizzabile, ma un cambio di modello non sara' "
                  f"riprendibile finche' non ci riesce.")

    def _migrate_vec_wisdom(self) -> None:
        """Rebuilds vec_wisdom when its schema is not the current one.

        THREE possible historical defects, now all three checked:

        0. The declared dimensions (float[N]) are not EMBEDDING_DIM. Found
           by an external audit, reproduced: a DB created at 1024 and reopened with
           EMBED_DIMS=512 was not detected here — CREATE VIRTUAL TABLE IF
           NOT EXISTS recreates nothing — and every later write/read
           raised OperationalError, swallowed by _elder_turn into a
           warning per turn: the Elder ran without memory for an
           indefinite time. Here we STOP, we do not rebuild: the blobs
           saved have the old dimension, they are not convertible without
           a complete re-embedding, and pretending to manage it would lose
           the index without being able to rebuild it.

        1. domain_tag/epistemic_status declared AUXILIARY ('+'): sqlite-vec
           returns them but does NOT filter on them, so the KNN spent its k
           slots on rows that the Python filter would then throw away.

        2. No `distance_metric=`: sqlite-vec uses the default L2, not the
           cosine, while the threshold and the displayed relevance were written for
           cosine. See the comment on VEC_DISTANCE_METRIC.

        The migration (1-2) is FREE and needs no network: the embedding is already
        saved in wisdom_patterns.embedding, so nothing is
        re-embedded and no API is called. Idempotent: if the schema is
        already the new one it touches nothing. Never fatal — a DB that cannot
        be migrated keeps working as before (worse at
        finding, not broken). Check 0 is different: there is no "before"
        to go back to, so it stops instead of trying.
        """
        try:
            row = self.conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='vec_wisdom'"
            ).fetchone()
            if not row:
                return                      # absent: SCHEMA_SQL creates it, already correct
            sql = row["sql"] or ""

            import re
            m = re.search(r"float\[(\d+)\]", sql)
            if m and int(m.group(1)) != EMBEDDING_DIM:
                print(f"[ELDER-MEMORY] FERMO: vec_wisdom e' a {m.group(1)} dimensioni, "
                      f"EMBED_DIMS dice {EMBEDDING_DIM}. I vettori salvati NON sono "
                      f"convertibili: serve un ri-embedding completo del corpus. "
                      f"Non tocco niente — un rebuild qui perderebbe l'indice senza "
                      f"poterlo ricostruire.")
                return

            ausili  = "+domain_tag" in sql
            metrica = f"distance_metric={VEC_DISTANCE_METRIC}" in sql.replace(" ", "")
            if not ausili and metrica:
                return                      # already in order
            motivi = ([] if metrica else [f"metrica non {VEC_DISTANCE_METRIC}"]) \
                   + (["colonne ausiliarie"] if ausili else [])
            n = self.conn.execute("SELECT COUNT(*) c FROM wisdom_patterns").fetchone()["c"]
            with self.conn:
                self.conn.execute("DROP TABLE vec_wisdom")
                self.conn.execute(f"""
                    CREATE VIRTUAL TABLE vec_wisdom USING vec0(
                        id TEXT PRIMARY KEY,
                        embedding float[{EMBEDDING_DIM}] distance_metric={VEC_DISTANCE_METRIC},
                        domain_tag TEXT,
                        epistemic_status TEXT)""")
                self.conn.execute("""
                    INSERT INTO vec_wisdom(id, embedding, domain_tag, epistemic_status)
                    SELECT id, embedding, domain_tag, epistemic_status FROM wisdom_patterns""")
            print(f"[ELDER-MEMORY] vec_wisdom ricostruita ({'; '.join(motivi)}): "
                  f"{n} pattern reindicizzati, nessuna chiamata API.")
        except Exception as e:
            print(f"[ELDER-MEMORY] migrazione vec_wisdom non riuscita ({e}) — "
                  f"il DB resta utilizzabile con lo schema precedente.")

    async def _run_db(self, fn):
        """Route any DB operation through the single dedicated DB thread."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._db_executor, fn)

    def close(self):
        """Shut down the executor cleanly. Call on process exit."""
        self._db_executor.shutdown(wait=True)
        self.conn.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.close()

    # ── ADD ────────────────────────────────────────────────────────────────────

    async def add_pattern(
        self,
        pattern_id: str,
        pattern_text: str,
        domain: Domain,
        confidence: float = 0.3,
        session_id: str = None,
        certified: bool = False,    # True = your manual feed → ACTIVE immediately
        supersedes_id: str = None,
    ) -> str:
        """
        Add a new wisdom pattern.
        certified=True  → ACTIVE at 0.90 confidence (your curated input).
        certified=False → QUARANTINE at given confidence (auto from Chronicle).
        """
        status     = EpistemicStatus.ACTIVE     if certified else EpistemicStatus.QUARANTINE
        confidence = 0.9                         if certified else confidence

        # Embed the CLEAN body only — never the YAML frontmatter.
        # Metadata noise (dates, session IDs) causes vector drift.
        clean_body = _extract_markdown_body(pattern_text)
        embedding  = await get_embedding(clean_body, task_type="RETRIEVAL_DOCUMENT")

        def _write():
            # Single atomic transaction: INSERT + optional DEPRECATE.
            # No partial state possible — no contradicting beliefs on crash.
            with self.conn:
                self.conn.execute("""
                    INSERT OR REPLACE INTO wisdom_patterns
                    (id, pattern_text, domain_tag, epistemic_status,
                     confidence_score, certified_for_ai, supersedes_id,
                     source_session_id, embedding, embed_model, embed_dims)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, [
                    pattern_id, pattern_text, domain.value, status.value,
                    confidence, 1 if certified else 0, supersedes_id,
                    session_id, serialize_f32(embedding),
                    _stamp_of(embedding), len(embedding),
                ])
                if supersedes_id:
                    self.conn.execute(
                        "UPDATE wisdom_patterns SET epistemic_status='DEPRECATED' WHERE id=?",
                        [supersedes_id],
                    )

        async with self._write_lock:
            await self._run_db(_write)
        return pattern_id

    # ── CONFIRM ────────────────────────────────────────────────────────────────

    async def confirm_pattern(self, pattern_id: str, new_confidence: float):
        """
        Called when a new session independently confirms an existing pattern.
        Confidence logic:
          CORE    → asymptotic increase only, never decreases.
          ACTIVE  → asymptotic increase; tiny decay only if strongly contradicted.
          QUARANTINE → weighted average.
        Promotion: strict step-ladder — QUARANTINE→ACTIVE→CORE, never skips.
        """
        def _update():
            row = self.conn.execute(
                "SELECT * FROM wisdom_patterns WHERE id=?", [pattern_id]
            ).fetchone()
            if not row:
                return

            existing  = row["confidence_score"]
            new_count = row["confirmation_count"] + 1
            status    = row["epistemic_status"]

            if status == EpistemicStatus.CORE.value:
                # CORE: asymptotic toward 1.0, never decreases
                blended = max(existing, existing + (1.0 - existing) * 0.05)

            elif status == EpistemicStatus.ACTIVE.value:
                if new_confidence < 0.4:
                    blended = existing * 0.97       # tiny decay when contradicted
                else:
                    blended = existing + (1.0 - existing) * 0.08

            else:
                # QUARANTINE: weighted average
                blended = (existing * 0.7) + (new_confidence * 0.3)

            blended = min(0.99, max(0.10, blended))

            # STRICT STEP-LADDER: must pass through ACTIVE before reaching CORE.
            # Prevents junk (low confidence, many touches) from skipping to CORE.
            if status == EpistemicStatus.QUARANTINE.value:
                if (new_count >= VALIDATION_CONFIRMATION_THRESHOLD
                        and blended >= VALIDATION_CONFIDENCE_THRESHOLD):
                    status = EpistemicStatus.ACTIVE.value

            elif status == EpistemicStatus.ACTIVE.value:
                if (new_count >= CORE_CONFIRMATION_THRESHOLD
                        and blended >= VALIDATION_CONFIDENCE_THRESHOLD):
                    status = EpistemicStatus.CORE.value

            with self.conn:
                self.conn.execute("""
                    UPDATE wisdom_patterns
                    SET confirmation_count=?, confidence_score=?,
                        epistemic_status=?, last_validated_at=datetime('now')
                    WHERE id=?
                """, [new_count, blended, status, pattern_id])

        async with self._write_lock:
            await self._run_db(_update)

    # ── DEPRECATE (async-safe — routes through the single DB thread) ───────────

    async def deprecate(self, pattern_id: str):
        """
        Mark a pattern DEPRECATED. Same write shape as confirm_pattern/
        add_pattern: routes through _write_lock + _run_db, the single DB
        thread every other operation uses.

        Use this, not manual_deprecate(), from any code that can run
        IN-PROCESS alongside the live daemon — Muse's write-back
        (apply_muse_to_memory / _v2, called from circle_dragon.py's own
        event loop on the SAME WisdomMemory instance the Elder reads from
        during live circles) is exactly that case.

        Measured, not just suspected: manual_deprecate() writes
        directly on self.conn from the caller's thread, bypassing
        the single executor thread on which everything else rests. Under
        real write-against-write (confirm_pattern via executor +
        manual_deprecate directly from 4 threads, racing) it raised
        sqlite3.InterfaceError('bad parameter or other API misuse') — one
        time out of three runs, that is exactly the kind of failure
        intermittent that is discovered once the daemon has been in production for months.
        """
        def _write():
            with self.conn:
                self.conn.execute(
                    "UPDATE wisdom_patterns SET epistemic_status='DEPRECATED' WHERE id=?",
                    [pattern_id],
                )
        async with self._write_lock:
            await self._run_db(_write)

    async def promote(self, pattern_id: str, confidence: float = 0.80):
        """
        Promotes a QUARANTINE item to ACTIVE. Same write shape as
        deprecate()/confirm_pattern/add_pattern: it goes through _write_lock +
        _run_db, the only executor thread.

        Same risk class as manual_promote() (synchronous, writes
        directly on self.conn from the caller's thread). Found by an
        external audit: today no in-process caller uses manual_promote
        (verified — zero occurrences outside this file and the CLI admin
        tools), so the hole that deprecate() really closed
        here is still theoretical. The fix costs the same line and closes the gap
        before someone opens it, not after having measured it a second
        time.
        """
        def _write():
            with self.conn:
                self.conn.execute("""
                    UPDATE wisdom_patterns
                    SET epistemic_status='ACTIVE', confidence_score=?,
                        certified_for_ai=1
                    WHERE id=?
                """, [confidence, pattern_id])
        async with self._write_lock:
            await self._run_db(_write)

    # ── RETRIEVE ───────────────────────────────────────────────────────────────

    async def _timbro_dominante(self) -> "str | None":
        """
        The most frequent embed_model among the stamped rows.

        Flagged by an external audit as the open improvement with the
        highest value/lines ratio: the stamp says WHO wrote
        each row, but before this method nothing READ it at the time
        of retrieval. If Gemini is down and the fallback chain moves to
        Cohere, the query is compared with rows of another
        model — the distances become noise, silently, exactly
        as before the stamp existed. The stamp made the failure
        diagnosable AFTER THE FACT; this makes it visible AT THE MOMENT.

        Cached for the life of this instance: the dominant provider does not
        change in the middle of a daemon process, and recomputing it on every
        retrieve() would be a wasted aggregate query on every turn.
        No stamped rows (new DB, or never migrated with data inside)
        -> None: a dominant is not invented when there is no material
        to deduce one.

        CORRECTED by an external audit: the first version checked only
        the stamp of the QUERY against the dominant, not whether the TABLE was
        already mixed. Reproduced: query aligned with the dominant, table
        with 12 gemini rows + 8 cohere, 10 results returned of which 2
        from a foreign model — zero warnings. The two cases have a
        different life: the query one lasts as long as the provider's failure,
        the mixed table is permanent, the residue of every past failure,
        until someone re-embeds. Now self._n_modelli_distinti is
        populated in the SAME aggregate query, zero cost.
        """
        if not hasattr(self, "_timbro_dominante_cache"):
            def _query():
                row = self.conn.execute("""
                    SELECT embed_model, COUNT(*) c,
                           (SELECT COUNT(DISTINCT embed_model) FROM wisdom_patterns
                             WHERE embed_model IS NOT NULL) AS n_modelli
                    FROM wisdom_patterns WHERE embed_model IS NOT NULL
                    GROUP BY embed_model ORDER BY c DESC LIMIT 1
                """).fetchone()
                return (row["embed_model"], row["n_modelli"]) if row else (None, 0)
            self._timbro_dominante_cache, self._n_modelli_distinti = await self._run_db(_query)
        return self._timbro_dominante_cache

    async def _guarda_timbro_query(self, query_emb) -> None:
        """Two checks, not one. It never blocks the search — it is a
        bell, not a gate: stopping retrieval because the stamps
        do not match would leave the Elder without memory, a certain harm to
        avoid one that is only probable."""
        dominante = await self._timbro_dominante()

        # 1. The table is already mixed, regardless of the current query —
        # warn ONCE per instance, not on every retrieve(): it is a fact
        # about the table, not about the single query.
        if self._n_modelli_distinti > 1 and not getattr(self, "_timbro_misto_avvisato", False):
            self._timbro_misto_avvisato = True
            logger.warning(
                f"  wisdom_patterns mescola {self._n_modelli_distinti} spazi "
                f"vettoriali diversi (dominante: {dominante}): ogni recupero "
                f"e' in parte rumore, a prescindere da quale quesito arriva."
            )

        # 2. The query of RIGHT NOW is outside the dominant — transient,
        # it lasts as long as the failure of the provider that caused it.
        timbro_query = _stamp_of(query_emb)
        if timbro_query and dominante and timbro_query != dominante:
            logger.warning(
                f"  Timbro query ({timbro_query}) diverso dal dominante in "
                f"tabella ({dominante}): il ripiego di provider e' scattato? "
                f"Le distanze di questa ricerca confrontano probabilmente "
                f"spazi vettoriali incompatibili — rumore, non pertinenza."
            )

    async def retrieve(
        self,
        query_text: str,
        domain: Domain,
        top_k: int = 5,
        min_confidence: float = 0.5,
        max_distance: float = MAX_RELEVANT_DISTANCE,
    ) -> list[dict]:
        """
        Semantic retrieval scoped to the requested domain + CROSS_DOMAIN.

        Domain and state are filtered INSIDE the KNN (metadata columns of
        vec0), so the k slots of the window go only to eligible rows:
        a dense cluster of QUARANTINE, DEPRECATED or other-domain
        patterns can no longer make a valid pattern disappear. Only distance
        and confidence stay outside the KNN, which are thresholds on the result,
        not eligibility filters.
        """
        # Use RETRIEVAL_QUERY task type for asymmetric search quality
        query_emb = await get_embedding(query_text, task_type="RETRIEVAL_QUERY")
        await self._guarda_timbro_query(query_emb)

        def _query():
            # Deduplicated set: if caller asks for CROSS_DOMAIN, no double-query
            domains_to_query = {domain.value}
            if domain != Domain.CROSS_DOMAIN:
                domains_to_query.add(Domain.CROSS_DOMAIN.value)

            # The filter sits INSIDE the KNN, not after: domain_tag and
            # epistemic_status are metadata columns of vec0, so the k slots
            # of the window go only to rows that can really be
            # returned. Before, the filter ran in Python on the result: 50
            # closest QUARANTINE patterns (or of another domain)
            # emptied the result of a perfectly valid retrieve,
            # silently and without a log. The Python checks stay below
            # as a safety net — they cost nothing and cover a DB not
            # yet migrated.
            dom_ph = ",".join("?" * len(domains_to_query))
            cursor = self.conn.execute(f"""
                    SELECT w.id, w.pattern_text, w.confidence_score,
                           w.epistemic_status, w.domain_tag, v.distance
                    FROM vec_wisdom v
                    JOIN wisdom_patterns w ON w.id = v.id
                    WHERE v.embedding MATCH ?
                      AND v.k = ?
                      AND v.epistemic_status IN ('ACTIVE','CORE')
                      AND v.domain_tag IN ({dom_ph})
                    ORDER BY v.distance ASC
                """, [serialize_f32(query_emb), max(top_k, OVERFETCH_K),
                      *sorted(domains_to_query)])
            raw_rows = [dict(r) for r in cursor.fetchall()]
            # Apply domain filter in Python
            raw_rows = [r for r in raw_rows if r["domain_tag"] in domains_to_query]

            seen, results = set(), []
            for r in sorted(raw_rows, key=lambda x: x["distance"]):
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                if r["distance"]        > max_distance:   continue  # not relevant
                if r["epistemic_status"] not in ("ACTIVE", "CORE"): continue
                if r["confidence_score"] < min_confidence: continue
                results.append(r)
                if len(results) >= top_k:
                    break
            return results

        return await self._run_db(_query)

    # ── INJECT INTO PROMPT ─────────────────────────────────────────────────────

    def build_injection_block(self, patterns: list[dict]) -> str:
        """
        Build the <internalized_wisdom> block for the Elder's system prompt.
        Injects ONLY the Markdown body — YAML frontmatter is stripped.
        This makes the LLM treat patterns as internalized memory,
        not as external reference documents.
        """
        if not patterns:
            return ""

        lines = [
            "<internalized_wisdom>",
            "The following are your own accumulated experiences. Each one carries",
            "a confidence level and a relevance score to the situation at hand —",
            "weigh them accordingly. Apply 'certain' patterns with confidence;",
            "treat 'likely' ones, or ones with lower relevance, as working",
            "hypotheses worth testing against the specifics in front of you, not",
            "as settled fact.\n",
        ]
        for p in patterns:
            score = p["confidence_score"]
            label = "certain" if score > 0.85 else "high" if score > 0.65 else "likely"
            body  = _extract_markdown_body(p["pattern_text"])
            # If the Consul reranked with Cohere, r.relevance_score is already
            # in [0,1] and IS the number that decided the order — use it instead
            # of the embedding distance. Found by an external audit: before,
            # the order followed Cohere but the label stayed 1-distance,
            # possibly showing relevance:0.41 above relevance:0.58.
            if "rerank_score" in p:
                rilevanza_txt = f"{min(1.0, max(0.0, p['rerank_score'])):.2f}"
            elif "distance" in p:
                # With distance_metric=cosine, sqlite-vec returns (1 - cosine
                # similarity): so 1 - distance IS the similarity, exact, not an
                # approximation. Before, the metric was L2 and this same line
                # printed NEGATIVE numbers (measured -0.34 on the best candidate),
                # inside a block titled "internalized truths".
                # The clamp to [0,1] is only for display: two opposite vectors give
                # negative similarity, which as "relevance" means nothing.
                rilevanza_txt = f"{min(1.0, max(0.0, 1 - p['distance'])):.2f}"
            else:
                # Found by an external audit: get_core_patterns() is not a
                # KNN retrieval and does not carry "distance" — passing it here
                # raised KeyError. Third site of the same class of bug
                # already fixed twice (build_injection_block for the
                # clamp, _get_dedup_context for the missing key). No
                # caller does it today, but the function must not trust
                # what nobody does yet.
                rilevanza_txt = "n/d"
            # The epistemic state, ONLY when it is not the expected one (ACTIVE):
            # found by an external audit that retrieve_broad() (used by
            # Muse/Hermit) has no confidence threshold and includes QUARANTINE
            # — auto-generated patterns, never validated — while the block
            # never said so. _get_dedup_context in muse.py already shows the
            # state; here it does not, same memory, two different policies.
            stato = p.get("epistemic_status", "ACTIVE")
            stato_txt = f" | {stato}" if stato != "ACTIVE" else ""
            lines.append(f"[confidence: {label}{stato_txt} | relevance: {rilevanza_txt}]")
            lines.append(body)
            lines.append("")
        lines.append("</internalized_wisdom>")
        return "\n".join(lines)


    # ── RETRIEVE BROAD ─────────────────────────────────────────────────────────
    # Used by Muse T3 dedup and _get_memory_context for multi-domain coverage.
    # Single ANN query without domain filter — fastest cross-domain search.

    async def retrieve_broad(
        self,
        query_text:   str,
        top_k:        int   = 20,
        max_distance: float = RETRIEVE_BROAD_DEFAULT_DISTANCE,
    ) -> list[dict]:
        """
        Broad semantic retrieval across ALL domains.
        Single ANN query — no domain filter, no DEPRECATED patterns.
        Sorted by distance ASC (most similar first).

        Usage:
          Muse T1/T2 memory context: max_distance=0.55 (tight — injection quality)
          Muse T3 dedup:             max_distance=0.70 (wide — catch all siblings)

        The default is RETRIEVE_BROAD_MAX_DISTANCE, not a literal: see
        the warning above MAX_RELEVANT_DISTANCE on these thresholds and the
        cosine metric.
        """
        query_emb = await get_embedding(query_text[:500], task_type="RETRIEVAL_QUERY")
        await self._guarda_timbro_query(query_emb)

        def _query():
            cursor = self.conn.execute("""
                SELECT w.id, w.pattern_text, w.confidence_score,
                       w.epistemic_status, w.domain_tag,
                       w.confirmation_count, v.distance
                FROM vec_wisdom v
                JOIN wisdom_patterns w ON w.id = v.id
                WHERE v.embedding MATCH ?
                  AND v.k                 = ?
                  AND v.epistemic_status != 'DEPRECATED'
                ORDER BY v.distance ASC
                LIMIT ?
            """, [serialize_f32(query_emb), max(top_k * 3, OVERFETCH_K), top_k * 3])

            results = []
            for row in cursor.fetchall():
                r = dict(row)
                if r["distance"] > max_distance:
                    break
                results.append(r)
                if len(results) >= top_k:
                    break
            return results

        return await self._run_db(_query)

    # ── GET CORE PATTERNS ──────────────────────────────────────────────────────
    # Used by Muse T4 Kid contradiction check.
    # Returns CORE patterns by confidence DESC — no ANN query needed.

    async def get_core_patterns(
        self,
        domain: "Domain | None" = None,
        limit:  int = 50,
    ) -> list[dict]:
        """
        Return all CORE patterns for Muse T4 contradiction guard.
        No semantic filtering — pure SQL, sorted by confidence DESC.

        domain=None → all CORE patterns across every domain
        domain=X    → CORE in that domain + CROSS_DOMAIN always included
        """
        def _query():
            if domain is None:
                cursor = self.conn.execute("""
                    SELECT id, pattern_text, confidence_score, epistemic_status,
                           domain_tag, confirmation_count
                    FROM wisdom_patterns
                    WHERE epistemic_status = 'CORE'
                    ORDER BY confidence_score DESC
                    LIMIT ?
                """, [limit])
            else:
                cursor = self.conn.execute("""
                    SELECT id, pattern_text, confidence_score, epistemic_status,
                           domain_tag, confirmation_count
                    FROM wisdom_patterns
                    WHERE epistemic_status = 'CORE'
                      AND (domain_tag = ? OR domain_tag = ?)
                    ORDER BY confidence_score DESC
                    LIMIT ?
                """, [domain.value, Domain.CROSS_DOMAIN.value, limit])
            return [dict(r) for r in cursor.fetchall()]

        return await self._run_db(_query)

    # ── UPDATE PATTERN TEXT ────────────────────────────────────────────────────
    # Used by Muse V2 for the MERGE. WARNING, corrected by an external
    # audit: the real caller (muse.py:1365) calls WITHOUT is_merge=True,
    # on purpose — confirm_pattern() has ALREADY incremented confirmation_count
    # two lines above (muse.py:1357). Passing is_merge=True here would DOUBLE
    # the count: a pattern would reach CORE_CONFIRMATION_THRESHOLD
    # with half of the real confirmations. is_merge exists for whoever calls this
    # function ON ITS OWN, without a confirm_pattern() before it in the same round.

    async def update_pattern_text(
        self,
        pattern_id: str,
        new_text:   str,
        is_merge:   bool        = False,
        new_confidence: "float | None" = None,
    ) -> None:
        """
        Replace pattern_text (and optionally confidence_score) for an existing pattern.
        Re-embeds the new text so vector search reflects merged content.

        is_merge=True  → also increments confirmation_count.
        is_merge=False → text update only, no count change.

        ALWAYS ARCHIVES before overwriting — found by an external
        audit: the file header promises "supersedes chain:
        nothing ever deleted, full audit trail", true for SUPERSEDE and
        DEPRECATE, false here. The old text ends up in a separate
        DEPRECATED row, which the updated row supersedes — it makes
        reversible an operation that today is not.

        Not conditioned on is_merge: the only real caller
        (muse.apply_muse_to_memory_v2 — cited by NAME and not by line
        number: the previous reference said 1297, the call was at
        1365, and a line number in a comment ages by itself at the first
        insertion above it) calls this function WITHOUT is_merge=True
        — so it runs the "else" branch below. An archive tied only
        to the flag would not have protected the case that really happens today.
        """
        if not new_text.strip():
            return

        clean_body    = _extract_markdown_body(new_text)
        new_embedding = await get_embedding(clean_body, task_type="RETRIEVAL_DOCUMENT")

        def _write():
            row = self.conn.execute(
                "SELECT pattern_text, domain_tag, confidence_score, embedding, "
                "embed_model, embed_dims, source_session_id, "
                "supersedes_id, confirmation_count "
                "FROM wisdom_patterns WHERE id=?", [pattern_id]
            ).fetchone()
            if not row:
                raise ValueError(f"Pattern {pattern_id} not found")

            with self.conn:
                # time_ns() and not int(time()*1000): two updates of the same
                # pattern in the same millisecond produced the same id and
                # the INSERT gave UNIQUE constraint failed, bringing down the WHOLE
                # update transaction. Reproduced by freezing time.time.
                # In production there is an embedding call in between, so
                # it was unlikely — but it was fragile for free.
                arch_id = f"{pattern_id}-arch-{time.time_ns()}"
                # supersedes_id and confirmation_count must be COPIED into the archive.
                # Without it, the head of the file promises "nothing ever deleted, full
                # audit trail" and the chain broke right here: the UPDATE
                # below overwrites the live supersedes_id with arch_id, so
                # if p1 superseded p0, after a text update no row
                # pointed to p0 anymore. By copying it the chain becomes
                # p1 -> arch -> p0, which is the only truly reversible form.
                # The counter must be copied for a worse reason: NOT passing it
                # did not leave a hole, it left the column DEFAULT (1).
                # Measured: live pattern at 7, archive row at 1. A missing
                # datum is visible, a plausible default is not.
                self.conn.execute("""
                    INSERT INTO wisdom_patterns
                    (id, pattern_text, domain_tag, epistemic_status,
                     confidence_score, embedding, embed_model, embed_dims,
                     source_session_id, supersedes_id, confirmation_count)
                    VALUES (?,?,?,'DEPRECATED',?,?,?,?,?,?,?)
                """, [arch_id, row["pattern_text"], row["domain_tag"],
                      row["confidence_score"], row["embedding"],
                      row["embed_model"], row["embed_dims"], row["source_session_id"],
                      row["supersedes_id"], row["confirmation_count"]])

                if is_merge and new_confidence is not None:
                    self.conn.execute("""
                        UPDATE wisdom_patterns
                        SET pattern_text=?, embedding=?, embed_model=?, embed_dims=?,
                            confidence_score=?, supersedes_id=?,
                            confirmation_count = confirmation_count + 1,
                            last_validated_at  = datetime('now')
                        WHERE id=?
                    """, [new_text, serialize_f32(new_embedding), _stamp_of(new_embedding),
                          len(new_embedding), new_confidence, arch_id, pattern_id])
                elif is_merge:
                    self.conn.execute("""
                        UPDATE wisdom_patterns
                        SET pattern_text=?, embedding=?, embed_model=?, embed_dims=?,
                            supersedes_id=?,
                            confirmation_count = confirmation_count + 1,
                            last_validated_at  = datetime('now')
                        WHERE id=?
                    """, [new_text, serialize_f32(new_embedding), _stamp_of(new_embedding),
                          len(new_embedding), arch_id, pattern_id])
                elif new_confidence is not None:
                    self.conn.execute("""
                        UPDATE wisdom_patterns
                        SET pattern_text=?, embedding=?, embed_model=?, embed_dims=?,
                            confidence_score=?, supersedes_id=?,
                            last_validated_at = datetime('now')
                        WHERE id=?
                    """, [new_text, serialize_f32(new_embedding), _stamp_of(new_embedding),
                          len(new_embedding), new_confidence, arch_id, pattern_id])
                else:
                    self.conn.execute("""
                        UPDATE wisdom_patterns
                        SET pattern_text=?, embedding=?, embed_model=?, embed_dims=?,
                            supersedes_id=?,
                            last_validated_at = datetime('now')
                        WHERE id=?
                    """, [new_text, serialize_f32(new_embedding), _stamp_of(new_embedding),
                          len(new_embedding), arch_id, pattern_id])

        async with self._write_lock:
            await self._run_db(_write)

    # ── HEALTH REPORT ──────────────────────────────────────────────────────────
    # Used by: circle_king.py box info, Oracle routine council.

    async def health_report(self) -> dict:
        """
        Async memory health snapshot.

        Returns:
          total_patterns, active_patterns, core_count,
          by_status, by_domain, stale_quarantine, oldest_quarantine
        """
        def _report():
            cursor = self.conn.execute("""
                SELECT epistemic_status,
                       COUNT(*)                          AS cnt,
                       ROUND(AVG(confidence_score), 3)   AS avg_conf,
                       ROUND(AVG(confirmation_count), 1) AS avg_confirms
                FROM wisdom_patterns
                GROUP BY epistemic_status
            """)
            by_status = {
                row["epistemic_status"]: {
                    "count":          row["cnt"],
                    "avg_confidence": row["avg_conf"],
                    "avg_confirms":   row["avg_confirms"],
                }
                for row in cursor.fetchall()
            }

            cursor = self.conn.execute("""
                SELECT domain_tag, epistemic_status,
                       COUNT(*)                        AS cnt,
                       ROUND(AVG(confidence_score), 3) AS avg_conf
                FROM wisdom_patterns
                WHERE epistemic_status != 'DEPRECATED'
                GROUP BY domain_tag, epistemic_status
                ORDER BY domain_tag, epistemic_status
            """)
            by_domain: dict = {}
            for row in cursor.fetchall():
                d = row["domain_tag"]
                if d not in by_domain:
                    by_domain[d] = {}
                by_domain[d][row["epistemic_status"]] = {
                    "count":          row["cnt"],
                    "avg_confidence": row["avg_conf"],
                }

            cursor = self.conn.execute("""
                SELECT id, domain_tag, created_at, confidence_score,
                       source_session_id, confirmation_count
                FROM wisdom_patterns
                WHERE epistemic_status = 'QUARANTINE'
                  AND confirmation_count <= 1
                ORDER BY created_at ASC
                LIMIT 10
            """)
            stale = [dict(r) for r in cursor.fetchall()]

            row = self.conn.execute("""
                SELECT COUNT(*) AS total,
                       SUM(CASE WHEN epistemic_status != 'DEPRECATED' THEN 1 ELSE 0 END) AS active,
                       SUM(CASE WHEN epistemic_status = 'CORE'        THEN 1 ELSE 0 END) AS core_cnt
                FROM wisdom_patterns
            """).fetchone()

            oldest = self.conn.execute("""
                SELECT created_at FROM wisdom_patterns
                WHERE epistemic_status = 'QUARANTINE' AND confirmation_count <= 1
                ORDER BY created_at ASC LIMIT 1
            """).fetchone()

            return {
                "total_patterns":    row["total"]    if row else 0,
                "active_patterns":   row["active"]   if row else 0,
                "core_count":        row["core_cnt"] if row else 0,
                "by_status":         by_status,
                "by_domain":         by_domain,
                "stale_quarantine":  stale,
                "oldest_quarantine": oldest["created_at"] if oldest else None,
            }

        return await self._run_db(_report)

    def health_report_sync(self) -> dict:
        """
        Synchronous health snapshot. DAEMON MUST BE STOPPED.
        Used by CLI commands (circle_king.py box info) and test_k2.py.
        """
        cursor = self.conn.execute("""
            SELECT epistemic_status, COUNT(*) AS cnt,
                   ROUND(AVG(confidence_score), 3) AS avg_conf
            FROM wisdom_patterns GROUP BY epistemic_status
        """)
        by_status = {
            r["epistemic_status"]: {"count": r["cnt"], "avg_confidence": r["avg_conf"]}
            for r in cursor.fetchall()
        }
        row = self.conn.execute("""
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN epistemic_status = 'CORE' THEN 1 ELSE 0 END) AS core_cnt
            FROM wisdom_patterns WHERE epistemic_status != 'DEPRECATED'
        """).fetchone()
        return {
            "by_status":       by_status,
            "active_patterns": row["total"]    if row else 0,
            "core_count":      row["core_cnt"] if row else 0,
        }

    # ── ADMIN METHODS (sync — call only when daemon is NOT running) ────────────
    # If the caller runs in the same process as the live daemon (e.g. the
    # Muse cycle of circle_dragon.py, not a separate CLI command), use
    # deprecate() or promote() (above, async) instead of the two below — see
    # the docstring of deprecate() for the race that proved why it matters.

    def manual_deprecate(self, pattern_id: str):
        """Mark a pattern as deprecated. DAEMON MUST BE STOPPED — or use the
        async deprecate() above if the daemon may be live."""
        with self.conn:
            self.conn.execute(
                "UPDATE wisdom_patterns SET epistemic_status='DEPRECATED' WHERE id=?",
                [pattern_id],
            )

    def manual_promote(self, pattern_id: str, confidence: float = 0.80):
        """Manually promote a quarantine entry to ACTIVE. DAEMON MUST BE
        STOPPED — or use the async promote() above if the daemon may be live."""
        with self.conn:
            self.conn.execute("""
                UPDATE wisdom_patterns
                SET epistemic_status='ACTIVE', confidence_score=?,
                    certified_for_ai=1
                WHERE id=?
            """, [confidence, pattern_id])

    def get_quarantine_review(self) -> list[dict]:
        """Return all quarantine entries for manual review. DAEMON MUST BE STOPPED."""
        cursor = self.conn.execute("""
            SELECT id, pattern_text, confidence_score, confirmation_count,
                   domain_tag, created_at, source_session_id
            FROM wisdom_patterns
            WHERE epistemic_status = 'QUARANTINE'
            ORDER BY confidence_score DESC
        """)
        return [dict(r) for r in cursor.fetchall()]

    def stats(self) -> dict:
        """Database statistics. DAEMON MUST BE STOPPED."""
        cursor = self.conn.execute("""
            SELECT epistemic_status,
                   COUNT(*)                    as count,
                   ROUND(AVG(confidence_score),3) as avg_conf,
                   ROUND(AVG(confirmation_count),1) as avg_confirms
            FROM wisdom_patterns
            GROUP BY epistemic_status
        """)
        return {
            r["epistemic_status"]: {
                "count":        r["count"],
                "avg_confidence": r["avg_conf"],
                "avg_confirms":   r["avg_confirms"],
            }
            for r in cursor.fetchall()
        }
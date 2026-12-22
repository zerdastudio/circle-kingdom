#!/usr/bin/env python3
"""
test_consul_rerank_cohere.py -- Lo scambio a Cohere rerank fa quello che dice?

ZERO chiavi, ZERO rete: si finge SOLO cohere.AsyncClientV2, tutto il resto
(V2RerankResponse, il suo results-item) e' il pacchetto VERO installato --
cosi' il banco verifica anche che gli oggetti sopravvivano alla validazione
reale, non solo alla mia idea di come dovrebbero essere fatti.

RISCRITTO dopo un audit esterno che ha trovato, tra le altre cose, che
l'asserzione sul taglio a 1400 caratteri era VACUA: i fixture originali
erano lunghi 46-127 caratteri, quindi passava con QUALUNQUE limite >=127,
inclusi 300 o 50. Qui il fixture eccede il limite davvero, e si verifica
un'UGUAGLIANZA, non una disuguaglianza.

Si prova la PREMESSA che ha motivato lo scambio, non solo il meccanismo:
  - fallisce aperto in ogni condizione (chiave assente, lotto piccolo,
    errore Cohere, risposta inattesa, ENV MALFORMATO) -- MAI peggio di
    prima del rerank
  - non chiama piu' nessun ruolo LLM "consul": e' l'endpoint dedicato
  - il testo mandato a Cohere e' spogliato del frontmatter, come all'embedding
  - il taglio e' ESATTAMENTE quello dichiarato, non "sotto un tetto qualsiasi"
  - il client e' UNO SOLO per Circle, riusato -- non un handshake per turno
  - il punteggio di Cohere finisce sui pattern (rerank_score), non buttato
  - un documento vuoto non disallinea la rimappatura r.index -> patterns
"""
import asyncio, os, sys
import cohere
from cohere.v2.types.v2rerank_response import V2RerankResponse
from cohere.types.api_meta import ApiMeta
from cohere.types.api_meta_billed_units import ApiMetaBilledUnits
import typing as _t

_ItemType = _t.get_args(
    V2RerankResponse.model_fields["results"].annotation
)[0]

ESITI = []
CHIAMATE = []          # ogni entry: dict(model=, query=, documents=, top_n=, request_options=)
CLIENT_COSTRUITI = []  # ogni entry: un'istanza di _FakeAsyncClientV2 costruita


def check(ok, testo, extra=""):
    ESITI.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


class _FakeAsyncClientV2:
    """Finge SOLO il trasporto di rete. Alza ECCEZIONI VERE della SDK quando
    richiesto, cosi' il banco prova anche che _consul_safe le cattura
    davvero (ApiError < Exception), non per assunzione."""
    solleva = None   # se impostata, .rerank() la rilancia

    def __init__(self, *, api_key=None):
        self.api_key = api_key
        CLIENT_COSTRUITI.append(self)   # per contare QUANTE istanze si creano

    async def rerank(self, *, model, query, documents, top_n=None, request_options=None, **kw):
        if _FakeAsyncClientV2.solleva is not None:
            raise _FakeAsyncClientV2.solleva
        CHIAMATE.append(dict(model=model, query=query, documents=documents,
                             top_n=top_n, request_options=request_options))
        # Risposta ORDINATA per rilevanza (l'ultimo documento e' il piu'
        # pertinente), esattamente come promette l'endpoint vero.
        n = len(documents)
        ordine = list(range(n - 1, -1, -1))[:top_n or n]
        return V2RerankResponse(
            id="finto",
            results=[_ItemType(index=i, relevance_score=1.0 - 0.1 * pos)
                     for pos, i in enumerate(ordine)],
            meta=ApiMeta(billed_units=ApiMetaBilledUnits(search_units=1.0)),
        )


cohere.AsyncClientV2 = _FakeAsyncClientV2

import circle as C


class _FakeSmug:
    roles = {}   # deliberatamente VUOTO: se il codice in prova tornasse a
                 # cercare il ruolo "consul" qui, il banco lo scoprirebbe.


def reset():
    CHIAMATE.clear()
    CLIENT_COSTRUITI.clear()
    _FakeAsyncClientV2.solleva = None
    cohere.AsyncClientV2 = _FakeAsyncClientV2


def nuovo_circle():
    return C.Circle(smuggler=_FakeSmug(), elder_memory=None)


PATTERN_CON_FRONTMATTER = (
    "---\nid: p1\ndate: 2026-01-01\nsource_session_id: sess-42\n---\n\n"
    "Il database va indicizzato per letture pesanti su colonne filtrate."
)
# Fixture LUNGO davvero -- trovato da un audit esterno che i vecchi fixture
# (46-127 caratteri) rendevano vacua ogni asserzione sul taglio a N
# caratteri, qualunque N. Questo eccede 14000 di proposito.
CORPO_LUNGO = "Frase di pattern ripetuta per superare il taglio. " * 400  # ~20800 char
FINTI = [
    {"pattern_text": PATTERN_CON_FRONTMATTER},
    {"pattern_text": "Pattern sul backoff per API esterne instabili."},
    {"pattern_text": "Pattern sulla cache invalidata che genera letture stantie."},
]
FINTI_LUNGHI = [
    {"pattern_text": f"## P\n{CORPO_LUNGO}"},
    {"pattern_text": "Pattern breve."},
    {"pattern_text": "Un altro pattern breve."},
]


def t1_niente_chiave_fallisce_aperto():
    print("\n[1] COHERE_API_KEY assente: fallisce aperto, ZERO chiamate")
    reset()
    if "COHERE_API_KEY" in os.environ:
        del os.environ["COHERE_API_KEY"]
    c = nuovo_circle()
    out = asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=2))
    check(out == FINTI[:2], "torna patterns[:top_n] senza toccare la rete",
          f"len={len(out)}")
    check(len(CHIAMATE) == 0, "nessuna chiamata a Cohere e' partita")


def t2_lotto_piccolo_salta_la_chiamata():
    print("\n[2] len(patterns) <= top_n: si salta la chiamata, non solo il risultato")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    c = nuovo_circle()
    out = asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=10))
    check(out is FINTI, "torna la stessa lista, niente da tagliare")
    check(len(CHIAMATE) == 0, "zero chiamate: nulla da rerankare, si spende zero")


def t3_chiamata_vera_mappatura_e_punteggio():
    print("\n[3] Caso normale: chiama Cohere, rimappa result.index, PROPAGA il punteggio")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    c = nuovo_circle()
    out = asyncio.run(c._consul_rerank_patterns("query sul backoff", FINTI, top_n=2))
    check(len(CHIAMATE) == 1, "esattamente una chiamata di rete")
    call = CHIAMATE[0]
    check(call["query"] == "query sul backoff", "la query e' il subject passato")
    check(call["top_n"] == 2, "top_n inoltrato a Cohere cosi' com'e'")
    check(call["model"] == "rerank-v3.5", "modello di default", call["model"])
    check(call["request_options"] == {"timeout_in_seconds": 15},
          "un timeout e' impostato sulla chiamata -- trovato mancante da un audit esterno",
          call["request_options"])
    check([p["pattern_text"] for p in out] ==
          [FINTI[2]["pattern_text"], FINTI[1]["pattern_text"]],
          "l'ordine restituito rispecchia result.results, non l'ordine originale")
    check(all("rerank_score" in p for p in out),
          "ogni pattern rimappato porta rerank_score -- trovato buttato via da un audit esterno")
    check(out[0]["rerank_score"] > out[1]["rerank_score"],
          "il punteggio rispecchia l'ordine: il primo e' il piu' alto",
          [p["rerank_score"] for p in out])


def t4_taglio_esatto_su_fixture_vero():
    print("\n[4] Il taglio e' ESATTO su un fixture che lo eccede davvero (non vacuo)")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    if "COHERE_RERANK_DOC_CHARS" in os.environ:
        del os.environ["COHERE_RERANK_DOC_CHARS"]
    check(len(CORPO_LUNGO) > 14000,
          "il fixture eccede davvero il default -- altrimenti il test successivo e' vacuo",
          f"len(CORPO_LUNGO)={len(CORPO_LUNGO)}")
    c = nuovo_circle()
    asyncio.run(c._consul_rerank_patterns("query", FINTI_LUNGHI, top_n=1))
    doc_lungo = CHIAMATE[0]["documents"][0]
    check(len(doc_lungo) == 14000,
          "UGUAGLIANZA esatta col default 14000 (non 1400: corretto, era una "
          "premessa sbagliata su max_tokens_per_doc -- 4096, non 500)",
          f"len={len(doc_lungo)}")

    reset()
    os.environ["COHERE_RERANK_DOC_CHARS"] = "50"
    c = nuovo_circle()
    asyncio.run(c._consul_rerank_patterns("query", FINTI_LUNGHI, top_n=1))
    check(len(CHIAMATE[0]["documents"][0]) == 50,
          "override da env rispettato ESATTAMENTE, non solo 'sotto un tetto'")
    del os.environ["COHERE_RERANK_DOC_CHARS"]


def t4b_frontmatter_spogliato():
    print("\n[4b] Il testo mandato a Cohere e' spogliato del frontmatter YAML")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    c = nuovo_circle()
    asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=1))
    primo_doc = CHIAMATE[0]["documents"][0]
    check("source_session_id" not in primo_doc and "date:" not in primo_doc,
          "niente frontmatter (date, session_id) nel testo giudicato",
          repr(primo_doc)[:70])
    check(primo_doc.startswith("Il database va indicizzato"),
          "resta il corpo Markdown vero", repr(primo_doc)[:40])


def t4c_env_malformato_fallisce_aperto_non_crasha():
    print("\n[4c] COHERE_RERANK_DOC_CHARS malformato: fallback sicuro, NON ValueError")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    os.environ["COHERE_RERANK_DOC_CHARS"] = "mille"   # non e' un intero
    c = nuovo_circle()
    try:
        out = asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=2))
        check(len(out) == 2, "non solleva: usa il default sicuro e prosegue",
              f"len={len(out)}")
        check(len(CHIAMATE) == 1, "la chiamata parte comunque, col default")
    except ValueError as e:
        check(False, f"SOLLEVA ValueError -- questo e' esattamente il bug "
              f"trovato da un audit esterno: injection vuota MA patterns "
              f"popolata, peggio del fail-open previsto ({e})")
    del os.environ["COHERE_RERANK_DOC_CHARS"]


def t4d_documento_vuoto_non_disallinea():
    print("\n[4d] Un pattern_text vuoto non rompe la corrispondenza 1:1 con r.index")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    con_vuoto = [{"pattern_text": ""}, {"pattern_text": "secondo pattern"},
                 {"pattern_text": "terzo pattern"}, {"pattern_text": "quarto pattern"}]
    c = nuovo_circle()
    out = asyncio.run(c._consul_rerank_patterns("query", con_vuoto, top_n=3))
    check(len(CHIAMATE) == 1, "la chiamata e' partita davvero (top_n < len(patterns))",
          f"chiamate={len(CHIAMATE)}")
    check(len(CHIAMATE[0]["documents"]) == len(con_vuoto),
          "len(documents) == len(patterns): l'invariante da cui dipende r.index",
          f"documents={len(CHIAMATE[0]['documents'])} patterns={len(con_vuoto)}")
    check(CHIAMATE[0]["documents"][0] != "",
          "il documento vuoto diventa un placeholder, non una stringa vuota "
          "(Cohere potrebbe rifiutare una stringa vuota nel lotto)")
    check(len(out) == 3, "il rerank completa senza perdere pattern", len(out))


def t5_fallisce_aperto_su_errore_cohere():
    print("\n[5] Un errore VERO della SDK (ApiError) fa fallire aperto, non crashare")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    _FakeAsyncClientV2.solleva = cohere.TooManyRequestsError(body="rate limited")
    c = nuovo_circle()
    out = asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=2))
    check(out == FINTI[:2],
          "TooManyRequestsError (ApiError < Exception) catturata da _consul_safe: "
          "torna l'ordine originale, non un crash")


def t6_risposta_con_indice_fuori_range():
    print("\n[6] Indici fuori range nella risposta: filtrati, non crash")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"

    class _ClientIndiceRotto(_FakeAsyncClientV2):
        async def rerank(self, *, model, query, documents, top_n=None, **kw):
            return V2RerankResponse(id="x", results=[
                _ItemType(index=99, relevance_score=0.9),   # fuori range
                _ItemType(index=1,  relevance_score=0.5),
            ])
    cohere.AsyncClientV2 = _ClientIndiceRotto
    c = nuovo_circle()
    out = asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=2))
    check(len(out) == 1 and out[0]["pattern_text"] == FINTI[1]["pattern_text"],
          "l'indice 99 (inesistente) e' scartato, resta solo quello valido")


def t7_modello_override_da_env():
    print("\n[7] COHERE_RERANK_MODEL sceglie il modello, senza toccare il codice")
    reset()
    os.environ["COHERE_API_KEY"]     = "finta"
    os.environ["COHERE_RERANK_MODEL"] = "rerank-v4.0-pro"
    c = nuovo_circle()
    asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=1))
    check(CHIAMATE[0]["model"] == "rerank-v4.0-pro",
          "il modello passato e' quello dell'env, non il default silenzioso")
    del os.environ["COHERE_RERANK_MODEL"]


def t8_niente_ruolo_llm_coinvolto():
    print("\n[8] Non tocca piu' self.smug.roles (niente ruolo 'consul' richiesto)")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    c = nuovo_circle()
    check(c.smug.roles == {},
          "il ruolo 'consul' resta deliberatamente vuoto nel finto smug...")
    out = asyncio.run(c._consul_rerank_patterns("query", FINTI, top_n=2))
    check(len(out) == 2,
          "...eppure il rerank funziona lo stesso: non dipende piu' da smug.roles")


def t9_client_cachato_non_uno_per_chiamata():
    print("\n[9] Il client Cohere e' UNO per Circle, non un handshake per turno")
    reset()
    os.environ["COHERE_API_KEY"] = "finta"
    c = nuovo_circle()
    asyncio.run(c._consul_rerank_patterns("query uno", FINTI, top_n=1))
    asyncio.run(c._consul_rerank_patterns("query due", FINTI, top_n=1))
    asyncio.run(c._consul_rerank_patterns("query tre", FINTI, top_n=1))
    check(len(CHIAMATE) == 3, "tre chiamate di rerank sono partite davvero")
    check(len(CLIENT_COSTRUITI) == 1,
          "UNA sola istanza di AsyncClientV2 costruita per tre chiamate -- "
          "prima riapriva un handshake TLS ogni turno, trovato da un audit esterno",
          f"istanze costruite={len(CLIENT_COSTRUITI)}")


if __name__ == "__main__":
    print("=" * 70)
    print("CONSUL RERANK -> COHERE -- banco avversariale, zero chiavi")
    print("=" * 70)
    for t in (t1_niente_chiave_fallisce_aperto, t2_lotto_piccolo_salta_la_chiamata,
              t3_chiamata_vera_mappatura_e_punteggio, t4_taglio_esatto_su_fixture_vero,
              t4b_frontmatter_spogliato, t4c_env_malformato_fallisce_aperto_non_crasha,
              t4d_documento_vuoto_non_disallinea, t5_fallisce_aperto_su_errore_cohere,
              t6_risposta_con_indice_fuori_range, t7_modello_override_da_env,
              t8_niente_ruolo_llm_coinvolto, t9_client_cachato_non_uno_per_chiamata):
        try:
            t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(False, f"{t.__name__} e' morto: {e!r}")

    print("\n" + "=" * 70)
    ko = ESITI.count(False)
    print(f"{len(ESITI)} controlli -- {'TUTTO VERDE' if not ko else f'{ko} FALLIMENTI'}")
    sys.exit(1 if ko else 0)

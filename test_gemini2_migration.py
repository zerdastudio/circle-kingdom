#!/usr/bin/env python3
"""
test_gemini2_migration.py -- La migrazione a gemini-embedding-2 fa quello che dice?

ZERO chiavi, ZERO rete: si finge SOLO google.genai.Client, tutto il resto
(types.Content, types.Part, types.EmbedContentConfig, types.EmbedContentResponse)
e' il pacchetto VERO installato -- cosi' il banco verifica anche che gli oggetti
che costruisco sopravvivano alla validazione Pydantic reale, non solo alla
mia idea di come dovrebbero essere fatti.

Si prova la PREMESSA che ha causato la riscrittura, non solo il meccanismo:
  - gemini-embedding-2 aggrega input multipli non-Content in un solo vettore
    (dimostrato qui SENZA il fix, poi dimostrato che il fix lo evita)
  - task_type non arriva mai a un embed_content per -2
  - il prefisso e' ESATTO ("task: search result | query: ", "title: none | text: ")
  - gemini-embedding-001 non e' toccato: stesso comportamento di prima
  - il nome del modello non porta piu' "models/"
"""
import asyncio, os, sys, tempfile
import elder_memory as em
from google.genai import types

ESITI = []
CHIAMATE = []   # ogni entry: dict(model=, contents=, config=)


def check(ok, testo, extra=""):
    ESITI.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


class _FakeModels:
    def embed_content(self, *, model, contents, config=None):
        CHIAMATE.append(dict(model=model, contents=contents, config=config))
        n = len(contents) if isinstance(contents, list) else 1
        # Vettori della dimensione VERA dello schema (EMBEDDING_DIM), non un
        # numero comodo: altrimenti un test che passa dal DB vero (t8) fallisce
        # per un motivo che non ha niente a che fare con la migrazione.
        return types.EmbedContentResponse(
            embeddings=[types.ContentEmbedding(values=[float(i)] * em.EMBEDDING_DIM)
                        for i in range(n)]
        )


class _FakeClient:
    def __init__(self, *, api_key=None):
        self.api_key = api_key
        self.models = _FakeModels()


import google.genai as _genai
_genai.Client = _FakeClient
os.environ["GEMINI_API_KEY"] = "finta-non-serve"


def reset():
    CHIAMATE.clear()


def t1_default_e_nome_modello():
    print("\n[1] Default e nome del modello")
    reset()
    if "GEMINI_EMBEDDING_MODEL" in os.environ:
        del os.environ["GEMINI_EMBEDDING_MODEL"]
    check(em._gemini_model_id() == "gemini-embedding-2",
          "default e' gemini-embedding-2, non piu' 001",
          em._gemini_model_id())
    check(not em._gemini_model_id().startswith("models/"),
          "nessun prefisso 'models/' (apparteneva alla SDK vecchia)")
    check(em._is_gemini2("gemini-embedding-2") is True, "_is_gemini2 riconosce -2")
    check(em._is_gemini2("gemini-embedding-001") is False, "_is_gemini2 riconosce -001")


def t2_prefissi_esatti():
    print("\n[2] I prefissi sono ESATTI (non un trattino inventato)")
    check(em._gemini2_query_prefix("ciao") == "task: search result | query: ciao",
          "query: 'task: search result | query: {content}'",
          em._gemini2_query_prefix("ciao"))
    check(em._gemini2_document_prefix("ciao") == "title: none | text: ciao",
          "documento senza titolo: 'title: none | text: {content}'",
          em._gemini2_document_prefix("ciao"))
    check(em._gemini2_document_prefix("ciao", title="X") == "title: X | text: ciao",
          "documento con titolo: rispetta il titolo passato")


def t3_singolo_gemini2_niente_task_type():
    print("\n[3] Chiamata singola su -2: niente task_type, testo prefissato")
    reset()
    os.environ["GEMINI_EMBEDDING_MODEL"] = "gemini-embedding-2"
    v = em._embed_gemini_sync("il mio pattern", task_type="RETRIEVAL_QUERY")
    call = CHIAMATE[-1]
    check(call["config"].task_type is None,
          "task_type NON e' stato messo nel config (per -2 e' ignorato dal backend)",
          f"task_type={call['config'].task_type!r}")
    check(call["contents"] == "task: search result | query: il mio pattern",
          "il testo inviato porta il prefisso query corretto",
          repr(call["contents"]))
    check(em._stamp_of(v) == "gemini:gemini-embedding-2",
          "il timbro riporta il modello vero usato")

    reset()
    v = em._embed_gemini_sync("il mio pattern", task_type="RETRIEVAL_DOCUMENT")
    check(CHIAMATE[-1]["contents"] == "title: none | text: il mio pattern",
          "lato documento: prefisso 'title: none | text:'",
          repr(CHIAMATE[-1]["contents"]))


def t4_singolo_gemini001_comportamento_invariato():
    print("\n[4] Chiamata singola su -001 (override esplicito): comportamento di prima")
    reset()
    os.environ["GEMINI_EMBEDDING_MODEL"] = "gemini-embedding-001"
    v = em._embed_gemini_sync("il mio pattern", task_type="RETRIEVAL_QUERY")
    call = CHIAMATE[-1]
    check(call["config"].task_type == "RETRIEVAL_QUERY",
          "task_type ARRIVA nel config per -001 (nativo, non deprecato per questo modello)")
    check(call["contents"] == "il mio pattern",
          "il testo NON viene prefissato per -001 (il prefisso serve solo a -2)",
          repr(call["contents"]))
    check(em._stamp_of(v) == "gemini:gemini-embedding-001", "timbro corretto per -001")


def t5_il_bug_esiste_davvero_senza_il_fix():
    print("\n[5] DIMOSTRAZIONE: senza Content separati, -2 fonde il lotto (il bug vero)")
    reset()
    from google.genai import _transformers as t
    contents_grezzi = ["pattern uno", "pattern due", "pattern tre"]
    normalizzati = t.t_contents(contents_grezzi)
    check(len(normalizzati) == 1,
          "3 stringhe grezze diventano 1 solo Content (l'accorpamento e' reale)",
          f"len(normalizzati)={len(normalizzati)}")
    check(len(normalizzati[0].parts) == 3,
          "...con le 3 Part tutte dentro quell'unico Content",
          f"parts={len(normalizzati[0].parts)}")
    print("       (questo e' esattamente cio' che _embed_gemini_batch_sync NON fa piu')")


def t6_batch_gemini2_un_content_per_testo():
    print("\n[6] Il fix: batch su -2 produce N embedding per N testi, non 1")
    reset()
    os.environ["GEMINI_EMBEDDING_MODEL"] = "gemini-embedding-2"
    testi = ["pattern uno", "pattern due", "pattern tre"]
    out = em._embed_gemini_batch_sync(testi, task_type="RETRIEVAL_DOCUMENT")
    check(len(out) == 3, "tornano 3 vettori per 3 testi in ingresso", f"n={len(out)}")

    call = CHIAMATE[-1]
    check(isinstance(call["contents"], list) and len(call["contents"]) == 3,
          "sono stati inviati 3 oggetti separati, non 1 lista di stringhe grezze")
    check(all(isinstance(c, types.Content) for c in call["contents"]),
          "ogni elemento e' un vero types.Content (sopravvive alla validazione Pydantic)")
    check(all(len(c.parts) == 1 for c in call["contents"]),
          "ogni Content porta ESATTAMENTE una Part (nessun accorpamento residuo)")

    testi_inviati = [c.parts[0].text for c in call["contents"]]
    attesi = [em._gemini2_document_prefix(t) for t in testi]
    check(testi_inviati == attesi,
          "i testi dentro le Part hanno il prefisso documento corretto, in ordine",
          repr(testi_inviati))

    check(all(v.embed_model == "gemini:gemini-embedding-2" for v in out),
          "ogni vettore del lotto porta il timbro")


def t7_batch_gemini001_lista_grezza_invariata():
    print("\n[7] Batch su -001: lista grezza come prima (nessuna regressione)")
    reset()
    os.environ["GEMINI_EMBEDDING_MODEL"] = "gemini-embedding-001"
    testi = ["pattern uno", "pattern due"]
    out = em._embed_gemini_batch_sync(testi, task_type="RETRIEVAL_QUERY")
    call = CHIAMATE[-1]
    check(call["contents"] == testi,
          "-001 riceve ancora la lista di stringhe grezze, non Content avvolti")
    check(call["config"].task_type == "RETRIEVAL_QUERY",
          "-001 continua a mandare task_type nativo")
    check(len(out) == 2, "2 testi -> 2 vettori", f"n={len(out)}")


def t8_end_to_end_su_wisdommemory():
    print("\n[8] End-to-end: add_pattern con la SDK vera (Client finto)")
    reset()
    os.environ["GEMINI_EMBEDDING_MODEL"] = "gemini-embedding-2"
    p = tempfile.mktemp(suffix=".db")

    async def go():
        mem = em.WisdomMemory(p)
        await mem.add_pattern("pp1", "un pattern qualsiasi sul rerank",
                              em.Domain.CROSS_DOMAIN, certified=True)
        row = mem.conn.execute(
            "SELECT embed_model, embed_dims FROM wisdom_patterns WHERE id='pp1'"
        ).fetchone()
        mem.close()
        return row

    row = asyncio.run(go())
    check(row["embed_model"] == "gemini:gemini-embedding-2",
          "add_pattern scrive il timbro giusto passando dalla SDK vera",
          row["embed_model"])
    check(row["embed_dims"] == em.EMBEDDING_DIM,
          "le dimensioni salvate combaciano con EMBEDDING_DIM", row["embed_dims"])
    check(CHIAMATE[-1]["contents"].startswith("title: none | text:"),
          "add_pattern ha usato il prefisso DOCUMENTO, non quello query",
          repr(CHIAMATE[-1]["contents"])[:60])
    os.unlink(p)


if __name__ == "__main__":
    print("=" * 70)
    print("MIGRAZIONE gemini-embedding-2 -- banco avversariale, zero chiavi")
    print("=" * 70)
    for t in (t1_default_e_nome_modello, t2_prefissi_esatti,
              t3_singolo_gemini2_niente_task_type,
              t4_singolo_gemini001_comportamento_invariato,
              t5_il_bug_esiste_davvero_senza_il_fix,
              t6_batch_gemini2_un_content_per_testo,
              t7_batch_gemini001_lista_grezza_invariata,
              t8_end_to_end_su_wisdommemory):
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

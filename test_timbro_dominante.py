#!/usr/bin/env python3
"""
test_timbro_dominante.py -- La guardia sul timbro (query vs dominante) fa
quello che dice, e non blocca mai il recupero?

Trovato da un audit esterno come "il miglioramento aperto col rapporto
valore/righe piu' alto": il timbro dice CHI ha scritto ogni riga, ma niente
lo leggeva al momento del recupero. Se il ripiego Gemini->Cohere->OpenAI
scatta, il quesito finisce in uno spazio vettoriale diverso da quello delle
righe salvate -- le distanze diventano rumore, in silenzio.

ZERO chiavi, ZERO rete: embedder finto, DB temporanei, log catturato per
davvero (un handler vero attaccato al logger vero del modulo, non una
supposizione su cosa "dovrebbe" loggare).
"""
import asyncio, logging, math, os, random, sys, tempfile
import elder_memory as em

ESITI = []


def check(ok, testo, extra=""):
    ESITI.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


class _CatturaLog(logging.Handler):
    def __init__(self):
        super().__init__()
        self.record = []

    def emit(self, record):
        self.record.append(record.getMessage())


def unit_random(seed, dim=None):
    dim = dim or em.EMBEDDING_DIM
    r = random.Random(seed)
    v = [r.gauss(0, 1) for _ in range(dim)]
    n = math.sqrt(sum(x * x for x in v))
    return [x / n for x in v]


def t1_nessuna_riga_timbrata_nessun_warning():
    print("\n[1] DB senza righe timbrate: _timbro_dominante() torna None, zero warning")
    cattura = _CatturaLog()
    em.logger.addHandler(cattura)
    try:
        p = tempfile.mktemp(suffix=".db")

        def senza_timbro(text, task_type="RETRIEVAL_DOCUMENT"):
            return unit_random(hash(text) & 0xFFFF)  # nessun _mark: niente timbro
        em._embed_sync = senza_timbro

        async def go():
            mem = em.WisdomMemory(p)
            for i in range(5):
                await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                      certified=True)
            dominante = await mem._timbro_dominante()
            out = await mem.retrieve("quesito", em.Domain.CROSS_DOMAIN, top_k=3,
                                     max_distance=99.0)
            mem.close()
            return dominante, out

        dominante, out = asyncio.run(go())
        check(dominante is None,
              "nessuna riga timbrata (embedder finto senza _mark) -> dominante None",
              dominante)
        check(len(out) == 3, "il recupero funziona comunque", len(out))
        check(len(cattura.record) == 0,
              "zero warning: non c'e' materiale per un confronto, quindi non se ne inventa uno",
              cattura.record)
        os.unlink(p)
    finally:
        em.logger.removeHandler(cattura)


def t2_timbro_uguale_nessun_warning():
    print("\n[2] Timbro query == timbro dominante: nessun warning")
    cattura = _CatturaLog()
    em.logger.addHandler(cattura)
    try:
        p = tempfile.mktemp(suffix=".db")

        def stesso_modello(text, task_type="RETRIEVAL_DOCUMENT"):
            return em._mark(unit_random(hash(text) & 0xFFFF), "gemini:gemini-embedding-2")
        em._embed_sync = stesso_modello

        async def go():
            mem = em.WisdomMemory(p)
            for i in range(6):
                await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                      certified=True)
            out = await mem.retrieve("quesito", em.Domain.CROSS_DOMAIN, top_k=3,
                                     max_distance=99.0)
            mem.close()
            return out

        out = asyncio.run(go())
        check(len(out) == 3, "il recupero funziona", len(out))
        check(len(cattura.record) == 0,
              "stesso modello per query e righe salvate: zero warning", cattura.record)
        os.unlink(p)
    finally:
        em.logger.removeHandler(cattura)


def t3_timbro_diverso_warning_vero():
    print("\n[3] Timbro query != dominante: warning REALE, ma il recupero NON si blocca")
    cattura = _CatturaLog()
    em.logger.addHandler(cattura)
    try:
        p = tempfile.mktemp(suffix=".db")

        # Le righe salvate: tutte da "gemini:gemini-embedding-2" (8 righe),
        # cosi' il dominante e' inequivocabile.
        def modello_gemini(text, task_type="RETRIEVAL_DOCUMENT"):
            return em._mark(unit_random(hash(text) & 0xFFFF), "gemini:gemini-embedding-2")
        em._embed_sync = modello_gemini

        async def popola():
            mem = em.WisdomMemory(p)
            for i in range(8):
                await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                      certified=True)
            mem.close()
        asyncio.run(popola())

        # Ora il quesito arriva da un ALTRO modello -- il ripiego e' scattato.
        def modello_cohere(text, task_type="RETRIEVAL_QUERY"):
            return em._mark(unit_random(hash(text) & 0xFFFF), "cohere:embed-v4.0")
        em._embed_sync = modello_cohere

        async def cerca():
            mem = em.WisdomMemory(p)
            out = await mem.retrieve("quesito", em.Domain.CROSS_DOMAIN, top_k=3,
                                     max_distance=99.0)
            mem.close()
            return out
        out = asyncio.run(cerca())

        check(len(out) == 3,
              "il recupero COMPLETA comunque -- e' un campanello, non un cancello",
              len(out))
        check(len(cattura.record) >= 1,
              "almeno un warning e' stato loggato DAVVERO (handler vero, non una supposizione)",
              cattura.record)
        msg = cattura.record[0] if cattura.record else ""
        check("gemini:gemini-embedding-2" in msg and "cohere:embed-v4.0" in msg,
              "il messaggio nomina ENTRAMBI i modelli in conflitto, non un avviso generico",
              msg[:120])
        os.unlink(p)
    finally:
        em.logger.removeHandler(cattura)


def t4_cache_non_richiede_la_query_ogni_volta():
    print("\n[4] _timbro_dominante() e' cachato: una sola query aggregata per istanza")
    p = tempfile.mktemp(suffix=".db")

    def modello(text, task_type="RETRIEVAL_DOCUMENT"):
        return em._mark(unit_random(hash(text) & 0xFFFF), "gemini:gemini-embedding-2")
    em._embed_sync = modello

    CHIAMATE_DB = {"n": 0}

    async def go():
        mem = em.WisdomMemory(p)
        for i in range(5):
            await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                  certified=True)

        vera_run_db = mem._run_db
        async def _contata(fn):
            CHIAMATE_DB["n"] += 1
            return await vera_run_db(fn)
        mem._run_db = _contata

        await mem._timbro_dominante()
        n1 = CHIAMATE_DB["n"]
        await mem._timbro_dominante()
        await mem._timbro_dominante()
        n2 = CHIAMATE_DB["n"]
        mem.close()
        return n1, n2

    n1, n2 = asyncio.run(go())
    check(n1 == 1, "la prima chiamata esegue la query aggregata", n1)
    check(n2 == n1, "le chiamate successive usano la cache, zero query in piu'",
          f"n1={n1} n2={n2}")
    os.unlink(p)


def t5_retrieve_broad_ha_la_stessa_guardia():
    print("\n[5] retrieve_broad() ha la stessa guardia, non solo retrieve()")
    cattura = _CatturaLog()
    em.logger.addHandler(cattura)
    try:
        p = tempfile.mktemp(suffix=".db")

        def modello_gemini(text, task_type="RETRIEVAL_DOCUMENT"):
            return em._mark(unit_random(hash(text) & 0xFFFF), "gemini:gemini-embedding-2")
        em._embed_sync = modello_gemini

        async def popola():
            mem = em.WisdomMemory(p)
            for i in range(6):
                await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                      certified=True)
            mem.close()
        asyncio.run(popola())

        def modello_openai(text, task_type="RETRIEVAL_QUERY"):
            return em._mark(unit_random(hash(text) & 0xFFFF), "openai:text-embedding-3-large")
        em._embed_sync = modello_openai

        async def cerca():
            mem = em.WisdomMemory(p)
            out = await mem.retrieve_broad("quesito", top_k=3, max_distance=99.0)
            mem.close()
            return out
        out = asyncio.run(cerca())

        check(len(out) == 3, "retrieve_broad completa comunque", len(out))
        check(len(cattura.record) >= 1,
              "retrieve_broad logga il mismatch esattamente come retrieve", cattura.record)
        os.unlink(p)
    finally:
        em.logger.removeHandler(cattura)


if __name__ == "__main__":
    print("=" * 70)
    print("TIMBRO DOMINANTE -- guardia query-vs-tabella, banco avversariale")
    print("=" * 70)
    for t in (t1_nessuna_riga_timbrata_nessun_warning, t2_timbro_uguale_nessun_warning,
              t3_timbro_diverso_warning_vero, t4_cache_non_richiede_la_query_ogni_volta,
              t5_retrieve_broad_ha_la_stessa_guardia):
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

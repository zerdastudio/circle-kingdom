#!/usr/bin/env python3
"""
BANCO A CHIAVI VERE — embedding, memoria vettoriale, rerank.

Questo banco costa soldi e tocca la rete. Tutto il resto dei banchi del
progetto e' offline: questo esiste per le cose che offline NON si possono
sapere.

  - Un livello della catena puo' essere MORTO e nessuno se ne accorge, perche'
    il livello sopra funziona e il ripiego non viene mai esercitato. E'
    esattamente com'e' vissuto il ripiego Cohere fino al 30/07: rotto dalla
    nascita, invisibile. Perciò qui ogni livello si prova FORZATO, da solo.
  - Un embedding finto restituisce numeri. Solo uno vero dice se quei numeri
    DISCRIMINANO, cioè se due testi simili finiscono vicini e uno diverso
    lontano. Nessun banco offline puo' rispondere.
  - sqlite-vec col coseno su vettori veri, non su [0.1]*1024.

## Due regole prese dagli errori di test_k2.py

1. NON TOCCA MAI I DB VERI. Ogni scrittura va in una cartella temporanea,
   cancellata nel finally. test_k2.py scriveva pattern `k2-test-*` nei DB di
   produzione e non li ripuliva.
2. ESCE 1 SE QUALCOSA FALLISCE. test_k2.py usciva sempre 0, quindi nessuna
   pipeline poteva accorgersene.

## Terza regola, di questo banco

Uno SALTATO non e' un verde. Se non c'e' una chiave, il livello si dichiara
SALTATO e il riepilogo lo conta a parte; se non e' stato esercitato NIENTE,
l'uscita e' 2 e non 0 — un banco che non ha provato nulla non deve poter
sembrare passato.

## Uso

    python3 test_reale_embedding.py --dry     # cosa proverebbe, spesa zero
    python3 test_reale_embedding.py           # tutto il provabile
    python3 test_reale_embedding.py --solo 3  # una sezione sola

Le chiavi: se non sono gia' esportate, il banco legge da solo `_env.k2` accanto a se'.
Quelle che cerca:
GEMINI_API_KEY / GOOGLE_API_KEY, OPENAI_API_KEY, COHERE_API_KEY.
Nessuna chiave viene stampata, mai — solo presente/assente.

Spesa attesa a giro completo: una ventina di chiamate di embedding piu' un
rerank. Con i modelli dichiarati negli env siamo sotto il centesimo; il banco
conta le chiamate e le stampa alla fine, così il conto lo verifichi tu.
"""
import asyncio
import math
import os
import re
import shutil
import sys
import tempfile

VERDE, ROSSO, GIALLO, GRIGIO, FINE = "\033[92m", "\033[91m", "\033[93m", "\033[2m", "\033[0m"

_esiti = []      # (nome, "ok" | "fail" | "skip", dettaglio)
_chiamate = 0    # chiamate di rete contate a mano


def ok(nome, dettaglio=""):
    _esiti.append((nome, "ok", dettaglio))
    print(f"  {VERDE}ok  {FINE} {nome}" + (f"  {GRIGIO}[{dettaglio}]{FINE}" if dettaglio else ""))


def fail(nome, dettaglio=""):
    _esiti.append((nome, "fail", dettaglio))
    print(f"  {ROSSO}FAIL{FINE} {nome}" + (f"  {GRIGIO}[{dettaglio}]{FINE}" if dettaglio else ""))


def chk(nome, cond, dettaglio=""):
    (ok if cond else fail)(nome, dettaglio)
    return bool(cond)


def salta(nome, perche):
    _esiti.append((nome, "skip", perche))
    print(f"  {GIALLO}salt{FINE} {nome}  {GRIGIO}({perche}){FINE}")


def testa(titolo):
    print(f"\n{titolo}")


# ── CHIAVI E LIVELLI ─────────────────────────────────────────────────────────

def carica_env():
    """Carica `_env.k2` (o `.env.k2`) se le chiavi non sono gia' nell'ambiente.

    Le chiavi si esportano nell'ambiente, o si mettono in `_env.k2` accanto a
    questo file.

    Senza questo, il caso piu' probabile al primo lancio e' "dice che non ho
    chiavi" con le chiavi a un metro di distanza, nel file accanto. Non
    sovrascrive MAI una variabile gia' esportata: se hai esportato a mano una
    chiave diversa da quella nel file, vince la tua.

    Legge solo righe `NOME=valore`, ignora commenti e righe vuote, e toglie le
    virgolette. Nessun valore viene stampato, qui e in tutto il file.
    """
    for nome in ("_env.k2", ".env.k2", "_env.k2models", ".env.k2models"):
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), nome)
        if not os.path.exists(p):
            continue
        try:
            with open(p, encoding="utf-8") as f:
                for riga in f:
                    riga = riga.strip()
                    if not riga or riga.startswith("#") or "=" not in riga:
                        continue
                    k, _, v = riga.partition("=")
                    k = k.strip()
                    if k and k not in os.environ:
                        os.environ[k] = v.strip().strip('"').strip("'")
        except Exception as e:
            print(f"  {GIALLO}avviso: non sono riuscito a leggere {nome}: {e}{FINE}")


def _segnaposto(v):
    """Una chiave che non e' una chiave. La copia di sviluppo del progetto tiene
    `XXX` negli env (le vere stanno nel container): senza questo riconoscimento
    un lancio dalla cartella sbagliata da' tre errori di autenticazione e sembra
    che siano rotti i provider. Non guarda il contenuto oltre la forma."""
    if not v:
        return False
    v = v.strip()
    return (len(v) < 12
            or re.fullmatch(r"[Xx]+|<.*>|(?i:changeme|todo|placeholder|finta|dummy|test).*", v)
            is not None)


def chiavi():
    """Quali livelli sono provabili. Non stampa mai il contenuto, solo la forma."""
    g = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    o = os.environ.get("OPENAI_API_KEY")
    c = os.environ.get("COHERE_API_KEY")
    return {"gemini": bool(g) and not _segnaposto(g),
            "openai": bool(o) and not _segnaposto(o),
            "cohere": bool(c) and not _segnaposto(c)}


def chiavi_segnaposto():
    """Presenti ma finte — da distinguere da assenti, o l'utente cerca nel posto
    sbagliato."""
    return {
        "gemini": _segnaposto(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")),
        "openai": _segnaposto(os.environ.get("OPENAI_API_KEY")),
        "cohere": _segnaposto(os.environ.get("COHERE_API_KEY")),
    }


def distanza_coseno(a, b):
    """1 - cos. Calcolata qui e non da sqlite-vec: la sezione 1 deve misurare
    l'EMBEDDING, non l'indice. L'indice lo misura la sezione 5."""
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(x * x for x in b))
    if na == 0 or nb == 0:
        return float("nan")
    return 1.0 - sum(x * y for x, y in zip(a, b)) / (na * nb)


# ── 1. OGNI LIVELLO DELLA CATENA, FORZATO E DA SOLO ──────────────────────────
async def sez1_livelli(em):
    global _chiamate
    testa("[1] Ogni livello della catena, forzato e da solo")
    print(f"  {GRIGIO}EMBED_DIMS dichiarato: {em.EMBEDDING_DIM}{FINE}")
    disponibili = chiavi()
    vettori = {}
    prima = os.environ.get("EMBED_PROVIDER")
    TESTO = "Il grade pin della box copre le figure del cerchio ma non il Consul."
    try:
        for livello in ("gemini", "openai", "cohere"):
            if not disponibili[livello]:
                salta(f"livello {livello}", "chiave assente")
                continue
            os.environ["EMBED_PROVIDER"] = livello
            try:
                v = await em.get_embedding(TESTO, task_type="RETRIEVAL_DOCUMENT")
                _chiamate += 1
            except Exception as e:
                fail(f"livello {livello}: risponde", f"{type(e).__name__}: {str(e)[:110]}")
                continue
            vettori[livello] = v
            ok(f"livello {livello}: risponde", f"{len(v)} dimensioni")
            chk(f"livello {livello}: dimensioni = EMBED_DIMS",
                len(v) == em.EMBEDDING_DIM, f"{len(v)} vs {em.EMBEDDING_DIM}")
            finiti = all(isinstance(x, float) and math.isfinite(x) for x in v)
            chk(f"livello {livello}: numeri finiti, non tutti zero",
                finiti and any(x != 0.0 for x in v))
            # IL controllo che smaschera un ripiego morto: il timbro deve
            # nominare il livello che ha DAVVERO risposto. Se Gemini cade e
            # risponde Cohere, il timbro dice cohere — ed e' l'unico modo di
            # accorgersene senza leggere i log.
            timbro = em._stamp_of(v) or ""
            chk(f"livello {livello}: il timbro nomina chi ha risposto",
                timbro.startswith(livello), f"timbro={timbro or 'ASSENTE'}")
    finally:
        if prima is None:
            os.environ.pop("EMBED_PROVIDER", None)
        else:
            os.environ["EMBED_PROVIDER"] = prima

    # Due livelli vivi con dimensioni diverse non possono coabitare nella
    # stessa tabella vec: e' il guasto del §6 (mismatch in migrazione).
    if len(vettori) >= 2:
        lung = {k: len(v) for k, v in vettori.items()}
        chk("tutti i livelli vivi concordano sulle dimensioni",
            len(set(lung.values())) == 1, str(lung))
    else:
        salta("accordo sulle dimensioni fra livelli", "meno di due livelli vivi")

    # La guardia che il 30/07 esisteva e nessuno chiamava.
    if disponibili["cohere"]:
        valide = em._COHERE_VALID_DIMS
        if em.EMBEDDING_DIM in valide:
            ok("EMBED_DIMS e' compatibile con Cohere embed-v4", f"{em.EMBEDDING_DIM} in {valide}")
            print(f"  {GRIGIO}      per esercitare la guardia: EMBED_DIMS=3072 "
                  f"python3 {os.path.basename(__file__)} --solo 1{FINE}")
        else:
            # Qui il ripiego Cohere fallira' con un 400: la guardia deve avere
            # avvisato quando il livello e' stato toccato, sopra.
            chk("EMBED_DIMS incompatibile: la guardia ha avvisato",
                em._dims_avvisato,
                f"{em.EMBEDDING_DIM} non in {valide}; avvisato={em._dims_avvisato}")
    return vettori


# ── 2. IL VETTORE DISCRIMINA (solo un embedding vero puo' dirlo) ─────────────
async def sez2_discrimina(em):
    global _chiamate
    testa("[2] I numeri discriminano: simile vicino, diverso lontano")
    A = "Il grade pin della box copre le figure del cerchio ma non il Consul."
    B = "Il pin del grade si applica alle figure; il Consul resta al grade globale."
    C = "La carbonara vuole guanciale, uovo, pecorino e pepe, mai la panna."
    try:
        va = await em.get_embedding(A, task_type="RETRIEVAL_DOCUMENT")
        vb = await em.get_embedding(B, task_type="RETRIEVAL_DOCUMENT")
        vc = await em.get_embedding(C, task_type="RETRIEVAL_DOCUMENT")
        _chiamate += 3
    except Exception as e:
        fail("i tre embedding di prova", f"{type(e).__name__}: {str(e)[:110]}")
        return
    d_vicino = distanza_coseno(va, vb)
    d_lontano = distanza_coseno(va, vc)
    ok("tre embedding ottenuti", f"vicino={d_vicino:.4f}  lontano={d_lontano:.4f}")
    chk("due parafrasi sono piu' vicine di due argomenti diversi",
        d_vicino < d_lontano, f"{d_vicino:.4f} < {d_lontano:.4f}")
    # Il margine conta: se la differenza e' nel rumore, il coseno non sta
    # separando niente e le soglie 0.25/0.45 non hanno senso su questo modello.
    chk("il margine non e' rumore (>= 0.05)",
        (d_lontano - d_vicino) >= 0.05, f"margine {d_lontano - d_vicino:.4f}")
    # E le soglie del dedup devono cadere FRA i due, o ADD/UPDATE/MERGE
    # decidono sempre allo stesso modo qualunque sia il testo.
    try:
        import muse
        u, m = muse.MUSE_DEDUP_UPDATE_DISTANCE, muse.MUSE_DEDUP_MERGE_DISTANCE
        chk("le soglie del dedup cadono fra i due casi misurati",
            d_vicino < m and d_lontano > u,
            f"vicino={d_vicino:.3f} UPDATE={u} MERGE={m} lontano={d_lontano:.3f}")
    except Exception as e:
        salta("soglie del dedup contro le distanze vere", f"muse non importabile: {e}")


# ── 3. QUERY E DOCUMENTO NON SONO LA STESSA COSA (dove e' dichiarato) ────────
async def sez3_asimmetria(em):
    global _chiamate
    testa("[3] task_type: query e documento, per come ogni livello lo dichiara")
    disponibili = chiavi()
    prima = os.environ.get("EMBED_PROVIDER")
    T = "come si taglia la spesa di una box pinnata a standard"
    try:
        if disponibili["gemini"]:
            os.environ["EMBED_PROVIDER"] = "gemini"
            try:
                q = await em.get_embedding(T, task_type="RETRIEVAL_QUERY")
                d = await em.get_embedding(T, task_type="RETRIEVAL_DOCUMENT")
                _chiamate += 2
                chk("gemini: query e documento danno vettori DIVERSI",
                    distanza_coseno(q, d) > 1e-6,
                    f"distanza fra i due = {distanza_coseno(q, d):.6f}")
            except Exception as e:
                fail("gemini: asimmetria query/documento", f"{type(e).__name__}: {str(e)[:100]}")
        else:
            salta("gemini: asimmetria query/documento", "chiave assente")

        if disponibili["openai"]:
            # Qui l'atteso e' l'OPPOSTO, e non e' un bug: il router chiama
            # _embed_openai_sync(text) SENZA task_type — text-embedding-3 non
            # usa prefissi. Il controllo esiste perche' se un giorno qualcuno
            # aggiunge un prefisso su questo livello, va saputo.
            os.environ["EMBED_PROVIDER"] = "openai"
            try:
                q = await em.get_embedding(T, task_type="RETRIEVAL_QUERY")
                d = await em.get_embedding(T, task_type="RETRIEVAL_DOCUMENT")
                _chiamate += 2
                chk("openai: query e documento coincidono, come dichiarato",
                    distanza_coseno(q, d) < 1e-6,
                    f"distanza fra i due = {distanza_coseno(q, d):.8f}")
            except Exception as e:
                fail("openai: query/documento", f"{type(e).__name__}: {str(e)[:100]}")
        else:
            salta("openai: query/documento", "chiave assente")
    finally:
        if prima is None:
            os.environ.pop("EMBED_PROVIDER", None)
        else:
            os.environ["EMBED_PROVIDER"] = prima


# ── 4. GIRO COMPLETO NEL DB — VETTORI VERI, DB TEMPORANEO ────────────────────
async def sez4_giro_db(em, cartella):
    global _chiamate
    testa("[4] Giro completo: scrivi, cerca, ritrova — su DB temporaneo")
    db = os.path.join(cartella, "prova_wisdom.db")
    m = em.WisdomMemory(db_path=db)
    try:
        D = em.Domain.CIRCLE_STRATEGY
        await m.add_pattern(
            "reale-1",
            "---\ndomain_tag: circle_strategy\n---\n\n# Il pin non copre il Consul\n\n"
            "Il grade pin di una box si applica alle figure del cerchio. Il Consul "
            "ha una catena propria e resta al grade globale, quindi un pin standard "
            "non e' un tetto sulla spesa della box.",
            D, certified=True)
        await m.add_pattern(
            "reale-2",
            "---\ndomain_tag: circle_strategy\n---\n\n# Ricetta della carbonara\n\n"
            "Guanciale, uovo, pecorino, pepe. Mai la panna.",
            D, certified=True)
        _chiamate += 2
        ok("due pattern scritti con embedding veri")

        trovati = await m.retrieve("il pin del grade e la spesa della box", D,
                                   top_k=5, min_confidence=0.0, max_distance=2.0)
        _chiamate += 1
        ids = [p["id"] for p in trovati]
        chk("la ricerca ritrova qualcosa", bool(trovati), f"{len(trovati)} risultati: {ids}")
        if trovati:
            chk("il pattern PERTINENTE e' il primo, non la carbonara",
                ids[0] == "reale-1", f"primo = {ids[0]}")
            d0 = trovati[0].get("distance")
            chk("la distanza c'e' ed e' un numero nel range del coseno",
                isinstance(d0, (int, float)) and 0.0 <= d0 <= 2.0, f"distance={d0}")

        larghi = await m.retrieve_broad("grade pin e Consul", top_k=10, max_distance=2.0)
        _chiamate += 1
        chk("retrieve_broad risponde", bool(larghi), f"{len(larghi)} risultati")

        # L'archivio, con un ri-embedding VERO: il fix del 30/07 scrive il blob
        # del vecchio vettore in una riga nuova, e offline si prova solo con
        # [0.1]*1024. Qui il blob e' vero e la colonna vec e' vera.
        await m.add_pattern("reale-0", "---\n---\n\n# Antenato\n\nIl pattern superato.",
                            D, certified=True)
        await m.add_pattern("reale-3", "---\n---\n\n# Erede\n\nIl pattern che supera l'antenato.",
                            D, certified=True, supersedes_id="reale-0")
        _chiamate += 2
        await m.update_pattern_text("reale-3",
                                    "---\n---\n\n# Erede, riscritto\n\nTesto nuovo dopo il MERGE.")
        _chiamate += 1
        arch = m.conn.execute(
            "SELECT id, supersedes_id, confirmation_count FROM wisdom_patterns "
            "WHERE id LIKE 'reale-3-arch-%'").fetchone()
        vivo = m.conn.execute(
            "SELECT supersedes_id FROM wisdom_patterns WHERE id='reale-3'").fetchone()
        chk("l'archivio esiste dopo un update con ri-embedding vero", arch is not None)
        if arch:
            chk("la catena regge: erede -> archivio -> antenato",
                vivo["supersedes_id"] == arch["id"] and arch["supersedes_id"] == "reale-0",
                f"erede->{vivo['supersedes_id']}  archivio->{arch['supersedes_id']}")
        # e la riga d'archivio deve essere ancora interrogabile dall'indice
        righe = m.conn.execute("SELECT COUNT(*) c FROM wisdom_patterns").fetchone()["c"]
        chk("nessuna riga persa per strada", righe == 5, f"{righe} righe (attese 5)")
    finally:
        try:
            m.close()
        except Exception:
            pass


# ── 5. IL RERANK, CON COHERE VERO ────────────────────────────────────────────
async def sez5_rerank():
    global _chiamate
    testa("[5] Rerank del Consul con Cohere vero")
    if not os.environ.get("COHERE_API_KEY"):
        salta("rerank Cohere", "COHERE_API_KEY assente")
        return
    import circle

    class _Ruolo:
        system_prompt = "b"

    class _Smug:
        def __init__(self):
            self.roles = {"consul": _Ruolo()}
            self.k2_grade_active = "standard"

        async def acomplete(self, *a, **k):
            raise AssertionError("il rerank non deve passare da un generatore")

    c = circle.Circle(_Smug(), elder_memory=None, scout=None, box_targets="k1")
    candidati = [
        {"id": "p1", "pattern_text": "La carbonara non vuole panna.", "distance": 0.10},
        {"id": "p2", "pattern_text": "Il grade pin copre le figure e non il Consul.", "distance": 0.20},
        {"id": "p3", "pattern_text": "Il meteo di domani a Palermo.", "distance": 0.30},
        {"id": "p4", "pattern_text": "Il Consul ha una catena di modelli propria.", "distance": 0.40},
    ]
    try:
        out = await c._consul_rerank_patterns("il grade pin e il Consul", candidati, top_n=2)
        _chiamate += 1
    except Exception as e:
        fail("il rerank risponde", f"{type(e).__name__}: {str(e)[:110]}")
        return
    ok("il rerank risponde", f"{len(out)} risultati")
    ids = [p["id"] for p in out]
    chk("torna esattamente top_n", len(out) == 2, str(ids))
    chk("nessun id duplicato o inventato",
        len(set(ids)) == len(ids) and set(ids) <= {"p1", "p2", "p3", "p4"}, str(ids))
    chk("il punteggio viene SCRITTO sui pattern, non calcolato e buttato",
        all("rerank_score" in p for p in out),
        str([round(p.get("rerank_score", -1), 3) for p in out]))
    chk("il riordino batte l'ordine di distanza (p2/p4 sopra p1/p3)",
        set(ids) == {"p2", "p4"}, f"scelti {ids} — per distanza sarebbero p1,p2")
    # fail-open: chiave sbagliata non deve rompere, deve tornare i primi top_n
    vera = os.environ["COHERE_API_KEY"]
    os.environ["COHERE_API_KEY"] = "chiave-sbagliata-di-proposito"
    try:
        await c.aclose()
        out2 = await c._consul_rerank_patterns("x", list(candidati), top_n=2)
        _chiamate += 1
        chk("chiave sbagliata: fallisce APERTO, torna i primi per distanza",
            [p["id"] for p in out2] == ["p1", "p2"], str([p["id"] for p in out2]))
    finally:
        os.environ["COHERE_API_KEY"] = vera
        await c.aclose()


# ── MAIN ─────────────────────────────────────────────────────────────────────
async def main():
    solo = None
    if "--solo" in sys.argv:
        solo = int(sys.argv[sys.argv.index("--solo") + 1])
    secco = "--dry" in sys.argv

    print("=" * 72)
    print("BANCO A CHIAVI VERE — embedding, memoria, rerank")
    print("=" * 72)
    prima = sum(chiavi().values())
    carica_env()
    dopo = sum(chiavi().values())
    if dopo > prima:
        print(f"\n{GRIGIO}chiavi caricate da _env.k2 (le variabili gia' esportate non sono state "
              f"toccate){FINE}")
    disponibili = chiavi()
    finte = chiavi_segnaposto()
    print("\nChiavi (il contenuto non viene mai stampato):")
    for k, v in disponibili.items():
        if v:
            stato = VERDE + "presente" + FINE
        elif finte[k]:
            stato = GIALLO + "SEGNAPOSTO — non e' una chiave vera" + FINE
        else:
            stato = GIALLO + "assente" + FINE
        print(f"  {k:8} {stato}")
    if not any(disponibili.values()):
        if any(finte.values()):
            print(f"\n{ROSSO}Le chiavi qui sono segnaposto: sei nella copia di sviluppo.{FINE}")
            print("Le chiavi vere stanno nel container — lancia questo banco li'.")
        else:
            print(f"\n{ROSSO}Nessuna chiave: non c'e' niente di reale da provare.{FINE}")
            print("Metti le chiavi in _env.k2 accanto a questo file, o esportale, e rilancia.")
        return 2
    if secco:
        print(f"\n{GRIGIO}--dry: mi fermo qui, spesa zero.{FINE}")
        print("Proverei: [1] i livelli forzati, [2] la discriminazione, "
              "[3] task_type, [4] il giro nel DB, [5] il rerank.")
        return 0

    import elder_memory as em
    cartella = tempfile.mkdtemp(prefix="banco_reale_")
    print(f"\n{GRIGIO}DB temporaneo in {cartella} — i DB veri non vengono toccati.{FINE}")
    try:
        if solo in (None, 1):
            await sez1_livelli(em)
        if solo in (None, 2):
            await sez2_discrimina(em)
        if solo in (None, 3):
            await sez3_asimmetria(em)
        if solo in (None, 4):
            await sez4_giro_db(em, cartella)
        if solo in (None, 5):
            await sez5_rerank()
    finally:
        shutil.rmtree(cartella, ignore_errors=True)
        print(f"\n{GRIGIO}cartella temporanea rimossa{FINE}")

    print("\n" + "=" * 72)
    n_ok = sum(1 for _, s, _ in _esiti if s == "ok")
    n_fail = sum(1 for _, s, _ in _esiti if s == "fail")
    n_skip = sum(1 for _, s, _ in _esiti if s == "skip")
    print(f"verdi {n_ok}   falliti {n_fail}   saltati {n_skip}   "
          f"chiamate di rete {_chiamate}")
    if n_fail:
        print(f"\n{ROSSO}FALLITI:{FINE}")
        for nome, s, det in _esiti:
            if s == "fail":
                print(f"  - {nome}" + (f"  [{det}]" if det else ""))
        return 1
    if n_ok == 0:
        # Uno SALTATO non e' un verde: un banco che non ha provato niente non
        # deve poter sembrare passato.
        print(f"\n{GIALLO}Niente e' stato esercitato: tutti saltati.{FINE}")
        return 2
    print(f"\n{VERDE}TUTTO VERDE su cio' che era provabile.{FINE}")
    if n_skip:
        print(f"{GIALLO}Attenzione: {n_skip} controlli saltati per chiavi assenti — "
              f"quei livelli restano NON provati.{FINE}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

#!/usr/bin/env python3
"""
test_domini_memoria.py — i domini della memoria vettoriale: un vocabolario solo,
e un dominio dichiarato-ma-non-ammesso che non ruba niente a nessuno.

Nasce dal §54 di DA_FARE (09/08). Tre cose che il banco tiene ferme:

  [1] IL VOCABOLARIO E' UNO SOLO. L'enum Domain e' scritto a mano in altri
      SEI punti (schema della Musa, due suoi prompt inline, due file .md,
      l'help del CLI dell'Eremita). La voce del DA_FARE ne elencava tre: chi
      avesse tolto un dominio seguendola ne avrebbe lasciati tre in piedi, e
      non se ne sarebbe accorto perche' _detect_domain degrada un valore
      ignoto a cross_domain SENZA sollevare. Qui si confrontano tutti.

  [2] VINCE IL PRIMO RAMO *AMMESSO*. Un dominio che nessuna box ammette non
      deve poter dirottare una query su cross_domain. Misurato il 09/08 prima
      del fix: "the oracle prompt for the queen" in box 'kingdom' tornava
      CROSS_DOMAIN invece di CIRCLE_STRATEGY (colpa di "prompt" -> video_image).

  [3] IL RITIRO NON ROMPE NIENTE. Una riga gia' scritta con un dominio
      ritirato resta leggibile, esce dalle retrieve() per dominio e resta
      dentro retrieve_broad(): parcheggiata, non persa.

Offline: nessuna chiave, nessuna rete, nessun DB di produzione toccato.

  python test_domini_memoria.py
"""
from __future__ import annotations
import os, re, sys, math, time, shutil, random, asyncio, logging, tempfile
from pathlib import Path

logging.disable(logging.CRITICAL)

TMP = tempfile.mkdtemp(prefix="domini_")
os.environ["ELDER_WISDOM_DB"]   = os.path.join(TMP, "global.db")
os.environ["CIRCLE_KINGDOM_DB"] = os.path.join(TMP, "monk.db")
os.environ["CIRCLE_MAIL_DIR"]   = os.path.join(TMP, "mail")
os.environ["TEMPLE_ROOT"]       = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_TRANSCRIPT_DIR"] = os.path.join(TMP, "museboxes")
for k in ("GEMINI_API_KEY", "OPENAI_API_KEY", "COHERE_API_KEY"):
    os.environ.setdefault(k, "offline-dummy")

RADICE = Path(__file__).parent
GREEN, RED, DIM, RST = "\033[92m", "\033[91m", "\033[2m", "\033[0m"
_R: list[tuple] = []
_SEZ = ""


def chk(nome, cond, detail=""):
    _R.append((bool(cond), _SEZ, nome, detail))
    mark = f"{GREEN}PASS{RST}" if cond else f"{RED}FAIL{RST}"
    print(f"  {mark}  {nome}" + (f"   {DIM}[{detail}]{RST}" if detail else ""))


def head(n, titolo):
    global _SEZ
    _SEZ = n
    print(f"\n[{n}] {titolo}")


# ── [1] UN VOCABOLARIO SOLO ───────────────────────────────────────────────────
# I sei punti che riscrivono l'enum a mano. Se ne nasce un settimo, si aggiunge
# QUI — ed e' l'unico posto in cui aggiungerlo, perche' e' l'unico che rilegge.
PUNTI_VOCABOLARIO = [
    ("muse.py",                          2),   # MUSE_FINALIZE_SCHEMA_V2 + prompt inline
    ("hermit.py",                        2),   # prompt inline + help del --domain
    ("prompt_elder_muse_propose.md",     1),
    ("prompt_elder_muse_finalize_v2.md", 1),
]
# Una lista di domini a barre: almeno tre voci, per non catturare per sbaglio
# una alternanza qualsiasi in una regex o in un help.
_LISTA = re.compile(r"(?:[a-z_]{4,}\|){2,}[a-z_]{4,}")


def sezione_1_vocabolario(vivi: set[str]):
    head(1, "Un vocabolario solo — i sei punti scritti a mano concordano con l'enum")
    for nome, attese in PUNTI_VOCABOLARIO:
        p = RADICE / nome
        if not p.exists():
            chk(f"{nome} presente", False, "file non trovato")
            continue
        testo = p.read_text(encoding="utf-8")
        liste = _LISTA.findall(testo)
        chk(f"{nome}: {attese} lista/e di domini", len(liste) == attese,
            f"trovate {len(liste)}")
        for l in liste:
            chk(f"{nome}: la lista combacia con l'enum", set(l.split("|")) == vivi, l)

    # Nessun dominio ritirato sopravvive come VALORE (le citazioni in prosa dei
    # commenti sono un'altra cosa: spiegano il ritiro, e devono restare).
    ritirati = ["old_content", "video_image"]
    for r in ritirati:
        colpevoli = []
        for f in sorted(RADICE.glob("*.py")) + sorted(RADICE.glob("*.md")):
            if f.name.startswith(("NOTA_", "NOTE_", "RELEASE_", "dafare", "DA_FARE")):
                continue          # la memoria storica del regno non si pota (dafare: DA_FARE fino al 20/10)
            if f.name == Path(__file__).name:
                continue          # questo banco DEVE nominarli: e' il suo mestiere
            t = f.read_text(encoding="utf-8", errors="ignore")
            if (f'"{r}"' in t or f"'{r}'" in t
                    or f"Domain.{r.upper()}" in t or f"{r}|" in t or f"|{r}" in t):
                colpevoli.append(f.name)
        chk(f"nessun valore '{r}' vivo nell'albero", not colpevoli, ", ".join(colpevoli))


# ── [2] VINCE IL PRIMO RAMO AMMESSO ───────────────────────────────────────────
# Le tre box del seme, copiate qui a mano DI PROPOSITO: se qualcuno cambia il
# seme, questo banco deve accorgersene invece di seguirlo.
BOX_KINGDOM = ["circle_strategy", "code_patterns", "business", "cross_domain"]
BOX_DEFAULT = ["cross_domain"]

SUBJECT_MISTI = [
    "the oracle prompt for the queen",
    "python bug nel dragon",
    "come strutturiamo il prezzo dell'abbonamento",
    "a landing text for the spring campaign",
    "kingdom council on the hospital chain",
    "",
    "MAIUSCOLE E accenti: perche' la Regina non risponde?",
]


def sezione_2_inferenza(Domain, _infer_domain):
    head(2, "_infer_domain — vince il primo ramo AMMESSO dalla box")

    # Il caso misurato il 09/08 prima del fix.
    d = _infer_domain("the oracle prompt for the queen", BOX_KINGDOM)
    chk("il caso del 09/08: prompt+oracle in 'kingdom' -> circle_strategy",
        d == Domain.CIRCLE_STRATEGY, d.value)

    # Il caso di CLASSE: un ramo che combacia ma non e' ammesso non deve
    # collassare su cross_domain se piu' in basso c'e' un ramo ammesso.
    solo_strategia = ["circle_strategy", "cross_domain"]
    d = _infer_domain("python bug nel dragon", solo_strategia)
    chk("ramo non ammesso -> passa al ramo ammesso sotto",
        d == Domain.CIRCLE_STRATEGY, d.value)

    # ... e se sotto non c'e' nessun ramo ammesso, resta il ripiego sicuro.
    d = _infer_domain("python bug in questa funzione", ["cross_domain"])
    chk("nessun candidato ammesso -> cross_domain", d == Domain.CROSS_DOMAIN, d.value)

    # BUSINESS e' l'ULTIMO candidato: non scavalca mai una parola chiave.
    d = _infer_domain("python bug nel dragon", BOX_KINGDOM)
    chk("business non scavalca una parola chiave trovata",
        d == Domain.CODE_PATTERNS, d.value)
    d = _infer_domain("come strutturiamo il prezzo dell'abbonamento", BOX_KINGDOM)
    chk("nessuna parola chiave -> business", d == Domain.BUSINESS, d.value)

    # Nessuna regressione sui due casi che gia' funzionavano.
    for s in SUBJECT_MISTI:
        chk(f"box 'default' resta su cross_domain ({s[:24] or 'vuoto'!r})",
            _infer_domain(s, BOX_DEFAULT) == Domain.CROSS_DOMAIN)
    chk("senza restrizioni torna il primo ramo",
        _infer_domain("python bug nel dragon", None) == Domain.CODE_PATTERNS)
    chk("senza restrizioni, nessuna chiave -> business",
        _infer_domain("prezzi e margini", None) == Domain.BUSINESS)
    # None e [] NON sono la stessa cosa. Prima lo erano, e una box registrata
    # con `--domains ""` otteneva cosi' l'accesso piu' ampio invece del piu'
    # stretto. Il cancello di scrittura ora rifiuta la lista vuota, ma non
    # raggiunge le box registrate cosi' prima: questa riga si'.
    chk("lista vuota dichiarata -> pavimento cross_domain, non via libera",
        _infer_domain("python bug", []) == Domain.CROSS_DOMAIN,
        _infer_domain("python bug", []).value)
    chk("...mentre None resta 'il chiamante non sa' -> nessuna restrizione",
        _infer_domain("python bug", None) == Domain.CODE_PATTERNS)

    # La proprieta' generale, su tutte le combinazioni: il ritorno e' SEMPRE
    # interrogabile dalla box. E' la promessa che il chiamante non verifica.
    fuori = []
    for s in SUBJECT_MISTI:
        for box in (BOX_KINGDOM, BOX_DEFAULT, ["business", "cross_domain"],
                    ["code_patterns"], ["circle_strategy", "cross_domain"]):
            got = _infer_domain(s, box)
            if got.value not in box and got != Domain.CROSS_DOMAIN:
                fuori.append((s[:20], box, got.value))
    chk("mai un dominio che la box non sa interrogare", not fuori, str(fuori[:2]))


# ── [3] IL SEME E IL CANCELLO DEL REGISTRO ────────────────────────────────────
async def sezione_3_registro(vivi: set[str]):
    head(3, "Il registro delle box — nessuna box puo' dichiarare un dominio che non esiste")
    from circle_monk import CircleMonk, _DEFAULT_REUNIONS

    fuori = {b: [d for d in cfg.get("domains", []) if d not in vivi]
             for b, cfg in _DEFAULT_REUNIONS.items()}
    fuori = {b: v for b, v in fuori.items() if v}
    chk("il seme dichiara solo domini vivi", not fuori, str(fuori))

    m = CircleMonk(os.environ["CIRCLE_KINGDOM_DB"])
    await m.register_reunion("prova", label="Prova",
                             memory_domains=["business", "cross_domain"])
    r = await m.get_reunion("prova")
    chk("una lista valida entra", r["memory_domains"] == ["business", "cross_domain"],
        str(r["memory_domains"]))

    rifiutato = False
    try:
        await m.register_reunion("prova2", memory_domains=["business", "dominio_inesistente"])
    except ValueError as e:
        rifiutato = "dominio_inesistente" in str(e)
    chk("un dominio inesistente viene RIFIUTATO, non registrato", rifiutato)
    chk("e la box non nasce", await m.get_reunion("prova2") is None
        or (await m.get_reunion("prova2"))["reunion_id"] != "prova2")

    # Lista vuota: rifiutata. E' quella che `--domains ""` produce, e a valle
    # NON isolava la box — la lasciava senza restrizioni. (Rilievo 1.)
    vuoto = False
    try:
        await m.register_reunion("prova3", memory_domains=[])
    except ValueError as e:
        vuoto = "vuoto" in str(e).lower()
    chk("lista vuota RIFIUTATA al registro", vuoto)
    chk("...e la box vuota non nasce", await m.get_reunion("prova3") is None
        or (await m.get_reunion("prova3"))["reunion_id"] != "prova3")

    # Normalizzazione al confine di scrittura: maiuscole, spazi, duplicati.
    # (Rilievo 2: il CLI minuscolizzava e il registro no.)
    await m.register_reunion("prova4",
                             memory_domains=[" Business ", "CROSS_DOMAIN", "business"])
    r4 = await m.get_reunion("prova4")
    chk("maiuscole, spazi e doppioni normalizzati in scrittura",
        r4["memory_domains"] == ["business", "cross_domain"], str(r4["memory_domains"]))

    # Una CSV al posto della lista: prima finiva nel DB come stringa, e a valle
    # l'appartenenza diventava una ricerca di sottostringa.
    await m.register_reunion("prova5", memory_domains="business,cross_domain")
    r5 = await m.get_reunion("prova5")
    chk("una stringa CSV diventa una lista vera, non una sottostringa",
        r5["memory_domains"] == ["business", "cross_domain"], str(r5["memory_domains"]))

    # preserve-on-update: None non e' una lista da validare, e' "non toccare".
    await m.register_reunion("prova", budget_usd=9.0)
    r = await m.get_reunion("prova")
    chk("update di routine non valida e non tocca i domini",
        r["memory_domains"] == ["business", "cross_domain"] and r["budget_usd"] == 9.0)
    m.close() if hasattr(m, "close") else None


# ── [4] LE RIGHE PARCHEGGIATE ─────────────────────────────────────────────────
async def sezione_4_parcheggiate(Domain):
    head(4, "Le righe scritte con un dominio poi ritirato — parcheggiate, non perse")
    import elder_memory as EM
    from muse import _detect_domain

    # Il ripiego che rende non distruttivo il ritiro. Se un giorno qualcuno lo
    # togliesse, un dominio ritirato solleverebbe invece di degradare.
    chk("un dominio ritirato degrada a cross_domain senza sollevare",
        _detect_domain("old_content") == Domain.CROSS_DOMAIN)
    chk("e cosi' qualunque stringa mai vista", _detect_domain("pippo") == Domain.CROSS_DOMAIN)

    rnd = random.Random(7)
    def unit(v):
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]
    Q = unit([rnd.gauss(0, 1) for _ in range(EM.EMBEDDING_DIM)])

    async def _fake_embed(text, task_type="RETRIEVAL_DOCUMENT"):
        return Q
    EM.get_embedding = _fake_embed

    db = os.path.join(TMP, "parcheggio.db")
    mem = EM.WisdomMemory(db)
    await mem.add_pattern("viva", "## P\nviva", Domain.CIRCLE_STRATEGY,
                          confidence=0.8, certified=True)
    # Una riga com'era scritta PRIMA del ritiro: si passa dal SQL perche'
    # l'enum quel valore non ce l'ha piu' — ed e' esattamente la situazione
    # di un DB vero il giorno dopo il ritiro.
    mem.conn.execute(
        "UPDATE wisdom_patterns SET domain_tag='old_content' WHERE id='viva'")
    mem.conn.commit()
    mem.conn.execute(
        "UPDATE vec_wisdom SET domain_tag='old_content' WHERE id='viva'")
    mem.conn.commit()

    per_dominio = [r["id"] for r in await mem.retrieve(
        "qualunque cosa", Domain.CIRCLE_STRATEGY, top_k=5, min_confidence=0.0)]
    chk("fuori da ogni retrieve() per dominio", "viva" not in per_dominio, str(per_dominio))

    larga = [r["id"] for r in await mem.retrieve_broad("qualunque cosa", top_k=5)]
    chk("ancora dentro retrieve_broad() (contesto e dedup della Musa)",
        "viva" in larga, str(larga))

    riga = mem.conn.execute(
        "SELECT domain_tag FROM wisdom_patterns WHERE id='viva'").fetchone()
    chk("il tag originale resta leggibile: si sa DOVE rimetterla",
        riga["domain_tag"] == "old_content", riga["domain_tag"])
    mem.close()


async def main() -> int:
    print("=" * 64)
    print("  Domini della memoria vettoriale — banco offline")
    print(f"  sandbox: {TMP}")
    print("=" * 64)
    t0 = time.monotonic()

    from elder_memory import Domain
    vivi = {d.value for d in Domain}
    print(f"\n  enum di oggi: {', '.join(sorted(vivi))}")

    import circle
    for fn, arg in ((sezione_1_vocabolario, (vivi,)),
                    (sezione_2_inferenza, (Domain, circle._infer_domain)),
                    (sezione_3_registro, (vivi,)),
                    (sezione_4_parcheggiate, (Domain,))):
        try:
            r = fn(*arg)
            if asyncio.iscoroutine(r):
                await r
        except Exception as e:
            _R.append((False, "?", f"sezione {fn.__name__} interrotta",
                       f"{type(e).__name__}: {e}"))
            print(f"  {RED}FAIL{RST}  {fn.__name__}: {type(e).__name__}: {e}")

    n_fail = sum(1 for ok, *_ in _R if not ok)
    print("\n" + "=" * 64)
    if n_fail == 0:
        print(f"  {GREEN}tutti i {len(_R)} controlli passati{RST}  ({time.monotonic()-t0:.1f}s)")
    else:
        print(f"  {RED}{n_fail} su {len(_R)} falliti{RST}  ({time.monotonic()-t0:.1f}s)")
        for ok, sez, nome, detail in _R:
            if not ok:
                print(f"   {RED}FAIL{RST} [{sez}] {nome}   {DIM}{detail}{RST}")
    print("=" * 64)
    return 1 if n_fail else 0


if __name__ == "__main__":
    try:
        codice = asyncio.run(main())
    except BaseException:
        print(f"  (the run's files stay in {TMP})")
        raise
    if codice == 0:
        shutil.rmtree(TMP, ignore_errors=True)
    else:
        print(f"  (the run's files stay in {TMP})")
    sys.exit(codice)

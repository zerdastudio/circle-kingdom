#!/usr/bin/env python3
"""test_elder_catalog_view.py — cosa arriva DAVVERO all'Elder nello slot
`recruiter_catalog`, e perche' il numero conta.

Il difetto che questo banco difende (24/08, DA_FARE voce 122): il render
passava il catalogo GREZZO. Il catalogo vero e' ~411 modelli in ordine di
`PROVIDER_FETCHERS` — openrouter per primo, 337 righe — e il tetto del DataSlot
era 2000 caratteri. Risultato misurato: l'Elder leggeva meno di 30 righe su 411, TUTTE
openrouter. ⚠ Il conto esatto NON e' una costante: dipende dalla lunghezza degli
`model_id` e misura fra 20 e 28 (un audit esterno ne ha contate 26, i documenti di
consegna scrivevano 25 e 27 — tre numeri a mano per un valore che non ne ha uno,
regola 9). Per questo la sezione [1] controlla il FORNITORE, che e' invariante, e
non il numero di righe, che non lo e'. ⚠ Il conto esatto NON e' una costante — dipende dalla lunghezza
degli `model_id` e misura fra 20 e 28 — e per questo la sezione [1] controlla
il FORNITORE, che e' invariante, e non il numero di righe, che non lo e'. Gli altri tre fornitori non gli arrivavano mai, in nessuna riunione.

⚠ La forma del difetto, che e' la ragione per cui serve un banco e non una
rilettura: nessuno dei tre pezzi era sbagliato. Il render era onesto, il tetto
era ragionevole, il troncamento era DICHIARATO (`_data_block`, 29/07). Il difetto
stava nel PRODOTTO dei tre, e nessuno dei tre file lo poteva vedere. Un banco che
misura il testo finale lo vede; tre riletture separate no.

OFFLINE: zero rete, zero chiavi, nessun file scritto fuori da una cartella temporanea.
"""
import os
import re
import shutil
import sys
import tempfile

# 24/10 (Valkyrie, caso_01): build_recruit_request fa girare l'Ispettore, che scriveva il suo stato in
# data2/recruit_inspector.json relativo alla cartella di lavoro. Lo stato va in una cartella temporanea.
_TMP = tempfile.mkdtemp(prefix="catalog_view_")
_run_ok = False
try:
    os.environ["RECRUIT_INSPECTOR_STATE"] = os.path.join(_TMP, "recruit_inspector.json")

    ok_tot = fail_tot = 0


    def sezione(t: str) -> None:
        print(f"\n[{t}]")


    def check(cond: bool, msg: str, extra=None) -> None:
        global ok_tot, fail_tot
        if cond:
            ok_tot += 1
            print(f"  ok   {msg}")
        else:
            fail_tot += 1
            print(f"  FAIL {msg}")
            if extra is not None:
                print(f"       -> {extra!r}"[:400])


    # ── un catalogo della FORMA VERA, non un giocattolo ──────────────────────────
    # I numeri sono quelli misurati sul catalogo del Regno (411 / 337 openrouter) e
    # l'ORDINE e' quello di `recruiter.PROVIDER_FETCHERS`: openrouter, mistral,
    # deepseek, cohere. L'ordine e' il punto: e' cio' che rendeva il taglio a forma
    # di provider.
    def catalogo_forma_vera():
        import random
        r = random.Random(7)
        cat = []

        # ⚠ Gli id LUNGHI sono il punto, non un dettaglio. Il campo del render e'
        # `{model_id:<44}`: un id piu' lungo di 44 non viene tagliato, SPORGE — e
        # gli id veri di openrouter arrivano a 45+ ("nousresearch/
        # hermes-3-llama-3.1-405b:free"). Un catalogo finto con id corti fa stare
        # tutto e fa scegliere un tetto che il catalogo vero sfonda: e' l'errore che
        # questo banco ha gia' commesso una volta, il 24/08, prima di essere
        # corretto. Il suffisso `:free` aggiunge altri 5 caratteri per riga.
        LUNGHI = ["nousresearch/hermes-3-llama-3.1-405b:free",
                  "meta-llama/llama-3.1-405b-instruct:free",
                  "cognitivecomputations/dolphin-mixtral-8x22b",
                  "deepseek/deepseek-r1-distill-llama-70b:free",
                  "mistralai/mistral-small-3.1-24b-instruct:free"]

        def add(prov, n, lo, hi, lunghi=False):
            for i in range(n):
                pin = round(r.uniform(lo, hi), 3)
                mid = (f"{LUNGHI[i % len(LUNGHI)]}-{i}" if lunghi
                       else f"{prov}-model-{i}")
                cat.append({"provider": prov, "model_id": mid,
                            "name": f"{prov} {i}",
                            "context_length": r.choice([8192, 32768, 128000, 200000]),
                            "price_in": pin, "price_out": round(pin * 3, 3)})
        add("openrouter", 337, 0.0, 20.0, lunghi=True)
        add("mistral", 40, 0.2, 8.0)
        add("deepseek", 14, 0.1, 1.0)
        add("cohere", 20, 0.3, 3.0)
        return {"catalog": cat, "ts": 1000.0}


    from circle_alchemist import _render_catalog_for_elder          # noqa: E402
    from circle_pro import RECRUIT                                   # noqa: E402
    from circle import _excerpt, INPUT_EXCERPT_CHARS                 # noqa: E402

    # ⚠ COME SI CONTA UN FORNITORE, e perche' e' una funzione invece di un `in`.
    # Il primo banco cercava i nomi come SOTTOSTRINGA nel testo, ed era un falso
    # verde: gli id di openrouter contengono il vendor nel percorso
    # (`cohere/command-r-plus-08-2024`, `mistralai/...`), quindi un render che
    # mostrava SOLO openrouter passava lo stesso il controllo [1]. E' lo stesso
    # errore che la misura del difetto aveva gia' commesso e corretto — e che il
    # banco ha ripetuto (audit esterno del 24/08, rilievo 1).
    # Un modello OSPITATO da openrouter non e' un modello di quel vendor: il
    # fornitore e' la COLONNA, e si legge da li'.
    def _candidati_di(doc):
        """Le righe candidate di un doc, per confronti nel banco."""
        from inspector import candidates as _c
        return _c(doc, limit=60, per_provider_floor=5)[0]


    def fornitori_visti(testo: str) -> dict:
        """provider -> quante righe, leggendo la colonna del render filtrato."""
        fuori = {}
        for r in testo.split("\n"):
            m = re.match(r"^C\d\d\s+(\S+)\s", r)
            if m:
                fuori[m.group(1)] = fuori.get(m.group(1), 0) + 1
        return dict(sorted(fuori.items()))


    DOC = catalogo_forma_vera()
    TESTO = _render_catalog_for_elder(DOC)
    TETTO = {s.key: s.excerpt_chars for s in RECRUIT.slots}["recruiter_catalog"]

    # ── [1] il difetto vero: TUTTI i fornitori arrivano ─────────────────────────
    sezione("1 · tutti e quattro i fornitori arrivano all'Elder (era: solo openrouter)")
    visto = _excerpt(TESTO, TETTO)
    mix = fornitori_visti(visto)
    check(sorted(mix) == ["cohere", "deepseek", "mistral", "openrouter"],
          f"i 4 fornitori del catalogo compaiono nella COLONNA delle righe che l'Elder "
          f"legge davvero ({mix})", mix)
    check(min(mix.values()) >= 2 if mix else False,
          f"e nessuno e' presente per una riga sola — un fornitore con 1 riga su 60 "
          f"sarebbe presenza nominale, non rappresentanza ({mix})", mix)

    # CONTROPROVA: il render VECCHIO deve andare rosso su questo stesso controllo.
    # Senza, un banco verde non dimostra niente — dimostra solo di essere verde.
    _grezzo = "Catalogo\n" + "\n".join(
        f"  {m['provider']:<12} {m['model_id']:<42} in={m['price_in']} out={m['price_out']}"
        for m in DOC["catalog"])
    _vecchio = _excerpt(_grezzo, INPUT_EXCERPT_CHARS)
    _col_vecchia = sorted({x.split()[0] for x in _vecchio.split("\n")[1:]
                           if x.strip() and not x.startswith("…")})
    check(_col_vecchia == ["openrouter"],
          f"CONTROPROVA — col render vecchio la colonna porta un fornitore solo "
          f"({_col_vecchia}): il controllo qui sopra sarebbe rosso, quindi misura "
          f"davvero il difetto e non se stesso", _col_vecchia)

    # ── [2] la selezione e' DICHIARATA, non taciuta ─────────────────────────────
    sezione("2 · 'N of M': la vista filtrata dice di essere filtrata")
    check("of 411" in TESTO,
          "l'intestazione dichiara quanti modelli esistono, non solo quanti ne mostra",
          TESTO.splitlines()[0] if TESTO else "")
    check("not the whole market" in TESTO.lower(),
          "dice in chiaro che NON e' tutto il mercato — una selezione taciuta si "
          "leggerebbe come 'il mercato e' questo'")
    check("cheapest first" in TESTO.lower(),
          "dichiara anche il CRITERIO: senza, l'ordine sembra arbitrario e la figura "
          "non sa che i cari sono stati tagliati, non esclusi")

    # ── [3] niente troncamento: la vista ci sta INTERA ──────────────────────────
    sezione("3 · la vista entra nel tetto senza essere tagliata")
    check(len(TESTO) <= TETTO,
          f"il render ({len(TESTO)} car.) sta nel tetto dello slot ({TETTO} car.): "
          f"nessun taglio, quindi nessuna scelta fatta dal troncatore al posto nostro")
    check(_excerpt(TESTO, TETTO) == TESTO,
          "_excerpt non tocca nulla — il controllo e' sul comportamento vero, non "
          "sull'aritmetica")

    # ── [4] i due numeri gemelli non si separano (regola 10) ────────────────────
    sezione("4 · `limit` del render e `excerpt_chars` dello slot sono GEMELLI")
    # Il tetto e' DERIVATO dal limit: chi cambia uno senza l'altro rompe il [3] in
    # silenzio. Questo controllo lo rende esplicito invece di lasciarlo implicito.
    grande = _render_catalog_for_elder(DOC, limit=200)
    check(len(grande) > TETTO,
          f"con limit=200 il render ({len(grande)} car.) SFONDA il tetto: e' la prova "
          f"che i due numeri sono legati e non indipendenti")
    check(TETTO > INPUT_EXCERPT_CHARS,
          f"il tetto dello slot ({TETTO}) e' stato alzato sopra il default "
          f"({INPUT_EXCERPT_CHARS}) apposta — se qualcuno lo riporta al default, "
          f"il [3] va rosso e non in silenzio")

    # ── [5] elenco CHIUSO A MANO dei tetti (regola 10) ──────────────────────────
    sezione("5 · stato del tetto su OGNI slot del cerchio recruit, anche i default")
    # Regola 10: la cura tende a essere data allo slot che ha innescato la diagnosi
    # e non al suo gemello. Qui si dichiarano tutti e due a mano, cosi' il banco va
    # rosso in ENTRAMBI i versi — se qualcuno alza `env_models` senza dirlo, o
    # abbassa `recruiter_catalog`.
    ATTESI = {
        "recruiter_catalog": 8000,   # alzato il 24/08: ci deve stare candidates(60) al PEGGIO
        "env_models": 2000,          # default: chains() e' corto, non serve alzarlo
    }
    reali = {s.key: s.excerpt_chars for s in RECRUIT.slots}
    check(set(reali) == set(ATTESI),
          f"gli slot del cerchio recruit sono esattamente quelli attesi ({sorted(reali)})",
          sorted(reali))
    for k in sorted(ATTESI):
        check(reali.get(k) == ATTESI[k],
              f"slot '{k}': tetto {ATTESI[k]} come dichiarato (reale: {reali.get(k)})",
              reali.get(k))

    # ── [6] assente / vuoto / pieno-ma-inutile restano TRE cose diverse ─────────
    sezione("6 · tre assenze diverse restano tre messaggi diversi")
    a = _render_catalog_for_elder(None)
    b = _render_catalog_for_elder({})
    # catalogo pieno di sole sentinelle: `candidates` le scarta tutte -> lista vuota
    sentinelle = {"catalog": [{"provider": "openrouter", "model_id": "openrouter/auto",
                               "price_in": -1.0, "price_out": -1.0}], "ts": 1000.0}
    c = _render_catalog_for_elder(sentinelle)
    check("no catalog available" in a.lower(), "None -> 'no catalog available'", a)
    check(a == b, "None e {} dicono la stessa cosa: in entrambi i casi non abbiamo chiesto")
    check("came through as a usable candidate" in c.lower(),
          "catalogo PIENO ma tutto scartato -> messaggio DIVERSO: 'abbiamo chiesto e "
          "non c'era niente di usabile' non e' 'non abbiamo chiesto'", c)
    # ⚠ E il messaggio CONSTATA senza spiegare. Diceva «every row was a router
    # sentinel or a deprecated model» — una causa che il render non misura, e che
    # con limit=0 era falsa alla lettera (audit esterno, rilievo 12).
    check("sentinel" not in c.lower() and "deprecated" not in c.lower(),
          "e non attribuisce una CAUSA che non ha verificato", c)
    vuoto_per_limite = _render_catalog_for_elder({"catalog": [
        {"provider": "mistral", "model_id": "buonissimo", "price_in": 1.0,
         "price_out": 2.0, "context_length": 8192}], "ts": 1000.0}, limit=0)
    check("came through as a usable candidate" in vuoto_per_limite.lower(),
          "riga PERFETTA scartata solo dal limite: stesso messaggio, e nessuna "
          "accusa di essere una sentinella", vuoto_per_limite)
    check(a != c,
          "e i due messaggi non collassano — sarebbe la stessa perdita di distinzione "
          "che il render vecchio evitava fra assente e vuoto")

    # ── [7] le maniglie ci sono: l'Elder cita C01, non un nome ──────────────────
    sezione("7 · maniglie C01.. presenti (un nome citato a voce si puo' allucinare)")
    check("C01" in TESTO and "C02" in TESTO,
          "le maniglie del candidato arrivano nel testo")
    check("never by name" in TESTO.lower(),
          "e la riga che spiega di citarle per maniglia e non per nome arriva con loro")

    # ── [8] il prezzo ignoto non diventa gratis ─────────────────────────────────
    sezione("8 · prezzo ignoto: dichiarato, mai dedotto a 0")
    senza = {"catalog": [
        {"provider": "mistral", "model_id": "mistral-large", "price_in": None,
         "price_out": None, "context_length": 32768},
        {"provider": "deepseek", "model_id": "deepseek-chat", "price_in": 0.44,
         "price_out": 0.87, "context_length": 65536},
    ], "ts": 1000.0}
    t = _render_catalog_for_elder(senza)
    check("?" in t, "il prezzo ignoto e' un '?', non uno 0.000", t)
    check("not free" in t.lower(),
          "e il testo dice che '?' NON vuol dire gratis — dedurlo sarebbe l'errore caro")
    check(t.index("deepseek-chat") < t.index("mistral-large"),
          "i prezzi ignoti vanno IN FONDO: ordinarli come 0 li farebbe sembrare i "
          "piu' economici")

    # ── [9] copertura prezzi ASIMMETRICA: il difetto non deve tornare ──────────
    sezione("9 · se solo openrouter pubblica i listini, il taglio NON torna a forma "
            "di fornitore")
    # Il caso che l'audit del 24/08 (rilievo 2) ha isolato: `candidates` ordina per
    # prezzo e i senza-prezzo vanno in fondo. Il docstring di `candidates` dice che
    # escludere i senza-prezzo «sarebbe far sparire tre provider su quattro»: la
    # copertura NON e' simmetrica. Basta uno scan cosi' e i 60 posti se li prende
    # openrouter — cioe' il difetto della voce 122 identico, dietro un'intestazione
    # che si dichiara onesta. La quota per fornitore esiste per questo.
    asimm = {"catalog": (
        [{"provider": "openrouter", "model_id": f"or-{i}", "price_in": 0.1 + i * 0.01,
          "price_out": 0.3, "context_length": 8192} for i in range(337)]
        + [{"provider": p, "model_id": f"{p}-{i}", "price_in": None, "price_out": None,
            "context_length": 8192}
           for p, n in (("mistral", 40), ("deepseek", 14), ("cohere", 20))
           for i in range(n)]), "ts": 1000.0}
    mix_a = fornitori_visti(_render_catalog_for_elder(asimm))
    check(sorted(mix_a) == ["cohere", "deepseek", "mistral", "openrouter"],
          f"tutti e quattro restano presenti anche quando tre non hanno prezzo ({mix_a})",
          mix_a)
    check(max(mix_a.values()) < len(_candidati_di(asimm)),
          "e nessuno si prende TUTTI i posti — era {'openrouter': 60} prima della quota")
    # controprova: senza quota il collasso c'e' davvero, quindi il controllo sopra
    # misura la cura e non una proprieta' gentile dei dati.
    from inspector import candidates as _cand                        # noqa: E402
    _senza_quota, _ = _cand(asimm, limit=60, per_provider_floor=0)
    check(len({c["provider"] for c in _senza_quota}) == 1,
          "CONTROPROVA — senza quota collassa a un fornitore solo: la quota e' cio' "
          "che regge, non i dati")

    # ── [10] i due slot della riunione degradano ALLO STESSO MODO ──────────────
    sezione("10 · gemelli: catalogo rotto e chains() rotto costano uguale (regola 10)")
    import asyncio                                                    # noqa: E402


    class _StoreRotto:
        def current(self):
            raise RuntimeError("store illeggibile")


    class _SmugglerRotto:
        def chains(self):
            raise RuntimeError("chains esplode")


    class _Alch:
        async def build_model_performance_payload(self, **k):
            return {"rows": []}


    class _Staging:
        def stage(self, k, p):
            return "/dev/null"

        def read_all(self):
            return []


    async def _prova_gemelli():
        from circle_alchemist import build_recruit_request
        a = await build_recruit_request(_Alch(), _SmugglerRotto(), _Staging(), _StoreRotto())
        b = await build_recruit_request(_Alch(), None, _Staging(), _StoreRotto())
        return a, b

    try:
        ra, rb = asyncio.run(_prova_gemelli())
        check(True, "con ENTRAMBI gli accessori rotti la request esce lo stesso — "
                    "nessuna eccezione propagata")
        check("unavailable" in ra.pro_inputs.get("env_models", "").lower(),
              "slot env_models: degrada dichiarato", ra.pro_inputs.get("env_models"))
        check("unavailable" in ra.pro_inputs.get("recruiter_catalog", "").lower()
              or "no catalog" in ra.pro_inputs.get("recruiter_catalog", "").lower(),
              "slot recruiter_catalog: degrada dichiarato — il GEMELLO, che prima "
              "non aveva il try e faceva cadere tutta la busta",
              ra.pro_inputs.get("recruiter_catalog"))
        check(ra.pro_inputs.get("inspector_verdict"),
              "e il verdetto dell'Inspector resta intatto: un accessorio rotto non "
              "costa il resto della busta")
    except Exception as e:                                            # pragma: no cover
        check(False, f"la request e' morta invece di degradare: {e!r}")

    # ── [11] la riunione parla UNA lingua sola ─────────────────────────────────
    sezione("11 · i due slot dello stesso turno non mescolano le lingue (regola 8)")
    from circle_alchemist import _render_chains_for_oracle             # noqa: E402
    ITALIANE = ("cablaggio", "disponibile", "nessuno slot", "righe:", "catalogo",
                "prezzo assente", "modelli")
    campioni = [
        _render_chains_for_oracle(None),
        _render_chains_for_oracle([]),
        _render_chains_for_oracle([{"role": "kid", "position": 0, "model": "m",
                                    "provider": "openrouter", "slot": None, "tier": "paid"}]),
        _render_catalog_for_elder(None),
        _render_catalog_for_elder(DOC),
    ]
    for t in campioni:
        sporche = [w for w in ITALIANE if w in t.lower()]
        check(not sporche,
              f"nessuna parola italiana nel testo che arriva alla figura ({t[:44]!r}…)",
              sporche)

    print("\n" + "=" * 60)
    print(f"  {ok_tot} passati, {fail_tot} falliti")
    print("=" * 60)
    _run_ok = fail_tot == 0
    sys.exit(1 if fail_tot else 0)
except SystemExit as exc:
    _run_ok = exc.code is None or exc.code == 0
    raise
finally:
    if _run_ok:
        shutil.rmtree(_TMP, ignore_errors=True)
    else:
        print(f"  (the run's files stay in {_TMP})")

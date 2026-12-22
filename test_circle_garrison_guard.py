#!/usr/bin/env python3
"""
test_circle_garrison_guard.py — banco offline, zero rete, zero chiavi, zero
dipendenze dal resto del regno.

Il Garrison si consegna PRONTO E SCOLLEGATO (DA_FARE §26bis), e questo banco
deve poter dire tutte e due le cose. Quindi si divide in due meta':

  - Il MECCANISMO si prova su un catalogo FINTO. E' l'unico modo di provare
    accumulo, cooldown e sorgente prima che una voce vera dichiari un innesco —
    e vale come prova perche' il Garrison legge il catalogo per attributo
    (`getattr`), quindi non distingue una voce finta da una vera.
  - Lo SCOLLEGAMENTO si prova sul catalogo VERO: zero presidi. Il giorno che
    qualcuno dichiara un innesco, il controllo [1] diventa rosso e chiede una
    decisione invece di lasciarla passare. E' il suo mestiere: non protegge un
    invariante per sempre, protegge la consegna di oggi.

  [1]  consegnato scollegato: il catalogo vero non presidia niente
  [2]  accumulo: si apre alla N-esima busta, e la coda si svuota
  [3]  cooldown: dopo un'apertura si tace, ma NON si perde niente
  [4]  la ronda: un batch pieno non resta fermo se la sorgente tace
  [5]  il canale e' un NOME — e un cerchio nuovo e' davvero una riga
  [6]  l'innesco si legge dalla VOCE di catalogo, con getattr
  [7]  NON dispaccia, NON ruba canali, NON legge l'ambiente (sul sorgente)
  [8]  lo stato: un file per presidio, sopravvive al riavvio, sa quando non fidarsi
  [9]  il tetto delle buste: si scarta, si conta, non si tace
  [10] le manopole sono validate alla costruzione, non alla prima busta
  [11] chi NON e' presidiato non passa di qui, e lo dice forte
  [12] l'orologio spostato indietro non blocca il presidio per sempre
  [13] la scala dichiarata: 120 presidi, e una busta tocca UN file
  [14] la fame: una busta sola non resta in coda per sempre
  [15] gli angoli scoperti misurati da una revisione (log compresi)
  [16] l'invariante provato su 400 sequenze casuali, seme fisso
  [19] an opening that is not saved does not exist; a state that did not load stays still (step 3c)
  [20] the review of the 3c code: a time that is not a number, a file with the wrong key, the folder's fsync
  [21] the second review: the cooldown on the clock that does not jump, copies all the way down, «ready»

Uso:  python3 test_circle_garrison_guard.py     (exit 0 = tutto verde)
"""
import tempfile
import shutil
_TMP = None
import ast
import json
import logging
import os
import re
import sys

# NON `logging.disable(logging.CRITICAL)`, che era la scelta di prima e aveva un
# costo nascosto: spegneva anche la CATTURA, quindi nessun avviso e' mai stato
# osservato nel CONTENUTO — solo esercitato. Per un file che si fida del log
# come canale di verita' («le buste scartate si contano e si loggano, mai in
# silenzio») era un angolo cieco del banco. Rilievo di una revisione esterna.
# Ora il logger non propaga (schermo pulito) ma i record si possono leggere.
_LOG = logging.getLogger("Kingdom2.Garrison")
_LOG.propagate = False
_LOG.setLevel(logging.DEBUG)
# NullHandler sul logger STESSO, non sulla root: con propagate=False e zero
# handler, logging cade su `lastResort` e stampa su stderr. Schermo sporco e,
# peggio, un banco che sembra rumoroso quando fallisce.
_LOG.addHandler(logging.NullHandler())


class cattura:
    """Raccoglie i record del Garrison dentro un `with`, per poterli asserire."""

    def __enter__(self):
        self.righe = []
        _self = self

        class _H(logging.Handler):
            def emit(self, record):
                _self.righe.append(record.getMessage())

        self._h = _H()
        _LOG.addHandler(self._h)
        return self

    def __exit__(self, *a):
        _LOG.removeHandler(self._h)
        return False

    def dice(self, *pezzi):
        """Almeno un record contiene tutti i pezzi indicati."""
        return any(all(x in r for x in pezzi) for r in self.righe)


QUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, QUI)

import fixture_neighbour  # noqa: F401,E402  (the neighbouring kingdom, as a fixture: see that file)
import circle_garrison as G

FAILURES = []
SALTATI = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)


def salta(msg):
    print("  --   SALTATO: " + msg)
    SALTATI.append(msg)


# ── attrezzi ─────────────────────────────────────────────────────────────────
class Voce:
    """Una voce di catalogo finta: solo gli attributi che il Garrison legge.

    Duck typing di proposito. Se questo banco costruisse una `CircleSpec` vera
    proverebbe il catalogo, non il presidio — e non girerebbe finche' il campo
    non esiste, cioe' proprio nella finestra in cui serve.
    """

    def __init__(self, box="kingdom", **campi):
        self.box = box
        for k, v in campi.items():
            setattr(self, k, v)


class Orologio:
    """Tempo iniettato: un cooldown non si prova aspettando."""

    def __init__(self, t=1_000_000.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def avanza(self, secondi):
        self.t += float(secondi)


CAT = {"k1_tower": Voce(box="kingdom", trigger_source="pyramid",
                        trigger_batch=3, trigger_cooldown=600.0)}


# ── [1] la consegna: scollegato ──────────────────────────────────────────────
def t_scollegato():
    print("\n[1] Il catalogo vero: UN presidio, e con le manopole del Re")
    # ⚠️ QUESTO BLOCCO E' STATO RISCRITTO IL 07/08, ED E' IL SUO MESTIERE.
    # Diceva «zero presidi sul catalogo vero», e proteggeva la consegna
    # SCOLLEGATA del 05/08: il giorno che il primo innesco fosse entrato in
    # catalogo doveva andare rosso e chiedere una decisione invece di
    # lasciarla passare. E' successo — il k1_tower dichiara l'innesco — quindi
    # la domanda cambia: non piu' «nessuno», ma «SOLO QUESTI, E CON QUESTE
    # MANOPOLE». Il numero non e' un dettaglio da aggiornare a mano: un
    # presidio in piu' che nessuno ha deciso e' un cerchio che si apre da solo
    # a spese del Re.
    try:
        import circle_pro
    except Exception as e:
        salta(f"circle_pro non importabile qui ({type(e).__name__}) — "
              f"il controllo sul catalogo vero gira nell'albero completo")
        return

    g = G.Garrison(catalogo=circle_pro.CATALOGO, state_dir=None)
    presidiati = sorted(g.watches())
    # 20/12 (dafare 273, passo 3b): i presidi sono DUE, e il secondo e' una decisione presa (il Re, 19/12:
    # torna il lato K2 del ponte, tutte e due le meta'). `outpost_report` e' il cerchio d'esempio che un
    # rapporto di Outpost apre; `k1_tower` resta dichiarato e nessuna rotta lo alimenta piu' (prince.ROUTES).
    check(presidiati == ["k1_tower", "outpost_report"],
          f"due presidi sul catalogo vero ({len(circle_pro.CATALOGO)} "
          f"cerchi): {presidiati} — ogni altro innesco e' una decisione da "
          f"prendere, non da ereditare")

    # Le tre manopole, ALLA LETTERA. Il conto da cui escono sta nel commento
    # sopra K1_TOWER in circle_pro.py; qui si prova che nessuno le ha spostate
    # senza rifare quel conto.
    w = g.watches()["k1_tower"]
    check(w.source == "pyramid",
          "sorgente 'pyramid': la Torre di K1 arriva dalla Piramide come ogni "
          "altro dato di un regno, non da un canale suo")
    check(w.batch == 1,
          "batch=1 — con una busta ogni ~49h (tower.py: 5 fallimenti, >24h, "
          ">=48h fra due batch) un batch>1 sarebbe un'attesa di GIORNI, e con "
          "1 «una busta resta incastrata» e' impossibile per costruzione")
    check(w.cooldown == 900.0,
          "cooldown=900s — l'unico tetto alla spesa: durante il silenzio le "
          "buste si accumulano e l'apertura dopo le prende tutte insieme")
    check(w.max_wait == 0.0,
          "max_wait=0 — non una dimenticanza: con batch=1 non esiste un batch "
          "incompleto da salvare, e lo spec RIFIUTA max_wait>0 con batch=1")

    # Il reflection resta fuori, e ha una ragione sua (DA_FARE §50: esce dal
    # catalogo). Non e' «non ancora»: e' «non da qui».
    #
    # 03/09 — QUESTA RIGA FACEVA `CATALOGO["reflection"]` e leggeva l'innesco
    # della voce. Era la forma DEBOLE della stessa idea: aspettava il reflection
    # DENTRO il catalogo, senza presidio. Il 23/08 la voce e' uscita del tutto
    # (DA_FARE §144) e il `KeyError` ha ucciso il banco a riga 183 — cioe' il
    # presidio dello SCOLLEGAMENTO, che e' la meta' che questo file esiste per
    # dire, non veniva piu' misurato affatto.
    # ⚖️ La forma giusta e' quella FORTE, ed e' anche piu' vera: la chiave non
    # c'e'. Se rientra — con o senza innesco — questo controllo va rosso, ed e'
    # la stessa proprieta' che `scan_circles_boxes` C presidia dall'altro lato.
    check("reflection" not in circle_pro.CATALOGO,
          "'reflection' non e' nel catalogo pro: e' USCITO il 23/08 (§50/§144), "
          f"non ci rientra con un presidio — catalogo: {sorted(circle_pro.CATALOGO)}")

    t = g.tabella()
    check("k1_tower" in t and "pyramid" in t,
          "la tabella del Garrison mostra il presidio vivo")
    # E il catalogo dice la stessa cosa dall'altro lato (M2): due tabelle che
    # si contraddicono sono peggio di una sola.
    tc = circle_pro.tabella()
    check("innesco" in tc and "pyramid 1/900s" in tc,
          "e la tabella del CATALOGO dichiara lo stesso innesco (M2) — "
          "«chi si apre da solo, e con che ritmo» si legge senza grepare")
    check(tc.count("—") >= 1,
          "e un cerchio senza innesco stampa '—', non una cella vuota")


# ── [2] accumulo ─────────────────────────────────────────────────────────────
def t_accumulo():
    print("\n[2] Accumulo: si apre alla N-esima busta, e la coda si svuota")
    o = Orologio()
    g = G.Garrison(catalogo=CAT, state_dir=None, orologio=o)

    check(g.watched("k1_tower"), "il presidio nasce dalla voce di catalogo")
    check(g.signal("pyramid", "k1_tower", "A") is None, "1/3: non si apre")
    check(g.signal("pyramid", "k1_tower", "B") is None, "2/3: non si apre")
    ap = g.signal("pyramid", "k1_tower", "C")
    check(ap is not None, "3/3: si apre")
    check(ap.payloads == ("A", "B", "C"),
          "l'apertura porta TUTTE le buste accumulate, in ordine di arrivo")
    check(ap.spec_key == "k1_tower" and ap.source == "pyramid" and ap.box == "kingdom",
          "e dice quale cerchio, da quale sorgente, in quale box")
    check(g.report()[0]["in_coda"] == 0,
          "la coda si svuota: la busta che ha aperto non riapre")

    o.avanza(10_000)   # oltre il cooldown
    check(g.signal("pyramid", "k1_tower", "D") is None, "il conto riparte da capo")
    check(g.signal("pyramid", "k1_tower", "E") is None, "2/3")
    ap2 = g.signal("pyramid", "k1_tower", "F")
    check(ap2 is not None and ap2.payloads == ("D", "E", "F"),
          "seconda apertura: solo le buste nuove, mai le vecchie")

    # batch=1 e' il comportamento di oggi, non un caso speciale
    g1 = G.Garrison(catalogo={"x": Voce(trigger_source="pyramid", trigger_batch=1)},
                    state_dir=None, orologio=Orologio())
    check(g1.signal("pyramid", "x", "solo") is not None,
          "batch=1: si apre a ogni busta — il comportamento di oggi, senza rami")


# ── [3] cooldown ─────────────────────────────────────────────────────────────
def t_cooldown():
    print("\n[3] Cooldown: dopo un'apertura si tace, ma non si perde niente")
    o = Orologio()
    g = G.Garrison(catalogo=CAT, state_dir=None, orologio=o)
    for x in "ABC":
        ultimo = g.signal("pyramid", "k1_tower", x)
    check(ultimo is not None, "prima apertura")

    o.avanza(60)
    for x in "DEF":
        ap = g.signal("pyramid", "k1_tower", x)
        check(ap is None, f"in cooldown: la busta {x} entra ma non apre")
    check(g.report()[0]["in_coda"] == 3,
          "LE BUSTE RESTANO — il cooldown limita le aperture, non l'ingresso")

    o.avanza(600)
    ap = g.signal("pyramid", "k1_tower", "G")
    check(ap is not None, "scaduto il cooldown, si riapre")
    check(ap.payloads == ("D", "E", "F", "G"),
          "e porta anche le buste trattenute: quattro, non tre — nessuna persa")
    check(len(ap.buste) > CAT["k1_tower"].trigger_batch,
          "un'apertura puo' superare il batch: e' il cooldown che l'ha riempita")

    # cooldown=0 non trattiene
    g0 = G.Garrison(catalogo={"y": Voce(trigger_source="pyramid", trigger_batch=1,
                                        trigger_cooldown=0)},
                    state_dir=None, orologio=Orologio())
    check(g0.signal("pyramid", "y", 1) is not None and g0.signal("pyramid", "y", 2) is not None,
          "cooldown=0: nessun silenzio imposto (il default, cioe' come prima)")


# ── [4] la ronda ─────────────────────────────────────────────────────────────
def t_ronda():
    print("\n[4] La ronda: un batch pieno non resta fermo se la sorgente tace")
    o = Orologio()
    g = G.Garrison(catalogo=CAT, state_dir=None, orologio=o)
    for x in "ABC":
        g.signal("pyramid", "k1_tower", x)          # apre
    o.avanza(60)
    for x in "DEF":
        g.signal("pyramid", "k1_tower", x)          # trattenute dal cooldown

    check(g.patrol() == [], "durante il cooldown la ronda non apre niente")
    o.avanza(600)
    aperture = g.patrol()
    check(len(aperture) == 1 and aperture[0].payloads == ("D", "E", "F"),
          "scaduto il cooldown la ronda apre SENZA che arrivi una busta nuova "
          "(stesso difetto della Musa: circle_dragon.py:2085-2089)")
    check(g.patrol() == [], "e non riapre a vuoto il giro dopo")

    # la ronda serve tutti i presidi, non il primo
    g2 = G.Garrison(catalogo={
        "a": Voce(trigger_source="pyramid", trigger_batch=1),
        "b": Voce(trigger_source="box", trigger_batch=1)},
        state_dir=None, orologio=Orologio())
    g2._queues["a"].append({"ts": 0, "source": "pyramid", "payload": 1})
    g2._queues["b"].append({"ts": 0, "source": "box", "payload": 2})
    chiavi = sorted(ap.spec_key for ap in g2.patrol())
    check(chiavi == ["a", "b"], "la ronda guarda ogni presidio, non solo il primo")


# ── [5] la sorgente e' un NOME ───────────────────────────────────────────────
def t_sorgente():
    print("\n[5] Il canale e' un NOME — e un cerchio nuovo e' davvero una riga")
    check(sorted(G.SORGENTI) == ["box", "circle_tower", "mail", "pyramid"],
          "i quattro canali sono dichiarati: Piramide, box, circle_tower, posta")
    check(G.SORGENTI["pyramid"]["si_consuma"] and G.SORGENTI["mail"]["si_consuma"]
          and not G.SORGENTI["box"]["si_consuma"]
          and not G.SORGENTI["circle_tower"]["si_consuma"],
          "e dice quali si CONSUMANO leggendoli — e' cio' che decide se il "
          "presidio va nutrito o puo' guardare da solo")
    check(G.SORGENTI["box"]["puo_rientrare"]
          and G.SORGENTI["circle_tower"]["puo_rientrare"]
          and not G.SORGENTI["pyramid"]["puo_rientrare"],
          "e quali possono RIENTRARE: su box e circle_tower cio' che il "
          "sistema produce puo' tornare come innesco — li' un anello e' "
          "possibile, sulla Piramide no")

    # un refuso non e' un cerchio muto: e' un rifiuto
    try:
        G.Garrison(catalogo={"x": Voce(trigger_source="posta")}, state_dir=None)
        check(False, "canale scritto male: ACCETTATO")
    except ValueError as e:
        check("posta" in str(e) and "mail" in str(e),
              "un refuso nel nome del canale e' un RIFIUTO che elenca i nomi "
              "buoni, non un cerchio che non si apre mai")

    # LA PROVA DELLA DECISIONE: due cerchi su due canali diversi girano con lo
    # STESSO codice. Nessun ramo, nessun metodo nuovo, nessuna seconda coppia
    # di manopole — e senza aggiungere una riga da nessuna parte.
    o = Orologio()
    g = G.Garrison(catalogo={
        "k1_tower": Voce(trigger_source="pyramid", trigger_batch=2),
        "altro":    Voce(trigger_source="box", trigger_batch=2,
                         trigger_cooldown=300)},
        state_dir=None, orologio=o)
    check(sorted(g.watches()) == ["altro", "k1_tower"],
          "due presidi, due canali, un solo percorso di codice")
    g.signal("pyramid", "k1_tower", "p1")
    g.signal("box", "altro", "b1")
    check(g.signal("pyramid", "k1_tower", "p2").payloads == ("p1", "p2"),
          "la Piramide apre il suo cerchio...")
    check(g.signal("box", "altro", "b2").payloads == ("b1", "b2"),
          "...e le box il loro, senza vedersi")

    # una busta dal canale sbagliato non si mescola: solleva
    g3 = G.Garrison(catalogo=CAT, state_dir=None)
    try:
        g3.signal("box", "k1_tower", "x")
        check(False, "busta da un altro canale: ACCETTATA")
    except ValueError as e:
        check("ascolta" in str(e),
              "una busta dal canale sbagliato e' un rifiuto: due mondi non "
              "finiscono nella stessa coda")


# ── [6] l'innesco viene dalla VOCE ───────────────────────────────────────────
def t_dalla_voce():
    print("\n[6] L'innesco si legge dalla voce di catalogo, con getattr")
    # una voce SENZA il campo (cioe' ogni voce di oggi) non e' un errore
    g = G.Garrison(catalogo={"reflection": Voce(box="kingdom")}, state_dir=None)
    check(g.watches() == {},
          "una voce senza il campo non da' AttributeError: da' zero presidi — "
          "ed e' per questo che il Garrison gira PRIMA che il campo esista")

    g2 = G.Garrison(catalogo={"a": Voce(box="kingdom"),
                              "b": Voce(box="recruit", trigger_source="pyramid")},
                    state_dir=None)
    check(sorted(g2.watches()) == ["b"], "si presidia solo chi lo dichiara")
    check(g2.watches()["b"].box == "recruit",
          "la box la porta la voce, non il presidio: qui non si ridichiara niente")

    # il catalogo puo' essere un callable (risoluzione differita)
    g3 = G.Garrison(catalogo=lambda: CAT, state_dir=None)
    check(sorted(g3.watches()) == ["k1_tower"], "il catalogo puo' arrivare pigro")

    # un catalogo rotto degrada, non esplode
    def rotto():
        raise RuntimeError("catalogo irraggiungibile")
    try:
        g4 = G.Garrison(catalogo=rotto, state_dir=None)
        check(False, "catalogo rotto passato come callable: silenzio")
    except RuntimeError:
        check(True, "un callable che esplode esplode (e' codice del chiamante)")
    # ...ma il ripiego sul catalogo VERO e' fail-soft, ed e' il caso del Drago
    import inspect
    src = inspect.getsource(G.Garrison._voci)
    check("except Exception" in src and "return {}" in src,
          "il catalogo VERO irraggiungibile degrada a zero presidi, non a un crash")


# ── [7] i divieti, sul sorgente ──────────────────────────────────────────────
def t_divieti():
    print("\n[7] NON dispaccia, NON ruba canali, NON legge l'ambiente")
    percorso = os.path.join(QUI, "circle_garrison.py")
    albero = ast.parse(open(percorso, encoding="utf-8").read(), filename=percorso)

    # Identificatori VERI, non testo: docstring e commenti citano `manifest_ref`
    # e `box_targets` apposta, per dire che non si toccano. Un guard a regex
    # confonderebbe la promessa con la violazione.
    nomi = set()
    for n in ast.walk(albero):
        if isinstance(n, ast.Name):
            nomi.add(n.id)
        elif isinstance(n, ast.Attribute):
            nomi.add(n.attr)
        elif isinstance(n, ast.keyword) and n.arg:
            nomi.add(n.arg)
        elif isinstance(n, ast.arg):
            nomi.add(n.arg)
        elif isinstance(n, ast.FunctionDef):
            nomi.add(n.name)

    for vietato, perche in (
            ("manifest_ref",  "chi comanda a chi resta un altro cancello"),
            ("box_targets",   "idem: il tetto della box non si tocca da qui"),
            ("session_queue", "il Garrison non accoda sessioni"),
            ("CircleRequest", "il Garrison non costruisce richieste"),
            ("read_pending",  "la Piramide ha gia' un padrone: leggerla ARCHIVIA"),
            ("pending_orders", "e la posta del Re pure"),
            ("read_failures", "nemmeno l'archivio dei fallimenti si apre da qui"),
            ("getenv",        "i percorsi stanno in circle_paths.py"),
            ("environ",       "idem: nessuna lettura d'ambiente sparsa"),
            ("by_name",       "nessun comando si valida qui")):
        check(vietato not in nomi, f"nessun uso di `{vietato}` — {perche}")

    # import di modulo: solo stdlib
    mod = [n for n in albero.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    nomi_mod = set()
    for n in mod:
        if isinstance(n, ast.Import):
            nomi_mod.update(a.name.split(".")[0] for a in n.names)
        elif n.module:
            nomi_mod.add(n.module.split(".")[0])
    proibiti = {"circle", "circle_pro", "circle_dragon", "prince", "circle_pyramid",
                "circle_tower", "kingdom_manifest", "lawyer"}
    check(not (nomi_mod & proibiti),
          f"nessun import di regno a livello di MODULO — solo stdlib "
          f"({', '.join(sorted(nomi_mod))})")

    # ...ma circle_pro DEVE essere importato pigro, dentro una funzione:
    # e' la meta' che rende vera la promessa "importabile da solo"
    differiti = set()
    for f in ast.walk(albero):
        if not isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for n in ast.walk(f):
            if isinstance(n, ast.Import):
                differiti.update(a.name.split(".")[0] for a in n.names)
            elif isinstance(n, ast.ImportFrom) and n.module:
                differiti.add(n.module.split(".")[0])
    check("circle_pro" in differiti,
          "il catalogo si risolve con un import DIFFERITO (precedente: prince.py:88-95)")
    # 20/12 (dafare 273, passo 3c) — la freccia che `test_garrison_integrazione.py` provava fino al
    # 31/10: il Garrison non importa NESSUNO DEI SUOI CHIAMANTI, ne' a livello di modulo ne' dentro
    # una funzione. Non «nessun modulo del regno»: `circle_pro` lo importa, pigro, ed e' il catalogo.
    # L'elenco e' chiuso a mano (regola 10): chi da' al Garrison un chiamante nuovo lo aggiunge qui.
    chiamanti = {"prince", "circle_dragon", "circle_librarian", "circle_king"}
    check(not ((nomi_mod | differiti) & chiamanti),
          f"the Garrison imports none of its callers ({', '.join(sorted(chiamanti))}), at module level "
          f"or deferred — it imports: {', '.join(sorted(differiti - nomi_mod)) or 'nothing'} (deferred)")

    # `listdir` c'e', ma SOLO sul proprio stato: il divieto e' "non aprire un
    # canale", non "non toccare mai il disco". Un guard che confondesse le due
    # cose costringerebbe a girargli intorno, ed e' cosi' che i guard muoiono.
    dove_listdir = set()
    for f in ast.walk(albero):
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(f):
                if isinstance(n, ast.Attribute) and n.attr == "listdir":
                    dove_listdir.add(f.name)
    check(dove_listdir <= {"_load"},
          f"`listdir` compare solo in _load, cioe' sulla propria cartella di "
          f"stato — mai su un canale (trovato in: {sorted(dove_listdir) or 'nessuno'})")


# ── [8] stato su disco ───────────────────────────────────────────────────────
def t_stato():
    print("\n[8] Lo stato: un file per presidio, e sa quando non fidarsi")
    d = tempfile.mkdtemp(prefix="garrison_", dir=_TMP)
    d2 = d3 = d4 = None
    dir_stato = os.path.join(d, "sotto", "garrison")

    o = Orologio()
    g = G.Garrison(catalogo=CAT, state_dir=dir_stato, orologio=o)
    g.signal("pyramid", "k1_tower", "A", mittente="k1")
    g.signal("pyramid", "k1_tower", "B", mittente="k3")
    check(os.path.isdir(dir_stato), "la cartella di stato si crea, genitori compresi")
    check(sorted(os.listdir(dir_stato)) == ["k1_tower.json"],
          "un file, col nome del presidio — non un documento unico")

    # riavvio
    g2 = G.Garrison(catalogo=CAT, state_dir=dir_stato, orologio=o)
    check(g2.report()[0]["in_coda"] == 2,
          "le due buste sono ancora li' dopo un riavvio: l'accumulo non riparte da zero")
    ap = g2.signal("pyramid", "k1_tower", "C", mittente="k1")
    check(ap is not None and ap.payloads == ("A", "B", "C"),
          "e la terza busta apre il cerchio come se non fosse successo niente")
    check(ap.mittenti == ("k1", "k3", "k1"),
          "il mittente sopravvive al disco: con venti regni, 'da chi viene "
          "questo materiale' o esce di qui o non esiste piu'")

    # il cooldown sopravvive anche lui
    g3 = G.Garrison(catalogo=CAT, state_dir=dir_stato, orologio=o)
    for x in "DEF":
        g3.signal("pyramid", "k1_tower", x)
    check(g3.report()[0]["in_coda"] == 3,
          "riavvio dentro il cooldown: resta cooldown, non si riapre subito")

    # canale cambiato nel catalogo -> le buste vecchie si buttano, e si dice
    g4 = G.Garrison(catalogo={"k1_tower": Voce(trigger_source="box",
                                               trigger_batch=3,
                                               trigger_cooldown=1)},
                    state_dir=dir_stato, orologio=o)
    check(g4.report()[0]["in_coda"] == 0,
          "canale cambiato: le buste del canale vecchio NON entrano nel primo "
          "cerchio del nuovo")

    # un cerchio non piu' presidiato: le sue buste restano visibili, non sparite
    g5 = G.Garrison(catalogo={"altro": Voce(trigger_source="pyramid")},
                    state_dir=dir_stato, orologio=o)
    check("k1_tower" in g5.orphans(),
          "buste di un cerchio non piu' presidiato: orfane, non cancellate "
          "in silenzio al primo avvio")
    g5.forget("k1_tower")
    check("k1_tower" not in g5.orphans()
          and "k1_tower.json" not in os.listdir(dir_stato),
          "si buttano deliberatamente con forget(), file compreso")

    # UN file corrotto perde UN presidio, non tutti — e' meta' del motivo per
    # cui i file sono separati
    d2 = tempfile.mkdtemp(prefix="garrison2_", dir=_TMP)
    catalogo2 = {"a": Voce(trigger_source="pyramid", trigger_batch=3),
                 "b": Voce(trigger_source="pyramid", trigger_batch=3)}
    ga = G.Garrison(catalogo=catalogo2, state_dir=d2, orologio=Orologio())
    ga.signal("pyramid", "a", 1); ga.signal("pyramid", "a", 2)
    ga.signal("pyramid", "b", 1); ga.signal("pyramid", "b", 2)
    open(os.path.join(d2, "a.json"), "w").write("{non-json")
    gb = G.Garrison(catalogo=catalogo2, state_dir=d2, orologio=Orologio())
    stato = {r["spec_key"]: r["in_coda"] for r in gb.report()}
    check(stato == {"a": 0, "b": 2},
          "un file corrotto azzera il SUO presidio e lascia intatto l'altro "
          "(col documento unico si perdeva tutto)")

    # UN FILE VALIDO COL CONTENUTO SBAGLIATO. E' il caso che il banco non
    # provava: il try/except di `_load` copriva solo il `json.load`, quindi un
    # `discarded: "abc"` faceva saltare `int()` FUORI dalla protezione,
    # l'eccezione saliva a __init__ e il Garrison non partiva — l'opposto
    # esatto della proprieta' rivendicata. (Revisione esterna.)
    d3 = tempfile.mkdtemp(prefix="garrison_tipi_", dir=_TMP)
    cat3 = {"a": Voce(trigger_source="pyramid", trigger_batch=3),
            "b": Voce(trigger_source="pyramid", trigger_batch=3)}
    for chiave, disc in (("a", "non-un-numero"), ("b", 0)):
        json.dump({"version": G.STATE_VERSION, "spec_key": chiave,
                   "source": "pyramid", "discarded": disc, "last_opened": None,
                   "queue": [{"ts": 1, "source": "pyramid", "payload": "x"},
                             {"ts": 2, "source": "pyramid", "payload": "y"}]},
                  open(os.path.join(d3, f"{chiave}.json"), "w"))
    with cattura() as log:
        gm = G.Garrison(catalogo=cat3, state_dir=d3, orologio=Orologio())
        check({r["spec_key"]: r["in_coda"] for r in gm.report()} == {"a": 0, "b": 2},
              "JSON valido ma coi tipi sbagliati: perde SOLO il suo presidio — "
              "prima non partiva proprio nessuno")
        check(log.dice("malformed", "a.json"),
              "e lo dice nominando il file, non genericamente")

    # `last_opened: true` non e' un'apertura al primo secondo del 1970
    json.dump({"version": G.STATE_VERSION, "spec_key": "b", "source": "pyramid",
               "queue": [], "last_opened": True, "discarded": 0},
              open(os.path.join(d3, "b.json"), "w"))
    gb2 = G.Garrison(catalogo=cat3, state_dir=d3, orologio=Orologio())
    check(gb2.report()[1]["ultima_apertura"] is None and bool(gb2.not_loaded("b")),
          "last_opened=true e' un booleano, non l'istante 1.0 — in Python "
          "isinstance(True, int) e' vero, e qui conta. E dal 21/12 non e' nemmeno "
          "«mai aperto»: il presidio resta FERMO (v. [20])")

    # gli scarti di scrittura di un processo morto non restano per sempre
    d4 = tempfile.mkdtemp(prefix="garrison_tmp_", dir=_TMP)
    open(os.path.join(d4, "mezzo_scritto.tmp"), "w").write("x")
    G.Garrison(catalogo=CAT, state_dir=d4, orologio=Orologio())
    check(os.listdir(d4) == [],
          "i .tmp lasciati da un processo morto fra mkstemp e replace si "
          "rimuovono all'avvio: stessa logica dell'orfano, applicata agli scarti")

    # versione futura: ignorata invece che interpretata a caso
    json.dump({"version": 99, "spec_key": "b", "queue": [1, 2, 3]},
              open(os.path.join(d2, "b.json"), "w"))
    gc = G.Garrison(catalogo=catalogo2, state_dir=d2, orologio=Orologio())
    check({r["spec_key"]: r["in_coda"] for r in gc.report()}["b"] == 0,
          "stato di una versione che non conosce: ignorato, non indovinato")

    # nessuna cartella: memoria e basta, e funziona lo stesso
    g8 = G.Garrison(catalogo=CAT, state_dir=None, orologio=o)
    check(g8.signal("pyramid", "k1_tower", 1) is None, "state_dir=None gira comunque")


# ── [9] il tetto ─────────────────────────────────────────────────────────────
def t_tetto():
    print("\n[9] Il tetto delle buste: si scarta, si conta, non si tace")
    o = Orologio()
    # `trigger_max_wait` enorme: serve solo a rendere COSTRUIBILE un presidio
    # con batch sopra il tetto — senza rete la costruzione ora lo rifiuta, ed e'
    # esattamente la correzione del bug che questo blocco non vedeva.
    g = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=100,
                                       trigger_cooldown=0,
                                       trigger_max_wait=10**9)},
                   state_dir=None, tetto_buste=5, orologio=o)
    for i in range(12):
        g.signal("pyramid", "t", i)
    r = g.report()[0]
    check(r["in_coda"] == 5, "la coda non supera il tetto")
    check(r["scartate"] == 7, "e le scartate si contano: 7, non un silenzio")
    check("scartate 7" in g.tabella(), "la tabella lo dice a chi guarda")
    coda = [b["payload"] for b in g._queues["t"]]
    check(coda == [7, 8, 9, 10, 11],
          "si scartano le PIU' VECCHIE: quel che resta e' il materiale recente")

    # L'ASSERZIONE CHE MANCAVA. Questo blocco costruiva gia' `batch` sopra il
    # tetto (100 su 5) e controllava solo il taglio e il conteggio — non ha mai
    # chiesto se il presidio si APRISSE. Non si apriva, e non si sarebbe aperto
    # mai: la coda viene tagliata prima di raggiungere il batch. Il caso era nel
    # banco, l'asserzione che lo scopriva no. (Revisione esterna.)
    o.avanza(10 * 365 * 86_400)
    check(g.patrol() == [] and not g.report()[0]["pronto"],
          "premessa del bug: con batch sopra il tetto, dieci anni dopo il "
          "presidio e' ancora chiuso — 'batch pieno' e' impossibile, non raro")
    check(g.report()[0]["avvisi"],
          "e ora lo dice, permanentemente, invece di lasciarlo dedurre: "
          f"{g.report()[0]['avvisi']}")

    # ...e senza max_wait a fare da rete, non si costruisce proprio
    with cattura():
        try:
            G.Garrison(catalogo={"t": Voce(trigger_source="pyramid",
                                           trigger_batch=250)},
                       state_dir=None)
            check(False, "batch oltre il tetto senza max_wait: ACCETTATO")
        except ValueError as e:
            check("non si apre MAI" in str(e) and "tetto_buste" in str(e),
                  "batch oltre il tetto e nessuna rete: rifiutato alla "
                  "costruzione, con scritto cosa fare")
    with cattura() as log:
        G.Garrison(catalogo={"t": Voce(trigger_source="pyramid",
                                       trigger_batch=250,
                                       trigger_max_wait=60)}, state_dir=None)
        check(log.dice("trigger_batch=250", "non scattera' mai"),
              "con max_wait a fare da rete passa, ma con un avviso esplicito")


# ── [10] le manopole ─────────────────────────────────────────────────────────
def t_manopole():
    print("\n[10] Le manopole sono validate alla costruzione")
    casi = [
        ({"trigger_source": "pyramid", "trigger_batch": 0},    "batch=0"),
        ({"trigger_source": "pyramid", "trigger_batch": -1},   "batch negativo"),
        ({"trigger_source": "pyramid", "trigger_batch": 2.5},  "batch non intero"),
        ({"trigger_source": "pyramid", "trigger_batch": True}, "batch booleano"),
        ({"trigger_source": "pyramid", "trigger_cooldown": -1}, "cooldown negativo"),
        ({"trigger_source": "pyramid", "trigger_cooldown": "600"}, "cooldown stringa"),
        ({"trigger_source": "piramide"},                    "canale scritto male"),
    ]
    for campi, eti in casi:
        try:
            G.Garrison(catalogo={"x": Voce(**campi)}, state_dir=None)
            check(False, f"{eti}: ACCETTATO")
        except ValueError:
            check(True, f"{eti}: rifiutato alla costruzione, non alla prima busta")

    w = G.Watch(spec_key="x", source="pyramid")
    check(w.batch == 1 and w.cooldown == 0.0,
          "i default sono il comportamento di prima: apri subito, nessun silenzio")


# ── [11] chi non e' presidiato ───────────────────────────────────────────────
def t_non_presidiati():
    print("\n[11] Chi non e' presidiato non passa di qui, e lo dice forte")
    g = G.Garrison(catalogo=CAT, state_dir=None)
    # 03/09 sera — AUDIT ESTERNO. `CAT` contiene solo `k1_tower`: `watched()`
    # su QUALUNQUE altro nome torna falso, quindi questo controllo era verde
    # per costruzione e non misurava niente. ⚠️ E la sua motivazione descriveva
    # un cerchio che a riga 193 questo stesso file dichiara USCITO dal catalogo.
    # ⚖️ Il controcampo va contro un nome che nel catalogo C'E': cosi' il verde
    # significa «il Garrison distingue», non «il nome non c'e'».
    check(g.watched("k1_tower") and not g.watched("news"),
          "il Garrison DISTINGUE: presidia il k1_tower (che dichiara l'innesco) "
          "e non il news — non e' un `False` per nome sconosciuto")
    check(not g.watched("reflection"),
          "e il reflection non e' presidiato: e' USCITO dal catalogo il 23/08 "
          "(v. riga 193), non e' un cerchio in attesa di presidio")
    check(not g.watched("recruit"),
          "il recruit non e' presidiato (trigger manuale dalla Princess)")
    try:
        g.signal("pyramid", "reflection", "x")
        check(False, "segnalare un cerchio non presidiato: ACCETTATO")
    except KeyError as e:
        check("k1_tower" in str(e),
              "solleva ed elenca chi e' presidiato: un refuso di cablaggio si "
              "vede subito, non sotto forma di una riunione che non parte mai")


# ── [12] l'orologio all'indietro ─────────────────────────────────────────────
def t_orologio():
    print("\n[12] L'orologio spostato indietro non blocca il presidio per sempre")
    o = Orologio()
    g = G.Garrison(catalogo={"z": Voce(trigger_source="pyramid", trigger_batch=1,
                                       trigger_cooldown=100)},
                   state_dir=None, orologio=o)
    check(g.signal("pyramid", "z", 1) is not None, "prima apertura")
    o.avanza(-10_000)     # ntp, ora legale, container ripristinato
    # 20/12 (T4 della lettura indipendente del disegno 3c v5): fino a quel giorno l'ultima apertura
    # «nel futuro» si TOGLIEVA, e il cooldown diventava zero — con l'orologio indietro di un secondo
    # si aprivano due cerchi a un secondo di distanza. Ora si riporta ad ADESSO: il cooldown dura la
    # sua lunghezza da questo momento. Non per sempre, e non niente.
    check(g.signal("pyramid", "z", 2) is None,
          "orologio indietro: il cooldown NON si azzera — la seconda busta non apre subito")
    o.avanza(99)
    check(g.patrol() == [], "e a 99 secondi da adesso (cooldown 100) non apre ancora")
    o.avanza(1)
    aperte = g.patrol()
    check(len(aperte) == 1 and aperte[0].payloads == (2,),
          "a 100 secondi apre: un cooldown calcolato su un futuro riparte da adesso, "
          "invece di durare per sempre")
    o2 = Orologio()
    g2 = G.Garrison(catalogo={"z": Voce(trigger_source="pyramid", trigger_batch=1,
                                        trigger_cooldown=300)},
                    state_dir=None, orologio=o2)
    g2.signal("pyramid", "z", 1)
    o2.avanza(-1)
    check(g2.signal("pyramid", "z", 2) is None,
          "indietro di UN secondo: nessuna seconda apertura a un secondo dalla prima")


# ── [14] la fame ─────────────────────────────────────────────────────────────
def t_fame():
    print("\n[14] La fame: una busta sola non deve restare in coda per sempre")
    # IL CASO REALE: un errore arriva, non ne arrivano altri. Con batch=5 e le
    # sole due manopole minime, quel problema non si guarda mai — e non c'e'
    # nessun errore da nessuna parte: il sistema fa quel che gli e' stato detto.
    o = Orologio()
    cieco = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid",
                                           trigger_batch=5,
                                           trigger_cooldown=3600)},
                       state_dir=None, orologio=o)
    cieco.signal("pyramid", "t", "un errore solo")
    o.avanza(10 * 365 * 86_400)
    check(cieco.patrol() == [] and cieco.report()[0]["in_coda"] == 1,
          "senza max_wait, dopo DIECI ANNI la busta e' ancora in coda — e il "
          "cooldown non c'entra niente: e' un minimo, come il batch")

    # con la terza manopola: si apre a batch incompleto
    o2 = Orologio()
    g = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=5,
                                       trigger_cooldown=3600,
                                       trigger_max_wait=1800)},
                   state_dir=None, orologio=o2)
    g.signal("pyramid", "t", "un errore solo")
    o2.avanza(1799)
    check(g.patrol() == [], "prima dell'attesa massima non si apre")
    o2.avanza(2)
    ap = g.patrol()
    check(len(ap) == 1 and ap[0].payloads == ("un errore solo",),
          "scaduta l'attesa massima si apre con quello che c'e' — batch 1 su 5")
    check("attesa massima" in ap[0].motivo and "batch 1/5" in ap[0].motivo,
          f"e il motivo dice PERCHE', non solo che e' successo: {ap[0].motivo}")
    check("cooldown" not in ap[0].motivo,
          "alla prima apertura nessun cooldown e' stato atteso, e il motivo "
          "non lo inventa")

    # il batch pieno vince comunque, e prima
    o3 = Orologio()
    g2 = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=3,
                                        trigger_max_wait=1800)},
                    state_dir=None, orologio=o3)
    for i in range(3):
        ultimo = g2.signal("pyramid", "t", i)
    check(ultimo is not None and "batch 3 pieno" in ultimo.motivo,
          "a batch pieno si apre subito: max_wait e' un tetto, non un ritardo")

    # IL COOLDOWN NON SI SCAVALCA: max_wait piu' corto del cooldown vale il cooldown
    o4 = Orologio()
    g3 = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=2,
                                        trigger_cooldown=3600,
                                        trigger_max_wait=600)},
                    state_dir=None, orologio=o4)
    g3.signal("pyramid", "t", "a")
    check(g3.signal("pyramid", "t", "b") is not None, "prima apertura, a batch pieno")
    g3.signal("pyramid", "t", "c")
    o4.avanza(700)                      # oltre max_wait, dentro il cooldown
    check(g3.patrol() == [],
          "max_wait scaduto ma cooldown attivo: NON si apre — il tetto alla "
          "spesa non lo sfonda una manopola di liveness")
    o4.avanza(3000)
    check(len(g3.patrol()) == 1, "scaduto anche il cooldown, allora si apre")

    # max_wait con batch=1 non farebbe niente: si dice, non si lascia passare
    try:
        G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=1,
                                       trigger_max_wait=600)}, state_dir=None)
        check(False, "max_wait con batch=1: ACCETTATO")
    except ValueError as e:
        check("non fa niente" in str(e),
              "max_wait con batch=1 e' un permesso che non arriva: rifiutato")

    # LA PIENA CONTINUA. Se il cronometro misurasse la busta piu' VECCHIA IN
    # CODA, una piena che eccede il tetto lo terrebbe spento per sempre: la
    # busta piu' vecchia viene scartata e sostituita da una appena arrivata,
    # quindi l'attesa non cresce mai. Misurato prima della correzione: 600s di
    # piena, 115 buste scartate, ZERO aperture — il cerchio sui fallimenti
    # resta chiuso proprio durante un incidente. (Revisione esterna.)
    o6 = Orologio()
    gp = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid",
                                        trigger_batch=100,
                                        trigger_max_wait=100)},
                    state_dir=None, tetto_buste=5, orologio=o6)
    aperte = []
    for _ in range(20):
        for i in range(6):
            gp.signal("pyramid", "t", i)
        o6.avanza(30)
        aperte += gp.patrol()
    check(len(aperte) >= 5,
          f"sotto una piena continua il presidio si apre lo stesso "
          f"({len(aperte)} volte in 600s): il cronometro misura da quando c'e' "
          f"materiale non guardato, non l'eta' della busta sopravvissuta")
    check(gp.report()[0]["scartate"] > 0,
          "e le scartate restano visibili: si perde il vecchio, si tiene il "
          "recente, e il conto si vede")

    # un ts nel futuro non spegne max_wait per sempre
    o5 = Orologio()
    g4 = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=5,
                                        trigger_max_wait=100)},
                    state_dir=None, orologio=o5)
    g4._queues["t"] = [{"ts": o5(), "source": "pyramid", "payload": "x"}]
    g4._primo["t"] = o5() + 999_999          # orologio tornato indietro
    o5.avanza(101)
    check(g4.patrol() == [] and g4._primo["t"] == o5(),
          "l'istante nel futuro viene CORRETTO al giro in cui si incontra: "
          "ignorarlo e basta avrebbe tenuto max_wait spento per sempre")
    o5.avanza(101)
    check(len(g4.patrol()) == 1,
          "e dal giro dopo l'attesa conta davvero: si e' perso un giro, non la "
          "liveness")


# ── [13] la scala dichiarata ─────────────────────────────────────────────────
def t_scala():
    print("\n[13] Centoventi presidi: una busta tocca UN file, non tutti")
    d = tempfile.mkdtemp(prefix="garrison_scala_", dir=_TMP)
    catalogo = {f"c{i:03d}": Voce(box=f"box{i % 20}", trigger_source="pyramid",
                                  trigger_batch=5, trigger_cooldown=60)
                for i in range(120)}
    o = Orologio()
    g = G.Garrison(catalogo=catalogo, state_dir=d, orologio=o)
    check(len(g.watches()) == 120, "120 presidi, e nessun ramo per nessuno di loro")

    # c000 e c001 aprono subito al quinto, poi si riempiono di nuovo e restano
    # trattenuti dal cooldown: e' lo stato in cui la ronda ha qualcosa da fare.
    for i in range(10):
        g.signal("pyramid", "c000", i, mittente="k1")
        g.signal("pyramid", "c001", i, mittente="k7")
    prima = {n: os.stat(os.path.join(d, n)).st_mtime_ns for n in os.listdir(d)}
    o.avanza(1)
    g.signal("pyramid", "c002", "x", mittente="k3")
    dopo = {n: os.stat(os.path.join(d, n)).st_mtime_ns for n in os.listdir(d)}
    toccati = sorted(n for n in dopo if prima.get(n) != dopo[n])
    check(toccati == ["c002.json"],
          f"una busta riscrive SOLO il suo presidio: {toccati} — col documento "
          f"unico ne avrebbe riscritti 120, cioe' il costo di una busta "
          f"sarebbe cresciuto col numero di cerchi del sistema")
    check(len(os.listdir(d)) == 3,
          "e i 117 presidi silenziosi non hanno nemmeno un file: si paga cio' "
          "che si usa")

    # due regni diversi sullo stesso presidio: il mittente si conserva per busta
    g.signal("pyramid", "c002", "y", mittente="k9")
    check([b["mittente"] for b in g._queues["c002"]] == ["k3", "k9"],
          "due regni sulla stessa Piramide: ogni busta si porta dietro il suo "
          "mittente, e nessuna decisione del Garrison lo legge")

    # la ronda su 120 presidi apre solo chi e' pronto
    o.avanza(10_000)
    aperture = g.patrol()
    check(sorted(ap.spec_key for ap in aperture) == ["c000", "c001"],
          f"la ronda apre solo chi ha il batch pieno ed e' fuori cooldown: "
          f"{len(aperture)} su 120")

    # le chiavi non devono collidere nel nome del file
    check(G._safe_name("a.b") != G._safe_name("a_b_x")
          and G._safe_name("K1_Tower") == "k1_tower",
          "la regola del nome file e' quella di recruit_staging, e _load "
          "denuncia due chiavi che finirebbero nello stesso file")


# ── [15] i buchi che la revisione ha misurato ────────────────────────────────
def t_angoli():
    print("\n[15] Gli angoli scoperti — misurati da una revisione, non a occhio")

    # (a) IL PERCORSO DI PRODUZIONE: catalogo=None, risoluzione pigra vera.
    # Nessun controllo lo esercitava: ogni Garrison del banco passava catalogo=
    # esplicito. Ma e' cosi' che il Drago lo costruira' (M5).
    with cattura() as log:
        g = G.Garrison(state_dir=None)
        # ⚠️ RISCRITTO IL 07/08. Diceva «degrada a zero presidi», e nell'albero
        # completo e' diventato falso per la ragione giusta: circle_pro E'
        # raggiungibile e il catalogo dichiara un innesco, quindi la
        # risoluzione pigra ora TROVA un presidio. Il controllo che conta non
        # era il numero: e' che la strada del Drago (`catalogo=None`) dia
        # ESATTAMENTE la stessa cosa della strada esplicita del blocco [1] —
        # se divergessero, il presidio misurato dai banchi non sarebbe quello
        # che gira in produzione.
        try:
            import circle_pro as _cp
        except Exception:
            _cp = None
        if _cp is None:
            check(g.watches() == {},
                  "catalogo=None e circle_pro irraggiungibile: degrada a zero "
                  "presidi invece di sollevare — il Drago non muore per un "
                  "catalogo che non c'e'")
            check(log.dice("catalogo dei cerchi PRO non raggiungibile")
                  or log.dice("nessuna cartella di stato"),
                  "e lo dice invece di tacere")
        else:
            esplicito = G.Garrison(catalogo=_cp.CATALOGO, state_dir=None)
            check(sorted(g.watches()) == sorted(esplicito.watches())
                  and sorted(g.watches()) == ["k1_tower", "outpost_report"],
                  f"catalogo=None risolve da solo il catalogo VERO e trova "
                  f"gli stessi presidi della strada esplicita "
                  f"({sorted(g.watches())}) — e' il percorso che usa il Drago")
            check(log.dice("nessuna cartella di stato"),
                  "e l'assenza di stato si dice invece di tacere")

    # (b) I QUATTRO FORMATI DI `tabella()`: 3 su 4 non erano mai letti, in uno
    # strumento che esiste apposta per «un colpo d'occhio».
    o = Orologio()
    g = G.Garrison(catalogo={"a": Voce(trigger_source="pyramid", trigger_batch=2,
                                       trigger_cooldown=300),
                             "b": Voce(trigger_source="pyramid", trigger_batch=5,
                                       trigger_max_wait=900)},
                   state_dir=None, orologio=o)
    check("accumula 0/2" in g.tabella(), "formato 1: accumula N/M")
    g.signal("pyramid", "b", 1)
    check("apre fra 900s" in g.tabella(), "formato 2: accumula, e quando apre")
    g.signal("pyramid", "a", 1)
    g.signal("pyramid", "a", 2)          # apre, parte il cooldown
    g.signal("pyramid", "a", 3)
    g.signal("pyramid", "a", 4)          # batch pieno, ma in cooldown
    check("cooldown" in g.tabella(), "formato 3: batch pieno trattenuto")
    o.avanza(400)
    check("PRONTO (batch)" in g.tabella(),
          "formato 4: PRONTO, e dice per quale dei due motivi")

    # (c) `report()` e' LETTURA PURA — non tocca l'istante delle buste
    g2 = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=5,
                                        trigger_max_wait=10)},
                    state_dir=None, orologio=o)
    g2._queues["t"] = [{"ts": o(), "source": "pyramid", "payload": "x"}]
    g2._primo["t"] = o() + 9999
    prima = g2._primo["t"]
    g2.report(); g2.tabella()
    check(g2._primo["t"] == prima,
          "report() e tabella() non correggono l'istante nel futuro: "
          "l'ispezione non muta cio' che ispeziona (lo fa _valuta)")

    # (d) manopole: max_wait negativo, e box non stringa
    for campi, eti in ((dict(trigger_source="pyramid", trigger_batch=2,
                             trigger_max_wait=-1), "max_wait negativo"),):
        try:
            G.Garrison(catalogo={"x": Voce(**campi)}, state_dir=None)
            check(False, f"{eti}: ACCETTATO")
        except ValueError:
            check(True, f"{eti}: rifiutato")
    try:
        G.Watch(spec_key="x", source="pyramid", box=123)
        check(False, "box non stringa: ACCETTATO")
    except ValueError:
        check(True, "box non stringa: rifiutato come ogni altro campo")

    # (e) una busta senza `ts`, o con un `ts` che non e' un numero
    o2 = Orologio()
    g3 = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid", trigger_batch=9,
                                        trigger_max_wait=50)},
                    state_dir=None, orologio=o2)
    g3._queues["t"] = [{"source": "pyramid", "payload": "senza ts"},
                       {"ts": "non un numero", "source": "pyramid", "payload": "y"}]
    g3._primo.pop("t", None)      # stato vecchio: `first_ts` non esisteva
    check(g3.patrol() == [], "busta senza ts: si tratta come arrivata adesso")
    o2.avanza(51)
    check(len(g3.patrol()) == 1,
          "e dal giro dopo l'attesa conta: un dato malformato non spegne "
          "max_wait per sempre")

    # (f) il salvataggio che fallisce: morbido, ma non muto
    d = tempfile.mkdtemp(prefix="garrison_ko_", dir=_TMP)
    non_una_cartella = os.path.join(d, "file")
    open(non_una_cartella, "w").write("x")
    with cattura() as log:
        g4 = G.Garrison(catalogo=CAT, state_dir=os.path.join(non_una_cartella, "sotto"),
                        orologio=Orologio())
        g4.signal("pyramid", "k1_tower", "A")
        check(g4.report()[0]["in_coda"] == 1,
              "stato non salvabile: l'accumulo continua in memoria, nessun crash")
        check(log.dice("NOT saved"),
              "e si logga come errore — da quel momento un riavvio lo perde")

    # (g) cartella di stato illeggibile
    d2 = tempfile.mkdtemp(prefix="garrison_perm_", dir=_TMP)
    os.chmod(d2, 0o000)
    try:
        # Era `check(log.dice("illeggibile") or True, ...)`: sempre verde, cioe'
        # peggio di un salto, perche' sembrava di aver misurato qualcosa. Se
        # l'ambiente non fa rispettare i permessi (root nel container, tmpfs)
        # il controllo si SALTA, dichiarandolo.
        if os.access(d2, os.R_OK):
            salta("chmod 0o000 non blocca la lettura in questo ambiente")
        else:
            with cattura() as log:
                G.Garrison(catalogo=CAT, state_dir=d2, orologio=Orologio())
                check(log.dice("illeggibile"),
                      "cartella di stato illeggibile: riparte da vuoto, e lo dice")
    finally:
        os.chmod(d2, 0o755)


    # (h) forget() sui casi che non sono orfani
    g5 = G.Garrison(catalogo=CAT, state_dir=None, orologio=Orologio())
    check(g5.forget("k1_tower") == 0 and g5.forget("mai_esistito") == 0,
          "forget() su chi non e' orfano non fa niente e non solleva")

    # (h2) DUE CHIAVI CHE FINISCONO NELLO STESSO FILE DI STATO.
    # Il controllo c'era, ma dentro `_load`, cioe' dopo un `isdir` — quindi
    # saltava esattamente al PRIMO avvio, che e' anche il momento in cui un
    # refuso nel catalogo e' piu' probabile. Verificato prima della correzione:
    # `K1_Tower` e `k1.tower` producevano UN file, la coda del primo spariva,
    # zero avvisi. Ora si rifiuta, e senza guardare il disco.
    d3 = tempfile.mkdtemp(dir=_TMP)
    for dove in (None, os.path.join(d3, "mai_creata")):
        eti = "None" if dove is None else "cartella mai creata"
        try:
            G.Garrison(catalogo={"K1_Tower": Voce(trigger_source="pyramid"),
                                 "k1.tower": Voce(trigger_source="pyramid")},
                       state_dir=dove)
            check(False, f"collisione di nomi (state_dir={eti}): ACCETTATA")
        except ValueError as e:
            check("stesso file di stato" in str(e) and "K1_Tower" in str(e),
                  f"collisione rifiutata anche con state_dir={eti} — e' una "
                  f"proprieta' del CATALOGO, non del disco")

    # (i) IL LOG COME CANALE DI VERITA': i tre avvisi che contano, letti nel
    # contenuto e non solo eseguiti.
    with cattura() as log:
        G.Garrison(catalogo={"z": Voce(trigger_source="box", trigger_batch=2)},
                   state_dir=None)
        check(log.dice("anello", "cooldown=0"),
              "l'avviso sugli anelli dice ANELLO e dice cooldown=0")
    with cattura() as log:
        gg = G.Garrison(catalogo=CAT, state_dir=None, orologio=Orologio())
        gg._last["k1_tower"] = 10 ** 12
        gg._queues["k1_tower"] = [{"ts": 0, "source": "pyramid", "payload": i}
                                  for i in range(3)]
        gg.patrol()
        check(log.dice("the clock went back"),
              "l'avviso sull'orologio dice ORA cosa e' successo")


# ── [16] l'invariante, provato su sequenze casuali ───────────────────────────
def t_invariante():
    print("\n[16] Gli invarianti, provati su 400 sequenze casuali")
    # Un'affermazione sul COMPORTAMENTO invece che su un esempio scritto a mano:
    # e' il livello a cui il bug del tetto sarebbe uscito da solo. Seme fisso —
    # un banco che fallisce a giorni alterni non si puo' usare.
    #
    # NOTA: il primo invariante che avevo scritto qui era SBAGLIATO («se il
    # batch e' raggiungibile la coda si svuota»). Falso: un batch INCOMPLETO
    # senza max_wait deve restare fermo, ed e' il comportamento voluto. Il
    # generatore l'ha detto in dodici casi su quattrocento. Sono due invarianti,
    # non uno.
    import random
    rnd = random.Random(20260804)
    rotti_liveness, rotti_fermi, rifiuti_sbagliati = [], [], []
    costruiti = rifiutati = 0

    for _ in range(400):
        batch = rnd.randint(1, 12)
        tetto = rnd.randint(1, 12)
        cool = rnd.choice([0, 5, 60])
        attesa = rnd.choice([0, 30, 120]) if batch > 1 else 0
        conf = (batch, tetto, cool, attesa)
        try:
            o = Orologio()
            g = G.Garrison(catalogo={"t": Voce(trigger_source="pyramid",
                                               trigger_batch=batch,
                                               trigger_cooldown=cool,
                                               trigger_max_wait=attesa)},
                           state_dir=None, tetto_buste=tetto, orologio=o)
            costruiti += 1
        except ValueError:
            rifiutati += 1
            # INVARIANTE 0: si rifiuta SOLO cio' che e' provatamente morto —
            # batch irraggiungibile e nessuna rete. Un rifiuto piu' largo
            # sarebbe un vincolo inventato.
            if not (batch > tetto and attesa <= 0):
                rifiuti_sbagliati.append(conf)
            continue

        for _ in range(rnd.randint(1, 30)):
            g.signal("pyramid", "t", 1)
            o.avanza(rnd.randint(0, 40))
            g.patrol()
        o.avanza(max(cool, attesa) * 3 + 10_000)
        g.patrol()
        resta = g.report()[0]["in_coda"]

        # INVARIANTE 1 — liveness: con max_wait, dopo tempo abbondante non
        # resta niente fermo. E' la promessa della terza manopola.
        if attesa > 0 and resta > 0:
            rotti_liveness.append(conf + (resta,))
        # INVARIANTE 2 — nessun batch COMPLETO resta chiuso. Senza max_wait un
        # batch incompleto aspetta, ed e' giusto; uno completo mai.
        if attesa == 0 and resta >= batch:
            rotti_fermi.append(conf + (resta,))

    # batch=1 non entra nel giro casuale (max_wait sarebbe rifiutato), quindi
    # la sua liveness va provata a parte invece di essere data per ovvia.
    o1 = Orologio()
    g1 = G.Garrison(catalogo={"u": Voce(trigger_source="pyramid", trigger_batch=1,
                                        trigger_cooldown=60)},
                    state_dir=None, orologio=o1)
    aperte1 = 0
    for _ in range(20):
        g1.signal("pyramid", "u", 1)
        o1.avanza(rnd.randint(0, 40))
        aperte1 += len(g1.patrol())
    o1.avanza(10_000)
    aperte1 += len(g1.patrol())
    check(aperte1 > 0 and g1.report()[0]["in_coda"] == 0,
          f"batch=1 (il default): nessuna busta resta ferma, {aperte1} aperture "
          f"— provato, non dato per ovvio")

    check(not rifiuti_sbagliati,
          f"si rifiuta solo il presidio provatamente morto (batch oltre il "
          f"tetto e nessuna rete): {rifiutati} rifiutati su 400"
          + (f" — SBAGLIATI: {rifiuti_sbagliati[:3]}" if rifiuti_sbagliati else ""))
    check(not rotti_liveness,
          f"con max_wait nessuna sequenza lascia buste ferme ({costruiti} "
          f"presidi provati)"
          + (f" — ROTTE: {rotti_liveness[:3]}" if rotti_liveness else ""))
    check(not rotti_fermi,
          "e senza max_wait non resta MAI un batch completo chiuso"
          + (f" — ROTTE: {rotti_fermi[:3]}" if rotti_fermi else ""))


# ── [17] R4-5: il costo della scrittura, MISURATO ────────────────────────────
def t_costo_scrittura():
    print("\n[17] Il costo di `signal()` su disco — un numero, non un'opinione")
    # R4-5 dell'audit esterno: `signal()` scrive su disco a OGNI busta
    # (mkstemp+replace, sincroni, sull'event loop). La scelta del Re il 07/08
    # e' stata lasciarlo com'e' — durabilita' e atomicita' sono la stessa riga
    # di codice, e sia "solo transizioni" sia "debounce" comprano velocita'
    # pagandola con una finestra in cui la busta vive solo in memoria — «alle
    # due condizioni: l'invariante scritta, e il tetto misurato».
    # Questo blocco e' la seconda condizione. Non prova che sia veloce: prova
    # che il costo E' NOTO e che non cresce col numero di presidi.
    import time as _t
    stato = tempfile.mkdtemp(prefix="garrison_costo_", dir=_TMP)
    stato2 = None
    # Un presidio solo, mille buste. `batch` alto e `tetto` alto: si
    # misura la SCRITTURA, non l'apertura.
    g = G.Garrison(catalogo={"solo": Voce(trigger_source="pyramid",
                                          trigger_batch=5_000)},
                   state_dir=stato, tetto_buste=5_000)
    N = 1_000
    GIRI = 3

    def _costo(presidio, voce):
        # 02/11 (voce 217): il migliore di tre giri, non uno solo. Il tetto sotto giudica il
        # codice, e un giro lento lo fa il disco: il 22/10 lo stesso codice ha dato da 6.9 a
        # 29.6 ms a busta nello stesso container. Il migliore resta sopra il tetto se e' lenta
        # la scrittura, non se lo e' stato il disco per un momento.
        tempi = []
        for giro in range(GIRI):
            t0 = _t.perf_counter()
            for i in range(N):
                presidio.signal("pyramid", voce, {"i": giro * N + i})
            tempi.append((_t.perf_counter() - t0) / N)
        return min(tempi)

    uno = _costo(g, "solo")

    # Gli stessi mille segnali con 120 presidi vivi accanto. E' LA
    # domanda della scala: se il costo per busta cresce col catalogo,
    # il file-per-presidio non sta mantenendo la promessa per cui esiste.
    molti = {f"c{i:03d}": Voce(trigger_source="pyramid",
                               trigger_batch=5_000) for i in range(120)}
    stato2 = tempfile.mkdtemp(prefix="garrison_costo2_", dir=_TMP)
    g2 = G.Garrison(catalogo=molti, state_dir=stato2, tetto_buste=5_000)
    centoventi = _costo(g2, "c000")

    print(f"      misurato: {uno * 1e6:.0f} µs/busta con 1 presidio, "
          f"{centoventi * 1e6:.0f} µs/busta con 120")

    # IL TETTO, e va letto come un tetto e non come una prestazione: su
    # una macchina lenta o un filesystem di rete il numero sale. Quello
    # che deve reggere e' l'ORDINE DI GRANDEZZA — millisecondi, non
    # decimi — perche' e' cio' che rende accettabile una scrittura
    # sincrona sull'event loop del Drago.
    check(uno < 0.010,
          f"una busta costa {uno * 1e6:.0f} µs (<10 ms) — il tetto sotto "
          f"cui la scrittura sincrona sul loop del Drago e' accettabile")

    # LA PROPRIETA' CHE CONTA DAVVERO: il costo NON dipende da quanti
    # presidi ci sono. E' esattamente cio' che il file-per-presidio
    # compra rispetto al documento unico, e senza questa misura sarebbe
    # solo un'affermazione nel commento di M3.
    # ⚠️ LE DUE ASSERZIONI RELATIVE SONO PER NATURA FRAGILI SOTTO CARICO
    # (rilievo di un audit esterno, ed e' giusto): due misure di tempo
    # prese di seguito su una macchina condivisa possono divergere per
    # ragioni che non c'entrano col codice. Il margine e' quindi largo —
    # si vuole cogliere un cambio di ORDINE DI GRANDEZZA, cioe' il giorno
    # che qualcuno rimette il documento unico e il costo diventa lineare
    # nei presidi. **Se un giorno lampeggiano, il punto e' questo, non una
    # regressione**: si rigira, e se resta rosso si guarda la forma del
    # numero, non il numero.
    check(centoventi < uno * 5 + 0.002,
          f"e con 120 presidi resta dello stesso ordine "
          f"({centoventi * 1e6:.0f} µs vs {uno * 1e6:.0f} µs): il costo "
          f"per busta NON cresce col catalogo — e' cio' che il "
          f"file-per-presidio compra")

    # E il conto pratico che il Re puo' rifare: alla cadenza vera del
    # k1_tower (una busta ogni ~49h per regno) il costo e' irrilevante;
    # il numero serve per il giorno in cui i regni sono venti e la
    # cadenza della Torre si alza.
    al_secondo = 1.0 / uno
    check(al_secondo > 100,
          f"tetto dichiarato: ~{al_secondo:.0f} buste/s per presidio su "
          f"questa macchina. Il k1_tower ne fa una ogni ~49h")

    # ── DOVE STA DAVVERO IL COSTO, e non e' dove sembrava ────────────
    # `_save` serializza la CODA INTERA a ogni busta, quindi il costo per
    # busta cresce con la lunghezza della coda — non col numero di
    # presidi. Le due misure sopra tengono la coda libera di arrivare a
    # 1000, cioe' misurano un caso che in produzione non esiste: e'
    # `TETTO_BUSTE` a limitare la coda, ed e' lui il vero tetto al costo.
    # Misurarlo qui e' cio' che rende il numero utilizzabile invece che
    # spaventoso.
    stato3 = tempfile.mkdtemp(prefix="garrison_costo3_", dir=_TMP)
    g3 = G.Garrison(catalogo={"solo": Voce(trigger_source="pyramid",
                                           trigger_batch=G.TETTO_BUSTE)},
                    state_dir=stato3)      # tetto_buste = il default vero
    for i in range(G.TETTO_BUSTE):         # coda gia' al tetto
        g3.signal("pyramid", "solo", {"i": i})
    t0 = _t.perf_counter()
    for i in range(200):
        g3.signal("pyramid", "solo", {"i": i})
    al_tetto = (_t.perf_counter() - t0) / 200
    print(f"      a coda piena (TETTO_BUSTE={G.TETTO_BUSTE}): "
          f"{al_tetto * 1e6:.0f} µs/busta — questo e' il tetto vero")
    check(al_tetto < uno * 1.5,
          f"a coda piena costa MENO del caso a coda libera "
          f"({al_tetto * 1e6:.0f} vs {uno * 1e6:.0f} µs): il costo cresce "
          f"con la CODA, non coi presidi, ed e' TETTO_BUSTE a limitarlo — "
          f"il caso peggiore di produzione e' questo, non quello. "
          f"(Margine largo apposta: e' un confronto fra due misure di "
          f"tempo, v. la nota qui sopra.)")


    # L'invariante di R4-5 dev'essere SCRITTA, non solo vera: se qualcuno
    # rende asincrono uno dei due metodi, la riga che glielo dice deve
    # essere sotto i suoi occhi.
    doc = G.Garrison.__doc__ or ""
    check("atomic" in doc.lower() or "ATOMICITA'" in doc,
          "l'invariante di atomicita' e' scritta nel docstring della classe")
    check("async def" in doc,
          "e nomina `async def` — cioe' il gesto esatto che la rompe, "
          "non un principio generale che nessuno riconosce quando lo fa")
    import inspect
    check(not inspect.iscoroutinefunction(G.Garrison.signal)
          and not inspect.iscoroutinefunction(G.Garrison.patrol),
          "e signal()/patrol() sono ANCORA sincroni: l'invariante vale. "
          "Si chiede a `inspect`, non al testo del sorgente — un "
          "`async def   signal` con due spazi, o un decoratore che "
          "avvolge, sfuggirebbero a una ricerca di stringa e passerebbero "
          "verdi (rilievo di un audit esterno: si misura la proprieta', "
          "non il suo sintomo testuale)")


# ── [18] le due validazioni non devono divergere ─────────────────────────────
def t_due_validazioni():
    print("\n[18] `CircleSpec` e `Watch` validano l'innesco DUE volte: non divergano")
    # Osservazione di un audit esterno, e non era un bug: la difesa in
    # profondita' e' voluta (il Garrison gira anche su un catalogo finto, e
    # deve rifiutare da solo). Il rischio e' che le due tabelle si allontanino
    # a una modifica futura — una accetta cio' che l'altra rifiuta, e chi
    # legge una delle due si fa un'idea sbagliata di cosa sia legale.
    # Il rischio non si chiude con un commento: si misura.
    try:
        import circle_pro as cp
    except Exception:
        salta("circle_pro non importabile: il confronto vuole entrambe le parti")
        return
    import dataclasses

    base = cp.spec("k1_tower")
    casi = [
        ("sorgente inventata",      dict(trigger_source="posta")),
        ("batch zero",              dict(trigger_source="pyramid", trigger_batch=0)),
        ("batch negativo",          dict(trigger_source="pyramid", trigger_batch=-3)),
        ("cooldown negativo",       dict(trigger_source="pyramid", trigger_cooldown=-1.0)),
        ("max_wait negativo",       dict(trigger_source="pyramid", trigger_max_wait=-1.0)),
        ("max_wait con batch 1",    dict(trigger_source="pyramid", trigger_batch=1,
                                         trigger_max_wait=60.0)),
        ("manopole senza sorgente", dict(trigger_source=None, trigger_batch=5)),
    ]
    divergenti = []
    for nome, campi in casi:
        # (a) lo SPEC rifiuta?
        try:
            voce = dataclasses.replace(base, **campi)
            spec_ok = True
        except Exception:
            voce, spec_ok = None, False
        # (b) e il GARRISON, sulla stessa forma? Se lo spec l'ha gia'
        # rifiutata non si puo' nemmeno costruire la voce: quel caso e'
        # coperto da (a), e chiedere al Garrison sarebbe impossibile.
        gar_ok = None
        if spec_ok:
            try:
                G.Garrison(catalogo={"k1_tower": voce}, state_dir=None)
                gar_ok = True
            except Exception:
                gar_ok = False
        if spec_ok and gar_ok:
            divergenti.append(f"{nome}: passa a ENTRAMBI")
    check(not divergenti,
          "nessuna forma illegale supera tutte e due le validazioni"
          + (f" — PASSA: {divergenti}" if divergenti else
             f" ({len(casi)} forme provate)"))

    # E la forma LEGALE dev'essere accettata da entrambi, o la difesa in
    # profondita' sarebbe diventata un divieto: e' l'altro verso, e senza
    # questo il controllo sopra sarebbe soddisfatto anche da un Garrison che
    # rifiuta tutto.
    try:
        G.Garrison(catalogo={"k1_tower": base}, state_dir=None)
        legale = True
    except Exception:
        legale = False
    check(legale,
          "e la voce VERA passa da entrambe — la difesa in profondita' non e' "
          "diventata un divieto")


# ── [19] an opening that is not saved does not exist (20/12, dafare 273, step 3c) ───────────────
def t_apertura_salvata():
    print("\n[19] An opening that is not saved does not exist; a state that did not load stays still")
    import stat as _stat
    real_replace, real_fsync = os.replace, os.fsync
    rotto = [False]

    def replace(a, b, *k, **kw):
        if rotto[0]:
            raise OSError(28, "No space left on device")
        return real_replace(a, b, *k, **kw)

    def voce(cooldown=300, batch=1):
        return Voce(box="outpost", trigger_source="pyramid", trigger_batch=batch, trigger_cooldown=cooldown)

    def nomi(coda):
        return [b["payload"]["receipt"] for b in coda]

    def busta(g, nome, chiave="o"):
        return g.signal("pyramid", chiave, {"receipt": nome}, mittente="outpost")

    G.os.replace = replace
    try:
        # (a) the signal that would open, with the save broken
        d = tempfile.mkdtemp(prefix="garrison_v5_", dir=_TMP)
        o = Orologio(1000)
        fai = lambda: G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)   # noqa: E731
        g = fai()
        rotto[0] = True
        with cattura() as log:
            ap = busta(g, "R1.json")
            ronde = []
            for _ in range(5):
                o.avanza(1)
                ronde.append(g.patrol())
        check(ap is None and ronde == [[]] * 5,
              "il salvataggio fallisce: il segnale che aprirebbe NON apre, e nemmeno cinque ronde")
        check(g.room("o") == 0 and g.report()[0]["unsaved"] is True,
              "room() e' 0 finche' l'ultimo salvataggio e' fallito, e report() lo dice (unsaved)")
        check(nomi(g._queues["o"]) == ["R1.json"] and not os.path.exists(g._path("o")),
              "la busta di quel segnale e' ancora in coda (in memoria), e sul disco non c'e' niente")
        check(sum("NOT saved" in r for r in log.righe) == 1,
              "il salvataggio fallito si dice UNA volta nel log, non a ogni giro")
        check(not any("apertura 'o'" in r for r in log.righe),
              "e la riga «apertura» NON si scrive per un'apertura che non esiste")
        check(not [n for n in os.listdir(d) if n.endswith(".tmp")],
              "sei salvataggi falliti non lasciano nessun .tmp nella cartella di stato")
        # (b) the disk comes back
        rotto[0] = False
        o.avanza(1)
        with cattura() as log:
            aps = g.patrol()
        check(len(aps) == 1 and nomi(aps[0].buste) == ["R1.json"] and g.room("o") > 0
              and g.report()[0]["unsaved"] is False,
              "il disco torna: la ronda dopo apre UNA volta, con R1, e room() torna")
        check(sum("apertura 'o'" in r for r in log.righe) == 1,
              "la riga «apertura» si scrive una volta, quando l'apertura esiste")
        # (c) the cooldown holds THROUGH A RESTART: the fault at the end of the cooldown, from the patrol and from the signal
        for come in ("patrol", "signal"):
            d = tempfile.mkdtemp(prefix="garrison_v5_", dir=_TMP)
            o = Orologio(1000)
            fai = lambda: G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)   # noqa: E731
            g = fai()
            vere = [(o.t, nomi(busta(g, "R0.json").buste))]
            for r in ("R1.json", "R2.json"):
                o.avanza(1)
                busta(g, r)
            o.t = 1300.0
            rotto[0] = True
            guasta = g.patrol() if come == "patrol" else busta(g, "R3.json")
            rotto[0] = False
            g2 = fai()                                   # restart: what the disk holds
            o.avanza(1)
            vere += [(o.t, nomi(a.buste)) for a in g2.patrol()]
            g3 = fai()
            o.avanza(1)
            vere += [(o.t, nomi(a.buste)) for a in g3.patrol()]
            distanze = [b[0] - a[0] for a, b in zip(vere, vere[1:])]
            check(guasta in ([], None) and len(vere) == 2 and vere[1][1] == ["R1.json", "R2.json"]
                  and all(x >= 300 for x in distanze),
                  f"guasto alla scadenza del cooldown ({come}), poi DUE riavvii: le aperture vere sono due, a "
                  f"{distanze} secondi (cooldown 300), e R1 e R2 arrivano a un'apertura — un riavvio non "
                  f"ripete un cerchio pagato")
        # (d) the timers go back exactly, also the one _valuta moves when the clock went back
        g = G.Garrison(catalogo={"o": voce(batch=2)}, state_dir=tempfile.mkdtemp(dir=_TMP), orologio=o)
        busta(g, "A.json")
        prima = (list(g._queues["o"]), dict(g._primo), dict(g._last), dict(g._discarded))
        rotto[0] = True
        o.avanza(5)
        ap = busta(g, "B.json")
        rotto[0] = False
        check(ap is None and nomi(g._queues["o"]) == ["A.json", "B.json"] and g._primo == prima[1]
              and g._last == prima[2] and g._discarded == prima[3],
              "l'apertura non salvata si disfa per intero: la coda (con la busta appena arrivata), il primo "
              "arrivo, l'ultima apertura, gli scarti sono quelli di prima")
        # (e) a patrol that opens nothing writes nothing
        scritture = [0]

        def conta(a, b, *k, **kw):
            scritture[0] += 1
            return real_replace(a, b, *k, **kw)
        g = G.Garrison(catalogo={"o": voce()}, state_dir=tempfile.mkdtemp(dir=_TMP), orologio=o)
        busta(g, "R0.json")
        busta(g, "R1.json")
        G.os.replace = conta
        for _ in range(3):
            o.avanza(1)
            g.patrol()
        G.os.replace = replace
        check(scritture[0] == 0, "tre ronde su una coda ferma per il cooldown non scrivono niente sul disco")
        # (e-bis) the patrol tries again the save that failed, also when nothing opens
        g = G.Garrison(catalogo={"o": voce()}, state_dir=tempfile.mkdtemp(dir=_TMP), orologio=o)
        busta(g, "R0.json")                              # opens: the cooldown starts
        rotto[0] = True
        o.avanza(1)
        busta(g, "R1.json")                              # held by the cooldown, and NOT saved
        fermo = g.room("o")
        rotto[0] = False
        o.avanza(1)
        aperte = g.patrol()                              # still in the cooldown: nothing opens
        check(fermo == 0 and aperte == [] and g.room("o") > 0
              and nomi(json.load(open(g._path("o")))["queue"]) == ["R1.json"],
              "una busta in coda col salvataggio fallito, dentro il cooldown: la ronda dopo RITENTA il "
              "salvataggio anche se non apre — la busta e' sul disco e room() torna")
        # (f) the save of an OPENING is durable (fsync of the file and of the folder); of a waiting envelope, not
        sync = []
        G.os.fsync = lambda fd: (sync.append(_stat.S_ISDIR(os.fstat(fd).st_mode)), real_fsync(fd))[1]
        try:
            o.avanza(1)
            busta(g, "R2.json")
            in_attesa = list(sync)
            o.avanza(400)
            aps = g.patrol()
            check(in_attesa == [] and len(aps) == 1 and sync == [False, True],
                  "il salvataggio di una busta che aspetta non fa fsync; quello di un'APERTURA si': del file e "
                  "poi della cartella (un arresto della macchina non riporta indietro la coda svuotata)")

            def fsync_rotto(fd):
                raise OSError(5, "Input/output error")
            G.os.fsync = fsync_rotto
            o.avanza(400)
            ap = busta(g, "R9.json")
            check(ap is None and nomi(g._queues["o"]) == ["R9.json"] and g.room("o") == 0,
                  "se OGNI fsync fallisce l'apertura non esiste: si ferma su quello del FILE, prima della "
                  "rinomina, e la busta resta in coda (il guasto della SOLA cartella e' un'altra cosa: [20] (c))")
        finally:
            G.os.fsync = real_fsync
    finally:
        G.os.replace = real_replace

    # (g) queued(): every queue, watched and orphaned; a copy
    d = tempfile.mkdtemp(prefix="garrison_v5_", dir=_TMP)
    o = Orologio(1000)
    g = G.Garrison(catalogo={"o": voce(), "vecchio": voce()}, state_dir=d, orologio=o)
    for chiave in ("o", "vecchio"):
        busta(g, f"{chiave}-0.json", chiave)
        o.avanza(1)
        busta(g, f"{chiave}-1.json", chiave)
    g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)        # `vecchio` is not watched any more
    q = g.queued()
    check(set(q) == {"o", "vecchio"} and nomi(q["o"]) == ["o-1.json"] and nomi(q["vecchio"]) == ["vecchio-1.json"],
          "queued(): tutte le code che il Garrison conosce — presidiate E ORFANE")
    q["o"][0]["payload"] = "scarabocchio"
    check(nomi(g.queued()["o"]) == ["o-1.json"] and g.loaded_whole and g.loaded_files == 2
          and g.load_problems == [],
          "ed e' una copia; due file letti interi: loaded_whole vero, loaded_files 2, nessun problema")
    check(not hasattr(G.Garrison, "held"), "`held` non c'e' piu': nessuno chiede al Garrison cosa «tiene»")

    # (h) what _load found. Listed by hand: (what, the files, kwargs, loaded_whole, still, a word of the problem)
    def stato(chiave, ricevute, versione=1, sorgente="pyramid", ultima=990.0):
        return {"version": versione, "spec_key": chiave, "source": sorgente, "ts": 1.0,
                "queue": [{"ts": 1.0, "source": sorgente, "mittente": "outpost", "payload": {"receipt": r}}
                          for r in ricevute], "last_opened": ultima, "first_ts": 1.0, "discarded": 0}
    R = ["R1.json", "R2.json", "R3.json"]
    righe = [
        ("cartella vuota", {}, {}, True, False, ""),
        ("un file buono", {"o.json": stato("o", R)}, {}, True, False, ""),
        ("un orfano e un file buono", {"o.json": stato("o", R), "x.json": stato("x", ["X.json"])}, {}, True, False, ""),
        ("il file del presidio di un'ALTRA VERSIONE", {"o.json": stato("o", R, versione=2)}, {}, False, True, "version"),
        ("il file del presidio MALFORMATO", {"o.json": b"{not json"}, {}, False, True, "malformed"),
        ("il file del presidio che non e' uno stato (una lista)", {"o.json": b"[1]"}, {}, False, True, "version"),
        ("un tipo sbagliato dentro (discarded non numerico)",
         {"o.json": dict(stato("o", R), discarded="abc")}, {}, False, True, "malformed"),
        ("un file di un'altra versione che NESSUN presidio possiede",
         {"o.json": stato("o", R), "altro.json": stato("altro", [], versione=9)}, {}, False, False, "altro.json"),
        ("un'ALTRA SORGENTE (le buste si buttano, il cooldown resta)",
         {"o.json": stato("o", R, sorgente="box")}, {}, False, False, "another source"),
        ("una coda di tre TAGLIATA a un tetto di due", {"o.json": stato("o", R)}, {"tetto_buste": 2}, False, False,
         "3 entries"),
        ("una voce della coda che NON e' una busta", {"o.json": dict(stato("o", R), queue=[7])}, {}, False, False,
         "1 entries"),
    ]
    for cosa, file, kw, intero, fermo, parola in righe:
        d = tempfile.mkdtemp(prefix="garrison_v5_", dir=_TMP)
        for nome, doc in file.items():
            with open(os.path.join(d, nome), "wb") as f:
                f.write(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        prima = {n: open(os.path.join(d, n), "rb").read() for n in file}
        o = Orologio(1000)                                   # 10 s after the opening on record (990), cooldown 300
        with cattura() as log:
            g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o, **kw)
            ap = busta(g, "R4.json")
            ronda = g.patrol()
        check(g.loaded_whole is intero and (parola in " ".join(g.load_problems)) and bool(g.not_loaded("o")) is fermo,
              f"{cosa}: loaded_whole {intero}, presidio {'FERMO' if fermo else 'attivo'}"
              + (f", e il problema nomina «{parola}»" if parola else ""))
        if fermo:
            dopo = {n: open(os.path.join(d, n), "rb").read() for n in file}
            check(ap is None and ronda == [] and g.room("o") == 0 and dopo == prima
                  and g.report()[0]["not_loaded"] and sum("NOT saved" in r for r in log.righe) == 1,
                  "   ... FERMO: non apre (ne' dal segnale ne' dalla ronda, benche' senza cooldown in memoria), "
                  "room() 0, il file NON e' riscritto, e si dice una volta")
        elif "o.json" in file and cosa != "cartella vuota":
            check(ap is None, "   ... attivo, e il cooldown registrato (10 secondi fa) VALE: il segnale non apre")
    if os.geteuid() != 0:
        for cosa, guasta in (("il file del presidio illeggibile (modo 000)", lambda d: os.chmod(os.path.join(d, "o.json"), 0)),
                             ("la cartella di stato che non si elenca (modo 0300)", lambda d: os.chmod(d, 0o300))):
            d = tempfile.mkdtemp(prefix="garrison_v5_", dir=_TMP)
            with open(os.path.join(d, "o.json"), "w") as f:
                json.dump(stato("o", R), f)
            with open(os.path.join(d, "altro.json"), "w") as f:
                json.dump(stato("altro", [], ultima=None), f)
            prima = open(os.path.join(d, "o.json"), "rb").read()
            guasta(d)
            o = Orologio(1000)
            g = G.Garrison(catalogo={"o": voce(), "altro": voce()}, state_dir=d, orologio=o)
            ap, ap_altro = busta(g, "R4.json"), busta(g, "A.json", "altro")
            os.chmod(d, 0o700)
            os.chmod(os.path.join(d, "o.json"), 0o600)
            tutti = "cartella" in cosa
            check(not g.loaded_whole and ap is None and g.room("o") == 0
                  and open(os.path.join(d, "o.json"), "rb").read() == prima
                  and (ap_altro is None) is tutti,
                  f"{cosa}: il presidio resta fermo a 10 s dall'apertura registrata, il suo file e' INTATTO "
                  f"(R1..R3 ancora sul disco) — "
                  + ("e sono fermi TUTTI i presidi" if tutti else "e l'altro presidio lavora"))
            g2 = G.Garrison(catalogo={"o": voce(), "altro": voce()}, state_dir=d, orologio=o)
            check(g2.loaded_whole and nomi(g2.queued()["o"]) == R and g2._last["o"] == 990.0 and not g2.not_loaded("o"),
                  "   ... riparato e riavviato: carica la coda e il cooldown di prima, e riparte")
    else:
        salta("stato illeggibile / cartella non elencabile: il banco gira come root")
    a_file = os.path.join(tempfile.mkdtemp(dir=_TMP), "file")
    open(a_file, "w").close()
    g = G.Garrison(catalogo={"o": voce()}, state_dir=os.path.join(a_file, "stato"), orologio=Orologio(1000))
    check(not g.loaded_whole and g.not_loaded("o") and busta(g, "R.json") is None and g.room("o") == 0,
          "una cartella di stato che non c'e' e non si puo' creare: «non si sa», non «niente» — tutto fermo")
    g = G.Garrison(catalogo={"o": voce()}, state_dir=None, orologio=Orologio(1000))
    check(g.loaded_whole and g.loaded_files == 0 and busta(g, "R.json") is not None,
          "memoria e basta (state_dir=None): niente da caricare, niente di fermo")


def t_revisione_codice_3c():
    print("\n[20] The review of the 3c code (21/12): a time that is not a number, a file with the wrong key, "
          "a folder that cannot be fsynced, the log in English")
    import stat as _stat

    def voce(cooldown=300, batch=1):
        return Voce(box="outpost", trigger_source="pyramid", trigger_batch=batch, trigger_cooldown=cooldown)

    def nomi(coda):
        return [b["payload"]["receipt"] for b in coda]

    def busta(g, nome, chiave="o"):
        return g.signal("pyramid", chiave, {"receipt": nome}, mittente="outpost")

    def stato(chiave="o", ricevute=("R2.json",), sorgente="pyramid", **campi):
        doc = {"version": 1, "spec_key": chiave, "source": sorgente, "ts": 1.0,
               "queue": [{"ts": 1.0, "source": sorgente, "mittente": "outpost", "payload": {"receipt": r}}
                         for r in ricevute], "last_opened": 990.0, "first_ts": 995.0, "discarded": 0}
        doc.update(campi)
        return doc

    def avvio(file, catalogo=None, chiave="o"):
        """A start at t=1000 — ten seconds after the opening on record, cooldown 300 — on a state folder
        that holds `file`; then a signal and a patrol. Returns (garrison, opening of the signal, patrol,
        the folder, the log)."""
        d = tempfile.mkdtemp(prefix="garrison_rev_", dir=_TMP)
        for nome, doc in file.items():
            with open(os.path.join(d, nome), "wb") as f:
                f.write(doc if isinstance(doc, bytes) else json.dumps(doc).encode())
        with cattura() as log:
            g = G.Garrison(catalogo=catalogo or {"o": voce()}, state_dir=d, orologio=Orologio(1000))
            ap = busta(g, "R3.json", chiave)
            ronda = g.patrol()
        return g, ap, ronda, d, log

    def letto(d, nome="o.json"):
        return open(os.path.join(d, nome), "rb").read()

    # (a) D1 — a time of the state file that is THERE and is not a finite number. Listed by hand, field by
    # field: (the field, the value as JSON, does the watch stay still?). `null` and a number are the two that load.
    righe = [
        ("last_opened", '"1000.0"', True), ("last_opened", "true", True), ("last_opened", "false", True),
        ("last_opened", "[1000.0]", True), ("last_opened", "{}", True), ("last_opened", "NaN", True),
        ("last_opened", "-Infinity", True), ("last_opened", "Infinity", True), ("last_opened", "1" + "0" * 400, True),
        ("last_opened", "990.0", False), ("last_opened", "990", False), ("last_opened", "null", False),
        ("first_ts", '"995"', True), ("first_ts", "true", True), ("first_ts", "NaN", True),
        ("first_ts", "-Infinity", True), ("first_ts", "[1]", True),
        ("first_ts", "995.0", False), ("first_ts", "null", False),
    ]
    for campo, valore, fermo in righe:
        grezzo = json.dumps(stato(**{campo: "@@"})).replace('"@@"', valore).encode()
        g, ap, ronda, d, log = avvio({"o.json": grezzo})
        if fermo:
            check(not g.loaded_whole and "malformed" in g.not_loaded("o") and ap is None and ronda == []
                  and g.room("o") == 0 and letto(d) == grezzo,
                  f"{campo}={valore[:12]}: the watch stays STILL 10 s after the opening on record — it does "
                  f"not open, room() is 0, the file is not written over")
        elif campo == "last_opened" and valore == "null":
            check(g.loaded_whole and not g.not_loaded("o") and ap is not None and nomi(ap.buste) == ["R2.json", "R3.json"],
                  "last_opened=null: «never opened» is a TRUE value (a watch that has only held envelopes) — it loads "
                  "and opens")
        else:
            check(g.loaded_whole and not g.not_loaded("o") and ap is None and ronda == []
                  and nomi(g.queued()["o"]) == ["R2.json", "R3.json"],
                  f"{campo}={valore}: it loads whole, and the cooldown on record (10 seconds ago) HOLDS: no opening")
    # the same in the branch of ANOTHER SOURCE (the envelopes go, the cooldown stays — if it can be read)
    for valore, fermo in (('"990"', True), ("NaN", True), ("true", True), ("990.0", False)):
        grezzo = json.dumps(stato(sorgente="box", last_opened="@@")).replace('"@@"', valore).encode()
        g, ap, ronda, d, log = avvio({"o.json": grezzo})
        check(ap is None and ronda == [] and bool(g.not_loaded("o")) is fermo and (letto(d) == grezzo) is fermo,
              f"another source with last_opened={valore}: "
              + ("STILL, the file untouched" if fermo else "active, the cooldown holds and the new envelope waits"))

    # (b) D2 — the file has the NAME of a watch that is alive, and not exactly its key: it is not an orphan.
    # By hand: (what, the spec_key written — DEL = the field removed, still?)
    DEL = object()
    for cosa, chiave, fermo in (("no spec_key", DEL, True), ("an empty spec_key", "", True),
                                ("spec_key null", None, True), ("its spec_key in another case", "O", True),
                                ("the spec_key of another circle", "x", True), ("a number as spec_key", 5, True),
                                ("a list as spec_key", ["o"], True), ("its own spec_key", "o", False)):
        doc = stato()
        if chiave is DEL:
            del doc["spec_key"]
        else:
            doc["spec_key"] = chiave
        grezzo = json.dumps(doc).encode()
        g, ap, ronda, d, log = avvio({"o.json": grezzo})
        if fermo:
            check(g.orphans() == {} and not g.loaded_whole and bool(g.not_loaded("o")) and ap is None and ronda == []
                  and g.room("o") == 0 and letto(d) == grezzo,
                  f"o.json with {cosa}: NOT an orphan — the watch `o` stays STILL, it does not open 10 s after "
                  f"the opening on record and the file (with R2) is not written over")
        else:
            check(g.loaded_whole and ap is None and nomi(g.queued()["o"]) == ["R2.json", "R3.json"],
                  f"o.json with {cosa}: it loads, and the cooldown holds")
    g, ap, ronda, d, log = avvio({"o.json": stato(), "x.json": stato("x", ["X.json"]),
                                  "y.json": {k: v for k, v in stato("y", ["Y.json"]).items() if k != "spec_key"}})
    check(sorted(g.orphans()) == ["x", "y.json"] and g.loaded_whole and not g.not_loaded("o") and ap is None,
          "a file that does NOT have the name of a live watch is still an orphan, with or without a key: as before")
    # ... and the key inside is the one of ANOTHER watch that is alive (the adversarial round on the cure itself:
    # looked up by key first, a.json was «a copy of b» and watch `a` started as new)
    due = {"a": voce(), "b": voce()}
    di_b = json.dumps(stato("b", ["OLD.json"], last_opened=100.0)).encode()
    g, ap, ronda, d, log = avvio({"a.json": di_b, "b.json": stato("b")}, catalogo=due, chiave="a")
    check(bool(g.not_loaded("a")) and ap is None and ronda == [] and letto(d, "a.json") == di_b
          and not g.not_loaded("b") and g._last["b"] == 990.0 and nomi(g.queued()["b"]) == ["R2.json"]
          and g.orphans() == {} and not g.loaded_whole,
          "a.json with the key of `b` inside (another LIVE watch): `a` stays STILL and its file is not written "
          "over; `b` loads its OWN file (queue and cooldown), not that copy")
    g, ap, ronda, d, log = avvio({"a.json": stato("b"), "b.json": stato("a")}, catalogo=due, chiave="a")
    check(bool(g.not_loaded("a")) and bool(g.not_loaded("b")) and ap is None and ronda == []
          and busta(g, "B.json", "b") is None and g.orphans() == {},
          "two files SWAPPED (a.json with the key of b, b.json with the key of a): both watches stay still")

    # (b-bis) the twin of D2 — the KEY of a watch that is alive under a name that is not its file
    copia = stato(ricevute=["OLD.json"], last_opened=100.0)
    g, ap, ronda, d, log = avvio({"o.json": stato(), "o_copia.json": copia})
    check(g._last["o"] == 990.0 and nomi(g.queued()["o"]) == ["R2.json", "R3.json"] and ap is None and ronda == []
          and not g.not_loaded("o") and not g.loaded_whole and "o_copia.json" in " ".join(g.load_problems)
          and g.orphans() == {} and json.loads(letto(d, "o_copia.json")) == copia and log.dice("o_copia.json", "not read"),
          "a COPY of the file of `o` left in the folder (o_copia.json, an old queue and an old cooldown): it is not "
          "read — the queue and the cooldown of o.json hold, the watch works, loaded_whole is false, the copy stays "
          "where it is")
    g, ap, ronda, d, log = avvio({"a_copia.json": copia, "o.json": stato()})
    check(g._last["o"] == 990.0 and nomi(g.queued()["o"]) == ["R2.json", "R3.json"] and ap is None,
          "   ... whatever the order of the names (a_copia.json comes BEFORE o.json)")
    g, ap, ronda, d, log = avvio({"o_copia.json": copia})
    check(not g.loaded_whole and not g.not_loaded("o") and ap is not None and nomi(ap.buste) == ["R3.json"]
          and json.loads(letto(d, "o_copia.json")) == copia,
          "   ... the copy ALONE (the file of the watch is not there): the watch starts as new, as when its file "
          "was removed — the old queue of the copy does not come back")

    # (c) D4 — the fsync of the FOLDER fails, always: the rename is done, so the opening is given
    real_fsync = os.fsync
    guasto = [True]
    visti = []

    def fsync(fd):
        cartella = _stat.S_ISDIR(os.fstat(fd).st_mode)
        visti.append(cartella)
        if cartella and guasto[0]:
            raise OSError(22, "Invalid argument")
        return real_fsync(fd)

    d = tempfile.mkdtemp(prefix="garrison_rev_", dir=_TMP)
    o = Orologio(1000)
    G.os.fsync = fsync
    try:
        with cattura() as log:
            g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)
            ap1 = busta(g, "R1.json")
            sul_disco = json.load(open(g._path("o")))
            dopo_uno = (g.room("o"), g.report()[0]["not_durable"], g.report()[0]["unsaved"])
            o.avanza(301)
            ap2 = busta(g, "R2.json")
        check(ap1 is not None and nomi(ap1.buste) == ["R1.json"] and sul_disco["queue"] == []
              and sul_disco["last_opened"] == 1000.0 and dopo_uno[0] > 0 and "OSError" in dopo_uno[1]
              and dopo_uno[2] is False and visti[:2] == [False, True],
              "the fsync of the FOLDER fails after the rename: the opening is GIVEN (the disk already says "
              "«emptied»), room() stays open, report() says not_durable with the error and unsaved stays false")
        check(ap2 is not None and nomi(ap2.buste) == ["R2.json"]
              and sum("fsync of its folder failed" in r for r in log.righe) == 1,
              "   ... with the fault still there: the next opening is given too, and the log says it ONCE")
        g2 = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)
        o.avanza(10)
        check(g2.loaded_whole and nomi(g2.queued().get("o", ())) == [] and g2._last["o"] == 1301.0
              and busta(g2, "R3.json") is None,
              "   ... and a restart finds the emptied queue and the new cooldown: no report lost, no second "
              "opening inside the cooldown")
        o.avanza(301)
        ap3 = g2.patrol()
        acceso = g2.report()[0]["not_durable"]
        guasto[0] = False
        o.avanza(301)
        ap4 = busta(g2, "R4.json")
        check(len(ap3) == 1 and nomi(ap3[0].buste) == ["R3.json"] and "OSError" in acceso and ap4 is not None
              and g2.report()[0]["not_durable"] == "",
              "   ... the folder can be fsynced again: not_durable (set by the opening of the patrol) is cleared "
              "at the first durable opening")
        # the fsync of the FILE comes before the rename: there the opening still does not exist

        def fsync_del_file(fd):
            if not _stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError(5, "Input/output error")
            return real_fsync(fd)
        G.os.fsync = fsync_del_file
        o.avanza(301)
        ap5 = busta(g2, "R5.json")
        check(ap5 is None and nomi(g2.queued()["o"]) == ["R5.json"] and g2.room("o") == 0
              and g2.report()[0]["unsaved"] is True,
              "the fsync of the FILE fails (before the rename): the opening does NOT exist, the envelope goes back "
              "in the queue — what tells the two fsyncs apart is the rename")
    finally:
        G.os.fsync = real_fsync

    # (d) D6 — what the 3c writes in the log is in English. The lines are found by what they say NOW, and each
    # must have been captured: a check on no line would be green on nothing.
    ITALIANO = re.compile(r"\b(stato di|NON salvato|cio' che arriva|resta in memoria|riavvio lo perde|questo presidio|"
                          r"resta FERMO|non apre|finche'|riparato|il cooldown riparte|da adesso|ultima apertura|"
                          r"orologio|accumulo|illeggibile|malformato)\b")
    d = tempfile.mkdtemp(prefix="garrison_rev_", dir=_TMP)
    with open(os.path.join(d, "o.json"), "w") as f:
        f.write("{not json")
    o = Orologio(1000)
    real_replace = os.replace
    with cattura() as log:
        g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)
        busta(g, "R1.json")                                  # NOT saved: the watch did not load
        os.unlink(os.path.join(d, "o.json"))
        g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)
        busta(g, "R1.json")                                  # opens at 1000
        o.t = 900.0
        busta(g, "R2.json")                                  # the clock went back
        G.os.replace = lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device"))
        try:
            busta(g, "R3.json")                              # NOT saved: the write fails
        finally:
            G.os.replace = real_replace
    segni = ("unreadable or malformed: ", "NOT saved: its state file", "the cooldown starts again from now",
             "NOT saved: [Errno 28]", "the watch does not open")
    prese = {s: [r for r in log.righe if s in r] for s in segni}
    check(all(prese[s] for s in segni), "the five lines of the 3c were really written (premise): "
          + ", ".join(s for s in segni if not prese[s]))
    italiane = [r for s in segni for r in prese[s] if ITALIANO.search(r)]
    check(all(prese[s] for s in segni) and not italiane,
          "and none of them carries an Italian word (rule 8: a figure learns the language of the Kingdom from "
          "what reaches it)"
          + (f" — {italiane[0][:120]}" if italiane else ""))
    check(ITALIANO.search("[GARRISON] stato di 'o' NON salvato: x") is not None,
          "   ... counter-proof: the line as it was, in Italian, is caught by the check")


def t_seconda_revisione():
    print("\n[21] The second review of the 3c code (21/12): the cooldown on the clock that does not jump, "
          "copies all the way down, a watch that is still is not «ready»")
    import stat as _stat
    import time as _time

    def voce(cooldown=300, batch=1):
        return Voce(box="outpost", trigger_source="pyramid", trigger_batch=batch, trigger_cooldown=cooldown)

    def nomi(coda):
        return [b["payload"]["receipt"] for b in coda]

    def busta(g, nome, chiave="o"):
        return g.signal("pyramid", chiave, {"receipt": nome}, mittente="outpost")

    def nuovo(o, m=None, d=None):
        d = d or tempfile.mkdtemp(prefix="garrison_rev2_", dir=_TMP)
        return G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o, **({"monotono": m} if m else {})), d

    # (a) N2 — WHEN THE CALLER HOLDS the openings, with the two clocks. `avute` is filled at the moment
    # signal()/patrol() returns: (wall clock, monotonic clock, receipts).
    def tieni(avute, o, m, cosa):
        for ap in ([cosa] if cosa is not None and not isinstance(cosa, list) else (cosa or [])):
            avute.append((o.t, m.t if m else None, nomi(ap.buste)))

    def salto_indietro(con_monotono):
        """R1 opens at 1000. The wall clock is read at 600 (a signal), then comes back: 1001, 1100, 1299,
        1300, 1301. The monotonic clock moves by what really passed: half a second, then with the wall."""
        o, m = Orologio(1000), (Orologio(50) if con_monotono else None)
        g, _ = nuovo(o, m)
        avute = []
        tieni(avute, o, m, busta(g, "R1.json"))
        o.t = 600.0
        if m:
            m.avanza(0.5)
        tieni(avute, o, m, busta(g, "R2.json"))
        for t in (1001.0, 1100.0, 1299.0, 1300.0, 1301.0):
            o.t = t
            if m:
                m.t = 50.0 + (t - 1000.0)
            tieni(avute, o, m, g.patrol())
        return avute, g

    avute, g = salto_indietro(True)
    check([a[2] for a in avute] == [["R1.json"], ["R2.json"]] and avute[1][1] - avute[0][1] == 300.0
          and avute[1][0] == 1300.0,
          "the wall clock read at 600 and then at 1001 again: with the clock that does not jump the second "
          f"opening is given 300 s after the first, not one second after — {avute}")
    senza, _ = salto_indietro(False)
    check([a[0] for a in senza] == [1000.0, 1001.0],
          "   ... counter-proof, and a DECLARED limit: with an injected wall clock and no monotonic one there is "
          f"no such count, and the second opening comes out at 1001 (wall time alone cannot tell) — {senza}")

    # (b) the save of the FIRST opening stalls 301 s in the folder's fsync: decided at 1000, given at 1301
    def stallo(con_monotono):
        o, m = Orologio(1000), (Orologio(50) if con_monotono else None)
        resta = [1]
        real_fsync = os.fsync

        def fsync(fd):
            r = real_fsync(fd)
            if _stat.S_ISDIR(os.fstat(fd).st_mode) and resta[0]:
                resta[0] -= 1
                o.avanza(301)
                if m:
                    m.avanza(301)
            return r
        G.os.fsync = fsync
        try:
            g, _ = nuovo(o, m)
            avute = []
            tieni(avute, o, m, busta(g, "R1.json"))        # the clocks say 1301 when it comes back
            o.avanza(1)
            if m:
                m.avanza(1)
            tieni(avute, o, m, busta(g, "R2.json"))        # 1302
            for passo in (298, 1, 1):                      # 1600, 1601, 1602
                o.avanza(passo)
                if m:
                    m.avanza(passo)
                tieni(avute, o, m, g.patrol())
            return avute, g
        finally:
            G.os.fsync = real_fsync

    avute, g = stallo(True)
    check([a[2] for a in avute] == [["R1.json"], ["R2.json"]] and avute[0][0] == 1301.0 and avute[1][0] == 1601.0
          and avute[1][1] - avute[0][1] == 300.0,
          "the save of the first opening stalls 301 s in the fsync of the folder (decided at 1000, GIVEN at "
          f"1301): the second is given at 1601, 300 s after the first was handed over — not at 1302 — {avute}")
    senza, _ = stallo(False)
    check([a[0] for a in senza] == [1301.0, 1302.0],
          f"   ... counter-proof: with no monotonic clock the second comes out at 1302, one second after — {senza}")

    # (c) the wall clock jumps AHEAD: it alone would open; the two together do not
    o, m = Orologio(1000), Orologio(50)
    g, d = nuovo(o, m)
    busta(g, "R1.json")
    o.avanza(10_000)
    m.avanza(1)
    in_avanti = busta(g, "R2.json")
    riga = g.report()[0]
    check(in_avanti is None and riga["cooldown_residuo"] == 299.0 and riga["pronto"] is False
          and riga["motivo"] == "batch",
          "the wall clock jumps AHEAD ten thousand seconds and one has really passed: no opening (the cooldown "
          "is over when BOTH clocks say so), and report() says the same 299 s and «not ready»")
    m.avanza(299)
    check([nomi(a.buste) for a in g.patrol()] == [["R2.json"]] and g.report()[0]["cooldown_residuo"] == 300.0,
          "   ... and 300 true seconds after the opening was given, it opens")

    # (d) a RESTART has no opening of its own on the monotonic clock: the wall clock decides alone, as before
    o.avanza(10)
    g2, _ = nuovo(o, Orologio(7), d)
    tenuta = busta(g2, "R3.json")
    o.avanza(290)
    check(tenuta is None and g2._since_given("o") is None and [nomi(a.buste) for a in g2.patrol()] == [["R3.json"]],
          "after a restart the process has given no opening: the saved cooldown holds (wall clock), 300 s from the "
          "last opening written in the file — not zero, and no extra wait")

    # (e) T4 with the two clocks: the wall clock goes back AND STAYS back; 300 s really pass
    o, m = Orologio(1000), Orologio(50)
    g, _ = nuovo(o, m)
    busta(g, "R1.json")
    o.t = 400.0
    m.avanza(1)
    prima = busta(g, "R2.json")
    o.avanza(298)
    m.avanza(298)
    presto = g.patrol()
    o.avanza(2)
    m.avanza(2)
    check(prima is None and presto == [] and [nomi(a.buste) for a in g.patrol()] == [["R2.json"]],
          "the wall clock goes back and STAYS back: the cooldown does not last for ever and is not zero — it "
          "starts again from when that is seen (T4), and the two clocks together open 300 s later")

    # (f) an opening that is NOT given (its save failed) starts no cooldown on the monotonic clock
    o, m = Orologio(1000), Orologio(50)
    g, _ = nuovo(o, m)
    real_replace = os.replace
    G.os.replace = lambda *a, **k: (_ for _ in ()).throw(OSError(28, "No space left on device"))
    try:
        fallita = busta(g, "R1.json")
    finally:
        G.os.replace = real_replace
    o.avanza(1)
    m.avanza(1)
    check(fallita is None and g._since_given("o") is None and [nomi(a.buste) for a in g.patrol()] == [["R1.json"]]
          and g._since_given("o") == 0.0,
          "an opening that was NOT given (its save failed) starts no cooldown: when the disk comes back the "
          "patrol opens at once, and the count starts there")

    # (j) THE INVARIANT, on 150 random sequences (fixed seed), written to break (a)-(f): whatever the wall
    # clock does (it jumps back, it jumps ahead), with saves that stall and saves that fail, two openings GIVEN
    # by one process are never less than the cooldown apart on the clock that does not jump — and nothing
    # waits for ever. The instants are read when signal()/patrol() returns.
    import random

    def a_caso(con_monotono, seme=20261221, giri=150):
        rnd = random.Random(seme)
        minimo, in_attesa, aperture = None, 0, 0
        real_fsync, real_replace = os.fsync, os.replace
        for _ in range(giri):
            o, m = Orologio(1000 + rnd.randrange(1000)), Orologio(rnd.randrange(100))
            guasto = {"stallo": 0.0, "pieno": False}

            def fsync(fd):
                r = real_fsync(fd)
                if guasto["stallo"] and _stat.S_ISDIR(os.fstat(fd).st_mode):
                    o.avanza(guasto["stallo"])
                    m.avanza(guasto["stallo"])
                    guasto["stallo"] = 0.0
                return r

            def replace(*a, **k):
                if guasto["pieno"]:
                    raise OSError(28, "No space left on device")
                return real_replace(*a, **k)
            G.os.fsync, G.os.replace = fsync, replace
            try:
                g, _ = nuovo(o, m if con_monotono else None)
                date = []
                for n in range(30):
                    passo = rnd.choice((0.5, 1, 30, 150, 299, 300, 301))
                    m.avanza(passo)
                    o.avanza(passo)
                    salto = rnd.random()
                    if salto < 0.2:
                        o.t -= rnd.choice((1, 400, 5000))
                    elif salto < 0.4:
                        o.t += rnd.choice((1, 400, 5000))
                    guasto["stallo"] = rnd.choice((0.0, 0.0, 0.0, 301.0))
                    guasto["pieno"] = rnd.random() < 0.1
                    cosa = busta(g, f"R{n}.json") if rnd.random() < 0.6 else g.patrol()
                    date += [m.t] * len([cosa] if cosa is not None and not isinstance(cosa, list) else (cosa or []))
                guasto.update(stallo=0.0, pieno=False)
                for _ in range(3):                           # the faults are over, and time passes
                    o.avanza(301)
                    m.avanza(301)
                    date += [m.t] * len(g.patrol())
            finally:
                G.os.fsync, G.os.replace = real_fsync, real_replace
            in_attesa += len(g.queued()["o"])
            aperture += len(date)
            for prima, dopo in zip(date, date[1:]):
                minimo = dopo - prima if minimo is None else min(minimo, dopo - prima)
        return minimo, in_attesa, aperture

    minimo, in_attesa, aperture = a_caso(True)
    check(aperture > 300 and minimo is not None and minimo >= 300.0,
          f"150 random sequences of jumps, stalls and failed saves ({aperture} openings given): the shortest "
          f"distance between two openings given by the same process is {minimo:g} s, never under 300")
    check(in_attesa == 0, f"   ... and nothing waits for ever: with the faults over, three patrols empty the queues "
          f"(envelopes left: {in_attesa})")
    senza = a_caso(False)
    check(senza[0] is not None and senza[0] < 300.0,
          f"   ... counter-proof: the same sequences with no monotonic clock give two openings {senza[0]:g} s apart "
          f"(the sequences bite)")

    # (g) which clock a Garrison counts on — by hand: (how it is built, the monotonic clock it has)
    m = Orologio(1)
    for come, kw, atteso in (("no clock (production)", {}, _time.monotonic),
                             ("the wall clock only (a bench)", {"orologio": Orologio(5)}, None),
                             ("both clocks", {"orologio": Orologio(5), "monotono": m}, m),
                             ("the monotonic clock only", {"monotono": m}, m)):
        g = G.Garrison(catalogo={"o": voce()}, state_dir=None, **kw)
        check(g._mono is atteso, f"built with {come}: the cooldown is counted also on "
              f"{'time.monotonic' if atteso is _time.monotonic else 'the one given' if atteso else 'NOTHING else'}")
    g = G.Garrison(catalogo={"o": voce()}, state_dir=None)
    check(busta(g, "R1.json") is not None and busta(g, "R2.json") is None and 0 <= g._since_given("o") < 5
          and 295 < g.report()[0]["cooldown_residuo"] <= 300,
          "   ... and with the REAL clocks: the first opens, the second waits, the count started when it was given")

    # (h) queued() and orphans() say «a copy»: whoever writes in what they return changes nothing here.
    # The two together, by hand: (the reader, what is written in its answer).
    d = tempfile.mkdtemp(prefix="garrison_rev2_", dir=_TMP)
    o = Orologio(1000)
    g = G.Garrison(catalogo={"o": voce(), "vecchio": voce()}, state_dir=d, orologio=o)
    busta(g, "R1.json")
    busta(g, "R2.json")
    busta(g, "V1.json", "vecchio")
    o.avanza(1)
    busta(g, "V2.json", "vecchio")
    g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)      # `vecchio` is an orphan now
    letta = g.queued()
    letta["o"][0]["payload"]["receipt"] = "CHANGED.json"
    letta["vecchio"][0]["payload"]["receipt"] = "CHANGED.json"
    orfani = g.orphans()
    orfani["vecchio"]["queue"][0]["payload"]["receipt"] = "CHANGED.json"
    orfani["vecchio"]["queue"].clear()
    check(nomi(g.queued()["o"]) == ["R2.json"] and nomi(g._queues["o"]) == ["R2.json"],
          "queued(): writing in an envelope of a watch it returned does not touch the queue (it was the SAME object)")
    check(nomi(g.queued()["vecchio"]) == ["V2.json"] and nomi(g._orphans["vecchio"]["queue"]) == ["V2.json"],
          "queued() and orphans(): the same for the queue of an orphan, the envelope and the list")

    # (k) the twin of D2 on the ORPHANS (round 3): ONE key in TWO files that no watch owns. By hand:
    # (the files: name -> the key inside and the receipt it names; the orphans read; loaded_whole; files read)
    def orfano(chiave, ricevuta):
        return {"version": 1, "spec_key": chiave, "source": "pyramid", "ts": 1.0, "last_opened": None,
                "first_ts": 1.0, "discarded": 0,
                "queue": [{"ts": 1.0, "source": "pyramid", "mittente": "outpost", "payload": {"receipt": ricevuta}}]}

    for file, letti, intero, quanti in (
            ({"vecchio.json": ("vecchio", "r1")}, {"vecchio": ["r1"]}, True, 1),
            ({"vecchio.json": ("vecchio", "r1"), "vecchio_copia.json": ("vecchio", "r0")}, {}, False, 0),
            ({"a.json": ("vecchio", "r1"), "b.json": ("vecchio", "r0"), "c.json": ("vecchio", "r2")}, {}, False, 0),
            ({"vecchio.json": ("vecchio", "r1"), "vecchio_copia.json": ("vecchio", "r0"), "altro.json": ("altro", "r9")},
             {"altro": ["r9"]}, False, 1),
            ({"x.json": ("", "r1"), "y.json": ("", "r0")}, {"x.json": ["r1"], "y.json": ["r0"]}, True, 2)):
        d = tempfile.mkdtemp(prefix="garrison_rev3_", dir=_TMP)
        grezzi = {}
        for nome, (chiave, ricevuta) in file.items():
            grezzi[nome] = json.dumps(orfano(chiave, ricevuta)).encode()
            with open(os.path.join(d, nome), "wb") as f:
                f.write(grezzi[nome])
        g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000))
        in_coda = {k: nomi(v) for k, v in g.queued().items() if v}
        doppi = sorted(n for n, (c, _) in file.items() if c == "vecchio") if not intero else []
        check(in_coda == letti and sorted(g.orphans()) == sorted(letti) and g.loaded_whole is intero
              and g.loaded_files == quanti and sorted(p.split(":")[0] for p in g.load_problems) == doppi
              and all(open(os.path.join(d, n), "rb").read() == grezzi[n] for n in file),
              f"orphan files {sorted((n, c) for n, (c, _) in file.items())}: read {letti}, loaded_whole {intero}, "
              f"{quanti} read whole — one key in two files: neither is read, each is named in load_problems, none "
              f"is removed (the last by name won, and the start released what the other named)")

    # (l) forget() removes the FILE THE ORPHAN WAS READ FROM (found by the Lab's review of today's code).
    # By hand: (the files: name -> key and receipt; the orphan to forget; envelopes it returns; files left;
    # orphans at the next start)
    for file, dimentica, quante, restano, dopo in (
            ({"a.json": ("b", "r1"), "b.json": ("c", "r2")}, "b", 1, ["b.json"], ["c"]),
            ({"a.json": ("b", "r1"), "b.json": ("c", "r2")}, "c", 1, ["a.json"], ["b"]),
            ({"b.json": ("b", "r1")}, "b", 1, [], []),
            ({"x.json": ("", "r1"), "c.json": ("c", "r2")}, "x.json", 1, ["c.json"], ["c"]),
            ({"v.json": ("v", "r1"), "v_copia.json": ("v", "r0")}, "v", 0, ["v.json", "v_copia.json"], []),
            ({"b.json": ("b", "r1")}, "mai_esistito", 0, ["b.json"], ["b"])):
        d = tempfile.mkdtemp(prefix="garrison_rev4_", dir=_TMP)
        for nome, (chiave, ricevuta) in file.items():
            with open(os.path.join(d, nome), "wb") as f:
                f.write(json.dumps(orfano(chiave, ricevuta)).encode())
        g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000))
        tolte = g.forget(dimentica)
        rimasti = sorted(os.listdir(d))
        g2 = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000))
        check(tolte == quante and rimasti == restano and sorted(g2.orphans()) == dopo
              and dimentica not in g.orphans(),
              f"forget({dimentica!r}) with orphan files {sorted((n, c) for n, (c, _) in file.items())}: {quante} "
              f"envelope(s) thrown away, files left {restano}, orphans at the next start {dopo} — the file removed "
              f"is the one the orphan was read from, never the one named after its key (got {tolte}, {rimasti}, "
              f"{sorted(g2.orphans())})")

    # (m) a `spec_key` that is not a text, in a file no watch owns, next to a true orphan (found by the Lab's
    # review): the Garrison must START. By hand: (the key written; does the file count as read?)
    for chiave, letto in ((5, False), (1.5, False), (True, False), ({"a": 1}, False), (["v"], False),
                          ("strano", True), ("", True), (None, True), (0, False), (False, False)):
        d = tempfile.mkdtemp(prefix="garrison_rev4_", dir=_TMP)
        grezzi = {"vecchio.json": json.dumps(orfano("vecchio", "r1")).encode(),
                  "strano.json": json.dumps(orfano(chiave, "r2")).encode()}
        for nome, dati in grezzi.items():
            with open(os.path.join(d, nome), "wb") as f:
                f.write(dati)
        try:
            g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000))
            partito = sorted(g.watches()) == ["o"] and busta(g, "R1.json") is not None
            orfani = sorted(g.orphans())
            visto = (g.loaded_whole, g.loaded_files, [p.split(":")[0] for p in g.load_problems])
        except Exception as e:
            partito, orfani, visto = False, [], f"{type(e).__name__}: {e}"
        atteso = (True, 2, []) if letto else (False, 1, ["strano.json"])
        attesi = sorted(["vecchio", chiave or "strano.json"]) if letto else ["vecchio"]
        check(partito and orfani == attesi and visto == atteso
              and all(open(os.path.join(d, n), "rb").read() == grezzi[n] for n in grezzi),
              f"a state file with spec_key {chiave!r} next to a true orphan: the Garrison STARTS and its watch works; "
              f"the file is {'an orphan like the others' if letto else 'not read, named in load_problems, not removed'}"
              f" (a key that is not a text made the constructor raise, and K2 went on with no Garrison) — {visto}")

    # (o) T4 is WRITTEN DOWN (found by the Lab's review): the last opening brought back to now goes on disk
    # at that very patrol, so a restart does not start the cooldown again
    d = tempfile.mkdtemp(prefix="garrison_rev4_", dir=_TMP)
    with open(os.path.join(d, "o.json"), "w") as f:
        json.dump({"version": 1, "spec_key": "o", "source": "pyramid", "ts": 1000.0, "last_opened": 51000.0,
                   "first_ts": 1000.0, "discarded": 0,
                   "queue": [{"ts": 1000.0, "source": "pyramid", "mittente": "outpost",
                              "payload": {"receipt": "R1.json"}}]}, f)
    o = Orologio(1000)
    g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)
    prima_ronda = g.patrol()
    sul_disco = json.load(open(os.path.join(d, "o.json")))["last_opened"]
    check(prima_ronda == [] and sul_disco == 1000.0,
          "the clock went back (the file says «opened at 51000», it is 1000): the patrol that sees it writes the "
          f"corrected time down, without opening — on disk now {sul_disco}")
    aperture = []
    for passo in range(1, 6):                                # a restart every 200 s, cooldown 300
        o.t = 1000.0 + 200 * passo
        g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=o)
        aperture += [(o.t, nomi(a.buste)) for a in g.patrol()]
    check(aperture == [(1400.0, ["R1.json"])],
          "   ... and with a restart every 200 s (closer than the cooldown of 300) the envelope opens ONCE, at the "
          f"first patrol past the cooldown — it never opened: every restart started the cooldown again — {aperture}")

    # (p) a time of a trigger that is not FINITE is refused where the watch is built — and in the catalogue,
    # its twin (found by the Lab's review: a NaN cooldown was no cooldown). By hand: (who, field, value, refused?)
    import dataclasses
    nan, inf = float("nan"), float("inf")
    try:
        import circle_pro
    except Exception as e:
        circle_pro = None
        salta(f"circle_pro non importabile qui ({type(e).__name__}): le righe CircleSpec di [21] (p) non girano")
    for chi, campo, valore, rifiutato in (
            ("Watch", "cooldown", nan, True), ("Watch", "cooldown", inf, True), ("Watch", "cooldown", -inf, True),
            ("Watch", "max_wait", nan, True), ("Watch", "max_wait", inf, True),
            ("Watch", "cooldown", 300.0, False), ("Watch", "cooldown", 0, False), ("Watch", "max_wait", 60.0, False),
            ("CircleSpec", "trigger_cooldown", nan, True), ("CircleSpec", "trigger_cooldown", inf, True),
            ("CircleSpec", "trigger_max_wait", nan, True), ("CircleSpec", "trigger_cooldown", 300.0, False)):
        if chi == "CircleSpec" and circle_pro is None:
            continue
        try:
            if chi == "Watch":
                G.Watch(**dict(dict(spec_key="k", source="pyramid", batch=2, cooldown=300.0, max_wait=0.0, box=""),
                               **{campo: valore}))
            else:
                dataclasses.replace(circle_pro.spec("outpost_report"), **{campo: valore})
            esito = "accepted"
        except ValueError as e:
            esito = "refused" if "finite" in str(e) or valore == -inf else f"refused for another reason: {e}"
        check(esito == ("refused" if rifiutato else "accepted"),
              f"{chi}: {campo}={valore!r} is {'refused' if rifiutato else 'accepted'} at construction — {esito}")
    try:
        G.Garrison(catalogo={"o": Voce(box="outpost", trigger_source="pyramid", trigger_batch=1,
                                       trigger_cooldown=nan)}, state_dir=None, orologio=Orologio(1000))
        nato = "built"
    except ValueError:
        nato = "refused"
    check(nato == "refused", "   ... and a Garrison whose catalogue holds a NaN cooldown is not built: two envelopes one "
          f"second apart opened two circles, with no warning — {nato}")

    # (q) an ORPHAN is read whole by the same rule as a watch's file (found by the Lab's review). By hand:
    # (the queue written in the orphan's file; loaded_whole; files read whole; envelopes queued() shows)
    busta_v = {"ts": 1.0, "source": "pyramid", "mittente": "outpost", "payload": {"receipt": "r1"}}
    for coda_scritta, intero, quanti, viste in (([busta_v], True, 1, 1), ([], True, 1, 0), ([busta_v, "b.json"], False, 0, 1),
                                                ({"0": busta_v}, False, 0, 0), ("r1", False, 0, 0), ([5], False, 0, 0)):
        d = tempfile.mkdtemp(prefix="garrison_rev4_", dir=_TMP)
        doc = orfano("vecchio", "r1")
        doc["queue"] = coda_scritta
        with open(os.path.join(d, "vecchio.json"), "w") as f:
            json.dump(doc, f)
        g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000))
        check(g.loaded_whole is intero and g.loaded_files == quanti and len(g.queued().get("vecchio", ())) == viste
              and (intero or "vecchio.json" in " ".join(g.load_problems)) and sorted(g.orphans()) == ["vecchio"],
              f"an orphan whose queue is {json.dumps(coda_scritta)[:60]}: loaded_whole {intero}, {quanti} file read "
              f"whole, queued() shows {viste} — a queue that holds what is not an envelope is not «read whole» "
              f"(it was, and the start released on it)")

    # (r) forget() that cannot remove the file says so and forgets NOTHING (found by the Lab's review)
    d = tempfile.mkdtemp(prefix="garrison_rev4_", dir=_TMP)
    with open(os.path.join(d, "vecchio.json"), "w") as f:
        json.dump(orfano("vecchio", "r1"), f)
    g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000))
    os.chmod(d, 0o500)
    try:
        with cattura() as log:
            negato = g.forget("vecchio")
        ancora = sorted(g.orphans())
    finally:
        os.chmod(d, 0o700)
    check(os.geteuid() != 0, "premise of (r): this bench is not root (a folder of mode 500 would stop nobody)")
    check(negato == 0 and ancora == ["vecchio"] and log.dice("NOT thrown away", "vecchio.json")
          and os.path.exists(os.path.join(d, "vecchio.json")),
          f"forget() on an orphan whose file cannot be removed: it returns 0, says so, and the orphan is still "
          f"there (it answered «1 thrown away», and the next start had it back) — {negato}, {ancora}")
    check(g.forget("vecchio") == 1 and g.orphans() == {} and not os.path.exists(os.path.join(d, "vecchio.json")),
          "   ... and when the file can be removed the same call forgets it")

    # (i) a watch that is still is not «ready», even with a full batch in memory (a direct signal: the
    # Prince asks room() first and never sends one). By hand: (the watch, in_coda, motivo, pronto).
    d = tempfile.mkdtemp(prefix="garrison_rev2_", dir=_TMP)
    with open(os.path.join(d, "fermo.json"), "w") as f:
        f.write("{not json")
    g = G.Garrison(catalogo={"fermo": voce(), "vivo": voce(batch=1, cooldown=0), "vuoto": voce()},
                   state_dir=d, orologio=Orologio(1000))
    data = busta(g, "R1.json", "fermo")
    g._queues.setdefault("vivo", []).append({"ts": 1000.0, "source": "pyramid", "mittente": "outpost",
                                             "payload": {"receipt": "R2.json"}})
    righe = {r["spec_key"]: (r["in_coda"], r["motivo"], r["pronto"]) for r in g.report()}
    check(data is None and righe == {"fermo": (1, "batch", False), "vivo": (1, "batch", True),
                                     "vuoto": (0, None, False)},
          f"report(): a watch that is STILL with a full batch is not «ready»; a live one is; an empty one is not "
          f"— {righe}")


# ── [22] the Lab's last two runs on the 3c code (21/12, dafare 273, round 4) ─────────────────────────
def t_terza_revisione():
    print("\n[22] the third review of the 3c code: the other source's `first_ts`, the cut at the ceiling, "
          "an orphan whose queue is not a list")

    def voce(cooldown=300, batch=1):
        return Voce(box="outpost", trigger_source="pyramid", trigger_batch=batch, trigger_cooldown=cooldown)

    def stato(**campi):
        doc = {"version": G.STATE_VERSION, "spec_key": "o", "source": "pyramid", "ts": 1.0, "last_opened": 5.0,
               "first_ts": 1.0, "discarded": 0, "queue": []}
        doc.update(campi)
        return doc

    def nasce(doc, nome="o.json", **kw):
        d = tempfile.mkdtemp(prefix="garrison_rev5_", dir=_TMP)
        with open(os.path.join(d, nome), "w") as f:
            json.dump(doc, f)
        with cattura() as log:
            g = G.Garrison(catalogo={"o": voce()}, state_dir=d, orologio=Orologio(1000), **kw)
        return g, log, d

    # (s) L12 — a `first_ts` that is there and is not a finite number stops the watch IN BOTH BRANCHES.
    # BY HAND, the two branches side by side: (source in the file, first_ts) -> is the watch still.
    for sorgente, primo, fermo in (("outpost", "garbage", True), ("outpost", float("nan"), True),
                                   ("outpost", None, False), ("outpost", 7.0, False),
                                   ("pyramid", "garbage", True), ("pyramid", float("nan"), True),
                                   ("pyramid", None, False), ("pyramid", 7.0, False)):
        g, log, d = nasce(stato(source=sorgente, first_ts=primo))
        check(bool(g.not_loaded("o")) is fermo and (g.room("o") == 0) is fermo,
              f"a state of source {sorgente!r} (the watch listens to 'pyramid') with first_ts={primo!r}: the watch "
              f"{'stays STILL' if fermo else 'loads'} — not_loaded {g.not_loaded('o')!r}, room {g.room('o')} "
              f"(in the other source's branch only last_opened was checked)")

    # (t) L14 — what the ceiling cuts at load is COUNTED and SAID. BY HAND:
    # (envelopes saved, discarded in the file, ceiling) -> (in the queue, discarded after, a line in the log).
    def buste(n):
        return [{"ts": float(i), "source": "pyramid", "mittente": "outpost", "payload": {"receipt": f"r{i}"}}
                for i in range(n)]

    for salvate, gia, tetto, in_coda, scartate, detto in ((5, 0, 2, 2, 3, True), (5, 4, 2, 2, 7, True),
                                                          (2, 4, 2, 2, 4, False), (1, 0, 2, 1, 0, False)):
        g, log, d = nasce(stato(queue=buste(salvate), discarded=gia), tetto_buste=tetto)
        riga = g.report()[0]
        nomi = [b["payload"]["receipt"] for b in g.queued().get("o", ())]
        check(riga["in_coda"] == in_coda and riga["scartate"] == scartate
              and log.dice("dropped at load") is detto and nomi == [f"r{i}" for i in range(salvate - in_coda, salvate)],
              f"{salvate} envelopes saved, {gia} already dropped, ceiling {tetto}: {in_coda} in the queue (the "
              f"newest), {scartate} dropped in all, {'a line' if detto else 'no line'} in the log — "
              f"{riga['in_coda']}, {riga['scartate']}, {nomi} (the cut was silent and not counted)")
    g, log, d = nasce(stato(queue=buste(5), last_opened=900.0), tetto_buste=2)    # inside the cooldown: nothing opens
    g.signal("pyramid", "o", {"receipt": "nuova"}, mittente="outpost")
    sul_disco = json.load(open(os.path.join(d, "o.json")))
    check(sul_disco["discarded"] == 4 and [b["payload"]["receipt"] for b in sul_disco["queue"]] == ["r4", "nuova"],
          f"   ... and after the next envelope the file says 4 dropped (3 at load, 1 by the signal): it said 1 — "
          f"{sul_disco['discarded']}, {[b['payload']['receipt'] for b in sul_disco['queue']]}")

    # (u) L15 — forget() on an orphan whose queue is not a list. BY HAND: (the queue in the file) -> how many.
    for coda, quante in ((5, 0), ("r1", 0), ({"0": 1}, 0), (None, 0), ([], 0), (buste(2), 2)):
        doc = stato(spec_key="vecchio", queue=coda)
        g, log, d = nasce(doc, nome="vecchio.json")
        try:
            buttate = g.forget("vecchio")
        except Exception as e:
            buttate = f"RAISED {type(e).__name__}"
        check(buttate == quante and g.orphans() == {} and not os.path.exists(os.path.join(d, "vecchio.json")),
              f"forget() on an orphan whose queue is {json.dumps(coda)[:40]}: {quante} thrown away, the orphan and "
              f"its file are gone — {buttate} (a queue that is not a list raised, and the file stayed)")


# ── [23] round 5 (21/12): what Freya and Valkyrie found in the cures of round 4 ───────────────────────
def t_quinta_revisione():
    print("\n[24] the fifth review (the Lab, round 6): a queue that is not a list, in the file of a WATCH and in "
          "an orphan's — the two branches side by side")

    def nasce(nome, chiave, coda):
        d = tempfile.mkdtemp(prefix="garrison_rev7_", dir=_TMP)
        doc = {"version": G.STATE_VERSION, "spec_key": chiave, "source": "pyramid", "ts": 1.0, "last_opened": 900.0,
               "first_ts": 1.0, "discarded": 0, "queue": coda}
        if coda is ASSENTE:
            del doc["queue"]
        with open(os.path.join(d, nome), "w") as f:
            json.dump(doc, f)
        voce = Voce(box="outpost", trigger_source="pyramid", trigger_batch=1, trigger_cooldown=300)
        with cattura():
            g = G.Garrison(catalogo={"o": voce}, state_dir=d, orologio=Orologio(1000))
        return g, os.path.join(d, nome)

    ASSENTE = object()
    # The cure of round 5 was written in the orphans' branch only: the same file under a watch's name still read
    # `false` as an empty queue, and the load was «whole». TWO BRANCHES, ONE RULE — listed BY HAND for both,
    # every value: (the queue written) -> the watch's file: (loaded_whole, files read whole, the watch is STILL);
    # the orphan's file: (loaded_whole, files read whole).
    TABELLA = (
        (False,    (False, 0, True),  (False, 0)),
        (0,        (False, 0, True),  (False, 0)),
        ("",       (False, 0, True),  (False, 0)),
        ("abc",    (False, 0, True),  (False, 0)),
        (5,        (False, 0, True),  (False, 0)),
        ({"a": 1}, (False, 0, True),  (False, 0)),
        (None,     (False, 0, True),  (False, 0)),     # round 7: `null` is not «not there» (it was whole and working)
        (ASSENTE,  (True, 1, False),  (True, 1)),
        ([],       (True, 1, False),  (True, 1)),
    )
    for coda, del_presidio, dell_orfano in TABELLA:
        come = "absent" if coda is ASSENTE else json.dumps(coda)
        g, file = nasce("o.json", "o", coda)
        prima = open(file, "rb").read()
        avuto = (g.loaded_whole, g.loaded_files, bool(g.not_loaded("o")))
        with cattura():
            g.signal("pyramid", "o", {"receipt": "nuova"}, mittente="outpost")
        check(avuto == del_presidio and (open(file, "rb").read() == prima) is del_presidio[2],
              f"a WATCH's file whose queue is {come}: (whole, files, still) = {del_presidio}, and a file that "
              f"stopped its watch is not written over by a signal — {avuto}")
        g, file = nasce("vecchio.json", "vecchio", coda)
        avuto = (g.loaded_whole, g.loaded_files)
        check(avuto == dell_orfano and sorted(g.orphans()) == ["vecchio"],
              f"   an ORPHAN's file whose queue is {come}: (whole, files) = {dell_orfano} — {avuto}")

    # A state whose envelopes come from ANOTHER source: they are dropped at load, so they are COUNTED, on top of
    # the total the file carries — and the first save keeps the number (this branch kept neither: `scartate`
    # said 0 and the file was written over with «0 dropped»). BY HAND:
    # (the queue of the other source, `discarded` in the file) -> dropped in all.
    def busta(i):
        return {"ts": float(i), "source": "box", "mittente": "", "payload": {"n": i}}

    # The LOG says the number the count adds (round 7: the log said every entry of the queue, the count the
    # envelopes alone). And the shape of the queue is read as in the other two branches: what is there and
    # is not a list stops the watch (`false` was dropped and the watch worked, a number stopped it).
    for coda, gia, tutte in (([busta(1), busta(2), busta(3)], 7, 10), ([busta(1), "x", 5], 0, 1), ([], 4, 4),
                             (ASSENTE, 4, 4), ([busta(1)], None, 1)):
        d = tempfile.mkdtemp(prefix="garrison_rev7_", dir=_TMP)
        doc = {"version": G.STATE_VERSION, "spec_key": "o", "source": "box", "ts": 1.0, "last_opened": None,
               "first_ts": 1.0, "discarded": gia, "queue": coda}
        if coda is ASSENTE:
            del doc["queue"]
        with open(os.path.join(d, "o.json"), "w") as f:
            json.dump(doc, f)
        voce = Voce(box="outpost", trigger_source="pyramid", trigger_batch=5, trigger_cooldown=300)
        with cattura() as log:
            g = G.Garrison(catalogo={"o": voce}, state_dir=d, orologio=Orologio(1000))
            contate = g.report()[0]["scartate"]
            g.signal("pyramid", "o", {"receipt": "nuova"}, mittente="outpost")          # the first save after the load
        sul_disco = json.load(open(os.path.join(d, "o.json")))
        come = "absent" if coda is ASSENTE else json.dumps(coda)[:40]
        check(contate == tutte and sul_disco["discarded"] == tutte and g.loaded_whole is False
              and [b["payload"] for b in sul_disco["queue"]] == [{"receipt": "nuova"}]
              and log.dice(f"— {tutte - (gia or 0)} busta/e scartata/e"),
              f"a state of another source, queue {come}, {gia} dropped before: {tutte} dropped in "
              f"all, in the report and in the file after the next save, and the log says the "
              f"{tutte - (gia or 0)} of this load — {contate}, {sul_disco['discarded']}")
    for coda in (None, False, 1, "abc", {"a": 1}):
        d = tempfile.mkdtemp(prefix="garrison_rev7_", dir=_TMP)
        with open(os.path.join(d, "o.json"), "w") as f:
            json.dump({"version": G.STATE_VERSION, "spec_key": "o", "source": "box", "ts": 1.0, "last_opened": None,
                       "first_ts": 1.0, "discarded": 4, "queue": coda}, f)
        prima = open(os.path.join(d, "o.json"), "rb").read()
        voce = Voce(box="outpost", trigger_source="pyramid", trigger_batch=5, trigger_cooldown=300)
        with cattura():
            g = G.Garrison(catalogo={"o": voce}, state_dir=d, orologio=Orologio(1000))
            g.signal("pyramid", "o", {"receipt": "nuova"}, mittente="outpost")
        avuto = (g.loaded_whole, bool(g.not_loaded("o")), open(os.path.join(d, "o.json"), "rb").read() == prima)
        check(avuto == (False, True, True),
              f"a state of another source whose queue is {json.dumps(coda)}: not whole, the watch STILL, the file "
              f"not written over (whole, still, file kept) — {avuto}")

    # The version is the integer the code knows: `true` and `1.0` EQUAL 1 in Python and are not it.
    # BY HAND: (the version written) -> the file is read.
    for versione, letto in ((G.STATE_VERSION, True), (True, False), (float(G.STATE_VERSION), False),
                            (str(G.STATE_VERSION), False), (G.STATE_VERSION + 1, False), (None, False)):
        d = tempfile.mkdtemp(prefix="garrison_rev7_", dir=_TMP)
        with open(os.path.join(d, "o.json"), "w") as f:
            json.dump({"version": versione, "spec_key": "o", "source": "pyramid", "ts": 1.0, "last_opened": None,
                       "first_ts": 1.0, "discarded": 0,
                       "queue": [{"ts": 1.0, "source": "pyramid", "mittente": "outpost", "payload": {"receipt": "r"}}]}, f)
        voce = Voce(box="outpost", trigger_source="pyramid", trigger_batch=1, trigger_cooldown=300)
        with cattura():
            g = G.Garrison(catalogo={"o": voce}, state_dir=d, orologio=Orologio(1000))
            aperture = g.patrol()
        avuto = (g.loaded_whole, g.loaded_files, not g.not_loaded("o"), len(aperture))
        check(avuto == ((True, 1, True, 1) if letto else (False, 0, False, 0)),
              f"a state file of version {json.dumps(versione)}: {'read, and its envelope opens' if letto else 'NOT read, the watch still, nothing opens'} "
              f"(whole, files, not still, openings) — {avuto}")

    # A state with NO `first_ts` (written before it existed): the wait is measured from the oldest envelope's
    # `ts`. A `ts` that is not a time, or is in the future, makes the wait start NOW — and that NOW IS WRITTEN,
    # or every restart starts it again (the round-5 cure wrote it only when a first arrival was already
    # there; and a NaN was a time: the wait was NaN and `max_wait` never came). BY HAND, max_wait 60 s:
    # (the ts of the oldest envelope) -> openings at 1000 s (the first look), then after restarts at 1050 and 1070.
    # (round 7: `true` and `false` are the instants 1.0 and 0.0 for float(), the year 1970: refused by name.)
    for ts, aperte in ((100.0, (1, 0, 0)), (float("nan"), (0, 0, 1)), (float("inf"), (0, 0, 1)),
                       (float("-inf"), (0, 0, 1)), ("abc", (0, 0, 1)), (10 ** 400, (0, 0, 1)), (5000.0, (0, 0, 1)),
                       (True, (0, 0, 1)), (False, (0, 0, 1)), (None, (0, 0, 1))):
        d = tempfile.mkdtemp(prefix="garrison_rev7_", dir=_TMP)
        with open(os.path.join(d, "o.json"), "w") as f:
            json.dump({"version": G.STATE_VERSION, "spec_key": "o", "source": "pyramid", "last_opened": None,
                       "queue": [{"ts": ts, "source": "pyramid", "mittente": "outpost", "payload": {"receipt": "r"}}]}, f)
        voce = Voce(box="outpost", trigger_source="pyramid", trigger_batch=3, trigger_cooldown=0.0,
                    trigger_max_wait=60.0)
        avute, scritto = [], "?"
        for adesso in (1000, 1050, 1070):                # three starts of K2
            with cattura():
                g = G.Garrison(catalogo={"o": voce}, state_dir=d, orologio=Orologio(adesso))
                avute.append(len(g.patrol()))
            if adesso == 1000:
                scritto = json.load(open(os.path.join(d, "o.json"))).get("first_ts")
        check(tuple(avute) == aperte and (scritto == 1000.0 or aperte[0] == 1),
              f"no first_ts, the oldest envelope's ts is {json.dumps(ts)[:12]}: openings at the three starts "
              f"{aperte}, and the first arrival made up at the first look is in the file — {tuple(avute)}, {scritto}")


def t_quarta_revisione():
    print("\n[23] the fourth review of the 3c code: one envelope cut, an orphan's false queue, the count that "
          "went below zero, what forget() counts, a huge ts, the clock back, «ready» and not saved, patrol(only=text)")

    def voce(cooldown=300, batch=1, **altro):
        return Voce(box="outpost", trigger_source="pyramid", trigger_batch=batch, trigger_cooldown=cooldown, **altro)

    def buste(n):
        return [{"ts": float(i), "source": "pyramid", "mittente": "outpost", "payload": {"receipt": f"r{i}"}}
                for i in range(n)]

    def stato(chiave="o", **campi):
        doc = {"version": G.STATE_VERSION, "spec_key": chiave, "source": "pyramid", "ts": 1.0, "last_opened": 900.0,
               "first_ts": 1.0, "discarded": 0, "queue": []}
        doc.update(campi)
        return doc

    def nasce(file, catalogo=None, **kw):
        d = tempfile.mkdtemp(prefix="garrison_rev6_", dir=_TMP)
        for nome, doc in file.items():
            with open(os.path.join(d, nome), "w") as f:
                json.dump(doc, f)
        with cattura() as log:
            g = G.Garrison(catalogo=catalogo or {"o": voce()}, state_dir=d, orologio=Orologio(1000), **kw)
        return g, log, d

    # (v) B1 — ONE envelope cut at load is counted and said like three (the bench of round 4 tried cuts of
    # three and of none: a cure that counted only from the second envelope on stayed green). BY HAND.
    g, log, d = nasce({"o.json": stato(queue=buste(2))}, tetto_buste=1)
    riga = g.report()[0]
    check(riga["in_coda"] == 1 and riga["scartate"] == 1 and log.dice("dropped at load", "the 1 oldest")
          and [b["payload"]["receipt"] for b in g.queued()["o"]] == ["r1"],
          f"two envelopes saved, ceiling one: the newest stays, ONE is counted as dropped and the log says it — "
          f"{riga['in_coda']}, {riga['scartate']}")
    g.signal("pyramid", "o", {"receipt": "nuova"}, mittente="outpost")          # inside the cooldown: nothing opens
    sul_disco = json.load(open(os.path.join(d, "o.json")))
    check(sul_disco["discarded"] == 2 and [b["payload"]["receipt"] for b in sul_disco["queue"]] == ["nuova"],
          f"   ... and the file then says 2 dropped (1 at load, 1 by the signal) — {sul_disco['discarded']}")

    # (w) an orphan's queue that is `false`, `0` or "" is not an empty queue. BY HAND:
    # (the queue written) -> (loaded_whole, files read whole).
    # (Round 7: `null` moved from the second group to the first. The queue that is NOT THERE is in [24].)
    for coda, intero, quanti in ((False, False, 0), (0, False, 0), ("", False, 0), (None, False, 0), ([], True, 1)):
        g, log, d = nasce({"vecchio.json": stato("vecchio", queue=coda)})
        check(g.loaded_whole is intero and g.loaded_files == quanti and sorted(g.orphans()) == ["vecchio"],
              f"an orphan whose queue is {json.dumps(coda)}: loaded_whole {intero}, {quanti} file read whole — "
              f"{g.loaded_whole}, {g.loaded_files} (`false` was read as an empty queue, and the start released on it)")

    # (x) loaded_files is a count: never below zero. Two files with the same orphan key, neither read whole.
    g, log, d = nasce({"a.json": stato("vecchio", queue=[5]), "b.json": stato("vecchio", queue=[5])})
    check(g.loaded_files == 0 and g.loaded_whole is False,
          f"two files with one orphan key, neither read whole: 0 files read whole, not -1 — {g.loaded_files}")
    g, log, d = nasce({"a.json": stato("vecchio", queue=buste(1)), "b.json": stato("vecchio", queue=buste(1))})
    check(g.loaded_files == 0 and g.loaded_whole is False,
          f"   ... and with both read whole before the second was seen: still 0 — {g.loaded_files}")

    # (y) forget() counts ENVELOPES, as queued() does. BY HAND: (the queue) -> how many thrown away.
    for coda, quante in ((buste(2) + ["x", 5], 2), (["x"], 0), (buste(3), 3)):
        g, log, d = nasce({"vecchio.json": stato("vecchio", queue=coda)})
        viste = len(g.queued().get("vecchio", ()))
        buttate = g.forget("vecchio")
        check(buttate == quante == viste, f"forget() on a queue of {len(coda)} entries, {quante} of them envelopes: "
              f"{quante} thrown away, the number queued() showed — {buttate}, {viste}")

    # (z) a `ts` too large to be a float, in a state written before `first_ts` existed: nothing raises.
    doc = stato(queue=[{"ts": 10 ** 400, "source": "pyramid", "mittente": "outpost", "payload": {"receipt": "r0"}}])
    del doc["first_ts"]
    g, log, d = nasce({"o.json": doc}, catalogo={"o": voce(batch=2, trigger_max_wait=60.0)})
    try:
        esito = (len(g.report()), isinstance(g.tabella(), str), g.patrol())
    except Exception as e:
        esito = f"RAISED {type(e).__name__}"
    check(isinstance(esito, tuple) and esito[0] == 1 and esito[1],
          f"an envelope whose ts is an integer of 401 digits: report(), tabella() and patrol() do not raise — {esito}")

    # (aa) the clock went back: the corrected FIRST ARRIVAL is written down, like the last opening.
    g, log, d = nasce({"o.json": stato(queue=buste(1), first_ts=50000.0, last_opened=None)},
                      catalogo={"o": voce(batch=2, trigger_max_wait=3600.0)})
    g.patrol()
    scritto = json.load(open(os.path.join(d, "o.json")))["first_ts"]
    check(scritto == 1000.0 and log is not None,
          f"a first arrival in the future (50000 at clock 1000) and a patrol: the file says 1000.0 — {scritto} "
          f"(it stayed 50000.0 on disk, and every restart measured max_wait from the future again)")

    # (ab) a watch whose save failed is not «ready», and the table says why.
    g, log, d = nasce({}, catalogo={"o": voce(cooldown=0, batch=1)})
    os.chmod(d, 0o500)
    try:
        data = g.signal("pyramid", "o", {"receipt": "R1.json"}, mittente="outpost")
        riga = g.report()[0]
        tabella = g.tabella()
    finally:
        os.chmod(d, 0o700)
    check(os.geteuid() != 0, "premise of (ab): this bench is not root")
    check(data is None and riga["unsaved"] is True and riga["pronto"] is False and "STATE NOT SAVED" in tabella,
          f"a full batch whose state cannot be saved: no opening, report() says unsaved and NOT ready, and the "
          f"table says «STATE NOT SAVED» — {data}, {riga['unsaved']}, {riga['pronto']}")
    riga = g.report()[0]
    g.patrol()
    check(g.report()[0]["unsaved"] is False,
          "   ... and when the folder can be written again the patrol saves, and the watch is no longer unsaved")

    # ... the two reasons a watch is not «ready» are two, and each holds alone. A watch that is STILL (its state did
    # not load) with a full batch put in memory by hand: nothing was saved or refused, so it is not `unsaved` —
    # and it is not ready all the same. (Until round 5 the bench had this only through a signal, which also
    # marks the watch unsaved: with «unsaved is not ready» added, the first reason was held by nobody.)
    d = tempfile.mkdtemp(prefix="garrison_rev6_", dir=_TMP)
    with open(os.path.join(d, "o.json"), "w") as f:
        f.write("{not json")
    g = G.Garrison(catalogo={"o": voce(cooldown=0, batch=1)}, state_dir=d, orologio=Orologio(1000))
    g._queues.setdefault("o", []).extend(buste(1))
    riga = g.report()[0]
    check(bool(riga["not_loaded"]) and riga["unsaved"] is False and riga["motivo"] == "batch" and riga["pronto"] is False,
          f"a watch that is still, with a full batch and nothing unsaved: NOT ready — not_loaded "
          f"{bool(riga['not_loaded'])}, unsaved {riga['unsaved']}, motivo {riga['motivo']!r}, pronto {riga['pronto']}")

    # (ac) patrol(only=...) given ONE key as a text looks at that watch, not at its letters.
    for only in ("o", ["o"], ("o",), {"o"}):
        g, log, d = nasce({"o.json": stato(queue=buste(1), last_opened=1.0)})
        aperte = [a.spec_key for a in g.patrol(only=only)]
        check(aperte == ["o"], f"patrol(only={only!r}) opens the ready watch `o` — {aperte}")
    g, log, d = nasce({"o.json": stato(queue=buste(1), last_opened=1.0)})
    check(g.patrol(only="altro") == [], "   ... and patrol(only='altro') opens nothing")


def _run():
    t_scollegato()
    t_accumulo()
    t_cooldown()
    t_ronda()
    t_sorgente()
    t_dalla_voce()
    t_divieti()
    t_stato()
    t_tetto()
    t_manopole()
    t_non_presidiati()
    t_orologio()
    t_scala()
    t_fame()
    t_angoli()
    t_invariante()
    t_costo_scrittura()
    t_due_validazioni()
    t_apertura_salvata()
    t_revisione_codice_3c()
    t_seconda_revisione()
    t_terza_revisione()
    t_quarta_revisione()
    t_quinta_revisione()
    print("\n" + "=" * 60)
    if SALTATI:
        print(f"{len(SALTATI)} controllo/i SALTATO/I (non verde, non rosso):")
        for s in SALTATI:
            print("  -", s)
    if FAILURES:
        print(f"{len(FAILURES)} FALLIMENTI")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("TUTTO VERDE")
    return 0


def main():
    global _TMP
    _TMP = tempfile.mkdtemp(prefix="circle_garrison_guard_run_")
    rc = None
    try:
        rc = _run()
        return rc
    finally:
        if rc == 0:
            shutil.rmtree(_TMP, ignore_errors=True)
        else:
            print(f"  (the run's files stay in {_TMP})")


if __name__ == "__main__":
    sys.exit(main())

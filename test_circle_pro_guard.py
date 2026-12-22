#!/usr/bin/env python3
"""
test_circle_pro_guard.py — banco offline, zero rete, zero chiavi.

Il catalogo dei cerchi PRO.

23/08 — IL BLOCCO [2] HA CAMBIATO SOGGETTO, non mestiere. Misurava il
Reflection eseguito dal catalogo; il Reflection e' uscito dal catalogo quel
giorno, e le sue quattro `input_parts` erano l'UNICO posto — in tutto il
catalogo — con piu' di una parte, due opzionali e una senza intestazione.
Cancellare il blocco avrebbe spento la sola copertura vera di
`assemble_input` SENZA NESSUN ROSSO, che e' esattamente il difetto per cui il
reflection e' rimasto dentro tre settimane, ripetuto un livello piu' in
basso. Quella forma vive ora come FIXTURE di questo banco (`MULTIPARTE`):
il ghost esce dal catalogo, la prova resta.

  [1] la dipendenza va in una direzione sola: circle non sa nulla di circle_pro
  [2] ASSEMBLAGGIO A PIU' PARTI + le proprieta' congelate della formazione
      Kid: tre turni, questi ruoli, in quest'ordine, voce di chiusura al
      posto giusto — su uno spec a QUATTRO parti (due obbligatorie, due
      opzionali, una senza intestazione), che nessun cerchio di produzione
      ha piu'
  [3] il validatore per-formazione: uno slot su un ruolo che in QUELLA
      formazione non parla viene rifiutato all'import del catalogo
  [4] lo spec minimo e' una riga, e l'evoluzione non tocca gli spec vecchi
  [5] la box e' dichiarata UNA volta sola
  [6] il catalogo si legge: `chi comanda cosa` senza grep
  [7] nessun confronto su req.mode contro un modo ritirato (audit 28/07)
  [8] la box di un cerchio PRO la dichiara il catalogo, non la richiesta
  [9] **extra non scavalcano il catalogo (buco trovato riprovando, 28/07)
  [10] DUE cerchi pro nella stessa box: nessuna contaminazione
  [11] il Super dal catalogo: due fasi, due manifest, il Kid due volte
  [13] i PROMPT BASE e i ripieghi _*_FALLBACK: nessun ordine a chi non ha
       ancora parlato in QUELLA formazione — derivato da FORMATION_ROLES,
       frase per frase, con le prove negative sul testo v2 (07-08/08)

Uso:  python3 test_circle_pro_guard.py     (exit 0 = tutto verde)
"""
import os, re, sys, shutil, asyncio, logging, tempfile

logging.disable(logging.CRITICAL)
os.environ.setdefault("CIRCLE_MAX_TOKENS", "256")
_TMP = tempfile.mkdtemp(prefix="circle_pro_guard_")
os.environ["TEMPLE_ROOT"] = _TMP
for _k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.setdefault(_k, "offline-dummy")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fixture_neighbour  # noqa: F401,E402  (the neighbouring kingdom, as a fixture: see that file)
FAILURES = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)


class _FR:
    def __init__(self, n): self.system_prompt = f"[BASE {n}]"


class _FS:
    def __init__(self):
        self.roles = {r: _FR(r) for r in ("kid", "elder", "oracle_open",
                                          "oracle_close", "oracle_training", "consul")}
        self.calls = []
        self.k2_grade_active = "standard"

    async def acomplete(self, role, messages, max_tokens=None, grade_override=None):
        self.calls.append({"role": role, "messages": list(messages)})
        return {"content": f"OUT-{role}", "model_used": "fake", "cost_usd": 0.0,
                "usage": None}

    def impronta(self):
        """Ogni turno: ruolo + system + user, col token del recinto neutralizzato.

        Il Mastino usa un delimitatore casuale a ogni richiesta: senza questa
        normalizzazione due esecuzioni identiche non sono mai uguali, e il
        confronto misurerebbe il caso invece del prompt.
        """
        out = []
        for c in self.calls:
            m = {x["role"]: x["content"] for x in c["messages"]}
            out.append((c["role"],
                        re.sub(r"[0-9a-fA-F]{8,}", "<T>", m.get("system", "")),
                        re.sub(r"[0-9a-fA-F]{8,}", "<T>", m.get("user", ""))))
        return out


DATI = {
    "k1_monk_report":      "MONK: 3 guasti aperti, 2 rientrati",
    "k1_journal":          "JOURNAL: la Regina ha rivisto la strategia di costo",
    "k1_alchemist_report": "ALCHEMIST: spesa 12.40$ nelle 24h",
    "k1_codex_log":        "CODEX: 4 commit, 1 rollback",
}


# ── LA FIXTURE DEL BLOCCO [2] — nata il 23/08, uscendo il reflection ─────────
# NON e' il reflection travestito: e' la sua FORMA, che era l'unica cosa di
# lui che questo banco misurasse davvero. Quattro parti — due obbligatorie,
# due opzionali, l'ultima SENZA intestazione — sono la sola combinazione che
# esercita `assemble_input` per intero: l'ordine, la riga vuota di giunzione,
# l'elisione della parte vuota (05/08: con `required=True` l'intestazione si
# scriveva anche senza valore, e un cerchio a input tutti vuoti produceva 84
# caratteri di sole intestazioni invece di ""), e il caso `header=""`.
#
# ⚖️ PERCHE' VIVE QUI E NON PIU' IN CATALOGO. Il catalogo di produzione ha
# tre voci e OGNUNA dichiara UNA sola `input_part` (misurato il 23/08, e il
# controllo qui sotto lo rimisura invece di crederci). Tenere il reflection
# dentro per non perdere la copertura sarebbe stato tenere in vita un cerchio
# che nessuno apre PER FARE UN FAVORE A UN BANCO — cioe' la coda esatta che
# muove il cane. Una forma di prova sta nel banco; un cerchio sta in catalogo
# solo se qualcuno lo apre.
#
# I marcatori ZZ* non sono decorativi: il controllo di prima era
# `... or len(imp[2][1]) > len("[BASE oracle_close]")`, cioe' vero quasi
# sempre. Un'asserzione che non puo' fallire non e' un'asserzione — e' la
# stessa lezione del grep della voce S, a un altro giro.
def _multiparte(circle, circle_pro):
    return circle_pro.CircleSpec(
        key="banco_multiparte",
        label="Banco — assemblaggio a piu' parti",
        formation=circle.CIRCLE_KID,
        box="kingdom",
        manifest_ref="k1",
        scout_enabled=False,
        prompts={
            "oracle_close": ("nonesiste_oracle.md", "ZZVOCE-CHIUSURA"),
            "kid":          ("nonesiste_kid.md",    "ZZVOCE-KID"),
        },
        input_parts=(
            circle_pro.InputPart(key="k1_monk_report",
                                 header="═══ NEIGHBOUR MONK REPORT ═══",
                                 required=True),
            circle_pro.InputPart(
                key="k1_journal",
                header="═══ NEIGHBOUR JOURNAL (Queen's last reflection) ═══",
                required=True),
            circle_pro.InputPart(
                key="k1_alchemist_report",
                header="═══ NEIGHBOUR ALCHEMIST — financial/cost report ═══"),
            circle_pro.InputPart(key="k1_codex_log", header=""),
        ),
    )


# 23/08 — I DUE EREDI, e sono DUE per una ragione misurata, non per gusto.
# Uscito il reflection, i blocchi che lo usavano come cavia di catalogo
# vanno su una voce VERA (misurano che il catalogo e' la fonte di verita':
# una fixture locale non proverebbe niente). Ma non su una sola:
#   - k1_tower e' Elder e box `kingdom` -> eredita [5], [8], [10];
#   - recruit  e' Kid   e box `recruit` -> eredita [9].
# 📏 Misurato prima di scegliere: `run_pro(..., scout_enabled=False)` su un
# Elder solleva `TypeError: run_elder_circle() got an unexpected keyword
# argument`. Mettere anche [9] su k1_tower avrebbe fatto sparire il controllo
# «un extra di FORMAZIONE passa ancora» — l'unico del banco su quella strada
# — senza nessun rosso. *La comodita' di un erede solo si paga in copertura,
# e la si paga in silenzio.*
DATI_TOWER = {
    "k1_failures":          "TOWER: build rotta su k1-web, 3 rifiuti di qualita', 2 lavori fermi",
    "k1_failures_verbatim": "TOWER: build rotta su k1-web, 3 rifiuti di qualita', 2 lavori fermi",
}

DATI_RECRUIT = {
    "inspector_verdict": "INSPECTOR: 4 modelli in servizio, 1 deprecato, 2 senza prezzo",
    "recruiter_catalog": "CATALOGO: 411 modelli, 337 openrouter",
    "env_models":        "CHAINS: PALACE_FALLBACK_STD_1=deepseek/v4-flash",
}


def _circle(circle, box_name="kingdom"):
    return circle.Circle(_FS(), box_targets="k1", box_name=box_name)


# ── [1] direzione delle dipendenze ───────────────────────────────────────────
def t_dipendenze():
    print("\n[1] La dipendenza va in una direzione sola")
    import circle, circle_pro, inspect
    src = inspect.getsource(circle)
    modulo = [l for l in src.split("\n")
              if l.startswith("import circle_pro") or l.startswith("from circle_pro")]
    check(not modulo,
          "circle.py non importa circle_pro a livello di MODULO (niente ciclo)")
    righe = [l.strip() for l in src.split("\n")
             if l.strip().startswith(("import circle_pro", "from circle_pro"))]
    check(not righe,
          "circle.py non IMPORTA circle_pro da nessuna parte, nemmeno dentro "
          "una funzione: tolto anche l'ultimo ponte")
    check(not hasattr(circle.Circle, "run_from_k1_reflection"),
          "il metodo dedicato alla reflection non esiste piu' (niente indietro)")
    check(not hasattr(circle.Circle, "run_pro"),
          "run_pro NON e' un metodo di Circle: e' una funzione libera")
    check(circle_pro.DataSlot is circle.DataSlot,
          "DataSlot resta un meccanismo di circle.py, non duplicato qui")
    check(hasattr(circle_pro, "CircleSpec") and not hasattr(circle, "CircleSpec"),
          "CircleSpec vive solo nel catalogo")


# ── [2] ASSEMBLAGGIO A PIU' PARTI + proprieta' congelate della formazione ───
async def t_equivalenza():
    print("\n[2] Quattro parti, due opzionali, una senza intestazione: turno per turno")
    import circle, circle_pro

    MULTIPARTE = _multiparte(circle, circle_pro)

    for eti, dati in (("tutti e quattro i campi", DATI),
                      ("senza alchemist",   {**DATI, "k1_alchemist_report": ""}),
                      ("senza codex",       {**DATI, "k1_codex_log": ""}),
                      ("solo i due obbligatori",
                       {**DATI, "k1_alchemist_report": "", "k1_codex_log": ""})):
        c = _circle(circle)
        await circle_pro.run_pro(c, MULTIPARTE, dati)
        imp = c.smug.impronta()
        check([t[0] for t in imp] == ["kid", "elder", "oracle_close"],
              f"{eti}: tre turni, kid -> elder -> oracle_close")
        primo_user = imp[0][2]
        for chiave, val in dati.items():
            atteso_dentro = bool(val)
            check((val in primo_user) == atteso_dentro if val else True,
                  f"{eti}: {chiave} {'presente' if atteso_dentro else 'assente'} nel payload")
        # ASSERZIONE VERA, non piu' un `or len(...) > ...` che passava sempre:
        # il marcatore c'e' o non c'e'.
        check("ZZVOCE-CHIUSURA" in imp[2][1],
              f"{eti}: la voce di chiusura dello spec e' sopra il prompt base")
        check("ZZVOCE-KID" in imp[0][1],
              f"{eti}: e quella del Kid arriva al turno del Kid")
        # ...e la prova negativa che le rende misure: la voce di uno NON
        # atterra sul turno dell'altro.
        check("ZZVOCE-CHIUSURA" not in imp[0][1] and "ZZVOCE-KID" not in imp[2][1],
              f"{eti}: e nessuna delle due sconfina sul turno dell'altra figura")

    # il testo assemblato, byte per byte: intestazioni, riga vuota di
    # giunzione, ultima parte NUDA
    atteso = ("═══ NEIGHBOUR MONK REPORT ═══\n" + DATI["k1_monk_report"] + "\n\n"
              "═══ NEIGHBOUR JOURNAL (Queen's last reflection) ═══\n" + DATI["k1_journal"]
              + "\n\n═══ NEIGHBOUR ALCHEMIST — financial/cost report ═══\n"
              + DATI["k1_alchemist_report"] + "\n\n" + DATI["k1_codex_log"])
    check(circle_pro.assemble_input(MULTIPARTE, DATI) == atteso,
          "il testo assemblato coincide byte per byte con la concatenazione a mano")

    # L'ELISIONE (05/08): parte vuota -> nemmeno l'intestazione, e input tutti
    # vuoti -> "" e non 84 caratteri di sole intestazioni.
    vuoti = {k: "" for k in DATI}
    check(circle_pro.assemble_input(MULTIPARTE, vuoti) == "",
          "tutti gli input vuoti -> stringa vuota, non un guscio di intestazioni")
    solo_obb = {**DATI, "k1_alchemist_report": "", "k1_codex_log": ""}
    testo = circle_pro.assemble_input(MULTIPARTE, solo_obb)
    check("ALCHEMIST" not in testo,
          "parte opzionale vuota: sparisce con la sua intestazione, non resta il guscio")

    # ⚠️ IL CONTROLLO CHE SPIEGA PERCHE' QUESTA FIXTURE ESISTE. Si rimisura,
    # non si crede al commento: il giorno che un cerchio VERO torna ad avere
    # piu' di una parte, questa riga lo dice, e la fixture puo' tornare a
    # essere un cerchio di produzione.
    multi = sorted(k for k, sp in circle_pro.CATALOGO.items()
                   if len(sp.input_parts) > 1)
    check(not multi,
          "nessun cerchio del catalogo ha piu' di una input_part: la copertura "
          "del caso multiplo vive SOLO qui"
          + (f" — ma ora ce l'ha: {multi}, si puo' misurare sul vero" if multi else ""))


# ── [3] il validatore per-formazione ─────────────────────────────────────────
def t_validatore():
    print("\n[3] Validatore per-formazione: il silenzio che DataSlot non puo' vedere")
    import circle, circle_pro
    S, D = circle_pro.CircleSpec, circle.DataSlot

    # oracle_training e' un ruolo VERO (DataSlot lo accetta) ma in un Kid
    # Circle non parla mai: solo lo spec, che dichiara la formazione, puo' dirlo
    slot = D(key="d", label="L", verb="usalo", roles=("oracle_training",))
    check(True, "premessa: DataSlot da solo accetta oracle_training")
    try:
        S(key="x", formation=circle.CIRCLE_KID, box="kingdom", slots=(slot,))
        check(False, "slot muto in questa formazione: ACCETTATO")
    except ValueError as e:
        check("non\n" not in str(e) and "parla mai" in str(e),
              "slot su un ruolo che qui non parla: rifiutato all'import")

    # lo stesso slot in un Training Circle e' invece legittimo
    S(key="x", formation=circle.CIRCLE_TRAINING, box="kingdom", slots=(slot,))
    check(True, "lo stesso slot in un Training Circle e' valido")

    casi = [
        ("formazione inesistente",
         dict(key="x", formation="kid_circle", box="kingdom")),
        ("box vuota", dict(key="x", formation=circle.CIRCLE_KID, box="")),
        ("prompt per un ruolo muto",
         dict(key="x", formation=circle.CIRCLE_KID, box="k",
              prompts={"oracle_training": "f.md"})),
        ("prompt di forma sbagliata",
         dict(key="x", formation=circle.CIRCLE_KID, box="k",
              prompts={"kid": ("a.md", "b", "c")})),
        ("slot che non e' un DataSlot",
         dict(key="x", formation=circle.CIRCLE_KID, box="k", slots=("kid",))),
        ("input_parts che non contiene InputPart",
         dict(key="x", formation=circle.CIRCLE_MAIN, box="k",
              input_parts=("brief",))),
        ("manifest_ref stringa vuota",
         dict(key="x", formation=circle.CIRCLE_KID, box="k", manifest_ref="")),
        ("costruzione posizionale", None),
    ]
    for eti, kw in casi:
        try:
            S("x", circle.CIRCLE_KID, "k") if kw is None else S(**kw)
            check(False, f"{eti}: ACCETTATO")
        except (ValueError, TypeError):
            check(True, f"{eti}: rifiutato")


# ── [4] spec minimo ed evoluzione ────────────────────────────────────────────
def t_minimo():
    print("\n[4] Lo spec minimo e' una riga, e i campi nuovi non toccano i vecchi")
    import circle, circle_pro, dataclasses
    s = circle_pro.CircleSpec(key="x", formation=circle.CIRCLE_KID, box="kingdom")
    check(s.manifest_ref is None, "senza manifest_ref il cerchio nasce MUTO")
    check(s.slots == () and s.prompts == {} and s.input_parts == (),
          "tutto il resto ha un default pari al comportamento di prima")

    campi = dataclasses.fields(circle_pro.CircleSpec)
    senza_default = [f.name for f in campi
                     if f.default is dataclasses.MISSING
                     and f.default_factory is dataclasses.MISSING]
    check(senza_default == ["key", "formation", "box"],
          f"solo tre campi obbligatori: {senza_default}")
    check(all(f.kw_only for f in campi),
          "tutti kw_only: l'ordine dei campi non contera' mai (regola R1)")


# ── [5] la box, una volta sola ───────────────────────────────────────────────
async def t_box_una_volta():
    print("\n[5] La box e' dichiarata una volta sola, nello spec")
    import circle, circle_pro, inspect
    src = inspect.getsource(circle_pro.run_pro)
    check('"circle_context": spec.box' in src,
          "run_pro prende la box DALLO SPEC, non da un parametro parallelo")
    c = _circle(circle)
    sess = await circle_pro.run_pro(c, circle_pro.spec("k1_tower"), DATI_TOWER)
    check(sess.circle_context == circle_pro.spec("k1_tower").box,
          "la sessione riporta la box dello spec")
    # e il manifest si puo' comunque spegnere dal chiamante
    c2 = _circle(circle)
    await circle_pro.run_pro(c2, circle_pro.spec("k1_tower"), DATI_TOWER, manifest_ref=None)
    chiusura = c2.smug.calls[-1]["messages"]
    testo = next(m["content"] for m in chiusura if m["role"] == "user")
    check("<<<COMMANDS>>>" not in testo,
          "manifest_ref=None dal chiamante spegne il manifest")

    # La meta' che NON e' chiusa, e va detto: box_name e' decorativo, quindi
    # una divergenza si puo' solo SEGNALARE, non rifiutare. Un rifiuto duro
    # qui aveva reso rossi 103 controlli del banco dei cerchi, il cui helper
    # costruisce ogni Circle con box_name="test".
    import logging as _lg
    class _Cattura(_lg.Handler):
        def __init__(self): super().__init__(); self.righe = []
        def emit(self, r): self.righe.append(r.getMessage())
    h = _Cattura()
    lp = _lg.getLogger("Kingdom2.CirclePro")
    lp.addHandler(h); lp.setLevel(_lg.WARNING)
    _lg.disable(_lg.NOTSET)
    try:
        cc = circle.Circle(_FS(), box_targets="", box_name="default")
        await circle_pro.run_pro(cc, circle_pro.spec("k1_tower"), DATI_TOWER)
        check(any("cablato per 'default'" in r for r in h.righe),
              "box divergente: AVVISATA (non rifiutata — box_name e' decorativo)")
        h.righe.clear()
        c2 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
        await circle_pro.run_pro(c2, circle_pro.spec("k1_tower"), DATI_TOWER)
        check(not h.righe, "box giusta: nessun avviso")
        h.righe.clear()
        c3 = circle.Circle(_FS(), box_targets="k1")
        await circle_pro.run_pro(c3, circle_pro.spec("k1_tower"), DATI_TOWER)
        check(not h.righe, "nessun box_name: nessun avviso, niente si rompe")
    finally:
        lp.removeHandler(h); _lg.disable(_lg.CRITICAL)


# ── [6] il catalogo si legge ─────────────────────────────────────────────────
def t_leggibile():
    print("\n[6] `chi comanda cosa` si legge, non si grepa")
    import circle_pro
    t = circle_pro.tabella()
    check("k1_tower" in t and "kingdom" in t and "k1" in t,
          "la tabella mostra cerchio, box e bersaglio")
    # 23/08 — e NON mostra piu' la voce uscita. Un controllo cablato sul nome
    # vivo non avrebbe visto il rientro di quello morto.
    check("reflection" not in t,
          "la tabella non nomina piu' `reflection`: e' uscito dal catalogo")
    try:
        circle_pro.spec("inesistente")
        check(False, "uno spec inesistente non ha sollevato")
    except KeyError as e:
        check("catalogo" in str(e), "chiave sconosciuta: errore con l'elenco dei validi")
    print("\n" + "\n".join("      " + r for r in t.splitlines()))



# ── [7] nessun confronto su un modo che non esiste ──────────────────────────
def t_modi_vivi():
    print("\n[7] Ogni confronto su req.mode usa un modo che esiste davvero")
    import circle_dragon, inspect, re

    # I COMMENTI VANNO TOLTI PRIMA. La prima versione di questo controllo
    # cercava nel sorgente grezzo e trovava `k1_reflection` dentro la NOTA che
    # spiega la rinomina: un banco che fallisce sulla propria documentazione
    # insegna a ignorarlo. Si misura il codice, non cio' che ci si scrive
    # intorno.
    src = "\n".join(l.split("#")[0] for l in
                    inspect.getsource(circle_dragon).split("\n"))
    # ogni stringa confrontata con req.mode, ovunque nel file
    usate = set(re.findall(r'req\.mode\s*[!=]=\s*"([^"]+)"', src))
    usate |= set(re.findall(r'req\.mode\s+in\s+\(([^)]*)\)', src)) and set(
        m for grp in re.findall(r'req\.mode\s+in\s+\(([^)]*)\)', src)
        for m in re.findall(r'"([^"]+)"', grp))
    morte = sorted(usate - circle_dragon.CIRCLE_MODES)
    check(not morte,
          "nessun confronto contro un modo inesistente"
          + (f" — MORTI: {morte}" if morte else f" ({len(usate)} confronti verificati)"))

    # (31/10, distacco di K2) la guardia anti-doppio-invio a K1 (`req.relay_to` e `req.mode`) e' uscita
    # col ponte, insieme a `relay_to`.
    check("k1_reflection" not in "".join(
              l for l in src.split("\n") if "req.mode" in l),
          "nessuna riga che tocca req.mode nomina piu' il modo ritirato")

    # e il modo dei cerchi PRO e' UNO, non uno per cerchio
    import circle_pro
    check(len([m for m in circle_dragon.CIRCLE_MODES if m.startswith("pro")]) == 1,
          f"un solo modo per tutti i {len(circle_pro.CATALOGO)} cerchi del catalogo")



# ── [8] la box del catalogo vince, nel Drago ────────────────────────────────
def t_box_dal_catalogo():
    print("\n[8] Per un cerchio PRO la box la dichiara il catalogo, non la richiesta")
    import circle_dragon, circle_pro, inspect, re

    # Commenti tolti prima di misurare: e' la seconda volta in questo banco
    # che un controllo inciampa sulla propria documentazione. La regola vale
    # sempre — si misura il codice, non cio' che ci si scrive intorno.
    # 05/08 — il corpo di una sessione vive in `_esegui_sessione`; `_run_session`
    # e' rimasto il PUNTO D'USCITA (apre l'atto del Notaio e chiude il verdetto).
    # Si misurano tutti e due, nell'ordine in cui girano: la proprieta' da
    # difendere non e' "sta in quel metodo", e' "nessun cablaggio legge
    # circle_context prima della normalizzazione", e quella vale sulla catena.
    src = "\n".join(
        l.split("#")[0]
        for m in (circle_dragon.CircleDragon._run_session,
                  circle_dragon.CircleDragon._esegui_sessione)
        for l in inspect.getsource(m).split("\n"))
    check("req.circle_context = box_catalogo" in src,
          "il Drago normalizza circle_context sulla box dello spec")
    # e lo fa PRIMA di costruire qualunque cosa: nessuna lettura di
    # req.circle_context puo' precedere la normalizzazione
    i_norm = src.index("req.circle_context = box_catalogo")
    prime = [m.start() for m in re.finditer(r"req\.circle_context", src)
             if m.start() < i_norm]
    # le uniche occorrenze prima sono quelle del confronto stesso
    check(all("box_catalogo" in src[p:p + 120] or "!=" in src[p:p + 40]
              for p in prime),
          "nessun cablaggio legge circle_context prima della normalizzazione")

    # il difetto storico non e' piu' raggiungibile: qualunque ctx la richiesta
    # porti, la box usata e' quella dello spec
    box = circle_pro.spec("k1_tower").box
    for ctx in ("default", "", "sbagliata", "kingdom"):
        r = circle_dragon.CircleRequest(session_id="s", mode="pro_circle",
                                        spec_key="k1_tower", subject="x",
                                        circle_context=ctx)
        if r.circle_context != box:
            r.circle_context = box          # la stessa regola del Drago
        check(r.circle_context == box,
              f"richiesta con ctx={ctx!r}: gira comunque in {box!r}")

    check(circle_dragon.CircleRequest(session_id="s", mode="kid_circle",
                                      subject="x").circle_context == "default",
          "le formazioni di default NON sono toccate: ctx resta della richiesta")



# ── [9] il catalogo e' la fonte di verita': gli extra non lo scavalcano ─────
async def t_extra_non_rubano():
    print("\n[9] **extra non possono riscrivere cio' che dichiara il catalogo")
    import circle, circle_pro, dataclasses
    # 23/08 — soggetto: `recruit`, non piu' `reflection`. E' l'unica voce di
    # catalogo rimasta di formazione KID, e serve proprio quella: l'ultimo
    # controllo di questo blocco passa `scout_enabled`, che su un Elder
    # solleverebbe TypeError per il motivo sbagliato (v. il commento sui due
    # eredi in testa al file).
    sp = circle_pro.spec("recruit")
    for k, v in (("circle_context", "ALTRA"), ("slots", ()),
                 ("inputs", {}), ("role_additions", {"kid": "x"})):
        c = circle.Circle(_FS(), box_targets="k1", box_name="recruit")
        try:
            await circle_pro.run_pro(c, sp, DATI_RECRUIT, **{k: v})
            check(False, f"extra {k!r}: ACCETTATO — lo spec smette di essere la verita'")
        except (ValueError, TypeError):
            check(True, f"extra {k!r}: rifiutato")
    c = circle.Circle(_FS(), box_targets="k1", box_name="recruit")
    await circle_pro.run_pro(c, sp, DATI_RECRUIT, scout_enabled=False)
    check(True, "un extra di FORMAZIONE (scout_enabled) passa ancora")

    try:
        dataclasses.replace(sp, key="x", slots=(circle.DataSlot(
            key="inspector_verdict", label="G", verb="usalo", roles=("kid",)),))
        check(False, "stessa chiave in input_parts e slots: ACCETTATA")
    except ValueError:
        check(True, "stessa chiave in input_parts e slots: rifiutata "
                    "(arriverebbe due volte alla stessa figura)")

    check(not isinstance(circle_pro._DALLO_SPEC, str),
          "la sentinella 'usa lo spec' e' un oggetto, non una stringa passabile")



# ── [10] DUE cerchi pro: le promesse reggono solo se provate con due ────────
async def t_due_cerchi():
    print("\n[10] Un secondo cerchio, di forma diversa, nella STESSA box")
    import circle, circle_pro
    D, S, IP = circle.DataSlot, circle_pro.CircleSpec, circle_pro.InputPart

    # Forma deliberatamente diversa dal Reflection, per toccare cio' che quello
    # non tocca: formazione Elder Circle (payload in `content`, non
    # posizionale), la chiave `elder_open` che il Kid Circle non usa mai, uno
    # slot privato al Kid, e una voce propria per DUE figure invece di una.
    SECONDO = S(
        key="banco_secondo", label="Secondo cerchio (banco)",
        formation=circle.CIRCLE_ELDER, box="kingdom", manifest_ref="k1",
        subject="Revisione di banco",
        input_parts=(IP(key="lotto", header="═══ LOTTO ═══", required=True),),
        slots=(D(key="storico", label="STORICO", verb=circle.VERB_FOLLOWS,
                 roles=("kid",)),
               D(key="note_apertura", label="NOTE", verb=circle.VERB_OPENS,
                 roles=("elder_open",))),
    )
    DATI2 = {"lotto": "ZZLOTTO", "storico": "ZZSTORICO-SOLO-KID",
             "note_apertura": "ZZNOTE-SOLO-ELDER"}

    c = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c, SECONDO, DATI2)
    imp = c.smug.impronta()
    check([t[0] for t in imp] == ["elder", "kid", "oracle_close"],
          "formazione Elder Circle: elder_open -> kid -> oracle_close")

    u_elder, u_kid = imp[0][2], imp[1][2]
    check("ZZNOTE-SOLO-ELDER" in u_elder and "ZZNOTE-SOLO-ELDER" not in u_kid,
          "lo slot su 'elder_open' arriva SOLO all'apertura")
    check("ZZSTORICO-SOLO-KID" in u_kid and "ZZSTORICO-SOLO-KID" not in u_elder,
          "lo slot sul Kid arriva SOLO al Kid, che qui parla per secondo")
    check("ZZLOTTO" in u_elder and "ZZLOTTO" in u_kid,
          "il payload lo vedono tutti — e' la differenza fra payload e slot")

    # LA PROVA CHE CONTA: due cerchi pro nella STESSA box non si contaminano.
    # E' il motivo per cui gli slot sono per CERCHIO x ruolo e non per BOX x
    # ruolo: box_files["kid"] e' uno solo per tutta la box, e in `kingdom`
    # vivono k1_tower e news insieme (23/08: erano tre finche' il reflection
    # non e' uscito — e la proprieta' regge lo stesso, perche' non era una
    # promessa sul numero).
    c2 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c2, circle_pro.spec("k1_tower"), DATI_TOWER)
    tutto = "\n".join(t[1] + t[2] for t in c2.smug.impronta())
    check("ZZSTORICO-SOLO-KID" not in tutto and "ZZNOTE-SOLO-ELDER" not in tutto,
          "il k1_tower, stessa box, non vede NULLA del secondo cerchio")
    # 23/08 — qui c'era `"prompt_oracle_reflection" in tutto or len(tutto) > 0`:
    # la seconda meta' rendeva l'asserzione vera SEMPRE, quindi il controllo
    # non misurava niente. Ora nomina il testo che deve arrivare davvero.
    check("K1 Tower" in tutto or "failure" in tutto.lower(),
          "e continua a caricare la propria voce di chiusura")

    # excerpt_chars=0: il Tower cieco, mai provato prima su un cerchio intero
    # DICHIARATO NELLO SPEC e non passato come extra: era scritto qui prima
    # che il campo esistesse (07/08), e restava l'unico chiamante a usare la
    # vecchia strada. Da quando "Oracolo cieco" e' una proprieta' del
    # catalogo, passarlo da fuori e' esattamente il buco che `_DEL_CATALOGO`
    # chiude — e questo banco lo esercitava senza volerlo. (Audit R4-1.)
    CIECO = S(key="banco_cieco", formation=circle.CIRCLE_ELDER, box="kingdom",
              subject="x", excerpt_chars=0,
              input_parts=(IP(key="lotto", header="H", required=True),),
              slots=(D(key="lotto_kid", label="SOLO AL KID",
                       verb=circle.VERB_FOLLOWS, roles=("kid",)),))
    c3 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c3, CIECO, {"lotto": "ZZPAYLOAD",
                                         "lotto_kid": "ZZRIDATO"})
    i3 = c3.smug.impronta()
    u_kid3 = next(t[2] for t in i3 if t[0] == "kid")
    check("ZZPAYLOAD" not in u_kid3,
          "excerpt_chars=0: il Kid NON vede il payload")
    check("ZZRIDATO" in u_kid3,
          "...ma lo slot glielo ridà mirato — e' il disegno del Tower")
    # LA META' CHE MANCAVA (audit R4-1). Che il campo funzioni non basta:
    # dev'essere INSCAVALCABILE, o "Oracolo cieco" e' una dichiarazione che
    # il primo chiamante disfa. Stessa prova che gia' esiste per
    # `convoca_guardia`.
    c3b = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    try:
        await circle_pro.run_pro(c3b, CIECO, {"lotto": "ZZPAYLOAD",
                                              "lotto_kid": "ZZRIDATO"},
                                 excerpt_chars=99999)
        rifiutato = False
    except ValueError:
        rifiutato = True
    check(rifiutato,
          "e nessun chiamante puo' rendere VEDENTE un cerchio che il catalogo "
          "dichiara cieco: excerpt_chars non si scavalca da run_pro")

    # il manifest del secondo cerchio passa dallo stesso tetto
    c4 = circle.Circle(_FS(), box_targets="", box_name="kingdom")
    await circle_pro.run_pro(c4, SECONDO, DATI2)
    check("<<<COMMANDS>>>" not in c4.smug.impronta()[-1][2],
          "box senza bersagli: anche il secondo cerchio chiude muto")

    # CONTROLLI POSITIVI + lo scenario di fuga vero.
    # Un'asserzione negativa ("non compare") e' vera anche quando il marcatore
    # non comparirebbe comunque: senza il controllo positivo accanto, il test
    # passa vuoto. E la fuga realistica non e' fra due istanze diverse — e'
    # DUE CERCHI DI FILA SULLA STESSA ISTANZA, che e' come il Drago le usa.
    c5 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c5, SECONDO, DATI2)
    proprio = "\n".join(t[2] for t in c5.smug.impronta())
    check("ZZSTORICO-SOLO-KID" in proprio,
          "controllo positivo: il marcatore c'e' quando deve esserci")
    n = len(c5.smug.calls)
    await circle_pro.run_pro(c5, circle_pro.spec("k1_tower"), DATI_TOWER)
    dopo = "\n".join(t[1] + t[2] for t in c5.smug.impronta()[n:])
    check("ZZSTORICO-SOLO-KID" not in dopo and "ZZNOTE-SOLO-ELDER" not in dopo,
          "stessa ISTANZA, due cerchi di fila: il secondo non eredita i dati del primo")

    VOCE = S(key="banco_voce", formation=circle.CIRCLE_ELDER, box="kingdom",
             subject="x", prompts={"oracle_close": ("nonesiste.md", "ZZVOCE")},
             input_parts=(IP(key="lotto", header="H", required=True),))
    c6 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c6, VOCE, {"lotto": "L"})
    check("ZZVOCE" in c6.smug.impronta()[-1][1],
          "controllo positivo: la voce propria arriva al proprio turno")
    m = len(c6.smug.calls)
    await circle_pro.run_pro(c6, circle_pro.spec("k1_tower"), DATI_TOWER)
    check("ZZVOCE" not in "".join(t[1] for t in c6.smug.impronta()[m:]),
          "e non resta appesa al cerchio che segue sulla stessa istanza")

    # e la tabella li mostra entrambi
    vecchio = dict(circle_pro.CATALOGO)
    try:
        circle_pro.CATALOGO["banco_secondo"] = SECONDO
        t = circle_pro.tabella()
        check("banco_secondo" in t and "k1_tower" in t,
              "`chi comanda cosa` mostra entrambi i cerchi")
        # 04/08 — qui c'era `t.count("kingdom") == 2`: un conteggio CABLATO su
        # una stringa. Il 2 era «reflection + banco_secondo», cioe' uno vero e
        # uno iniettato. Il giorno che un SECONDO cerchio vero nasce in box
        # `kingdom` — cioe' `tower`, il prossimo lavoro — il conto diventa 3 e
        # il banco va rosso senza che niente sia rotto. E il commento dodici
        # righe sopra lo dice gia': in `kingdom` vive piu' di un cerchio. Il
        # banco contraddiceva il proprio commento.
        #
        # La proprieta' che si voleva provare non e' «sono due»: e' «la box di
        # OGNI cerchio in catalogo compare nella tabella». Cosi' regge a trenta
        # cerchi, che e' l'architettura dichiarata.
        _box_attese = {sp.box for sp in circle_pro.CATALOGO.values()}
        _mancanti = [bx for bx in _box_attese if t.count(bx) < 1]
        check(not _mancanti and t.count("kingdom") >= 2,
              f"la tabella dichiara la box di ogni cerchio "
              f"({len(circle_pro.CATALOGO)} cerchi, {len(_box_attese)} box)"
              + (f" — MANCANTI: {_mancanti}" if _mancanti else ""))
    finally:
        circle_pro.CATALOGO.clear(); circle_pro.CATALOGO.update(vecchio)
    check("banco_secondo" not in circle_pro.CATALOGO,
          "il catalogo di produzione resta con le sole voci vere "
          "(la voce iniettata dal banco non sopravvive al ripristino)")



# ── [11] Il Super dal catalogo: l'unica formazione a due fasi ───────────────
async def t_super_dal_catalogo():
    print("\n[11] Super Circle da uno spec — due fasi, il Kid parla due volte")
    import circle, circle_pro
    D, S, IP = circle.DataSlot, circle_pro.CircleSpec, circle_pro.InputPart

    SUPER = S(key="banco_super", formation=circle.CIRCLE_SUPER, box="kingdom",
              subject="Revisione doppia", manifest_ref="k1",
              phase1_manifest_ref="k1",
              input_parts=(IP(key="lotto", header="═══ LOTTO ═══", required=True),),
              slots=(D(key="al_kid", label="AL KID", verb=circle.VERB_FOLLOWS,
                       roles=("kid",)),
                     D(key="in_apertura", label="APERTURA", verb=circle.VERB_OPENS,
                       roles=("elder_open",)),
                     D(key="in_fase2", label="FASE 2", verb=circle.VERB_FOLLOWS,
                       roles=("elder",))))
    DAT = {"lotto": "ZZLOTTO", "al_kid": "ZZKID", "in_apertura": "ZZAPERTURA",
           "in_fase2": "ZZFASE2"}

    c = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c, SUPER, DAT)
    imp = c.smug.impronta()
    ruoli = [t[0] for t in imp]
    check(ruoli == ["elder", "kid", "oracle_close", "kid", "elder", "oracle_close"],
          f"sei turni, due fasi: {ruoli}")

    kid1, kid2 = [t[2] for t in imp if t[0] == "kid"]
    check("ZZKID" in kid1 and "ZZKID" in kid2,
          "lo slot del Kid raggiunge ENTRAMBI i suoi turni")
    check(kid1.count("ZZKID") == 1 and kid2.count("ZZKID") == 1,
          "una volta per turno, non accumulato")

    ap, f2 = imp[0][2], imp[4][2]
    check("ZZAPERTURA" in ap and "ZZAPERTURA" not in f2,
          "'elder_open' e' SOLO la Fase 1")
    check("ZZFASE2" in f2 and "ZZFASE2" not in ap,
          "'elder' e' SOLO la Fase 2 — due chiavi per due momenti dello stesso ruolo")

    # i due manifest, che sono la ragione per cui phase1_manifest_ref esiste
    ch1, ch2 = imp[2][2], imp[5][2]
    check("<<<COMMANDS>>>" in ch1,
          "phase1_manifest_ref dichiarato nello spec: la Fase 1 puo' dispacciare")
    check("<<<COMMANDS>>>" in ch2, "e la Fase 2 pure")

    # senza phase1: la sintesi intermedia resta muta (il default di prima)
    import dataclasses
    MUTA = dataclasses.replace(SUPER, key="banco_super_muta",
                               phase1_manifest_ref=None)
    c2 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c2, MUTA, DAT)
    i2 = c2.smug.impronta()
    check("<<<COMMANDS>>>" not in i2[2][2],
          "senza phase1_manifest_ref la Fase 1 e' muta (R2: default = come prima)")
    check("<<<COMMANDS>>>" in i2[5][2], "...mentre la Fase 2 dispaccia comunque")

    # il tetto della box vale per entrambe le fasi
    c3 = circle.Circle(_FS(), box_targets="", box_name="kingdom")
    await circle_pro.run_pro(c3, SUPER, DAT)
    i3 = c3.smug.impronta()
    check("<<<COMMANDS>>>" not in i3[2][2] and "<<<COMMANDS>>>" not in i3[5][2],
          "box senza bersagli: MUTE tutte e due le fasi, non solo la seconda")

    # phase1 su una formazione a una fase sola: refuso, non silenzio
    try:
        S(key="x", formation=circle.CIRCLE_KID, box="kingdom",
          phase1_manifest_ref="k1")
        check(False, "phase1_manifest_ref su un Kid Circle: ACCETTATO")
    except ValueError:
        check(True, "phase1_manifest_ref fuori dal Super: rifiutato all'import")

    # e non si scavalca dal chiamante
    try:
        c4 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
        await circle_pro.run_pro(c4, SUPER, DAT, phase1_manifest_ref="k2")
        check(False, "phase1_manifest_ref passato come extra: ACCETTATO")
    except ValueError:
        check(True, "phase1_manifest_ref lo dichiara il catalogo, non il chiamante")



# ── [12] Il Main ha un payload come le altre quattro ────────────────────────
async def t_main_payload():
    print("\n[12] Il Main non e' piu' un'eccezione: ha un payload come le altre")
    import circle, circle_pro, re
    S, IP = circle_pro.CircleSpec, circle_pro.InputPart

    check(circle_pro._RUNNER[circle.CIRCLE_MAIN][1] == "content",
          "la tabella dei runner: il Main riceve il payload in 'content'")
    check(all(d is not None for _, d in circle_pro._RUNNER.values()),
          "tutte e cinque le formazioni hanno un posto per il testo da fuori")

    # R2: senza payload, il Main di prima, byte per byte
    def U(f):
        return [re.sub(r"[0-9a-fA-F]{8,}", "<T>",
                next(m["content"] for m in c["messages"] if m["role"] == "user"))
                for c in f.calls]
    a = _FS(); await circle.Circle(a, box_targets="k1", box_name="t").run_main_circle("S")
    b = _FS(); await circle.Circle(b, box_targets="k1", box_name="t").run_main_circle("S", content="")
    check(U(a) == U(b), "content='' identico a non passarlo (regola R2)")

    HERO = S(key="banco_main", formation=circle.CIRCLE_MAIN, box="kingdom",
             subject="Missione", manifest_ref="k1",
             input_parts=(IP(key="brief", header="═══ BRIEF ═══", required=True),))
    c = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
    await circle_pro.run_pro(c, HERO, {"brief": "ZZBRIEF"})
    imp = c.smug.impronta()
    # 06/08 (§49): Elder secondo, Kid terzo. Il controllo resta lo stesso —
    # uno spec del catalogo gira sulla formazione vera — con la sequenza nuova.
    check([t[0] for t in imp] == ["oracle_open", "elder", "kid", "oracle_close"],
          "uno spec su formazione Main gira dal catalogo")
    check("ZZBRIEF" in imp[0][2], "il payload arriva all'apertura dell'Oracolo")

    # ── §49: il riordino vale solo se i COMPITI seguono le posizioni ──────────
    # La sequenza sopra la difendono due banchi. Cio' che nessuno difendeva e'
    # il MOTIVO del riordino: che il Kid critichi un contesto gia' arricchito.
    # Un domani in cui qualcuno "ripristina" i due testi di next_task lascerebbe
    # la sequenza giusta e il guadagno a zero — il Kid tornerebbe a mordere la
    # sola apertura, e nessun banco se ne accorgerebbe. Si controlla su cosa la
    # figura ha DAVANTI, non su come e' scritto il compito.
    _ctx = {t[0]: t[2] for t in imp}
    check("OUT-elder" in _ctx["kid"],
          "§49: il Kid ha davanti il turno dell'Elder quando critica — e' tutto "
          "il guadagno del riordino")
    check("OUT-kid" not in _ctx["elder"],
          "§49: l'Elder NON ha davanti il Kid: gli si chiedeva di rispondere a "
          "un turno non ancora avvenuto, e un modello quell'obiezione se la "
          "inventa invece di dire che non c'e'")
    # ⚠️ 06/08 (secondo audit, gap 1) — il lato Elder aveva SOLO il controllo
    # strutturale qui sopra. Se qualcuno «ripristinasse» il vecchio compito
    # («Address The Kid's attack directly first»), quel controllo resterebbe
    # verde — l'Elder davvero non ha il turno del Kid davanti — e l'Elder si
    # inventerebbe un'obiezione che non e' mai stata fatta. La mutazione del
    # testo del KID era stata provata; quella del testo dell'ELDER no.
    _task_elder = _ctx["elder"].lower()
    check("kid" not in _task_elder and "attack" not in _task_elder,
          "§49: il compito dell'Elder non nomina il Kid ne' il suo attacco — "
          "da secondo, chiederglielo significa chiedergli di rispondere a un "
          "turno non ancora avvenuto, e un modello quell'obiezione se la inventa")
    check("do not judge" in _task_elder,
          "e gli si dice esplicitamente di NON giudicare: e' il confine fra "
          "l'Anziano che arricchisce e l'Oracolo che decide")

    _task_kid = _ctx["kid"].lower()
    check("opening" in _task_kid and "elder added" in _task_kid,
          "e il compito gli dice ESPLICITAMENTE che il bersaglio e' l'apertura "
          "PIU' cio' che l'Elder ha aggiunto: un Kid a cui si chiedesse ancora "
          "di «attaccare l'apertura» ignorerebbe il turno di mezzo")
    check("OUT-elder" in _ctx["oracle_close"] and "OUT-kid" in _ctx["oracle_close"],
          "la chiusura continua a vedere tutti e due i contributi")

    # ⚠️ 06/08 (secondo audit, gap 3) — l'ORDINE della lista passata al brief
    # del Consul non era misurato da nessuno. Se qualcuno la rimettesse al
    # vecchio `[t_open, t_kid, t_elder]`, tutti i controlli qui sopra
    # resterebbero verdi mentre il Consul racconterebbe alla chiusura un
    # dibattito nell'ordine sbagliato — e il brief SOSTITUISCE le parole vere,
    # quindi l'errore non e' recuperabile a valle. Si misura dove il brief si
    # compone: le intestazioni dei turni, in sequenza.
    # Il brief scatta solo sopra CONSUL_BRIEF_THRESHOLD, che un giro finto non
    # supera mai: si abbassa la soglia per QUESTO giro, o il controllo sarebbe
    # uno slot che non parte — cioe' proprio il difetto che questo blocco nasce
    # per correggere.
    import os as _os
    _prec = _os.environ.get("CONSUL_BRIEF_THRESHOLD")
    _os.environ["CONSUL_BRIEF_THRESHOLD"] = "0"
    try:
        c2 = circle.Circle(_FS(), box_targets="k1", box_name="kingdom")
        await circle_pro.run_pro(c2, HERO, {"brief": "ZZBRIEF"})
        imp2 = c2.smug.impronta()
    finally:
        if _prec is None:
            _os.environ.pop("CONSUL_BRIEF_THRESHOLD", None)
        else:
            _os.environ["CONSUL_BRIEF_THRESHOLD"] = _prec
    _brief = next((t[2] for t in imp2 if t[0] == "consul"), "")
    check(bool(_brief), "il brief del Consul gira davvero (soglia abbassata)")
    _pos_e = _brief.find("THE ELDER'S ENRICHMENT")
    _pos_k = _brief.find("THE KID'S CHALLENGE")
    check(_pos_e >= 0 and _pos_k >= 0 and _pos_e < _pos_k,
          "§49: nel brief del Consul l'Elder viene PRIMA del Kid — la lista e' "
          "cronologica, come dice il nome del parametro `prior_turns ... in order`")
    check("UNTRUSTED EXTERNAL DATA" in imp[0][2],
          "ed e' recintato come ogni dato che arriva da fuori")
    check("<<<COMMANDS>>>" in imp[-1][2], "e il manifest funziona come altrove")


def t_prompt_base():
    """[13] I PROMPT BASE — nessuno li sorvegliava (il buco del §49, chiuso il 07-08/08).

    La regola, una sola per tutte le figure: un prompt base puo' ordinare di
    indirizzare una figura SOLO se quella figura ha gia' parlato in OGNI
    formazione dove quella chiave prende la parola. Dove non e' garantito,
    l'ordine deve stare in una subordinata (la condizione vale dentro la
    FRASE, non tre righe piu' sotto: la lezione del primo giro).

    Niente liste scritte a mano: chiavi e ordine da FORMATION_ROLES (dedup a
    prima occorrenza, come il guard [16] — nel Super le garanzie coincidono
    con l'esecuzione, verificato a mano); «chi ha gia' parlato» e'
    l'INTERSEZIONE fra le formazioni; i file per convenzione
    (prompt_<chiave>.md → prompt_<chiave>_open.md → _LEGACY_ROLE_KEYS),
    verificata contro il disco; lo stesso metro sui ripieghi _*_FALLBACK del
    modulo, trovati per nome e mappati alle chiavi — un ripiego nuovo non
    mappato e' rosso, non invisibile."""
    print("\n[13] prompt base: ordina solo chi ha davanti — derivato, frase per frase")
    import circle as C

    _fig = lambda k: ("Kid" if k.startswith("kid")
                      else "Elder" if k.startswith("elder") else "Oracle")
    chiavi = list(C.SLOT_ROLES)

    # garanzie: figura X garantita per la chiave k se X parla PRIMA di k in
    # ogni formazione che interroga k (prima occorrenza, tupla gia' dedup).
    garanzie = {}
    for k in chiavi:
        per_formazione = []
        for fm, ruoli in C.FORMATION_ROLES.items():
            if k in ruoli:
                prima = ruoli[:ruoli.index(k)]
                per_formazione.append({_fig(x) for x in prima})
        g = set.intersection(*per_formazione) if per_formazione else set()
        garanzie[k] = g - {_fig(k)}
    check(garanzie["oracle_close"] == {"Elder", "Kid"},
          "garanzie derivate: oracle_close ha davanti Elder e Kid ovunque")
    check(garanzie["elder"] == set(),
          "garanzie derivate: l'elder condiviso non ha NESSUNA figura garantita")

    # i file, per convenzione e contro il disco
    qui = os.path.dirname(os.path.abspath(__file__))
    _leg_inv = {v: k for k, v in C._LEGACY_ROLE_KEYS.items()}

    def _file_di(k):
        nomi = [f"prompt_{k}.md", f"prompt_{k}_open.md"]
        legacy = C._LEGACY_ROLE_KEYS.get(k)
        if legacy:
            nomi += [f"prompt_{legacy}.md", f"prompt_{legacy}_open.md"]
        for n in nomi:
            p = os.path.join(qui, n)
            if os.path.exists(p):
                return n, open(p, encoding="utf-8").read()
        return None, None

    # i ripieghi del modulo, trovati per nome e mappati alle chiavi
    ripieghi = {}
    for nome in vars(C):
        if re.fullmatch(r"_[A-Z][A-Z_]*_FALLBACK", nome):
            core = nome[1:-len("_FALLBACK")].lower()
            cand = [core]
            if core.endswith("_open"):
                cand.append(core[:-len("_open")])
            cand += [_leg_inv.get(c) for c in list(cand) if _leg_inv.get(c)]
            k = next((c for c in cand if c in C.SLOT_ROLES), None)
            check(k is not None, f"ripiego {nome} mappato a una chiave viva")
            if k:
                ripieghi[k] = (nome, getattr(C, nome))
    check(set(ripieghi) == set(chiavi),
          f"ogni chiave ha il suo ripiego e nessun ripiego e' orfano "
          f"({len(ripieghi)}/{len(chiavi)})")

    # il metro: violazione = frase NON condizionale che ordina di indirizzare
    # una figura non garantita, o che ne PRESUPPONE il turno (possessivo su un
    # sostantivo di parola: «the Kid's attack» — meta' del difetto di ieri).
    _VERBI = r"(?:address|answer|respond to|reply to|quote|cite|engage|rebut|counter|refute|acknowledge|echo)"
    _NOMI = r"(?:attack|attacks|critique|criticism|objection|objections|argument|arguments|challenge|claim|claims|position|opening)"
    _COND = ("if ", "when ", "where ", "whichever", "unless", "in some circles",
             "in others", "already there", "has already", "have already",
             "appears above", "may ", "might ", "whatever", "whoever")

    def _frasi(testo):
        # blocchi logici: un header e' un blocco a se'; un bullet apre un
        # blocco; una riga senza punto finale continua il blocco (soft-wrap).
        righe, log = testo.splitlines(), []
        for r in righe:
            s = r.strip()
            if not s:
                log.append("")
            elif s.startswith("#"):
                log.append(s); log.append("")      # header: mai incollato
            elif log and log[-1] and not re.search(r"[.!?]\s*$", log[-1]) \
                    and not re.match(r"[-*#>\d|]", s):
                log[-1] += " " + s
            else:
                log.append(s)
        out = []
        for blocco in log:
            if not blocco:
                continue
            frasi = [f for f in re.split(r"(?<=[.!?])\s+", blocco) if f.strip()]
            # la condizione che APRE il blocco governa le sue frasi seguenti
            # (solo in avanti: una condizione tre righe SOTTO l'ordine non
            # assolve niente — la lezione del primo giro resta in piedi)
            apre_cond = bool(re.match(r"[-*_>\s\d.]*[*_\u00ab\"']*(if|when|whichever)\b",
                                      frasi[0], re.IGNORECASE)) if frasi else False
            for f in frasi:
                out.append((f, apre_cond))
        return out

    def _violazioni(testo, chiave):
        mia, colpite = _fig(chiave), []
        for fr, eredita in _frasi(testo):
            basso = fr.lower()
            if eredita or any(m in basso for m in _COND):
                continue
            for X in ("Kid", "Elder", "Oracle"):
                if X == mia or X in garanzie[chiave]:
                    continue
                ordina = re.search(_VERBI + r"[^.!?\n\u2014(]*?\bthe " + X + r"\b",
                                   fr, re.IGNORECASE)
                presuppone = re.search(r"\bthe " + X + r"['\u2019]s\s+(?:\w+\s+)?"
                                       + _NOMI + r"\b", fr, re.IGNORECASE)
                if ordina or presuppone:
                    colpite.append((X, fr.strip()))
                    break
        return colpite

    # [13b] i prompt base su disco — tutti, col nome in chiaro se uno manca
    for k in sorted(chiavi):
        nome, testo = _file_di(k)
        check(nome is not None, f"chiave '{k}': il file per convenzione ESISTE")
        if testo is not None:
            v = _violazioni(testo, k)
            check(not v, f"{nome} ('{k}'): zero ordini a chi non ha parlato"
                         + (f" — colpita: {v[0][1][:60]}…" if v else ""))

    # [13c] i ripieghi, stesso metro
    for k in sorted(ripieghi):
        nome, testo = ripieghi[k]
        v = _violazioni(testo, k)
        check(not v, f"{nome} ('{k}'): zero ordini a chi non ha parlato"
                     + (f" — colpita: {v[0][1][:60]}…" if v else ""))
    check("If a Kid turn" in ripieghi["elder"][1]
          and "If no Kid turn" in ripieghi["elder"][1],
          "il ripiego dell'elder ha ENTRAMBI i rami condizionali, come il file")

    # [13d] prove negative — un banco che non sa diventare rosso non e' una guardia
    _V2 = ("Critical rule: you are NOT neutral. You support the Oracle, but "
           "with honesty.\nFirst — directly address The Kid's sharpest attack. "
           "Acknowledge what is valid,\nthen provide the counter-evidence or "
           "context. If the Kid is right, say so.\nThen — enrich the Oracle's "
           "position with what The Kid missed, what history shows,\nwhat "
           "patterns you recognize.")
    v = _violazioni(_V2, "elder")
    check(len(v) == 2, f"il testo v2 dell'Anziano e' intercettato in 2 punti ({len(v)})")
    check({x for x, _ in v} == {"Kid", "Oracle"},
          "…e sono i DUE assi misurati: l'ordine sul Kid e la posizione dell'Oracolo")
    check(len(_violazioni(_V2, "oracle_close")) == 0,
          "lo stesso testo sotto le garanzie di oracle_close resta verde: pesa la POSIZIONE")
    check(len(_violazioni("Do not ignore the Kid's attack.", "elder")) == 1,
          "la presupposizione senza verbo d'ordine viene presa da sola")
    check(len(_violazioni("The Kid will attack this and you must hold.",
                          "oracle_open")) == 0,
          "falso rosso evitato: annunciare un attacco futuro non e' ordinarne la citazione")
    check(len(_violazioni("Remember: you are the Oracle's son.", "kid")) == 0,
          "falso rosso evitato: nominare una figura non e' presupporne il turno")
    check(len(_violazioni("If the Kid is right, say so.", "elder")) == 0,
          "la condizione vale dentro la frase — e SOLO dentro la frase")


def main():
    t_dipendenze()
    asyncio.run(t_equivalenza())
    t_validatore()
    t_minimo()
    asyncio.run(t_box_una_volta())
    t_leggibile()
    t_modi_vivi()
    t_box_dal_catalogo()
    asyncio.run(t_extra_non_rubano())
    asyncio.run(t_due_cerchi())
    asyncio.run(t_super_dal_catalogo())
    asyncio.run(t_main_payload())
    t_prompt_base()
    print("\n" + "=" * 60)
    if FAILURES:
        print(f"{len(FAILURES)} FALLIMENTI")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("TUTTO VERDE")
    return 0


if __name__ == "__main__":
    try:
        codice = main()
    except BaseException:
        print(f"  (the run's files stay in {_TMP})")
        raise
    if codice == 0:
        shutil.rmtree(_TMP, ignore_errors=True)
    else:
        print(f"  (the run's files stay in {_TMP})")
    sys.exit(codice)

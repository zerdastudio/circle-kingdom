#!/usr/bin/env python3
"""
test_inspector.py — banco offline, zero rete, zero chiavi, zero LLM.

COSA DIFENDE. L'Inspector produce l'unico dato su cui si aprira' la riunione
recruit, e i suoi guasti sono TUTTI silenziosi: nessuno di loro solleva, tutti
producono un rapporto dall'aria sana con dentro un verdetto sbagliato. Un
banco che si limitasse a chiamare `inspect()` e verificare che non esplode
passerebbe su ognuno di essi.

Quindi ogni sezione prova una PROPRIETA' e, dove serve, il suo CONTROCAMPO —
il caso gemello che deve dare l'esito opposto. Senza controcampo
un'asserzione negativa ("non esce MUST") e' vera anche quando non sarebbe
uscita comunque, e il banco passa vuoto.

  [1]  L'ORDINE DELLE CAUSE: `429 insufficient_quota` e' credito, non traffico
  [2]  IL BREAKER VINCE SUI NUMERI — e senza il campo il verdetto cambia
  [3]  IL RITIRATO NON DIVENTA MUST: cambiare un modello a mano non confonde
  [4]  UNA LACUNA DI COPERTURA NON E' UNA CONDANNA
  [5]  UNA CHIAVE MORTA E' UNA NOTIZIA SOLA, non N sostituzioni
  [6]  LE AVVERTENZE SOPRAVVIVONO AI RAMI CHE ESCONO PRESTO (regressione)
  [7]  LE MANIGLIE: stabili, risolvibili, e l'inesistente si rifiuta
  [8]  DATI SPORCHI: non solleva mai, e dichiara cio' che non ha potuto leggere
  [9]  LATENZA PESATA SUI SUCCESSI (regressione)
  [10] LA VISTA CANDIDATI: sentinelle e deprecati fuori, ref al posto dei nomi
  [11] `activity()` a zero quando non c'e' niente da giudicare (strato B)
  [12] LE TRE CORSIE NON SI MESCOLANO — la proprieta' che regge tutto
  [13] IL DELTA: un problema che SPARISCE dai dati non e' un problema risolto
  [14] IL RISOLUTORE: nessun nome allucinato, nessuna chiave env indovinata
  [15] LA FINESTRA DELLE CAUSE: una causa debole non ribalta un verdetto
  [16] IL TIER GRATUITO: quota finita != rotto, ma gratis non e' un salvacondotto
  [17] LE STRINGHE VERE dei provider, congelate caso per caso

Uso:  python3 test_inspector.py     (exit 0 = tutto verde)
"""
import tempfile
import shutil
_TMP = None
import sys, os, logging

logging.disable(logging.CRITICAL)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import inspector as I                                              # noqa: E402

FAILURES = []
ORA = 1_770_000_000.0


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)
    return bool(cond)


# ── impalcatura ─────────────────────────────────────────────────────────────
class StagingFinto:
    """Come il vero: `read_all()` e basta. Una variante SOLLEVA, perche' il
    contratto dell'Inspector e' 'non alza mai', e un finto che non sa rompersi
    non puo' provarlo."""
    def __init__(self, docs, esplode=False):
        self.docs, self.esplode = docs, esplode

    def read_all(self):
        if self.esplode:
            raise OSError("disco morto")
        return self.docs


class CatalogoFinto:
    def __init__(self, doc, esplode=False, diff=None):
        self.doc, self.esplode = doc, esplode
        self._diff = diff or {"new": [], "removed": [], "price_changed": [],
                              "newly_deprecated": [], "comparable": True}

    def current(self):
        if self.esplode:
            raise OSError("catalogo illeggibile")
        return self.doc

    def diff(self):
        return self._diff


def modello(provider, model_id, *, ctx=128000, pin=0.5, pout=1.0, dep=False):
    return {"provider": provider, "model_id": model_id, "name": model_id,
            "context_length": ctx, "price_in": pin, "price_out": pout,
            "deprecated": dep}


CATALOGO = {"ts": ORA - 3600, "source": "princess", "catalog": [
    modello("openrouter", "qwen/qwen3.5-122b-a10b", pin=0.26, pout=0.30),
    modello("openrouter", "mistralai/mistral-nemo", pin=0.02, pout=0.04),
    modello("openrouter", "openrouter/auto", pin=-1000000.0, pout=-1000000.0),
    modello("openrouter", "old/legacy-7b", ctx=8000, dep=True),
    modello("mistral", "mistral-large-latest", pin=2.0, pout=6.0),
    modello("deepseek", "deepseek-v4-pro", ctx=64000, pin=0.435, pout=0.87),
]}


def riga(role, provider, model, calls, ok, ms=1200.0, cost=0.01, tier="assigned"):
    return {"role": role, "tier": tier, "provider": provider, "model": model,
            "calls": calls, "ok": ok, "failed": calls - ok,
            "success_rate": ok / calls if calls else None,
            "avg_duration_ms": ms, "cost_total_usd": cost,
            "cost_avg_usd": cost / max(1, ok)}


def guasto(provider, model, err):
    return {"ts": ORA - 100, "role": "kid", "tier": "assigned",
            "provider": provider, "model": model, "error": err, "duration_ms": 0}


def regno(nome, righe, guasti=(), *, ts=None, breaker=None, catene=None,
          credito=None, inizio=None):
    """Un documento di staging. `breaker`/`catene`/`credito` restano ASSENTI se
    None — e' il caso di oggi (nessun produttore li manda ancora), e il banco
    deve girare su entrambe le verita'."""
    payload = {"source": nome, "period_start": ORA - 86400 if inizio is None else inizio,
               "period_end": ORA, "rows": list(righe),
               "recent_failures": list(guasti),
               "coverage": {"has_failure_data": True, "has_latency_data": True}}
    if breaker is not None:
        payload["breaker"] = breaker
    if catene is not None:
        payload["chains"] = catene
    if credito is not None:
        payload["credit"] = credito
    return {"kingdom": nome, "ts": ORA - 600 if ts is None else ts, "payload": payload}


def anello(role, provider, model, da=None):
    return {"role": role, "grade": "std", "slot": f"{role.upper()}_MODEL_1",
            "provider": provider, "model": model,
            "in_uso_da": ORA - 900000 if da is None else da}


def guarda(docs, catalogo=CATALOGO, **kw):
    return I.Inspector(staging=StagingFinto(docs),
                       catalog_store=CatalogoFinto(catalogo) if catalogo is not None else None,
                       orologio=lambda: ORA, **kw).inspect()


def trova(rep, model_id):
    for m in rep.models:
        if m.model == model_id:
            return m
    return None


# ══ [1] L'ordine delle cause ═════════════════════════════════════════════════
def t_cause():
    print("\n[1] L'ordine delle regole di causa E' la regola")

    # LA CORSA CHE CONTA. OpenAI manda la fatturazione dentro un HTTP 429:
    # `insufficient_quota`. Se la regola del rate limit vincesse, un regno
    # fermo perche' il credito e' finito verrebbe archiviato come "troppo
    # traffico" — e nessuno andrebbe a pagare.
    check(I.classifica("429 insufficient_quota: you exceeded your current quota")
          == I.CAUSA_CREDITO,
          "un 429 con 'insufficient_quota' e' CREDITO, non rate limit")
    check(I.classifica("429 rate limit exceeded, retry in 20s") == I.CAUSA_LIMITE,
          "...ma un 429 di solo traffico resta rate limit (il controcampo)")

    # `gone` prima di `unusable`: un ritiro annunciato parla spesso di
    # contenuto, e la notizia grossa non deve perdere la corsa con quella
    # piccola.
    check(I.classifica("this model is deprecated and will be removed") == I.CAUSA_SPARITO,
          "un ritiro annunciato e' 'gone', non 'unusable'")

    # `no-capacity` e' una stringa NOSTRA (smuggler/circle_smuggler): nessuna
    # chiamata e' mai partita. Contarla contro il modello significa condannarlo
    # per un difetto di casa nostra.
    check(I.classifica("no-capacity") == I.CAUSA_LOCALE,
          "'no-capacity' e' il NOSTRO governor, non il modello")
    check(I.CAUSA_LOCALE in I.CAUSE_NON_DEL_MODELLO,
          "...ed e' dichiarata fra le cause che non sono colpa del modello")

    # `unknown` dev'essere una categoria VERA. Se una regola qualsiasi fosse
    # abbastanza larga da assorbire un errore sconosciuto, il rapporto
    # direbbe una causa precisa e falsa.
    check(I.classifica("qualcosa che nessuno ha mai visto") == I.CAUSA_IGNOTA,
          "un errore che non combacia resta 'unknown': nessuna regola lo assorbe")
    check(I.classifica(None) == I.CAUSA_IGNOTA and I.classifica("") == I.CAUSA_IGNOTA,
          "un fallimento senza testo e' 'unknown', non una causa inventata")

    # OGNI REGOLA DICHIARA DA DOVE VIENE. Non e' burocrazia: queste otto righe
    # decidono se un modello e' colpevole o innocente, e sono nate come ipotesi
    # su cosa rispondono i provider. Un'ipotesi sbagliata qui non fallisce —
    # produce un verdetto pulito e falso. Il banco verifica che il debito sia
    # DICHIARATO, non che sia zero: azzerarlo richiede la rete, non un banco.
    check(all(r.fonte in (I.FONTE_OSSERVATA, I.FONTE_DOC, I.FONTE_IPOTESI)
              for r in I._REGOLE),
          "ogni regola di causa dichiara la propria fonte")
    check(all(r.nota or r.fonte != I.FONTE_IPOTESI for r in I.regole_da_verificare()
              if r.causa in (I.CAUSA_CREDITO, I.CAUSA_SPARITO)),
          "le due regole che assolvono o condannano portano scritto cosa va verificato")
    check(len(I._REGOLE_CAUSA) == len(I._REGOLE)
          and [c for c, _ in I._REGOLE_CAUSA] == [r.causa for r in I._REGOLE],
          "l'ordine delle regole compilate e' quello dichiarato: la corsa "
          "credito-contro-limite non puo' invertirsi per una svista di copia")
    if I.regole_da_verificare():
        print(f"       ({len(I.regole_da_verificare())}/{len(I._REGOLE)} regole "
              f"ancora IPOTESI — v. RICERCA_errori_provider.md)")


# ══ [2] Il breaker ═══════════════════════════════════════════════════════════
def t_breaker():
    print("\n[2] Il breaker vince sui numeri — e il controcampo lo dimostra")

    # Il caso reale, gia' scritto nel docstring di alchemist.tier_health(): un
    # modello che apre il breaker SMETTE di essere tentato, quindi i suoi
    # fallimenti sottostimano. Pochi fallimenti + breaker aperto vale piu' di
    # molti fallimenti senza breaker.
    righe = [riga("queen", "deepseek", "deepseek-v4-pro", 10, 7)]   # 70%: non basta da solo
    catene = [anello("queen", "deepseek", "deepseek-v4-pro")]

    senza = trova(guarda([regno("k1", righe, catene=catene)]), "deepseek-v4-pro")
    check(senza.severity != I.S_MUST,
          f"senza il campo `breaker` 7/10 non basta per un MUST (esce {senza.verdict})")

    con = trova(guarda([regno("k1", righe, catene=catene,
                              breaker={"deepseek-v4-pro": {"fails": 5, "open": True,
                                                           "cooldown_left_s": 90.0}})]),
                "deepseek-v4-pro")
    check(con.severity == I.S_MUST and con.verdict == I.V_REPLACE,
          "con il breaker APERTO gli stessi numeri diventano MUST/REPLACE")
    check("understate" in con.why,
          "e il motivo DICE perche': i fallimenti registrati sottostimano")

    # LA PROVA CHE DISCRIMINA. Se un domani il produttore smettesse di mandare
    # `breaker`, questo banco non se ne accorgerebbe da solo — il rapporto lo
    # dichiara, e qui lo si verifica.
    rep = guarda([regno("k1", righe, catene=catene)])
    n = [r for r in rep.realms if r.kingdom == "k1"][0]
    check(n.has_breaker is False,
          "un regno che non manda il breaker viene DICHIARATO, non assunto sano")


# ══ [3] Il ritirato ══════════════════════════════════════════════════════════
def t_ritirato():
    print("\n[3] Un modello gia' cambiato a mano NON torna nella lista dei must")

    # E' il modo esatto in cui l'Inspector confonderebbe il cerchio che deve
    # servire: il Re cambia un modello, i suoi 300 fallimenti restano in
    # tabella, e la riunione ordina di sostituire cio' che e' gia' sostituito.
    righe = [riga("monk", "openrouter", "vecchio/rotto", 40, 0)]
    guasti = [guasto("openrouter", "vecchio/rotto", "500 server error")] * 3

    fuori = trova(guarda([regno("k1", righe, guasti,
                                catene=[anello("monk", "openrouter", "qwen/qwen3.5-122b-a10b")])]),
                  "vecchio/rotto")
    check(fuori.verdict == I.V_RETIRED and fuori.severity == I.S_FYI,
          "fuori catena: RETIRED/FYI — 'nothing to decide', anche con 0% di successi")

    dentro = trova(guarda([regno("k1", righe, guasti,
                                 catene=[anello("monk", "openrouter", "vecchio/rotto")])]),
                   "vecchio/rotto")
    check(dentro.severity == I.S_MUST,
          "...e gli STESSI numeri, con il modello ancora in catena, sono MUST "
          "(il controcampo: la differenza la fa la catena, non i numeri)")

    # Senza catene dichiarate non si puo' sapere: il verdetto si da' lo stesso,
    # ma con l'avvertenza. Meglio un MUST annotato che un silenzio.
    ignoto = trova(guarda([regno("k1", righe, guasti)]), "vecchio/rotto")
    check(ignoto.in_chain is None and "does not declare its chains" in ignoto.why,
          "regno senza catene: il verdetto porta scritto che non si sa se e' in servizio")


# ══ [4] La copertura ═════════════════════════════════════════════════════════
def t_copertura():
    print("\n[4] Non essere in catalogo non e' una prova, se il catalogo non copre")

    # Il recruiter interroga quattro provider. groq/google/openai chiamati in
    # diretta NON sono in catalogo: dedurne "sparito" sarebbe una condanna
    # costruita su una lacuna.
    rep = guarda([regno("k1", [
        riga("scout", "groq", "llama-3.3-70b", 30, 29),
        riga("monk", "openrouter", "fantasma/sparito", 30, 0),
    ], [guasto("openrouter", "fantasma/sparito", "404 model not found")],
        catene=[anello("scout", "groq", "llama-3.3-70b"),
                anello("monk", "openrouter", "fantasma/sparito")])])

    g = trova(rep, "llama-3.3-70b")
    check(g.in_catalog is None and g.verdict != I.V_REPLACE,
          "provider fuori copertura: `in_catalog` resta None e nessun REPLACE")

    o = trova(rep, "fantasma/sparito")
    check(o.in_catalog is False and o.verdict == I.V_REPLACE and o.severity == I.S_MUST,
          "provider COPERTO e modello assente: REPLACE/MUST (il controcampo)")

    # La copertura si DERIVA dal catalogo, non da una lista scritta a mano: il
    # giorno che il recruiter aggiunge un provider, questo file lo sa senza
    # che nessuno se ne ricordi.
    check("groq" not in rep.catalog_providers and "openrouter" in rep.catalog_providers,
          "la copertura si legge dal catalogo stesso, non da un elenco cablato")

    # Catalogo del tutto assente: nessuno puo' dire 'sparito' di nessuno.
    senza = guarda([regno("k1", [riga("monk", "openrouter", "fantasma/sparito", 30, 30)])],
                   catalogo=None)
    m = trova(senza, "fantasma/sparito")
    check(m.in_catalog is None and senza.catalog_ts is None,
          "senza catalogo nessun modello viene dichiarato sparito")


# ══ [5] Il provider ══════════════════════════════════════════════════════════
def t_provider():
    print("\n[5] Una chiave morta e' UNA notizia, non N sostituzioni")

    auth = "401 Unauthorized: invalid api key"
    rep = guarda([regno("princess", [
        riga("pet", "openrouter", "mistralai/mistral-nemo", 20, 0),
        riga("princess", "openrouter", "qwen/qwen3.5-122b-a10b", 15, 0),
    ], [guasto("openrouter", "mistralai/mistral-nemo", auth),
        guasto("openrouter", "qwen/qwen3.5-122b-a10b", auth)])])

    check(len(rep.providers) == 1 and rep.providers[0].cause == I.CAUSA_AUTH,
          "due modelli, una chiave: UNA sola notizia di provider")
    check(len(rep.providers[0].models) == 2,
          "...che nomina entrambe le maniglie coinvolte")
    check(all(m.verdict == I.V_BLOCKED and m.severity == I.S_FYI for m in rep.models),
          "e i due modelli scendono a FYI: nessuno ordina due sostituzioni")
    check(not rep.must(),
          "zero MUST fra i modelli — il MUST vive sulla notizia di provider")

    # CONTROCAMPO. Un modello solo puo' essere un caso isolato (una riga di
    # configurazione sbagliata su quello slot): non si promuove a "provider
    # bloccato" su un campione di uno.
    solo = guarda([regno("princess", [riga("pet", "openrouter", "mistralai/mistral-nemo", 20, 0)],
                         [guasto("openrouter", "mistralai/mistral-nemo", auth)])])
    check(not solo.providers and trova(solo, "mistralai/mistral-nemo").verdict == I.V_FIX,
          "un modello solo NON diventa un allarme di provider: resta FIX_CONFIG")

    # E la regola portante: un problema di chiave/credito non produce MAI un
    # ordine di sostituzione del modello.
    cred = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 30, 0)],
                         [guasto("deepseek", "deepseek-v4-pro",
                                 "402 payment required: insufficient balance")],
                         catene=[anello("queen", "deepseek", "deepseek-v4-pro")])])
    m = trova(cred, "deepseek-v4-pro")
    check(m.verdict == I.V_PAY and m.severity == I.S_MUST,
          "credito finito: PAY_OR_REPLACE, MUST — e' urgente ma non e' un difetto")
    check("BOTH are legitimate" in m.why and "default" in m.why,
          "...e il motivo nomina ENTRAMBE le strade: pagare o spostare lo slot — "
          "in automazione la seconda e' quella che resta, perche' nessuno paga "
          "una bolletta da dentro un cerchio")


# ══ [6] Le avvertenze (regressione) ══════════════════════════════════════════
def t_avvertenze():
    print("\n[6] REGRESSIONE: le avvertenze sopravvivono ai rami che escono presto")

    # IL DIFETTO, trovato girando il file e non rileggendolo: le avvertenze
    # stavano in fondo alla catena di decisione, e i SEI rami che escono presto
    # le saltavano — cioe' proprio i MUST. Una avvertenza che compare solo sui
    # casi tranquilli non e' una avvertenza.
    rep = guarda([regno("k1",
                        [riga("queen", "deepseek", "deepseek-v4-pro", 30, 0)],
                        [guasto("deepseek", "deepseek-v4-pro", "402 insufficient balance")],
                        # entrato in catena a periodo GIA' iniziato: l'aggregato
                        # mescola il prima e il dopo
                        catene=[anello("queen", "deepseek", "deepseek-v4-pro",
                                       da=ORA - 3600)])])
    m = trova(rep, "deepseek-v4-pro")
    check(m.verdict == I.V_PAY, "il ramo del credito esce presto, come deve")
    check(m.finestra_mista and "mixes before and after" in m.why,
          "...e l'avvertenza sulla finestra mista c'e' LO STESSO")

    # Stessa prova sull'altro ramo precoce: dati vecchi.
    vecchio = guarda([regno("k2", [riga("elder", "openrouter", "old/legacy-7b", 30, 0)],
                            [guasto("openrouter", "old/legacy-7b", "500 server error")],
                            ts=ORA - 3600 * 300,
                            catene=[anello("elder", "openrouter", "old/legacy-7b")])])
    v = trova(vecchio, "old/legacy-7b")
    check(v.stale_source and "may describe the past" in v.why,
          "un regno muto da giorni: il verdetto porta scritto che puo' essere passato")
    check("end date" in v.why,
          "e il ritiro annunciato viaggia come avvertenza invece di scavalcare il verdetto")


# ══ [7] Le maniglie ══════════════════════════════════════════════════════════
def t_maniglie():
    print("\n[7] Le maniglie: stabili, risolvibili, e l'inesistente si rifiuta")

    # Perche' esistono: nel Kid Circle l'Oracolo vede un BRIEF del Consul su
    # Kid ed Elder, non i loro testi. `qwen/qwen3.5-122b-a10b` non sopravvive a
    # quel passaggio, `M07` si'. Le figure si passano maniglie, mai nomi.
    docs = [regno("k1", [riga("hero", "openrouter", "qwen/qwen3.5-122b-a10b", 50, 50),
                         riga("queen", "deepseek", "deepseek-v4-pro", 50, 50)]),
            regno("k2", [riga("elder", "mistral", "mistral-large-latest", 50, 50)])]

    a, b = guarda(docs), guarda(docs)
    check([m.handle for m in sorted(a.models, key=lambda x: x.model)]
          == [m.handle for m in sorted(b.models, key=lambda x: x.model)],
          "due esecuzioni sugli stessi dati danno le STESSE maniglie")
    check(len({m.handle for m in a.models}) == len(a.models)
          and all(m.handle for m in a.models),
          "nessuna maniglia vuota, nessuna ripetuta")

    uno = a.models[0]
    check(a.by_handle(uno.handle) is uno and a.by_handle(uno.handle.lower()) is uno,
          "la maniglia risolve, anche scritta in minuscolo")
    check(a.by_handle("M99") is None and a.by_handle("") is None
          and a.by_handle("qwen/qwen3.5-122b-a10b") is None,
          "una maniglia inesistente — o un NOME al posto di una maniglia — "
          "torna None e il chiamante la rifiuta")


# ══ [8] Dati sporchi ═════════════════════════════════════════════════════════
def t_sporco():
    print("\n[8] Dati sporchi: non solleva mai, e dichiara cio' che non ha letto")

    brutti = [
        {"kingdom": "a", "ts": ORA, "payload": "non un oggetto"},
        {"kingdom": "b", "ts": "ieri", "payload": {"rows": "non una lista"}},
        {"kingdom": "c", "payload": {"rows": [None, 42, {"model": ""},
                                              {"provider": "x", "model": "y",
                                               "calls": "tre", "ok": None}]}},
        {},
        None,
        regno("d", [riga("kid", "openrouter", "mistralai/mistral-nemo", 20, 20)]),
    ]
    try:
        rep = guarda(brutti)
        vivo = True
    except Exception as e:                                    # noqa: BLE001
        vivo = False
        rep = None
        check(False, f"ha sollevato su dati sporchi: {type(e).__name__}: {e}")
    if not vivo:
        return

    check(any(r.problem for r in rep.realms),
          "il regno illeggibile compare nel rapporto con il suo problema")
    check(trova(rep, "mistralai/mistral-nemo") is not None,
          "e il regno sano viene letto lo stesso: uno sporco non ferma gli altri")
    testo = rep.render()
    check("UNREADABLE" in testo,
          "il testo che legge il Kid DICE che un regno non si e' potuto leggere")

    # Le due sorgenti che sollevano. Un rapporto vuoto e' un esito, un'eccezione
    # a meta' riunione no.
    vuoto = I.Inspector(staging=StagingFinto([], esplode=True),
                        catalog_store=CatalogoFinto(CATALOGO, esplode=True),
                        orologio=lambda: ORA).inspect()
    check(vuoto.models == [] and vuoto.catalog_ts is None,
          "staging e catalogo che sollevano: rapporto vuoto, nessuna eccezione")
    check(isinstance(vuoto.render(), str) and vuoto.render(),
          "...e il rapporto vuoto si rende comunque")

    # Nessuna sorgente affatto.
    nudo = I.Inspector(orologio=lambda: ORA).inspect()
    check(nudo.models == [] and nudo.activity()["models_watched"] == 0,
          "Inspector senza sorgenti: gira e non dice niente di falso")


# ══ [9] La latenza (regressione) ═════════════════════════════════════════════
def t_latenza():
    print("\n[9] REGRESSIONE: la latenza si pesa sui SUCCESSI, non sulle chiamate")

    # IL DIFETTO: pesando sulle chiamate totali si reintroduceva qui, un
    # livello piu' in alto, la distorsione che il fix del 19/07 aveva tolto
    # dall'alchimista (avg_duration_ms e' calcolata sui soli successi PROPRIO
    # per non far sembrare veloce un modello pieno di no-capacity da 0ms).
    zero = trova(guarda([regno("p", [riga("pet", "openrouter", "mistralai/mistral-nemo",
                                          20, 0, ms=1200.0)])]),
                 "mistralai/mistral-nemo")
    check(zero.avg_ms == 0.0,
          "un modello con ZERO successi non dichiara una latenza media inventata")

    # Due righe dello stesso modello: 10 successi a 1000ms + 30 a 2000ms
    # -> 1750ms (pesata sui successi), non 1500ms (media semplice).
    mix = trova(guarda([regno("p", [
        riga("pet", "openrouter", "mistralai/mistral-nemo", 10, 10, ms=1000.0),
        riga("princess", "openrouter", "mistralai/mistral-nemo", 30, 30, ms=2000.0),
    ])]), "mistralai/mistral-nemo")
    check(abs(mix.avg_ms - 1750.0) < 0.01,
          f"due righe dello stesso modello danno la media pesata giusta "
          f"(atteso 1750, avuto {mix.avg_ms:.1f})")
    check(len(mix.roles) == 2,
          "e i due RUOLI restano elencati: il cambio si fa su una chiave env, "
          "che e' per ruolo")


# ══ [10] La vista candidati ══════════════════════════════════════════════════
def t_candidati():
    print("\n[10] La vista candidati: sentinelle e deprecati fuori, ref al posto dei nomi")

    lista, testo = I.candidates(CATALOGO)
    ids = [c["model_id"] for c in lista]

    # Le sentinelle dei router OpenRouter valgono -1 per token: un costo
    # negativo non fallisce, INQUINA ogni ordinamento — e qui verrebbe
    # proposto come il candidato piu' economico del mondo.
    check("openrouter/auto" not in ids,
          "il router a prezzo -1e6 e' fuori: sarebbe il 'piu' economico' di tutti")
    check("old/legacy-7b" not in ids,
          "un deprecato e' fuori: proporlo e' un lavoro da rifare fra un mese")
    check(lista and lista[0]["price_out"] <= lista[-1]["price_out"],
          "ordinati dal piu' economico")
    check([c["handle"] for c in lista] == [f"C{i:02d}" for i in range(1, len(lista) + 1)],
          "maniglie C progressive e senza buchi")
    check("Never by name" in testo,
          "il testo dice esplicitamente di NON usare i nomi")

    # Il filtro serve perche' il catalogo vero e' di centinaia di modelli:
    # passato grezzo o sfonda il budget o viene troncato a meta' IN SILENZIO.
    stretto, _ = I.candidates(CATALOGO, min_context=100000, max_price_out=0.5)
    check(all(c["context_length"] >= 100000 and c["price_out"] <= 0.5 for c in stretto)
          and len(stretto) < len(lista),
          "i filtri stringono davvero (contesto e prezzo)")
    tagliato, txt = I.candidates(CATALOGO, limit=2)
    # 24/08 — era "2 candidates shown". L'intestazione di `candidates` diceva
    # "N candidates shown" SENZA denominatore, e quando il render dell'Elder ha
    # aggiunto la propria ("N of M") la figura ne leggeva due, la seconda delle
    # quali era proprio la forma che la nuova condanna (audit esterno, rilievo
    # 6). Tolto `shown`: il denominatore lo porta chi ce l'ha. L'intento del
    # controllo — «il testo DICE quanti ne mostra» — non cambia.
    check(len(tagliato) == 2 and "2 candidates" in txt,
          "il tetto taglia e il testo DICE quanti ne mostra")
    check(I.candidates(None)[0] == [] and isinstance(I.candidates(None)[1], str),
          "catalogo assente: lista vuota, nessuna eccezione")


# ══ [11] activity() ══════════════════════════════════════════════════════════
def t_activity():
    print("\n[11] `activity()` — i contatori dello strato B")

    vuoto = I.Inspector(staging=StagingFinto([]), orologio=lambda: ORA).inspect().activity()
    check(all(v == 0 for v in vuoto.values()),
          "niente da giudicare: tutti i contatori a zero (il cerchio non deve aprirsi)")

    pieno = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 30, 0)],
                          [guasto("deepseek", "deepseek-v4-pro", "500 server error")],
                          catene=[anello("queen", "deepseek", "deepseek-v4-pro")])]).activity()
    check(pieno["models_watched"] == 1 and pieno["calls_period"] == 30
          and pieno["verdicts_must"] == 1,
          "con un modello rotto i contatori sono veri e non a zero")
    check(set(vuoto) == set(pieno),
          "le chiavi sono le stesse nei due casi: nessun campo che compare solo "
          "quando c'e' qualcosa (chi legge non deve dedurre)")


# ══ [12] Le tre corsie ═══════════════════════════════════════════════════════
def t_corsie():
    print("\n[12] Le tre corsie non si mescolano — la proprieta' che regge tutto")

    # Se un consiglio potesse entrare in MUST, il Re dovrebbe rileggere anche
    # la lista obbligatoria — e a quel punto il rapporto non serve piu' a
    # niente. La proprieta' si prova su UNA riunione che contiene tutti i casi
    # insieme, non su ognuno da solo.
    rep = guarda([
        regno("k1", [
            riga("queen", "deepseek", "deepseek-v4-pro", 30, 1),        # rotto
            riga("hero", "openrouter", "qwen/qwen3.5-122b-a10b", 100, 85),  # degrada
            riga("monk", "mistral", "mistral-large-latest", 100, 100, ms=61000),  # lento
            riga("witch", "openrouter", "mistralai/mistral-nemo", 2, 1),  # campione minimo
            riga("scout", "openrouter", "old/legacy-7b", 50, 50),        # deprecato
        ], [guasto("deepseek", "deepseek-v4-pro", "empty response from model")],
            catene=[anello("queen", "deepseek", "deepseek-v4-pro"),
                    anello("hero", "openrouter", "qwen/qwen3.5-122b-a10b"),
                    anello("monk", "mistral", "mistral-large-latest"),
                    anello("witch", "openrouter", "mistralai/mistral-nemo"),
                    anello("scout", "openrouter", "old/legacy-7b")])])

    verdetti_must = {m.verdict for m in rep.must()}
    check(verdetti_must <= {I.V_REPLACE, I.V_PAY, I.V_FIX},
          f"in MUST vivono solo verdetti di FATTO — trovati: {sorted(verdetti_must) or '—'}")
    check(I.V_WATCH not in verdetti_must,
          "nessun WATCH e' mai MUST: 'degrada' e' un giudizio, non un fatto")
    check(all(m.severity != I.S_MUST for m in rep.models
              if m.verdict in (I.V_THIN, I.V_RETIRED, I.V_OK)),
          "campione insufficiente, ritirato e sano non possono essere MUST")

    # LA REGOLA PORTANTE: nessun modello viene ordinato in sostituzione per una
    # causa che non e' sua.
    colpevoli = [m.model for m in rep.models
                 if m.verdict == I.V_REPLACE and m.cause in I.CAUSE_NON_DEL_MODELLO]
    check(not colpevoli,
          f"nessun REPLACE causato da chiave/credito/governor nostro {colpevoli or ''}")

    # E ogni riga porta un motivo: un verdetto senza spiegazione e' un ordine.
    check(all(m.why.strip() for m in rep.models),
          "ogni riga ha un `why`: un verdetto senza motivo e' un ordine, non un'analisi")
    check(all(m.severity in (I.S_MUST, I.S_SHOULD, I.S_FYI) for m in rep.models),
          "nessuna riga fuori dalle tre corsie")

    # Il render mostra i MUST PRIMA dei consigli: chi legge deve incontrare i
    # fatti per primi.
    t = rep.render()
    check(t.index("MUST CHANGE") < t.index("SHOULD CONSIDER") < t.index("FOR INFORMATION"),
          "il testo presenta le corsie nell'ordine giusto")
    check("PROVIDER-LEVEL" not in t,
          "e non stampa una sezione provider quando non ci sono notizie di provider")



# ══ [13] Il delta fra due giri ═══════════════════════════════════════════════
def t_delta():
    print("\n[13] Il delta: un rapporto diventa un allarme solo se sa cosa e' cambiato")
    import tempfile, os as _os
    d = tempfile.mkdtemp(prefix="insp_stato_", dir=_TMP)
    stato = _os.path.join(d, "stato.json")

    def giro(docs):
        return I.Inspector(staging=StagingFinto(docs),
                           catalog_store=CatalogoFinto(CATALOGO),
                           orologio=lambda: ORA, state_path=stato).inspect()

    sano = riga("hero", "openrouter", "qwen/qwen3.5-122b-a10b", 100, 100)
    rotto = riga("queen", "deepseek", "deepseek-v4-pro", 40, 1)
    g_rotto = [guasto("deepseek", "deepseek-v4-pro", "empty response from model")]
    cat = [anello("hero", "openrouter", "qwen/qwen3.5-122b-a10b"),
           anello("queen", "deepseek", "deepseek-v4-pro")]

    # GIRO 1 — nessun termine di paragone: il delta TACE invece di gridare
    # "tutto nuovo", che sarebbe vero e inutile.
    uno = giro([regno("k1", [sano], catene=cat)])
    check(uno.ha_stato is False and not uno.novita(),
          "primo giro: nessun delta, e il rapporto lo dichiara (`ha_stato`)")
    check("SINCE THE PREVIOUS RUN" not in uno.render(),
          "...e il testo non stampa un blocco delta che non ha")

    # GIRO 2 — arriva un modello rotto: NOVITA'.
    due = giro([regno("k1", [sano, rotto], g_rotto, catene=cat)])
    check(due.ha_stato and [m.model for m in due.novita()] == ["deepseek-v4-pro"],
          "secondo giro: il modello rotto e' l'unica novita'")
    check(trova(due, "qwen/qwen3.5-122b-a10b").stato == I.S_ANCORA,
          "il modello sano resta STILL, non ricompare come nuovo")
    check("[NEW]" in due.render(), "e la riga MUST porta l'etichetta [NEW]")

    # GIRO 3 — identico: NIENTE di nuovo. E' la condizione che rende un allarme
    # leggibile: se suona sempre, non suona.
    tre = giro([regno("k1", [sano, rotto], g_rotto, catene=cat)])
    check(not tre.novita() and not tre.risolti() and not tre.muti,
          "terzo giro identico: nessuna novita'")
    m = trova(tre, "deepseek-v4-pro")
    check(m.stato == I.S_ANCORA and m.giri == 2,
          f"il problema conta i giri invece di ripresentarsi come nuovo (giri={m.giri})")
    check("STILL" in tre.render(),
          "il testo dice da quanto dura invece di tacere o di gridare")
    check(tre.niente_di_nuovo() is True,
          "`niente_di_nuovo()` e' vero: un cron puo' stare zitto")

    # GIRO 4 — LA PROVA CHE VALE PIU' DI TUTTE: il modello rotto SPARISCE dai
    # dati. Non e' guarito: un modello che fallisce abbastanza smette di essere
    # chiamato, quindi il silenzio e' il sintomo ATTESO del guasto grave.
    quattro = giro([regno("k1", [sano], catene=[cat[0]])])
    check(not quattro.risolti(),
          "un problema sparito dai dati NON viene archiviato come risolto")
    check([s.model for s in quattro.muti] == ["deepseek-v4-pro"],
          "...viene dichiarato MUTO, che e' una domanda e non un esito")
    check("SILENT" in quattro.render() and "stopped being called" in quattro.render(),
          "e il testo pone la domanda: tolto apposta, o non lo chiama piu' nessuno?")

    # GIRO 5 — il controcampo: torna nei dati, e stavolta funziona. QUESTO e'
    # risolto.
    cinque = giro([regno("k1", [sano, riga("queen", "deepseek", "deepseek-v4-pro", 40, 40)],
                         catene=cat)])
    check([m.model for m in cinque.risolti()] == ["deepseek-v4-pro"],
          "torna nei dati con numeri sani: ORA e' risolto (il controcampo)")
    check("RESOLVED" in cinque.render(), "e il testo lo dice")

    # LE MANIGLIE NON SONO IDENTITA'. Se lo fossero, un modello sparito farebbe
    # scalare tutte quelle sotto e ogni riga risulterebbe "cambiata": un
    # allarme di massa da un fatto solo.
    check(all(m.stato != I.S_CAMBIATO or m.verdetto_prima for m in cinque.models),
          "nessuna riga risulta 'cambiata' senza un verdetto precedente vero")

    # LA FEDINA — su una sequenza sua, perche' qui l'ordine dei giri E' la prova.
    # Se lo stato dimenticasse i muti, UN GIRO DI SILENZIO azzererebbe la storia
    # di un modello: "rotto da sei giri" tornerebbe "rotto da adesso" a ogni
    # intermittenza, e un modello che va e viene non risulterebbe mai un problema
    # cronico. Rotto -> muto -> rotto, senza guarigioni in mezzo.
    stato2 = _os.path.join(d, "fedina.json")

    def giro2(docs):
        return I.Inspector(staging=StagingFinto(docs),
                           catalog_store=CatalogoFinto(CATALOGO),
                           orologio=lambda: ORA, state_path=stato2).inspect()

    giro2([regno("k1", [sano, rotto], g_rotto, catene=cat)])          # A: rotto
    b = giro2([regno("k1", [sano], catene=[cat[0]])])                 # B: muto
    check(len(b.muti) == 1 and b.muti[0].giri_muto == 1, "B: muto da un giro")
    c = giro2([regno("k1", [sano, rotto], g_rotto, catene=cat)])      # C: rotto di nuovo
    r = trova(c, "deepseek-v4-pro")
    check(r.verdetto_prima == I.V_REPLACE and r.stato == I.S_CAMBIATO,
          "C: tornato dopo il silenzio, porta con se' il verdetto di prima — "
          "un giro di silenzio NON ripulisce la fedina")
    check(r in c.novita(),
          "...e la ricomparsa e' una notizia: sta fra le novita', non fra gli 'ancora'")

    # Un muto che resta muto invecchia e viene DIMENTICATO a un tetto dichiarato,
    # invece di restare in memoria per sempre.
    for _ in range(I.MUTI_MAX_GIRI + 2):
        ultimo = giro2([regno("k1", [sano], catene=[cat[0]])])
    check(not ultimo.muti,
          f"dopo {I.MUTI_MAX_GIRI} giri di silenzio il problema si dimentica "
          f"(tetto dichiarato, non memoria infinita)")

    # Stato illeggibile: si degrada a primo giro, non si perde il rapporto.
    open(stato, "w").write("{ non json")
    rotto_stato = giro([regno("k1", [sano], catene=cat)])
    check(rotto_stato.models and rotto_stato.ha_stato is False,
          "stato corrotto: si perde il delta, non il rapporto")

    senza = I.Inspector(staging=StagingFinto([regno("k1", [sano])]),
                        orologio=lambda: ORA).inspect()
    check(senza.ha_stato is False and not senza.novita(),
          "Inspector senza `state_path`: nessun delta finto pieno di NEW")


# ══ [14] Il risolutore ═══════════════════════════════════════════════════════
def t_risolutore():
    print("\n[14] Il risolutore: l'ultima mano su un nome di modello e' Python")

    rep = guarda([regno("k1", [
        riga("queen", "deepseek", "deepseek-v4-pro", 40, 1),
        riga("hero", "openrouter", "qwen/qwen3.5-122b-a10b", 100, 100),
    ], [guasto("deepseek", "deepseek-v4-pro", "empty response from model")],
        catene=[anello("queen", "deepseek", "deepseek-v4-pro"),
                anello("hero", "openrouter", "qwen/qwen3.5-122b-a10b")])])
    cand, _ = I.candidates(CATALOGO)
    rotto = trova(rep, "deepseek-v4-pro")
    sano = trova(rep, "qwen/qwen3.5-122b-a10b")
    nemo = [c for c in cand if c["model_id"] == "mistralai/mistral-nemo"][0]

    ordini = I.resolve_orders(rep, cand, [(rotto.handle, nemo["handle"])])
    check(len(ordini) == 1 and ordini[0].ok,
          "una coppia (modello, candidato) valida produce una riga verificata")
    o = ordini[0]
    check(o.env_file == ".env.k1models" and o.slot == "QUEEN_MODEL_1"
          and o.a == "mistralai/mistral-nemo" and o.provider == "openrouter",
          f"e la riga nomina file, slot e sostituto esatti ({o.env_file} · {o.slot})")
    check(o.lane == I.S_MUST, "la corsia viene dal VERDETTO dell'Inspector, non dall'Oracolo")

    # I QUATTRO RIFIUTI. Sono la ragione per cui il risolutore esiste.
    brutti = I.resolve_orders(rep, cand, [
        ("M99", nemo["handle"]),                       # maniglia modello inesistente
        (rotto.handle, "C99"),                         # candidato inesistente
        (rotto.handle, "deepseek-v4-pro"),             # un NOME al posto di un ref
        (sano.handle, nemo["handle"]),                 # modello sano: legittimo, ma consiglio
    ])
    check(not brutti[0].ok and "no model carries" in brutti[0].reason,
          "una maniglia di modello inventata si rifiuta")
    check(not brutti[1].ok and "no candidate carries" in brutti[1].reason,
          "un candidato inventato si rifiuta")
    check(not brutti[2].ok,
          "un NOME al posto di un ref si rifiuta: nessun nome allucinato puo' passare")
    check(brutti[3].ok and brutti[3].lane == "ADVISORY",
          "un cambio su un modello SANO passa, ma come ADVISORY: mai fra gli obblighi")

    # LA CHIAVE ENV NON SI INDOVINA MAI.
    senza = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 40, 1)],
                          [guasto("deepseek", "deepseek-v4-pro", "empty response")])])
    r2 = trova(senza, "deepseek-v4-pro")
    o2 = I.resolve_orders(senza, cand, [(r2.handle, nemo["handle"])])[0]
    check(not o2.ok and "does not declare which env slot" in o2.reason,
          "regno senza catene: l'ordine resta IRRISOLTO invece di inventare una chiave")

    # Un modello che tiene DUE righe env produce DUE righe: correggerne una
    # sola lascerebbe l'altra a puntare al rotto.
    doppio = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 40, 1)],
                           [guasto("deepseek", "deepseek-v4-pro", "empty response")],
                           catene=[anello("queen", "deepseek", "deepseek-v4-pro"),
                                   dict(anello("hero", "deepseek", "deepseek-v4-pro"),
                                        slot="HERO_MODEL_2")])])
    d = trova(doppio, "deepseek-v4-pro")
    righe = I.resolve_orders(doppio, cand, [(d.handle, nemo["handle"])])
    check(len(righe) == 2 and {r.slot for r in righe} == {"QUEEN_MODEL_1", "HERO_MODEL_2"},
          "un modello su due righe env ne produce DUE: mezzo lavoro e' peggio di nessuno")

    # Il testo consegnato a claude-code mostra le rifiutate INSIEME alle buone.
    testo = I.render_orders(ordini + brutti)
    check("REJECTED" in testo and "no model carries" in testo,
          "il file per claude-code dichiara anche cio' che e' caduto, e perche'")
    check(testo.index("MUST") < testo.index("REJECTED"),
          "gli obblighi prima, i rifiuti in fondo")
    check("No orders" in I.render_orders([]),
          "nessun ordine: lo dice, invece di consegnare un file vuoto")



# ══ [15] La finestra delle cause ═════════════════════════════════════════════
def t_finestra_cause():
    print("\n[15] Una causa debole NON ribalta un verdetto")

    # IL CASO REALE, ed e' il difetto di fondo del lato produttore:
    # `recent_failures(limit=20)` prende venti righe PER REGNO. Un modello che
    # fallisce 200 volte se le prende tutte, e un `402` finito li' per caso
    # basterebbe a trasformare "va cambiato" in "paga e basta" — il modello
    # rotto resterebbe in catena con una scusa.
    misti = ([guasto("deepseek", "deepseek-v4-pro", "402 insufficient balance")]
             + [guasto("deepseek", "deepseek-v4-pro", "read operation timed out")] * 9)
    debole = trova(guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 60, 5)],
                                 misti, catene=[anello("queen", "deepseek", "deepseek-v4-pro")])]),
                   "deepseek-v4-pro")
    check(debole.verdict != I.V_PAY,
          "un 402 su dieci fallimenti NON rende il modello innocente")
    check(debole.verdict == I.V_REPLACE and debole.severity == I.S_MUST,
          "...il verdetto resta REPLACE: la causa debole si scrive, non decide")

    # CONTROCAMPO: quando il credito e' davvero la causa, il ramo scatta.
    forte = trova(guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 60, 5)],
                                [guasto("deepseek", "deepseek-v4-pro",
                                        "402 insufficient balance")] * 9,
                                catene=[anello("queen", "deepseek", "deepseek-v4-pro")])]),
                 "deepseek-v4-pro")
    check(forte.verdict == I.V_PAY,
          "nove su nove: il credito decide davvero (il controcampo)")

    # Stessa soglia sull'accorpamento di provider, che e' l'affermazione piu'
    # larga del file: dichiara innocenti TUTTI i modelli di un provider.
    sparso = guarda([regno("princess", [
        riga("pet", "openrouter", "mistralai/mistral-nemo", 30, 0),
        riga("princess", "openrouter", "qwen/qwen3.5-122b-a10b", 30, 0),
    ], [guasto("openrouter", "mistralai/mistral-nemo", "401 unauthorized")]
        + [guasto("openrouter", "mistralai/mistral-nemo", "500 server error")] * 4
        + [guasto("openrouter", "qwen/qwen3.5-122b-a10b", "401 unauthorized")]
        + [guasto("openrouter", "qwen/qwen3.5-122b-a10b", "500 server error")] * 4)])
    check(not sparso.providers,
          "un 401 sparso fra molti 5xx non dichiara bloccato un intero provider")

    # LA COPERTURA. Venti righe su duecento fallimenti sono il 10%: si dichiara.
    magro = trova(guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 220, 20)],
                                [guasto("deepseek", "deepseek-v4-pro", "500 server error")] * 20,
                                catene=[anello("queen", "deepseek", "deepseek-v4-pro")])]),
                  "deepseek-v4-pro")
    check(magro.campione < 0.25 and "too thin" in magro.why,
          f"campione al {magro.campione:.0%}: il verdetto lo DICE invece di fingere sicurezza")

    # E la frase si dice una volta anche in cima, o "unknown" verrebbe letto
    # come "guasto inspiegabile" invece che "non abbiamo guardato".
    testo = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 30, 0)])]).render()
    check("not from the whole period" in testo,
          "il rapporto dichiara la finestra: 'unknown' non significa inspiegabile")

    # ── LA STRADA BUONA: cause AGGREGATE su tutto il periodo ────────────
    # Stessi 200 fallimenti, ma contati invece che campionati.
    doc = regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 220, 20)],
                catene=[anello("queen", "deepseek", "deepseek-v4-pro")])
    doc["payload"]["failure_causes"] = [{
        "provider": "deepseek", "model": "deepseek-v4-pro", "failures": 200,
        "samples": [{"error": "empty response from model", "n": 180},
                    {"error": "500 server error", "n": 20}]}]
    pieno = guarda([doc])
    m = trova(pieno, "deepseek-v4-pro")
    check(m.campione == 1.0 and m.quota == 0.9 and m.cause == I.CAUSA_INUSABILE,
          f"con `failure_causes` la causa poggia su TUTTI i fallimenti "
          f"(campione {m.campione:.0%}, quota {m.quota:.0%})")
    check("too thin" not in m.why and "mixed" not in m.why,
          "...e sparisce l'avvertenza sulla debolezza, perche' non c'e' piu'")
    nota = [r for r in pieno.realms if r.kingdom == "k1"][0]
    check(nota.cause_aggregate and "not from the whole period" not in pieno.render(),
          "il regno che le manda non viene piu' avvisato del limite delle 20 righe")



# ══ [16] Il tier gratuito ════════════════════════════════════════════════════
def t_gratis():
    print("\n[16] Un free che esaurisce la quota non e' un modello rotto")

    # I free sono quelli che falliscono di piu', e per disegno: la quota
    # giornaliera finisce. Se ogni esaurimento diventasse un obbligo, la lista
    # dei MUST si riempirebbe di modelli sani e si smetterebbe di leggerla.
    LIBERO = "google/gemma-4-31b-it:free"
    CAT_FREE = {"ts": ORA - 3600, "catalog": list(CATALOGO["catalog"])
                + [modello("openrouter", LIBERO, pin=0.0, pout=0.0)]}
    catene = [dict(anello("kid", "openrouter", LIBERO), tier="free")]
    quota = trova(guarda([regno("k2", [riga("kid", "openrouter", LIBERO, 50, 20)],
                                [guasto("openrouter", LIBERO,
                                        "429 rate limit exceeded")] * 25,
                                catene=catene)], catalogo=CAT_FREE), LIBERO)
    check(quota.gratis, "il tier lo dichiara la CATENA del regno, non il listino")
    check(quota.verdict == I.V_WATCH and quota.severity != I.S_MUST,
          "quota finita su un free: WATCH, non un obbligo")
    check("as designed" in quota.why and "unreliable by construction" in quota.why,
          "...e il motivo dice entrambe le cose: funziona come previsto, E lo slot "
          "che ci si appoggia e' inaffidabile per costruzione")

    # ⚠ IL CONTROCAMPO CHE CONTA: l'indulgenza vale SOLO per il limite. Un free
    # che risponde vuoto e' rotto come qualunque altro — altrimenti bastasse
    # essere gratis per non essere mai sostituito.
    vuoto = trova(guarda([regno("k2", [riga("kid", "openrouter", LIBERO, 50, 5)],
                                [guasto("openrouter", LIBERO,
                                        "empty response from model")] * 25,
                                catene=catene)], catalogo=CAT_FREE), LIBERO)
    check(vuoto.severity == I.S_MUST and vuoto.verdict == I.V_REPLACE,
          "un free che risponde vuoto resta MUST: gratis non e' un salvacondotto")
    check("FREE-tier" in vuoto.why,
          "...ma il motivo ricorda che e' un free, che scade e cambia senza avviso")

    # Un free identico ma con la stessa causa e un regno che NON dichiara il
    # tier: si ricade sul listino (prezzo 0/0 o suffisso ':free').
    dal_listino = trova(guarda([regno("k2", [riga("kid", "openrouter",
                                                 "old/legacy-7b", 50, 20)],
                                     [guasto("openrouter", "old/legacy-7b",
                                             "429 rate limit")] * 25)],
                               catalogo={"ts": ORA, "catalog": [
                                   modello("openrouter", "old/legacy-7b", pin=0.0, pout=0.0)]}),
                        "old/legacy-7b")
    check(dal_listino.gratis,
          "senza catene, prezzo 0/0 nel listino basta a dedurre il tier gratuito")

    # ⚠ L'ORDINE, trovato dal banco su una mia svista: «sparito dal catalogo»
    # BATTE «quota finita». Un free RITIRATO e' ritirato — e i free spariscono
    # spesso, e' la loro caratteristica. Se l'indulgenza sulla quota vincesse,
    # un free tolto dal listino resterebbe in catena a fallire per sempre
    # etichettato "funziona come previsto".
    ritirato = trova(guarda([regno("k2", [riga("kid", "openrouter", LIBERO, 50, 20)],
                                  [guasto("openrouter", LIBERO, "429 rate limit")] * 25,
                                  catene=catene)]), LIBERO)     # catalogo SENZA il free
    check(ritirato.verdict == I.V_REPLACE and ritirato.severity == I.S_MUST,
          "un free sparito dal catalogo resta MUST: 'sparito' batte 'quota finita'")



# ══ [17] Le stringhe VERE dei provider ═══════════════════════════════════════
def t_stringhe_vere():
    print("\n[17] Le stringhe d'errore documentate, provider per provider")

    # Non sono piu' ipotesi: vengono dalla documentazione dei provider. Il banco
    # le congela — se qualcuno tocca una regex, qui si vede subito QUALE caso
    # reale ha rotto, invece di un test astratto che dice solo "non combacia".
    casi = [
        ("openai",     "429 insufficient_quota",                  I.CAUSA_CREDITO),
        ("anthropic",  "402 billing_error",                       I.CAUSA_CREDITO),
        ("deepseek",   "402 Insufficient Balance",                I.CAUSA_CREDITO),
        ("openrouter", "402 insufficient credits",                I.CAUSA_CREDITO),
        ("cohere",     "429 trial token rate limit exceeded",     I.CAUSA_CREDITO),
        ("openai",     "404 model_not_found",                     I.CAUSA_SPARITO),
        ("anthropic",  "404 not_found_error",                     I.CAUSA_SPARITO),
        ("mistral",    "400 unknown_model param=model",           I.CAUSA_SPARITO),
        ("cohere",     "404 model 'command-r-plus' not found",    I.CAUSA_SPARITO),
        ("gemini",     "403 PERMISSION_DENIED",                   I.CAUSA_AUTH),
        ("gemini",     "400 FAILED_PRECONDITION",                 I.CAUSA_ALTROVE),
        ("groq",       "498 Flex Tier Capacity Exceeded",         I.CAUSA_CAPACITA),
        ("generico",   "429 rate limit exceeded, retry in 20s",   I.CAUSA_LIMITE),
    ]
    for prov, testo, atteso in casi:
        got = I.classifica(testo)
        check(got == atteso, f"{prov:<11} {testo[:42]:<44} -> {atteso}"
                             + ("" if got == atteso else f"  (dato: {got})"))

    # ⚠ IL RIBALTONE. Cohere annuncia il credito esaurito con una frase che DICE
    # "rate limit". Prima finiva in `rate_limit` -> WATCH: una chiave di prova
    # esaurita diventava un'inezia da tenere d'occhio invece di una cosa da
    # cambiare. La corsa fra le due regole e' la prova, non la classificazione.
    check(I.classifica("trial token rate limit exceeded") == I.CAUSA_CREDITO
          and I.classifica("rate limit exceeded") == I.CAUSA_LIMITE,
          "la frase Cohere batte la regola del rate limit; quella generica no")

    # NON DA QUI: e' un verdetto di sostituzione, non di configurazione. Se
    # finisse in `auth` il modello sarebbe dichiarato innocente e resterebbe in
    # catena — da dove giriamo non funzionera' mai.
    geo = trova(guarda([regno("k1", [riga("kid", "google", "gemini-3-pro", 40, 0)],
                              [guasto("google", "gemini-3-pro",
                                      "400 FAILED_PRECONDITION: user location is not supported")] * 20,
                              catene=[anello("kid", "google", "gemini-3-pro")])]),
                "gemini-3-pro")
    check(geo.verdict == I.V_REPLACE and geo.severity == I.S_MUST,
          "geo-blocking: REPLACE/MUST, non FIX_CONFIG")
    check("not to our region" in geo.why and "waiting" in geo.why,
          "...e il motivo dice che aspettare non e' una strategia")

    # IL FREE RITIRATO SENZA PREAVVISO. Documentato: OpenRouter li toglie e a
    # runtime esce 502 o 404. Il 404 lo prende `gone`; il 502 cadrebbe in
    # "disservizio temporaneo" e il free resterebbe li' a fallire per sempre.
    LIB = "nvidia/nemotron-3-nano:free"
    catf = {"ts": ORA - 3600, "catalog": list(CATALOGO["catalog"])
            + [modello("openrouter", LIB, pin=0.0, pout=0.0)]}
    cat = [dict(anello("kid", "openrouter", LIB), tier="free")]
    tolto = trova(guarda([regno("k2", [riga("kid", "openrouter", LIB, 40, 4)],
                                [guasto("openrouter", LIB, "502 Bad Gateway")] * 20,
                                catene=cat)], catalogo=catf), LIB)
    check(tolto.verdict == I.V_REPLACE and tolto.severity == I.S_MUST,
          "free + 502 costanti: si legge come RITIRO, non come disservizio")
    check("withdrawal, not an outage" in tolto.why, "...e il motivo lo dice")

    # CONTROCAMPO: un free con qualche 502 e il resto sano E' un disservizio.
    # Senza questo, ogni singhiozzo di rete condannerebbe tutti i free.
    ok = trova(guarda([regno("k2", [riga("kid", "openrouter", LIB, 100, 92)],
                             [guasto("openrouter", LIB, "502 Bad Gateway")] * 8,
                             catene=cat)], catalogo=catf), LIB)
    check(ok.severity != I.S_MUST,
          "un free al 92% con qualche 502 resta un disservizio, non un ritiro")

    # Il debito residuo e' UNO, ed e' dichiarato.
    resta = I.regole_da_verificare()
    check(len(resta) == 1 and resta[0].causa == I.CAUSA_INUSABILE,
          f"una sola regola resta ipotesi ({[r.causa for r in resta]}): nessun "
          f"provider documenta la risposta inutilizzabile, perche' per loro non "
          f"e' un errore — si chiude su un log vero")


# ══ [18] I motivi di rimozione ═══════════════════════════════════════════════
def t_rimozione():
    print("\n[18] Il motivo di RIMOZIONE non e' la causa del fallimento")

    # LA COLONNA CHE VALE PIU' DEL CODICE. §58: il credito e' il saldo
    # dell'ACCOUNT, quindi proporre un altro modello dello stesso provider non
    # serve — esclude il provider. Un modello sparito esclude se stesso e basta.
    # Scambiare le due righe non da' errore: da' una lista nera che cancella un
    # provider sano, o che ripropone il modello appena tolto.
    check(I.esclusione(I.RIM_CREDITO) == I.ESCLUDE_PROVIDER,
          "CREDIT_EXHAUSTED mette in lista nera il PROVIDER: e' il saldo, non il modello")
    check(I.esclusione(I.RIM_SPARITO) == I.ESCLUDE_MODELLO,
          "...MODEL_GONE solo il modello — il provider sta benissimo (il controcampo)")
    check(I.esclusione("INVENTATO") == "" and I.esclusione(I.RIM_NESSUNA) == "",
          "un codice che nessuno ha dichiarato non esclude niente: la lista nera "
          "non cresce da sola su stringhe non garantite")

    cat = [anello("queen", "deepseek", "deepseek-v4-pro")]

    # ── IL CODICE NON SI DEDUCE DA (verdetto, causa) ────────────────────────
    # E' la ragione per cui lo scrive ogni ramo di `_decidi` invece di una
    # mappa a valle. Questi due modelli hanno lo STESSO verdetto e la STESSA
    # severita': un dedurre a posteriori non saprebbe distinguerli.
    sparito = trova(guarda([regno("k1", [riga("monk", "openrouter", "fantasma/sparito", 30, 0)],
                                  [guasto("openrouter", "fantasma/sparito", "404 model not found")],
                                  catene=[anello("monk", "openrouter", "fantasma/sparito")])]),
                    "fantasma/sparito")
    rotto = trova(guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 10, 7)],
                                catene=cat,
                                breaker={"deepseek-v4-pro": {"fails": 5, "open": True,
                                                             "cooldown_left_s": 90.0}})]),
                  "deepseek-v4-pro")
    check(sparito.verdict == rotto.verdict == I.V_REPLACE
          and sparito.severity == rotto.severity == I.S_MUST,
          "due modelli con lo stesso verdetto e la stessa severita'...")
    check(sparito.removal == I.RIM_SPARITO and rotto.removal == I.RIM_QUALITA,
          f"...escono con codici DIVERSI ({sparito.removal} / {rotto.removal}): "
          f"il motivo non e' deducibile dal verdetto, e per questo lo scrive il ramo")

    # ── IL CREDITO, e il caso che sarebbe rimasto muto ──────────────────────
    soldi = "402 Insufficient Balance"
    uno = trova(guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 20, 0)],
                              [guasto("deepseek", "deepseek-v4-pro", soldi)], catene=cat)]),
                "deepseek-v4-pro")
    check(uno.verdict == I.V_PAY and uno.removal == I.RIM_CREDITO,
          "un modello solo a saldo zero: PAY_OR_REPLACE, codice CREDIT_EXHAUSTED")

    # IL RAMO CHE CONTA. Due o piu' modelli dello stesso provider non passano
    # MAI da `_decidi` — `_verdetto` lo salta su BLOCKED. Senza la riga in
    # `_verdetti_di_provider`, il codice mancherebbe proprio quando il guasto
    # e' piu' grande: uno lo prende, cinque no.
    gruppo = guarda([regno("k1", [
        riga("queen", "deepseek", "deepseek-v4-pro", 20, 0),
        riga("hero", "deepseek", "deepseek-chat", 15, 0),
    ], [guasto("deepseek", "deepseek-v4-pro", soldi),
        guasto("deepseek", "deepseek-chat", soldi)])])
    check(all(m.verdict == I.V_BLOCKED for m in gruppo.models),
          "due modelli sullo stesso account: PROVIDER_BLOCKED, come prima")
    check(all(m.removal == I.RIM_CREDITO for m in gruppo.models),
          "...e il codice c'e' LO STESSO: il ramo saltato non lo perde")

    # CONTROCAMPO, e distingue dove il verdetto non distingue: `auth` produce
    # lo stesso PROVIDER_BLOCKED, ma la chiave si aggiusta e il modello resta.
    chiave = guarda([regno("k1", [
        riga("queen", "deepseek", "deepseek-v4-pro", 20, 0),
        riga("hero", "deepseek", "deepseek-chat", 15, 0),
    ], [guasto("deepseek", "deepseek-v4-pro", "401 Unauthorized: invalid api key"),
        guasto("deepseek", "deepseek-chat", "401 Unauthorized: invalid api key")])])
    check(all(m.verdict == I.V_BLOCKED for m in chiave.models),
          "una chiave morta da' lo STESSO verdetto del credito...")
    check(all(m.removal == I.RIM_NESSUNA for m in chiave.models),
          "...e nessun codice: aggiustare una chiave non e' togliere un modello")

    # ── IL RITIRO ANNUNCIATO: un codice su una riga che NON e' un obbligo ───
    # `old/legacy-7b` e' `deprecated` in catalogo e per il resto sano. Il
    # codice c'e' perche' la fine e' scritta; la corsia resta SHOULD perche'
    # oggi funziona. Sono due cose separate, e l'`Ordine` chiarisce quale
    # vale: la lista nera si fa dagli ordini APPLICATI, non dai verdetti.
    dep = trova(guarda([regno("k1", [riga("scout", "openrouter", "old/legacy-7b", 40, 40)],
                              catene=[anello("scout", "openrouter", "old/legacy-7b")])]),
                "old/legacy-7b")
    check(dep.removal == I.RIM_RITIRATO and dep.severity == I.S_SHOULD,
          "ritiro annunciato: DEPRECATED su una riga SHOULD — ha una data, non e' morto")
    sano = trova(guarda([regno("k1", [riga("hero", "openrouter", "mistralai/mistral-nemo", 40, 40)],
                              catene=[anello("hero", "openrouter", "mistralai/mistral-nemo")])]),
                 "mistralai/mistral-nemo")
    check(sano.removal == I.RIM_NESSUNA,
          "...e un modello sano non porta nessun codice (il controcampo)")

    # ── NON DA QUI: esiste, funziona, e non passera' mai ────────────────────
    geo = trova(guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 20, 0)],
                              [guasto("deepseek", "deepseek-v4-pro",
                                      "400 FAILED_PRECONDITION: location is not supported")],
                              catene=cat)]), "deepseek-v4-pro")
    check(geo.removal == I.RIM_NON_QUI,
          "geo-blocking: UNAVAILABLE_HERE, che non e' ne' sparito ne' rotto")

    # ── IL CODICE ARRIVA FINO AL FILE CHE LEGGE claude-code ────────────────
    rep = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 20, 0)],
                        [guasto("deepseek", "deepseek-v4-pro", soldi)], catene=cat)])
    cand, _ = I.candidates(CATALOGO)
    m = trova(rep, "deepseek-v4-pro")
    nemo = [c for c in cand if c["model_id"] == "mistralai/mistral-nemo"][0]
    ordini = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])])
    check(ordini[0].removal == I.RIM_CREDITO,
          "la riga d'ordine porta il codice del verdetto da cui nasce")
    testo = I.render_orders(ordini)
    check("removal: CREDIT_EXHAUSTED" in testo,
          "...e il file per claude-code lo stampa su una riga sua, presa con un grep")
    check("blacklists the provider" in testo,
          "...con COSA esclude accanto: la riga da sola non basta a fare la lista nera")

    # I RIFIUTI NON SONO RIMOZIONI. Dicono perche' non si e' potuta scrivere la
    # RIGA, non perche' il modello sia uscito: due domande diverse, e il campo
    # vuoto qui e' una risposta, non una dimenticanza.
    rifiutati = I.resolve_orders(rep, cand, [("M99", nemo["handle"])])
    check(not rifiutati[0].ok and rifiutati[0].removal == I.RIM_NESSUNA,
          "una riga RIFIUTATA non porta codice: il rifiuto non e' una rimozione")

    # ── NESSUN CODICE SCRITTO A MANO ────────────────────────────────────────
    # Il difetto che la 119 esiste per chiudere non era l'assenza dei codici:
    # era che vivevano come STRINGHE, in prosa e in un json, dove un refuso non
    # da' errore — da' una lista nera che non combacia mai e non lo dice. Un
    # `m.removal = "CREDIT_EXHAUSTD"` passerebbe ogni prova di comportamento
    # qui sopra: il modello uscirebbe, la riga si scriverebbe, e solo la
    # rilettura sei mesi dopo mostrerebbe che quel modello non e' mai finito in
    # lista nera. Quindi il codice non lo prova: si guarda il SORGENTE.
    src = open(I.__file__, encoding="utf-8").read()
    import re as _re
    a_mano = _re.findall(r"\.removal\s*=\s*[\"']", src)
    check(not a_mano,
          f"nessun `removal` assegnato con una stringa nuda ({len(a_mano)} trovati): "
          f"si passa sempre da una costante `RIM_*`, o il refuso non da' errore")
    rami = _re.findall(r"m\.removal\s*=\s*(?:RIM_\w+|\w+ if .+? else RIM_\w+)", src)
    rami += _re.findall(r"m\.verdict, m\.severity, m\.removal = [^\n]*", src)
    check(len(rami) >= 16,
          f"ogni ramo che decide un verdetto decide anche il codice ({len(rami)} punti): "
          f"nessuno lasciato al valore di partenza, dove non si distinguerebbe "
          f"«non e' una rimozione» da «non ci ha pensato nessuno»")

    # ── IL DEBITO DICHIARATO, gemello di `regole_da_verificare()` ───────────
    fuori = I.motivi_non_scritti_qui()
    check(len(fuori) == 1 and fuori[0].codice == I.RIM_POLITICA,
          f"un solo codice non nasce qui ({[m.codice for m in fuori]}): POLICY_FREE "
          f"e' una scelta del cerchio (§57), e un insieme fatto solo dei verdetti "
          f"dell'Inspector non sarebbe un insieme chiuso")
    check(all(m.removal in I.MOTIVI_RIMOZIONE or m.removal == I.RIM_NESSUNA
              for m in gruppo.models + rep.models),
          "nessun verdetto porta un codice fuori dall'insieme")


# ══ [19] Blocco 2 della 118: il regno dichiara i provider che raggiunge ══════
def t_raggiungibili():
    print("\n[19] I provider raggiungibili li dichiara il REGNO, e sono tre stati")

    cat = [anello("queen", "deepseek", "deepseek-v4-pro")]

    # TRE STATI, NON DUE. E' l'intero motivo per cui il campo e' `Optional` e
    # non una lista: «non l'ho dichiarato» e «non raggiungo nessuno» sono
    # risposte a domande diverse, e un default `[]` le avrebbe schiacciate in
    # una — facendo leggere il regno che TACE come il regno SENZA CHIAVI.
    muto = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 9, 0)], catene=cat)])
    check(muto.realms[0].reachable_providers is None,
          "un regno che non lo dichiara resta None: e' un buco, non un insieme vuoto")
    def riga_regno(rep):
        # La riga del regno, non tutto il rapporto: `"MISSING: reachable"` in
        # un `render()` intero passerebbe anche se il campo comparisse in una
        # riga di un ALTRO regno. E `MISSING:` elenca piu' nomi separati da
        # virgola, quindi si cerca dentro la riga, non subito dopo i due punti.
        return [l for l in rep.render().splitlines() if l.strip().startswith("k1")][0]

    r_muto = riga_regno(muto)
    check("MISSING:" in r_muto and "reachable_providers" in r_muto,
          f"...e il rapporto lo DICHIARA fra i mancanti, invece di tacerlo ({r_muto.strip()[-58:]})")

    def con(valore):
        r = regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 9, 0)], catene=cat)
        r["payload"]["reachable_providers"] = valore
        return guarda([r])

    vuoto = con([])
    check(vuoto.realms[0].reachable_providers == [],
          "una lista VUOTA sopravvive come lista vuota: e' un fatto, non un'assenza")
    check("reachable_providers" not in riga_regno(vuoto),
          "...e non finisce fra i mancanti: e' stata letta")
    check("reach no provider" in vuoto.render(),
          "...e il rapporto lo dice a parole, perche' un regno che non raggiunge "
          "nessuno non puo' proporre niente e chi legge deve saperlo")

    pieni = con(["openrouter", "deepseek", "openrouter", " ", "mistral"])
    check(pieni.realms[0].reachable_providers == ["deepseek", "mistral", "openrouter"],
          "l'insieme arriva ordinato, senza doppioni e senza righe vuote")
    check("reachable: deepseek, mistral, openrouter" in pieni.render(),
          "...e SI STAMPA: e' l'unico posto dove un umano lo vede cambiare fra "
          "un giro e l'altro (un campo che nessuno legge sarebbe la 118 rifatta)")

    # CONTROCAMPO SUL TIPO: la busta arriva da un altro processo via JSON, e un
    # tipo inatteso deve valere «non dichiarato» — mai un insieme mezzo letto,
    # su cui poi un cancello deciderebbe.
    for sbagliato in ("openrouter", {"a": 1}, 7):
        check(con(sbagliato).realms[0].reachable_providers is None,
              f"un {type(sbagliato).__name__} al posto della lista vale «non dichiarato»")

    # NON E' `chains()`, ed e' la distinzione per cui il campo esiste: su cio'
    # che e' gia' cablato l'Elder potrebbe solo rimescolare.
    piu_largo = con(["deepseek", "openrouter", "mistral"])
    cablati = {c["provider"] for c in cat}
    check(set(piu_largo.realms[0].reachable_providers) > cablati,
          f"raggiungibile e' piu' grande di cablato ({cablati} -> "
          f"{set(piu_largo.realms[0].reachable_providers)}): la differenza e' lo "
          f"spazio in cui una riunione recruit puo' proporre qualcosa")


# ══ [20] Il cancello dei provider (voce 118, blocco 3) ══════════════════════
def t_cancello_provider():
    print("\n[20] providers_effettivi, e i due posti dove il cancello lavora "
          "davvero: candidates() e resolve_orders()")

    cat_k1 = [anello("queen", "deepseek", "deepseek-v4-pro")]

    def con_capacita(valore):
        """Un regno k1, capacita' impostata a `valore` se non e' l'assenza
        (nessuna chiamata -> il campo resta MAI dichiarato, un buco vero,
        non uno zero travestito)."""
        r = regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 40, 1)],
                  [guasto("deepseek", "deepseek-v4-pro", "empty response from model")],
                  catene=cat_k1)
        if valore is not None:
            r["payload"]["reachable_providers"] = valore
        return guarda([r])

    # ── providers_effettivi da sola: i quattro incroci di assenza/presenza ──
    rep_muto = con_capacita(None)
    check(I.providers_effettivi(rep_muto, "k1", None) is None,
          "capacita' assente (mai dichiarata) e permesso assente (nessuna "
          "policy): nessun vincolo NOTO — None, non un insieme vuoto")

    policy_k1 = {"k1": {"providers": ["deepseek", "mistral"]}}
    check(I.providers_effettivi(rep_muto, "k1", policy_k1) == ("deepseek", "mistral"),
          "capacita' assente, permesso presente: l'effettivo e' il permesso solo, "
          "ordinato — un regno nuovo senza dichiarazione non e' bloccato dal buco")

    rep_cap = con_capacita(["deepseek", "openrouter", "mistral"])
    check(I.providers_effettivi(rep_cap, "k1", None) == ("deepseek", "mistral", "openrouter"),
          "capacita' presente, permesso assente: l'effettivo e' la capacita' sola, "
          "ordinata — nessuna policy non vuol dire 'rifiuta tutto'")
    check(I.providers_effettivi(rep_cap, "k1", policy_k1) == ("deepseek", "mistral"),
          "ENTRAMBE presenti: l'effettivo e' l'INTERSEZIONE — ne' l'unione ne' uno "
          "dei due soli (openrouter e' raggiunto ma non permesso: fuori)")

    rep_zero = con_capacita([])
    check(I.providers_effettivi(rep_zero, "k1", None) == (),
          "capacita' dichiarata VUOTA (0 provider raggiunti) e permesso assente: "
          "l'effettivo e' vuoto — un FATTO, diverso da None che vorrebbe dire "
          "'non lo so'")

    check(I.providers_effettivi(rep_muto, "regno-che-non-compare", policy_k1) is None,
          "un regno assente dal rapporto E assente dalla policy: None, come "
          "capacita' e permesso assenti insieme")
    rep_solo_k2 = guarda([regno("k2", [riga("queen", "openai", "gpt-5", 9, 9)],
                                catene=[anello("queen", "openai", "gpt-5")])])
    check(I.providers_effettivi(rep_solo_k2, "k1", policy_k1) == ("deepseek", "mistral"),
          "un regno che non compare AFFATTO nel rapporto (qui il rapporto ha solo "
          "k2, si chiede di k1) si tratta come capacita' assente, non come errore: "
          "l'effettivo resta il permesso solo")

    check(I.providers_effettivi(rep_cap, "k1", {"k1": "non e' un dict"}) ==
         I.providers_effettivi(rep_cap, "k1", None),
          "una sezione di policy malformata (non un dict) degrada come policy "
          "assente, mai come 'nessun provider permesso'")
    check(I.providers_effettivi(rep_cap, "k1", {"k1": {"providers": None}}) ==
         I.providers_effettivi(rep_cap, "k1", None),
          "policy con 'providers': null degrada come policy assente — nessun "
          "vincolo IN PIU', non un rifiuto totale")

    # ── load_recruit_policy: fail-open su ogni forma di guasto ──────────────
    import tempfile as _tf
    check(I.load_recruit_policy(path="/percorso/che/di certo/non/esiste.json") is None,
          "file assente: nessuna eccezione, None — mai un traceback che farebbe "
          "cadere la riunione")
    tmp_bad = _tf.mktemp(suffix=".json", dir=_TMP)
    open(tmp_bad, "w").write("{ non json")
    check(I.load_recruit_policy(path=tmp_bad) is None,
          "JSON corrotto: None, stessa regola del file assente")
    tmp_lista = _tf.mktemp(suffix=".json", dir=_TMP)
    open(tmp_lista, "w").write("[1, 2, 3]")
    check(I.load_recruit_policy(path=tmp_lista) is None,
          "JSON valido ma non un oggetto (una lista): None — la forma attesa "
          "e' un dict per regno, non e' qui che si inventa un rifiuto da una "
          "forma sbagliata")
    tmp_ok = _tf.mktemp(suffix=".json", dir=_TMP)
    open(tmp_ok, "w").write('{"k1": {"providers": ["deepseek"]}}')
    check(I.load_recruit_policy(path=tmp_ok) == {"k1": {"providers": ["deepseek"]}},
          "un file valido si legge esatto")
    reale = I.load_recruit_policy()
    check(isinstance(reale, dict) and "k1" in reale and "k2" in reale,
          f"senza path: legge recruit_policy.json vero, accanto a questo modulo "
          f"({sorted(reale.keys()) if isinstance(reale, dict) else reale})")

    # ── candidates(providers=...): () e' uno STATO VERO, non 'nessun filtro' ─
    tutti, _ = I.candidates(CATALOGO)
    check(len(tutti) > 0, "sanity: il catalogo finto produce candidati senza filtro")
    check(I.candidates(CATALOGO, providers=())[0] == [],
          "providers=() scarta TUTTO. PRIMA del fix `if providers` trattava una "
          "tupla vuota come 'nessun filtro' e lasciava passare tutti — l'esatto "
          "contrario di un regno che raggiunge zero provider")
    solo_deepseek, _ = I.candidates(CATALOGO, providers=("deepseek",))
    check(solo_deepseek and all(c["provider"] == "deepseek" for c in solo_deepseek),
          "providers=('deepseek',) tiene solo quel fornitore")
    check(I.candidates(CATALOGO, providers=None)[0] == tutti,
          "providers=None resta 'nessun filtro' (comportamento di sempre, non toccato)")

    # ── resolve_orders(..., policy=...): il backstop, quinta condizione ─────
    cand, _ = I.candidates(CATALOGO)
    nemo = [c for c in cand if c["model_id"] == "mistralai/mistral-nemo"][0]      # openrouter
    mist = [c for c in cand if c["model_id"] == "mistral-large-latest"][0]        # mistral

    ord_muto = I.resolve_orders(rep_muto, cand,
                                [(trova(rep_muto, "deepseek-v4-pro").handle, nemo["handle"])])[0]
    check(ord_muto.ok,
          "capacita' MAI dichiarata (buco) e nessuna policy: providers_effettivi "
          "-> None, il cancello non rifiuta cio' che non ha base per giudicare")

    rep_stretto = con_capacita(["deepseek", "mistral"])                    # NON openrouter
    m_stretto = trova(rep_stretto, "deepseek-v4-pro")
    ord_provider_vietato = I.resolve_orders(rep_stretto, cand,
                                            [(m_stretto.handle, nemo["handle"])])[0]
    check(not ord_provider_vietato.ok
          and "not among the effective providers" in ord_provider_vietato.reason,
          "k1 dichiara di raggiungere deepseek e mistral, NON openrouter: un "
          "candidato openrouter (mistral-nemo) si rifiuta — questo E' il blocco "
          f"3 della 118 ({ord_provider_vietato.reason})")

    ord_provider_permesso = I.resolve_orders(rep_stretto, cand,
                                             [(m_stretto.handle, mist["handle"])])[0]
    check(ord_provider_permesso.ok,
          "un candidato DENTRO l'effettivo (mistral, dichiarato raggiungibile) "
          "passa regolarmente — il cancello rifiuta il provider sbagliato, non "
          "tutto quanto")

    policy_stretta = {"k1": {"providers": ["deepseek"]}}   # mistral NON permesso dal Re
    ord_vietato_dal_re = I.resolve_orders(rep_stretto, cand, [(m_stretto.handle, mist["handle"])],
                                          policy=policy_stretta)[0]
    check(not ord_vietato_dal_re.ok,
          "mistral e' RAGGIUNTO (capacita') ma non PERMESSO (policy del Re): "
          "l'effettivo e' l'intersezione, e la policy puo' restringere anche cio' "
          "che il regno tocca davvero")

    # Il testo consegnato a claude-code porta anche QUESTO rifiuto, come gli altri.
    testo = I.render_orders([ord_provider_vietato])
    check("REJECTED" in testo and "not among the effective providers" in testo,
          "il rifiuto per provider si legge nel file per claude-code come ogni "
          "altro rifiuto — non e' una seconda classe silenziosa")


# ══ [21] La chiusura: le maniglie non sopravvivono da sole ═══════════════════
def t_chiusura():
    print("\n[21] recruit_close — la maniglia vale per il giro che l'ha coniata")
    import circle_alchemist as CA

    cat = [anello("queen", "deepseek", "deepseek-v4-pro")]
    def rap(modelli):
        return guarda([regno("k1", modelli, catene=cat)])

    tre = [riga("queen", "deepseek", "deepseek-v4-pro", 20, 1),
           riga("hero", "openrouter", "mistralai/mistral-nemo", 20, 1),
           riga("scout", "openrouter", "old/legacy-7b", 20, 1)]
    apertura = rap(tre)
    # fra la riunione e la chiusura un modello entra in servizio: succede da solo
    chiusura = rap(tre + [riga("monk", "deepseek", "deepseek-chat", 5, 0)])

    va = {m.handle: m.model for m in apertura.models}
    vb = {m.handle: m.model for m in chiusura.models}
    check(va["M01"] != vb["M01"],
          f"IL DIFETTO ESISTE: un modello nuovo sposta le maniglie "
          f"(M01 apertura={va['M01']} -> chiusura={vb['M01']}). Senza rimappa, "
          f"la chiusura risolverebbe sul modello sbagliato SENZA un rosso")

    foto = {"sid": "x", "models": {m.handle: CA._identita_modello(m)
                                   for m in apertura.models},
            "candidates": {"C01": "openrouter|mistralai/mistral-nemo"}}
    cand, _ = I.candidates(CATALOGO)
    nemo = [c for c in cand if c["model_id"] == "mistralai/mistral-nemo"][0]
    foto["candidates"] = {nemo["handle"]: CA._identita_candidato(nemo)}

    vive, persi = CA._rimappa([("M01", nemo["handle"])], foto, chiusura, cand)
    check(not persi and len(vive) == 1,
          f"la coppia sopravvive alla deriva ({persi})")
    rimappata = vive[0][0]
    check(rimappata != "M01" and vb[rimappata] == va["M01"],
          f"...e punta ancora a {va['M01']}, ora sotto {rimappata}: l'ordine "
          f"segue il MODELLO, non il numero")

    # CONTROCAMPO 1 — il modello scelto e' uscito di servizio nel frattempo.
    # Non e' un errore da nascondere: e' una riga che il Re deve leggere.
    senza = rap([m for m in tre if "legacy" not in str(m)])
    vive2, persi2 = CA._rimappa([("M03", nemo["handle"])], foto, senza, cand)
    check(not vive2 and len(persi2) == 1 and "non e' piu' in servizio" in persi2[0],
          f"un modello uscito fra riunione e chiusura CADE dichiarato ({persi2})")

    # CONTROCAMPO 2 — una maniglia di un ALTRO giro non entra da nessuna parte.
    vive3, persi3 = CA._rimappa([("M99", nemo["handle"])], foto, chiusura, cand)
    check(not vive3 and "non era in questo giro" in persi3[0],
          "una maniglia che questa riunione non ha coniato cade dichiarata")

    # L'ESTRAZIONE: vocabolario chiuso, non nomi liberi.
    testo = ("After review I would replace M01:C12, and M03 -> C07 as well. "
             "Do not touch gpt-5 or deepseek-v4-pro. Again: M01:C12.")
    coppie = CA._coppie_dal_verdetto(testo)
    check(coppie == [("M01", "C12"), ("M03", "C07")],
          f"le coppie si prendono con una regex su un vocabolario chiuso, "
          f"doppioni tolti e ordine tenuto ({coppie})")
    check(all(not any(ch.isalpha() and ch not in "MC" for ch in a + b)
              for a, b in coppie),
          "...e nessun NOME di modello entra dalla prosa: la figura scrive "
          "maniglie, e una maniglia inventata la rifiuta resolve_orders")


# ══ [22] La META' `denied` del cancello 2 (voce 118, chiusa il 31/08) ═══════
def t_cancello_denied():
    print("\n[22] modello_negato/modelli_negati, e il sesto rifiuto di "
          "resolve_orders (audit esterno del 01/09: rilievi 1, 2, 4, 5)")

    cat_k1 = [anello("queen", "deepseek", "deepseek-v4-pro")]
    rep = guarda([regno("k1", [riga("queen", "deepseek", "deepseek-v4-pro", 40, 1)],
                        [guasto("deepseek", "deepseek-v4-pro", "empty response from model")],
                        catene=cat_k1)])
    m = trova(rep, "deepseek-v4-pro")

    cand, _ = I.candidates(CATALOGO)
    nemo = [c for c in cand if c["model_id"] == "mistralai/mistral-nemo"][0]   # openrouter
    qwen = [c for c in cand if c["model_id"] == "qwen/qwen3.5-122b-a10b"][0]   # openrouter, altro modello

    # ── fail-open: nessuna policy, sezione d'un altro regno, o senza 'denied' ─
    check(I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])])[0].ok,
          "nessuna policy: nessun modello vietato IN PIU'")

    policy_altro_regno = {"k2": {"denied": [{"provider": "openrouter",
                                             "model": "mistralai/mistral-nemo",
                                             "why": "x", "code": "POLICY_FREE"}]}}
    check(I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                           policy=policy_altro_regno)[0].ok,
          "il divieto sta su k2, l'ordine e' su k1: nessuna sezione per k1 -> "
          "nessun vincolo in piu', stesso significato di 'providers' assente")

    policy_senza_denied = {"k1": {"providers": ["deepseek", "openrouter"]}}
    check(I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                           policy=policy_senza_denied)[0].ok,
          "sezione k1 presente ma senza 'denied': nessun modello vietato")

    # ── il caso vero: il candidato scelto E' il modello che il Re ha vietato.
    # PROVA PRIMARIA sul campo `denied_code`, non sulla prosa di `reason` —
    # ⚠ audit esterno del 01/09, nota sul banco [22]: il `why` qui sotto
    # contiene GIA' la stringa 'MODEL_GONE', quindi un check che cerca solo
    # quella stringa in `reason` passerebbe anche cancellando la lettura del
    # campo `code`. Il campo dedicato non ha questa ambiguita': o e' letto da
    # 'code', o non esiste affatto.
    policy_vieta_nemo = {"k1": {"providers": ["deepseek", "openrouter"], "denied": [
        {"provider": "openrouter", "model": "mistralai/mistral-nemo",
         "why": "MODEL_GONE 24/07 — ritirato senza flag dal provider",
         "code": "MODEL_GONE", "revoke": "catalog", "source": "king"}]}}
    ord_negato = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                  policy=policy_vieta_nemo)[0]
    check(not ord_negato.ok and ord_negato.denied_code == "MODEL_GONE",
          f"il Re ha vietato proprio questo modello per k1: rifiutato, "
          f"denied_code='{ord_negato.denied_code}' (campo dedicato, non "
          f"grep sulla prosa)")
    check("denied" in ord_negato.reason.lower() and "MODEL_GONE" in ord_negato.reason,
          f"...e la prosa resta leggibile per il Re, con lo stesso codice in "
          f"chiaro: {ord_negato.reason!r}")

    # ── il controcampo: STESSO provider, MODELLO diverso — non e' un divieto
    # sul provider, e' un divieto sul modello ('denied' non e' 'providers') ──
    ord_altro_modello = I.resolve_orders(rep, cand, [(m.handle, qwen["handle"])],
                                         policy=policy_vieta_nemo)[0]
    check(ord_altro_modello.ok,
          "'denied' vieta un MODELLO, non l'intero provider: qwen (stesso "
          "openrouter, altro model_id) passa regolarmente")

    # ── il codice si legge dal campo 'code', MAI riconosciuto dentro 'why' —
    # QUESTO e' il caso che prova davvero la lettura dal campo: 'why' qui non
    # contiene nessuna sottostringa che assomigli a un codice. ──────────────
    policy_why_muto = {"k1": {"denied": [
        {"provider": "openrouter", "model": "mistralai/mistral-nemo",
         "why": "tolto per decisione interna, dettagli altrove",
         "code": "POLICY_FREE"}]}}
    ord_solo_codice = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                       policy=policy_why_muto)[0]
    check(not ord_solo_codice.ok and ord_solo_codice.denied_code == "POLICY_FREE",
          "denied_code='POLICY_FREE' anche quando 'why' non porta nessun "
          "codice riconoscibile: la lettura e' dal campo, non dalla prosa")

    # ── 'code' NON validato = un refuso passerebbe per uno dei sei (audit,
    # rilievo 2). Il divieto resta (la voce c'e', e' voluto): il codice si
    # dichiara inaffidabile invece di essere spacciato per uno dei sei. ────
    policy_code_sconosciuto = {"k1": {"denied": [
        {"provider": "openrouter", "model": "mistralai/mistral-nemo",
         "why": "refuso di battitura nel code", "code": "MODELGONE"}]}}   # manca la _
    ord_code_ignoto = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                       policy=policy_code_sconosciuto)[0]
    check(not ord_code_ignoto.ok,
          "il divieto tiene anche con un 'code' fuori dall'insieme chiuso: "
          "un refuso di battitura non deve permettere il modello per errore")
    check(ord_code_ignoto.denied_code == "UNKNOWN('MODELGONE')",
          f"...ma il codice si marca esplicitamente come non fidato, invece "
          f"di passare per uno dei sei (denied_code={ord_code_ignoto.denied_code!r})")
    check(ord_code_ignoto.denied_code not in I.MOTIVI_RIMOZIONE,
          "...e infatti non appartiene all'insieme chiuso: e' dichiarato "
          "sospetto, non travestito da valido")

    # ── 'code' assente (solo 'why'): stessa cura del caso sconosciuto ───────
    policy_senza_code = {"k1": {"denied": [
        {"provider": "openrouter", "model": "mistralai/mistral-nemo",
         "why": "voce vecchia, scritta prima che il campo esistesse"}]}}
    ord_senza_code = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                      policy=policy_senza_code)[0]
    check(not ord_senza_code.ok and ord_senza_code.denied_code == "UNKNOWN(None)",
          f"'code' assente: il divieto tiene comunque, marcato come non "
          f"fidato ({ord_senza_code.denied_code!r})")

    # ── robustezza minuta su 'why' (audit, rilievo 5) ────────────────────────
    policy_why_assente = {"k1": {"denied": [
        {"provider": "openrouter", "model": "mistralai/mistral-nemo",
         "code": "MODEL_GONE"}]}}                                 # 'why' assente del tutto
    ord_why_assente = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                       policy=policy_why_assente)[0]
    check(not ord_why_assente.reason.rstrip().endswith(":"),
          f"'why' assente: nessun due-punti a vuoto in coda alla frase "
          f"({ord_why_assente.reason!r})")

    policy_why_multiriga = {"k1": {"denied": [
        {"provider": "openrouter", "model": "mistralai/mistral-nemo",
         "code": "MODEL_GONE", "why": "prima riga\n  seconda riga con indentazione\nterza"}]}}
    ord_why_multiriga = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                         policy=policy_why_multiriga)[0]
    check("\n" not in ord_why_multiriga.reason,
          "'why' multi-riga si normalizza su UNA riga: altrimenti romperebbe "
          "il formato una-riga-per-rifiuto del blocco REJECTED")

    # ── refuso di spaziatura in 'provider'/'model' della policy: qui il
    # fail-open COSTA (audit, rilievo 5) — verificato che almeno lo spazio
    # attorno al valore non faccia svanire il divieto in silenzio. ─────────
    policy_con_spazi = {"k1": {"denied": [
        {"provider": " openrouter ", "model": " mistralai/mistral-nemo ",
         "code": "MODEL_GONE"}]}}
    check(not I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                               policy=policy_con_spazi)[0].ok,
          "spazi attorno a provider/model nella policy non fanno svanire il "
          "divieto: il confronto normalizza (strip)")

    # ── 'denied' malformato: fail-open, mai un'eccezione ─────────────────────
    for rotta in ({"k1": {"denied": "non e' una lista"}},
                  {"k1": {"denied": ["non e' un dict"]}},
                  {"k1": {"denied": [{"provider": "openrouter"}]}}):        # senza 'model'
        ord_rotto = I.resolve_orders(rep, cand, [(m.handle, nemo["handle"])],
                                     policy=rotta)[0]
        check(ord_rotto.ok,
              f"'denied' malformato ({rotta['k1']['denied']!r}) degrada come "
              f"'nessun modello vietato', mai un'eccezione")

    # ── modello_negato() da sola, letta per nome invece che dal risolutore ──
    check(I.modello_negato(policy_vieta_nemo, "k1", "openrouter",
                           "mistralai/mistral-nemo") is not None,
          "modello_negato ritorna la voce quando provider+model combaciano")
    check(I.modello_negato(policy_vieta_nemo, "k1", "openrouter",
                           "qwen/qwen3.5-122b-a10b") is None,
          "...None sullo stesso provider con un model_id diverso")
    check(I.modello_negato(None, "k1", "openrouter", "mistralai/mistral-nemo") is None,
          "...None quando la policy stessa e' None")

    # ── il rifiuto si legge nel file per claude-code SU UNA RIGA SUA, come
    # 'removal:' per gli ordini applicati — non ripescato dentro 'reason'
    # (audit, rilievo 4). ────────────────────────────────────────────────
    testo = I.render_orders([ord_negato])
    check("REJECTED" in testo and "denied: MODEL_GONE" in testo,
          f"il rifiuto per modello vietato porta una riga 'denied: CODICE' "
          f"propria, grep-abile senza leggere l'inglese di 'reason'")

    # ══ modelli_negati() e candidates(denied=...) — rilievo 1 dell'audit ═══
    # Prima il divieto filtrava SOLO in resolve_orders: un modello vietato
    # ma vivo in catalogo restava candidato, e ordinato per prezzo poteva
    # apparire come la scelta piu' conveniente della pagina che l'Elder legge
    # PRIMA di scegliere — il rifiuto arrivava solo al recruit_close, a
    # riunione gia' finita.
    insieme = I.modelli_negati(policy_vieta_nemo, "k1")
    check(insieme == frozenset({("openrouter", "mistralai/mistral-nemo")}),
          f"modelli_negati ritorna l'insieme (provider, model) per il regno "
          f"({insieme})")
    check(I.modelli_negati(policy_senza_denied, "k1") == frozenset(),
          "sezione senza 'denied': insieme vuoto, mai 'None' e mai un'eccezione")
    check(I.modelli_negati(None, "k1") == frozenset(),
          "policy assente: insieme vuoto")
    check(I.modelli_negati({"k1": {"denied": "non e' una lista"}}, "k1") == frozenset(),
          "'denied' malformato: insieme vuoto, mai un'eccezione")

    cand_senza_nemo, testo_cand = I.candidates(CATALOGO, denied=insieme)
    check(not any(c["model_id"] == "mistralai/mistral-nemo" for c in cand_senza_nemo),
          "candidates(denied=...) TOGLIE il modello vietato dalla vista "
          "dell'Elder — non solo dal risolutore finale")
    check(any(c["provider"] == "openrouter" and c["model_id"] != "mistralai/mistral-nemo"
             for c in cand_senza_nemo),
          "...ma non l'intero provider: altri modelli openrouter restano "
          "candidati (stesso controcampo di 'denied' su resolve_orders)")
    check(len(I.candidates(CATALOGO, denied=frozenset())[0]) ==
         len(I.candidates(CATALOGO, denied=None)[0]) == len(cand),
          "denied=frozenset() e denied=None si comportano identici — nessun "
          "filtro — e uguali al conteggio senza l'argomento affatto")

    # ── la policy vera dell'albero: deepseek-chat e' negato per k1 ──────────
    reale = I.load_recruit_policy()
    check(I.modello_negato(reale, "k1", "deepseek", "deepseek-chat") is not None,
          "la voce vera di recruit_policy.json (deepseek-chat, MODEL_GONE) si "
          "legge sull'albero reale, non solo su una policy finta da banco")
    check(("deepseek", "deepseek-chat") in I.modelli_negati(reale, "k1"),
          "...e compare anche nell'insieme di modelli_negati, per lo stesso file")


def _run():
    t_cause()
    t_breaker()
    t_ritirato()
    t_copertura()
    t_provider()
    t_avvertenze()
    t_maniglie()
    t_sporco()
    t_latenza()
    t_candidati()
    t_activity()
    t_corsie()
    t_delta()
    t_risolutore()
    t_finestra_cause()
    t_gratis()
    t_stringhe_vere()
    t_rimozione()
    t_raggiungibili()
    t_chiusura()
    t_cancello_provider()
    t_cancello_denied()
    print("\n" + "=" * 60)
    if FAILURES:
        print(f"{len(FAILURES)} FALLIMENTI")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("TUTTO VERDE")
    return 0


def main():
    global _TMP
    _TMP = tempfile.mkdtemp(prefix="inspector_run_")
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

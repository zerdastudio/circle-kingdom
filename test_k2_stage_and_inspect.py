"""Banco per k2_stage_and_inspect (circle_alchemist.py) — chiude la voce 63.

COSA DIFENDE. Prima di questa funzione, K2 non stagiava mai i propri dati:
l'Inspector vedeva K1 (e la Princess, se presente) ma MAI K2 — il regno che
lo ospita era l'unico dei tre assente dal proprio rapporto. Il banco prova
la proprieta' con un CONTROCAMPO: senza chiamare la funzione, "k2" non
compare nel rapporto (e' il guasto storico, riprodotto qui); dopo averla
chiamata, compare — con le sue righe, non un placeholder.

11/08 (audit): esteso per coprire le tre cure dello stesso giro — prima
nessuna era testata (il credito non c'era, lo stato nemmeno, e le letture
Smuggler non avevano un caso "fallisce" da provare):
  [6] il credito viaggia (§1.1)
  [7] state_path abilita il delta fra due giri (§1.2)
  [8] Smuggler che SOLLEVA degrada come Smuggler assente, non fa cadere
      la busta (§2.1) — diverso da [5], che copre Smuggler=None

01/09 (voce 120). Il file c'era, e girava ROSSO: moriva a [2] con un
`TypeError`, cioe' prima di arrivare a [8] — il controllo che la sezione
[5] di `test_open_recruit_reunion.py` gli DELEGA per nome — rimando alla
SEZIONE e non alla riga, stessa regola di R9: i numeri di riga vanno alla
deriva, e questo file ci era gia' andato una volta. La delega era
formalmente onorata (il file esiste) e vuota nei fatti (il caso non veniva
mai eseguito), che e' la forma peggiore delle due: chi conta i verdi vede
un rosso, chi legge il commento vede una copertura, e nessuno dei due vede
che sono la stessa cosa. Causa: `reachable_providers` e' entrato nella
busta con la voce 118 (blocco 2) e QUESTI doppi sono rimasti indietro —
esattamente il guasto che il banco gemello aveva gia' avuto e chiuso con
un controllo automatico. Qui si fa la stessa cosa, invece di rifidarsi
della lettura:
  [0] i doppi si confrontano con la firma VERA, ogni giro
  [9] `catalog_store` non e' piu' `None` in tutti i controlli — v. sotto

⚖️ [9] NASCE DALL'ALBERO, non da un'idea: `recruit_catalog_store.py` e'
entrato oggi, e il quarto parametro del produttore era passato `None` in
tutte e otto le prove. Un parametro che nessun banco esercita si puo'
cancellare senza una riga rossa: l'Inspector riceverebbe `catalog_store=
None`, `catalog_size` resterebbe 0, e la regola «sparito dal catalogo»
smetterebbe di poter scattare — in silenzio, perche' «nessun catalogo» e
«catalogo vuoto» qui finirebbero nello stesso posto. Si prova col VERO
`CatalogStore` su dir temporanea (stdlib, zero rete), non con un doppio:
il doppio proverebbe il cablaggio e non la lettura.

Offline puro: RecruitStaging vera su una dir temporanea (I/O locale, zero
rete — kingdom_credit("") ritorna {} senza fare nessuna chiamata, verificato
leggendo `kingdom_credit` in recruiter.py, quindi non serve nemmeno mockarla
per [1]-[5] — il rimando e' alla FUNZIONE, non a una riga: i numeri di riga
vanno alla deriva a ogni modifica, e questo ci era gia' andato).
Alchimista e Smuggler finti — non serve un DB vero per provare
l'INTEGRAZIONE, che e' cosa fa QUESTO chiamante. La correttezza interna di
build_model_performance_payload (None vs [] vs {}, breaker che vince sui
numeri, ecc.) la provano gia' test_breaker_e_identita.py e
test_failure_causes.py: non ripetuta qui.
"""
import asyncio
import logging
import os
import shutil
import tempfile

logging.disable(logging.CRITICAL)

import recruiter
import circle_alchemist as CA
from recruit_staging import RecruitStaging
from recruit_catalog_store import CatalogStore
from inspector import Inspector
from circle_alchemist import k2_stage_and_inspect

ok = fail = 0


def chk(m, c, e=""):
    global ok, fail
    if c:
        ok += 1
        print(f"  ok   {m}")
    else:
        fail += 1
        print(f"  FAIL {m}  {e}")


class FakeAlchemist:
    """Ritorna un payload di forma reale (source/rows/recent_failures/
    failure_causes/coverage). Registra come e' stata chiamata, per provare
    che chains/breaker/credit/reachable viaggiano intatti dal chiamante.

    ⚠ LA FIRMA SI SCRIVE PER ESTESO, mai `**kwargs`: un doppio che accetta
    tutto non si rompe mai, e non accorge mai nessuno che il vero ha un
    parametro in piu'. Il confronto con la firma vera e' [0], qui sotto."""

    def __init__(self):
        self.calls = []

    async def build_model_performance_payload(self, since_ts=None, chains=None,
                                                breaker=None, credit=None,
                                                reachable_providers=None):
        self.calls.append({"since_ts": since_ts, "chains": chains,
                            "breaker": breaker, "credit": credit,
                            "reachable_providers": reachable_providers})
        payload = {
            "source": "k2",
            "period_start": 0.0,
            "period_end": 999.0,
            "rows": [{"provider": "openai", "model": "gpt-x", "tier": "paid",
                      "attempted": 10, "failed": 1}],
            "recent_failures": [],
            "failure_causes": {},
            "coverage": {"has_failure_data": True, "has_latency_data": True,
                         "has_cause_aggregate": True},
        }
        if chains is not None:
            payload["chains"] = chains
        if breaker is not None:
            payload["breaker"] = breaker
        if credit is not None:
            payload["credit"] = credit
        if reachable_providers is not None:
            payload["reachable_providers"] = sorted(set(reachable_providers))
        return payload


class FakeBreaker:
    def snapshot(self):
        return {}  # {} VERO: breaker letto, nessuno in cooldown — non assenza


class FakeSmuggler:
    def __init__(self, raggiungibili=None):
        self.breaker = FakeBreaker()
        self._raggiungibili = (["deepseek", "openai", "openrouter"]
                               if raggiungibili is None else list(raggiungibili))

    def chains(self):
        return [{"role": "kid", "position": 0, "model": "gpt-x",
                  "provider": "openai", "slot": "KID_MODEL_1", "tier": "paid"}]

    def reachable_providers(self):
        # ⚠ PIU' LARGO di `chains()`: qui e' cablato solo openai, ma il regno
        # RAGGIUNGE anche deepseek e openrouter. Se il doppio li facesse
        # coincidere, un produttore che DEDUCE i raggiungibili dalle catene —
        # invece di chiederli allo Smuggler — passerebbe questo banco senza
        # una riga rossa.
        return list(self._raggiungibili)


class RottoBreaker:
    def snapshot(self):
        raise RuntimeError("breaker DB temporaneamente irraggiungibile")


class SmugglerRotto:
    """Presente ma che SOLLEVA su TUTTE E TRE le letture — il caso che [5] non
    copre (li' lo Smuggler e' None, qui c'e' ma e' rotto)."""
    breaker = RottoBreaker()

    def chains(self):
        raise RuntimeError("router non ancora pronto")

    def reachable_providers(self):
        raise RuntimeError("registro dei provider non ancora montato")


print("[0] i DOPPI somigliano ancora agli originali (voce 120, 01/09)")
# ⚖️ QUESTO CONTROLLO NASCE DAL GUASTO CHE HA RIAPERTO LA VOCE 120:
# `reachable_providers` e' entrato nella busta il 31/08 (voce 118, blocco 2) e
# `FakeAlchemist` e' rimasto a quattro parametri. Il banco e' morto a [2] con un
# `TypeError` — rumoroso, quindi fortunato — e ha portato con se' [3]..[8],
# fra cui il caso che l'altro banco gli delega per nome. La forma pericolosa e'
# l'opposta: un doppio con `**kwargs`, che avrebbe ingoiato il parametro nuovo
# e lasciato verdi diciannove controlli su una busta che nel vero e' diversa.
# Un doppio non e' un aiuto di scrittura: e' un'ASSERZIONE su una firma, e come
# ogni asserzione va confrontata con cio' che dichiara — automaticamente, non
# ricordandosene.
import inspect as _isp

_finta = set(_isp.signature(
    FakeAlchemist.build_model_performance_payload).parameters)
_vera = set(_isp.signature(
    CA.CircleAlchemist.build_model_performance_payload).parameters)
chk("FakeAlchemist.build_model_performance_payload: stessi parametri del vero",
    _finta == _vera,
    f"doppio-vero={_finta - _vera or '∅'}, vero-doppio={_vera - _finta or '∅'}")
chk("FakeSmuggler sa dire i provider raggiungibili, come il vero",
    hasattr(FakeSmuggler(), "reachable_providers")
    and isinstance(FakeSmuggler().reachable_providers(), list),
    "il doppio dello Smuggler non risponde a reachable_providers()")

tmp = tempfile.mkdtemp()
# 24/10: fuori dal [7] lo stato dell'Ispettore andava nel predefinito data2/recruit_inspector.json, relativo alla
# cartella di lavoro. Fuori dal [7] va in un file suo dentro tmp, separato da quello che il [7] misura.
STATO_FUORI_7 = os.path.join(tmp, "inspector_state_fuori_7.json")
os.environ["RECRUIT_INSPECTOR_STATE"] = STATO_FUORI_7
vero_kingdom_credit = recruiter.kingdom_credit
try:
    staging = RecruitStaging(tmp)

    print("[1] CONTROCAMPO — prima della cura, k2 e' assente dal rapporto")
    staging.stage("k1", {"source": "k1", "rows": [], "recent_failures": [],
                          "failure_causes": {}, "coverage": {}})
    rep_prima = Inspector(staging=staging, catalog_store=None).inspect()
    regni_prima = {r.kingdom for r in rep_prima.realms}
    chk("k1 presente", "k1" in regni_prima, regni_prima)
    chk("k2 ASSENTE (il guasto storico, riprodotto)", "k2" not in regni_prima, regni_prima)

    print("[2] Dopo k2_stage_and_inspect — k2 compare, con le sue righe")
    alch = FakeAlchemist()
    sm = FakeSmuggler()
    rep = asyncio.run(k2_stage_and_inspect(alch, sm, staging, catalog_store=None))
    regni = {r.kingdom for r in rep.realms}
    chk("k1 ancora presente (non l'ha cancellato)", "k1" in regni, regni)
    chk("k2 ora presente", "k2" in regni, regni)
    k2_nota = next((r for r in rep.realms if r.kingdom == "k2"), None)
    chk("la nota k2 esiste ed e' popolata (non un placeholder vuoto)",
        k2_nota is not None and k2_nota.rows >= 1,
        k2_nota)

    print("[3] Il file di staging esiste davvero, leggibile a parte")
    doc = staging.read_one("k2")
    chk("read_one('k2') ritorna il payload appena scritto",
        doc is not None and doc.get("payload", {}).get("source") == "k2", doc)

    print("[4] chains/breaker vengono SEMPRE dallo Smuggler, mai dedotti")
    chk("chains passato all'alchimista e' quello dello smuggler",
        alch.calls[-1]["chains"] == sm.chains(), alch.calls[-1]["chains"])
    chk("breaker passato e' lo snapshot vero (dict {} incluso, non None)",
        alch.calls[-1]["breaker"] == {}, alch.calls[-1]["breaker"])
    # voce 118, blocco 2 — il terzo dato dello Smuggler, aggiunto il 31/08 e
    # mai provato QUI. Il controcampo e' nel doppio: `reachable_providers()`
    # e' piu' largo di `chains()` apposta, quindi un produttore che deducesse
    # i raggiungibili dalle catene darebbe `["openai"]` e questa riga sarebbe
    # rossa.
    chk("reachable_providers passato e' quello dello smuggler, NON dedotto "
        "dalle catene (che nominano solo openai)",
        alch.calls[-1]["reachable_providers"] == sm.reachable_providers(),
        alch.calls[-1]["reachable_providers"])

    print("[4b] LISTA VUOTA != ASSENZA, anche per i raggiungibili")
    # ⚠ Qui NON c'e' `or None`, al contrario del credito: «montato niente» e'
    # un fatto misurato, e trasformarlo in assenza direbbe «non ho guardato».
    # La distinzione e' la stessa di [5], al contrario.
    alch_vuoto = FakeAlchemist()
    asyncio.run(k2_stage_and_inspect(alch_vuoto, FakeSmuggler(raggiungibili=[]),
                                     staging, catalog_store=None))
    chk("smuggler che raggiunge ZERO provider -> passa [] (non None): il regno "
        "ha guardato e non ha trovato niente, che non e' «non ho guardato»",
        alch_vuoto.calls[-1]["reachable_providers"] == [],
        alch_vuoto.calls[-1]["reachable_providers"])

    print("[5] smuggler=None — MISSING dichiarato, mai [] o {} finti")
    alch2 = FakeAlchemist()
    rep2 = asyncio.run(k2_stage_and_inspect(alch2, None, staging, catalog_store=None))
    chk("con smuggler assente, chains passato e' None (non [])",
        alch2.calls[-1]["chains"] is None, alch2.calls[-1]["chains"])
    chk("con smuggler assente, breaker passato e' None (non {})",
        alch2.calls[-1]["breaker"] is None, alch2.calls[-1]["breaker"])
    chk("con smuggler assente, reachable_providers e' None (non []): qui il "
        "vuoto sarebbe una bugia — nessuno ha guardato",
        alch2.calls[-1]["reachable_providers"] is None,
        alch2.calls[-1]["reachable_providers"])
    k2_nota2 = next((r for r in rep2.realms if r.kingdom == "k2"), None)
    chk("il rapporto esce comunque, nessuna eccezione", k2_nota2 is not None, rep2)

    print("[6] il credito viaggia (audit §1.1) — la propria chiave, MAI dedotto")
    async def credito_finto(api_key, *a, **kw):
        assert api_key == "chiave-di-prova-k2", f"chiave sbagliata passata: {api_key!r}"
        return {"openrouter": {"limit_remaining": 3.5}}
    recruiter.kingdom_credit = credito_finto
    os.environ["OPENROUTER_API_KEY"] = "chiave-di-prova-k2"
    try:
        alch3 = FakeAlchemist()
        asyncio.run(k2_stage_and_inspect(alch3, sm, staging, catalog_store=None))
    finally:
        del os.environ["OPENROUTER_API_KEY"]
    chk("credit passato all'alchimista e' quello letto per K2 (non {}/None inventati)",
        alch3.calls[-1]["credit"] == {"openrouter": {"limit_remaining": 3.5}},
        alch3.calls[-1]["credit"])

    print("[6b] chiave assente -> kingdom_credit(\"\") -> {} -> credit=None (mai {} finto)")
    recruiter.kingdom_credit = vero_kingdom_credit  # la VERA: {} con chiave vuota, zero rete
    os.environ.pop("OPENROUTER_API_KEY", None)
    alch3b = FakeAlchemist()
    asyncio.run(k2_stage_and_inspect(alch3b, sm, staging, catalog_store=None))
    chk("nessuna chiave -> credit passato e' None, non {}",
        alch3b.calls[-1]["credit"] is None, alch3b.calls[-1]["credit"])

    print("[7] state_path abilita il delta (audit §1.2) — senza, ha_stato resta False per sempre")
    stato_path = os.path.join(tmp, "inspector_state.json")
    os.environ["RECRUIT_INSPECTOR_STATE"] = stato_path
    try:
        alch4 = FakeAlchemist()
        rep4a = asyncio.run(k2_stage_and_inspect(alch4, sm, staging, catalog_store=None))
        chk("primo giro: ha_stato=False (nessuno stato precedente da leggere — non un difetto)",
            rep4a.ha_stato is False, rep4a.ha_stato)
        chk("il file di stato esiste davvero dopo il primo giro",
            os.path.isfile(stato_path), stato_path)

        alch5 = FakeAlchemist()
        rep4b = asyncio.run(k2_stage_and_inspect(alch5, sm, staging, catalog_store=None))
        chk("secondo giro: ha_stato=True (il file scritto dal primo giro e' stato letto)",
            rep4b.ha_stato is True, rep4b.ha_stato)
    finally:
        os.environ["RECRUIT_INSPECTOR_STATE"] = STATO_FUORI_7

    print("[8] Smuggler PRESENTE ma che SOLLEVA — degrada come assente, non fa cadere la busta (§2.1)")
    alch6 = FakeAlchemist()
    rep6 = asyncio.run(k2_stage_and_inspect(alch6, SmugglerRotto(), staging, catalog_store=None))
    chk("chains passato e' None (la lettura ha sollevato, non l'ho lasciata propagare)",
        alch6.calls[-1]["chains"] is None, alch6.calls[-1]["chains"])
    chk("breaker passato e' None, stessa ragione",
        alch6.calls[-1]["breaker"] is None, alch6.calls[-1]["breaker"])
    chk("reachable_providers passato e' None — la TERZA lettura e' difesa come "
        "le altre due, non e' rimasta fuori dal try/except",
        alch6.calls[-1]["reachable_providers"] is None,
        alch6.calls[-1]["reachable_providers"])
    k2_nota6 = next((r for r in rep6.realms if r.kingdom == "k2"), None)
    chk("la busta arriva comunque a destinazione (rows/failure_causes non persi "
        "per un breaker rotto)", k2_nota6 is not None and k2_nota6.rows >= 1, k2_nota6)

    print("[9] `catalog_store` NON e' decorativo — il catalogo vero attraversa "
          "il produttore e arriva nel rapporto (voce 120, 01/09: il Re ha messo "
          "`recruit_catalog_store.py` nell'albero, e questo parametro era `None` "
          "in tutti e otto i controlli qui sopra)")
    # CONTROCAMPO PRIMA, come [1]: senza store il rapporto non conosce nessun
    # catalogo — e la riga sotto prova che la differenza la fa il parametro,
    # non l'ambiente.
    alch7 = FakeAlchemist()
    rep_senza = asyncio.run(k2_stage_and_inspect(alch7, sm, staging,
                                                 catalog_store=None))
    chk("senza store: catalog_size=0 e nessun provider coperto",
        rep_senza.catalog_size == 0 and rep_senza.catalog_providers == (),
        (rep_senza.catalog_size, rep_senza.catalog_providers))

    # Lo store VERO, su dir temporanea: stdlib, I/O locale, zero rete. Un
    # doppio con `current()` proverebbe il cablaggio e non la lettura — e la
    # lettura e' cio' che cambia se il documento cambia forma.
    cat_dir = os.path.join(tmp, "catalogo")
    store = CatalogStore(cat_dir)
    store.store([{"provider": "google", "model_id": "gemini-2.5-pro",
                  "price_in": 1.0, "price_out": 3.0},
                 {"provider": "openrouter", "model_id": "qualcosa/di-vero",
                  "price_in": 0.0, "price_out": 0.0}],
                source="banco", fresh_providers=["google", "openrouter"])
    alch8 = FakeAlchemist()
    rep_con = asyncio.run(k2_stage_and_inspect(alch8, sm, staging,
                                               catalog_store=store))
    chk("con lo store: i due modelli sono contati (catalog_size=2)",
        rep_con.catalog_size == 2, rep_con.catalog_size)
    chk("...e la COPERTURA si deriva dal catalogo, non da una lista scritta a "
        "mano: i provider sono quelli del documento",
        rep_con.catalog_providers == ("google", "openrouter"),
        rep_con.catalog_providers)
    chk("...e il rapporto porta la data del catalogo, senza la quale §5 non "
        "puo' dichiarare vecchia nessuna fetta",
        rep_con.catalog_ts is not None, rep_con.catalog_ts)
    chk("primo catalogo: il diff esiste e si dichiara NON confrontabile — non "
        "un dizionario vuoto che chi legge scambia per «niente e' cambiato»",
        rep_con.catalog_diff.get("comparable") is False, rep_con.catalog_diff)

    # E il giro dopo, con un catalogo diverso: il diff diventa confrontabile e
    # nomina la rimozione. Prova che il produttore passa lo STESSO store, non
    # una copia ricostruita a ogni giro (che non avrebbe mai una precedente).
    store.store([{"provider": "google", "model_id": "gemini-2.5-pro",
                  "price_in": 1.0, "price_out": 3.0}],
                source="banco", fresh_providers=["google", "openrouter"])
    alch9 = FakeAlchemist()
    rep_diff = asyncio.run(k2_stage_and_inspect(alch9, sm, staging,
                                                catalog_store=store))
    chk("secondo catalogo: comparable=True e la rimozione e' nominata "
        "(openrouter era fresh e non lo elenca piu': rimozione VERA, non un "
        "provider giu' riportato)",
        rep_diff.catalog_diff.get("comparable") is True
        and [m.get("model_id") for m in rep_diff.catalog_diff.get("removed", [])]
        == ["qualcosa/di-vero"],
        rep_diff.catalog_diff)

finally:
    recruiter.kingdom_credit = vero_kingdom_credit
    os.environ.pop("OPENROUTER_API_KEY", None)
    os.environ.pop("RECRUIT_INSPECTOR_STATE", None)
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\n{ok} ok, {fail} fail")
raise SystemExit(1 if fail else 0)

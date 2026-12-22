"""Banco per build_recruit_request e i due renderer (circle_alchemist.py) —
blocco 2/3 della voce 63 / §7.

COSA DIFENDE. `build_recruit_request` assembla i tre dati (verdetto
Inspector, catalogo, cablaggio) e costruisce la `CircleRequest(mode=
"pro_circle", spec_key="recruit", ...)` — la STESSA forma che ogni altro
cerchio pro usa per accodarsi (v. `circle_dragon._handle_king_order`, rami
"kid_circle"/"pro_circle"). Il banco prova che la request è quella giusta:
non chiama `run_pro` (non ne ha bisogno — gira solo dentro il worker della
coda, con l'oggetto Circle vero, cosa già provata da
test_circles_wiring_guard.py), verifica CHE COSA arriva dentro `pro_inputs`.

11/08 (audit §2.2): `origin` non è più cablato a "princess" dentro la
funzione — arriva da chi chiama (`_handle_king_order` passa
`normalize_origin(order)`). [3] ora prova ENTRAMBI i casi: default "" e
pass-through esplicito. Aggiunto anche [5]: la lettura di `chains()` per lo
slot dell'oracolo degrada come assente se lo Smuggler SOLLEVA (§2.1) — non
fa cadere l'intera richiesta.

Offline puro: nessuna rete, nessun LLM, nessuna coda vera.
"""
import asyncio
import logging
import shutil
import tempfile

logging.disable(logging.CRITICAL)

import circle_pro
import circle_alchemist as CA
from recruit_staging import RecruitStaging
from circle_dragon import CircleRequest
from circle_alchemist import (
    build_recruit_request,
    _render_catalog_for_elder,
    _render_chains_for_oracle,
)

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
    # ⚠ LA FIRMA SI SCRIVE PER ESTESO, mai `**kwargs`. Un doppio che accetta
    # tutto non si rompe mai — e non accorge mai nessuno che il vero ha un
    # parametro in piu'. Questo doppio ha smesso di somigliare all'originale il
    # giorno che `reachable_providers` e' entrato nella busta (118, blocco 2),
    # e il banco l'ha detto subito perche' la firma era stretta. Il controllo
    # [0] qui sotto lo confronta con quella vera: e' la stessa cautela, resa
    # automatica invece che affidata a chi legge.
    def __init__(self):
        self.visto = {}

    async def build_model_performance_payload(self, since_ts=None, chains=None,
                                                breaker=None, credit=None,
                                                reachable_providers=None):
        self.visto["reachable_providers"] = reachable_providers
        busta = {"source": "k2", "period_start": 0.0, "period_end": 1.0,
                 "rows": [], "recent_failures": [], "failure_causes": {},
                 "coverage": {"has_failure_data": True, "has_latency_data": True,
                              "has_cause_aggregate": True}}
        if reachable_providers is not None:
            busta["reachable_providers"] = sorted(set(reachable_providers))
        return busta


class FakeBreaker:
    def snapshot(self):
        return {}


class FakeSmuggler:
    def __init__(self, rows=None):
        self.breaker = FakeBreaker()
        # il vero lo ricava dal registro; qui si dichiara, ed e' il punto:
        # `k2_stage_and_inspect` non deve saperlo calcolare da se'.
        self._providers = ["deepseek", "google", "openrouter"]
        self._rows = rows if rows is not None else [
            {"role": "elder", "position": 0, "model": "gemini-2.5-pro",
             "provider": "google", "slot": "ELDER_PREMIUM_MODEL", "tier": "paid"},
        ]

    def chains(self):
        return self._rows

    def reachable_providers(self):
        # ⚠ PIU' LARGO di `chains()`: qui e' cablato solo google, ma il regno
        # RAGGIUNGE anche deepseek e openrouter. Se il doppio li facesse
        # coincidere, un cancello che confonde «cablato» e «raggiungibile»
        # passerebbe questo banco senza una riga rossa.
        return list(self._providers)


class SmugglerCheRompeSoloInQuestoPunto:
    """chains() ok la prima volta (dentro k2_stage_and_inspect, per il
    payload), rompe dalla seconda in poi (la lettura per lo slot
    dell'oracolo, dentro build_recruit_request). Prova che le DUE letture di
    chains() nello stesso giro sono difese indipendentemente."""
    def __init__(self):
        self.breaker = FakeBreaker()
        self._chiamate = 0

    def chains(self):
        self._chiamate += 1
        if self._chiamate == 1:
            return [{"role": "kid", "position": 0, "model": "gpt-x",
                      "provider": "openai", "slot": "KID_MODEL_1", "tier": "paid"}]
        raise RuntimeError("router caduto fra le due letture")


class FakeCatalogStore:
    def __init__(self, doc=None):
        self._doc = doc

    def current(self):
        return self._doc


print("[0] i DOPPI somigliano ancora agli originali")
# ⚖️ QUESTO CONTROLLO NASCE DA UN GUASTO VERO, oggi: `reachable_providers` e'
# entrato nella busta e `FakeAlchemist` e' rimasto indietro. Il banco e' morto
# con un `TypeError` a meta' — rumoroso, quindi fortunato. La forma pericolosa
# e' l'opposta: un doppio con `**kwargs`, che avrebbe ingoiato il parametro
# nuovo e lasciato verdi 27 controlli su una busta che nel vero e' diversa.
# Un doppio non e' un aiuto di scrittura: e' un'ASSERZIONE su una firma, e
# come ogni asserzione va confrontata con cio' che dichiara.
import inspect as _isp
for _cls, _vero, _nome in (
        (FakeAlchemist, CA.CircleAlchemist.build_model_performance_payload,
         "FakeAlchemist.build_model_performance_payload"),
        (FakeSmuggler, None, "FakeSmuggler.reachable_providers")):
    if _vero is None:
        continue
    _f = set(_isp.signature(getattr(_cls, "build_model_performance_payload")).parameters)
    _v = set(_isp.signature(_vero).parameters)
    chk(f"{_nome}: il doppio ha gli stessi parametri del vero",
        _f == _v, f"doppio-vero={_f - _v or '∅'}, vero-doppio={_v - _f or '∅'}")
chk("FakeSmuggler sa dire i provider raggiungibili, come il vero",
    hasattr(FakeSmuggler(), "reachable_providers")
    and isinstance(FakeSmuggler().reachable_providers(), list),
    "il doppio dello Smuggler non risponde a reachable_providers()")

print("[1] _render_catalog_for_elder — controcampo su assente/vuoto")
chk("None -> lo dice esplicitamente, non una lista vuota silenziosa",
    "no catalog available" in _render_catalog_for_elder(None).lower(),
    _render_catalog_for_elder(None))
chk("{} -> stessa cosa, catalog assente dentro il doc",
    "no catalog available" in _render_catalog_for_elder({}).lower(),
    _render_catalog_for_elder({}))
doc = {"ts": 1000.0, "catalog": [
    # ⚠ Provider scelti per RICADERE dentro `FakeSmuggler.reachable_providers()`
    # (deepseek/google/openrouter, sopra): dal collegamento del cancello (voce
    # 118, blocco 3) `_render_catalog_for_elder` puo' ricevere un filtro per
    # provider, e un fornitore che il regno finto non raggiunge sparirebbe
    # dalla vista — cosa che [1] qui sotto NON deve vedere (chiama la
    # funzione senza `providers`, quindi senza filtro), ma che [3] vedrebbe
    # se il doppio non fosse allineato al filtro vero. model_id lasciati
    # invariati (altri controlli piu' sotto li citano per stringa).
    {"provider": "google", "model_id": "gpt-5", "price_in": 2.0, "price_out": 8.0},
    {"provider": "deepseek", "model_id": "mistral-large", "price_in": None, "price_out": None},
]}
testo = _render_catalog_for_elder(doc)
chk("2 modelli -> entrambi compaiono", "gpt-5" in testo and "mistral-large" in testo, testo)
# 24/08 — il prezzo assente non e' piu' la frase "prezzo assente" del render
# grezzo: la vista filtrata lo segna '?' e lo spiega in coda, dicendo che NON
# vuol dire gratis. La distinzione che il controllo difende e' la stessa di
# prima (assente != 0), il posto dov'e' scritta e' cambiato.
chk("prezzo assente dichiarato '?' e spiegato, non dedotto a 0",
    "?" in testo and "not free" in testo.lower(), testo)

print("[2] _render_chains_for_oracle — None e [] restano distinti")
chk("chains=None -> 'unavailable' (Smuggler assente)",
    "unavailable" in _render_chains_for_oracle(None).lower(),
    _render_chains_for_oracle(None))
chk("chains=[] -> 'zero righe' (Smuggler c'e', niente di registrato) — DIVERSO dal caso None",
    _render_chains_for_oracle(None) != _render_chains_for_oracle([]),
    (_render_chains_for_oracle(None), _render_chains_for_oracle([])))
testo2 = _render_chains_for_oracle([{"role": "kid", "position": 0, "model": "gpt-x",
                                      "provider": "openai", "slot": "KID_MODEL_1", "tier": "paid"}])
chk("una riga vera compare col suo slot", "KID_MODEL_1" in testo2, testo2)

print("[3] build_recruit_request — la CircleRequest è quella giusta per pro_circle")
tmp = tempfile.mkdtemp()
try:
    staging = RecruitStaging(tmp)
    staging.stage("k1", {"source": "k1", "rows": [], "recent_failures": [],
                          "failure_causes": {}, "coverage": {}})

    req = asyncio.run(build_recruit_request(
        FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc)))

    chk("e' proprio una CircleRequest", isinstance(req, CircleRequest), type(req))
    chk("mode='pro_circle' — l'UNICO modo che i cerchi pro riconoscono",
        req.mode == "pro_circle", req.mode)
    chk("spec_key='recruit' — pesca circle_pro.RECRUIT dal catalogo",
        req.spec_key == "recruit", req.spec_key)
    chk("circle_context='recruit' — combacia con RECRUIT.box, niente warning "
        "di box divergente in run_pro",
        req.circle_context == circle_pro.RECRUIT.box, req.circle_context)
    chk("origin default '' quando il chiamante non lo passa (fail-closed — "
        "audit §2.2, non piu' cablato a 'princess' qui dentro)",
        req.origin == "", req.origin)
    chk("manifest_ref lasciato al default '' — run_pro lo risolve sullo spec "
        "(RECRUIT.manifest_ref=None, muto): non lo forziamo da qui",
        req.manifest_ref == "", req.manifest_ref)
    chk("session_id è un uuid non vuoto, unico ad ogni chiamata",
        bool(req.session_id) and len(req.session_id) >= 32, req.session_id)

    inputs = req.pro_inputs
    chiavi_attese = {p.key for p in circle_pro.RECRUIT.input_parts} | \
                    {s.key for s in circle_pro.RECRUIT.slots}
    chk("pro_inputs ha ESATTAMENTE le chiavi che RECRUIT si aspetta (non una in "
        "piu', non una in meno — calcolate dallo spec, non scritte a mano)",
        set(inputs.keys()) == chiavi_attese, (set(inputs.keys()), chiavi_attese))
    chk("inspector_verdict e' testo reso (rep.render()), non un dict grezzo",
        isinstance(inputs.get("inspector_verdict"), str) and len(inputs["inspector_verdict"]) > 0,
        type(inputs.get("inspector_verdict")))
    chk("recruiter_catalog contiene il modello finto passato",
        "gpt-5" in inputs.get("recruiter_catalog", ""), inputs.get("recruiter_catalog"))
    chk("env_models contiene la riga finta del cablaggio",
        "ELDER_PREMIUM_MODEL" in inputs.get("env_models", ""), inputs.get("env_models"))
    chk("K2 si e' stagato per davvero durante la chiamata (side effect verificato)",
        staging.read_one("k2") is not None, staging.read_one("k2"))

    print("[3b] origin — passthrough esplicito (quello che _handle_king_order fa davvero)")
    req_princ = asyncio.run(build_recruit_request(
        FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc),
        origin="princess"))
    chk("origin='princess' quando il chiamante lo passa esplicitamente "
        "(simula normalize_origin(order) su un ordine vero della Princess)",
        req_princ.origin == "princess", req_princ.origin)
    req_ignoto = asyncio.run(build_recruit_request(
        FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc),
        origin="qualcosa-di-non-riconosciuto"))
    chk("passthrough letterale, non validato qui — la validazione (fail-closed su "
        "un timbro sconosciuto) e' compito di normalize_origin PRIMA di chiamare, "
        "non duplicata qui",
        req_ignoto.origin == "qualcosa-di-non-riconosciuto", req_ignoto.origin)

    print("[3c] IL CANCELLO DEI PROVIDER, end-to-end (voce 118, blocco 3) — non "
          "basta che _render_catalog_for_elder SAPPIA filtrare ([1], senza "
          "'providers' non filtra): qui si prova che build_recruit_request lo "
          "COLLEGA davvero, calcola l'effettivo e lo passa dentro")
    doc_misto = {"ts": 1000.0, "catalog": [
        {"provider": "google", "model_id": "gemini-cancello-ok",
         "price_in": 1.0, "price_out": 3.0},
        # 'anthropic' non e' in FakeSmuggler.reachable_providers() (sopra:
        # deepseek/google/openrouter) — resta fuori per CAPACITA', a
        # prescindere da cosa dica `recruit_policy.json` per k2 (che lo
        # permette): l'intersezione lo esclude comunque, quindi il controllo
        # non dipende da come il file reale e' scritto oggi.
        {"provider": "anthropic", "model_id": "claude-cancello-fuori",
         "price_in": 1.0, "price_out": 3.0},
    ]}
    req_cancello = asyncio.run(build_recruit_request(
        FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc_misto)))
    catalogo_visto = req_cancello.pro_inputs.get("recruiter_catalog", "")
    chk("il modello di un provider RAGGIUNTO compare",
        "gemini-cancello-ok" in catalogo_visto, catalogo_visto)
    chk("il modello di un provider NON raggiunto NON compare — la capacita' del "
        "regno finto ha attraversato providers_effettivi() fino al render, non "
        "e' rimasta un parametro morto",
        "claude-cancello-fuori" not in catalogo_visto, catalogo_visto)
    chk("l'intestazione dichiara il filtro, non lo tace (stessa regola della "
        "vista a prezzo ignoto)",
        "only providers this realm can reach" in catalogo_visto.lower(),
        catalogo_visto)

    print("[3d] IL CANCELLO `denied`, end-to-end (voce 118, chiusa il 31/08 — "
          "estesa a QUESTA vista il 01/09, audit esterno rilievo 1): prima un "
          "modello vietato per NOME, vivo in catalogo e di provider permesso, "
          "restava candidato — il rifiuto arrivava solo al recruit_close, a "
          "riunione gia' finita. Qui si prova che build_recruit_request lo "
          "toglie PRIMA che l'Elder lo veda")
    import inspector
    # Policy iniettata sostituendo temporaneamente `inspector.load_recruit_policy`:
    # `build_recruit_request` la importa localmente a ogni chiamata (`from
    # inspector import ...` dentro la funzione), quindi la sostituzione sul
    # modulo la raggiunge. Non si usa la policy vera per non legare questo
    # controllo a UNA voce di oggi che un domani potrebbe sparire dal file —
    # la voce vera si prova a parte, sotto.
    policy_finta_denied = {"k2": {
        "providers": ["google", "openrouter"],
        "denied": [{"provider": "openrouter", "model": "vietato-per-nome",
                   "code": "POLICY_FREE", "why": "test end-to-end"}]}}
    originale = inspector.load_recruit_policy
    inspector.load_recruit_policy = lambda *a, **k: policy_finta_denied
    try:
        doc_denied = {"ts": 1000.0, "catalog": [
            {"provider": "google", "model_id": "gemini-passa-ok",
             "price_in": 1.0, "price_out": 3.0},
            # prezzo 0/0 apposta: e' il caso reale (openrouter free-tier) che
            # l'audit ha riprodotto finendo in cima alla pagina per prezzo.
            {"provider": "openrouter", "model_id": "vietato-per-nome",
             "price_in": 0.0, "price_out": 0.0},
        ]}
        req_denied = asyncio.run(build_recruit_request(
            FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc_denied)))
    finally:
        inspector.load_recruit_policy = originale
    catalogo_denied = req_denied.pro_inputs.get("recruiter_catalog", "")
    chk("il modello NON vietato compare",
        "gemini-passa-ok" in catalogo_denied, catalogo_denied)
    # ⚠ NON "vietato-per-nome" not in catalogo_denied: l'intestazione onesta
    # (riga sotto) lo NOMINA apposta, per dichiarare cosa ha escluso — un
    # controllo sul testo intero passerebbe per la ragione sbagliata (o
    # fallirebbe per la ragione giusta, come qui la prima volta che l'ho
    # scritto). La prova vera e' che non riceve una maniglia candidato.
    # ⚠ E "C02" da solo non basta: la frase finale del render cita SEMPRE
    # "(C01, C02 …)" come esempio di formato, a prescindere da quanti
    # candidati esistano — trovato girando questo stesso banco, non a
    # occhio. La tabella vera va isolata dal boilerplate prima di cercarci
    # dentro un riferimento.
    tabella_denied = catalogo_denied.split("Refer to a candidate")[0]
    chk("il modello VIETATO PER NOME non riceve una maniglia C.. — provider "
        "permesso, modello vivo in catalogo: solo 'denied' lo esclude, non "
        "il cancello dei provider (blocco 3, gia' chiuso)",
        "C02" not in tabella_denied and "1 candidates" in catalogo_denied,
        catalogo_denied)
    chk("l'intestazione dichiara il divieto per nome, non lo tace — stessa "
        "regola della riga sui provider qui sopra",
        "the king has denied" in catalogo_denied.lower()
        and "vietato-per-nome" in catalogo_denied,
        catalogo_denied)

    print("[3e] la voce vera di recruit_policy.json, end-to-end: "
          "openrouter/openai/gpt-oss-120b:free e' negato per k2 (POLICY_FREE)")
    doc_reale = {"ts": 1000.0, "catalog": [
        {"provider": "google", "model_id": "gemini-2.5-pro",
         "price_in": 1.0, "price_out": 3.0},
        {"provider": "openrouter", "model_id": "openai/gpt-oss-120b:free",
         "price_in": 0.0, "price_out": 0.0},
    ]}
    req_reale = asyncio.run(build_recruit_request(
        FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc_reale)))
    catalogo_reale = req_reale.pro_inputs.get("recruiter_catalog", "")
    tabella_reale = catalogo_reale.split("Refer to a candidate")[0]
    chk("sull'albero VERO il modello gratuito negato per k2 non riceve una "
        "maniglia candidato (nessun C02 vero): resta un solo candidato, google",
        "C02" not in tabella_reale and "1 candidates" in catalogo_reale,
        catalogo_reale)
    chk("...e l'intestazione dichiara esplicitamente quale modello ha "
        "escluso, per nome",
        "openrouter/openai/gpt-oss-120b:free" in catalogo_reale
        and "the king has denied" in catalogo_reale.lower(),
        catalogo_reale)

    print("[4] due chiamate -> due session_id diversi (nessuna coda si confonderebbe)")
    req2 = asyncio.run(build_recruit_request(
        FakeAlchemist(), FakeSmuggler(), staging, FakeCatalogStore(doc)))
    chk("session_id diversi fra due request successive",
        req.session_id != req2.session_id, (req.session_id, req2.session_id))

    print("[5] chains() SOLLEVA nella lettura per l'oracolo — degrada, non fa cadere "
          "la request (audit §2.1, seconda lettura, diversa da quella dentro "
          "k2_stage_and_inspect gia' coperta da test_k2_stage_and_inspect[8])")
    req_rotto = asyncio.run(build_recruit_request(
        FakeAlchemist(), SmugglerCheRompeSoloInQuestoPunto(), staging, FakeCatalogStore(doc)))
    chk("la request esce comunque, nessuna eccezione propagata",
        isinstance(req_rotto, CircleRequest), type(req_rotto))
    chk("lo slot env_models degrada a 'unavailable', non porta un traceback "
        "ne' un vuoto silenzioso",
        "unavailable" in req_rotto.pro_inputs.get("env_models", "").lower(),
        req_rotto.pro_inputs.get("env_models"))
    chk("gli altri due slot restano intatti — un accessorio rotto non deve "
        "costare il resto della busta",
        "gpt-5" in req_rotto.pro_inputs.get("recruiter_catalog", "") and
        len(req_rotto.pro_inputs.get("inspector_verdict", "")) > 0,
        req_rotto.pro_inputs)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

print("[6] _build_recruit_open (k2_commands.py) — audit §2.4: argomenti spuri rifiutati")
from kingdom_manifest import CommandError
from k2_commands import _build_recruit_open
chk("zero argomenti -> l'ordine trigger, sempre lo stesso",
    _build_recruit_open([]) == {"type": "recruit_open"}, _build_recruit_open([]))
try:
    _build_recruit_open(["pippo"])
    chk("un argomento spurio solleva CommandError invece di sparire in silenzio",
        False, "nessuna eccezione sollevata")
except CommandError:
    chk("un argomento spurio solleva CommandError invece di sparire in silenzio",
        True)

print(f"\n{ok} ok, {fail} fail")
raise SystemExit(1 if fail else 0)

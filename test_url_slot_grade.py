"""
test_url_slot_grade.py — i sei slot di grade di K2 prendono l'URL dal FORNITORE.

PERCHE' ESISTE. DA_FARE 158c (progetto recruited, consegna 0-B). I sei slot di
grade (Kid/Elder/Oracle, premium e standard) avevano un URL di default per
FIGURA: `KID_PREMIUM_BASE_URL` -> OpenAI, Oracle premium -> Anthropic, i tre
standard -> DeepSeek, qualunque fosse `_PROVIDER`. Cambiare fornitore senza
scrivere `_BASE_URL` mandava la chiave del fornitore nuovo all'URL vecchio. E'
la classe della N-env, che il 20/08 ha corretto `_resolve_extra_slot` e il
Consul ma non questi sei. In piu' due chiavi andavano dove non dovevano:
Elder premium ricadeva sulla chiave Gemini, Oracle premium usava sempre quella
Anthropic.

Cosa prova (ogni scenario e' un build VERO di K2, come al boot):
  1. con l'env di oggi, ognuno dei sei slot usa l'URL scritto nell'env — o,
     dove l'env non lo scrive, quello del suo fornitore;
  2. per ognuno dei sei: fornitore cambiato e `_BASE_URL` tolto -> URL del
     fornitore NUOVO, e sotto quel fornitore arriva solo la SUA chiave;
  3. un `_BASE_URL` esplicito vince sempre;
  4. fornitore fuori mappa e nessun URL: lo slot opzionale salta e lo dice,
     Elder e Oracle premium fermano K2 col motivo;
  5. Elder premium spostato su un fornitore senza chiave: K2 si ferma, invece
     di mandargli la chiave Gemini.
Sul codice di prima [2], [4] e [5] sono rossi: e' il controcampo.

Offline: chiavi finte DIVERSE per fornitore, solo nella memoria della sonda;
nessun file toccato, nessuna rete.
"""
import json
import os
import subprocess
import sys

_qui = os.path.dirname(os.path.abspath(__file__))

ok = fail = 0


def check(label, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  OK   {label}")
    else:
        fail += 1
        print(f"  FAIL {label} {extra}")


SEI = ("KID_PREMIUM", "KID_STANDARD", "ELDER_PREMIUM", "ELDER_STANDARD",
       "ORACLE_PREMIUM", "ORACLE_STANDARD")
# Il fornitore NUOVO di ogni slot in [2]: diverso da quello della figura, cosi'
# l'URL vecchio e quello giusto non possono coincidere per caso.
ALTRO = {"KID_PREMIUM": "mistral", "KID_STANDARD": "openrouter",
         "ELDER_PREMIUM": "openrouter", "ELDER_STANDARD": "mistral",
         "ORACLE_PREMIUM": "openrouter", "ORACLE_STANDARD": "mistral"}
URL_LEGACY = {"KID_PREMIUM": "KID_BASE_URL", "KID_STANDARD": "KID_FALLBACK_BASE_URL",
              "ELDER_PREMIUM": "ELDER_BASE_URL", "ELDER_STANDARD": "ELDER_FALLBACK_BASE_URL",
              "ORACLE_PREMIUM": "ORACLE_BASE_URL", "ORACLE_STANDARD": "ORACLE_FALLBACK_BASE_URL"}

SCENARI = {"oggi": {"guarda": [f"{s}_BASE_URL" for s in SEI] + [f"{s}_PROVIDER" for s in SEI]}}
for _s in SEI:
    SCENARI[f"cambia_{_s}"] = {"metti": {f"{_s}_PROVIDER": ALTRO[_s]},
                               "togli": [f"{_s}_BASE_URL", URL_LEGACY[_s]]}
SCENARI["url_esplicito"] = {"metti": {"KID_STANDARD_PROVIDER": "openrouter",
                                      "KID_STANDARD_BASE_URL": "https://esempio.invalid/v1"}}
SCENARI["ignoto_opzionale"] = {"metti": {"KID_STANDARD_PROVIDER": "nessuno"},
                               "togli": ["KID_STANDARD_BASE_URL", "KID_FALLBACK_BASE_URL"]}
SCENARI["ignoto_elder"] = {"metti": {"ELDER_PREMIUM_PROVIDER": "nessuno"},
                           "togli": ["ELDER_PREMIUM_BASE_URL", "ELDER_BASE_URL"]}
SCENARI["ignoto_oracle"] = {"metti": {"ORACLE_PREMIUM_PROVIDER": "nessuno"},
                            "togli": ["ORACLE_PREMIUM_BASE_URL", "ORACLE_BASE_URL"]}
SCENARI["elder_senza_chiave"] = {"metti": {"ELDER_PREMIUM_PROVIDER": "openrouter"},
                                 "togli": ["ELDER_PREMIUM_BASE_URL", "ELDER_BASE_URL",
                                           "OPENROUTER_API_KEY"]}

# La sonda gira in un processo suo: `import circle_dragon` carica gli env di K2
# in os.environ come al boot, e non deve sporcare questo processo.
_SONDA = r"""
import os, sys, io, json, logging, contextlib, importlib
albero, scenari = sys.argv[1], json.loads(sys.argv[2])
sys.path.insert(0, albero); os.chdir(albero)
os.environ["KINGDOM_MOCK"] = "1"
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    importlib.import_module("circle_dragon")
# 27/09 (plancia.md D7) — nell'immagine gli env non ci sono (.dockerignore), e
# senza `*_MODEL` nessuno dei sei slot dichiarava la sua riga: 13 rossi che
# misuravano l'ambiente, non il codice. Se l'env del progetto manca, il banco si
# da' i SUOI modelli; se c'e', vince l'env (setdefault). Lo dice in uscita.
env_progetto = any(os.path.exists(n) for n in (".env.k2models", "_env.k2models"))
for k, v in {"KID_PREMIUM_MODEL": "gpt-4o", "KID_PREMIUM_PROVIDER": "openai",
             "KID_STANDARD_MODEL": "mistral-large-latest", "KID_STANDARD_PROVIDER": "mistral",
             "ELDER_PREMIUM_MODEL": "gemini-2.5-pro", "ELDER_PREMIUM_PROVIDER": "gemini",
             "ELDER_STANDARD_MODEL": "meta-llama/llama-4-maverick",
             "ELDER_STANDARD_PROVIDER": "openrouter",
             "ORACLE_PREMIUM_MODEL": "claude-sonnet-4-6", "ORACLE_PREMIUM_PROVIDER": "anthropic",
             "ORACLE_STANDARD_MODEL": "deepseek-v4-pro", "ORACLE_STANDARD_PROVIDER": "deepseek"}.items():
    os.environ.setdefault(k, v)
for p in ("deepseek", "mistral", "openrouter", "openai", "gemini", "anthropic",
          "cohere", "groq", "dashscope"):
    os.environ[f"{p.upper()}_API_KEY"] = f"key-{p}"
import circle_smuggler as cs
eventi = []
_reg, _decl, _add = cs.TheSmuggler.register_model, cs.TheSmuggler.declare_slot, cs.RateLimitGovernor.add_keys
def reg(self, spec, key=None):
    k = _reg(self, spec, key)
    eventi.append(["reg", k, spec.model_id, spec.provider, spec.base_url])
    return k
def decl(self, k, slot):
    eventi.append(["decl", k, slot])
    return _decl(self, k, slot)
def add(self, provider, cfg):
    for c in cfg:
        eventi.append(["key", provider, c.get("key")])
    return _add(self, provider, cfg)
cs.TheSmuggler.register_model, cs.TheSmuggler.declare_slot, cs.RateLimitGovernor.add_keys = reg, decl, add
righe = []
class _Presa(logging.Handler):
    def emit(self, rec):
        righe.append(rec.getMessage())
logging.getLogger().addHandler(_Presa()); logging.getLogger().setLevel(logging.INFO)
S = importlib.import_module("circle_smuggler_setup")
base = dict(os.environ)
esiti = {}
for nome, sc in scenari.items():
    os.environ.clear(); os.environ.update(base)
    for k in sc.get("togli", []):
        os.environ.pop(k, None)
    os.environ.update(sc.get("metti", {}))
    del eventi[:]; del righe[:]
    errore = None
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            S.build_smuggler()
    except Exception as e:
        errore = f"{type(e).__name__}: {e}"
    esiti[nome] = {"eventi": list(eventi), "righe": list(righe), "errore": errore,
                   "env": {k: os.environ.get(k, "") for k in sc.get("guarda", [])}}
print("@@SONDA@@" + json.dumps({"esiti": esiti, "urls": S._PROVIDER_URLS,
                                "env_progetto": env_progetto}))
"""


def slot_di(eventi):
    """slot -> {model, provider, url}: la registrazione che precede la sua
    dichiarazione. Conta la PRIMA dichiarazione di ogni slot: ELDER_PREMIUM_MODEL
    e' dichiarata anche dalla Musa, che viene dopo."""
    ultimo, visti = {}, {}
    for e in eventi:
        if e[0] == "reg":
            ultimo[e[1]] = e
        elif e[0] == "decl" and e[2] and e[2].endswith("_MODEL"):
            nome = e[2][:-len("_MODEL")]
            if nome in SEI and nome not in visti and e[1] in ultimo:
                r = ultimo[e[1]]
                visti[nome] = {"model": r[2], "provider": r[3], "url": r[4]}
    return visti


def chiavi_sotto(eventi, provider):
    return sorted({e[2] for e in eventi if e[0] == "key" and e[1] == provider})


try:
    p = subprocess.run([sys.executable, "-c", _SONDA, _qui, json.dumps(SCENARI)],
                       capture_output=True, text=True, timeout=300)
    uscita = p.stdout + p.stderr
except subprocess.TimeoutExpired:
    uscita = "timeout"
dati = next((json.loads(r[len("@@SONDA@@"):]) for r in uscita.splitlines()
             if r.startswith("@@SONDA@@")), None)

print("\n0) La sonda costruisce K2")
check("la sonda ha risposto", dati is not None, f"-> {uscita[-800:]}")
if dati is None:
    print(f"\n{'=' * 52}\n  {ok} passati, {fail} falliti\n{'=' * 52}")
    sys.exit(1)
E, URLS = dati["esiti"], dati["urls"]

print("\n1) L'env di oggi: ogni slot usa l'URL che l'env scrive, o quello del suo fornitore")
print("   env del progetto: " + ("trovato accanto al banco" if dati.get("env_progetto") else
      "ASSENTE (es. nell'immagine) — i sei slot usano i modelli del banco, gli URL "
      "vengono dai fornitori"))
oggi = E["oggi"]
check("oggi: K2 si costruisce", oggi["errore"] is None, f"-> {oggi['errore']}")
slot = slot_di(oggi["eventi"])
for s in SEI:
    v = slot.get(s)
    check(f"oggi: {s} e' registrato", v is not None, f"-> {sorted(slot)}")
    if v is None:
        continue
    scritto = oggi["env"].get(f"{s}_BASE_URL", "")
    atteso = scritto or URLS.get(v["provider"])
    check(f"oggi: {s} -> {atteso}", v["url"] == atteso,
          f"-> {v['url']} (provider {v['provider']})")

print("\n2) Fornitore cambiato, _BASE_URL tolto: URL e chiave del fornitore NUOVO")
for s in SEI:
    r = E[f"cambia_{s}"]
    nuovo = ALTRO[s]
    check(f"{s}={nuovo}: K2 si costruisce", r["errore"] is None, f"-> {r['errore']}")
    v = slot_di(r["eventi"]).get(s)
    check(f"{s}={nuovo}: lo slot e' registrato", v is not None)
    if v is None:
        continue
    check(f"{s}={nuovo}: provider {nuovo}", v["provider"] == nuovo, f"-> {v['provider']}")
    check(f"{s}={nuovo}: URL {URLS[nuovo]}", v["url"] == URLS[nuovo], f"-> {v['url']}")
    sotto = chiavi_sotto(r["eventi"], nuovo)
    check(f"{s}={nuovo}: sotto '{nuovo}' c'e' solo key-{nuovo}", sotto == [f"key-{nuovo}"],
          f"-> {sotto}")

print("\n3) Un _BASE_URL esplicito vince sempre")
r = E["url_esplicito"]
v = slot_di(r["eventi"]).get("KID_STANDARD")
check("KID_STANDARD con URL scritto: l'URL e' quello scritto",
      v is not None and v["url"] == "https://esempio.invalid/v1", f"-> {v}")

print("\n4) Fornitore fuori mappa, nessun URL")
r = E["ignoto_opzionale"]
check("slot opzionale (KID_STANDARD): K2 si costruisce", r["errore"] is None, f"-> {r['errore']}")
check("slot opzionale: KID_STANDARD NON e' registrato",
      "KID_STANDARD" not in slot_di(r["eventi"]), f"-> {slot_di(r['eventi']).get('KID_STANDARD')}")
check("slot opzionale: il salto e' dichiarato nel log",
      any("KID_STANDARD" in x and "_PROVIDER_URLS" in x for x in r["righe"]))
for nome, s in (("ignoto_elder", "ELDER_PREMIUM"), ("ignoto_oracle", "ORACLE_PREMIUM")):
    r = E[nome]
    check(f"slot obbligatorio ({s}): K2 si ferma e nomina lo slot",
          r["errore"] is not None and s in r["errore"], f"-> {r['errore']}")

print("\n5) Elder premium su un fornitore senza chiave: niente chiave Gemini al posto suo")
r = E["elder_senza_chiave"]
check("K2 si ferma e chiede la chiave giusta",
      r["errore"] is not None and "OPENROUTER_API_KEY" in r["errore"], f"-> {r['errore']}")
sotto = chiavi_sotto(r["eventi"], "openrouter")
check("sotto 'openrouter' non arriva la chiave Gemini", "key-gemini" not in sotto, f"-> {sotto}")

print(f"\n{'=' * 52}\n  {ok} passati, {fail} falliti\n{'=' * 52}")
sys.exit(1 if fail else 0)

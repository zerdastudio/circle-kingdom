#!/usr/bin/env python3
"""
test_elder_tetto.py — banco offline, zero rete, zero chiavi vere.

D15 della plancia (05/10): l'Elder premium di K2 (`gemini-2.5-pro`) finiva la
PRIMA chiamata di ogni turno senza testo. Il ragionamento si mangiava
`max_tokens` (2045 token pensati su 2048), la chiamata si pagava, e poi si
ritentava a 4096 o si passava al ripiego: il 40-44% del costo di un cerchio
premium. Il Re (05/10) ha scelto due leve, tutte e due nell'env:
  - il MARGINE per pensare, sopra i token che l'Elder puo' scrivere
    (`ELDER_PREMIUM_REASONING_HEADROOM`, leva che esisteva gia', default 0);
  - un TETTO al ragionamento (`ELDER_PREMIUM_EXTRA_BODY_JSON`, nuovo: gemello
    di `{RUOLO}_MODEL_{N}_EXTRA_BODY_JSON` di K1).

  [1] senza le due righe non cambia niente: corpo e margine di prima
  [2] con le righe: tetto e margine arrivano all'Elder premium, e solo a lui
  [3] una riga sbagliata si DICHIARA e si ignora: lo slot resta
  [4] sul filo: `max_tokens` = quanto scrive + margine, il tetto nel corpo, UNA chiamata
  [5] l'env modello dichiara le due righe (SALTATO se il file non c'e', come nell'immagine)

Uso:  python3 test_elder_tetto.py     (exit 0 = tutto verde)
"""
import asyncio
import json
import logging
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ESITI = []
SALTATI = []


def check(ok, testo, extra=""):
    ESITI.append((testo, bool(ok)))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


def salta(testo, perche):
    SALTATI.append(testo)
    print(f"  SALTATO {testo}   [{perche}]")


def head(n, titolo):
    print(f"\n[{n}] {titolo}")


BASE = {"ANTHROPIC_API_KEY": "x", "OPENAI_API_KEY": "x", "GEMINI_API_KEY": "x",
        "DEEPSEEK_API_KEY": "x", "MISTRAL_API_KEY": "x", "OPENROUTER_API_KEY": "x",
        "COHERE_API_KEY": "x", "DASHSCOPE_API_KEY": "x", "GROQ_API_KEY": "x"}
K2_MODELS = {"KID_PREMIUM_MODEL": "gpt-4o", "KID_PREMIUM_PROVIDER": "openai",
             "KID_STANDARD_MODEL": "mistral-large-latest", "KID_STANDARD_PROVIDER": "mistral",
             "ELDER_PREMIUM_MODEL": "gemini-2.5-pro", "ELDER_PREMIUM_PROVIDER": "google",
             "ELDER_STANDARD_MODEL": "meta-llama/llama-4-maverick",
             "ELDER_STANDARD_PROVIDER": "openrouter",
             "ORACLE_PREMIUM_MODEL": "claude-sonnet-4-6", "ORACLE_PREMIUM_PROVIDER": "anthropic",
             "ORACLE_STANDARD_MODEL": "deepseek-v4-pro", "ORACLE_STANDARD_PROVIDER": "deepseek",
             "CIRCLE_FALLBACK_1_MODEL": "deepseek-v4-pro", "CIRCLE_FALLBACK_1_PROVIDER": "deepseek",
             "CIRCLE_FALLBACK_2_MODEL": "mistral-large-latest",
             "CIRCLE_FALLBACK_2_PROVIDER": "mistral",
             "CONSUL_API_KEY": "x", "CONSUL_MODEL": "command-r-08-2024",
             "CONSUL_PROVIDER": "cohere"}
RIGHE = {"ELDER_PREMIUM_REASONING_HEADROOM": "2048",
         "ELDER_PREMIUM_EXTRA_BODY_JSON": '{"reasoning_effort": "low"}'}
TETTO = {"reasoning_effort": "low"}


class _Presa(logging.Handler):
    def __init__(self):
        super().__init__(logging.INFO)
        self.righe = []

    def emit(self, rec):
        self.righe.append(rec.getMessage())


def build_k2(extra):
    for k in list(os.environ):
        if (k.endswith(("_MODEL", "_PROVIDER", "_API_KEY", "_BASE_URL", "_EXTRA_BODY_JSON",
                        "_REASONING_HEADROOM")) or k == "K2_GRADE"):
            del os.environ[k]
    os.environ.update(BASE)
    os.environ.update(K2_MODELS)
    os.environ.update(extra)
    for m in ("circle_smuggler_setup", "circle_smuggler"):
        sys.modules.pop(m, None)
    import circle_smuggler_setup as css
    presa = _Presa()
    lg = logging.getLogger("Kingdom2.SmugSetup")
    lg.addHandler(presa)
    lg.setLevel(logging.INFO)
    lg.propagate = False
    try:
        sm = css.build_smuggler()
    finally:
        lg.removeHandler(presa)
    return sm, presa.righe


def elder_premium(sm):
    righe = [r for r in sm.chains()
             if r["role"] == "elder" and r["slot"] in ("ELDER_PREMIUM_MODEL", "ELDER_MODEL")]
    return sm.models.get(righe[0]["registry_key"]) if righe else None, (righe[0]["registry_key"] if righe else None)


def t1_senza_righe():
    head(1, "Senza le due righe non cambia niente")
    sm, _ = build_k2({})
    spec, _ = elder_premium(sm)
    check(spec is not None, "lo slot dell'Elder premium c'e'")
    check(spec is not None and spec.extra_body is None,
          "nessun extra_body: il corpo della richiesta resta byte per byte quello di prima",
          getattr(spec, "extra_body", None))
    check(spec is not None and spec.reasoning_headroom == 0,
          "margine 0: sul filo va esattamente il max_tokens richiesto",
          getattr(spec, "reasoning_headroom", None))


def t2_con_righe():
    head(2, "Con le righe: tetto e margine all'Elder premium, e solo a lui")
    sm, log = build_k2(RIGHE)
    spec, chiave = elder_premium(sm)
    check(spec is not None and spec.extra_body == TETTO,
          "l'Elder premium porta il tetto: {\"reasoning_effort\": \"low\"}",
          getattr(spec, "extra_body", None))
    check(spec is not None and spec.reasoning_headroom == 2048,
          "...e il margine misurato, 2048", getattr(spec, "reasoning_headroom", None))
    altri = sorted(k for k, s in sm.models.items()
                   if k != chiave and s.extra_body and s.model_id != "gemini-2.5-pro-muse")
    check(not altri,
          "nessun altro modello cambia corpo (la Musa ha il suo, da prima)", altri)
    check(any("Elder premium slot: extra_body" in r for r in log),
          "l'avvio lo dice in una riga (`Elder premium slot: extra_body …`)",
          [r for r in log if "Elder premium" in r])


def t3_riga_sbagliata():
    head(3, "Una riga sbagliata si dichiara e si ignora: lo slot resta")
    for valore, cosa in (("{not json", "JSON non valido"), ('["low"]', "JSON che non e' un oggetto"),
                         ("{}", "oggetto vuoto")):
        sm, log = build_k2({"ELDER_PREMIUM_EXTRA_BODY_JSON": valore})
        spec, _ = elder_premium(sm)
        check(spec is not None and spec.extra_body is None,
              f"{cosa}: lo slot resta, senza extra_body", getattr(spec, "extra_body", None))
        check(any("ELDER_PREMIUM_EXTRA_BODY_JSON" in r for r in log),
              f"{cosa}: ...e l'avvio lo DICE (un errore muto lo farebbe credere applicato)",
              [r for r in log if "ELDER_PREMIUM" in r])


class _Trasporto:
    def __init__(self):
        self.filo = []

    async def __call__(self, spec, api_key, messages, schema, tools, max_tokens):
        self.filo.append((spec.model_id, max_tokens, spec.extra_body))
        return {"choices": [{"finish_reason": "stop", "message": {"content": "The Elder speaks."}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}}


async def t4_sul_filo():
    head(4, "Sul filo: max_tokens = scrittura + margine, il tetto nel corpo, UNA chiamata")
    sm, _ = build_k2(RIGHE)
    t = _Trasporto()
    sm.default_transport = t
    for k in list(sm.transports):
        sm.transports[k] = t
    r = await sm.acomplete("elder", [{"role": "user", "content": "x"}], max_tokens=2048)
    check(bool(t.filo) and t.filo[0][0] == "gemini-2.5-pro",
          "la prima chiamata va all'Elder premium", t.filo[:1])
    check(bool(t.filo) and t.filo[0][1] == 4096,
          "max_tokens sul filo = 2048 che puo' scrivere + 2048 per pensare",
          t.filo[0][1] if t.filo else None)
    check(bool(t.filo) and t.filo[0][2] == TETTO,
          "e il tetto viaggia nel corpo della richiesta", t.filo[0][2] if t.filo else None)
    check(len(t.filo) == 1 and r.get("content") == "The Elder speaks.",
          "una chiamata sola, riuscita: niente piu' chiamata a vuoto da pagare",
          [f[:2] for f in t.filo])


def t5_env_modello():
    head(5, "L'env modello dichiara le due righe")
    percorso = next((os.path.join(HERE, n) for n in (".env.k2models", "_env.k2models")
                     if os.path.exists(os.path.join(HERE, n))), None)
    if percorso is None:
        for testo in ("ELDER_PREMIUM_REASONING_HEADROOM e' un intero positivo",
                      "ELDER_PREMIUM_EXTRA_BODY_JSON e' un oggetto JSON con reasoning_effort"):
            salta(testo, ".env.k2models non e' accanto al banco: .dockerignore lo tiene fuori dall'immagine")
        return
    valori = {}
    for riga in open(percorso, encoding="utf-8"):
        riga = riga.strip()
        if not riga or riga.startswith("#") or "=" not in riga:
            continue
        k, v = riga.split("=", 1)
        valori[k.strip()] = v.strip()
    h = valori.get("ELDER_PREMIUM_REASONING_HEADROOM", "")
    check(h.isdigit() and int(h) > 0, "ELDER_PREMIUM_REASONING_HEADROOM e' un intero positivo", h)
    try:
        eb = json.loads(valori.get("ELDER_PREMIUM_EXTRA_BODY_JSON", ""))
    except Exception:
        eb = None
    check(isinstance(eb, dict) and "reasoning_effort" in eb,
          "ELDER_PREMIUM_EXTRA_BODY_JSON e' un oggetto JSON con reasoning_effort", eb)


async def main():
    print("=" * 74)
    print("BANCO — D15: il tetto e il margine dell'Elder premium di K2")
    print("=" * 74)
    for sezione in (t1_senza_righe, t2_con_righe, t3_riga_sbagliata, t4_sul_filo, t5_env_modello):
        try:
            esito = sezione()
            if asyncio.iscoroutine(esito):
                await esito
        except Exception as e:
            check(False, f"{sezione.__name__}: la sezione e' esplosa ({type(e).__name__}: {e})")
    falliti = [n for n, ok in ESITI if not ok]
    print("\n" + "=" * 74)
    if falliti:
        print(f"{len(ESITI) - len(falliti)} ok, {len(falliti)} FALLITI:")
        for n in falliti:
            print(f"  - {n}")
        return 1
    if SALTATI:
        print(f"{len(SALTATI)} controlli SALTATI (file modello assenti qui: li misura la plancia sui file vivi)")
    print(f"{len(ESITI)} controlli — TUTTO VERDE")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

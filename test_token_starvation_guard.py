#!/usr/bin/env python3
"""
Banco dell'INVARIANTE DEL BUDGET DI TOKEN.

Il Regno assume una cosa sola, e la scrive: `max_tokens` e' "quanto il modello
e' AUTORIZZATO A SCRIVERE" (circle.py, sul tetto del seme del Super: «un
verdetto non puo' essere piu' lungo di quanto il modello sia autorizzato a
scrivere, cioe' CIRCLE_MAX_TOKENS token»). Da quella frase il progetto deriva
altre soglie.

Sul filo, pero', `max_tokens` di un endpoint OpenAI-compat limita
RAGIONAMENTO + SCRITTURA insieme. Per un modello che ragiona la parte
scrivibile puo' essere zero — ed e' stata zero: misurato il 01/08 due volte,
gemini-2.5-pro con budget 2048 ha consumato 2045 token pensando e ne ha
scritti 0, una volta in una sonda e una volta DENTRO un Training Circle vero.

Il guasto era triplo e tutto silenzioso:
  1. il grade pagato veniva declassato a meta' cerchio;
  2. il breaker segnava un fallimento contro un modello SANO, che dopo
     SMUG_CB_FAILS usciva dalla catena per SMUG_CB_COOLDOWN secondi;
  3. `finish_reason` — l'unico segnale che distingue "non ha avuto spazio" da
     "non ha voluto rispondere" — non era letto da NESSUNA riga del progetto.

Questo banco tiene ferme le tre cose. Offline, nessuna chiave, nessuna rete.
"""
import asyncio
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp()
os.environ.setdefault("TEMPLE_ROOT", _TMP)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

VERDE, ROSSO, GRIGIO, FINE = "\033[92m", "\033[91m", "\033[2m", "\033[0m"
_esiti = []


def chk(nome, ok, dettaglio=""):
    _esiti.append((nome, bool(ok)))
    print(f"  {VERDE + 'ok  ' + FINE if ok else ROSSO + 'FAIL' + FINE} {nome}"
          + (f"  {GRIGIO}[{dettaglio}]{FINE}" if dettaglio else ""))


def testa(t):
    print(f"\n{t}")


import circle_smuggler as cs


def risposta(testo=None, motivo="stop", prompt=100, completion=50, totale=None):
    return {"choices": [{"finish_reason": motivo, "message": {"content": testo}}],
            "usage": {"prompt_tokens": prompt, "completion_tokens": completion,
                      "total_tokens": totale if totale is not None else prompt + completion}}


AFFAMATA = risposta(None, "length", prompt=680, completion=0, totale=2725)


class Trasporto:
    def __init__(self, seq):
        self.seq = list(seq)
        self.filo = []

    async def __call__(self, spec, api_key, messages, schema, tools, max_tokens):
        self.filo.append((spec.model_id, max_tokens))
        return self.seq.pop(0) if self.seq else risposta("coda")


def costruisci(seq, headroom=0):
    t = Trasporto(seq)
    sm = cs.TheSmuggler(transport=t)
    sm.governor.add_keys("openai", [{"key": "k", "rpm": 99999,
                                     "tpm": 99999999, "rpd": 999999}])
    sm.register_model(cs.ModelSpec(model_id="premium", provider="openai",
                                   rates={"input": 1.0, "output": 1.0},
                                   tier=cs.Tier.PAID, reasoning_headroom=headroom))
    sm.register_model(cs.ModelSpec(model_id="ripiego", provider="openai",
                                   rates={"input": 1.0, "output": 1.0}, tier=cs.Tier.PAID))
    sm.register_role("elder", free_chain=["ripiego"], paid_chain=["premium"], budget=1000.0)
    return sm, t


async def gira(seq, headroom=0, max_tokens=2048):
    sm, t = costruisci(seq, headroom)
    try:
        r = await asyncio.wait_for(
            sm.acomplete("elder", [{"role": "user", "content": "x"}],
                         max_tokens=max_tokens), timeout=15)
        return r, t, sm, None
    except asyncio.TimeoutError:
        return None, t, sm, "CICLO INFINITO"
    except Exception as e:
        return None, t, sm, e


# ── 1. IL RILEVATORE ─────────────────────────────────────────────────────────
def suite_rilevatore():
    testa("[1] Fame di token != rifiuto: il rilevatore distingue")

    class U:
        def __init__(self, b=0, r=0):
            self.completion_base = b
            self.completion_reasoning = r

    casi = [
        ("il caso misurato: length, 0 completion, totale alto", AFFAMATA, U(0, 0), True),
        ("length con ragionamento dichiarato", risposta(None, "length"), U(0, 900), True),
        ("length ma qualcosa ha scritto", risposta("mezzo", "length"), U(500, 0), True),
        ("forma Anthropic: stop_reason=max_tokens",
         {"stop_reason": "max_tokens", "usage": {"prompt_tokens": 10, "total_tokens": 900}},
         U(0, 0), True),
        # I NEGATIVI contano quanto i positivi: se tutto sembrasse fame, il
        # ritentativo scatterebbe su rifiuti e filtri, pagando due volte per
        # niente.
        ("stop + vuoto = rifiuto, NON fame", risposta(None, "stop", completion=0), U(0, 0), False),
        ("content_filter", risposta(None, "content_filter"), U(0, 0), False),
        ("nessun finish_reason", {"usage": {}}, U(0, 0), False),
        ("raw non-dict", "spazzatura", U(0, 0), False),
        ("choices non-dict (proxy)", {"choices": ["x"]}, U(0, 0), False),
    ]
    for nome, raw, u, atteso in casi:
        chk(f"{nome} -> {atteso}", cs._is_starved(raw, u) is atteso)

    # `finish_reason` DEVE essere letto: e' l'unico segnale che separa le due
    # cause, e prima di questa correzione non lo leggeva nessuno.
    src = "\n".join(l.split("#")[0] for l in
                    open("circle_smuggler.py", encoding="utf-8").read().split("\n"))
    chk("finish_reason e' letto dal codice, non solo nominato nei commenti",
        "finish_reason" in src)


# ── 2. L'INVARIANTE ──────────────────────────────────────────────────────────
async def suite_invariante():
    testa("[2] max_tokens di chi chiama = quanto il modello puo' SCRIVERE")
    for richiesti in (256, 2048, 8192):
        _, t, _, err = await gira([risposta("ok")], headroom=0, max_tokens=richiesti)
        chk(f"headroom=0: sul filo passa esattamente {richiesti}",
            not err and t.filo and t.filo[0][1] == richiesti,
            f"filo={t.filo[0][1] if t.filo else None}")
    _, t, _, err = await gira([risposta("ok")], headroom=4096, max_tokens=2048)
    chk("headroom dichiarato: il filo riceve richiesta + margine",
        not err and t.filo[0][1] == 2048 + 4096, f"filo={t.filo[0][1] if t.filo else None}")


# ── 3. IL RIMEDIO SULL'ASSE GIUSTO ───────────────────────────────────────────
async def suite_rimedio():
    testa("[3] A un modello affamato si da' stanza, non lo si sostituisce")
    r, t, sm, err = await gira([AFFAMATA, risposta("ok")])
    chk("affamato una volta: risponde ANCORA il modello del grade",
        not err and r and r["model_used"] == "premium",
        f"model_used={r['model_used'] if r else err}")
    chk("il secondo tentativo e' sullo STESSO modello, con piu' stanza",
        len(t.filo) == 2 and t.filo[0][0] == t.filo[1][0] == "premium"
        and t.filo[1][1] > t.filo[0][1], f"filo={t.filo}")
    # Il danno peggiore era questo: un modello sano che accumula fallimenti.
    chk("la fame NON conta come fallimento del modello (breaker intatto)",
        not sm.breaker.is_open("premium")
        and sm.breaker._state.get("premium", [0, 0])[0] == 0,
        f"stato breaker={sm.breaker._state.get('premium')}")
    chk("il tentativo affamato resta VISIBILE negli attempts",
        r and any("starved" in a for a in r["attempts"]),
        str(r["attempts"]) if r else "-")

    # CONTROPROVA: senza, "non declassa mai" passerebbe anche se il
    # declassamento fosse rotto del tutto.
    r2, t2, sm2, err2 = await gira([AFFAMATA, AFFAMATA, risposta("dal ripiego")])
    chk("affamato DUE volte: allora si', declassa",
        not err2 and r2 and r2["model_used"] == "ripiego",
        f"model_used={r2['model_used'] if r2 else err2}")
    chk("e a quel punto il breaker segna il fallimento",
        sm2.breaker._state.get("premium", [0, 0])[0] == 1,
        f"stato breaker={sm2.breaker._state.get('premium')}")

    # Un vuoto NON affamato deve comportarsi come sempre: modello successivo,
    # subito, senza ritentativi.
    r3, t3, sm3, err3 = await gira([risposta(None, "stop", completion=0), risposta("ok")])
    chk("vuoto non affamato: nessun ritentativo, si passa oltre",
        not err3 and r3 and r3["model_used"] == "ripiego" and len(t3.filo) == 2,
        f"filo={t3.filo}")


# ── 4. LA CATENA TERMINA SEMPRE ──────────────────────────────────────────────
async def suite_terminazione():
    testa("[4] Il ritentativo non puo' diventare un ciclo infinito")
    # Il ciclo e' passato da `for` a indice per permettere il ritentativo: se
    # un percorso dimentica di avanzare, il daemon si pianta invece di dare
    # errore. Qui ogni modello e' affamato per sempre.
    r, t, _, err = await gira([AFFAMATA] * 20)
    chk("tutti affamati: la catena si esaurisce e solleva",
        isinstance(err, Exception) and err != "CICLO INFINITO",
        type(err).__name__ if isinstance(err, Exception) else str(err))
    chk("ogni modello e' stato provato al massimo due volte",
        len(t.filo) == 4, f"chiamate al filo={len(t.filo)}: {t.filo}")
    # e ogni altro percorso di guasto deve comunque avanzare
    class Esplode:
        def __init__(self): self.n = 0
        async def __call__(self, spec, api_key, messages, schema, tools, max_tokens):
            self.n += 1
            raise RuntimeError("boom")
    tr = Esplode()
    sm = cs.TheSmuggler(transport=tr)
    sm.governor.add_keys("openai", [{"key": "k", "rpm": 99999, "tpm": 99999999, "rpd": 999999}])
    for m in ("premium", "ripiego"):
        sm.register_model(cs.ModelSpec(model_id=m, provider="openai",
                                       rates={"input": 1.0, "output": 1.0}, tier=cs.Tier.PAID))
    sm.register_role("elder", free_chain=["ripiego"], paid_chain=["premium"], budget=1000.0)
    try:
        await asyncio.wait_for(sm.acomplete("elder", [{"role": "user", "content": "x"}],
                                            max_tokens=256), timeout=15)
        esito = "nessun errore"
    except asyncio.TimeoutError:
        esito = "CICLO INFINITO"
    except Exception as e:
        esito = type(e).__name__
    chk("anche il percorso di errore HTTP avanza e termina",
        esito == "RuntimeError" and tr.n == 2, f"{esito}, chiamate={tr.n}")


async def main():
    print("=" * 70)
    print("BANCO — invariante del budget di token e fame di ragionamento")
    print("=" * 70)
    suite_rilevatore()
    await suite_invariante()
    await suite_rimedio()
    await suite_terminazione()
    print("\n" + "=" * 70)
    falliti = [n for n, ok in _esiti if not ok]
    if falliti:
        print(f"{ROSSO}{len(falliti)} CONTROLLI FALLITI:{FINE}")
        for n in falliti:
            print(f"  - {n}")
        return 1
    print(f"{VERDE}{len(_esiti)} controlli -- TUTTO VERDE{FINE}")
    return 0


import shutil as _shutil


if __name__ == "__main__":
    _code = 1
    try:
        _code = asyncio.run(main())
    except SystemExit as _exit:
        _code = _exit.code
        raise
    finally:
        if _code in (None, 0):
            _shutil.rmtree(_TMP, ignore_errors=True)
        else:
            print(f"  (the run's files stay in {_TMP})")
    sys.exit(_code)

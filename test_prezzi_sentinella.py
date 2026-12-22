#!/usr/bin/env python3
"""
test_prezzi_sentinella.py — banco offline, zero rete, zero chiavi, zero LLM.

COSA DIFENDE (§B(a)). I router meta di OpenRouter (`openrouter/auto`, `fusion`,
`pareto-code`…) dichiarano `-1` per token: non e' un prezzo basso, e' «qui il
prezzo non si puo' dire». `recruiter._to_per_million` moltiplicava e basta,
quindi la sentinella usciva **`-1000000.0`** e viaggiava nel catalogo, nello
store e nelle sue due copie.

⚠ PERCHE' UN BANCO SEPARATO DA `test_alchimista_prezzi`: quello prova che
l'Alchimista **si difende** da un prezzo finto, e passava (9/9 verde) mentre il
difetto era vivo — la difesa a valle non dice niente su cosa produce la
sorgente. Questo prova l'altra meta': che la sorgente **smetta di produrlo**.
Una difesa verde a valle di una sorgente che mente e' il modo in cui un difetto
sopravvive a una suite intera.

  [1] LA SCALA NON SI APPLICA A CIO' CHE NON E' UNA MISURA
  [2] LO ZERO NON E' UNA SENTINELLA (17 modelli su 411 costano davvero zero)
  [3] `None` RESTA `None`: assente e impossibile non si confondono
  [4] IL SECONDO FRONTE: nessun falso `price_changed` nel diff dello store
  [5] I TRE LETTORI A VALLE NON SI TOCCANO, e continuano a vedere la sentinella
  [6] IL CATALOGO E' JSON VALIDO ANCHE SE UN PROVIDER MANDA `NaN`

Uso:  python3 test_prezzi_sentinella.py     (exit 0 = tutto verde)
"""
import asyncio
import json
import logging
import math
import os
import shutil
import sys
import tempfile

logging.disable(logging.CRITICAL)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import recruiter as R                                              # noqa: E402
from recruit_catalog_store import CatalogStore, catalog_diff       # noqa: E402

FAILURES = []
_TMP = tempfile.mkdtemp(prefix="prezzi_sentinella_")


def check(cond, msg, extra=""):
    print(("  ok   " if cond else "  FAIL ") + msg + (f"  {extra}" if not cond else ""))
    if not cond:
        FAILURES.append(msg)
    return bool(cond)


def _or_get(modelli):
    """Un OpenRouter finto che risponde con la forma REALE di `/api/v1/models`:
    i prezzi sono STRINGHE in $/token, come li manda il provider vero — non
    float gia' normalizzati, che sarebbe una fixture che salta il pezzo in
    prova."""
    async def get(url, headers):
        return {"data": modelli}
    return get


# ══ [1] La scala non si applica a cio' che non e' una misura ═════════════════
async def t_scala():
    print("\n[1] La scala non si applica a cio' che non e' una misura")
    m = await R.fetch_openrouter(_or_get([
        {"id": "openrouter/auto", "name": "Auto Router",
         "pricing": {"prompt": "-1", "completion": "-1"}},
    ]), "")
    pi, po = m[0].price_in, m[0].price_out
    check(pi == -1.0 and po == -1.0,
          "la sentinella `-1` esce `-1.0`, non `-1000000.0`", f"-> ({pi}, {po})")
    check(pi != -1000000.0,
          "il numero che l'Alchimista trovava nel log non nasce piu'")
    check(pi == R.PREZZO_SENTINELLA,
          "ed e' la costante dichiarata del modulo, non un letterale sparso")

    # Il prezzo VERO passa ancora dalla scala: la correzione e' chirurgica.
    v = await R.fetch_openrouter(_or_get([
        {"id": "a/b", "pricing": {"prompt": "0.000003", "completion": "0.000015"}},
    ]), "")
    check(v[0].price_in == 3.0 and v[0].price_out == 15.0,
          "il prezzo vero e' ancora moltiplicato: $/token -> $/1M token")

    # CANONICO, non solo negativo: e' cio' che spegne il secondo fronte [4].
    d = await R.fetch_openrouter(_or_get([
        {"id": "r1", "pricing": {"prompt": "-1", "completion": "-2"}},
        {"id": "r2", "pricing": {"prompt": "-0.000001", "completion": "-999"}},
    ]), "")
    tutte = [d[0].price_in, d[0].price_out, d[1].price_in, d[1].price_out]
    check(set(tutte) == {-1.0},
          "sentinelle di forma diversa collassano tutte su una sola",
          f"-> {tutte}")


# ══ [2] Lo zero non e' una sentinella ═══════════════════════════════════════
async def t_zero():
    print("\n[2] Lo zero NON e' una sentinella — 17 modelli su 411 costano zero")
    m = await R.fetch_openrouter(_or_get([
        {"id": "x/y:free", "pricing": {"prompt": "0", "completion": "0"}},
    ]), "")
    check(m[0].price_in == 0.0 and m[0].price_out == 0.0,
          "`0` resta `0.0`: «gratis» e' un prezzo vero e ordinabile")
    check(m[0].price_in is not None and m[0].price_in >= 0.0,
          "e non scivola fra gli impossibili: i `:free` restano candidati")


# ══ [3] Assente e impossibile non si confondono ═════════════════════════════
async def t_assente():
    print("\n[3] `None` resta `None`: assente e impossibile sono due cose")
    m = await R.fetch_openrouter(_or_get([
        {"id": "senza/prezzo", "pricing": {}},
    ]), "")
    check(m[0].price_in is None and m[0].price_out is None,
          "campo assente -> `None`, NON la sentinella")
    # Se `None` diventasse la sentinella, mistral+cohere+deepseek (74 modelli
    # su 411, prezzo `None` al 100%) uscirebbero interi dal catalogo.
    ds = await R.fetch_deepseek(_or_get([{"id": "deepseek-v4-pro"}]), "k")
    mi = await R.fetch_mistral(_or_get([{"id": "m1", "max_context_length": 32000}]), "k")
    check(ds[0].price_in is None and mi[0].price_in is None,
          "i tre provider che non pubblicano listini restano a `None` (74/411)")
    check(R._to_per_million("abc") is None,
          "e un valore illeggibile resta `None`: non si inventa un impossibile")
    # Minori (audit 01/09): un booleano non e' una misura; `-0` non porta un
    # segno che non significa niente.
    check(R._to_per_million(True) is None and R._to_per_million(False) is None,
          "un `bool` non diventa un prezzo (`True` valeva 1.000.000/1M token)")
    z = R._to_per_million("-0")
    check(z == 0.0 and math.copysign(1.0, z) > 0,
          "`-0` esce `0.0`, non `-0.0`", f"-> {z!r}")
    # Dichiarato aperto, non nascosto: l'underflow si legge «gratis».
    check(R._to_per_million("1e-400") == 0.0,
          "DICHIARATO: `1e-400` va in underflow a `0.0` (si legge gratis) — noto")


# ══ [4] Il secondo fronte: il diff dello store ══════════════════════════════
async def t_diff():
    print("\n[4] Il secondo fronte — nessun falso `price_changed` nello store")
    # PRIMA della correzione: `-1` e `-2` uscivano -1e6 e -2e6, cioe' DIVERSI,
    # e il diff li dichiarava un cambio di prezzo. `activity()["catalog_changes"]`
    # e' nato per lo strato B del Guardiano: un numero finto muove un cancello.
    ieri = await R.fetch_openrouter(_or_get([
        {"id": "openrouter/auto", "pricing": {"prompt": "-1", "completion": "-1"}},
    ]), "")
    oggi = await R.fetch_openrouter(_or_get([
        {"id": "openrouter/auto", "pricing": {"prompt": "-2", "completion": "-3"}},
    ]), "")
    from dataclasses import asdict
    d = catalog_diff([asdict(x) for x in ieri], [asdict(x) for x in oggi])
    check(len(d["price_changed"]) == 0,
          "due sentinelle diverse non sono un cambio di prezzo",
          f"-> {d['price_changed']}")

    # Ma un cambio VERO deve restare visibile: la cura non e' un silenziatore.
    reale = await R.fetch_openrouter(_or_get([
        {"id": "openrouter/auto", "pricing": {"prompt": "0.000003", "completion": "0.000015"}},
    ]), "")
    d2 = catalog_diff([asdict(x) for x in ieri], [asdict(x) for x in reale])
    check(len(d2["price_changed"]) == 1,
          "sentinella -> prezzo vero resta un cambio, e si vede")
    check(d2["price_changed"][0]["old_in"] == -1.0
          and d2["price_changed"][0]["new_in"] == 3.0,
          "...e il diff riporta la sentinella canonica, non `-1000000.0`")

    # Sullo store VERO, non solo sulla funzione: due copie, un giro per ciascuna.
    base = os.path.join(_TMP, "store")
    s = CatalogStore(base)
    s.store([asdict(x) for x in ieri], source="k2", fresh_providers=["openrouter"])
    s.store([asdict(x) for x in oggi], source="k2", fresh_providers=["openrouter"])
    check(s.diff()["price_changed"] == [],
          "e lo stesso vale sullo store a due copie, non solo su catalog_diff")
    cur = s.current()["catalog"][0]
    check(cur["price_in"] == -1.0,
          "la sentinella scritta su disco e' `-1.0`", f"-> {cur['price_in']}")


# ══ [5] I tre lettori a valle non si toccano ════════════════════════════════
async def t_lettori():
    print("\n[5] I tre lettori a valle non cambiano — e vedono ancora la sentinella")
    # La cura tiene il segno NEGATIVO apposta: se avesse mappato su `None`, i
    # router sarebbero diventati candidati «prezzo ignoto» invece di uscire, e
    # la regola dell'inspector (`None` resta ed e' marcato `?`, la sentinella
    # esce) si sarebbe rovesciata in silenzio.
    try:
        import inspector as I
    except Exception as e:                       # pragma: no cover
        check(False, f"inspector non importabile: {e}")
        return
    check(I._sentinella(R.PREZZO_SENTINELLA),
          "`inspector._sentinella` riconosce la sentinella canonica")
    check(I._prezzo(R.PREZZO_SENTINELLA) == -1.0,
          "`inspector._prezzo` la legge come numero, e `_sentinella` la scarta")
    check(not I._sentinella(0.0),
          "e continua a NON scartare lo zero")

    # L'Alchimista: stessa regola, terzo posto. Deve continuare a rifiutarla.
    check(not all(math.isfinite(x) and x >= 0.0
                  for x in (R.PREZZO_SENTINELLA,) * 2),
          "la regola dell'Alchimista (`isfinite and >= 0`) la rifiuta ancora")


# ══ [6] JSON valido anche con un provider che manda NaN ═════════════════════
async def t_json():
    print("\n[6] Un provider che manda `NaN` non rende illeggibile lo store")
    m = await R.fetch_openrouter(_or_get([
        {"id": "rotto/1", "pricing": {"prompt": "NaN", "completion": "Infinity"}},
    ]), "")
    check(m[0].price_in == -1.0 and m[0].price_out == -1.0,
          "`NaN`/`Infinity` diventano la sentinella, non passano interi")
    from dataclasses import asdict
    testo = json.dumps({"catalog": [asdict(m[0])]})
    check("NaN" not in testo and "Infinity" not in testo,
          "il catalogo serializzato non contiene piu' token JSON non standard")
    # Un lettore STRETTO (qualunque parser non-Python) deve poterlo rileggere.
    def _rifiuta(c):
        raise ValueError(c)
    try:
        json.loads(testo, parse_constant=_rifiuta)
        check(True, "e un lettore JSON stretto lo rilegge senza errori")
    except ValueError as e:
        check(False, f"un lettore stretto lo rifiuta ancora: {e}")

    # R7 — l'argomento piu' forte per questa sezione, che la nota non usava:
    # `nan != nan`, quindi due scan IDENTICI con un prezzo NaN producono un
    # `price_changed` a OGNI giro, per sempre. Non e' il colpo singolo di [4].
    nan = float("nan")
    fila = [{"provider": "openrouter", "model_id": "x", "price_in": nan, "price_out": 1.0}]
    check(len(catalog_diff(fila, list(fila))["price_changed"]) == 1,
          "controcampo: un NaN grezzo produrrebbe un cambio a ogni giro, per sempre")
    ok_m = [{"provider": "openrouter", "model_id": "x",
             "price_in": m[0].price_in, "price_out": 1.0}]
    check(len(catalog_diff(ok_m, list(ok_m))["price_changed"]) == 0,
          "...mentre la sentinella canonica e' stabile: nessun cambio fra due giri uguali")


# ══ [7] L'OVERFLOW: il finito che diventa infinito moltiplicando ════════════
async def t_overflow():
    print("\n[7] R1 — l'infinito non nasce all'ingresso, nasce nella moltiplicazione")
    # `1e303` e' finito e passa `isfinite`; `1e303 * 1e6` non lo e' piu'. La
    # sezione [6] non lo vedeva perche' prova le STRINGHE letterali NaN/Infinity,
    # non un finito che trabocca.
    m = await R.fetch_openrouter(_or_get([
        {"id": "over/flow", "pricing": {"prompt": "1e303", "completion": "1e303"}},
    ]), "")
    pi = m[0].price_in
    check(pi == -1.0, "`1e303` (finito!) esce sentinella, non `inf`", f"-> {pi}")
    check(math.isfinite(pi), "...e cio' che esce e' sempre un numero finito")

    from dataclasses import asdict
    testo = json.dumps({"catalog": [asdict(m[0])]})
    check("Infinity" not in testo,
          "il catalogo non torna a contenere `Infinity` (era il danno di [6])")

    # Il secondo danno, piu' subdolo: `inf` NON usciva da candidates(), perche'
    # `_prezzo` lo annulla PRIMA che `_sentinella` possa vedere `< 0`. Diventava
    # un candidato «prezzo ignoto» marcato `?` — e la nota all'Elder dichiarava
    # «the provider does not publish a price», che e' falso: il prezzo c'era.
    try:
        import inspector as I
        doc = {"catalog": [
            {"provider": "openrouter", "model_id": "over/flow", "context_length": 8192,
             "price_in": m[0].price_in, "price_out": m[0].price_out},
            {"provider": "openrouter", "model_id": "vero", "context_length": 8192,
             "price_in": 3.0, "price_out": 15.0},
        ]}
        righe = I.candidates(doc)[0]
        ids = [c["model_id"] for c in righe]
        check("over/flow" not in ids,
              "e il modello traboccato ESCE dai candidati invece di restare `?`",
              f"-> {ids}")
    except Exception as e:                       # pragma: no cover
        check(False, f"inspector non interrogabile: {e}")


# ══ [8] L'invariante della voce 121 ha un guardiano ═════════════════════════
async def t_senza_stato():
    print("\n[8] R4 — «il Recruiter non persiste» e' provato, non solo commentato")
    # `close()` era gia' difesa da un banco (togliendola, test_recruit_scan_k2
    # esplode). L'invariante vera no: se qualcuno rimettesse SQLite qui dentro,
    # nessuna riga andrebbe rossa — e `vicoli_ciechi` non se ne accorgerebbe,
    # perche' una funzione RICHIAMATA non e' un vicolo cieco.
    dove = os.path.join(_TMP, "non_deve_nascere_niente")
    os.makedirs(dove, exist_ok=True)
    r = R.Recruiter(db_path=os.path.join(dove, "recruiter.db"),
                    http_get=_or_get([{"id": "a/b", "pricing": {"prompt": "0.000003",
                                                                "completion": "0.000003"}}]))
    try:
        res = await r.fetch_catalog({"openrouter": "k", "mistral": "", "deepseek": "", "cohere": ""})
        check(len(res.get("catalog", [])) >= 1,
              "lo scan gira davvero (se non girasse, la dir vuota non proverebbe niente)")
    finally:
        r.close()
    check(os.listdir(dove) == [],
          "dopo uno scan intero, la dir passata come db_path e' VUOTA",
          f"-> {os.listdir(dove)}")
    check(not hasattr(r, "db_path"),
          "e non resta nemmeno un attributo `db_path` che nessuno legge")


# ══ [9] La normalizzazione non e' piu' muta ═════════════════════════════════
async def t_conteggio():
    print("\n[9] R6 — quante sentinelle sono state collassate, si sa")
    r = R.Recruiter(http_get=_or_get([
        {"id": "r1", "pricing": {"prompt": "-1", "completion": "-1"}},
        {"id": "r2", "pricing": {"prompt": "-1", "completion": "-1"}},
        {"id": "vero", "pricing": {"prompt": "0.000003", "completion": "0.000003"}},
    ]))
    try:
        res = await r.fetch_catalog({"openrouter": "k", "mistral": "", "deepseek": "", "cohere": ""})
    finally:
        r.close()
    n = (res.get("results", {}).get("openrouter") or {}).get("sentinelle")
    check(n == 2, "`results['openrouter']['sentinelle']` conta le impossibili", f"-> {n}")
    check((res["results"]["openrouter"]).get("count") == 3,
          "...accanto a `count`, che resta il totale letto: due misure, non una")


# ══ [10] Cohere troncata non e' un annuncio di ritiro ═══════════════════════
async def t_parziale():
    print("\n[10] R3 — una lista parziale non entra dichiarata fresca")
    from dataclasses import asdict
    TOT = 25
    stato = {"i": 0}

    async def paginato(url, headers):
        i = stato["i"]; stato["i"] += 1
        return {"models": [{"name": f"c{i+1}"}], "next_page_token": f"T{i+1}"}

    try:
        await R.fetch_cohere(paginato, "k")
        check(False, "il tetto delle pagine deve segnalare, non tornare zitto")
        return
    except R.CatalogoParziale as p:
        check(len(p.models) == 20,
              f"il tetto di 20 pagine solleva, e PORTA I MODELLI VERI ({len(p.models)} di {TOT})")
        check("tetto" in p.motivo, "con il motivo dentro l'eccezione, non solo nel log")

    # Il ciclo del token: seconda porta, stessa cura.
    ciclo = {"i": 0}

    async def cicla(url, headers):
        ciclo["i"] += 1
        return {"models": [{"name": f"z{ciclo['i']}"}], "next_page_token": "SEMPRE"}
    try:
        await R.fetch_cohere(cicla, "k")
        check(False, "anche il page_token ripetuto deve segnalare")
    except R.CatalogoParziale as p:
        check("token" in p.motivo, "il page_token ripetuto solleva con il suo motivo")

    # E il chiamante la legge: `partial` in results, provider FUORI da fresh.
    stato["i"] = 0
    r = R.Recruiter(http_get=paginato)
    try:
        res = await r.fetch_catalog({"cohere": "k", "openrouter": "", "mistral": "", "deepseek": ""})
    finally:
        r.close()
    coh = res["results"]["cohere"]
    check(coh.get("ok") is True and coh.get("partial") is True,
          "`ok: True` (i modelli sono veri) MA `partial: True` (non ha finito)")

    # Il controcampo che conta: senza il filtro, 5 falsi `removed`.
    base = os.path.join(_TMP, "parziale")
    s = CatalogStore(base)
    pieno = [{"provider": "cohere", "model_id": f"c{i+1}"} for i in range(TOT)]
    s.store(pieno, source="k2", fresh_providers=["cohere"])
    s.store(pieno, source="k2", fresh_providers=["cohere"])
    # come farebbe circle_dragon ORA: cohere parziale -> fuori da fresh e dal catalogo
    s.store([], source="k2", fresh_providers=[])
    tolti = [x.get("model_id") for x in s.diff()["removed"]]
    check(tolti == [], "con la fetta parziale tenuta fuori: nessun ritiro annunciato",
          f"-> {tolti}")
    # e la fetta di ieri e' ancora tutta li'
    check(len(s.current()["catalog"]) == TOT,
          "e il carry-over ha riportato la fetta COMPLETA di ieri", )


async def main():
    print("=" * 62)
    print("test_prezzi_sentinella.py — §B(a), il prezzo si cura dove nasce")
    print("=" * 62)
    try:
        await t_scala()
        await t_zero()
        await t_assente()
        await t_diff()
        await t_lettori()
        await t_json()
        await t_overflow()
        await t_senza_stato()
        await t_conteggio()
        await t_parziale()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    print("\n" + "=" * 62)
    if FAILURES:
        print(f"{len(FAILURES)} ROSSI:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("TUTTO VERDE")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

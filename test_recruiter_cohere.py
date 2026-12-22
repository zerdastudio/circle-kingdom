#!/usr/bin/env python3
"""
test_recruiter_cohere.py — banco offline, zero rete, zero chiavi, zero LLM.

COSA DIFENDE (§27 patch §4ter, voce 55). Cohere e' l'unico dei quattro provider
del primo blocco che **pagina**: `GET /v1/models` ha `page_size` con default
**20** (max 1000) e restituisce `next_page_token`. Il recruiter faceva una sola
GET nuda — leggeva la prima pagina e basta.

⚠ LA VOCE DEL DA_FARE DICEVA UN'ALTRA COSA, ed era falsa: «Cohere espone
`is_deprecated` e il recruiter non lo mappa (una riga)». Lo mappava, da sempre.
Il sintomo era vero (`deprecated` = False su tutti e 411 i modelli del catalogo)
ma la causa era un'altra, e si vedeva nel conto: `cohere (20)` tondi accanto a
`mistral (52)` e `deepseek (2)`, che sono conti veri. **Venti non e' quanti
modelli ha Cohere: e' quanti ne entrano in una pagina.**

Perche' proprio qui fa male: Cohere sta nel primo blocco **per il segnale di
deprecazione** — l'unico booleano esplicito dei quattro. Leggerne una pagina
sola vuol dire che il ritiro non e' sorvegliato *proprio sul provider scelto
per sorvegliarlo*, e in silenzio: venti modelli sono una risposta plausibile.

  [1] SI LEGGONO TUTTE LE PAGINE — col controcampo della GET nuda
  [2] IL FALSO RITIRO: una prima pagina rimescolata sembrava `removed` + `new`
  [3] `is_deprecated` ASSENTE NON E' `False`
  [4] NON GIRA PER SEMPRE: token ripetuto, tetto sulle pagine
  [5] GLI ALTRI TRE NON CAMBIANO

Uso:  python3 test_recruiter_cohere.py     (exit 0 = tutto verde)
"""
import asyncio
import logging
import os
import sys
from urllib.parse import parse_qs, urlparse

logging.disable(logging.CRITICAL)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import recruiter as R                                              # noqa: E402
from recruit_catalog_store import catalog_diff                     # noqa: E402

FAILURES = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)
    return bool(cond)


# ── un Cohere finto che PAGINA come quello vero ─────────────────────────────
class CohereFinto:
    """Rispetta il contratto documentato: `page_size` (default 20, max 1000),
    `page_token`, `next_page_token` assente sull'ultima pagina.

    Non e' una fixture che restituisce sempre la stessa cosa: se il chiamante
    non chiede `page_size`, ne da' VENTI — che e' il comportamento che ha
    prodotto il difetto. Una fixture che desse tutto a prescindere avrebbe
    confermato la patch invece di provarla."""

    def __init__(self, modelli, deprecati=()):
        self.modelli = modelli
        self.deprecati = set(deprecati)
        self.chiamate = 0

    async def __call__(self, url, headers):
        self.chiamate += 1
        q = parse_qs(urlparse(url).query)
        size = min(int(q.get("page_size", ["20"])[0]), 1000)
        start = int(q.get("page_token", ["0"])[0])
        fetta = self.modelli[start:start + size]
        out = {"models": [{"name": n, "context_length": 4096,
                           "is_deprecated": n in self.deprecati} for n in fetta]}
        if start + size < len(self.modelli):
            out["next_page_token"] = str(start + size)
        return out


NOMI = [f"command-{i:03d}" for i in range(137)]


# ══ [1] Tutte le pagine ══════════════════════════════════════════════════════
async def t_pagine():
    print("\n[1] Si leggono TUTTE le pagine, non la prima")
    http = CohereFinto(NOMI)
    modelli = await R.fetch_cohere(http, "k")
    check(len(modelli) == 137,
          f"137 modelli su 137 ({len(modelli)})")
    check(http.chiamate == 1,
          f"e in UNA chiamata sola, perche' si chiede page_size=1000 "
          f"({http.chiamate})")

    # IL CONTROCAMPO: la GET nuda di ieri, sullo stesso provider finto.
    http2 = CohereFinto(NOMI)
    ieri = await http2("https://api.cohere.com/v1/models", {})
    check(len(ieri["models"]) == 20,
          f"controcampo: la GET nuda ne dava VENTI ({len(ieri['models'])}) — "
          f"il numero del catalogo vero, non un conto")

    # E le pagine multiple funzionano davvero, non solo il caso da una pagina.
    tanti = [f"m-{i:04d}" for i in range(2500)]
    http3 = CohereFinto(tanti)
    check(len(await R.fetch_cohere(http3, "k")) == 2500
          and http3.chiamate == 3,
          f"oltre il massimo di pagina si concatena ({http3.chiamate} chiamate)")


# ══ [2] Il falso ritiro ══════════════════════════════════════════════════════
async def t_falso_ritiro():
    print("\n[2] Il danno peggiore: un rimescolamento letto come RITIRO")

    # Cohere non cambia catalogo: cambia l'ORDINE con cui lo elenca. Con una
    # pagina sola, i venti visti ieri e i venti visti oggi sono insiemi
    # diversi — e `catalog_diff` (recruit_catalog_store, la sola persistenza
    # dal 28/08) lo legge come modelli spariti e modelli
    # nuovi. E' un falso annuncio di ritiro, cioe' l'esatto segnale che questo
    # file esiste per dare VERO.
    ieri = NOMI[:20]
    oggi = NOMI[10:30]
    d = catalog_diff([{"provider": "cohere", "model_id": n} for n in ieri],
                     [{"provider": "cohere", "model_id": n} for n in oggi])
    check(len(d["removed"]) == 10 and len(d["new"]) == 10,
          f"controcampo con una pagina sola: {len(d['removed'])} 'ritirati' e "
          f"{len(d['new'])} 'nuovi' che non sono ne' l'uno ne' l'altro")

    # Con tutte le pagine, lo stesso rimescolamento non produce niente.
    http = CohereFinto(NOMI)
    a = await R.fetch_cohere(http, "k")
    http2 = CohereFinto(list(reversed(NOMI)))
    b = await R.fetch_cohere(http2, "k")
    d2 = catalog_diff([{"provider": "cohere", "model_id": m.model_id} for m in a],
                      [{"provider": "cohere", "model_id": m.model_id} for m in b])
    check(not d2["removed"] and not d2["new"],
          f"leggendo tutto, l'ordine non produce piu' nessun falso ritiro "
          f"(removed={len(d2['removed'])}, new={len(d2['new'])})")


# ══ [3] Assente non è False ══════════════════════════════════════════════════
async def t_assente():
    print("\n[3] `is_deprecated` assente non e' `False`")

    http = CohereFinto(NOMI, deprecati={"command-005", "command-099"})
    modelli = {m.model_id: m for m in await R.fetch_cohere(http, "k")}
    check(modelli["command-005"].deprecated is True,
          "un modello deprecato esce True")
    check(modelli["command-000"].deprecated is False,
          "e uno attivo esce False — il segnale c'e' e si legge")
    check(modelli["command-099"].deprecated is True,
          "...anche oltre la ventesima riga, che prima era irraggiungibile")

    # Il caso che conta: se Cohere togliesse il campo, `bool(m.get(...))`
    # direbbe «questo modello NON e' deprecato» — affermato da nessuno.
    async def senza_campo(url, headers):
        return {"models": [{"name": "command-x", "context_length": 4096}]}
    m = (await R.fetch_cohere(senza_campo, "k"))[0]
    check(m.deprecated is None,
          f"campo assente -> None («il provider non lo dice»), non False "
          f"({m.deprecated!r})")

    # E il contratto a valle regge: None non fa scattare newly_deprecated.
    d = catalog_diff([{"provider": "cohere", "model_id": "x", "deprecated": None}],
                     [{"provider": "cohere", "model_id": "x", "deprecated": None}])
    check(not d["newly_deprecated"],
          "e `None` non finisce fra i `newly_deprecated`: non sapere non e' un annuncio")


# ══ [4] Non gira per sempre ══════════════════════════════════════════════════
async def t_non_gira():
    print("\n[4] Non gira per sempre — e' l'unico `while` governato dal provider")

    # Token che si ripete: un provider rotto (o ostile) manderebbe lo scan in
    # un ciclo infinito dentro un daemon che ha un tentativo solo.
    class TokenFermo:
        def __init__(self): self.n = 0
        async def __call__(self, url, headers):
            self.n += 1
            return {"models": [{"name": f"m{self.n}", "is_deprecated": False}],
                    "next_page_token": "SEMPRE-LO-STESSO"}
    tf = TokenFermo()
    # Dal 01/09 (R3 dell'audit) NON esce con un `return`: SOLLEVA
    # `CatalogoParziale`, che porta con se' i modelli veri. L'intenzione di
    # questo controllo non cambia — «si esce con quello che c'e'», e non si gira
    # per sempre — ma il COME si esce e' il punto della correzione: un `return`
    # zitto faceva entrare la lista troncata come se fosse completa, e il diff a
    # valle la leggeva come ritiri. Il perche' e' provato in [4bis].
    try:
        out = await asyncio.wait_for(R.fetch_cohere(tf, "k"), timeout=10)
        check(False, f"token ripetuto: doveva dichiarare la parzialita' "
                     f"({tf.n} chiamate, {len(out)} modelli)")
    except R.CatalogoParziale as pz:
        out = pz.models
        check(tf.n <= 3 and len(out) >= 1,
              f"token ripetuto: si esce con quello che c'e' ({tf.n} chiamate, "
              f"{len(out)} modelli), e la parzialita' e' dichiarata")

    # Token sempre nuovo: si ferma al tetto, e lo DICHIARA nel log.
    class TokenInfinito:
        def __init__(self): self.n = 0
        async def __call__(self, url, headers):
            self.n += 1
            return {"models": [{"name": f"m{self.n}", "is_deprecated": False}],
                    "next_page_token": f"t{self.n}"}
    ti = TokenInfinito()
    try:
        out = await asyncio.wait_for(R.fetch_cohere(ti, "k"), timeout=10)
        check(False, "token sempre nuovo: il tetto doveva dichiarare, non tornare zitto")
    except R.CatalogoParziale as pz:
        out = pz.models
        check(ti.n == R._COHERE_MAX_PAGES,
              f"token sempre nuovo: ci si ferma al tetto ({ti.n} pagine)")
        check(len(out) == R._COHERE_MAX_PAGES,
              "...tenendo cio' che si e' letto invece di buttarlo")

    # E il caso banale che non deve rompersi: risposta vuota.
    async def vuoto(url, headers):
        return {}
    check(await R.fetch_cohere(vuoto, "k") == [],
          "risposta vuota -> lista vuota, nessuna eccezione")

    # La chiave manca: resta un errore, come per gli altri due.
    try:
        await R.fetch_cohere(vuoto, "")
        check(False, "senza chiave doveva sollevare")
    except ValueError:
        check(True, "senza chiave solleva ancora ValueError (invariato)")


# ══ [4bis] La parzialita' viaggia nel dato, non nel log ══════════════════════
async def t_parzialita_dichiarata():
    print("\n[4bis] R3 (audit 01/09) — troncata NON vuol dire completa")

    # IL DIFETTO CHE QUESTA SEZIONE CHIUDE. `fetch_cohere` usciva con un
    # `return` e un `logger.warning`. `_scan_one` impacchettava `{"ok": True}`,
    # `circle_dragon` calcolava `fresh` proprio da `ok`, lo store SOSTITUIVA
    # l'intera fetta Cohere, e `catalog_diff` leggeva i mancanti come `removed`:
    # il falso annuncio di ritiro che il docstring di `fetch_cohere` esiste per
    # impedire, entrato dalla VALVOLA invece che dalla paginazione mancante.
    # L'unico testimone era una riga di log, che nessun codice legge.
    class Paginato:
        def __init__(self): self.n = 0
        async def __call__(self, url, headers):
            self.n += 1
            return {"models": [{"name": f"c{self.n}"}], "next_page_token": f"t{self.n}"}

    try:
        await R.fetch_cohere(Paginato(), "k")
        check(False, "il tetto deve dichiarare la parzialita'")
        return
    except R.CatalogoParziale as pz:
        check(pz.provider == "cohere", "l'eccezione dice QUALE provider e' parziale")
        check(len(pz.models) == R._COHERE_MAX_PAGES,
              f"e porta i modelli VERI con se' ({len(pz.models)}), non li butta")
        check("tetto" in pz.motivo,
              f"con il motivo dentro il dato, non solo nel log ({pz.motivo!r})")

    # E il Recruiter lo traduce in un campo che il chiamante puo' leggere.
    r = R.Recruiter(http_get=Paginato())
    try:
        res = await r.fetch_catalog({"cohere": "k", "openrouter": "",
                                     "mistral": "", "deepseek": ""})
    finally:
        r.close()
    coh = (res.get("results") or {}).get("cohere") or {}
    check(coh.get("ok") is True,
          "`ok: True` — i modelli letti sono veri, non si buttano per punizione")
    check(coh.get("partial") is True,
          "MA `partial: True` — chi calcola `fresh` ora sa che non ha finito")

    # CONTROCAMPO: una Cohere che finisce non deve essere marcata parziale.
    class Corta:
        async def __call__(self, url, headers):
            return {"models": [{"name": "c1"}]}          # niente next_page_token
    r2 = R.Recruiter(http_get=Corta())
    try:
        res2 = await r2.fetch_catalog({"cohere": "k", "openrouter": "",
                                       "mistral": "", "deepseek": ""})
    finally:
        r2.close()
    coh2 = (res2.get("results") or {}).get("cohere") or {}
    check(coh2.get("ok") is True and not coh2.get("partial"),
          "controcampo: una Cohere che FINISCE non e' marcata parziale")


# ══ [5] Gli altri tre ════════════════════════════════════════════════════════
async def t_altri():
    print("\n[5] Gli altri tre provider non cambiano")

    async def or_get(url, headers):
        return {"data": [{"id": "a/b", "name": "AB", "context_length": 8192,
                          "pricing": {"prompt": "0.000003", "completion": "0.000015"}},
                         {"id": "c/d", "name": "CD", "deprecation_date": "2026-09-01",
                          "pricing": {}}]}
    orm = await R.fetch_openrouter(or_get, "")
    check(len(orm) == 2 and orm[0].price_in == 3.0 and orm[1].deprecated is True,
          "openrouter: prezzi normalizzati e `deprecation_date` -> True")

    async def mi_get(url, headers):
        return {"data": [{"id": "m1", "max_context_length": 32000, "archived": True}]}
    check((await R.fetch_mistral(mi_get, "k"))[0].deprecated is True,
          "mistral: `archived` invariato")

    async def ds_get(url, headers):
        return {"data": [{"id": "deepseek-v4-pro"}]}
    check((await R.fetch_deepseek(ds_get, "k"))[0].deprecated is None,
          "deepseek: resta `None` — non dice nulla, e il file lo dichiara")

    # Nessuno degli altri tre chiede una pagina: la patch e' locale a Cohere.
    urls = []
    async def spia(url, headers):
        urls.append(url); return {"data": []}
    await R.fetch_openrouter(spia, ""); await R.fetch_mistral(spia, "k")
    await R.fetch_deepseek(spia, "k")
    check(all("page_size" not in u for u in urls),
          "e nessuno degli altri ha guadagnato un parametro di pagina")


async def main():
    print("=" * 60)
    print("test_recruiter_cohere.py — §4ter, la paginazione di Cohere")
    print("=" * 60)
    await t_pagine()
    await t_falso_ritiro()
    await t_assente()
    await t_non_gira()
    await t_parzialita_dichiarata()
    await t_altri()
    print("\n" + "=" * 60)
    if FAILURES:
        print(f"{len(FAILURES)} ROSSI:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("TUTTO VERDE")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

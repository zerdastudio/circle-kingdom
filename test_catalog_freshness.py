#!/usr/bin/env python3
"""
test_catalog_freshness.py — banco offline, zero rete, zero chiavi, zero LLM.

COSA DIFENDE (§27 patch §5). `CatalogStore.store()` RICEVEVA `fresh_providers`,
lo usava per il carry-over e lo BUTTAVA: il documento scritto aveva un solo
`ts`, quello di adesso, anche sui modelli riportati da giri precedenti.

Tre conseguenze, tutte silenziose, e la terza e' un ordine sbagliato:

  · il riportato si RIDATAVA fresco. Un provider giu' da una settimana veniva
    riportato ogni giro e ristampato «di adesso» ogni volta: la vecchiaia non
    era limitata da niente e non si vedeva da nessuna parte.
    *`riportato ≠ fresco`, come `assente ≠ vuoto`.*
  · la copertura si deduceva dal CONTENUTO — «c'e' almeno un modello di X,
    quindi X e' coperto» — che dopo un carry-over e' vero di dati vecchi.
  · e la peggiore: un modello **aggiunto davvero** su un provider giu' non sta
    nella fetta riportata, quindi risulta ASSENTE dal catalogo. La regola (2)
    dell'Inspector su questo dice *«the provider no longer lists this model.
    It cannot be kept»* → **REPLACE / MUST su un modello sano**, deciso su una
    foto di prima che nascesse.

  [1] IL DOCUMENTO PORTA CHI ERA FRESCO, E DA QUANDO
  [2] IL RIPORTATO NON SI RIDATA — nemmeno dopo una catena di carry-over
  [3] IL FALSO «SPARITO»: il controcampo che vale per tutta la patch
  [4] ASSENTE != VUOTO, anche qui
  [5] IL CASO ONESTO: zero modelli da un provider VIVO resta una rimozione vera

Uso:  python3 test_catalog_freshness.py     (exit 0 = tutto verde)
"""
import tempfile
import shutil
_TMP = None
import json
import logging
import os
import sys

logging.disable(logging.CRITICAL)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from recruit_catalog_store import CatalogStore                     # noqa: E402
import inspector as I                                              # noqa: E402

FAILURES = []
ORA = 1_770_000_000.0
ORA_H = 3600.0


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)
    return bool(cond)




def store_tmp(**kw):
    d = tempfile.mkdtemp(prefix="cat_", dir=_TMP)
    return CatalogStore(d, **kw)




def M(prov, mid):
    return {"provider": prov, "model_id": mid, "name": mid,
            "context_length": 8192, "price_in": 1.0, "price_out": 2.0,
            "deprecated": False}


class StagingFinto:
    def __init__(self, docs):
        self.docs = docs

    def read_all(self):
        return self.docs


class StoreFinto:
    """Un catalog_store che serve un documento gia' scritto, per portare
    l'Inspector fin dentro il caso vecchio senza toccare il disco."""
    def __init__(self, doc):
        self.doc = doc

    def current(self):
        return self.doc

    def diff(self):
        return {"new": [], "removed": [], "price_changed": [],
                "newly_deprecated": [], "comparable": True}


def payload(prov, mid, ok=39):
    return {"source": "k1", "period_start": 0.0, "period_end": ORA,
            "rows": [{"role": "queen", "tier": "paid", "provider": prov,
                      "model": mid, "calls": 40, "ok": ok, "failed": 40 - ok,
                      "success_rate": ok / 40, "avg_duration_ms": 900.0,
                      "cost_total_usd": 1.0, "cost_avg_usd": 0.02}],
            "recent_failures": [],
            "coverage": {"has_failure_data": True, "has_latency_data": True}}


def verdetto(cat_doc, prov, mid, ora=ORA, ok=39):
    rep = I.Inspector(staging=StagingFinto([{"kingdom": "k1", "ts": ora - 600,
                                             "payload": payload(prov, mid, ok)}]),
                      catalog_store=StoreFinto(cat_doc),
                      orologio=lambda: ora).inspect()
    for m in rep.models:
        if m.model == mid:
            return m, rep
    return None, rep


# ══ [1] Il documento porta chi era fresco ════════════════════════════════════
def t_persiste():
    print("\n[1] Il documento porta chi era fresco, e da quando")
    s = store_tmp()
    s.store([M("openrouter", "a"), M("cohere", "c1")],
            source="princess", fresh_providers=["openrouter", "cohere"])
    d = s.current()
    check(d.get("fresh_providers") == ["cohere", "openrouter"],
          f"`fresh_providers` e' nel documento ({d.get('fresh_providers')})")
    check(d.get("provider_seen") == ["cohere", "openrouter"],
          f"`provider_seen` c'e' ed e' derivato dal catalogo scritto "
          f"({d.get('provider_seen')})")
    check(set((d.get("provider_ts") or {})) == {"cohere", "openrouter"},
          "`provider_ts` porta una data per FETTA, non una per documento")
    check(all(abs(t - d["ts"]) < 5 for t in d["provider_ts"].values()),
          "al primo giro tutte le fette sono fresche quanto il documento")


# ══ [2] Il riportato non si ridata ═══════════════════════════════════════════
def t_non_si_ridata():
    print("\n[2] Il riportato non si ridata — nemmeno dopo una catena di carry-over")
    s = store_tmp()
    s.store([M("openrouter", "a"), M("cohere", "c1")],
            source="p", fresh_providers=["openrouter", "cohere"])
    t0 = s.current()["provider_ts"]["cohere"]

    # Cohere giu' per tre giri di fila: viene riportato ogni volta.
    for i in range(3):
        s.store([M("openrouter", f"a{i}")], source="p", fresh_providers=["openrouter"])

    d = s.current()
    check(any(m["provider"] == "cohere" for m in d["catalog"]),
          "il carry-over regge: cohere e' ancora nel catalogo")
    check(d["provider_ts"]["cohere"] == t0,
          "la sua data e' quella VERA della prima lettura, non di adesso")
    check(d["provider_ts"]["openrouter"] > t0 - 1,
          "e quella di openrouter si aggiorna a ogni giro, come deve")
    check(d["fresh_providers"] == ["openrouter"],
          f"il documento dice chi ha risposto QUESTO giro ({d['fresh_providers']})")
    check(d["provider_seen"] == ["cohere", "openrouter"],
          "...e chi c'e' dentro, che e' un'altra domanda")

    # IL CONTROCAMPO: la formula di ieri ridatava tutto a `now`.
    ieri = {"catalog": d["catalog"], "ts": d["ts"], "source": "p"}
    check("provider_ts" not in ieri,
          "controcampo: il documento di ieri aveva UN ts solo, e valeva per tutti")


# ══ [3] Il falso «sparito» ═══════════════════════════════════════════════════
def t_falso_sparito():
    print("\n[3] Il falso «sparito» — il controcampo che vale per tutta la patch")

    # Cohere e' giu' da cinque giorni; la sua fetta e' riportata. Nel frattempo
    # il Re ha messo in catena un modello cohere NUOVO, che in quella fetta non
    # c'e' perche' e' nata prima. Un modello sano, in servizio, al 97% di
    # successo.
    vecchio = ORA - 5 * 24 * ORA_H
    doc = {"ts": ORA - 600, "source": "princess",
           "catalog": [M("openrouter", "a"), M("cohere", "command-vecchio")],
           "fresh_providers": ["openrouter"],
           "provider_seen": ["cohere", "openrouter"],
           "provider_ts": {"openrouter": ORA - 600, "cohere": vecchio}}

    m, rep = verdetto(doc, "cohere", "command-nuovo")
    check(m is not None and m.in_catalog is None,
          f"su una fetta vecchia l'assenza NON e' una prova ({m.in_catalog!r})")
    check(m is not None and m.verdict != I.V_REPLACE,
          f"quindi niente sostituzione obbligatoria ({m.verdict}/{m.severity})")
    check("cohere" in rep.catalog_stale_providers,
          "il rapporto sa quale fetta e' vecchia")
    testo = rep.render()
    check("STALE SLICES" in testo and "cohere" in testo,
          "...e lo DICHIARA, invece di mostrare un'eta' sola per tutti")

    # IL CONTROCAMPO: lo stesso identico modello con la fetta FRESCA. Qui
    # «assente dal catalogo» e' una prova vera, e la regola deve scattare.
    doc_fresco = dict(doc, provider_ts={"openrouter": ORA - 600, "cohere": ORA - 600})
    # 03/10 (E1, voce 171): il controcampo usa un modello che NON risponde. Con
    # 39 risposte su 40 diceva REPLACE MUST — ed e' esattamente il caso di
    # `deepseek-v4-flash` il 01/10: assente dal listino (che elenca
    # `deepseek-flash`), vivo sul filo. Un modello pagato che risponde e manca
    # dal listino e' un alias o una lacuna, non un ritiro; la regola (2) ora lo
    # dice, e il caso e' qui sotto.
    m2, rep2 = verdetto(doc_fresco, "cohere", "command-nuovo", ok=0)
    check(m2 is not None and m2.in_catalog is False,
          "controcampo: con la fetta fresca l'assenza torna una prova")
    check(m2 is not None and m2.verdict == I.V_REPLACE and m2.severity == I.S_MUST,
          f"...e la regola (2) scatta come deve ({m2.verdict}/{m2.severity})")
    m2b, _ = verdetto(doc_fresco, "cohere", "command-nuovo", ok=39)
    check(m2b is not None and m2b.in_catalog is False and m2b.removal != I.RIM_SPARITO
          and "alias" in m2b.why,
          f"...ma se risponde (39/40) non e' «gone»: alias o lacuna del listino, e lo dice "
          f"({m2b.verdict}/{m2b.removal})")
    check("STALE SLICES" not in rep2.render(),
          "e il rapporto non avverte di niente quando non c'e' niente")

    # E il terzo caso: un modello PRESENTE in una fetta vecchia resta presente.
    # Una foto vecchia che lo elenca e' comunque una conferma.
    m3, _ = verdetto(doc, "cohere", "command-vecchio")
    check(m3 is not None and m3.in_catalog is True,
          "presente in una fetta vecchia resta presente: e' una conferma, non un dubbio")


# ══ [4] Assente != vuoto ═════════════════════════════════════════════════════
def t_assente():
    print("\n[4] Assente != vuoto, anche qui")
    s = store_tmp()
    s.store([M("openrouter", "a")], source="p")            # fresh_providers=None
    d = s.current()
    check("fresh_providers" not in d,
          "`None` non entra: «il chiamante non lo dichiara» non e' «nessuno ha risposto»")
    check(d.get("provider_seen") == ["openrouter"],
          "ma `provider_seen` c'e' lo stesso: si deriva dal catalogo scritto")

    s2 = store_tmp()
    s2.store([M("openrouter", "a")], source="p", fresh_providers=[])
    check(s2.current().get("fresh_providers") == [],
          "un `[]` esplicito viaggia: «ho chiesto e non ha risposto nessuno» e' un fatto")

    # Un documento SENZA `provider_ts` (store vecchio) non deve cambiare niente:
    # non sapere l'eta' non e' sapere che e' vecchia.
    doc = {"ts": ORA - 600, "catalog": [M("cohere", "c1")], "source": "p"}
    m, rep = verdetto(doc, "cohere", "c-assente")
    check(not rep.catalog_stale_providers,
          "documento senza `provider_ts`: nessuna fetta dichiarata vecchia")
    check(m is not None and m.in_catalog is False,
          "e il comportamento resta quello di prima — invariato, non 'prudente'")


# ══ [5] Il caso onesto ═══════════════════════════════════════════════════════
def t_rimozione_vera():
    print("\n[5] Zero modelli da un provider VIVO resta una rimozione vera")
    s = store_tmp()
    s.store([M("openrouter", "a"), M("cohere", "c1")],
            source="p", fresh_providers=["openrouter", "cohere"])
    # Cohere risponde, e non ha piu' nessun modello. E' fra i fresh, quindi
    # NON si riporta: e' una rimozione vera e deve vedersi.
    s.store([M("openrouter", "a")], source="p",
            fresh_providers=["openrouter", "cohere"])
    d = s.current()
    check(not any(m["provider"] == "cohere" for m in d["catalog"]),
          "un provider vivo che risponde a vuoto perde davvero i suoi modelli")
    check("cohere" not in d["provider_seen"],
          "e sparisce da `provider_seen`: nessuno lo dira' piu' coperto")
    check(len(s.diff()["removed"]) == 1,
          f"il diff lo riporta come rimozione ({len(s.diff()['removed'])})")
    check(d["fresh_providers"] == ["cohere", "openrouter"],
          "...ed e' comunque fra i freschi: ha risposto, la risposta era vuota")


# ══ [6] I rilievi dell'audit su questa patch ═════════════════════════════════
def t_audit():
    print("\n[6] I rilievi dell'audit su questa stessa patch")
    # M1 — LA PRECONDIZIONE SI DIFENDE. Il contratto «il catalogo in arrivo
    # contiene solo provider fresh» era scritto e basta. Un chiamante che
    # mandasse un catalogo GIA' mergiato ridatava fresco il riportato — la
    # bugia esatta che §5 chiude — e duplicava i modelli. E' il PoC A
    # dell'auditor, rimesso come guardiano.
    orologio = [ORA]
    s = store_tmp(orologio=lambda: orologio[0])
    s.store([M("openrouter", "a"), M("cohere", "c1")],
            fresh_providers=["openrouter", "cohere"])
    prima = s.current()["provider_ts"]["cohere"]
    orologio[0] = ORA + 10 * ORA_H
    # Il chiamante ostile: cohere NON e' fra i fresh e sta comunque nel catalogo.
    s.store([M("openrouter", "a2"), M("cohere", "c1")], fresh_providers=["openrouter"])
    d = s.current()
    check(d["provider_ts"]["cohere"] == prima,
          "un catalogo gia' mergiato NON ridata il riportato (PoC A dell'audit)")
    check(sum(1 for m in d["catalog"] if m["model_id"] == "c1") == 1,
          f"e non lo duplica "
          f"({sum(1 for m in d['catalog'] if m['model_id'] == 'c1')}, atteso 1)")

    # M2 — la data e' QUANDO LO SCAN HA LETTO, non quando e' arrivata.
    s2 = store_tmp(orologio=lambda: ORA)
    letto = ORA - 8 * ORA_H
    s2.store([M("openrouter", "a")], fresh_providers=["openrouter"], scan_ts=letto)
    check(s2.current()["provider_ts"]["openrouter"] == letto,
          "la fetta porta la data dello SCAN, non quella dell'arrivo")
    s3 = store_tmp(orologio=lambda: ORA)
    s3.store([M("openrouter", "a")], fresh_providers=["openrouter"])
    check(s3.current()["provider_ts"]["openrouter"] == ORA,
          "senza `scan_ts` si usa l'arrivo — invariato, non 'prudente'")
    # E mai nel futuro: un orologio sfasato sul mittente farebbe una fetta
    # eternamente giovane, che e' §5 al contrario.
    s4 = store_tmp(orologio=lambda: ORA)
    s4.store([M("openrouter", "a")], fresh_providers=["openrouter"],
             scan_ts=ORA + 100 * ORA_H)
    check(s4.current()["provider_ts"]["openrouter"] == ORA,
          "una data nel FUTURO si taglia a adesso: niente fette eternamente giovani")

    # L5 — l'invecchiamento provato sullo store VERO, non su un documento
    # scritto a mano: e' l'unica cosa che conta di questa patch.
    orologio2 = [ORA]
    s5 = store_tmp(orologio=lambda: orologio2[0])
    s5.store([M("openrouter", "a"), M("cohere", "c1")],
             fresh_providers=["openrouter", "cohere"])
    for i in range(1, 4):                      # tre giri, cohere sempre giu'
        orologio2[0] = ORA + i * 24 * ORA_H
        s5.store([M("openrouter", "a")], fresh_providers=["openrouter"])
    doc = s5.current()
    m, rep = verdetto(dict(doc, ts=orologio2[0]), "cohere", "c-nuovo",
                      ora=orologio2[0])
    check("cohere" in rep.catalog_stale_providers,
          "dopo tre giorni di carry-over la fetta e' VECCHIA sullo store vero")
    check(m is not None and m.in_catalog is None,
          "e l'assenza da quella fetta smette di essere una prova")


def _run():
    print("=" * 60)
    print("test_catalog_freshness.py — §5, chi era fresco e da quando")
    print("=" * 60)
    t_persiste()
    t_non_si_ridata()
    t_falso_sparito()
    t_assente()
    t_rimozione_vera()
    t_audit()
    print("\n" + "=" * 60)
    if FAILURES:
        print(f"{len(FAILURES)} ROSSI:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    print("TUTTO VERDE")
    return 0


def main():
    global _TMP
    _TMP = tempfile.mkdtemp(prefix="catalog_freshness_run_")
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

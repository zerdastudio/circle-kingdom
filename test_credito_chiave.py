#!/usr/bin/env python3
"""
test_credito_chiave.py — banco offline, zero rete, zero chiavi, zero LLM.

COSA DIFENDE (§27 patch §4quater). Il campo `credit` non lo produceva nessuno:
ogni regno stampava `MISSING: credit`. Ora si legge da `GET /api/v1/key` di
OpenRouter — l'endpoint che risponde alla chiave d'inferenza che GIA' abbIAMO,
invece di `/credits`, che vuole una **management key** nuova (un segreto in
piu' da creare, custodire e revocare per leggere un numero).

⚠⚠ E QUI STA TUTTA LA PATCH: `limit_remaining` **NON e' il saldo del conto**.
E' quanto resta di un TETTO DI SPESA OPZIONALE su quella singola chiave.
Le due conseguenze sono opposte e contano tutt'e due:

  · `limit` e `limit_remaining` sono **`null` quando la chiave non ha tetto**,
    che e' il caso normale. `null` = ILLIMITATA, non «zero». Leggerlo come 0.0
    farebbe scrivere al rapporto *«the account is out of credit»* su un conto
    pieno — cioe' ordinare di ricaricare, o di spostare tutti gli slot altrove,
    per un numero che nessuno ha affermato.
  · e al contrario `limit_remaining = 5.0` **non dice che il conto ha 5
    dollari**: dice che questa chiave puo' spenderne ancora 5 del suo tetto.
    Il conto puo' essere a zero — 402 ovunque — mentre quel numero e' positivo.

Per questo il risultato **non riempie `balance_usd`**: il saldo resta
sconosciuto, e il rapporto continua a dire `balance unknown`, che e' vero.

  [1] `null` E' ILLIMITATA, MAI ZERO — il controcampo della patch
  [2] IL NUMERO NON SI SPACCIA PER SALDO
  [3] IL RAPPORTO LO DICE A PAROLE
  [4] FAIL-OPEN: assente, mai inventato

Uso:  python3 test_credito_chiave.py     (exit 0 = tutto verde)
"""
import asyncio
import logging
import os
import sys

logging.disable(logging.CRITICAL)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from recruiter import openrouter_key_status                        # noqa: E402
import inspector as I                                              # noqa: E402

FAILURES = []
ORA = 1_770_000_000.0


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILURES.append(msg)
    return bool(cond)


def risposta(**d):
    """La forma documentata di `GET /api/v1/key`."""
    base = {"label": "sk-or-...", "limit": None, "limit_reset": None,
            "limit_remaining": None, "usage": 0.0, "is_free_tier": False}
    base.update(d)
    async def _get(url, headers):
        assert url.endswith("/api/v1/key"), url
        return {"data": base}
    return _get


class StagingFinto:
    def __init__(self, docs):
        self.docs = docs

    def read_all(self):
        return self.docs


def due_regni(c1, c2):
    """Due regni che dichiarano ENTRAMBI `openrouter`: il caso che nasce oggi,
    da quando ognuno legge la propria chiave."""
    def doc(regno, credit):
        return {"kingdom": regno, "ts": ORA - 600,
                "payload": {"source": regno, "period_start": 0.0, "period_end": ORA,
                            "rows": [], "recent_failures": [],
                            "credit": {"openrouter": credit},
                            "coverage": {"has_failure_data": True,
                                         "has_latency_data": True}}}
    return I.Inspector(staging=StagingFinto([doc("k1", c1), doc("k2", c2)]),
                       catalog_store=None, orologio=lambda: ORA).inspect()


def rapporto(credit):
    payload = {"source": "k1", "period_start": 0.0, "period_end": ORA,
               "rows": [{"role": "queen", "tier": "paid", "provider": "openrouter",
                         "model": "qwen", "calls": 40, "ok": 39, "failed": 1,
                         "success_rate": 0.975, "avg_duration_ms": 900.0,
                         "cost_total_usd": 1.0, "cost_avg_usd": 0.02}],
               "recent_failures": [],
               "coverage": {"has_failure_data": True, "has_latency_data": True}}
    if credit is not None:
        payload["credit"] = {"openrouter": credit}
    return I.Inspector(staging=StagingFinto([{"kingdom": "k1", "ts": ORA - 600,
                                              "payload": payload}]),
                       catalog_store=None, orologio=lambda: ORA).inspect()


# ══ [1] null è illimitata ════════════════════════════════════════════════════
async def t_null():
    print("\n[1] `null` e' ILLIMITATA, mai zero — il controcampo della patch")

    # Il caso NORMALE: nessun tetto sulla chiave.
    c = await openrouter_key_status(risposta(usage=41.5), "sk-or-x")
    check(c.get("key_limit_usd") is None,
          f"nessun tetto -> `None`, non 0.0 ({c.get('key_limit_usd')!r})")
    check(c.get("key_limit_remaining_usd") is None,
          f"e nemmeno il residuo diventa 0.0 ({c.get('key_limit_remaining_usd')!r})")
    check(c.get("key_usage_usd") == 41.5,
          "cio' che il provider dichiara davvero si legge intero")

    # IL CONTROCAMPO, ed e' la ragione per cui questa patch e' scritta cosi':
    # con un `or 0.0` il numero sarebbe zero, e zero su un conto pieno e' un
    # ordine sbagliato, non un dato mancante.
    grezzo = {"limit": None, "limit_remaining": None}
    check((grezzo.get("limit_remaining") or 0.0) == 0.0,
          "controcampo: la formula ingenua `or 0.0` darebbe ZERO su chiave illimitata")

    # Un tetto VERO si legge come tale, zero compreso: zero dichiarato non e'
    # zero dedotto, e deve passare.
    c2 = await openrouter_key_status(
        risposta(limit=20.0, limit_remaining=0.0, limit_reset="monthly", usage=20.0),
        "sk-or-x")
    check(c2.get("key_limit_remaining_usd") == 0.0,
          "uno zero DICHIARATO passa: e' un fatto, non un'assenza")
    check(c2.get("key_limit_reset") == "monthly",
          "e con lui quando si azzera, che e' meta' dell'informazione")


# ══ [2] Il numero non si spaccia per saldo ═══════════════════════════════════
async def t_non_saldo():
    print("\n[2] Il numero non si spaccia per saldo")
    c = await openrouter_key_status(
        risposta(limit=20.0, limit_remaining=5.0, usage=15.0), "sk-or-x")
    check("balance_usd" not in c,
          "`balance_usd` NON viene riempito: il saldo vero vuole `/credits` "
          "e una management key")
    check(all(k.startswith("key_") or k in ("provider", "as_of", "source", "is_free_tier")
              for k in c),
          f"i nomi dicono cosa sono — tutti `key_*` ({sorted(c)})")
    check(c.get("source") == "openrouter:/api/v1/key",
          "e il documento porta da dove viene il numero")

    # Il caso che dimostra perche' non sono la stessa cosa: il conto e' a zero
    # (402 ovunque) e il tetto della chiave ha ancora spazio.
    rep = rapporto(c)
    testo = rep.render()
    check("balance unknown" in testo,
          "il rapporto continua a dire `balance unknown`, che e' VERO")
    check("NOT the account balance" in testo,
          "e mette per iscritto che il tetto non e' il saldo")


# ══ [3] Il rapporto lo dice a parole ═════════════════════════════════════════
async def t_rapporto():
    print("\n[3] Il rapporto lo dice a parole, non con un trattino")

    senza = await openrouter_key_status(risposta(usage=41.5), "sk-or-x")
    testo = rapporto(senza).render()
    check("no spending cap" in testo,
          "chiave senza tetto: scritto a parole — un `-` si leggerebbe come zero")
    check("spent $41.50" in testo,
          "e lo speso su quella chiave si vede")

    con = await openrouter_key_status(
        risposta(limit=20.0, limit_remaining=5.0, limit_reset="monthly", usage=15.0),
        "sk-or-x")
    t2 = rapporto(con).render()
    check("$5.00 of $20.00 left" in t2 and "resets monthly" in t2,
          "col tetto: quanto resta di quanto, e quando si azzera")

    # E la riga `MISSING: credit` deve sparire solo quando il campo arriva.
    r_senza = rapporto(None)
    riga = [l for l in r_senza.render().splitlines() if l.strip().startswith("k1")]
    check(riga and "credit" in riga[0],
          f"senza il campo il rapporto lo dichiara mancante "
          f"({riga[0].strip() if riga else '—'})")
    riga2 = [l for l in rapporto(senza).render().splitlines()
             if l.strip().startswith("k1")]
    check(riga2 and "credit" not in riga2[0],
          "e smette di dichiararlo quando arriva")


# ══ [4] Fail-open ════════════════════════════════════════════════════════════
async def t_fail_open():
    print("\n[4] Fail-open: assente, mai inventato")

    check(await openrouter_key_status(risposta(), "") == {},
          "senza chiave: `{}` — non si chiama e non si inventa")

    async def esplode(url, headers):
        raise RuntimeError("rete giu'")
    check(await openrouter_key_status(esplode, "sk-or-x") == {},
          "rete giu': `{}`, e non solleva dentro chi lo chiama")

    async def strano(url, headers):
        return {"data": "non un dizionario"}
    check(await openrouter_key_status(strano, "sk-or-x") == {},
          "forma inattesa: `{}` invece di mezzi campi")

    async def vuoto(url, headers):
        return {}
    check(await openrouter_key_status(vuoto, "sk-or-x") == {},
          "risposta vuota: `{}`")

    async def sporco(url, headers):
        return {"data": {"limit": "venti", "limit_remaining": [], "usage": None}}
    c = await openrouter_key_status(sporco, "sk-or-x")
    check(c.get("key_limit_usd") is None and c.get("key_usage_usd") is None,
          "valori non numerici -> `None`, mai un cast che inventa un numero")

    # E il rapporto con `{}`: e' un campo assente, e si dichiara.
    riga = [l for l in rapporto(None).render().splitlines() if l.strip().startswith("k1")]
    check(riga and "credit" in riga[0],
          "un credito non letto resta `MISSING: credit`")


# ══ [5] Ogni regno legge la propria, e il conto si ricompone ═════════════════
async def t_per_regno():
    print("\n[5] Ogni regno legge la PROPRIA — e il conto si ricompone deterministico")
    import recruiter as R
    R._credit_cache.clear()

    chiamate = []
    def getter(nome, **kw):
        async def _g(url, headers):
            chiamate.append(nome)
            return {"data": dict({"label": nome, "limit": None, "limit_reset": None,
                                  "limit_remaining": None, "usage": 0.0,
                                  "is_free_tier": False}, **kw)}
        return _g

    c1 = await R.kingdom_credit("chiave-K1", getter("k1-key", usage=30.0))
    c2 = await R.kingdom_credit("chiave-K2", getter("k2-key", usage=12.0))
    check(set(c1) == {"openrouter"} and set(c2) == {"openrouter"},
          "ognuno ritorna il proprio `{provider: stato}`")
    check(c1["openrouter"]["key_fingerprint"] != c2["openrouter"]["key_fingerprint"],
          "chiavi diverse -> impronte diverse")
    check("chiave-K1" not in str(c1),
          "e della chiave non esce mai niente: solo l'impronta")

    # LA CACHE: il credito cambia in ore, la reflection gira molto piu' spesso.
    prima = len(chiamate)
    await R.kingdom_credit("chiave-K1", getter("k1-key", usage=999.0))
    check(len(chiamate) == prima,
          f"seconda lettura entro il TTL: nessuna chiamata in piu' ({len(chiamate)})")
    R._credit_cache.clear()

    # IL CALCOLO. Due regni, due chiavi: non si puo' sapere se e' lo stesso
    # conto, quindi non si finge di saperlo — ma quanto abbiamo speso passando
    # di li' e' vero comunque, ed e' una somma.
    rep = due_regni(c1["openrouter"], c2["openrouter"])
    cr = rep.credit["openrouter"]
    check(len(cr["keys"]) == 2,
          f"due chiavi = due voci: nessuna vince sull'altra ({len(cr['keys'])})")
    check(cr["spent_via_our_keys_usd"] == 42.0,
          f"la spesa si SOMMA — vera comunque ({cr['spent_via_our_keys_usd']})")
    check(cr["same_account"] is None,
          "ma `same_account` resta `None`: non lo sappiamo, e non e' `False`")
    check(set(cr["kingdoms"]) == {"k1", "k2"},
          f"e si sa chi ha parlato ({cr['kingdoms']})")
    testo = rep.render()
    check("same account UNKNOWN" in testo,
          "il rapporto lo dichiara invece di lasciarlo credere")
    check("$42.00" in testo and "across 2 key(s)" in testo,
          "la somma si vede, con quante chiavi la compongono")

    # STESSA chiave letta da due regni: e' certamente lo stesso conto, e le due
    # voci si fondono invece di contare la stessa spesa due volte.
    R._credit_cache.clear()
    a = await R.kingdom_credit("chiave-unica", getter("shared", usage=30.0))
    R._credit_cache.clear()
    b = await R.kingdom_credit("chiave-unica", getter("shared", usage=30.0))
    rep2 = due_regni(a["openrouter"], b["openrouter"])
    cr2 = rep2.credit["openrouter"]
    check(len(cr2["keys"]) == 1 and cr2["same_account"] is True,
          f"stessa impronta -> una voce sola, conto certo ({cr2['same_account']})")
    check(cr2["spent_via_our_keys_usd"] == 30.0,
          f"e i 30 non diventano 60: e' la stessa chiave ({cr2['spent_via_our_keys_usd']})")
    check(set(cr2["keys"][list(cr2["keys"])[0]]["kingdoms"]) == {"k1", "k2"},
          "la voce porta ENTRAMBI i regni che la usano")

    # IL CONTROCAMPO: il `setdefault` di ieri faceva vincere il primo letto.
    finto = {}
    finto.setdefault("openrouter", dict(c1["openrouter"]))
    finto.setdefault("openrouter", dict(c2["openrouter"]))
    check(finto["openrouter"]["key_label"] == "k1-key",
          "controcampo: col `setdefault` vinceva il primo e il secondo spariva")

    # E i tetti NON si sommano: due tetti da 10 non fanno 20 di capienza.
    R._credit_cache.clear()
    t1 = await R.kingdom_credit("k-a", getter("a", limit=10.0, limit_remaining=10.0, usage=0.0))
    R._credit_cache.clear()
    t2 = await R.kingdom_credit("k-b", getter("b", limit=10.0, limit_remaining=10.0, usage=0.0))
    rep3 = due_regni(t1["openrouter"], t2["openrouter"])
    testo3 = rep3.render()
    check("$20.00" not in testo3,
          "due tetti da $10 non diventano mai $20 di capienza")
    check(testo3.count("of $10.00 left") == 2,
          "si mostrano come due chiavi che si fermano a $10 ciascuna")


# ══ [6] I rilievi dell'audit su questa patch ═════════════════════════════════
async def t_audit():
    print("\n[6] I rilievi dell'audit su questa stessa patch")

    # M3 — LA STESSA MALATTIA UN PIANO SOTTO. Curato «vince il primo REGNO»
    # per la voce del provider, restava «vince il primo LETTO» per i campi
    # della chiave: con la cache a 30' per regno le due letture divergono, e
    # la riga per-chiave raccontava il passato mentre la somma era giusta.
    # E' il PoC D dell'auditor, rimesso come guardiano.
    def stato(usage, as_of):
        return {"provider": "openrouter", "as_of": as_of,
                "key_fingerprint": "aaaabbbbcccc", "key_label": "shared",
                "key_limit_usd": None, "key_limit_remaining_usd": None,
                "key_usage_usd": usage, "key_limit_reset": None,
                "is_free_tier": False, "source": "openrouter:/api/v1/key"}

    vecchio, fresco = stato(30.0, ORA - 1800), stato(45.0, ORA - 60)
    cr = due_regni(vecchio, fresco).credit["openrouter"]
    k = cr["keys"]["aaaabbbbcccc"]
    check(k["key_usage_usd"] == 45.0,
          f"vince la lettura piu' RECENTE, non la prima letta ({k['key_usage_usd']})")
    check(k["as_of"] == ORA - 60,
          "e con lei la sua data: la riga non racconta piu' il passato")
    check(set(k["kingdoms"]) == {"k1", "k2"},
          f"i regni non si perdono nella sostituzione ({k['kingdoms']})")

    # E nell'ordine opposto: il criterio e' `as_of`, non l'ordine dello staging.
    cr2 = due_regni(fresco, vecchio).credit["openrouter"]
    check(cr2["keys"]["aaaabbbbcccc"]["key_usage_usd"] == 45.0,
          "invertendo i regni il risultato non cambia: e' deterministico")
    check(cr2["spent_via_our_keys_usd"] == 45.0,
          f"e la somma non conta due volte la stessa chiave "
          f"({cr2['spent_via_our_keys_usd']})")

    # Una lettura SENZA `as_of` non deve scalzare una datata.
    senza = dict(fresco); senza.pop("as_of"); senza["key_usage_usd"] = 1.0
    cr3 = due_regni(fresco, senza).credit["openrouter"]
    check(cr3["keys"]["aaaabbbbcccc"]["key_usage_usd"] == 45.0,
          "una lettura senza data non scalza una datata: non si sa se e' piu' nuova")

    # L3 — un `credit` senza impronta E senza campi chiave non e' una chiave:
    # registrarlo stamperebbe «no spending cap» su dati che non esistono.
    rep = due_regni({"provider": "openrouter", "nota": "scritto a mano"}, fresco)
    cr4 = rep.credit["openrouter"]
    check(len(cr4["keys"]) == 1,
          f"un documento di forma ignota non diventa una chiave ({len(cr4['keys'])})")
    check("no spending cap" not in rep.render().split("spent via")[0].split("key ?")[-1]
          or "?k1" not in rep.render(),
          "e non produce una riga di numeri inventati")

    # M5 — L'AS_OF SI CONFRONTA ANCHE CONTRO L'OROLOGIO. Un regno con l'ora
    # avanti vincerebbe la riga per-chiave PER SEMPRE, e nessun confronto fra
    # pari lo scoprirebbe perche' vince davvero ogni volta. E' M2 sull'altro
    # campo: una data che nessuno ha verificato contro il presente.
    futuro = stato(1.0, ORA + 10 * 3600)
    cr6 = due_regni(futuro, fresco).credit["openrouter"]
    check(cr6["keys"]["aaaabbbbcccc"]["key_usage_usd"] == 45.0,
          f"una lettura DATATA NEL FUTURO non scalza quella vera "
          f"({cr6['keys']['aaaabbbbcccc']['key_usage_usd']})")
    cr7 = due_regni(fresco, futuro).credit["openrouter"]
    check(cr7["keys"]["aaaabbbbcccc"]["key_usage_usd"] == 45.0,
          "...in tutti e due gli ordini: il clamp non dipende da chi arriva prima")

    # L6 — UN RESIDUO NEGATIVO E' UNO STATO NOTO, NON UN VALORE ASSENTE.
    # `_finito` nasce per i PREZZI, dove sotto zero e' una sentinella del
    # router. Riusato qui buttava via «sopra il tetto», che e' esattamente lo
    # stato che manda i 402: un guasto noto letto come ignoto e' peggio di uno
    # ignoto, perche' chi legge smette di cercarlo.
    sforato = {"provider": "openrouter", "as_of": ORA, "key_fingerprint": "ffff11112222",
               "key_limit_usd": 10.0, "key_limit_remaining_usd": -3.5,
               "key_usage_usd": 13.5, "key_limit_reset": "monthly",
               "is_free_tier": False}
    r = due_regni(sforato, fresco)
    testo = r.render()
    check("OVER CAP by $3.50" in testo,
          "un residuo negativo si stampa come SOPRA IL TETTO, non «unknown»")
    check("remaining unknown" not in testo,
          "e non finisce piu' fra le cose che non sappiamo")
    check(r.credit["openrouter"]["spent_via_our_keys_usd"] == 58.5,
          f"e la spesa si somma lo stesso "
          f"({r.credit['openrouter']['spent_via_our_keys_usd']})")

    # Ma un documento CON campi chiave e senza impronta si conserva: e' una
    # lettura vera di un mittente vecchio, e buttarla sarebbe l'errore opposto.
    magro = {"provider": "openrouter", "key_usage_usd": 7.0, "as_of": ORA}
    cr5 = due_regni(magro, fresco).credit["openrouter"]
    check(len(cr5["keys"]) == 2 and cr5["spent_via_our_keys_usd"] == 52.0,
          f"una lettura vera senza impronta si tiene, sotto il suo regno "
          f"({cr5['spent_via_our_keys_usd']})")


async def main():
    print("=" * 60)
    print("test_credito_chiave.py — §4quater, il tetto della chiave non e' il saldo")
    print("=" * 60)
    await t_null()
    await t_non_saldo()
    await t_rapporto()
    await t_fail_open()
    await t_per_regno()
    await t_audit()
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

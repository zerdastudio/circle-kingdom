#!/usr/bin/env python3
"""
test_deprecate_race_fix.py -- il fix elimina la corsa che m6 aveva dimostrato?

STESSO scenario di m6_scrittura_contro_scrittura.py (scritture via executor
contro deprecazioni concorrenti), ma ora deprecate() e' async e passa
dall'UNICO executor thread come tutto il resto -- quindi niente piu' thread
separati da lanciare: lo stress giusto e' molte coroutine concorrenti sullo
stesso event loop, non piu' thread in corsa sulla stessa connessione.

m6 aveva sollevato sqlite3.InterfaceError su 1 corsa su 3, a carico piu'
BASSO di questo. Qui giro 10 corse a carico piu' ALTO: se il bug fosse
ancora li', a queste probabilita' non passerebbe inosservato.
"""
import asyncio, os, random, sys, tempfile, time
import elder_memory as em

ESITI = []


def check(ok, testo, extra=""):
    ESITI.append(bool(ok))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


def fake_embed(text, task_type="RETRIEVAL_DOCUMENT"):
    rnd = random.Random(hash(text) & 0xFFFF)
    v = [rnd.gauss(0, 1) for _ in range(em.EMBEDDING_DIM)]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


em._embed_sync = fake_embed


async def t1_caso_base():
    print("\n[1] Caso base: deprecate() esiste, e' async, fa il suo lavoro")
    p = tempfile.mktemp(suffix=".db")
    mem = em.WisdomMemory(p)
    await mem.add_pattern("x1", "pattern x1", em.Domain.CROSS_DOMAIN, certified=True)
    await mem.deprecate("x1")
    row = mem.conn.execute(
        "SELECT epistemic_status FROM wisdom_patterns WHERE id='x1'"
    ).fetchone()
    check(row["epistemic_status"] == "DEPRECATED", "deprecate() marca DEPRECATED",
          row["epistemic_status"])
    check(asyncio.iscoroutinefunction(em.WisdomMemory.deprecate),
          "deprecate e' davvero una coroutine, non sincrona per sbaglio")
    check(hasattr(mem, "manual_deprecate") and not asyncio.iscoroutinefunction(
          em.WisdomMemory.manual_deprecate),
          "manual_deprecate resta sincrona e disponibile — l'uso CLI/admin non e' rotto")
    mem.close()
    os.unlink(p)


async def t2_corsa_ripetuta():
    print("\n[2] Lo STESSO scenario di m6, ma tutto async, ripetuto 10 volte")
    print("    (m6 sincrono aveva fallito 1 corsa su 3, a carico piu' basso)")
    ERRORI_TOTALI = []

    for corsa in range(10):
        p = tempfile.mktemp(suffix=".db")
        mem = em.WisdomMemory(p)
        for i in range(80):
            await mem.add_pattern(f"p{i}", f"pattern {i}", em.Domain.CROSS_DOMAIN,
                                  confidence=0.9, certified=True)

        smetti = asyncio.Event()
        contatori = {"confirm": 0, "deprecate": 0}

        async def scritture(nome):
            n = 0
            while not smetti.is_set():
                try:
                    pid = f"p{n % 80}"
                    await mem.confirm_pattern(pid, new_confidence=0.7)
                    contatori["confirm"] += 1
                    n += 1
                except Exception as e:
                    ERRORI_TOTALI.append((corsa, "confirm", repr(e)))
                await asyncio.sleep(0)

        async def deprecazioni(nome, offset):
            n = 0
            while not smetti.is_set():
                try:
                    await mem.deprecate(f"p{(n + offset) % 80}")
                    contatori["deprecate"] += 1
                    n += 1
                except Exception as e:
                    ERRORI_TOTALI.append((corsa, "deprecate", repr(e)))
                await asyncio.sleep(0)

        tasks = [asyncio.create_task(scritture("s1"))]
        tasks += [asyncio.create_task(deprecazioni(f"d{i}", i)) for i in range(4)]

        await asyncio.sleep(0.6)   # 10 corse x 0.6s > durata totale di m6 (3s x 1 corsa)
        smetti.set()
        await asyncio.gather(*tasks, return_exceptions=True)

        n_wp  = mem.conn.execute("SELECT COUNT(*) c FROM wisdom_patterns").fetchone()["c"]
        n_vec = mem.conn.execute("SELECT COUNT(*) c FROM vec_wisdom").fetchone()["c"]
        allineato = (n_wp == n_vec)
        mem.close()
        os.unlink(p)

        print(f"    corsa {corsa+1:2d}: confirm={contatori['confirm']:4d}  "
              f"deprecate={contatori['deprecate']:4d}  "
              f"wp={n_wp} vec={n_vec} {'ok' if allineato else 'DISALLINEATO'}")
        if not allineato:
            ERRORI_TOTALI.append((corsa, "disallineamento", f"wp={n_wp} vec={n_vec}"))

    check(len(ERRORI_TOTALI) == 0,
          f"zero errori su 10 corse (m6 sincrono: 1 errore su 3 corse, carico minore)",
          f"errori={len(ERRORI_TOTALI)}" if ERRORI_TOTALI else "")
    for corsa, tipo, err in ERRORI_TOTALI[:5]:
        print(f"       corsa {corsa}: [{tipo}] {err}")


async def t3_chiamanti_usano_la_versione_giusta():
    print("\n[3] I tre chiamanti (muse V1, muse V2, hermit) usano deprecate(), non manual_")
    import inspect
    import muse, hermit
    src_muse   = inspect.getsource(muse)
    src_hermit = inspect.getsource(hermit)
    check(src_muse.count("await elder_memory.deprecate(") == 2,
          "muse.py: entrambe le versioni (V1 e V2) chiamano la versione async",
          f"trovate {src_muse.count('await elder_memory.deprecate(')}")
    check("elder_memory.manual_deprecate(" not in src_muse,
          "muse.py: nessuna chiamata sincrona rimasta")
    check(src_hermit.count("await elder_memory.deprecate(") == 1,
          "hermit.py: usa la versione async")
    check("elder_memory.manual_deprecate(" not in src_hermit,
          "hermit.py: nessuna chiamata sincrona rimasta")


async def main():
    print("=" * 70)
    print("FIX manual_deprecate -> deprecate() -- il bug e' davvero chiuso?")
    print("=" * 70)
    for t in (t1_caso_base, t2_corsa_ripetuta, t3_chiamanti_usano_la_versione_giusta):
        try:
            await t()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(False, f"{t.__name__} e' morto: {e!r}")

    print("\n" + "=" * 70)
    ko = ESITI.count(False)
    print(f"{len(ESITI)} controlli -- {'TUTTO VERDE' if not ko else f'{ko} FALLIMENTI'}")
    sys.exit(1 if ko else 0)


asyncio.run(main())

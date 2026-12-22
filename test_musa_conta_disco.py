#!/usr/bin/env python3
"""
Banco D31 (11/10, plancia): la Musa di K2 conta dal disco, non solo dalla RAM.

Dal vivo, 11/10: `sessions_since_muse` nasceva a 0 a ogni avvio del Drago e la
Musa partiva solo a MUSE_BATCH (10) sessioni nella STESSA vita del processo. K2
riparte a ogni `up -d`, a ogni riaccensione del PC e a ogni congelamento (l'ultimo
alle 12:21), e in 10 giorni ha fatto 10 sessioni sparse su molte vite: 10
transcript `.json` sul disco, 0 `.musing`, `muse_cost` = 0 in tutte le sessioni,
`elder/kingdom.db` fermo al 02/10.

Cosa prova:
  [1] al primo giro dopo l'avvio il conto riparte dai transcript non ancora presi
      sul disco: 10 in box pubbliche fanno partire la Musa, le box private non
      contano, un file illeggibile non conta;
  [2] sotto la soglia il conto resta e si completa con le sessioni nuove; il
      conto dal disco si fa UNA volta per vita, non a ogni giro del ciclo;
  [3] il massimo e non la somma: una sessione chiusa prima del conto ha gia' il
      suo +1 e il suo file, e non vale due;
  [4] senza Monaco (box private non verificabili) niente conto, come `_run_muse`;
  [5] il cablaggio: il ciclo a coda vuota chiama ancora `_maybe_run_muse`.

Sul codice di prima esplode al primo controllo: 10 transcript sul disco e la Musa
non parte.

Offline: nessuna chiave vera, nessuna rete, niente scritto fuori da una cartella
temporanea.
Uso:  python3 test_musa_conta_disco.py     (exit 0 = tutto verde)
"""
import asyncio
import inspect
import json
import logging
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)

# ── isolamento: gli stessi percorsi che isola test_k2_offline ────────────────
TMP = tempfile.mkdtemp(prefix="musa_disco_")
os.environ["TEMPLE_ROOT"]           = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_TRANSCRIPT_DIR"] = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_LEGACY_TRANSCRIPT_DIR"] = os.path.join(TMP, "legacy")
os.environ["CIRCLE_KINGDOM_DB"]     = os.path.join(TMP, "monk2.db")
os.environ["ELDER_WISDOM_DB"]       = os.path.join(TMP, "global.db")
os.environ["KINGDOM2_TOWER_DIR"]    = os.path.join(TMP, "circle_tower")
os.environ["CIRCLE_MAIL_DIR"]       = os.path.join(TMP, "mail2")
os.environ["MUSE_BATCH"]            = "10"
for k in ("GEMINI_API_KEY", "OPENAI_API_KEY"):
    os.environ.setdefault(k, "offline-dummy")

ESITI = []


def check(ok, testo, extra=""):
    ESITI.append((testo, bool(ok)))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


def head(n, titolo):
    print(f"\n[{n}] {titolo}")


class FakeMail:
    def __init__(self):
        self.sent = []

    def notify(self, kind, msg, **kw):
        self.sent.append((kind, msg))


_N = [0]


def scrivi(box, n, prio="normal"):
    """n transcript `.json` nella box, nella forma che salva il Drago."""
    from pathlib import Path
    import circle_dragon as CD
    d = Path(CD.TRANSCRIPT_DIR) / box / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    for _ in range(n):
        _N[0] += 1
        sid = f"s-{_N[0]:04d}"
        (d / f"{sid}.json").write_text(json.dumps({
            "session_id": sid, "circle_context": box, "muse_priority": prio,
            "turns": [{"figure": "elder", "output": f"lezione {sid}"}]}), encoding="utf-8")


def svuota():
    import shutil
    import circle_dragon as CD
    shutil.rmtree(CD.TRANSCRIPT_DIR, ignore_errors=True)


async def drago(monk):
    """Un Drago senza daemon: solo lo stato che `_maybe_run_muse` legge. La Musa
    non parte davvero: `_spawn_bg` annota il nome e chiude la coroutine."""
    import circle_dragon as CD
    d = CD.CircleDragon.__new__(CD.CircleDragon)
    d.monk, d.mail, d.memory, d.muse, d.smuggler = monk, FakeMail(), None, None, None
    d._muse_boxes = {}
    d._muse_lock = asyncio.Lock()
    d.sessions_since_muse = 0
    d._muse_seeded = False
    d.partite = []

    def _spawn_bg(coro, name):
        d.partite.append(name)
        coro.close()
    d._spawn_bg = _spawn_bg
    return d


async def t1_dal_disco(monk):
    head(1, "al primo giro il conto riparte dai transcript sul disco")
    svuota()
    scrivi("kingdom", 6)
    scrivi("kingdom_code", 4)
    scrivi("privata", 5)                       # box con muse_compress_allowed=0
    import circle_dragon as CD
    from pathlib import Path
    rotto = Path(CD.TRANSCRIPT_DIR) / "kingdom" / "sessions" / "rotto.json"
    rotto.write_text("{non e' json", encoding="utf-8")
    d = await drago(monk)
    await d._maybe_run_muse()
    check(d.partite == ["muse.run"],
          "10 transcript in box pubbliche (6 + 4) fanno partire la Musa", d.partite)
    check(d.sessions_since_muse == 0, "e il conto torna a 0 dopo lo scatto",
          d.sessions_since_muse)
    check(getattr(d, "_muse_seeded", None) is True, "il conto dal disco e' segnato come fatto")

    svuota()
    scrivi("privata", 12)
    d = await drago(monk)
    await d._maybe_run_muse()
    check(d.partite == [] and d.sessions_since_muse == 0,
          "12 transcript solo in una box privata: non contano, la Musa non parte",
          f"partite={d.partite} conto={d.sessions_since_muse}")


async def t2_sotto_soglia(monk):
    head(2, "sotto la soglia il conto resta, e il disco si legge una volta sola")
    svuota()
    scrivi("kingdom", 7)
    d = await drago(monk)
    await d._maybe_run_muse()
    check(d.partite == [] and d.sessions_since_muse == 7,
          "7 sul disco: niente Musa, il conto parte da 7",
          f"partite={d.partite} conto={d.sessions_since_muse}")
    scrivi("kingdom", 5)                        # file nuovi, ma il conto e' gia' fatto
    await d._maybe_run_muse()
    check(d.sessions_since_muse == 7,
          "un secondo giro non rilegge il disco (il conto e' una volta per vita)",
          d.sessions_since_muse)
    d.sessions_since_muse += 3                  # tre sessioni chiuse in questa vita
    await d._maybe_run_muse()
    check(d.partite == ["muse.run"], "7 dal disco + 3 sessioni nuove = 10: la Musa parte",
          d.partite)


async def t3_massimo(monk):
    head(3, "il massimo, non la somma")
    svuota()
    scrivi("kingdom", 5)
    d = await drago(monk)
    d.sessions_since_muse = 2                   # due sessioni gia' chiuse, file gia' sul disco
    await d._maybe_run_muse()
    check(d.sessions_since_muse == 5 and d.partite == [],
          "conto 2 in RAM e 5 file sul disco: il conto e' 5, non 7",
          f"conto={d.sessions_since_muse}")
    svuota()
    scrivi("kingdom", 1)
    d = await drago(monk)
    d.sessions_since_muse = 4
    await d._maybe_run_muse()
    check(d.sessions_since_muse == 4, "conto 4 in RAM e 1 file: resta 4", d.sessions_since_muse)


async def t4_senza_monaco():
    head(4, "senza Monaco niente conto, come `_run_muse` (fail-closed)")
    svuota()
    scrivi("kingdom", 10)
    d = await drago(None)
    await d._maybe_run_muse()
    check(d.partite == [] and d._muse_seeded is False,
          "monk=None: la Musa non parte e il conto non si segna come fatto",
          f"partite={d.partite} seeded={d._muse_seeded}")


def t5_cablaggio():
    head(5, "il cablaggio")
    import circle_dragon as CD
    src = inspect.getsource(CD.CircleDragon.run)
    vuota = src.split("except asyncio.QueueEmpty", 1)
    check(len(vuota) == 2 and "_maybe_run_muse()" in vuota[1].split("continue", 1)[0],
          "a coda vuota il ciclo chiama ancora `_maybe_run_muse`")
    init = inspect.getsource(CD.CircleDragon.__init__)
    check("self._muse_seeded" in init and "= False" in init.split("self._muse_seeded", 1)[1][:40],
          "`__init__` nasce con `_muse_seeded = False`")


async def tutto():
    from circle_monk import CircleMonk
    monk = CircleMonk(os.environ["CIRCLE_KINGDOM_DB"])
    await monk.register_reunion("privata", memory_db_path="",
                                muse_compress_allowed=False)
    await t1_dal_disco(monk)
    await t2_sotto_soglia(monk)
    await t3_massimo(monk)
    await t4_senza_monaco()
    t5_cablaggio()


def main():
    print("=" * 74)
    print("BANCO — D31: la Musa di K2 conta i transcript sul disco")
    print("=" * 74)
    try:
        asyncio.run(tutto())
    except Exception as e:
        import traceback
        traceback.print_exc()
        check(False, f"il banco e' esploso ({type(e).__name__}: {e})")
    print("\n" + "=" * 74)
    falliti = [t for t, ok in ESITI if not ok]
    if falliti:
        print(f"{len(falliti)} FALLITI su {len(ESITI)}:")
        for t in falliti:
            print(f"  - {t}")
        sys.exit(1)
    print(f"{len(ESITI)} controlli — TUTTO VERDE")


import shutil as _shutil


if __name__ == "__main__":
    _code = 1
    try:
        _code = main()
    except SystemExit as _exit:
        _code = _exit.code
        raise
    finally:
        if _code in (None, 0):
            _shutil.rmtree(TMP)
        else:
            print(f"  (the run's files stay in {TMP})")
    sys.exit(_code)

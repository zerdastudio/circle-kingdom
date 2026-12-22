#!/usr/bin/env python3
"""
test_conto_figure_k2.py — banco offline, zero rete, zero chiavi.

D22 (10/10, plancia): nel cerchio `news` in standard c'era una chiamata a Google,
e il conto per figura di K2 chiudeva con `muse=$0.00000`. La plancia ha pensato a
una Musa pagata e messa a $0. Sul codice:

  - la colonna `muse` non si riempiva MAI: `_figure_from_role` la dava ai ruoli
    `muse` / `muse_*`, che non esistono piu'. Il ruolo vero della Musa e'
    `elder_muse`, e finiva in `other` insieme al Consul;
  - la riga `Session closed` stampava kid, elder, oracle e muse, ma non `other`:
    le parti non facevano il totale.

  [1] ogni ruolo che K2 registra va nella sua colonna — elenco CHIUSO, a mano
      (regola 10): un ruolo nuovo senza una riga qui fa rosso
  [2] il conto di una sessione: la Musa nella sua colonna, il Consul in `other`,
      e la riga di log stampa tutte le parti, che sommano al totale

Uso:  python3 test_conto_figure_k2.py     (exit 0 = tutto verde)
"""
import tempfile
import shutil
_TMP = None
import asyncio
import logging
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

ESITI = []


def check(ok, testo, extra=""):
    ESITI.append((testo, bool(ok)))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


class Presa(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.righe = []

    def emit(self, record):
        self.righe.append(record.getMessage())


# Dove deve finire il costo di ogni ruolo che `circle_smuggler_setup` registra.
# ⚠️ Si allunga A MANO, col perche' accanto.
ATTESO = {
    "kid":             "kid",
    "elder":           "elder",
    "elder_muse":      "muse",      # D22: la Musa ha il suo ruolo, e la sua colonna
    "oracle_open":     "oracle",
    "oracle_close":    "oracle",
    "oracle_training": "oracle",
    "consul":          "other",     # fuori dalle quattro figure del cerchio, per scelta
}


def t1_ruoli():
    print("\n[1] Ogni ruolo registrato va nella sua colonna")
    import circle_smuggler_setup as S2
    import circle_alchemist as CA
    S2.logger.setLevel(logging.CRITICAL)
    for k in ("DEEPSEEK_API_KEY", "GEMINI_API_KEY", "OPENAI_API_KEY", "ORACLE_API_KEY", "MISTRAL_API_KEY"):
        os.environ[k] = "offline-dummy"
    sm = S2.build_smuggler()
    registrati = sorted(sm.roles)
    check(registrati == sorted(ATTESO),
          "l'elenco dei ruoli di K2 e' quello scritto qui: un ruolo nuovo dichiara la sua colonna",
          f"registrati {registrati}")
    for ruolo, colonna in ATTESO.items():
        vera = CA._figure_from_role(ruolo)
        check(vera == colonna, f"{ruolo} -> {colonna}", f"oggi: {vera}")


async def t2_sessione():
    print("\n[2] Il conto di una sessione: le parti fanno il totale")
    import circle_alchemist as CA
    d = tempfile.mkdtemp(prefix="conto_k2_", dir=_TMP)          # niente relativo alla cartella di lavoro (D12)
    alc = CA.CircleAlchemist(db_path=os.path.join(d, "alch.db"))
    presa = Presa()
    CA.logger.addHandler(presa)
    CA.logger.setLevel(logging.INFO)
    try:
        alc.set_session("SESSIONE-D22", mode="pro_circle")
        for ruolo, costo in (("kid", 0.00672), ("elder", 0.00074), ("oracle_close", 0.00408),
                             ("elder_muse", 0.00300), ("consul", 0.00047)):
            await alc.register_consumption(ruolo, "m", "p", 100, 50, costo)
        await alc.close_session("SESSIONE-D22")
        riga = [r for r in presa.righe if "Session closed" in r]
        r = riga[0] if riga else ""
        check("muse=$0.00300" in r, "la Musa (`elder_muse`) ha la sua colonna, non `other`", r)
        check("other=$0.00047" in r, "la riga stampa anche `other` (il Consul)", r)
        parti = [float(x) for x in re.findall(r"(?:kid|elder|oracle|muse|other)=\$([0-9.]+)", r)]
        tot = re.search(r"total=\$([0-9.]+)", r)
        check(tot and len(parti) == 5 and abs(sum(parti) - float(tot.group(1))) < 1e-5,
              "le cinque parti stampate sommano al totale", f"parti {parti}, totale {tot and tot.group(1)}")
    finally:
        CA.logger.removeHandler(presa)
        alc.close()



def _run():
    print("=" * 74)
    print("BANCO — il conto per figura di K2 (D22)")
    print("=" * 74)
    for sezione in (t1_ruoli, t2_sessione):
        try:
            esito = sezione()
            if asyncio.iscoroutine(esito):
                asyncio.run(esito)
        except Exception as e:
            check(False, f"{sezione.__name__}: la sezione e' esplosa ({type(e).__name__}: {e})")
    falliti = [n for n, ok in ESITI if not ok]
    print("\n" + "=" * 74)
    if falliti:
        print(f"{len(ESITI) - len(falliti)} ok, {len(falliti)} FALLITI:")
        for n in falliti:
            print(f"  - {n}")
        return 1
    print(f"{len(ESITI)} controlli — TUTTO VERDE")
    return 0


def main():
    global _TMP
    _TMP = tempfile.mkdtemp(prefix="conto_figure_k2_run_")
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

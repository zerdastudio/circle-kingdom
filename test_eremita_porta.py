#!/usr/bin/env python3
"""
Banco DA_FARE 199 (11/10): l'Eremita da terminale passa dal Drago, e scrive nella box giusta.

Il Re vuole insegnare all'Elder un testo sul Regno, nella box `kingdom`. Letto sul codice, la porta del
terminale non poteva farlo: `circle_king.py hermit` chiamava `hermit.cmd_hermit`, che processa nel
processo del CLI e apre SEMPRE `ELDER_WISDOM_DB` (la memoria globale), qualunque `--reunion`; salta
`hermit_allowed`; e `--queue` scrive in una coda che nessuno legge (DA_FARE 88).

Cosa prova:
  [1] `circle_king.py hermit FILE --reunion kingdom` scrive UN ordine `hermit` per il Drago (percorso
      assoluto, box, nome, dominio) e NON fa girare il ciclo nel processo del CLI;
  [2] i rifiuti a costo zero, senza ordine: box inesistente (finirebbe nella memoria globale), file
      assente, file oltre HERMIT_CORPUS_MAX_CHARS, `--queue`;
  [3] `hermit.py` da solo: `--queue` e una box diversa da `default` si rifiutano, `default` gira;
  [4] il Drago: l'ordine `hermit` lega il ciclo alla memoria DELLA BOX, e una box con
      `hermit_allowed=0` viene rifiutata e notificata;
  [5] (12/10) la coda: `load_queued_files`, la lettrice della Musa senza chiamanti, non c'e' piu';
      `queue_file` resta perche' scrive il formato che lo Scout dell'Eremita legge, e il giro
      scrittura -> Scout lo prova. E il primo turno chiede la fiducia che `apply_hermit_to_memory`
      applica (prima chiedeva 0,55-0,70 contro un pavimento di 0,60).

Sul codice di prima esplode al primo controllo: nessun ordine, il ciclo gira nel CLI.

Offline: nessuna chiave vera, nessuna rete, niente scritto fuori da una cartella temporanea.
Uso:  python3 test_eremita_porta.py     (exit 0 = tutto verde)
"""
import asyncio
import contextlib
import glob
import io
import json
import logging
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
logging.disable(logging.CRITICAL)

TMP = tempfile.mkdtemp(prefix="eremita_porta_")
os.environ["TEMPLE_ROOT"]           = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_TRANSCRIPT_DIR"] = os.path.join(TMP, "museboxes")
os.environ["CIRCLE_KINGDOM_DB"]     = os.path.join(TMP, "monk2.db")
os.environ["ELDER_WISDOM_DB"]       = os.path.join(TMP, "global.db")
os.environ["KINGDOM2_TOWER_DIR"]    = os.path.join(TMP, "circle_tower")
os.environ["CIRCLE_MAIL_DIR"]       = os.path.join(TMP, "mail2")
os.environ["HERMIT_QUEUE"]          = os.path.join(TMP, "hermit_queue")
os.environ["HERMIT_CORPUS_MAX_CHARS"] = "500"
os.environ["CIRCLE_ENV_FILE"]       = os.path.join(TMP, "nessun_env")   # niente .env.k2 dalla cwd
for k in ("GEMINI_API_KEY", "OPENAI_API_KEY"):
    os.environ.setdefault(k, "offline-dummy")

ESITI = []


def check(ok, testo, extra=""):
    ESITI.append((testo, bool(ok)))
    print(f"  {'ok  ' if ok else 'FAIL'} {testo}" + (f"   [{extra}]" if extra else ""))


def head(n, titolo):
    print(f"\n[{n}] {titolo}")


def scrivi(nome, testo):
    p = os.path.join(TMP, nome)
    with open(p, "w", encoding="utf-8") as f:
        f.write(testo)
    return p


def ordini():
    import circle_king as CK
    out = []
    for p in sorted(glob.glob(os.path.join(CK.INBOX, "*.json"))):
        with open(p, encoding="utf-8") as f:
            out.append(json.load(f))
    return out


def svuota_posta():
    import circle_king as CK
    for p in glob.glob(os.path.join(CK.INBOX, "*.json")):
        os.remove(p)


def zitto(fn, *a):
    buf = io.StringIO()
    codice = None
    with contextlib.redirect_stdout(buf):
        try:
            fn(*a)
        except SystemExit as e:
            codice = e.code
    return buf.getvalue(), codice


class Spia:
    """Al posto di `hermit._process_cli`: conta, non spende."""
    def __init__(self):
        self.chiamate = []

    async def __call__(self, *a, **kw):
        self.chiamate.append(a)


async def prepara_box():
    from circle_monk import CircleMonk
    monk = CircleMonk(os.environ["CIRCLE_KINGDOM_DB"])
    await monk.register_reunion("kingdom", memory_db_path=os.path.join(TMP, "kingdom.db"))
    await monk.register_reunion("chiusa", memory_db_path=os.path.join(TMP, "chiusa.db"),
                                hermit_allowed=False)
    return monk


def t1_ordine(spia):
    head(1, "circle_king.py hermit manda un ordine al Drago")
    import circle_king as CK
    svuota_posta()
    f = scrivi("regno.md", "The Kingdom in brief. " * 5)
    out, _ = zitto(CK.cmd_hermit, [f, "--reunion", "kingdom", "--name", "regno_2026_10",
                                   "--domain", "code_patterns"])
    o = ordini()
    check(len(o) == 1 and o[0].get("type") == "hermit", "un ordine `hermit` nella casella del Drago",
          f"{o}")
    if o:
        o = o[0]
        check(o.get("circle_context") == "kingdom" and o.get("name") == "regno_2026_10"
              and o.get("domain") == "code_patterns",
              "porta box, nome e dominio", f"{o}")
        check(os.path.isabs(o.get("file", "")) and os.path.samefile(o["file"], f),
              "il percorso e' assoluto e punta al file", o.get("file"))
    check(spia.chiamate == [], "il ciclo NON gira nel processo del CLI", f"{len(spia.chiamate)} chiamate")
    check("eremita:regno_2026_10" in out, "dice l'etichetta dei pattern", out.strip()[-80:])


def t2_rifiuti(spia):
    head(2, "i rifiuti a costo zero, senza ordine")
    import circle_king as CK
    f = scrivi("corto.md", "short text")
    casi = [
        ("box inesistente", [f, "--reunion", "kingdon"], "non esiste"),
        ("file assente", [os.path.join(TMP, "manca.md"), "--reunion", "kingdom"], "non trovato"),
        ("file oltre HERMIT_CORPUS_MAX_CHARS (500)", [scrivi("lungo.md", "x" * 501), "--reunion", "kingdom"],
         "HERMIT_CORPUS_MAX_CHARS"),
        ("--queue", [f, "--reunion", "kingdom", "--queue"], "DA_FARE 88"),
    ]
    for nome, args, parola in casi:
        svuota_posta()
        out, _ = zitto(CK.cmd_hermit, args)
        check(ordini() == [] and parola in out, f"{nome}: nessun ordine, e lo dice", out.strip()[:90])
    check(not os.path.isdir(os.environ["HERMIT_QUEUE"]) or not os.listdir(os.environ["HERMIT_QUEUE"]),
          "niente scritto nella coda morta")
    check(spia.chiamate == [], "e nessun ciclo partito")


def t3_hermit_da_solo(spia):
    head(3, "hermit.py da solo: memoria globale e basta")
    import hermit
    f = scrivi("solo.md", "short text")
    _, codice = zitto(hermit.cmd_hermit, [f, "--queue"])
    check(codice == 2 and spia.chiamate == [], "--queue: rifiutato (uscita 2), nessun ciclo", codice)
    _, codice = zitto(hermit.cmd_hermit, [f, "--reunion", "kingdom"])
    check(codice == 2 and spia.chiamate == [],
          "--reunion kingdom: rifiutato, perche' da qui scriverebbe nella globale", codice)
    _, codice = zitto(hermit.cmd_hermit, [f])
    check(codice is None and len(spia.chiamate) == 1 and spia.chiamate[0][3] == "default",
          "box 'default': il ciclo gira come prima", f"{codice} {spia.chiamate}")


async def t4_drago(monk):
    head(4, "il Drago lega il ciclo alla memoria della box")
    import circle_dragon as CD
    import hermit

    class Mail:
        def __init__(self):
            self.sent = []

        def notify(self, kind, msg, **kw):
            self.sent.append((kind, msg))

    globale = object()
    d = CD.CircleDragon.__new__(CD.CircleDragon)
    d.monk, d.mail, d.memory, d.smuggler = monk, Mail(), globale, None
    d._memory_boxes = {}
    visto = {}

    class HS:
        error = ""
        entries_added = 3

        def summary(self):
            return "finto"

    async def finto_muse(**kw):
        visto.update(kw)
        return HS()

    async def finto_apply(hs, memory):
        visto["scritto_in"] = memory
        return hs
    vecchi = hermit.run_hermit_muse, hermit.apply_hermit_to_memory
    hermit.run_hermit_muse, hermit.apply_hermit_to_memory = finto_muse, finto_apply
    try:
        f = scrivi("drago.md", "short text")
        await d._run_hermit({"type": "hermit", "file": f, "name": "regno_2026_10",
                             "circle_context": "kingdom"})
        mem = visto.get("scritto_in")
        check(mem is not None and mem is not globale, "scrive in una memoria che non e' la globale",
              type(mem).__name__)
        check(mem is d._memory_boxes.get("kingdom") and os.path.isfile(os.path.join(TMP, "kingdom.db")),
              "ed e' quella della box `kingdom` (kingdom.db)", sorted(d._memory_boxes))
        check(visto.get("source_name") == "regno_2026_10" and visto.get("reunion_id") == "kingdom",
              "col nome dell'ordine e la box", f"{visto.get('source_name')} {visto.get('reunion_id')}")

        visto.clear()
        await d._run_hermit({"type": "hermit", "file": f, "name": "x", "circle_context": "chiusa"})
        check(visto == {} and any(k == "hermit_refused" for k, _ in d.mail.sent),
              "box con hermit_allowed=0: niente ciclo, e il Re lo sa", f"{d.mail.sent}")
    finally:
        hermit.run_hermit_muse, hermit.apply_hermit_to_memory = vecchi
        for m in d._memory_boxes.values():
            with contextlib.suppress(Exception):
                m.close()


def t5_coda_e_fiducia():
    head(5, "la coda serve lo Scout, e il primo turno chiede la fiducia che si applica")
    import re
    import hermit
    import scout_hermit
    check(not hasattr(hermit, "load_queued_files"),
          "`load_queued_files` non c'e' piu': nessuna Musa legge la coda (DA_FARE 88)")
    f = scrivi("nota_re.md", "Bakery margins: the flour price drives the dough calculator.")
    dest = hermit.queue_file(f, "nota_del_re", "business", "kingdom")
    try:
        trovati = asyncio.run(scout_hermit.HermitScout.from_env().raw("dough calculator flour"))
        check(len(trovati) == 1 and trovati[0].title == "King's note: nota_del_re"
              and trovati[0].excerpt.startswith("Bakery margins") and "hermit_meta" not in trovati[0].excerpt,
              "`queue_file` scrive il formato che lo Scout dell'Eremita legge (nome, testo senza intestazione)",
              [(r.title, r.excerpt[:30]) for r in trovati])
    finally:
        os.remove(dest)
    lo, hi = hermit.HERMIT_CONFIDENCE_FLOOR, hermit.HERMIT_CONFIDENCE_CAP
    intervalli = re.findall(r"(\d\.\d\d)\s*[-–]\s*(\d\.\d\d)", hermit._ELDER_HERMIT_PROPOSE)
    check(len(intervalli) == 2 and all((float(a), float(b)) == (lo, hi) for a, b in intervalli),
          f"il primo turno chiede {lo:.2f}-{hi:.2f}, cioe' pavimento e tetto di apply_hermit_to_memory",
          intervalli)


def main():
    print("=" * 74)
    print("BANCO — DA_FARE 199: l'Eremita da terminale passa dal Drago")
    print("=" * 74)
    try:
        monk = asyncio.run(prepara_box())
        import hermit
        spia = Spia()
        hermit._process_cli = spia
        t1_ordine(spia)
        t2_rifiuti(spia)
        t3_hermit_da_solo(spia)
        asyncio.run(t4_drago(monk))
        t5_coda_e_fiducia()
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
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as exc:
        if exc.code is not None and exc.code != 0:
            print(f"  (the run's files stay in {TMP})")
        raise
    except BaseException:
        print(f"  (the run's files stay in {TMP})")
        raise

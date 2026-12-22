#!/usr/bin/env python3
"""
test_audit_r2.py — il banco del secondo audit esterno (05/08, Guardiano e Notaio).

Misura i rilievi dell'audit R2 (05/08, sera) che sono misurabili a macchina.

⚠️ QUESTA RIGA DICEVA "OGGI deve dire APERTO su R2-1..R2-6 e R2-10: e' la
fotografia" — vero la sera del 05/08, FALSO da subito dopo: sono tutti chiusi e
il banco stampa CHIUSO. Stessa correzione del gemello `test_audit_esterno.py`,
stesso giorno (06/08), e per la stessa ragione: una docstring che descrive uno
stato superato fa credere rotto un banco verde.

I rilievi solo documentali (R2-7, R2-8, R2-9) non stanno qui: si chiudono
riscrivendo tre frasi, e un grep su prosa italiana e' un controllo che mente
facilmente.

In coda ci sono i CONTROCAMPI: proprieta' che devono restare vere PRIMA e DOPO
le correzioni. Se uno di questi e' rosso in qualunque momento, una correzione
ha rotto un comportamento dichiarato (es. il limite dell'eco su riga nuda).

Uso:  python3 test_audit_r2.py     (exit = numero di rilievi APERTI + controcampi rotti)

Offline, zero rete, zero chiavi — stessa disciplina degli altri banchi.
"""
import os, re, sys, shutil, asyncio, inspect, tempfile, logging, pathlib

logging.disable(logging.CRITICAL)
os.environ.setdefault("CIRCLE_MAX_TOKENS", "256")
_TMP = tempfile.mkdtemp(prefix="audit_r2_")
os.environ["TEMPLE_ROOT"] = os.path.join(_TMP, "temple")
os.environ["KINGDOM2_TOWER_DIR"] = os.path.join(_TMP, "tower")
for _k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
    os.environ.setdefault(_k, "offline-dummy")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import guardian as g
import notary

APERTI = []


def esito(nome, chiuso, dettaglio=""):
    stato = "CHIUSO" if chiuso else "APERTO"
    print(f"  [{stato}] {nome}" + (f" — {dettaglio}" if dettaglio else ""))
    if not chiuso:
        APERTI.append(nome)


def main():
    # ── R2-1 (31/10, distacco di K2): misurava che il Principe passasse i contatori di K1
    # in pro_inputs[attivita_key]. Il Principe e' uscito col ponte: non c'e' piu' niente da misurare.

    # ── R2-2: i banchi riallineati sono nella consegna ──────────────────────
    print("R2-2 — i banchi della checklist del dossier sono quelli del 05/08")
    qui = pathlib.Path(os.path.dirname(os.path.abspath(__file__)))
    t_pro = (qui / "test_circle_pro_guard.py")
    ok_pro = t_pro.exists() and "_esegui_sessione" in t_pro.read_text(encoding="utf-8")
    esito("R2-2a test_circle_pro_guard.py ispeziona _esegui_sessione (refactor §36)",
          ok_pro, "" if ok_pro else "il banco su disco cerca il corpo dentro "
                                    "_run_session e va ROSSO sul codice giusto")
    # R2-2b (31/10): guardava `test_attivita_dichiarata.py`, uscito col ponte (misurava i
    # contatori che K1 dichiarava a K2).

    # ── R2-3: il bullet a stella e' escluso come gli altri prefissi di lista ─
    print("R2-3 — `* SUBSTANCE: ABSENT` (bullet) escluso come `- ` e `> `")
    esito("R2-3 l'eco in lista a stelle non ferma il cerchio",
          g.leggi_marcatore("cito il materiale:\n* SUBSTANCE: ABSENT — eco") is None,
          "il `\\**` del grassetto ingoia il bullet: fuoco amico sul rischio §3.1")

    # ── R2-4: le fence sono un costrutto di citazione, e non vengono lette ──
    print("R2-4 — l'eco dentro una fence ``` non scavalca la chiusura legittima")
    v = ("critique...\nSUBSTANCE: PRESENT\n"
         "```\nSUBSTANCE: ABSENT — eco dal Giornale\n```")
    esito("R2-4 la chiusura PRESENT vince sull'eco recintata in fence",
          g.leggi_marcatore(v) == g.PRESENTE,
          f"letto {g.leggi_marcatore(v)!r}: una citazione in fence dopo la "
          f"chiusura uccide un cerchio sano")

    # ── R2-5: la box del record e' quella del catalogo, non quella del ctx ──
    print("R2-5 — il Notaio fotografa la box DOPO la normalizzazione (o la riceve dallo spec)")
    try:
        import circle_dragon
        src_run = "\n".join(l.split("#")[0] for l in
                            inspect.getsource(circle_dragon.CircleDragon._run_session)
                            .splitlines())
        i_atto = src_run.index("notary.atto(")
        # chiuso se, PRIMA dell'apertura dell'atto, _run_session normalizza il
        # contesto sulla box dello spec, oppure passa al Notaio una box gia'
        # risolta dal catalogo (override esplicito).
        prima = src_run[:i_atto]
        chiuso = ("req.circle_context" in prima and ".box" in prima) \
                 or re.search(r"notary\.atto\([^)]*circle_context\s*=", src_run)
        esito("R2-5 slug e box del record vengono dal catalogo per i cerchi pro",
              bool(chiuso),
              "" if chiuso else "l'atto copia req.circle_context grezzo; la "
                                "normalizzazione arriva dopo, in _esegui_sessione: "
                                "record e deduplica seguono il chiamante")
    except Exception as e:
        esito("R2-5 slug e box del record vengono dal catalogo per i cerchi pro",
              False, f"misura impossibile: {type(e).__name__}: {e}")

    # ── R2-6: il record di un turno vuoto distingue apertura da chiusura ────
    print("R2-6 — empty_turn sul Main: apertura e chiusura distinguibili nel record")
    async def _r26():
        import circle as c
        class _FR:
            def __init__(self, n): self.system_prompt = f"[BASE {n}]"
        class _FS:
            def __init__(self, uscite):
                self.roles = {r: _FR(r) for r in ("kid", "elder", "oracle_open",
                                                  "oracle_close", "oracle_training",
                                                  "consul")}
                self.uscite = uscite; self.k2_grade_active = "standard"
            async def acomplete(self, role, messages, max_tokens=None,
                                grade_override=None):
                return {"content": self.uscite.get(role, f"OUT-{role}"),
                        "model_used": "fake", "cost_usd": 0.01, "usage": None}
        try:
            await c.Circle(_FS({"oracle_open": ""}), box_name="kingdom") \
                   .run_main_circle("B2C o B2B?", manifest_ref=None)
            return None
        except g.CerchioVuoto as e:
            return e
    e = asyncio.run(_r26())
    distingue = e is not None and (
        e.da not in ("oracle", "elder")               # chiave di ruolo piena, oppure
        or "header" in e.dettaglio)                    # l'header del turno nel dettaglio
    esito("R2-6 raised_by (o il dettaglio) dice QUALE turno dell'Oracolo ha taciuto",
          distingue,
          "" if distingue else f"da={getattr(e, 'da', '?')!r}, dettaglio senza "
                               f"header: T1 e T4 del Main portano lo stesso nome")

    # ── R2-10: consuntivo() difende i turni anche col costo malformato ──────
    print("R2-10 — un costo illeggibile non trascina via i turni")
    a = notary.Atto(cerchio="x", session_id="s")
    a.consuntivo(costo="non-un-numero", turni=3)
    esito("R2-10 turni registrati anche quando float(costo) esplode",
          a._turni == 3, f"_turni={a._turni!r} (attesi 3)")

    # ══ CONTROCAMPI — veri PRIMA e DOPO le correzioni, sempre ═══════════════
    print("\nCONTROCAMPI — se uno e' rosso, una correzione ha rotto un comportamento dichiarato")
    ROTTI = []
    def campo(nome, ok, dett=""):
        print(f"  [{'ok  ' if ok else 'ROTTO'}] {nome}" + (f" — {dett}" if dett else ""))
        if not ok:
            ROTTI.append(nome)

    campo("il limite dichiarato regge: eco su riga NUDA dopo la chiusura vince",
          g.leggi_marcatore("SUBSTANCE: PRESENT\n\nSUBSTANCE: ABSENT") == g.ASSENTE)
    campo("grassetto sull'intera riga letto", 
          g.leggi_marcatore("**SUBSTANCE: ABSENT**") == g.ASSENTE)
    campo("grassetto sul valore letto (R5)",
          g.leggi_marcatore("SUBSTANCE: **ABSENT**") == g.ASSENTE)
    campo("triplo asterisco letto",
          g.leggi_marcatore("***SUBSTANCE: ABSENT***") == g.ASSENTE)
    campo("corsivo attaccato letto",
          g.leggi_marcatore("*SUBSTANCE: ABSENT*") == g.ASSENTE)
    campo("blockquote e trattino restano esclusi",
          g.leggi_marcatore("> SUBSTANCE: ABSENT") is None
          and g.leggi_marcatore("- SUBSTANCE: ABSENT") is None)
    campo("eco DENTRO una frase resta innocua (ancora a inizio riga)",
          g.leggi_marcatore("SUBSTANCE: PRESENT\n(cito): SUBSTANCE: ABSENT — x")
          == g.PRESENTE)
    campo("minuscolo e CRLF restano letti",
          g.leggi_marcatore("substance: absent") == g.ASSENTE
          and g.leggi_marcatore("x\r\nSUBSTANCE: ABSENT\r\n") == g.ASSENTE)

    print("\n" + "=" * 60)
    if APERTI or ROTTI:
        if APERTI:
            print(f"RILIEVI APERTI: {len(APERTI)}")
            for a_ in APERTI:
                print("  - " + a_)
        if ROTTI:
            print(f"CONTROCAMPI ROTTI: {len(ROTTI)}")
            for r_ in ROTTI:
                print("  - " + r_)
    else:
        print("TUTTO CHIUSO E NESSUN CONTROCAMPO ROTTO — assorbire nel banco principale")
    return len(APERTI) + len(ROTTI)


if __name__ == "__main__":
    try:
        codice = main()
    except BaseException:
        print(f"  (the run's files stay in {_TMP})")
        raise
    if codice == 0:
        shutil.rmtree(_TMP, ignore_errors=True)
    else:
        print(f"  (the run's files stay in {_TMP})")
    sys.exit(codice)
